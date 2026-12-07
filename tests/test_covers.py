"""Cover strip and cover pipeline tests."""

from pathlib import Path
import sys
from threading import Event, Thread
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import QApplication, QEvent, QMouseEvent, QObject, QPointF, QThread, Qt, QWidget
from calibre.utils.img import Canvas

from support import model, module

pytestmark = pytest.mark.calibre


dialog_module = module('dialog')
ui = module('ui')


class CoversTests(unittest.TestCase):
    def setUp(self):
        self.current = model.SourceResult('Current', 'Book', ['Author'], identifiers={'isbn': 'keep'})
        self.cover = model.CoverResult('Cover source', 320, 480, 'jpeg', Canvas(320, 480, '#285078').export())

    def dialog(self, current_cover=None):
        dialog = dialog_module.MetadataMergeDialog(self.current, current_cover=current_cover)
        dialog.show()
        QApplication.processEvents()
        self.addCleanup(dialog.close)
        return dialog

    def click(self, strip, row):
        point = QPointF(strip.visualItemRect(strip.item(row)).center())
        for kind, buttons in [(QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                              (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)]:
            QApplication.sendEvent(strip.viewport(), QMouseEvent(
                kind, point, Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()

    def test_tiles_click_selection_and_display_only_scaling(self):
        dialog = self.dialog()
        strip = dialog.covers
        self.assertEqual(strip.count(), 1)
        self.assertEqual(strip.item(0).text(), 'Current\nNo cover')
        self.assertEqual(strip.currentRow(), 0)
        self.assertIsNone(dialog.state.selected_cover)
        original = self.cover.data
        dialog.add_cover(self.cover)
        self.assertEqual(strip.item(1).text(), 'Cover source\n320×480')
        self.assertEqual(strip.currentRow(), 0)
        icon = strip.item(1).icon().pixmap(strip.iconSize())
        self.assertLessEqual(icon.width(), 150)
        self.assertEqual(icon.height(), 150)
        self.click(strip, 1)
        self.assertEqual(dialog.state.selected_cover.data, original)
        self.assertEqual(self.cover.data, original)
        dialog.add_cover(model.CoverResult('Another', 320, 480, 'jpeg', original))
        self.assertEqual(strip.currentRow(), 1)
        self.assertEqual(dialog.state.selected_cover.data, original)
        self.click(strip, 0)
        self.assertIsNone(dialog.state.selected_cover)

    def test_current_cover_invalid_image_and_closed_dialog(self):
        dialog = self.dialog(self.cover.data)
        self.assertEqual(dialog.covers.item(0).text(), 'Current\n320×480')
        self.assertFalse(dialog.covers.item(0).icon().isNull())
        self.assertFalse(dialog.covers.add_cover(model.CoverResult('Bad', 0, 0, None, b'invalid')))
        self.assertEqual(dialog.covers.count(), 1)
        dialog.reject()
        dialog.start_covers(1)
        dialog.add_cover(self.cover)
        dialog.add_cover_outcome(model.SourceOutcome('Late', model.Status.OK))
        self.assertEqual(dialog.covers.count(), 1)
        self.assertIsNone(dialog.cover_total)
        self.assertFalse(dialog.cover_outcomes)

    def test_clearing_selection_does_not_leave_a_hidden_cover_write(self):
        dialog = self.dialog()
        dialog.add_cover(self.cover)
        self.click(dialog.covers, 1)
        dialog.covers.clearSelection()
        self.assertIsNone(dialog.state.selected_cover)
        self.assertEqual(dialog.covers.currentRow(), 1)
        self.click(dialog.covers, 1)
        self.assertEqual(dialog.state.selected_cover.data, self.cover.data)

    def test_cover_progress_empty_and_failed_sources(self):
        dialog = self.dialog()
        dialog.start_covers(2)
        self.assertIn('Fetching covers: 0 of 2', dialog.status.text())
        dialog.add_cover_outcome(model.SourceOutcome('Empty', model.Status.EMPTY))
        self.assertIn('1 of 2', dialog.status.text())
        dialog.add_cover_outcome(model.SourceOutcome('Failed', model.Status.ERROR, error='HTTP 403'))
        self.assertIn('Finished covers: 2 of 2', dialog.status.text())
        self.assertIn('0 covers', dialog.status.text())
        self.assertIn('HTTP 403', dialog.chips.text())
        dialog.start_covers(0)
        self.assertIn('Finished covers', dialog.status.text())

    def pipeline(self, abort_after_metadata=False):
        observations = []
        phase_complete = Event()

        class ObservedDialog(dialog_module.MetadataMergeDialog):
            def record(self, phase):
                observations.append((phase, QThread.currentThread() == QApplication.instance().thread()))

            def add_outcome(self, outcome):
                self.record('metadata')
                super().add_outcome(outcome)

            def start_covers(self, total):
                self.record('start')
                super().start_covers(total)

            def add_cover(self, cover):
                self.record('cover')
                super().add_cover(cover)

            def add_cover_outcome(self, outcome):
                self.record('cover outcome')
                super().add_cover_outcome(outcome)

        class Action(QObject):
            pass

        gui = QWidget()
        self.addCleanup(gui.close)
        gui.library_view = SimpleNamespace(get_selected_ids=lambda: [1])
        gui.current_view = lambda: gui.library_view
        gui.current_db = object()
        action = Action()
        action.gui, action.dialogs, action.apply_review = gui, set(), Mock()
        ok = model.SourceOutcome('Good', model.Status.OK, [model.SourceResult(
            'Good', 'Book', ['Author'], identifiers={'isbn': 'do not replace', 'goodreads': '42'})])
        failed = model.SourceOutcome('Failed', model.Status.ERROR, [model.SourceResult(
            'Failed', 'Book', ['Author'], identifiers={'unwanted': 'error result'})])

        def metadata(identity, sources, abort, progress_cb):
            if abort_after_metadata:
                abort.set()
                phase_complete.set()
                return []
            for outcome in [ok, failed]:
                progress_cb(outcome)
            return [ok, failed]

        def covers(identity, sources, abort, progress_cb, cover_cb):
            self.assertEqual(identity.identifiers, {'isbn': 'keep', 'goodreads': '42'})
            self.assertEqual(identity.authors, ['Author'])
            child = Thread(target=lambda: cover_cb(self.cover))
            child.start()
            child.join()
            progress_cb(model.SourceOutcome('Cover source', model.Status.OK))
            phase_complete.set()
            return [self.cover]

        def worker(kind, identity, names, *, abort, outcome_cb, cover_cb, **kwargs):
            if kind == 'identify':
                return metadata(identity, names, abort, outcome_cb)
            return fetch_cover(identity, names, abort, outcome_cb, cover_cb)

        sources = {'identify': [SimpleNamespace(name='Good'), SimpleNamespace(name='Failed')],
                   'cover': [SimpleNamespace(name='Cover source')]}
        fetch_cover = Mock(side_effect=covers)
        with patch.object(ui, 'read_current', return_value=self.current), \
                patch.object(ui, 'read_cover', return_value=None), \
                patch.object(ui, 'book_folder', return_value='/library/Author/Book (1)'), \
                patch.object(ui, 'select_sources', side_effect=lambda cap, names: {p.name: p for p in sources[cap]}), \
                patch.object(ui, 'fetch_in_worker', side_effect=worker), \
                patch.object(ui, 'MetadataMergeDialog', ObservedDialog):
            ui.MetadataMergeAction.show_dialog(action)
            self.addCleanup(lambda: next(iter(action.dialogs), gui).close())
            self.assertTrue(next(iter(action.dialogs)).fetching)
            self.assertTrue(phase_complete.wait(2))
            QApplication.processEvents()
            QApplication.processEvents()
            dialog = next(iter(action.dialogs))
            self.assertEqual(dialog.grid.book_dir, '/library/Author/Book (1)')
            if abort_after_metadata:
                fetch_cover.assert_not_called()
                self.assertIsNone(dialog.cover_total)
            else:
                fetch_cover.assert_called_once()
                self.assertEqual([phase for phase, _ in observations],
                                 ['metadata', 'metadata', 'start', 'cover', 'cover outcome'])
                self.assertTrue(all(on_gui for _, on_gui in observations))
                self.assertEqual(dialog.covers.count(), 2)
                self.assertIn('Finished covers: 1 of 1', dialog.status.text())
                self.assertIsNone(dialog.state.selected_cover)
            deadline = time.monotonic() + 2
            while dialog.fetching and time.monotonic() < deadline:
                QApplication.processEvents()
            self.assertFalse(dialog.fetching, 'the done signal did not unlock retries')
            dialog.close()
            QApplication.processEvents()

    def test_two_phase_pipeline_queues_all_widget_updates(self):
        self.pipeline()

    def test_abort_after_metadata_skips_cover_phase(self):
        self.pipeline(abort_after_metadata=True)


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CoversTests))
    raise SystemExit(not result.wasSuccessful())
