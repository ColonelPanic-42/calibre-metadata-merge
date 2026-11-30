"""Result-editor commit regressions (Devin Review findings on PR #3).

Pure Qt, no Calibre imports. Run with:
TZ=Australia/Brisbane QT_QPA_PLATFORM=offscreen calibre-debug -e tests/test_grid_edit.py
"""

from dataclasses import replace
import os
from pathlib import Path
import sys
import time
import unittest

os.environ['TZ'] = 'Australia/Brisbane'
time.tzset()
sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import QApplication, QEvent, QKeyEvent, QLineEdit, Qt

from support import model, module


dialog_module = module('dialog')
fixture_data = module('tests.fixtures')
GOOGLE_COLUMN = 4
RESULT_COLUMN = 5


def key(widget, code):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, code, Qt.KeyboardModifier.NoModifier))
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyRelease, code, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    QApplication.processEvents()


class EditorCommitTests(unittest.TestCase):
    def make(self, **kwargs):
        current = replace(self.current, **kwargs.pop('current', {}))
        dialog = dialog_module.MetadataMergeDialog(current, self.outcomes, **kwargs)
        dialog.show()
        QApplication.processEvents()
        self.addCleanup(lambda: (dialog.close(), QApplication.processEvents()))
        return dialog

    def setUp(self):
        self.current, self.outcomes = fixture_data.fixtures()

    def open_editor(self, dialog, field):
        grid = dialog.grid
        grid.setCurrentCell(model.FIELDS.index(field), grid.columnCount() - 1)
        key(grid, Qt.Key.Key_Return)
        editor = grid.active_editor
        self.assertIsInstance(editor, QLineEdit)
        return editor

    def edit(self, dialog, field, text):
        editor = self.open_editor(dialog, field)
        editor.setText(text)
        key(editor, Qt.Key.Key_Return)

    def test_untouched_editor_keeps_selected_source_and_raw_value(self):
        dialog = self.make()
        row = model.FIELDS.index('pubdate')
        dialog.grid.cellClicked.emit(row, GOOGLE_COLUMN)
        before = dialog.state.fields['pubdate']
        self.assertEqual(before.selected_column, 'source:Google')
        editor = self.open_editor(dialog, 'pubdate')
        self.assertEqual(editor.text(), '2017-05-02')
        key(editor, Qt.Key.Key_Return)
        after = dialog.state.fields['pubdate']
        self.assertEqual(after.value, before.value)
        self.assertEqual(after.value.microsecond, 841866)
        self.assertEqual(after.selected_column, 'source:Google')
        self.assertFalse(after.manual)

    def test_apply_with_untouched_open_editor_keeps_value(self):
        dialog = self.make()
        row = model.FIELDS.index('pubdate')
        dialog.grid.cellClicked.emit(row, GOOGLE_COLUMN)
        before = dialog.state.fields['pubdate'].value
        requested = []
        dialog.apply_requested.connect(lambda: requested.append(True))
        self.open_editor(dialog, 'pubdate')
        dialog.request_apply()
        self.assertEqual(requested, [True])
        self.assertEqual(dialog.state.fields['pubdate'].value, before)
        self.assertFalse(dialog.state.fields['pubdate'].manual)

    def test_untouched_editor_does_not_undo_take_all_made_while_open(self):
        dialog = self.make()
        grid = dialog.grid
        editor = self.open_editor(dialog, 'publisher')
        grid.take_column(GOOGLE_COLUMN)
        google = dialog.state.value('publisher', grid.column_keys[GOOGLE_COLUMN - 1])
        key(editor, Qt.Key.Key_Return)
        self.assertEqual(dialog.state.value('publisher', model.RESULT), google)
        self.assertFalse(dialog.state.fields['publisher'].manual)

    def test_changed_text_still_becomes_manual(self):
        dialog = self.make()
        self.edit(dialog, 'publisher', 'Manual press')
        selected = dialog.state.fields['publisher']
        self.assertEqual(selected.value, 'Manual press')
        self.assertTrue(selected.manual)

    def test_series_name_only_edit_keeps_exact_index(self):
        dialog = self.make(current={'series': 'Original Series', 'series_index': 12.34567})
        editor = self.open_editor(dialog, 'series')
        self.assertEqual(editor.text(), 'Original Series [12.34567]')
        editor.setText(editor.text().replace('Original', 'Corrected'))
        key(editor, Qt.Key.Key_Return)
        self.assertEqual(dialog.state.fields['series'].value, ('Corrected Series', 12.34567))

    def test_rating_editor_text_is_exact(self):
        dialog = self.make(current={'rating': 4.123456789})
        editor = self.open_editor(dialog, 'rating')
        self.assertEqual(editor.text(), '4.123456789')
        key(editor, Qt.Key.Key_Return)
        self.assertEqual(dialog.state.fields['rating'].value, 4.123456789)
        self.assertFalse(dialog.state.fields['rating'].manual)

    def test_unknown_language_is_rejected_and_previous_value_kept(self):
        dialog = self.make(language_ok=lambda code: code in {'eng', 'fra'})
        self.edit(dialog, 'languages', 'egn')
        self.assertEqual(dialog.state.fields['languages'].value, ['eng'])
        self.assertFalse(dialog.state.fields['languages'].manual)
        self.assertIn('Unknown language code: egn', dialog.grid.invalid_edits[model.FIELDS.index('languages')][1])
        self.edit(dialog, 'languages', 'fra')
        self.assertEqual(dialog.state.fields['languages'].value, ['fra'])

    def test_rejected_edit_is_revalidated_when_resubmitted_unchanged(self):
        dialog = self.make()
        row = model.FIELDS.index('rating')
        self.edit(dialog, 'rating', '9')
        self.assertIn(row, dialog.grid.invalid_edits)
        editor = self.open_editor(dialog, 'rating')
        self.assertEqual(editor.text(), '9')
        key(editor, Qt.Key.Key_Return)
        self.assertIn(row, dialog.grid.invalid_edits)
        self.assertEqual(dialog.state.fields['rating'].value, 4.0)
        self.assertFalse(dialog.state.fields['rating'].manual)


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(EditorCommitTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
