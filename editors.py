"""Comments viewer and editor. Adapter module: imports Calibre's GUI."""

from qt.core import (
    QByteArray, QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QTabWidget, QTextBrowser, QVBoxLayout, Qt,
)
from calibre.gui2.comments_editor import Editor, EditorWidget
from calibre.library.comments import comments_to_html

from .merge import comment_fragment
from .textutil import has_markup


# A transparent 1x1 PNG. Returning None would let QTextDocument fall back to
# reading local files and network shares itself.
BLOCKED_IMAGE = bytes.fromhex(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489'
    '0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082')


def blocked_resource():
    return QByteArray(BLOCKED_IMAGE)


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
    remote, network-share or arbitrary local paths. Image tags are kept, drawn blank."""

    def loadResource(self, kind, name):
        return blocked_resource()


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
