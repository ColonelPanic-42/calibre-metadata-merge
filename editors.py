"""Comments viewer and editor. Adapter module: imports Calibre's GUI."""

from qt.core import (
    QBuffer, QByteArray, QColor, QDialog, QDialogButtonBox, QIcon, QImage, QIODevice, QLabel, QPainter, QPen,
    QPlainTextEdit, QRectF, QTabWidget, QTextBrowser, QVBoxLayout, Qt,
)
from calibre.gui2 import info_dialog
from calibre.gui2.comments_editor import Editor, EditorWidget
from calibre.library.comments import comments_to_html

from .merge import comment_fragment
from .textutil import has_markup


# Fetched comments can name remote, network-share or local paths, so no
# resource is loaded. Every image is drawn as this placeholder instead; returning
# None would let QTextDocument read local files and network shares itself.
PLACEHOLDER_SIZE = (140, 96)
PLACEHOLDER_TEXT = 'Image not loaded'
_placeholder = None


def placeholder_png():
    global _placeholder
    if _placeholder is None:
        width, height = PLACEHOLDER_SIZE
        image = QImage(width, height, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        grey = QColor(128, 128, 128)
        fill = QColor(grey)
        fill.setAlpha(40)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(fill)
        painter.setPen(QPen(grey, 1, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), 6, 6)
        icon = QIcon.ic('view-image.png').pixmap(32, 32)
        if not icon.isNull():
            painter.drawPixmap((width - 32) // 2, 14, icon)
        painter.setPen(grey)
        painter.drawText(QRectF(4, 52, width - 8, height - 56),
                         Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, PLACEHOLDER_TEXT)
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, 'PNG')
        _placeholder = bytes(buffer.data())
    return _placeholder


def blocked_resource():
    return QByteArray(placeholder_png())


class OfflineBrowser(QTextBrowser):
    """Read-only rendered HTML that never loads images, stylesheets or links."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.blocked_resources = []

    def loadResource(self, kind, url):
        self.blocked_resources.append(url.toString())
        return blocked_resource()


class CommentsViewer(QDialog):
    def __init__(self, title, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        note = QLabel('Shown exactly as returned; text cut short by the source stays cut short. '
                      f'{len(text or "")} characters' + (', HTML.' if has_markup(text) else ', plain text.'), self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tabs = QTabWidget(self)
        self.browser = OfflineBrowser(self.tabs)
        self.browser.setObjectName('comments:rendered')
        self.browser.setHtml(comment_fragment(text or ''))
        self.source = QPlainTextEdit(text or '', self.tabs)
        self.source.setObjectName('comments:source')
        self.source.setReadOnly(True)
        self.tabs.addTab(self.browser, 'Rendered')
        self.tabs.addTab(self.source, 'HTML source')
        layout.addWidget(self.tabs, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(620, 440)


class OfflineEditorWidget(EditorWidget):
    """Calibre's editor widget without resource loading: fetched comments may name
    remote, network-share or arbitrary local paths. Image tags are kept, drawn as a placeholder."""

    def loadResource(self, kind, name):
        return blocked_resource()

    def resize_image_at(self, cursor_pos):
        # Calibre's resize fits the loaded image's own size; the placeholder's would be wrong.
        info_dialog(self, 'Image not loaded', 'Images in comments are not loaded here, so their size '
                    'cannot be changed with this action. Set width and height in the HTML source tab instead.',
                    show=True)


class OfflineEditor(Editor):
    editor_class = OfflineEditorWidget


class CommentsEditorDialog(QDialog):
    """Calibre's own comments editor (as in the Edit metadata dialog) for Result.

    `changed_value()` is None when the user did not change the document, so an
    untouched round trip keeps the original string exactly.
    """

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Edit Result comments')
        layout = QVBoxLayout(self)
        self.editor = OfflineEditor(self)
        # Same conversion as gui2/metadata/basic_widgets.py CommentsEdit.current_val.
        self.editor.html = comments_to_html(text) if text and text.strip() else ''
        self.origin = self.editor.html
        layout.addWidget(self.editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(760, 520)

    def changed_value(self):
        html = self.editor.html
        return None if html == self.origin else html
