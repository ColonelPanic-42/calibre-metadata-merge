"""Run with TZ=Australia/Brisbane QT_QPA_PLATFORM=offscreen calibre-debug -e tests/test_grid.py."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ['TZ'] = 'Australia/Brisbane'
time.tzset()
sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import QApplication, QEvent, QKeyEvent, QLineEdit, QPalette, Qt
from calibre.db.legacy import LibraryDatabase
from calibre.ebooks.metadata.book.base import Metadata
from calibre.utils.date import as_local_time, format_date, UNDEFINED_DATE
from calibre.utils.localization import calibre_langcode_to_name

from support import model, module, textutil


dialog_module = module('dialog')
adapter = module('apply')
ui = module('ui')
fixture_data = module('tests.fixtures')
EVIDENCE = Path.home() / 'calibre-dev' / 'evidence'


def key(widget, code):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, code, Qt.KeyboardModifier.NoModifier))
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyRelease, code, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    QApplication.processEvents()


class GridTests(unittest.TestCase):
    def setUp(self):
        self.current, self.outcomes = fixture_data.fixtures()
        self.dialog = dialog_module.MetadataMergeDialog(self.current, self.outcomes,
                                                        lang_name=calibre_langcode_to_name)
        self.dialog.show()
        QApplication.processEvents()
        self.grid = self.dialog.grid

    def tearDown(self):
        self.dialog.close()
        QApplication.processEvents()

    def edit(self, field, text, trigger=Qt.Key.Key_Return):
        row = model.FIELDS.index(field)
        self.grid.setCurrentCell(row, self.grid.columnCount() - 1)
        key(self.grid, trigger)
        editor = next((editor for editor in self.grid.findChildren(QLineEdit) if editor.isVisible()), None)
        self.assertIsNotNone(editor)
        self.assertTrue(editor.isVisible())
        editor.setText(text)
        key(editor, Qt.Key.Key_Return)

    def test_columns_selection_keyboard_and_headers(self):
        self.assertEqual([self.grid.horizontalHeaderItem(i).text() for i in range(self.grid.columnCount())],
                         ['Field', 'Current', 'FictionDB', 'Goodreads', 'Google', 'Result'])
        self.assertFalse(self.grid.item(3, 2).flags() & Qt.ItemFlag.ItemIsSelectable)
        self.assertEqual(self.grid.item(3, 2).text(), '—')
        self.assertEqual(self.grid.item(0, 3).foreground().color(),
                         self.grid.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
        changed = []
        self.grid.changed.connect(lambda: changed.append(True))
        self.grid.cellClicked.emit(0, 4)
        self.assertEqual(self.dialog.state.fields['title'].value, 'All Systems Red: The Murderbot Diaries')
        self.assertTrue(self.dialog.state.cell_state('title', 'source:Google').is_selected)
        self.assertEqual(self.grid.item(0, 4).background().color(), self.grid.palette().color(QPalette.ColorRole.Highlight))
        self.grid.setCurrentCell(2, 2)
        key(self.grid, Qt.Key.Key_Return)
        self.assertEqual(self.dialog.state.fields['series'].value, ('Murderbot Diaries', 1.0))
        key(self.grid, Qt.Key.Key_Down)
        self.assertNotEqual(self.grid.currentRow(), 2)
        self.grid.horizontalHeader().sectionClicked.emit(3)
        self.assertEqual(self.dialog.state.fields['publisher'].value, 'Tor.com')
        self.assertEqual(self.dialog.state.fields['rating'].value, 4.1)
        self.grid.horizontalHeader().sectionClicked.emit(1)
        self.assertTrue(all(v.selected_column == model.CURRENT for v in self.dialog.state.fields.values()))
        self.assertGreater(len(changed), 0)

    def test_manual_edit_invalid_and_empty(self):
        self.edit('publisher', 'Manual press', Qt.Key.Key_F2)
        self.assertEqual(self.dialog.state.fields['publisher'].value, 'Manual press')
        self.assertTrue(self.dialog.state.fields['publisher'].manual)
        self.assertTrue(self.grid.item(3, 5).font().italic())
        self.edit('rating', '9')
        self.assertEqual(self.dialog.state.fields['rating'].value, 4.0)
        self.assertFalse(self.dialog.state.fields['rating'].manual)
        self.assertIn('between 0 and 5', self.grid.item(5, 5).toolTip())
        self.edit('rating', '4.1')
        self.assertEqual(self.dialog.state.fields['rating'].value, 4.1)
        self.assertEqual(self.grid.item(5, 5).text(), '4 ★')
        self.edit('publisher', '')
        self.assertIsNone(self.dialog.state.fields['publisher'].value)
        self.assertEqual(self.grid.item(3, 5).text(), '—')
        self.grid.horizontalHeader().sectionClicked.emit(1)
        self.assertFalse(self.dialog.state.fields['publisher'].manual)

    def test_progress_and_signal_delivery_abort(self):
        dialog = dialog_module.MetadataMergeDialog(self.current, total_sources=2)
        signals = ui.FetchSignals()
        signals.outcome.connect(dialog.add_outcome)
        dialog.state.set_manual('title', 'Manual title')
        thread = Thread(target=lambda: signals.outcome.emit(self.outcomes[0]))
        thread.start()
        thread.join()
        QApplication.processEvents()
        self.assertEqual(dialog.state.fields['title'].value, 'Manual title')
        self.assertEqual(len(dialog.state.columns), 3)
        self.assertIn('1 of 2', dialog.status.text())
        dialog.add_outcome(self.outcomes[5])
        self.assertIn('HTTP 403', dialog.chips.text())
        self.assertIn('Finished 2', dialog.status.text())
        self.assertTrue(dialog.apply_next.isEnabled())
        self.assertFalse(dialog.previous.isEnabled())
        dialog.reject()
        self.assertTrue(dialog.abort.is_set())
        dialog.add_outcome(self.outcomes[1])
        self.assertEqual(len(dialog.state.columns), 3)

    def test_no_selection(self):
        fake = SimpleNamespace(dialogs=set(), gui=SimpleNamespace(library_view=SimpleNamespace(get_selected_ids=lambda: [])))
        fake.gui.current_view = lambda: fake.gui.library_view
        with patch.object(ui, 'info_dialog') as info, patch.object(ui, 'read_current') as read:
            ui.MetadataMergeAction.show_dialog(fake)
            info.assert_called_once()
            read.assert_not_called()

    def test_device_view_is_rejected(self):
        library = SimpleNamespace(get_selected_ids=lambda: [1])
        fake = SimpleNamespace(gui=SimpleNamespace(library_view=library, current_view=lambda: object()))
        with patch.object(ui, 'info_dialog') as info, patch.object(ui, 'read_current') as read, patch.object(ui, 'Thread') as thread:
            ui.MetadataMergeAction.show_dialog(fake)
            info.assert_called_once()
            read.assert_not_called()
            thread.assert_not_called()
        self.assertEqual(ui.MetadataMergeAction.dont_add_to,
                         {'toolbar-device', 'context-menu-device', 'menubar-device'})

    def test_existing_review_is_activated_without_fetch(self):
        self.dialog.book_id = 7
        self.dialog.db = db = object()
        library = SimpleNamespace(get_selected_ids=lambda: [7])
        fake = SimpleNamespace(dialogs={self.dialog},
                               gui=SimpleNamespace(library_view=library, current_view=lambda: library, current_db=db))
        with patch.object(self.dialog, 'raise_') as raise_dialog, patch.object(self.dialog, 'activateWindow') as activate, \
                patch.object(ui, 'read_current') as read, patch.object(ui, 'Thread') as thread, \
                patch.object(ui, 'update_sources') as update, patch.object(ui, 'info_dialog') as info:
            ui.MetadataMergeAction.show_dialog(fake)
            ui.MetadataMergeAction.show_dialog(fake)
            self.assertEqual(raise_dialog.call_count, 2)
            self.assertEqual(activate.call_count, 2)
            read.assert_not_called()
            thread.assert_not_called()
            update.assert_not_called()
            info.assert_not_called()
            library.get_selected_ids = lambda: [8]
            ui.MetadataMergeAction.show_dialog(fake)
            self.assertEqual(raise_dialog.call_count, 3)
            self.assertEqual(activate.call_count, 3)
            info.assert_called_once_with(fake.gui, 'Metadata Merge',
                                         'Finish or cancel the open review first.', show=True)
            read.assert_not_called()
            thread.assert_not_called()

    def test_progress_does_not_replace_unfinished_editor(self):
        for finish in (Qt.Key.Key_Return, Qt.Key.Key_Escape):
            with self.subTest(finish=finish):
                dialog = dialog_module.MetadataMergeDialog(self.current)
                dialog.show()
                grid = dialog.grid
                grid.setCurrentCell(0, 2)
                key(grid, Qt.Key.Key_F2)
                editor = grid.active_editor
                editor.setText('Unfinished title')
                dialog.add_outcome(self.outcomes[0])
                dialog.add_outcome(self.outcomes[1])
                QApplication.processEvents()
                self.assertIs(grid.active_editor, editor)
                self.assertEqual(editor.text(), 'Unfinished title')
                self.assertEqual(grid.columnCount(), 3)
                key(editor, finish)
                self.assertEqual(grid.columnCount(), 5)
                expected = 'Unfinished title' if finish == Qt.Key.Key_Return else self.current.title
                self.assertEqual(dialog.state.fields['title'].value, expected)
                self.assertEqual(grid.item(0, 4).text(), expected)
                dialog.close()

    def test_deferred_result_header_keeps_its_rendered_mapping(self):
        dialog = dialog_module.MetadataMergeDialog(self.current)
        dialog.show()
        grid = dialog.grid
        grid.setCurrentCell(0, 2)
        key(grid, Qt.Key.Key_F2)
        editor = grid.active_editor
        editor.setText('Pending title')
        before = repr(dialog.state.fields)
        dialog.add_outcome(self.outcomes[0])
        self.assertEqual(grid.horizontalHeaderItem(2).text(), 'Result')
        grid.horizontalHeader().sectionClicked.emit(2)
        grid.cellClicked.emit(0, 2)
        self.assertEqual(repr(dialog.state.fields), before)
        self.assertEqual(editor.text(), 'Pending title')
        key(editor, Qt.Key.Key_Return)
        self.assertEqual(dialog.state.fields['title'].value, 'Pending title')
        self.assertEqual(grid.currentColumn(), 3)
        dialog.close()

    def test_screenshot(self):
        self.grid.cellClicked.emit(0, 4)
        self.grid.cellClicked.emit(2, 2)
        self.edit('publisher', 'Hand-edited publisher')
        self.dialog.resize(1420, 620)
        QApplication.processEvents()
        self.assertTrue(self.dialog.grab().save(str(EVIDENCE / 'm2-fixtures-light.png')))
        self.assertEqual(self.grid.item(4, 2).text(), '2017-05-01')
        self.assertEqual(self.grid.item(4, 3).text(), '2017-05-02')
        self.assertEqual(self.grid.item(4, 4).text(), '2017-05-02')
        original = QApplication.palette()
        try:
            QApplication.setPalette(QApplication.style().standardPalette())
            from calibre.gui2.palette import dark_palette
            QApplication.setPalette(dark_palette())
            self.grid.render()
            QApplication.processEvents()
            self.assertTrue(self.dialog.grab().save(str(EVIDENCE / 'm2-fixtures-dark.png')))
        finally:
            QApplication.setPalette(original)


class CurrentTests(unittest.TestCase):
    def test_database_rating_series_dates_and_copies(self):
        with TemporaryDirectory(prefix='m2-test-library-', dir=Path.home() / 'calibre-dev') as directory:
            db = LibraryDatabase(directory)
            try:
                mi = Metadata('Test', ['Author'])
                mi.series = 'Series'
                mi.rating, mi.languages = 8, ['eng']
                mi.pubdate = self_date = fixture_data.date('2017-05-02T07:00:00+00:00')
                mi.set_identifiers({'isbn': '9780765397539'})
                book_id = db.new_api.create_book_entry(mi)
                library = db.new_api.get_metadata(book_id)
                current = adapter.read_current(db, book_id)
                self.assertEqual(library.rating, 8)
                self.assertEqual(current.rating, 4)
                self.assertEqual(current.series_index, 1.0)
                self.assertEqual(current.pubdate, self_date)
                self.assertIsNotNone(current.pubdate.tzinfo)
                self.assertEqual(current.languages, ['eng'])
                current.identifiers.clear()
                self.assertEqual(db.new_api.get_metadata(book_id).get_identifiers(), {'isbn': '9780765397539'})
                for result in fixture_data.fixtures()[1][:3]:
                    dt = result.results[0].pubdate
                    self.assertEqual(textutil.display('pubdate', dt), format_date(as_local_time(dt), 'yyyy-MM-dd'))
                print(f'Library rating {library.rating} -> model stars {current.rating}; default series index {library.series_index}', flush=True)
            finally:
                db.close()

    def test_undefined_and_naive(self):
        mi = Metadata('Test', ['Author'])
        mi.pubdate = UNDEFINED_DATE
        db = SimpleNamespace(new_api=SimpleNamespace(get_metadata=lambda _: mi))
        self.assertIsNone(adapter.read_current(db, 1).pubdate)
        mi.pubdate = fixture_data.date('2017-05-01T00:00:00')
        self.assertEqual(adapter.read_current(db, 1).pubdate.utcoffset().total_seconds(), 0)


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(case)
                               for case in (CurrentTests, GridTests))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
