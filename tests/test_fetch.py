"""Metadata and cover fetch adapter tests."""

import importlib
from datetime import datetime, timezone
from pathlib import Path
import sys
from threading import Event, Thread, Timer, current_thread
import time
import types
import unittest
from unittest.mock import patch

import pytest

from qt.core import QApplication
from calibre.ebooks.metadata.book.base import Metadata
from calibre.ebooks.metadata.sources.base import Source
from calibre.ebooks.metadata.sources.prefs import msprefs
from calibre.utils.img import Canvas
from calibre.utils.date import UNDEFINED_DATE
from calibre.utils.config_base import tweaks

pytestmark = pytest.mark.calibre


SRC = Path(__file__).resolve().parents[1] / 'src'
package = types.ModuleType('merge_under_test')
package.__path__ = [str(SRC)]
sys.modules[package.__name__] = package
fetch = importlib.import_module('merge_under_test.fetch')
model = importlib.import_module('merge_under_test.model')
core = importlib.import_module('calibre.ebooks.metadata.sources.identify')
covers = importlib.import_module('calibre.ebooks.metadata.sources.covers')


class FakeSource(Source):
    capabilities = frozenset({'identify', 'cover'})
    version = (1, 0, 0)
    has_html_comments = True

    def __init__(self, name, behavior='ok'):
        self.name = 'Merge test ' + name
        super().__init__(None)
        self.behavior = behavior
        self.release = Event()
        self.entered = Event()
        self.received_abort = None
        self.identify_identifiers = self.cover_identifiers = None
        self.cover_queued = Event()
        self.prefs['ignore_fields'] = ['publisher']

    def identify(self, log, result_queue, abort, **kwargs):
        self.received_abort = abort
        self.identify_identifiers = kwargs['identifiers']
        self.entered.set()
        if self.behavior == 'hang':
            self.release.wait(5)
            return
        if self.behavior == 'error':
            raise ValueError('HTTP Error 403: Forbidden')
        if self.behavior == 'plain_error':
            raise RuntimeError('source exploded')
        if self.behavior == 'empty':
            return
        if self.behavior == 'self_abort':
            abort.set()
            return
        mi = Metadata('Unknown' if self.behavior == 'junk' else 'Cafe\u0301',
                      ['Unknown'] if self.behavior == 'junk' else ['Martha Wells'])
        mi.set_identifiers({'openlibrary': 'OL26500848M'})
        if self.behavior == 'isbn':
            mi.set_identifiers({'isbn': '0-7653-9753-6'})
        if self.behavior == 'cached_isbn':
            mi.set_identifiers({'isbn': '9780765397539'})
            self.cache_isbn_to_identifier(self.identify_identifiers['isbn'], mi.isbn)
        mi.publisher = 'Ignored publisher'
        mi.rating = 4.1
        mi.pubdate = datetime(2017, 5, 2, 7, tzinfo=timezone.utc)
        if self.behavior == 'undefined':
            mi.pubdate = UNDEFINED_DATE
        mi.languages = ['eng']
        mi.comments = '<p>Raw HTML</p>'
        self.mi = mi
        result_queue.put(mi)

    def download_cover(self, log, result_queue, abort, **kwargs):
        self.received_abort = abort
        self.cover_identifiers = kwargs['identifiers']
        self.entered.set()
        if self.behavior == 'cached_isbn' and self.cached_isbn_to_identifier(self.cover_identifiers['isbn']) is None:
            return
        if self.behavior == 'hang':
            self.release.wait(5)
            return
        if self.behavior == 'error':
            raise ValueError('HTTP Error 403: Forbidden')
        if self.behavior == 'empty':
            return
        if self.behavior == 'late_cover':
            self.release.wait(5)
        data = b'garbage' if self.behavior == 'invalid' else Canvas(80, 120, '#ff0000').export(
            fmt='PNG' if self.behavior == 'png' else 'JPEG')
        result_queue.put((self, data))
        self.cover_queued.set()
        if self.behavior == 'stream':
            self.release.wait(5)
        if self.behavior == 'cover_self_abort':
            abort.set()
        if self.behavior == 'partial_error':
            raise ValueError('HTTP Error 500: Internal Server Error')


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.plugins = []
        self.patchers = [patch.object(fetch, 'patch_plugins'),
                         patch.object(fetch, 'metadata_plugins', self.enumerate),
                         patch.object(core, 'metadata_plugins', self.enumerate),
                         patch.object(covers, 'metadata_plugins', self.enumerate)]
        for patcher in self.patchers:
            patcher.start()
        self.old_txt = msprefs['txt_comments']
        msprefs['txt_comments'] = False
        self.identity = model.Identity('All Systems Red', ['Martha Wells'], {'isbn': '9780765397539'})

    def tearDown(self):
        for plugin in self.plugins:
            plugin.release.set()
        msprefs['txt_comments'] = self.old_txt
        for patcher in reversed(self.patchers):
            patcher.stop()

    def enumerate(self, capabilities):
        return iter(self.plugins)

    def source(self, name, behavior='ok'):
        source = FakeSource(name, behavior)
        self.plugins.append(source)
        return source

    def test_source_cache_race_does_not_stop_fetch(self):
        fetch.patch_plugins.side_effect = RuntimeError('dictionary changed size during iteration')
        self.source('ok', 'ok')
        outcomes = fetch.fetch_all(self.identity, timeout=2)
        fetch.patch_plugins.assert_called_once()
        self.assertEqual([o.status for o in outcomes], ['ok'])

    def test_implicit_sources_report_configuration_errors(self):
        broken = self.source('broken configuration')
        healthy = self.source('healthy')
        with patch.object(broken, 'is_configured', side_effect=ValueError('malformed settings')):
            progress = []
            outcomes = fetch.fetch_all(self.identity, progress_cb=progress.append)
            self.assertEqual([(o.source_name, o.status) for o in outcomes],
                             [(broken.name, 'error'), (healthy.name, 'ok')])
            self.assertEqual(outcomes[0].error, 'malformed settings')
            self.assertIn('ValueError: malformed settings', outcomes[0].log)
            self.assertCountEqual(progress, outcomes)

            progress.clear()
            covers = fetch.fetch_covers(self.identity, progress_cb=progress.append)
            self.assertEqual([cover.source_name for cover in covers], [healthy.name])
            self.assertEqual(next(o for o in progress if o.source_name == broken.name).error, 'malformed settings')

    def test_core_success_empty_error_junk_and_progress(self):
        for behavior in ('ok', 'empty', 'error', 'junk'):
            self.source(behavior, behavior)
        callbacks = []
        outcomes = fetch.fetch_all(self.identity, progress_cb=lambda o: callbacks.append((o, current_thread())), timeout=2)
        self.assertEqual([o.status for o in outcomes], ['ok', 'empty', 'error', 'empty'])
        self.assertEqual(len(callbacks), 4)
        self.assertTrue(all(t is not current_thread() for _, t in callbacks))
        self.assertTrue(all(o.elapsed > 0 for o in outcomes))
        result = outcomes[0].results[0]
        self.assertEqual(result.source_name, self.plugins[0].name)
        self.assertEqual(result.title, 'Café')
        self.assertIsNone(result.publisher)
        self.assertEqual(result.rating, 4.1)
        self.assertIsInstance(result.rating, float)
        self.assertEqual(result.pubdate, datetime(2017, 5, 2, 7, tzinfo=timezone.utc))
        self.assertEqual(result.languages, ['eng'])
        self.assertEqual(result.comments, '<p>Raw HTML</p>')
        self.assertIsNot(result.identifiers, self.plugins[0].mi.identifiers)
        self.assertEqual(result.relevance, 0)
        self.assertEqual(outcomes[2].error, 'HTTP 403')
        self.assertIn('Traceback (most recent call last):', outcomes[2].log)
        self.assertIn('Plugin Merge test error failed', outcomes[2].log)
        self.assertIn('Dropped 1 junk result', outcomes[3].log)

    def test_timeout_does_not_block_success(self):
        hanging = self.source('hang', 'hang')
        self.source('ok')
        started = time.monotonic()
        outcomes = fetch.fetch_all(self.identity, timeout=0.5)
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual([o.status for o in outcomes], ['error', 'ok'])
        self.assertEqual(outcomes[0].error, 'timed out')
        self.assertTrue(hanging.received_abort.is_set())

    def test_isbn_rating_merge_undefined_date_and_exception_summary(self):
        self.source('isbn', 'isbn')
        self.source('undefined', 'undefined')
        self.source('plain_error', 'plain_error')
        outcomes = fetch.fetch_all(self.identity, timeout=2)
        self.assertEqual(outcomes[0].results[0].rating, 4.0)
        self.assertIsNone(outcomes[1].results[0].pubdate)
        self.assertEqual(outcomes[2].status, 'error')
        self.assertEqual(outcomes[2].error, 'RuntimeError: source exploded')

    def test_identify_and_cover_requests_preserve_isbn_format(self):
        original = {'isbn': '0-7653-9753-6'}
        self.identity.identifiers = dict(original)
        plugin = self.source('isbn', 'isbn')
        outcomes = fetch.fetch_all(self.identity, timeout=2)
        self.assertEqual(plugin.identify_identifiers, original)
        self.assertEqual(outcomes[0].results[0].identifiers, original)
        identifiers = model.merge_identifiers_for_covers({}, outcomes)
        self.assertEqual(identifiers, original)
        self.assertEqual(len(fetch.fetch_covers(model.Identity(
            self.identity.title, self.identity.authors, identifiers), timeout=2)), 1)
        self.assertEqual(plugin.cover_identifiers, original)

    def test_cover_cache_hit_when_current_and_source_isbns_use_different_formats(self):
        original = {'isbn': '0765397536'}
        self.identity.identifiers = dict(original)
        plugin = self.source('ISBN cache', 'cached_isbn')
        outcomes = fetch.fetch_all(self.identity, timeout=2)
        self.assertEqual(plugin.identify_identifiers, original)
        self.assertEqual(outcomes[0].results[0].identifiers, {'isbn': '9780765397539'})
        self.assertEqual(plugin.cached_isbn_to_identifier(original['isbn']), '9780765397539')
        self.assertIsNone(plugin.cached_isbn_to_identifier('9780765397539'))
        identifiers = model.merge_identifiers_for_covers(self.identity.identifiers, outcomes)
        cover_identity = model.Identity(self.identity.title, self.identity.authors, identifiers)
        self.assertEqual(len(fetch.fetch_covers(cover_identity, timeout=2)), 1)
        self.assertEqual(plugin.cover_identifiers, original)

    def test_shared_abort_does_not_block_success(self):
        hanging = self.source('hang', 'hang')
        self.source('ok')
        abort = Event()
        timer = Timer(0.4, abort.set)
        timer.start()
        started = time.monotonic()
        try:
            outcomes = fetch.fetch_all(self.identity, abort=abort, timeout=3)
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual([o.status for o in outcomes], ['aborted', 'ok'])
        self.assertTrue(hanging.received_abort.is_set())

    def test_source_abort_is_not_shared(self):
        self.source('self_abort', 'self_abort')
        self.source('ok')
        abort = Event()
        outcomes = fetch.fetch_all(self.identity, abort=abort, timeout=2)
        self.assertFalse(abort.is_set())
        self.assertEqual([o.status for o in outcomes], ['empty', 'ok'])
        self.assertIsNot(self.plugins[0].received_abort, self.plugins[1].received_abort)

    def test_defaults_filter_configuration_and_empty_input(self):
        unconfigured = self.source('unconfigured')
        unconfigured.is_configured = lambda: False
        self.assertEqual(fetch.fetch_all(self.identity), [])
        self.assertEqual(fetch.fetch_covers(self.identity), [])
        self.assertFalse(unconfigured.entered.is_set())
        self.assertEqual(fetch.fetch_all(self.identity, sources=[]), [])
        self.assertEqual(fetch.fetch_covers(self.identity, sources=[]), [])

    def test_pre_aborted_and_invalid_timeout(self):
        source = self.source('ok')
        abort = Event()
        abort.set()
        outcomes = fetch.fetch_all(self.identity, abort=abort)
        self.assertEqual(outcomes[0].status, 'aborted')
        self.assertFalse(source.entered.is_set())
        with self.assertRaises(ValueError):
            fetch.fetch_all(self.identity, timeout=0)

    def test_covers_validation_error_and_logs(self):
        for behavior in ('ok', 'invalid', 'error', 'empty', 'partial_error'):
            self.source(behavior, behavior)
        progress, streamed = [], []
        result = fetch.fetch_covers(self.identity, progress_cb=progress.append, cover_cb=streamed.append, timeout=2)
        self.assertEqual(len(result), 2)
        self.assertEqual({(c.source_name, c.data) for c in result}, {(c.source_name, c.data) for c in streamed})
        self.assertEqual({c.source_name for c in result}, {self.plugins[0].name, self.plugins[4].name})
        self.assertEqual((result[0].width, result[0].height), (80, 120))
        self.assertTrue(result[0].data)
        outcomes = {o.source_name: o for o in progress}
        self.assertEqual(outcomes[self.plugins[0].name].status, 'ok')
        invalid = outcomes[self.plugins[1].name]
        self.assertEqual(invalid.status, 'empty')
        self.assertIn('Invalid cover from', invalid.log)
        self.assertEqual(outcomes[self.plugins[2].name].error, 'HTTP 403')
        self.assertEqual(outcomes[self.plugins[3].name].status, 'empty')

    def test_cover_timeout_and_abort(self):
        for aborting in (False, True):
            with self.subTest(aborting=aborting):
                self.plugins = []
                hanging = self.source('cover hang', 'hang')
                self.source('cover ok')
                abort = Event()
                progress = []
                timer = Timer(0.1, abort.set)
                if aborting:
                    timer.start()
                started = time.monotonic()
                try:
                    result = fetch.fetch_covers(self.identity, abort=abort, progress_cb=progress.append, timeout=0.3)
                finally:
                    timer.cancel()
                    hanging.release.set()
                self.assertLess(time.monotonic() - started, 0.8)
                self.assertEqual(len(result), 1)
                outcome = next(o for o in progress if o.source_name == hanging.name)
                self.assertEqual(outcome.status, 'aborted' if aborting else 'error')
                self.assertTrue(hanging.received_abort.is_set())


    def test_cover_dimensions_and_format_match_processed_bytes(self):
        self.source('png', 'png')
        with patch.dict(tweaks, {'maximum_cover_size': (100, 100)}):
            results = fetch.fetch_covers(self.identity)
        self.assertEqual(len(results), 1)
        self.assertEqual((results[0].fmt, results[0].width, results[0].height), ('jpeg', 66, 100))
        self.assertEqual(fetch.identify_image(results[0].data), ('jpeg', 66, 100))

    def test_covers_stream_before_source_finishes(self):
        source = self.source('stream', 'stream')
        streamed, progress, results = [], [], []
        received = Event()

        def cover_ready(cover):
            streamed.append((cover, current_thread()))
            received.set()

        worker = Thread(target=lambda: results.extend(fetch.fetch_covers(
            self.identity, cover_cb=cover_ready, progress_cb=progress.append, timeout=2)))
        worker.start()
        try:
            self.assertTrue(received.wait(1))
            self.assertTrue(worker.is_alive())
            self.assertFalse(progress)
            self.assertIsNot(streamed[0][1], current_thread())
        finally:
            source.release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results, [streamed[0][0]])
        self.assertEqual(progress[0].status, 'ok')

    def test_no_late_cover_callbacks_after_timeout_or_abort(self):
        for aborting in (False, True):
            self.plugins = []
            source = self.source('late', 'late_cover')
            abort, streamed = Event(), []
            workers = []

            def track_thread(*args, **kwargs):
                worker = Thread(*args, **kwargs)
                workers.append(worker)
                return worker

            timer = Timer(0.1, abort.set)
            if aborting:
                timer.start()
            with patch.object(fetch, 'Thread', side_effect=track_thread):
                try:
                    self.assertEqual(fetch.fetch_covers(self.identity, abort=abort, timeout=0.2,
                                                        cover_cb=streamed.append), [])
                finally:
                    timer.cancel()
                    source.release.set()
                self.assertTrue(source.cover_queued.wait(1))
                for worker in workers:
                    worker.join(2)
                    self.assertFalse(worker.is_alive(), worker.name)
            self.assertFalse(streamed)

    def test_cover_source_abort_is_not_caller_abort(self):
        self.source('self abort', 'cover_self_abort')
        abort, streamed = Event(), []
        results = fetch.fetch_covers(self.identity, abort=abort, cover_cb=streamed.append)
        self.assertEqual(len(results), 1)
        self.assertEqual(results, streamed)
        self.assertFalse(abort.is_set())


if __name__ == '__main__':
    app = QApplication([])
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(FetchTests))
    raise SystemExit(not result.wasSuccessful())
