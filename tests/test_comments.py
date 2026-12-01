"""M6 comments preview, viewer and editor. Run using calibre-debug -e with an isolated config and offscreen Qt."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import (
    QApplication, QDialog, QDialogButtonBox, QEvent, QImage, QKeyEvent, QLabel, QMouseEvent, QPointF, QTextDocument,
    QTimer, QToolButton, QUrl, Qt, QWidget,
)
from calibre.db.legacy import LibraryDatabase
from calibre.ebooks.metadata.book.base import Metadata
from calibre.gui2 import Application

from support import model, module, textutil


adapter = module('apply')
dialog_module = module('dialog')
editors = module('editors')
mergecells = module('mergecells')
fixtures = module('tests.fixtures')
ui = module('ui')

GOODREADS, FICTIONDB, GOOGLE = 'source:Goodreads', 'source:FictionDB', 'source:Google'
LONG = ('<p>In a corporate-dominated spacefaring future, planetary missions must be approved and supplied by '
        'the Company.</p><p>Exploratory teams are accompanied by Company-supplied security androids, for '
        'their own safety.</p><p>But in a society where contracts are awarded to the lowest bidder, safety '
        'isn’t a primary concern.</p>')


def click(widget, modifiers=Qt.KeyboardModifier.NoModifier):
    point = widget.rect().center()
    for event, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                           (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(widget, QMouseEvent(event, QPointF(point), QPointF(widget.mapToGlobal(point)),
                                                   Qt.MouseButton.LeftButton, buttons, modifiers))
    QApplication.processEvents()


def when_modal(callback):
    def run():
        dialog = QApplication.activeModalWidget()
        if dialog is None:
            QTimer.singleShot(10, run)
        else:
            callback(dialog)
    QTimer.singleShot(0, run)


def press_ok_later(action=None):
    def run(dialog):
        if action is not None:
            action(dialog)
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
    when_modal(run)


class CommentsTests(unittest.TestCase):
    def setUp(self):
        current, self.outcomes = fixtures.fixtures()
        self.outcomes[1].results[0].comments = LONG + '<p><img src="https://covers.example.invalid/x.jpg"></p>'
        library = TemporaryDirectory(prefix='m6-test-library-')
        self.addCleanup(library.cleanup)
        self.db = LibraryDatabase(library.name)
        self.addCleanup(self.db.close)
        mi = Metadata(current.title, current.authors)
        mi.comments = current.comments
        self.book_id = self.db.new_api.create_book_entry(mi)
        self.current = adapter.read_current(self.db, self.book_id)
        self.dialog = dialog_module.MetadataMergeDialog(self.current, self.outcomes)
        self.addCleanup(self.dialog.close)
        self.dialog.show()
        QApplication.processEvents()
        self.grid = self.dialog.grid
        self.state = self.dialog.state

    def cell(self, key):
        row, column = model.FIELDS.index('comments'), self.grid.column_keys.index(key) + 1
        self.grid.scrollToItem(self.grid.item(row, column))
        QApplication.processEvents()
        return self.grid.cellWidget(row, column)

    def control(self, key, name):
        control = self.cell(key).findChild(QWidget, name)
        self.assertIsNotNone(control, (key, name))
        return control

    def test_previews_badges_and_clamped_row(self):
        preview = self.control(GOODREADS, 'comments:value')
        lines = preview.text_label.text().split('\n')
        self.assertLessEqual(len(lines), mergecells.PREVIEW_LINES)
        self.assertTrue(lines[-1].endswith('…'))
        self.assertFalse(lines[-1].endswith('……'))
        self.assertLessEqual(preview.fontMetrics().horizontalAdvance(lines[-1]), preview.width() - 12)
        self.assertTrue(preview.label.startswith('In a corporate-dominated spacefaring future'))
        self.assertEqual(preview.label, textutil.comment_preview(self.state.value('comments', GOODREADS)))
        self.assertEqual(self.control(FICTIONDB, 'comments:value').text_label.text(), 'As a...')
        self.assertIsNone(self.cell(FICTIONDB).findChild(QLabel, 'comments:badge'))
        for key in (model.CURRENT, GOODREADS, GOOGLE, model.RESULT):
            self.assertEqual(self.control(key, 'comments:badge').text(), 'HTML')
        line = self.grid.fontMetrics().lineSpacing()
        height = self.grid.rowHeight(model.FIELDS.index('comments'))
        self.assertGreaterEqual(height, 3 * line)
        self.assertLess(height, 5 * line)
        cell = self.cell(GOODREADS)
        self.assertLessEqual(cell.body.sizeHint().height(), cell.scroll.viewport().height())

    def assert_blocked(self, widget):
        with TemporaryDirectory() as tmp:
            local = Path(tmp, 'real.png')
            image = QImage(7, 5, QImage.Format.Format_RGB32)
            image.fill(0xff0000)
            self.assertTrue(image.save(str(local)))
            for url in (QUrl.fromLocalFile(str(local)), QUrl('file://server/share/x.png'),
                        QUrl('https://example.invalid/x.png'), QUrl('x.png')):
                data = widget.document().resource(QTextDocument.ResourceType.ImageResource, url)
                image = data.toImage() if hasattr(data, 'toImage') else QImage.fromData(data)
                self.assertEqual((image.width(), image.height()), editors.PLACEHOLDER_SIZE, url.toString())
                self.assertGreater(image.pixelColor(0, image.height() // 2).alpha(), 0, url.toString())

    def test_change_size_explains_instead_of_resizing_placeholder(self):
        dialog = editors.CommentsEditorDialog('<p>x<img src="x.png" width="50" height="40"></p>', self.dialog)
        self.addCleanup(dialog.deleteLater)
        widget = dialog.editor.editor
        before = widget.html
        shown = []
        original = editors.info_dialog
        editors.info_dialog = lambda *args, **kw: shown.append(args[1])
        self.addCleanup(setattr, editors, 'info_dialog', original)
        widget.resize_image_at(2)
        self.assertEqual(shown, ['Image not loaded'])
        self.assertEqual(widget.html, before)
        self.assertIn('width="50"', before)

    def test_preview_lines_keep_text_after_emoji(self):
        text = ' '.join(['\U0001F916 robot word'] * 30)
        lines = mergecells.elide_lines(text, self.grid.font(), 120).split('\n')
        self.assertEqual(len(lines), mergecells.PREVIEW_LINES)
        joined = ' '.join(line.rstrip('…') for line in lines)
        self.assertTrue(text.startswith(joined), (joined, text[:len(joined)]))
        self.assertTrue(all(line.strip() for line in lines))

    def test_click_shift_click_and_plus_still_merge(self):
        click(self.control(FICTIONDB, 'comments:value'))
        self.assertEqual(self.state.value('comments', model.RESULT), 'As a...')
        self.assertTrue(self.control(FICTIONDB, 'comments:value').isChecked())
        click(self.control(GOOGLE, 'comments:value'), Qt.KeyboardModifier.ShiftModifier)
        click(self.control(model.CURRENT, 'comments:append'))
        self.assertEqual(self.state.value('comments', model.RESULT), '<p>As a...</p>\n<p><br></p>\n' +
                         self.state.value('comments', GOOGLE) + '\n<p><br></p>\n' + self.current.comments)
        self.assertEqual(textutil.comment_text(self.state.value('comments', model.RESULT)).split('\n')[0], 'As a...')

    def test_expand_shows_read_only_html_without_loading_resources(self):
        click(self.control(GOODREADS, 'comments:expand'))
        viewer = self.grid.comment_viewers[-1]
        self.addCleanup(viewer.close)
        self.assertEqual(viewer.windowTitle(), 'Goodreads comments')
        self.assertIsInstance(viewer.browser, editors.OfflineBrowser)
        self.assertTrue(viewer.browser.isReadOnly())
        self.assertFalse(viewer.browser.openLinks())
        self.assertIn('for their own safety.', viewer.browser.toPlainText())
        self.assertIn("isn’t a primary concern.", viewer.browser.toPlainText())
        self.assertEqual(viewer.source.toPlainText(), self.state.value('comments', GOODREADS))
        self.assertTrue(viewer.source.isReadOnly())
        viewer.browser.grab()
        url = 'https://covers.example.invalid/x.jpg'
        self.assertIn(url, viewer.browser.blocked_resources)
        self.assert_blocked(viewer.browser)
        click(self.control(FICTIONDB, 'comments:expand'))
        truncated = self.grid.comment_viewers[-1]
        self.addCleanup(truncated.close)
        self.assertEqual(truncated.browser.toPlainText(), 'As a...')
        self.assertIn('plain text', truncated.findChild(QLabel).text())
        self.assertIsNone(self.cell(model.RESULT).findChild(QToolButton, 'comments:append'))

    def test_calibre_editor_round_trips_html_to_library(self):
        from calibre.gui2.comments_editor import Editor

        press_ok_later()
        click(self.control(model.RESULT, 'comments:value'))
        self.assertEqual(self.state.value('comments', model.RESULT), self.current.comments)
        self.assertEqual(self.state.fields['comments'].selected_column, model.CURRENT)

        def edit(dialog):
            self.assertIsInstance(dialog.editor, Editor)
            self.assertIn('A murderous android', dialog.editor.editor.toPlainText())
            dialog.editor.tab = 'code'
            dialog.editor.code_edit.setPlainText('<p>Hand <b>edited</b> &amp; <i>kept</i></p><ul><li>one</li></ul>')
        press_ok_later(edit)
        click(self.control(model.RESULT, 'comments:value'))
        edited = self.state.value('comments', model.RESULT)
        self.assertTrue(self.state.fields['comments'].manual)
        # Calibre's editor normalises b/i to strong/em, as in the stock Edit metadata dialog.
        self.assertIn('<strong>edited</strong>', edited)
        self.assertIn('<em>kept</em>', edited)
        self.assertIn('<li>one</li>', edited)
        self.assertEqual(textutil.comment_text(edited), 'Hand edited & kept\none')

        reopened = editors.CommentsEditorDialog(edited, self.dialog)
        self.addCleanup(reopened.deleteLater)
        self.assertIsInstance(reopened.editor.editor, editors.OfflineEditorWidget)
        self.assert_blocked(reopened.editor.editor)
        self.assertEqual(reopened.editor.html, edited)
        self.assertIsNone(reopened.changed_value())
        reopened.editor.tab = 'code'
        QApplication.processEvents()
        self.assertIsNone(reopened.changed_value())

        def cancel(dialog):
            dialog.editor.tab = 'code'
            dialog.editor.code_edit.setPlainText('<p>discarded</p>')
            dialog.reject()
        when_modal(cancel)
        click(self.control(model.RESULT, 'comments:value'))
        self.assertEqual(self.state.value('comments', model.RESULT), edited)

        action = type('Action', (), {})()
        action.gui = type('Gui', (), {'current_db': self.db, 'iactions': {
            'Edit Metadata': type('E', (), {'refresh_books_after_metadata_edit': staticmethod(lambda ids: None)})()}})()
        ui.MetadataMergeAction.apply_review(action, self.dialog, self.db, self.book_id)
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(adapter.read_current(self.db, self.book_id).comments, edited)

    def test_enter_on_result_opens_editor_and_empty_result_is_editable(self):
        self.state.take_all(FICTIONDB)
        self.state.set_manual('comments', '')
        self.grid.render()
        self.assertEqual(self.control(model.RESULT, 'comments:value').label, 'Edit comments…')
        self.assertIsNone(self.cell(model.RESULT).findChild(QToolButton, 'comments:expand'))
        self.grid.setCurrentCell(model.FIELDS.index('comments'), self.grid.columnCount() - 1)
        self.grid.setFocus()
        press_ok_later(lambda dialog: dialog.editor.editor.setText('Typed'))
        QApplication.sendEvent(self.grid, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()
        self.assertEqual(textutil.comment_text(self.state.value('comments', model.RESULT)), 'Typed')


if __name__ == "__main__":
    import faulthandler
    faulthandler.dump_traceback_later(40, exit=True)
    app = QApplication.instance() or Application([])
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CommentsTests))
    raise SystemExit(not result.wasSuccessful())
