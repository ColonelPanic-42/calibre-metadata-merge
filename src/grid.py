from qt.core import (
    QAbstractButton, QAbstractItemView, QApplication, QHeaderView, QLineEdit, QPalette, QSignalBlocker,
    QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTimer, QToolTip, QWidget, Qt, pyqtSignal,
)

from .mergecells import MergeCell, preview_height
from .model import CURRENT, RESULT, FIELDS, FIELD_LABELS, MERGE_FIELDS, CellKind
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

    def __init__(self, state, lang_name=lambda code: code, parent=None, language_ok=None, column_widths=None):
        super().__init__(parent)
        self.state, self.lang_name, self.language_ok = state, lang_name, language_ok
        self.active_editor = None
        self.edit_origin = None
        self.render_pending = False
        self.render_scheduled = False
        self.column_keys = ()
        self.column_widths = column_widths
        self.invalid_edits = {}
        self.comment_viewers = []
        self.book_dir = None
        self.comments_editor = None
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setItemDelegate(ResultDelegate(self))
        self.verticalHeader().hide()
        self.setWordWrap(True)
        self.horizontalHeader().setSectionsClickable(True)
        self.horizontalHeader().sectionClicked.connect(self.take_column)
        if column_widths is not None:
            self.horizontalHeader().sectionResized.connect(self.remember_width)
        self.cellClicked.connect(self.select_cell)
        self.render()

    def render(self):
        if self.active_editor is not None:
            self.render_pending = True
            return
        self.render_pending = False
        focused = (self.currentRow(), self.currentColumn())
        focused_key = self.column_keys[focused[1] - 1] if 0 < focused[1] <= len(self.column_keys) else None
        widget_focus = QApplication.focusWidget()
        merge_positions = {}
        for field in MERGE_FIELDS:
            row = FIELDS.index(field)
            for col, key in enumerate(self.column_keys, 1):
                cell = self.cellWidget(row, col)
                if cell is not None:
                    name = widget_focus.objectName() if widget_focus and cell.isAncestorOf(widget_focus) else ''
                    draft = (cell.entry.text(), cell.entry.cursorPosition()) if cell.entry is not None else None
                    merge_positions[field, key] = (cell.scroll.verticalScrollBar().value(), name, draft)
                    self.removeCellWidget(row, col)
        self.column_keys = tuple(column.key for column in self.state.columns)
        blocker = QSignalBlocker(self)
        self.setRowCount(len(FIELDS))
        header = self.horizontalHeader()
        with QSignalBlocker(header):
            self.setColumnCount(len(self.state.columns) + 1)
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            header.setStretchLastSection(self.column_widths is None)
            self.restore_widths()
        self.setHorizontalHeaderLabels(['Field'] + [c.label for c in self.state.columns])
        palette = self.palette()
        for column, descriptor in enumerate(self.state.columns, 1):
            if descriptor.key != RESULT:
                self.horizontalHeaderItem(column).setToolTip(
                    ('Take Current values' if descriptor.key == CURRENT else 'Take all from this source') +
                    ' · Replace tags and comments, merge identifiers')
        for row, field in enumerate(FIELDS):
            label = QTableWidgetItem(FIELD_LABELS[field])
            label.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.setItem(row, 0, label)
            for col, descriptor in enumerate(self.state.columns, 1):
                if field in MERGE_FIELDS:
                    item = QTableWidgetItem()
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.setItem(row, col, item)
                    self.setCellWidget(row, col, MergeCell(self, field, descriptor.key))
                    continue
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
        self.resizeRowsToContents()
        for field, height in zip(MERGE_FIELDS, (155, 140, preview_height(self.font()) + 9)):
            self.setRowHeight(FIELDS.index(field), height)
        if focused[0] >= 0 and focused[1] < self.columnCount():
            column = self.column_keys.index(focused_key) + 1 if focused_key in self.column_keys else focused[1]
            self.setCurrentCell(focused[0], column)
        for (field, key), (offset, name, draft) in merge_positions.items():
            if key in self.column_keys:
                cell = self.cellWidget(FIELDS.index(field), self.column_keys.index(key) + 1)
                cell.scroll.verticalScrollBar().setValue(offset)
                if draft is not None:
                    cell.entry.setText(draft[0])
                    cell.entry.setCursorPosition(draft[1])
                if name and (control := cell.findChild(QWidget, name)) is not None:
                    control.setFocus()
        del blocker

    def remember_width(self, column, old_width, width):
        if column <= len(self.column_keys) and width > 0:
            self.column_widths[('field', *self.column_keys)[column]] = width
            self.fit_default_result_width()

    def restore_widths(self):
        widths = self.column_widths or {}
        with QSignalBlocker(self.horizontalHeader()):
            for column, key in enumerate(('field', *self.column_keys)):
                self.setColumnWidth(column, widths.get(key, 100 if column == 0 else 210))
        self.fit_default_result_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_default_result_width()

    def fit_default_result_width(self):
        if self.column_widths is None or RESULT in self.column_widths or not self.column_keys:
            return
        column = len(self.column_keys)
        remaining = self.viewport().width() - sum(self.columnWidth(i) for i in range(column))
        with QSignalBlocker(self.horizontalHeader()):
            self.setColumnWidth(column, max(210, remaining - 8))

    def schedule_render(self):
        if not self.render_scheduled:
            self.render_scheduled = True
            QTimer.singleShot(0, self.flush_render)

    def flush_render(self):
        self.render_scheduled = False
        self.render()

    def select_cell(self, row, column):
        if not 0 < column <= len(self.column_keys):
            return
        field, key = FIELDS[row], self.column_keys[column - 1]
        if field in MERGE_FIELDS:
            if field != 'identifiers' and key != RESULT:
                self.select_merge_cell(field, key)
        elif self.state.select(field, key):
            self.invalid_edits.pop(row, None)
            self.render()
            self.changed.emit()

    def select_merge_cell(self, field, key, append=False):
        if field == 'comments' and append:
            self.state.append_comments(key)
        elif not self.state.select(field, key):
            return
        self.schedule_render()
        self.changed.emit()

    def take_column(self, column):
        if 0 < column <= len(self.column_keys) and self.column_keys[column - 1] != RESULT:
            key = self.column_keys[column - 1]
            for row, field in enumerate(FIELDS):
                if field not in MERGE_FIELDS and (key == CURRENT or normalized(field, self.state.value(field, key)) is not None):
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

    def focus_pending_chip_entry(self):
        column = self.columnCount() - 1
        for field in ('tags', 'identifiers'):
            row = FIELDS.index(field)
            cell = self.cellWidget(row, column)
            if cell.entry.text().strip():
                self.scrollToItem(self.item(row, column))
                cell.focus_pending_entry()
                return True
        return False

    def keyPressEvent(self, event):
        if QAbstractItemView.state(self) == QAbstractItemView.State.EditingState:
            super().keyPressEvent(event)
            return
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            if event.isAutoRepeat():
                event.accept()
                return
            focus = QApplication.focusWidget()
            if isinstance(focus, QAbstractButton) and self.isAncestorOf(focus):
                event.accept()
                focus.click()
                return
            row, column = self.currentRow(), self.currentColumn()
            if row >= 0 and column > 0:
                field, key = FIELDS[row], self.column_keys[column - 1]
                if field == 'comments' and key == RESULT:
                    self.cellWidget(row, column).edit_comments()
                elif field == 'comments':
                    self.select_merge_cell(field, key, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                elif field == 'identifiers' or (field == 'tags' and key == RESULT):
                    self.focusNextChild()
                elif key == RESULT:
                    self.editItem(self.item(row, column))
                else:
                    self.select_cell(row, column)
            event.accept()
        else:
            super().keyPressEvent(event)
