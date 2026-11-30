from html import escape

from qt.core import (
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QStyle, QToolButton, QVBoxLayout,
    QWidget, Qt, pyqtSignal,
)

from .merge import comment_label
from .model import RESULT


def plain_tooltip(text):
    return f'<qt>{escape(text)}</qt>'


class Chip(QPushButton):
    def __init__(self, label, name, parent):
        super().__init__(parent)
        self.label = label
        self.read_only = False
        self.modifiers = Qt.KeyboardModifier.NoModifier
        self.setObjectName(name)
        self.setAccessibleName(label)
        self.setToolTip(plain_tooltip(label))
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        padding = 16 + (self.iconSize().width() + 4 if not self.icon().isNull() else 0)
        label = self.fontMetrics().elidedText(
            self.label, Qt.TextElideMode.ElideRight, max(0, self.width() - padding))
        self.setText(label.replace('&', '&&'))

    def mouseReleaseEvent(self, event):
        self.modifiers = event.modifiers()
        super().mouseReleaseEvent(event)
        self.modifiers = Qt.KeyboardModifier.NoModifier

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            event.accept()
            if event.isAutoRepeat():
                return
            self.modifiers = event.modifiers()
            self.click()
            self.modifiers = Qt.KeyboardModifier.NoModifier
        else:
            super().keyPressEvent(event)

    def nextCheckState(self):
        if not self.read_only:
            super().nextCheckState()


class CellBody(QWidget):
    background_clicked = pyqtSignal(bool)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.background_clicked.emit(bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class MergeCell(QScrollArea):
    def __init__(self, grid, field, column):
        super().__init__(grid)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        body = CellBody(self)
        self.setWidget(body)
        self.layout_body = QVBoxLayout(body)
        self.layout_body.setContentsMargins(4, 3, 4, 4)
        self.layout_body.setSpacing(2)
        self.grid, self.field, self.column = grid, field, column
        value = grid.state.value(field, column)
        if field == 'tags':
            self.add_tag_controls(value)
        elif field == 'identifiers':
            self.add_identifier_controls(value)
        else:
            self.add_comment_controls(value)
        self.layout_body.addStretch(1)

    def change(self, method, *args):
        method(*args)
        self.grid.schedule_render()
        self.grid.changed.emit()

    def add_tag_controls(self, tags):
        state = self.grid.state
        result_keys = {tag.casefold() for tag in state.value('tags', RESULT)}
        if self.column != RESULT:
            self.widget().setToolTip('Click the cell background to replace Result tags')
            self.widget().background_clicked.connect(lambda: self.grid.select_merge_cell('tags', self.column))
        for tag in tags:
            chip = Chip(tag, 'tag:' + tag, self.widget())
            chip.setCheckable(True)
            chip.setChecked(tag.casefold() in result_keys)
            chip.clicked.connect(lambda checked, tag=tag: self.change(state.toggle_tag, tag))
            self.layout_body.addWidget(chip)
        if not tags:
            self.add_empty_label()

    def add_identifier_controls(self, identifiers):
        state = self.grid.state
        selected = state.value('identifiers', RESULT)
        for key, value in identifiers.items():
            label = f'{key}:{value}'
            row = QHBoxLayout()
            chip = Chip(label, 'identifier:' + key, self.widget())
            alternatives = state.identifier_alternatives(key, value)
            if alternatives:
                chip.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning))
                chip.setToolTip(f'<qt>{escape(label)}<br>Conflict: {escape(", ".join(alternatives))}</qt>')
                chip.setAccessibleDescription('Conflicting values: ' + ', '.join(alternatives))
            chip.setCheckable(True)
            chip.setChecked(selected.get(key) == value)
            row.addWidget(chip, 1)
            if self.column != RESULT:
                chip.clicked.connect(lambda checked, key=key, value=value:
                                     self.change(state.add_identifier, key, value))
            else:
                chip.read_only = True
                chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                remove = QToolButton(self.widget())
                remove.setText('×')
                remove.setObjectName('remove:' + key)
                remove.setToolTip(f'Remove {key} from Result')
                remove.setAccessibleName(f'Remove {key} from Result')
                remove.clicked.connect(lambda checked, key=key: self.change(state.remove_identifier, key))
                row.addWidget(remove)
            self.layout_body.addLayout(row)
        if not identifiers:
            self.add_empty_label()

    def add_empty_label(self):
        self.layout_body.addWidget(QLabel('—', self.widget()))

    def add_comment_controls(self, value):
        if self.column != RESULT and not (value or '').strip():
            self.add_empty_label()
            return
        label = comment_label(value)
        row = QHBoxLayout()
        chip = Chip(label or ('Edit comments…' if self.column == RESULT else 'Comments'),
                    'comments:value', self.widget())
        if self.column == RESULT:
            chip.setToolTip(f'<qt>Click to edit Result comments<br>{escape(label)}</qt>')
            chip.clicked.connect(self.edit_comments)
        else:
            chip.setToolTip(f'<qt>Click to replace; Shift-click to append<br>{escape(label)}</qt>')
            chip.setCheckable(True)
            chip.setChecked(self.grid.state.fields['comments'].selected_column == self.column)
            chip.clicked.connect(lambda: self.grid.select_merge_cell(
                'comments', self.column, bool(chip.modifiers & Qt.KeyboardModifier.ShiftModifier)))
            self.widget().background_clicked.connect(
                lambda append: self.grid.select_merge_cell('comments', self.column, append))
            append = QToolButton(self.widget())
            append.setText('+')
            append.setObjectName('comments:append')
            append.setToolTip('Append with a paragraph break')
            append.setAccessibleName('Append comments')
            append.clicked.connect(lambda: self.grid.select_merge_cell('comments', self.column, True))
        row.addWidget(chip, 1)
        if self.column != RESULT:
            row.addWidget(append)
        self.layout_body.addLayout(row)

    def edit_comments(self):
        dialog = QDialog(self.grid)
        dialog.setWindowTitle('Edit Result comments (plain text or HTML)')
        layout = QVBoxLayout(dialog)
        original = self.grid.state.value('comments', RESULT) or ''
        editor = QPlainTextEdit(original, dialog)
        document = editor.document()
        edit_origin = document.toRawText()
        layout.addWidget(editor)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(620, 310)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            text = document.toRawText()
            if text != edit_origin:
                self.change(self.grid.state.set_manual, 'comments', text.replace('\u2029', '\n'))
        dialog.deleteLater()
