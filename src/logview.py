"""Failure chip row and per-source log dialog. Adapter module: imports Qt and Calibre's GUI."""

from qt.core import (
    QApplication, QDialog, QDialogButtonBox, QLabel, QLayout, QPalette, QPoint, QRect, QSize, QStyle,
    QToolButton, QVBoxLayout, QWidget, Qt, pyqtSignal,
)

from .editors import OfflineBrowser
from .model import Status
from .textutil import log_html


class FlowLayout(QLayout):
    """Lays out items left to right and wraps them onto new lines."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(6)

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self.items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def arrange(self, rect, apply):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, line = area.x(), area.y(), 0
        for item in self.items:
            hint = item.sizeHint()
            if x + hint.width() > area.right() + 1 and line:
                x, y, line = area.x(), y + line + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self.spacing()
            line = max(line, hint.height())
        return y + line - rect.y() + margins.bottom()


class FailureChips(QWidget):
    """Chips for failed sources and a quieter row for sources that returned nothing."""

    log_requested = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries = None
        self.chip_buttons = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.failed_row, self.quiet_row = QWidget(self), QWidget(self)
        for row in (self.failed_row, self.quiet_row):
            FlowLayout(row)
            layout.addWidget(row)
        self.placeholder = QLabel('All completed sources returned metadata.', self)
        self.placeholder.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        layout.addWidget(self.placeholder)
        self.set_chips([], [])

    def set_chips(self, failed, quiet, retrying=frozenset()):
        entries = (tuple(failed), tuple(quiet), frozenset(retrying))
        if entries == self.entries:
            return
        self.entries = entries
        self.chip_buttons = []
        for row, chips, heading in ((self.failed_row, failed, 'Failed:'), (self.quiet_row, quiet, 'No results:')):
            layout = row.layout()
            while layout.count():
                layout.takeAt(0).widget().deleteLater()
            row.setVisible(bool(chips))
            if not chips:
                continue
            label = QLabel(heading, row)
            if row is self.quiet_row:
                label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
            layout.addWidget(label)
            for chip in chips:
                button = self.button(row, chip, (chip.kind, chip.source_name) in retrying)
                self.chip_buttons.append(button)
                layout.addWidget(button)
        self.placeholder.setVisible(not failed and not quiet)
        self.updateGeometry()

    def button(self, parent, chip, retrying):
        button = QToolButton(parent)
        button.setObjectName(f'chip:{chip.kind}:{chip.source_name}')
        text = chip.label + (' (retrying…)' if retrying else '')
        button.setText(text.replace('&', '&&'))
        button.setAccessibleName(text)
        button.setToolTip(chip.tooltip)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if chip.failed:
            button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        else:
            button.setAutoRaise(True)
            font = button.font()
            font.setPointSizeF(font.pointSizeF() * 0.9)
            button.setFont(font)
        button.clicked.connect(lambda: self.log_requested.emit(chip.kind, chip.source_name))
        return button

    def button_for(self, kind, name):
        return next((b for b in self.chip_buttons if b.objectName() == f'chip:{kind}:{name}'), None)

    def text(self):
        failed, quiet, retrying = self.entries
        parts = [c.label + (' (retrying…)' if (c.kind, c.source_name) in retrying else '') for c in failed + quiet]
        return ' · '.join(parts) if parts else self.placeholder.text()


class SourceLogDialog(QDialog):
    """Rendered log of one source outcome, with copy and 'Retry this source'."""

    retry_requested = pyqtSignal()

    def __init__(self, kind, outcome, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f'{outcome.source_name} {"cover " if kind == "cover" else ""}log')
        layout = QVBoxLayout(self)
        self.header = QLabel(self)
        self.header.setObjectName('log:header')
        self.header.setTextFormat(Qt.TextFormat.PlainText)
        self.header.setWordWrap(True)
        layout.addWidget(self.header)
        self.note = QLabel(self)
        self.note.setObjectName('log:note')
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.note.hide()
        layout.addWidget(self.note)
        self.browser = OfflineBrowser(self)
        self.browser.setObjectName('log:browser')
        layout.addWidget(self.browser, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self.copy = self.buttons.addButton('Copy log', QDialogButtonBox.ButtonRole.ActionRole)
        self.copy.clicked.connect(self.copy_log)
        self.retry = self.buttons.addButton('Retry this source', QDialogButtonBox.ButtonRole.ActionRole)
        self.retry.clicked.connect(self.retry_requested)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.set_outcome(outcome)
        self.resize(820, 480)

    def set_outcome(self, outcome):
        self.outcome = outcome
        status = Status(outcome.status).value
        what = 'Cover download' if self.kind == 'cover' else 'Metadata'
        parts = [f'{what} from {outcome.source_name}: {status}']
        if outcome.error:
            parts.append(outcome.error)
        parts.append(f'{outcome.elapsed:.1f} s')
        self.header.setText(' · '.join(parts))
        self.browser.setHtml(log_html(outcome.log))

    def set_retrying(self, retrying, allowed=True):
        self.retry.setEnabled(allowed and not retrying)
        self.retry.setToolTip('' if allowed else 'This source already returned data.')
        if retrying:
            self.set_note(f'Retrying {self.outcome.source_name}…')

    def set_note(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def copy_log(self):
        QApplication.clipboard().setText(self.outcome.log or '')
