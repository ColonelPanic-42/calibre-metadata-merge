"""Comments viewer and editor. Adapter module: imports Calibre's GUI."""

import os

from qt.core import (
    QBuffer, QByteArray, QColor, QDialog, QDialogButtonBox, QIcon, QImage, QIODevice, QLabel, QPainter, QPen,
    QPlainTextEdit, QRectF, QTabWidget, QTextBrowser, QTextDocument, QUrl, QVBoxLayout, Qt,
)
from calibre.gui2 import info_dialog
from calibre.gui2.comments_editor import Editor, EditorWidget
from calibre.library.comments import comments_to_html

from .merge import comment_fragment
from .resources import book_image_path, inside
from .textutil import has_markup


# Fetched comments can name remote, network-share or local paths, so only images
# inside the book's own folder are loaded (see resources.py). Every other resource
# is drawn as this placeholder; returning None would let QTextDocument read local
# files and network shares itself.
PLACEHOLDER_SIZE = (140, 96)
PLACEHOLDER_TEXT = '[image]\nnot loaded'
MAX_IMAGE_BYTES = 32 * 1024 * 1024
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


def book_image(kind, url, book_dir):
    """Decoded QImage for `url` if it is an image file inside `book_dir`, else None.

    Decoding here matters: given bytes it cannot decode, QTextDocument retries the
    name itself, relative to the working directory.

    The lexical check runs first, so a blocked path is never resolved or opened."""
    if kind != QTextDocument.ResourceType.ImageResource:
        return None
    path = book_image_path(bytes(url.toEncoded()).decode('ascii', 'replace'), book_dir)
    if path is None:
        return None
    try:
        real, folder = os.path.realpath(path), os.path.realpath(book_dir)
        if not inside(real, folder) or not os.path.isfile(real) or os.path.getsize(real) > MAX_IMAGE_BYTES:
            return None
        with open(real, 'rb') as f:
            data = f.read()
    except (OSError, ValueError):
        return None
    image = QImage.fromData(data)
    return None if image.isNull() else image


class BookImages:
    """loadResource for comment widgets: book-folder images, a placeholder for everything else."""

    book_dir = None

    def loadResource(self, kind, url):
        image = book_image(kind, url, self.book_dir)
        if image is None:
            self.blocked_resources.append(url.toString())
            return blocked_resource()
        self.loaded_resources.append(url.toString())
        return image


class OfflineBrowser(BookImages, QTextBrowser):
    """Read-only rendered HTML: loads only book-folder images, never stylesheets or links."""

    def __init__(self, parent=None, book_dir=None):
        super().__init__(parent)
        self.book_dir = book_dir
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.blocked_resources, self.loaded_resources = [], []


class CommentsViewer(QDialog):
    def __init__(self, title, text, parent=None, book_dir=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        note = QLabel('Shown exactly as returned; text cut short by the source stays cut short. '
                      f'{len(text or "")} characters' + (', HTML.' if has_markup(text) else ', plain text.'), self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tabs = QTabWidget(self)
        self.browser = OfflineBrowser(self.tabs, book_dir)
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


class OfflineEditorWidget(BookImages, EditorWidget):
    """Calibre's editor widget loading only book-folder images: fetched comments may name
    remote, network-share or arbitrary local paths. Other image tags are kept, drawn as a placeholder."""

    def __init__(self, *args, **kwargs):
        self.blocked_resources, self.loaded_resources = [], []
        super().__init__(*args, **kwargs)

    def resize_image_at(self, cursor_pos):
        c = self.textCursor()
        c.setPosition(cursor_pos)
        fmt = c.charFormat()  # the image just before the position the context menu passes
        if fmt.isImageFormat() and book_image(QTextDocument.ResourceType.ImageResource,
                                              QUrl(fmt.toImageFormat().name()), self.book_dir) is not None:
            # Calibre 9.18.0's action reads the format of the character before the image,
            # so it does nothing or gives this image the previous image's source.
            info_dialog(self, 'Change size', "Calibre's Change size action does not work for images inside "
                        'text in this version. Set width and height in the HTML source tab instead.', show=True)
            return
        # Calibre's resize fits the loaded image's own size; the placeholder's would be wrong.
        info_dialog(self, 'Image not loaded', 'Only images in the book\'s own folder are loaded here, so '
                    'this image\'s size cannot be changed with this action. Set width and height in the HTML '
                    'source tab instead.',
                    show=True)


class OfflineEditor(Editor):
    editor_class = OfflineEditorWidget


class CommentsEditorDialog(QDialog):
    """Calibre's own comments editor (as in the Edit metadata dialog) for Result.

    `changed_value()` is None when the user did not change the document, so an
    untouched round trip keeps the original string exactly.
    """

    def __init__(self, text, parent=None, book_dir=None):
        super().__init__(parent)
        self.setWindowTitle('Edit Result comments')
        layout = QVBoxLayout(self)
        self.editor = OfflineEditor(self)
        self.editor.editor.book_dir = book_dir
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
