"""Comments preview, viewer and editor tests."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import (
    QApplication, QDialog, QDialogButtonBox, QEvent, QImage, QKeyEvent, QLabel, QMouseEvent, QPointF, QTextDocument,
    QTimer, QToolButton, QUrl, Qt, QWidget,
)
from calibre.db.legacy import LibraryDatabase
from calibre.ebooks.metadata.book.base import Metadata
from calibre.gui2 import Application

from support import model, module, textutil

pytestmark = pytest.mark.calibre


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

    def book_images(self):
        book = adapter.book_folder(self.db, self.book_id)
        self.assertEqual(book, os.path.join(self.db.new_api.backend.library_path,
                                            self.db.new_api.field_for('path', self.book_id).replace('/', os.sep)))
        os.makedirs(book, exist_ok=True)
        for path, size in ((Path(book, 'art.png'), (7, 5)), (Path(book, 'sub', 'deep.png'), (6, 4)),
                           (Path(book).parent / 'outside.png', (9, 9))):
            path.parent.mkdir(exist_ok=True)
            image = QImage(*size, QImage.Format.Format_RGB32)
            image.fill(0xff0000)
            self.assertTrue(image.save(str(path)))
        os.symlink(Path(book).parent / 'outside.png', Path(book, 'escape.png'))
        os.symlink(Path(book).parent, Path(book, 'up'))
        loaded = {'art.png': (7, 5), 'sub/deep.png': (6, 4), 'sub/../art.png': (7, 5),
                  QUrl.fromLocalFile(str(Path(book, 'art.png'))).toString(): (7, 5)}
        blocked = ('../outside.png', 'sub/../../outside.png', 'escape.png', 'up/outside.png',
                   QUrl.fromLocalFile(str(Path(book).parent / 'outside.png')).toString(),
                   'file://server/share/art.png', '//server/share/art.png', '\\\\server\\share\\art.png',
                   'https://example.invalid/art.png', 'missing.png')
        html = '<p>x' + ''.join(f'<img src="{url}">' for url in (*loaded, *blocked)) + '</p>'
        return book, html, loaded, blocked

    def assert_book_images(self, widget, loaded, blocked):
        for url, size in [*loaded.items(), *((u, editors.PLACEHOLDER_SIZE) for u in blocked)]:
            data = widget.document().resource(QTextDocument.ResourceType.ImageResource, QUrl(url))
            image = data if isinstance(data, QImage) else data.toImage() if hasattr(data, 'toImage') \
                else QImage.fromData(data)
            self.assertEqual((image.width(), image.height()), size, url)

    def test_viewer_and_editor_load_only_book_folder_images(self):
        book, html, loaded, blocked = self.book_images()
        viewer = editors.CommentsViewer('Goodreads comments', html, self.dialog, book)
        self.addCleanup(viewer.close)
        viewer.show()
        viewer.browser.grab()
        self.assert_book_images(viewer.browser, loaded, blocked)
        editor = editors.CommentsEditorDialog(html, self.dialog, book)
        self.addCleanup(editor.deleteLater)
        self.assert_book_images(editor.editor.editor, loaded, blocked)
        self.assertIsNone(editor.changed_value())
        self.assertEqual(editor.editor.html.count('<img'), len(loaded) + len(blocked))
        other = editors.CommentsViewer('No folder', html, self.dialog)
        self.addCleanup(other.close)
        self.assert_book_images(other.browser, {}, (*loaded, *blocked))

    def test_blocked_paths_never_touch_the_filesystem(self):
        book = adapter.book_folder(self.db, self.book_id)
        def forbidden(*args, **kw):
            raise AssertionError(args)
        with mock.patch('os.path.realpath', forbidden), mock.patch('os.path.isfile', forbidden), \
                mock.patch('os.path.getsize', forbidden), mock.patch('builtins.open', forbidden):
            for url in ('file://server/share/x.png', '//server/share/x.png', '\\\\server\\share\\x.png',
                        'https://example.invalid/x.png', 'smb://server/x.png', '../x.png', '/etc/passwd'):
                self.assertIsNone(editors.book_image(QTextDocument.ResourceType.ImageResource, QUrl(url), book), url)
            self.assertIsNone(editors.book_image(QTextDocument.ResourceType.StyleSheetResource, QUrl('a.css'), book))

    def test_change_size_never_uses_calibres_broken_action(self):
        book, _, _, _ = self.book_images()
        dialog = editors.CommentsEditorDialog('<p>x<img src="art.png" width="50" height="40"></p>', self.dialog, book)
        self.addCleanup(dialog.deleteLater)
        widget = dialog.editor.editor
        position = widget.first_image_replacement_char_position_for('art.png')
        shown, stock = [], []
        with mock.patch.object(editors, 'info_dialog', lambda *args, **kw: shown.append(args[1])), \
                mock.patch.object(editors.EditorWidget, 'resize_image_at', lambda self, pos: stock.append(pos)):
            widget.resize_image_at(position)
            dialog.editor.html = '<p>x<img src="https://example.invalid/art.png"></p>'
            widget.resize_image_at(widget.first_image_replacement_char_position_for('https://example.invalid/art.png'))
            self.assertEqual((shown, stock), (['Change size', 'Image not loaded'], []))

    def test_undecodable_book_file_is_not_retried_from_working_directory(self):
        book = adapter.book_folder(self.db, self.book_id)
        os.makedirs(book, exist_ok=True)
        Path(book, 'bad.png').write_bytes(b'not an image')
        with TemporaryDirectory() as cwd:
            image = QImage(8, 3, QImage.Format.Format_RGB32)
            image.fill(0xff0000)
            self.assertTrue(image.save(os.path.join(cwd, 'bad.png')))
            old = os.getcwd()
            os.chdir(cwd)
            try:  # back before the directory is removed: Windows cannot delete the working directory
                viewer = editors.CommentsViewer('Bad', '<p><img src="bad.png"></p>', self.dialog, book)
                self.addCleanup(viewer.close)
                viewer.show()
                viewer.browser.grab()
            finally:
                os.chdir(old)
            self.assert_book_images(viewer.browser, {}, ('bad.png',))
            self.assertEqual(viewer.browser.blocked_resources, ['bad.png'])

    def test_each_image_is_read_once(self):
        book, html, loaded, _ = self.book_images()
        viewer = editors.CommentsViewer('Goodreads comments', html, self.dialog, book)
        self.addCleanup(viewer.close)
        viewer.show()
        for width in (300, 500, 400):
            viewer.resize(width, 300)
            viewer.browser.grab()
        editor = editors.CommentsEditorDialog(html, self.dialog, book)
        self.addCleanup(editor.deleteLater)
        editor.show()
        for width in (300, 500, 400):
            editor.resize(width, 300)
            editor.grab()
        editor.reject()
        for reads in (viewer.browser.loaded_resources, editor.editor.editor.loaded_resources):
            self.assertEqual(sorted(reads), sorted(set(reads)))  # QTextDocument caches what it loaded
            self.assertEqual(set(reads), set(loaded))

    def test_preview_lines_keep_text_after_emoji(self):
        text = ' '.join(['\U0001F916 robot word'] * 30)
        lines = mergecells.elide_lines(text, self.grid.font(), 120).split('\n')
        self.assertEqual(len(lines), mergecells.PREVIEW_LINES)
        joined = ' '.join(line.rstrip('…') for line in lines)
        self.assertTrue(text.startswith(joined), (joined, text[:len(joined)]))
        self.assertTrue(all(line.strip() for line in lines))

    def test_elide_right_fallback_matches_qt(self):
        class BrokenMetrics:
            def elidedText(self, *args):
                raise TypeError("argument 2 has unexpected type 'TextElideMode'")

        metrics = self.grid.fontMetrics()
        exact_samples = ('', 'a', 'ab', 'abc', 'long label with several words',
                         'x\u0301 combining accent text', 'a&b && c')
        for text in exact_samples:
            maximum = metrics.horizontalAdvance(text) + 30
            for width in range(-2, maximum + 1):
                expected = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
                actual = mergecells.elide_right(text, BrokenMetrics(), width, self.grid.font())
                self.assertEqual(actual, expected, (text, width))

        float_metrics = mergecells.QFontMetricsF(self.grid.font())
        text = '\U0001F916 robot word \U0001F916 robot word'
        for width in range(-2, metrics.horizontalAdvance(text) + 30):
            actual = mergecells.elide_right(text, BrokenMetrics(), width, self.grid.font())
            if actual == text:
                self.assertLessEqual(float_metrics.horizontalAdvance(text), width)
            elif actual:
                self.assertTrue(actual.endswith('…'), (width, actual))
                self.assertLessEqual(float_metrics.horizontalAdvance(actual), width, (width, actual))
            else:
                self.assertLess(width, float_metrics.horizontalAdvance('…'))
        self.assertEqual(mergecells.elide_right('abc', metrics, 100, self.grid.font()), 'abc')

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
