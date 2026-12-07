"""Tag, identifier and comments grid merge tests."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import QApplication, QDialog, QDialogButtonBox, QEvent, QKeyEvent, QMouseEvent, QPoint, QPointF, QTimer, QToolTip, Qt, QWidget
from calibre.gui2 import Application
from calibre.db.legacy import LibraryDatabase
from calibre.ebooks.metadata.book.base import Metadata

from support import model, module, textutil as model_text

pytestmark = pytest.mark.calibre


adapter = module('apply')
dialog_module = module('dialog')
fixtures = module('tests.fixtures')
ui = module('ui')

EXACT_TAG = 'Androids; Robots & Artificial Intelligences'


def click(widget, point=None, modifiers=Qt.KeyboardModifier.NoModifier):
    if point is None:
        point = widget.rect().center()
    button = Qt.MouseButton.LeftButton
    for event, buttons in ((QEvent.Type.MouseButtonPress, button),
                           (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(widget, QMouseEvent(
            event, QPointF(point), QPointF(widget.mapToGlobal(point)), button, buttons, modifiers))
    QApplication.processEvents()


class MergeGridTests(unittest.TestCase):
    def setUp(self):
        current, self.outcomes = fixtures.fixtures()
        self.outcomes[0].results[0].identifiers['isbn'] = '0-7653-9753-6'
        self.outcomes[1].results[0].identifiers['goodreads'] = 'alternate'
        library = TemporaryDirectory(prefix='m5-test-library-')
        self.addCleanup(library.cleanup)
        self.db = LibraryDatabase(library.name)
        self.addCleanup(self.db.close)
        mi = Metadata(current.title, current.authors)
        mi.tags, mi.comments = current.tags, current.comments
        mi.set_identifiers(current.identifiers)
        self.book_id = self.db.new_api.create_book_entry(mi)
        self.current = adapter.read_current(self.db, self.book_id)
        self.dialog = dialog_module.MetadataMergeDialog(self.current, self.outcomes)
        self.addCleanup(self.dialog.close)
        self.dialog.show()
        QApplication.processEvents()
        self.grid = self.dialog.grid

    def cell(self, field, key):
        row = model.FIELDS.index(field)
        column = self.grid.column_keys.index(key) + 1
        self.grid.scrollToItem(self.grid.item(row, column))
        QApplication.processEvents()
        return self.grid.cellWidget(row, column)

    def control(self, field, key, name):
        cell = self.cell(field, key)
        control = cell.findChild(QWidget, name)
        self.assertIsNotNone(control)
        if cell.body.isAncestorOf(control):
            cell.scroll.ensureWidgetVisible(control, 0, 0)
        QApplication.processEvents()
        return control

    def test_enter_on_focused_tag_chip_does_not_select_stale_grid_cell(self):
        google = 'source:Google'
        self.grid.setCurrentCell(model.FIELDS.index('title'), self.grid.column_keys.index(google) + 1)
        tag = self.control('tags', google, 'tag:' + EXACT_TAG)
        tag.setFocus()
        QApplication.processEvents()
        self.assertIs(QApplication.focusWidget(), tag)
        QApplication.sendEvent(tag, QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()
        self.assertEqual(self.dialog.state.value('title', model.RESULT), self.current.title)
        self.assertIn(EXACT_TAG, self.dialog.state.value('tags', model.RESULT))

    def test_shift_enter_on_focused_comment_appends(self):
        goodreads = 'source:Goodreads'
        chip = self.control('comments', goodreads, 'comments:value')
        chip.setFocus()
        QApplication.processEvents()
        self.assertIs(QApplication.focusWidget(), chip)
        QApplication.sendEvent(chip, QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier))
        QApplication.processEvents()
        self.assertEqual(self.dialog.state.value('comments', model.RESULT),
                         self.current.comments + '\n<p><br></p>\n' + self.outcomes[1].results[0].comments)

    def test_auto_repeated_shift_enter_does_not_append_comments(self):
        goodreads = 'source:Goodreads'
        chip = self.control('comments', goodreads, 'comments:value')
        self.grid.setCurrentCell(model.FIELDS.index('comments'), self.grid.column_keys.index(goodreads) + 1)
        for target in (chip, self.grid):
            with self.subTest(target=type(target).__name__):
                target.setFocus()
                QApplication.processEvents()
                self.assertIs(QApplication.focusWidget(), target)
                QApplication.sendEvent(target, QKeyEvent(
                    QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier, '', True))
                QApplication.processEvents()
                self.assertEqual(self.dialog.state.value('comments', model.RESULT), self.current.comments)

    def test_chips_and_comments_apply_only_changed_fields_to_library(self):
        google, goodreads, fictiondb = 'source:Google', 'source:Goodreads', 'source:FictionDB'
        tag = self.control('tags', google, 'tag:' + EXACT_TAG)
        self.assertFalse(tag.isChecked())
        click(tag)
        self.assertTrue(self.control('tags', google, 'tag:' + EXACT_TAG).isChecked())
        click(self.control('tags', google, 'tag:Science Fiction'))
        click(self.control('tags', goodreads, 'tag:Fantasy'))
        self.assertEqual(self.dialog.state.value('tags', model.RESULT), ['Speculative Fiction', EXACT_TAG, 'Fantasy'])

        conflict = self.control('identifiers', goodreads, 'identifier:goodreads')
        self.assertFalse(conflict.icon().isNull())
        self.assertIn('33387769', conflict.toolTip())
        click(conflict)
        self.assertTrue(self.control('identifiers', model.RESULT, 'identifier:goodreads').isChecked())
        click(self.control('identifiers', model.RESULT, 'identifier:amazon'))

        click(self.control('comments', fictiondb, 'comments:value'))
        click(self.control('comments', goodreads, 'comments:value'), modifiers=Qt.KeyboardModifier.ShiftModifier)
        click(self.control('comments', google, 'comments:append'))
        comments = self.dialog.state.value('comments', model.RESULT)
        self.assertEqual(comments, '<p>As a...</p>\n<p><br></p>\n' + self.outcomes[1].results[0].comments
                         + '\n<p><br></p>\n' + self.outcomes[2].results[0].comments)
        refresh = Mock()
        action = SimpleNamespace(gui=SimpleNamespace(current_db=self.db, iactions={
            'Edit Metadata': SimpleNamespace(refresh_books_after_metadata_edit=refresh)}))
        self.dialog.apply_requested.connect(lambda:
            ui.MetadataMergeAction.apply_review(action, self.dialog, self.db, self.book_id))
        with patch.object(self.db.new_api, 'set_field', wraps=self.db.new_api.set_field) as setter:
            click(self.dialog.apply_next)
        self.assertEqual([call.args[0] for call in setter.call_args_list], ['tags', 'identifiers', 'comments'])
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        refresh.assert_called_once_with([self.book_id])
        stored = adapter.read_current(self.db, self.book_id)
        self.assertEqual(set(stored.tags), {'Speculative Fiction', EXACT_TAG, 'Fantasy'})
        self.assertEqual(stored.identifiers, {k: 'alternate' if k == 'goodreads' else v
                                              for k, v in self.current.identifiers.items() if k != 'amazon'})
        self.assertEqual(stored.comments, comments)

    def test_tag_background_header_and_manual_comments(self):
        google, fictiondb = 'source:Google', 'source:FictionDB'
        click(self.cell('tags', google).body, QPoint(1, 1))
        self.assertEqual(self.dialog.state.value('tags', model.RESULT), self.dialog.state.value('tags', google))
        header = self.grid.horizontalHeader()
        col = self.grid.column_keys.index(fictiondb) + 1
        click(header.viewport(), QPoint(header.sectionViewportPosition(col) + 12, 8))
        self.assertEqual(self.dialog.state.value('tags', model.RESULT), self.dialog.state.value('tags', fictiondb))
        self.assertEqual(self.dialog.state.value('comments', model.RESULT), 'As a...')
        self.assertIn('fictiondb', self.dialog.state.value('identifiers', model.RESULT))

        def finish_edit():
            editor_dialog = QApplication.activeModalWidget()
            editor_dialog.editor.tab = 'code'
            editor_dialog.editor.code_edit.setPlainText('<p>First</p>\n<p>Second</p>')
            editor_dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

        control = self.control('comments', model.RESULT, 'comments:value')
        QTimer.singleShot(0, finish_edit)
        click(control)
        self.assertEqual(model_text.comment_text(self.dialog.state.value('comments', model.RESULT)), 'First\nSecond')
        self.assertTrue(self.dialog.state.fields['comments'].manual)

    def test_accepting_untouched_comments_preserves_nonbreaking_spaces(self):
        goodreads = 'source:Goodreads'
        original = '<p>In a corporate-dominated\u00a0spacefaring future...</p>'
        self.outcomes[1].results[0].comments = original
        self.dialog.state.select('comments', goodreads)
        self.grid.render()

        def accept():
            editor_dialog = QApplication.activeModalWidget()
            editor_dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

        control = self.control('comments', model.RESULT, 'comments:value')
        QTimer.singleShot(0, accept)
        click(control)
        self.assertEqual(self.dialog.state.value('comments', model.RESULT), original)
        self.assertEqual(self.dialog.state.fields['comments'].selected_column, goodreads)

    def submit(self, field, text, repeat=False):
        editor = self.control(field, model.RESULT, 'add:' + field)
        self.assertTrue(editor.isVisible())
        editor.setText(text)
        editor.setFocus()
        QApplication.sendEvent(editor, QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, '', repeat))
        QApplication.processEvents()
        return self.control(field, model.RESULT, 'add:' + field)

    def test_manual_tag_entry_selects_source_chip_and_removes_from_result(self):
        goodreads = 'source:Goodreads'
        self.grid.setCurrentCell(model.FIELDS.index('title'), self.grid.column_keys.index('source:Google') + 1)
        requested = Mock()
        self.dialog.apply_requested.connect(requested)
        self.assertFalse(self.control('tags', goodreads, 'tag:Fantasy').isChecked())
        self.assertEqual(self.submit('tags', 'fantasy, New Tag, SCIENCE FICTION').text(), '')
        self.assertTrue(self.control('tags', goodreads, 'tag:Fantasy').isChecked())
        self.assertEqual(self.submit('tags', 'FANTASY').text(), '')
        self.assertEqual(self.dialog.state.value('tags', model.RESULT), [*self.current.tags, 'fantasy', 'New Tag'])
        self.assertEqual(self.submit('tags', 'ignored', repeat=True).text(), 'ignored')
        self.grid.render()
        self.assertEqual(self.control('tags', model.RESULT, 'add:tags').text(), 'ignored')
        click(self.control('tags', model.RESULT, 'tag:fantasy'))
        self.assertFalse(self.control('tags', goodreads, 'tag:Fantasy').isChecked())
        self.assertEqual(self.dialog.state.value('title', model.RESULT), self.current.title)
        requested.assert_not_called()

    def test_manual_identifiers_select_matching_chips_and_flag_conflicts(self):
        fictiondb = 'source:FictionDB'
        isbn = self.control('identifiers', fictiondb, 'identifier:isbn')
        self.assertEqual(isbn.accessibleName(), 'isbn:9780765397539')
        self.assertTrue(isbn.isChecked())
        self.assertTrue(isbn.icon().isNull())
        fictiondb_value = self.outcomes[0].results[0].identifiers['fictiondb']
        self.assertEqual(self.submit('identifiers', f'fictiondb:{fictiondb_value}').text(), '')
        self.assertEqual(self.submit('identifiers', 'goodreads:typed,with comma').text(), '')
        self.assertEqual(self.dialog.state.value('identifiers', model.RESULT)['goodreads'], 'typed,with comma')
        self.assertTrue(self.control('identifiers', fictiondb, 'identifier:fictiondb').isChecked())
        for column in ('source:Goodreads', model.RESULT):
            self.assertFalse(self.control('identifiers', column, 'identifier:goodreads').icon().isNull())
        with patch.object(QToolTip, 'showText') as show_error:
            self.assertEqual(self.submit('identifiers', 'untouched, bad').text(), 'untouched, bad')
        show_error.assert_called_once()
        self.assertIn('key:value', show_error.call_args.args[1])
        self.assertNotIn('untouched', self.dialog.state.value('identifiers', model.RESULT))
        self.assertEqual(self.submit('identifiers', 'isbn:0-7653-9753-6').text(), '')
        self.assertEqual(self.dialog.state.value('identifiers', model.RESULT)['isbn'], '9780765397539')
        click(self.control('identifiers', model.RESULT, 'identifier:goodreads'))
        self.assertNotIn('goodreads', self.dialog.state.value('identifiers', model.RESULT))

    def test_apply_focuses_rejected_or_unsubmitted_chip_entries(self):
        requested = Mock()
        self.dialog.apply_requested.connect(requested)
        with patch.object(QToolTip, 'showText') as show_error:
            identifiers = self.submit('identifiers', 'no colon')
            click(self.dialog.apply_next)
            self.assertEqual(show_error.call_count, 2)
            self.assertIn('key:value', show_error.call_args.args[1])
            self.assertIs(QApplication.focusWidget(), identifiers)
            self.assertEqual(identifiers.text(), 'no colon')
            requested.assert_not_called()
            identifiers.clear()

            tags = self.control('tags', model.RESULT, 'add:tags')
            tags.setText('draft tag')
            click(self.dialog.apply_next)
            self.assertIn('Press Enter', show_error.call_args.args[1])
            self.assertIs(QApplication.focusWidget(), tags)
            self.assertEqual(tags.text(), 'draft tag')
            self.assertNotIn('draft tag', self.dialog.state.value('tags', model.RESULT))
            requested.assert_not_called()
        tags.clear()
        click(self.dialog.apply_next)
        requested.assert_called_once_with()


if __name__ == '__main__':
    # Calibre's comments editor needs calibre.gui2.Application (theme helpers).
    app = QApplication.instance() or Application([])
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(MergeGridTests))
    raise SystemExit(not result.wasSuccessful())
