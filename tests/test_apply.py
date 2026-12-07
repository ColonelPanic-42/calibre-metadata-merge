"""Apply planner/action integration tests."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import QAbstractItemDelegate, QApplication, QDialog, QImage, Qt
from calibre.db.legacy import LibraryDatabase
from calibre.gui2.actions.edit_metadata import EditMetadataAction
from calibre.ebooks.metadata import author_to_author_sort, title_sort
from calibre.ebooks.metadata.book.base import Metadata
from calibre.utils.img import Canvas

from support import model, module

pytestmark = pytest.mark.calibre


adapter = module('apply')
planner = module('applyplan')
ui = module('ui')
dialog_module = module('dialog')
fixtures = module('tests.fixtures')
grid_tests = module('tests.test_grid')


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix='m3-test-library-', dir=Path.home() / 'calibre-dev')
        self.db = LibraryDatabase(self.directory.name)
        mi = Metadata('Original title', ['Jane Doe'])
        mi.series, mi.series_index = 'Original series', 2.0
        mi.publisher, mi.rating, mi.languages = 'Original publisher', 8, ['eng']
        mi.pubdate = fixtures.date('2017-05-01T00:00:00+10:00')
        mi.tags, mi.comments = ['Keep tag'], '<p>Keep comments</p>'
        mi.set_identifiers({'isbn': '9780765397539'})
        self.book_id = self.db.new_api.create_book_entry(mi)
        self.current = adapter.read_current(self.db, self.book_id)

    def tearDown(self):
        QApplication.processEvents()
        self.db.close()
        self.directory.cleanup()

    def test_apply_changed_fields_sorts_and_no_unrelated_writes(self):
        date = fixtures.date('2018-05-02T07:00:00+00:00')
        result = dict(title='The New Title', authors=['John Smith'], series=('New series', 3.5),
                      publisher='New publisher', pubdate=date, rating=4.9, languages=['fra'])
        writes = planner.plan_writes(self.current, result)
        with patch.object(self.db.new_api, 'set_field', wraps=self.db.new_api.set_field) as setter:
            written = adapter.apply_plan(self.db, self.book_id, writes)
        expected = ['title', 'authors', 'series', 'series_index', 'publisher', 'pubdate', 'rating', 'languages']
        self.assertEqual(written, expected)
        self.assertEqual([call.args[0] for call in setter.call_args_list], expected)
        mi = self.db.new_api.get_metadata(self.book_id)
        self.assertEqual((mi.title, mi.authors), ('The New Title', ['John Smith']))
        self.assertEqual((mi.series, mi.series_index), ('New series', 3.5))
        self.assertEqual((mi.publisher, mi.rating, mi.languages), ('New publisher', 9, ['fra']))
        self.assertEqual(mi.pubdate, date)
        self.assertEqual(mi.title_sort, title_sort('The New Title'))
        self.assertEqual(mi.author_sort, author_to_author_sort('John Smith'))
        self.assertEqual((mi.tags, mi.comments), (['Keep tag'], '<p>Keep comments</p>'))
        self.assertEqual(mi.get_identifiers(), {'isbn': '9780765397539'})

    def test_unchanged_fields_and_empty_plan_never_written(self):
        result = {field: model.field_value(self.current, field) for field in model.FIELDS}
        result['publisher'] = 'Only publisher changed'
        with patch.object(self.db.new_api, 'set_field', wraps=self.db.new_api.set_field) as setter:
            self.assertEqual(adapter.apply_plan(self.db, self.book_id, planner.plan_writes(self.current, result)), ['publisher'])
            self.assertEqual(setter.call_count, 1)
            setter.assert_called_with('publisher', {self.book_id: 'Only publisher changed'})
            setter.reset_mock()
            self.assertEqual(adapter.apply_plan(self.db, self.book_id, []), [])
            setter.assert_not_called()

    def test_clear_optional_fields_and_index_only(self):
        writes = planner.plan_writes(self.current, {'series': ('Original series', 4.0)})
        adapter.apply_plan(self.db, self.book_id, writes)
        self.assertEqual(self.db.new_api.get_metadata(self.book_id).series_index, 4.0)
        writes = planner.plan_writes(adapter.read_current(self.db, self.book_id),
                                    dict(series=(None, None), publisher=None, rating=None, pubdate=None, languages=[]))
        adapter.apply_plan(self.db, self.book_id, writes)
        current = adapter.read_current(self.db, self.book_id)
        self.assertIsNone(current.series)
        self.assertIsNone(current.publisher)
        self.assertIsNone(current.rating)
        self.assertIsNone(current.pubdate)
        self.assertEqual(current.languages, [])

    def test_selected_cover_write_and_stored_image(self):
        self.assertIsNone(adapter.read_cover(self.db, self.book_id))
        data = Canvas(240, 360, '#285078').export()
        cover = model.CoverResult('Cover source', 240, 360, 'jpeg', data)
        writes = planner.plan_writes(self.current, {}, selected_cover=cover)
        with patch.object(self.db.new_api, 'set_cover', wraps=self.db.new_api.set_cover) as setter:
            self.assertEqual(adapter.apply_plan(self.db, self.book_id, writes), ['cover'])
            setter.assert_called_once_with({self.book_id: data})
        stored = QImage.fromData(adapter.read_cover(self.db, self.book_id))
        self.assertEqual((stored.width(), stored.height()), (240, 360))
        color = stored.pixelColor(100, 100)
        self.assertLess(abs(color.red() - 40) + abs(color.green() - 80) + abs(color.blue() - 120), 10)

    def test_unselected_cover_is_untouched(self):
        self.db.new_api.set_cover({self.book_id: Canvas(80, 120).export()})
        original = adapter.read_cover(self.db, self.book_id)
        with patch.object(self.db.new_api, 'set_cover') as setter:
            adapter.apply_plan(self.db, self.book_id, planner.plan_writes(self.current, {'publisher': 'Changed'}))
            adapter.apply_plan(self.db, self.book_id, planner.plan_writes(self.current, {}))
            setter.assert_not_called()
        self.assertEqual(adapter.read_cover(self.db, self.book_id), original)

    def review(self):
        dialog = dialog_module.MetadataMergeDialog(self.current)
        view = Mock()
        view.currentIndex.return_value.row.return_value = 3
        gui = SimpleNamespace(current_db=self.db, library_view=view,
                              tags_view=Mock(), refresh_cover_browser=Mock())
        refresh = Mock(side_effect=lambda ids: EditMetadataAction.refresh_books_after_metadata_edit(
            SimpleNamespace(gui=gui), ids))
        gui.iactions = {'Edit Metadata': SimpleNamespace(refresh_books_after_metadata_edit=refresh)}
        action = SimpleNamespace(gui=gui)
        dialog.apply_requested.connect(lambda: ui.MetadataMergeAction.apply_review(action, dialog, self.db, self.book_id))
        dialog.show()
        QApplication.processEvents()
        self.addCleanup(dialog.close)
        return dialog, view, action

    def test_dialog_apply_refreshes_row_and_details_then_closes(self):
        dialog, view, action = self.review()
        dialog.state.set_manual('publisher', 'Applied through dialog')
        quickview = Mock()
        with patch('calibre.gui2.actions.edit_metadata.get_quickview_action_plugin', return_value=quickview):
            dialog.apply_next.click()
        self.assertEqual(self.db.new_api.get_metadata(self.book_id).publisher, 'Applied through dialog')
        view.model.return_value.refresh_ids.assert_called_once_with([self.book_id])
        view.model.return_value.current_changed.assert_called_once_with(view.currentIndex(), view.currentIndex())
        action.gui.tags_view.recount_after_metadata_edit.assert_called_once_with()
        action.gui.refresh_cover_browser.assert_called_once_with()
        quickview.refresh_quickview.assert_called_once_with(view.currentIndex())
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertTrue(dialog.closed)
        self.assertTrue(dialog.abort.is_set())

    def test_empty_plan_closes_without_writes_or_refresh(self):
        dialog, view, action = self.review()
        with patch.object(self.db.new_api, 'set_field') as setter:
            dialog.apply_next.click()
            setter.assert_not_called()
        view.model.return_value.refresh_ids.assert_not_called()
        action.gui.tags_view.recount_after_metadata_edit.assert_not_called()
        action.gui.refresh_cover_browser.assert_not_called()
        action.gui.iactions['Edit Metadata'].refresh_books_after_metadata_edit.assert_not_called()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_dialog_identifier_changes_preserve_live_changes_to_untouched_keys(self):
        initial = {'isbn': 'old', 'google': 'old', 'amazon': 'old', 'goodreads': 'old'}
        db = self.db.new_api
        db.set_field('identifiers', {self.book_id: initial})
        self.current = adapter.read_current(self.db, self.book_id)
        dialog, _, _ = self.review()
        dialog.state.add_identifier('isbn', 'chosen')
        dialog.state.add_identifier('fictiondb', 'added')
        dialog.state.remove_identifier('amazon')
        db.set_field('identifiers', {self.book_id: {
            'isbn': 'concurrent', 'google': 'new', 'amazon': 'new', 'wikidata': 'Q42'}})
        dialog.apply_next.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(db.field_for('identifiers', self.book_id), {
            'isbn': 'chosen', 'google': 'new', 'wikidata': 'Q42', 'fictiondb': 'added'})

    def test_dialog_cover_only_apply_refreshes_cover_browser(self):
        dialog, _, action = self.review()
        cover = model.CoverResult('Cover source', 240, 360, 'jpeg', Canvas(240, 360).export())
        dialog.add_cover(cover)
        dialog.covers.setCurrentRow(1)
        with patch.object(self.db.new_api, 'set_field') as fields:
            dialog.apply_next.click()
            fields.assert_not_called()
        action.gui.refresh_cover_browser.assert_called_once_with()
        action.gui.tags_view.recount_after_metadata_edit.assert_called_once_with()
        stored = QImage.fromData(adapter.read_cover(self.db, self.book_id))
        self.assertEqual((stored.width(), stored.height()), (240, 360))
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_invalid_required_values_keep_dialog_open(self):
        for field, value in [('title', ''), ('authors', [])]:
            dialog, view, action = self.review()
            dialog.state.set_manual(field, value)
            with patch.object(ui, 'error_dialog') as error, patch.object(self.db.new_api, 'set_field') as setter:
                dialog.apply_next.click()
                error.assert_called_once()
                setter.assert_not_called()
            self.assertTrue(dialog.isVisible())
            view.model.return_value.refresh_ids.assert_not_called()
            action.gui.tags_view.recount_after_metadata_edit.assert_not_called()
            dialog.close()

    def test_apply_commits_open_result_editor(self):
        dialog, _, _ = self.review()
        dialog.grid.setCurrentCell(model.FIELDS.index('publisher'), 2)
        grid_tests.key(dialog.grid, Qt.Key.Key_F2)
        dialog.grid.active_editor.setText('Unfinished edit applied')
        dialog.request_apply()
        self.assertEqual(self.db.new_api.get_metadata(self.book_id).publisher, 'Unfinished edit applied')
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_focus_loss_invalid_edit_blocks_apply_and_keeps_text(self):
        for field, invalid, valid in [('rating', '9', '3.5'), ('pubdate', 'not a date', '2018-01-01')]:
            with self.subTest(field=field):
                dialog, view, _ = self.review()
                dialog.state.set_manual('publisher', 'Must not be applied yet')
                row = model.FIELDS.index(field)
                grid = dialog.grid
                grid.setCurrentCell(row, 2)
                grid_tests.key(grid, Qt.Key.Key_F2)
                editor = grid.active_editor
                editor.setText(invalid)
                grid.itemDelegate().setModelData(editor, grid.model(), grid.currentIndex())
                grid.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)
                self.assertIsNone(grid.active_editor)
                with patch.object(self.db.new_api, 'set_field') as setter:
                    dialog.apply_next.click()
                    setter.assert_not_called()
                self.assertTrue(dialog.isVisible())
                self.assertEqual(grid.active_editor.text(), invalid)
                self.assertTrue(grid.currentItem().toolTip())
                view.model.return_value.refresh_ids.assert_not_called()
                grid.active_editor.setText(valid)
                dialog.request_apply()
                self.assertFalse(grid.invalid_edits)
                self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_changed_library_keeps_review_open_and_write_error_closes_it(self):
        dialog, view, action = self.review()
        dialog.state.set_manual('publisher', 'New publisher')
        action.gui.current_db = object()
        with patch.object(ui, 'error_dialog') as error, patch.object(self.db.new_api, 'set_field') as setter:
            dialog.apply_next.click()
            error.assert_called_once()
            setter.assert_not_called()
        action.gui.current_db = self.db
        with patch.object(ui, 'error_dialog') as error, patch.object(self.db.new_api, 'set_field', side_effect=OSError('read only')):
            dialog.apply_next.click()
            error.assert_called_once()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        action.gui.iactions['Edit Metadata'].refresh_books_after_metadata_edit.assert_called_once_with([self.book_id])


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ApplyTests))
    raise SystemExit(not result.wasSuccessful())
