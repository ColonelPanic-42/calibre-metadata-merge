"""Plugin skeleton and identify diagnostic tests."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
import sys

import pytest

from qt.core import QApplication, QDialog, QDialogButtonBox, QLabel
from calibre.ebooks.metadata.book.base import Metadata


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from support import module

pytestmark = pytest.mark.calibre


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dialog = module('dialog')
spike = load('merge_spike', ROOT / 'tools' / 'spike_identify.py')


class Source:
    name = 'Fake source'

    def __init__(self, outcome):
        self.outcome = outcome

    def identify(self, log, queue, abort, **kwargs):
        if self.outcome == 'error':
            raise ValueError('fake failure')
        if self.outcome == 'ok':
            queue.put(Metadata('All Systems Red', ['Martha Wells']))


class M0Tests(unittest.TestCase):
    def test_dialog_close_button(self):
        widget = dialog.MetadataMergeDialog()
        self.assertEqual(widget.windowTitle(), 'Metadata Merge')
        self.assertIn('Book 1 of 1', widget.findChild(QLabel).text())
        widget.show()
        widget.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel).click()
        self.assertFalse(widget.isVisible())
        self.assertEqual(widget.result(), QDialog.DialogCode.Rejected)

    def test_spike_outcomes(self):
        for outcome, count in (('ok', 1), ('empty', 0), ('error', 0)):
            with self.subTest(outcome=outcome):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    spike.run_source(Source(outcome), 'direct')
                result = json.loads(output.getvalue())
                self.assertEqual(result['count'], count)
                if outcome == 'error':
                    self.assertIn('fake failure', result['error'])
                    self.assertIn('Traceback', result['log_tail'])
                else:
                    self.assertIsNone(result['error'])

    def test_unknown_shape(self):
        result = spike.describe(Metadata('Unknown'))
        self.assertEqual((result['title'], result['authors']), ('Unknown', ['Unknown']))
        self.assertEqual(result['comments'], '')
        self.assertEqual(result['identifiers'], {})


if __name__ == '__main__':
    app = QApplication([])
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(M0Tests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
