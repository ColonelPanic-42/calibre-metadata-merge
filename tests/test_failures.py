"""M7 failure chips, log dialog and retry. Run using calibre-debug -e with an isolated config and offscreen Qt."""

from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
import sys
from threading import Event
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qt.core import QApplication, QFont, QObject
from calibre.ebooks.metadata.book.base import Metadata
from calibre.ebooks.metadata.sources.base import Source
from calibre.ebooks.metadata.sources.prefs import msprefs
from calibre.gui2 import Application
from calibre.utils.img import Canvas

from support import model, module


fetch = module('fetch')
dialog_module = module('dialog')
fixtures = module('tests.fixtures')
ui = module('ui')
core = importlib.import_module('calibre.ebooks.metadata.sources.identify')
covers = importlib.import_module('calibre.ebooks.metadata.sources.covers')


class FlakySource(Source):
    capabilities = frozenset({'identify', 'cover'})
    version = (1, 0, 0)

    def __init__(self, name, behavior):
        self.name = name
        super().__init__(None)
        self.behavior = behavior
        self.release = Event()
        self.calls = 0

    def act(self):
        self.calls += 1
        if self.behavior == 'hang':
            self.release.wait(5)
            return False
        if self.behavior == 'error':
            raise ValueError('HTTP Error 403: Forbidden <script>')
        return self.behavior == 'ok'

    def identify(self, log, result_queue, abort, **kwargs):
        log('Searching for <All Systems Red> & friends')
        if self.act():
            mi = Metadata('All Systems Red', ['Martha Wells'])
            mi.publisher = 'Retried publisher'
            result_queue.put(mi)

    def download_cover(self, log, result_queue, abort, **kwargs):
        if self.behavior == 'partial':
            self.calls += 1
            result_queue.put((self, Canvas(60, 90, '#ff0000').export(fmt='JPEG')))
            time.sleep(0.2)  # let the streamed cover be delivered before failing
            raise ValueError('HTTP Error 500: Internal Server Error')
        if self.act():
            result_queue.put((self, Canvas(60, 90, '#00ff00').export(fmt='JPEG')))


def bold_lines(browser):
    lines, block = set(), browser.document().begin()
    while block.isValid():
        it = block.begin()
        if not it.atEnd() and it.fragment().charFormat().fontWeight() >= QFont.Weight.Bold.value:
            lines.add(block.text())
        block = block.next()
    return lines


def wait_until(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError('condition not met in time')
        QApplication.processEvents()
        time.sleep(0.01)


class FailureTests(unittest.TestCase):
    def setUp(self):
        self.plugins = []
        enumerate_ = lambda capabilities: iter(self.plugins)
        for patcher in (patch.object(fetch, 'patch_plugins'), patch.object(fetch, 'metadata_plugins', enumerate_),
                        patch.object(core, 'metadata_plugins', enumerate_),
                        patch.object(covers, 'metadata_plugins', enumerate_)):
            patcher.start()
            self.addCleanup(patcher.stop)
        old_txt = msprefs['txt_comments']
        msprefs['txt_comments'] = False
        self.addCleanup(msprefs.__setitem__, 'txt_comments', old_txt)
        self.current, self.fixture_outcomes = fixtures.fixtures()
        self.identity = model.Identity(self.current.title, self.current.authors, self.current.identifiers)
        self.owner = QObject()
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.executor.shutdown, wait=True, cancel_futures=True)

    def source(self, name, behavior):
        plugin = FlakySource(name, behavior)
        self.plugins.append(plugin)
        self.addCleanup(plugin.release.set)
        return plugin

    def dialog(self, outcomes=()):
        dialog = dialog_module.MetadataMergeDialog(self.current, outcomes, total_sources=len(outcomes))

        def worker(kind, identity, names, abort, outcome_cb, cover_cb):
            fetch.fetch_source(identity, names[0], covers=kind == 'retry-cover', abort=abort, timeout=3,
                               progress_cb=outcome_cb, cover_cb=cover_cb)

        dialog.retry_requested.connect(lambda kind, name: ui.start_retry(
            self.owner, dialog, kind, name, worker=worker, submit=self.executor.submit, busy=fetch.source_busy))
        self.addCleanup(dialog.close)
        dialog.show()
        QApplication.processEvents()
        return dialog

    def chip(self, dialog, kind, name):
        button = dialog.chips.button_for(kind, name)
        self.assertIsNotNone(button, f'no chip for {kind} {name}')
        return button

    def open_log(self, dialog, kind, name):
        self.chip(dialog, kind, name).click()
        QApplication.processEvents()
        return dialog.log_dialogs[(kind, name)]

    def test_fixture_chip_row(self):
        dialog = self.dialog(self.fixture_outcomes)
        failed = [b for b in dialog.chips.chip_buttons if not b.autoRaise()]
        quiet = [b for b in dialog.chips.chip_buttons if b.autoRaise()]
        self.assertEqual([b.text() for b in failed], ['ISFDB3: HTTP 403', 'Wikidata: HTTP 429'])
        self.assertEqual([b.text() for b in quiet], ['OpenLibraryPlus', 'Barnes && Noble', 'Smashwords Metadata', 'Edelweiss'])
        self.assertTrue(all(b.isVisible() for b in failed + quiet))
        self.assertIsNone(dialog.chips.button_for('metadata', 'Goodreads'))
        self.assertFalse(dialog.chips.placeholder.isVisible())
        self.assertIn('ISFDB3: HTTP 403', dialog.chips.text())
        viewer = self.open_log(dialog, 'metadata', 'OpenLibraryPlus')
        self.assertIn('Ignored 1 junk result.', viewer.browser.toPlainText())
        self.assertIn('empty', viewer.header.text())
        self.assertIs(self.open_log(dialog, 'metadata', 'OpenLibraryPlus'), viewer)
        self.assertEqual(len(dialog.log_dialogs), 1)
        viewer.close()
        QApplication.processEvents()
        self.assertFalse(dialog.log_dialogs)
        clean = self.dialog(self.fixture_outcomes[:3])
        self.assertTrue(clean.chips.placeholder.isVisible())
        self.assertFalse(clean.chips.chip_buttons)

    def test_log_shows_traceback_copy_and_retry_adds_column(self):
        plugin = self.source('Flaky', 'error')
        outcomes = fetch.fetch_all(self.identity, timeout=3)
        self.assertEqual(outcomes[0].status, model.Status.ERROR)
        dialog = self.dialog(outcomes)
        self.assertEqual(self.chip(dialog, 'metadata', 'Flaky').text(), 'Flaky: HTTP 403')
        self.assertEqual(len(dialog.state.columns), 2)
        viewer = self.open_log(dialog, 'metadata', 'Flaky')
        text = viewer.browser.toPlainText()
        for expected in ('Plugin Flaky failed', 'Traceback (most recent call last):',
                         'ValueError: HTTP Error 403: Forbidden <script>', 'Searching for <All Systems Red> & friends'):
            self.assertIn(expected, text)
        bold = bold_lines(viewer.browser)
        self.assertIn('Traceback (most recent call last):', bold)
        self.assertIn('ValueError: HTTP Error 403: Forbidden <script>', bold)
        self.assertNotIn('Plugin Flaky failed', bold)
        self.assertIn('HTTP 403', viewer.header.text())
        viewer.copy.click()
        self.assertEqual(QApplication.clipboard().text(), outcomes[0].log)

        plugin.behavior = 'ok'
        viewer.retry.click()
        self.assertFalse(viewer.retry.isEnabled())
        self.assertIn('retrying', self.chip(dialog, 'metadata', 'Flaky').text())
        self.assertIn('Retrying Flaky', dialog.status.text())
        wait_until(lambda: ('metadata', 'Flaky') not in dialog.retrying)
        self.assertEqual(plugin.calls, 2)
        self.assertEqual([c.label for c in dialog.state.columns], ['Current', 'Flaky', 'Result'])
        self.assertEqual(dialog.grid.columnCount(), 4)
        self.assertIsNone(dialog.chips.button_for('metadata', 'Flaky'))
        self.assertNotIn('Retrying', dialog.status.text())
        self.assertEqual(dialog.outcomes['Flaky'].status, model.Status.OK)
        self.assertIn('the Flaky column was added', viewer.note.text())
        self.assertNotIn('Traceback', viewer.browser.toPlainText())
        self.assertFalse(viewer.retry.isEnabled())
        dialog.request_retry('metadata', 'Flaky')
        QApplication.processEvents()
        self.assertEqual(plugin.calls, 2)
        self.assertFalse(dialog.retrying)
        dialog.state.select('publisher', 'source:Flaky')
        self.assertEqual(dialog.state.value('publisher', model.RESULT), 'Retried publisher')

    def test_retry_that_still_fails_and_disabled_source(self):
        plugin = self.source('Broken', 'error')
        dialog = self.dialog(fetch.fetch_all(self.identity, timeout=3))
        viewer = self.open_log(dialog, 'metadata', 'Broken')
        dialog.fetching = True
        viewer.retry.click()
        QApplication.processEvents()
        self.assertEqual(plugin.calls, 1)
        self.assertFalse(dialog.retrying)
        self.assertIn('once the initial download has finished', viewer.note.text())
        dialog.fetch_finished()
        viewer.retry.click()
        wait_until(lambda: not dialog.retrying)
        self.assertEqual(plugin.calls, 2)
        self.assertIn('Retry finished: error (HTTP 403).', viewer.note.text())
        self.assertEqual(self.chip(dialog, 'metadata', 'Broken').text(), 'Broken: HTTP 403')
        self.plugins.remove(plugin)
        viewer.retry.click()
        wait_until(lambda: not dialog.retrying)
        self.assertEqual(plugin.calls, 2)
        self.assertEqual(self.chip(dialog, 'metadata', 'Broken').text(), 'Broken: source not enabled')
        self.assertIn('no longer an enabled', viewer.browser.toPlainText())

    def test_cover_chip_retry_adds_cover(self):
        plugin = self.source('Flaky covers', 'error')
        dialog = self.dialog()
        dialog.start_covers(1)
        finished = []
        fetch.fetch_covers(self.identity, timeout=3, progress_cb=finished.append)
        for outcome in finished:
            dialog.add_cover_outcome(outcome)
        self.assertEqual(self.chip(dialog, 'cover', 'Flaky covers').text(), 'Flaky covers covers: HTTP 403')
        viewer = self.open_log(dialog, 'cover', 'Flaky covers')
        self.assertIn('Traceback (most recent call last):', viewer.browser.toPlainText())
        self.assertIn('Cover download', viewer.header.text())
        plugin.behavior = 'ok'
        viewer.retry.click()
        wait_until(lambda: not dialog.retrying)
        self.assertEqual(dialog.covers.count(), 2)
        self.assertIsNone(dialog.chips.button_for('cover', 'Flaky covers'))
        self.assertIn('1 new cover(s)', viewer.note.text())
        self.assertFalse(viewer.retry.isEnabled())
        dialog.request_retry('cover', 'Flaky covers')
        self.assertEqual((plugin.calls, dialog.covers.count()), (2, 2))
        self.assertIn('Finished covers: 1 of 1 sources · 1 covers', dialog.status.text())

    def test_cover_retry_merges_identifiers_in_source_order(self):
        self.current.identifiers = {}
        dialog = self.dialog()
        dialog.source_order = ('First', 'Second')
        for name, isbn in (('Second', '2222222222'), ('First', '1111111111')):
            result = model.SourceResult(name, 'All Systems Red', ['Martha Wells'], identifiers={'isbn': isbn})
            dialog.add_outcome(model.SourceOutcome(name, model.Status.OK, [result]))
        dialog.add_cover_outcome(model.SourceOutcome('Covers', model.Status.ERROR, error='HTTP 403'))
        seen = []

        def fake_fetch_source(identity, name, covers=False, progress_cb=None, **kwargs):
            seen.append((identity.identifiers, name, covers))
            progress_cb(model.SourceOutcome(name, model.Status.EMPTY))

        with patch.object(fetch, 'fetch_source', fake_fetch_source):
            dialog.request_retry('cover', 'Covers')
            wait_until(lambda: not dialog.retrying)
        self.assertEqual(seen, [({'isbn': '1111111111'}, 'Covers', True)])

    def test_cover_retry_after_partial_download_adds_no_duplicate(self):
        plugin = self.source('Partial', 'partial')
        dialog = self.dialog()
        dialog.start_covers(1)
        streamed, finished = [], []
        fetch.fetch_covers(self.identity, timeout=3, progress_cb=finished.append, cover_cb=streamed.append)
        for cover in streamed:
            dialog.add_cover(cover)
        for outcome in finished:
            dialog.add_cover_outcome(outcome)
        self.assertEqual((len(streamed), dialog.covers.count()), (1, 2))
        viewer = self.open_log(dialog, 'cover', 'Partial')
        self.assertTrue(viewer.retry.isEnabled())
        viewer.retry.click()
        wait_until(lambda: not dialog.retrying)
        self.assertEqual((plugin.calls, dialog.covers.count()), (2, 2))
        self.assertIn('0 new cover(s)', viewer.note.text())

    def test_busy_source_refuses_retry_until_abandoned_work_stops(self):
        plugin = self.source('Hung', 'hang')
        outcomes = fetch.fetch_all(self.identity, timeout=0.3)
        self.assertEqual(outcomes[0].error, 'timed out')
        self.assertTrue(fetch.source_busy('Hung'))
        dialog = self.dialog(outcomes)
        viewer = self.open_log(dialog, 'metadata', 'Hung')
        viewer.retry.click()
        QApplication.processEvents()
        self.assertEqual(plugin.calls, 1)
        self.assertFalse(dialog.retrying)
        self.assertIn('still running in the background', viewer.note.text())
        self.assertTrue(viewer.retry.isEnabled())
        plugin.release.set()
        wait_until(lambda: not fetch.source_busy('Hung'))
        plugin.behavior = 'ok'
        viewer.retry.click()
        wait_until(lambda: not dialog.retrying)
        self.assertEqual(plugin.calls, 2)
        self.assertIn('Hung', [c.label for c in dialog.state.columns])

    def test_close_during_retry_publishes_nothing(self):
        plugin = self.source('Slow', 'error')
        dialog = self.dialog(fetch.fetch_all(self.identity, timeout=3))
        viewer = self.open_log(dialog, 'metadata', 'Slow')
        plugin.behavior = 'hang'
        viewer.retry.click()
        wait_until(lambda: plugin.calls == 2)
        dialog.reject()
        self.assertTrue(dialog.abort.is_set())
        plugin.release.set()
        wait_until(lambda: not fetch.source_busy('Slow'))
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            QApplication.processEvents()
        self.assertEqual(dialog.outcomes['Slow'].status, model.Status.ERROR)
        self.assertEqual(len(dialog.state.columns), 2)
        dialog.request_retry('metadata', 'Slow')
        self.assertEqual(plugin.calls, 2)


if __name__ == "__main__":
    import faulthandler
    faulthandler.dump_traceback_later(80, exit=True)
    app = QApplication.instance() or Application([])
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(FailureTests))
    raise SystemExit(not result.wasSuccessful())
