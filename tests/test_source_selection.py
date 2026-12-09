"""Per-review source selection tests."""

from pathlib import Path
import sys
import unittest

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import QApplication, QTimer
from calibre.utils.img import Canvas

from support import model, module

pytestmark = pytest.mark.calibre


dialog_module = module('dialog')
sourcesdialog = module('sourcesdialog')


class SourceSelectionTests(unittest.TestCase):
    def setUp(self):
        self.current = model.SourceResult('Current', 'Book', ['Author'])

    def make_dialog(self):
        dialog = dialog_module.MetadataMergeDialog(self.current)
        dialog.configure_sources(
            {'identify': ('Alpha', 'Beta'), 'cover': ('Alpha',)},
            {'Alpha', 'Beta'},
            {'identify': ('Alpha', 'Beta'), 'cover': ('Alpha',)},
        )
        self.addCleanup(dialog.close)
        return dialog

    def alpha_outcome(self):
        return model.SourceOutcome('Alpha', model.Status.OK, [
            model.SourceResult('Alpha', 'Book', ['Author'], publisher='Alpha publisher')])

    def test_hide_restore_column_cover_and_failure_chip(self):
        dialog = self.make_dialog()
        outcome = self.alpha_outcome()
        dialog.add_outcome(outcome)
        dialog.add_outcome(model.SourceOutcome('Beta', model.Status.ERROR, error='HTTP 429'))
        cover = model.CoverResult('Alpha', 32, 48, 'png', Canvas(32, 48, '#285078').export())
        dialog.add_cover(cover)
        dialog.add_cover_outcome(model.SourceOutcome('Alpha', model.Status.OK))
        self.assertIn('source:Alpha', dialog.grid.column_keys)
        self.assertEqual(dialog.covers.count(), 2)
        self.assertIn('Beta: HTTP 429', dialog.chips.text())
        self.assertEqual((dialog.progress.value(), dialog.progress.maximum()), (3, 3))

        dialog.set_selected_sources({'Beta'})
        self.assertNotIn('source:Alpha', dialog.grid.column_keys)
        self.assertNotIn('Alpha', dialog.outcomes)
        self.assertNotIn('Alpha', dialog.cover_outcomes)
        self.assertEqual(dialog.covers.count(), 1)
        self.assertIn('Beta: HTTP 429', dialog.chips.text())
        self.assertEqual((dialog.progress.value(), dialog.progress.maximum()), (1, 1))

        dialog.set_selected_sources({'Alpha', 'Beta'})
        self.assertIn('source:Alpha', dialog.grid.column_keys)
        self.assertIs(dialog.outcomes['Alpha'], outcome)
        self.assertEqual(dialog.covers.count(), 2)
        self.assertEqual((dialog.progress.value(), dialog.progress.maximum()), (3, 3))

    def test_hiding_focused_source_column_does_not_break_render_or_status(self):
        dialog = self.make_dialog()
        dialog.add_outcome(self.alpha_outcome())
        column = dialog.grid.column_keys.index('source:Alpha') + 1
        dialog.grid.setCurrentCell(0, column)
        dialog.set_selected_sources({'Beta'})
        self.assertNotIn('source:Alpha', dialog.grid.column_keys)
        self.assertEqual((dialog.progress.value(), dialog.progress.maximum()), (0, 1))

    def test_late_results_are_hidden_then_restored_when_rechecked(self):
        dialog = self.make_dialog()
        dialog.set_selected_sources(set())
        outcome = self.alpha_outcome()
        dialog.add_outcome(outcome)
        dialog.add_cover_outcome(model.SourceOutcome('Alpha', model.Status.OK))
        self.assertNotIn('source:Alpha', dialog.grid.column_keys)
        self.assertFalse(dialog.outcomes)
        self.assertFalse(dialog.cover_outcomes)
        self.assertEqual(dialog.progress.maximum(), 0)

        dialog.set_selected_sources({'Alpha'})
        self.assertIn('source:Alpha', dialog.grid.column_keys)
        self.assertIs(dialog.outcomes['Alpha'], outcome)
        self.assertIn('Alpha', dialog.cover_outcomes)
        self.assertEqual((dialog.progress.value(), dialog.progress.maximum()), (2, 2))

    def test_hiding_a_selected_cover_returns_selection_to_current(self):
        dialog = self.make_dialog()
        cover = model.CoverResult('Alpha', 32, 48, 'png', Canvas(32, 48, '#285078').export())
        dialog.add_cover(cover)
        dialog.covers.setCurrentRow(1)
        QApplication.processEvents()
        self.assertIsNotNone(dialog.state.selected_cover)
        dialog.set_selected_sources(set())
        self.assertIsNone(dialog.state.selected_cover)
        self.assertEqual(dialog.covers.currentRow(), 0)

    def test_sources_button_emits_modal_selection(self):
        dialog = self.make_dialog()
        emitted = []
        dialog.sources_selected.connect(emitted.append)

        def accept_modal():
            modal = QApplication.activeModalWidget()
            modal.boxes['Beta'].setChecked(False)
            modal.accept()

        QTimer.singleShot(0, accept_modal)
        dialog.sources_button.click()
        self.assertEqual(emitted, [frozenset({'Alpha'})])

    def test_source_selection_dialog_reports_checked_names(self):
        chooser = sourcesdialog.SourceSelectionDialog(
            {'identify': ('Alpha', 'Beta'), 'cover': ('Beta',)}, {'Alpha'})
        self.addCleanup(chooser.close)
        self.assertEqual(chooser.selected_sources(), {'Alpha'})
        self.assertIn('metadata, covers', chooser.boxes['Beta'].text())
        chooser.boxes['Beta'].setChecked(True)
        chooser.boxes['Alpha'].setChecked(False)
        self.assertEqual(chooser.selected_sources(), {'Beta'})


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(SourceSelectionTests))
    raise SystemExit(not result.wasSuccessful())
