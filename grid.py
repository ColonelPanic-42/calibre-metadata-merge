from qt.core import (
    QAbstractItemView, QHeaderView, QLineEdit, QPalette, QSignalBlocker,
    QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTimer, QToolTip, Qt, pyqtSignal,
)

from .model import CURRENT, RESULT, FIELDS, FIELD_LABELS, CellKind
from .textutil import display, edit_text, normalized, parse_manual


class ResultDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        self.parent().active_editor = editor
        return editor

    def destroyEditor(self, editor, index):
        super().destroyEditor(editor, index)
        self.parent().active_editor = None
        if self.parent().render_pending:
            self.parent().schedule_render()

    def setEditorData(self, editor, index):
        if isinstance(editor, QLineEdit):
            field = FIELDS[index.row()]
            pending = self.parent().invalid_edits.get(index.row())
            text = pending[0] if pending else edit_text(field, self.parent().state.value(field, RESULT))
            self.parent().edit_origin = (index.row(), text)
            editor.setText(text)
            editor.selectAll()
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        self.parent().commit_edit(index.row(), editor.text())


class MetadataGrid(QTableWidget):
    changed = pyqtSignal()

    def __init__(self, state, lang_name=lambda code: code, parent=None, language_ok=None):
        super().__init__(parent)
        self.state, self.lang_name, self.language_ok = state, lang_name, language_ok
        self.active_editor = None
        self.edit_origin = None
        self.render_pending = False
        self.render_scheduled = False
        self.column_keys = ()
        self.invalid_edits = {}
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setItemDelegate(ResultDelegate(self))
        self.verticalHeader().hide()
        self.setWordWrap(True)
        self.horizontalHeader().setSectionsClickable(True)
        self.horizontalHeader().sectionClicked.connect(self.take_column)
        self.cellClicked.connect(self.select_cell)
        self.render()

    def render(self):
        if self.active_editor is not None:
            self.render_pending = True
            return
        self.render_pending = False
        focused = (self.currentRow(), self.currentColumn())
        focused_key = self.column_keys[focused[1] - 1] if 0 < focused[1] <= len(self.column_keys) else None
        self.column_keys = tuple(column.key for column in self.state.columns)
        blocker = QSignalBlocker(self)
        self.setRowCount(len(FIELDS))
        self.setColumnCount(len(self.state.columns) + 1)
        self.setHorizontalHeaderLabels(['Field'] + [c.label for c in self.state.columns])
        palette = self.palette()
        for column, descriptor in enumerate(self.state.columns, 1):
            if descriptor.key != RESULT:
                self.horizontalHeaderItem(column).setToolTip(
                    'Reset all fields to Current' if descriptor.key == CURRENT else 'Take all from this source (available fields only)')
        for row, field in enumerate(FIELDS):
            label = QTableWidgetItem(FIELD_LABELS[field])
            label.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.setItem(row, 0, label)
            for col, descriptor in enumerate(self.state.columns, 1):
                value = self.state.value(field, descriptor.key)
                cell = self.state.cell_state(field, descriptor.key)
                item = QTableWidgetItem(display(field, value, self.lang_name))
                flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                if descriptor.key == RESULT:
                    flags |= Qt.ItemFlag.ItemIsEditable
                elif cell.kind == CellKind.MISSING:
                    flags = Qt.ItemFlag.NoItemFlags
                item.setFlags(flags)
                font = item.font()
                manual = descriptor.key == RESULT and self.state.fields[field].manual
                font.setItalic(manual)
                font.setBold(cell.is_selected)
                item.setFont(font)
                item.setToolTip(('Manual value — double-click or F2 to edit\n' if manual else '') +
                                (edit_text(field, value) or 'No value'))
                if cell.kind == CellKind.SAME:
                    item.setForeground(palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
                if cell.is_selected:
                    item.setBackground(palette.color(QPalette.ColorRole.Highlight))
                    item.setForeground(palette.color(QPalette.ColorRole.HighlightedText))
                self.setItem(row, col, item)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setColumnWidth(0, 100)
        for col in range(1, self.columnCount()):
            self.setColumnWidth(col, 210)
        self.horizontalHeader().setStretchLastSection(True)
        self.resizeRowsToContents()
        if focused[0] >= 0 and focused[1] < self.columnCount():
            self.setCurrentCell(focused[0], self.column_keys.index(focused_key) + 1 if focused_key else focused[1])
        del blocker

    def schedule_render(self):
        if not self.render_scheduled:
            self.render_scheduled = True
            QTimer.singleShot(0, self.flush_render)

    def flush_render(self):
        self.render_scheduled = False
        self.render()

    def select_cell(self, row, column):
        if 0 < column <= len(self.column_keys) and self.state.select(FIELDS[row], self.column_keys[column - 1]):
            self.invalid_edits.pop(row, None)
            self.render()
            self.changed.emit()

    def take_column(self, column):
        if 0 < column <= len(self.column_keys) and self.column_keys[column - 1] != RESULT:
            key = self.column_keys[column - 1]
            for row, field in enumerate(FIELDS):
                if key == CURRENT or normalized(field, self.state.value(field, key)) is not None:
                    self.invalid_edits.pop(row, None)
            self.state.take_all(key)
            self.render()
            self.changed.emit()

    def commit_edit(self, row, text):
        """Commit editor text unless it is exactly what editing started with.

        Submitting an untouched editor must not turn the selected source value
        into a manual one (that would drop its selection and re-derive values,
        e.g. a publication timestamp, from display text). A pending rejected
        edit is always re-validated so its error is shown again.
        """
        if row not in self.invalid_edits and self.edit_origin is not None and \
                self.edit_origin[0] == row and text.strip() == self.edit_origin[1].strip():
            return True
        return self.commit_manual(row, text)

    def commit_manual(self, row, text):
        field = FIELDS[row]
        try:
            value = parse_manual(field, text, self.language_ok)
        except ValueError as err:
            message = str(err)
            self.invalid_edits[row] = (text, message)
            QTimer.singleShot(0, lambda: self.show_edit_error(row, message))
            return False
        self.state.set_manual(field, value)
        self.invalid_edits.pop(row, None)
        self.schedule_render()
        self.changed.emit()
        return True

    def show_edit_error(self, row, message):
        self.render()
        item = self.item(row, self.columnCount() - 1)
        item.setToolTip(message)
        QToolTip.showText(self.viewport().mapToGlobal(self.visualItemRect(item).center()), message, self)

    def keyPressEvent(self, event):
        if QAbstractItemView.state(self) == QAbstractItemView.State.EditingState:
            super().keyPressEvent(event)
            return
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            row, column = self.currentRow(), self.currentColumn()
            if row >= 0 and column > 0:
                if self.column_keys[column - 1] == RESULT:
                    self.editItem(self.item(row, column))
                else:
                    self.select_cell(row, column)
            event.accept()
        else:
            super().keyPressEvent(event)
