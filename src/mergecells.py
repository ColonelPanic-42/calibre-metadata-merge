from html import escape

from qt.core import (
    QDialog, QFont, QFontMetrics, QFontMetricsF, QFrame, QHBoxLayout, QIcon, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSizePolicy, QStyle, QTextLayout, QToolButton, QToolTip, QVBoxLayout, QWidget,
    Qt, pyqtSignal,
)

from .editors import CommentsEditorDialog, CommentsViewer
from .model import CURRENT, RESULT
from .textutil import comment_preview, has_markup, parse_manual

PREVIEW_LINES = 3
PREVIEW_MARGIN = 4


def plain_tooltip(text):
    return f'<qt>{escape(text)}</qt>'


def elide_right(text, metrics, width, font=None):
    """Use Qt's elision, falling back when broken bindings reject Qt's own enum."""
    try:
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
    except TypeError as err:
        if 'TextElideMode' not in str(err):
            raise
    if font is not None:
        metrics = QFontMetricsF(font)
    ellipsis = '\u2026'
    if len(text.encode('utf-16-le')) == 2 or metrics.horizontalAdvance(text) <= width:
        return text
    if metrics.horizontalAdvance(ellipsis) > width:
        return ''
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if metrics.horizontalAdvance(text[:middle] + ellipsis) < width:
            low = middle
        else:
            high = middle - 1
    return text[:low] + ellipsis


class Chip(QPushButton):
    def __init__(self, label, name, parent):
        super().__init__(parent)
        self.label = label
        self.modifiers = Qt.KeyboardModifier.NoModifier
        self.setObjectName(name)
        self.setAccessibleName(label)
        self.setToolTip(plain_tooltip(label))
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        padding = 16 + (self.iconSize().width() + 4 if not self.icon().isNull() else 0)
        label = elide_right(self.label, self.fontMetrics(), max(0, self.width() - padding), self.font())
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


class ChipInput(QLineEdit):
    submitted = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            event.accept()
            if not event.isAutoRepeat():
                self.submitted.emit()
        else:
            super().keyPressEvent(event)


def utf16_slice(units, start, length):
    """Slice UTF-16-LE bytes by Qt's UTF-16 code-unit offsets."""
    return units[2 * start:2 * (start + length)].decode('utf-16-le', 'ignore')


def elide_lines(text, font, width, max_lines=PREVIEW_LINES):
    """Wrap text to width and keep at most max_lines, ending clipped text with an ellipsis."""
    metrics = QFontMetrics(font)
    lines, clipped = [], False
    for paragraph in text.split('\n'):
        layout = QTextLayout(paragraph, font)
        units = paragraph.encode('utf-16-le')
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(width)
            lines.append(utf16_slice(units, line.textStart(), line.textLength()).rstrip())
            if len(lines) > max_lines:
                break
        layout.endLayout()
        if len(lines) > max_lines:
            clipped = True
            break
    if clipped:
        lines = lines[:max_lines]
        last = lines[-1].rstrip(' .,;:\u2026')
        while last and metrics.horizontalAdvance(last + '\u2026') > width:
            last = last[:-1].rstrip(' .,;:')
        lines[-1] = last + '\u2026'
    return '\n'.join(lines)


def preview_height(font):
    return PREVIEW_LINES * QFontMetrics(font).lineSpacing() + 2 * PREVIEW_MARGIN


class PreviewChip(Chip):
    """A chip showing a multi-line plain-text preview clamped to PREVIEW_LINES."""

    def __init__(self, label, name, parent):
        super().__init__(label, name, parent)
        self.text_label = QLabel(self)
        self.text_label.setTextFormat(Qt.TextFormat.PlainText)
        self.text_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, PREVIEW_MARGIN, 6, PREVIEW_MARGIN)
        layout.addWidget(self.text_label)
        self.setFixedHeight(preview_height(self.font()))

    def resizeEvent(self, event):
        QPushButton.resizeEvent(self, event)
        self.text_label.setText(elide_lines(self.label, self.font(), max(1, self.width() - 12)))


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


class MergeCell(QWidget):
    def __init__(self, grid, field, column):
        super().__init__(grid)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.scroll = QScrollArea(self)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.scroll, 1)
        body = self.body = CellBody(self.scroll)
        self.scroll.setWidget(body)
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
        self.entry = None
        if column == RESULT and field in ('tags', 'identifiers'):
            self.entry = ChipInput(self)
            self.entry.setObjectName('add:' + field)
            label = 'Add tags' if field == 'tags' else 'Add one identifier (key:value)'
            self.entry.setAccessibleName(label)
            self.entry.setPlaceholderText(label + '…')
            self.entry.setToolTip('Separate tags with commas, then press Enter' if field == 'tags'
                                  else 'Enter one key:value identifier, then press Enter')
            self.entry.submitted.connect(self.submit_entry)
            layout.addWidget(self.entry)

    def submit_entry(self):
        try:
            values = parse_manual(self.field, self.entry.text())
        except ValueError as err:
            self.show_entry_error(str(err))
            return
        QToolTip.hideText()
        self.entry.clear()
        if self.grid.state.add_manual_chips(self.field, values):
            self.grid.schedule_render()
            self.grid.changed.emit()

    def focus_pending_entry(self):
        self.entry.setFocus()
        try:
            parse_manual(self.field, self.entry.text())
        except ValueError as err:
            message = str(err)
        else:
            message = 'Press Enter to add this text or clear it before applying.'
        self.show_entry_error(message)

    def show_entry_error(self, message):
        QToolTip.showText(self.entry.mapToGlobal(self.entry.rect().bottomLeft()), message, self.entry)

    def change(self, method, *args):
        method(*args)
        self.grid.schedule_render()
        self.grid.changed.emit()

    def add_tag_controls(self, tags):
        state = self.grid.state
        result_keys = {tag.casefold() for tag in state.value('tags', RESULT)}
        if self.column != RESULT:
            self.body.setToolTip('Click the cell background to replace Result tags')
            self.body.background_clicked.connect(lambda: self.grid.select_merge_cell('tags', self.column))
        for tag in tags:
            chip = Chip(tag, 'tag:' + tag, self.body)
            chip.setCheckable(True)
            chip.setChecked(tag.casefold() in result_keys)
            action = 'Click to remove from Result' if self.column == RESULT else 'Click to toggle in Result'
            chip.setToolTip(f'<qt>{escape(tag)}<br>{action}</qt>')
            chip.setAccessibleDescription(action)
            chip.clicked.connect(lambda checked, tag=tag: self.change(state.toggle_tag, tag))
            self.layout_body.addWidget(chip)
        if not tags:
            self.add_empty_label()

    def add_identifier_controls(self, identifiers):
        state = self.grid.state
        selected = state.value('identifiers', RESULT)
        for key, value in identifiers.items():
            label = f'{key}:{value}'
            chip = Chip(label, 'identifier:' + key, self.body)
            alternatives = state.identifier_alternatives(key, value)
            action = 'Click to remove from Result' if self.column == RESULT else 'Click to use in Result'
            tooltip = f'{escape(label)}<br>{action}'
            description = action
            if alternatives:
                chip.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning))
                tooltip += f'<br>Conflict: {escape(", ".join(alternatives))}'
                description += '. Conflicting values: ' + ', '.join(alternatives)
            chip.setToolTip(f'<qt>{tooltip}</qt>')
            chip.setAccessibleDescription(description)
            chip.setCheckable(True)
            chip.setChecked(selected.get(key) == value)
            if self.column != RESULT:
                chip.clicked.connect(lambda checked, key=key, value=value:
                                     self.change(state.add_identifier, key, value))
            else:
                chip.clicked.connect(lambda checked, key=key: self.change(state.remove_identifier, key))
            self.layout_body.addWidget(chip)
        if not identifiers:
            self.add_empty_label()

    def add_empty_label(self):
        self.layout_body.addWidget(QLabel('—', self.body))

    def add_comment_controls(self, value):
        if self.column != RESULT and not (value or '').strip():
            self.add_empty_label()
            return
        preview = comment_preview(value)
        row = QHBoxLayout()
        row.setSpacing(2)
        chip = PreviewChip(preview or ('Edit comments…' if self.column == RESULT else 'Comments'),
                           'comments:value', self.body)
        if self.column == RESULT:
            chip.setToolTip(f'<qt>Click to edit Result comments<br>{escape(preview)}</qt>')
            chip.clicked.connect(self.edit_comments)
        else:
            chip.setToolTip(f'<qt>Click to replace; Shift-click to append<br>{escape(preview)}</qt>')
            chip.setCheckable(True)
            chip.setChecked(self.grid.state.fields['comments'].selected_column == self.column)
            chip.clicked.connect(lambda: self.grid.select_merge_cell(
                'comments', self.column, bool(chip.modifiers & Qt.KeyboardModifier.ShiftModifier)))
            self.body.background_clicked.connect(
                lambda append: self.grid.select_merge_cell('comments', self.column, append))
        row.addWidget(chip, 1)
        side = QVBoxLayout()
        side.setSpacing(1)
        size = (preview_height(self.font()) - 2) // 3
        if (value or '').strip():
            expand = self.tool_button('comments:expand', 'Show full comments', size)
            expand.setIcon(QIcon.ic('search.png'))
            expand.clicked.connect(self.view_comments)
            side.addWidget(expand)
        if self.column != RESULT:
            append = self.tool_button('comments:append', 'Append with a paragraph break', size)
            append.setText('+')
            append.setAccessibleName('Append comments')
            append.clicked.connect(lambda: self.grid.select_merge_cell('comments', self.column, True))
            side.addWidget(append)
        if has_markup(value):
            badge = QLabel('HTML', self.body)
            badge.setObjectName('comments:badge')
            badge.setToolTip('Contains HTML markup; the preview shows plain text')
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            font = QFont(badge.font())
            font.setPointSizeF(max(6.0, font.pointSizeF() * 0.7))
            badge.setFont(font)
            badge.setFixedSize(max(size, QFontMetrics(font).horizontalAdvance('HTML') + 6), size)
            badge.setStyleSheet('QLabel { border: 1px solid palette(mid); border-radius: 3px; }')
            side.addWidget(badge)
        side.addStretch(1)
        row.addLayout(side)
        self.layout_body.addLayout(row)

    def tool_button(self, name, tip, size):
        button = QToolButton(self.body)
        button.setObjectName(name)
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setAutoRaise(True)
        button.setFixedSize(size, size)
        return button

    def column_label(self):
        return next(c.label for c in self.grid.state.columns if c.key == self.column)

    def view_comments(self):
        name = 'Result' if self.column == RESULT else 'Current' if self.column == CURRENT else self.column_label()
        viewer = CommentsViewer(f'{name} comments', self.grid.state.value('comments', self.column) or '',
                                self.grid.window(), self.grid.book_dir)
        self.grid.comment_viewers.append(viewer)
        viewer.destroyed.connect(lambda: self.grid.comment_viewers.remove(viewer)
                                 if viewer in self.grid.comment_viewers else None)
        viewer.show()
        return viewer

    def edit_comments(self):
        dialog = CommentsEditorDialog(self.grid.state.value('comments', RESULT) or '', self.grid, self.grid.book_dir)
        self.grid.comments_editor = dialog
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                value = dialog.changed_value()
                if value is not None:
                    self.change(self.grid.state.set_manual, 'comments', value)
        finally:
            self.grid.comments_editor = None
            dialog.deleteLater()
