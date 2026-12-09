"""Installed-plugin review queue and worker tests."""

import os
from pathlib import Path
import pickle
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock, enumerate as threads, get_ident
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

import pytest

from calibre.customize import ui as calibre_plugins_ui
from calibre.db.legacy import LibraryDatabase
from calibre.ebooks.metadata.book.base import Metadata
from calibre.ebooks.metadata.sources.base import Source
from calibre.gui2 import Application
from calibre.web.automate.metadata import ENV_VAR
from calibre_plugins.calibre_metadata_merge import config, fetch, fetch_worker, model, ui, worker_process, MetadataMergePlugin
from qt.core import QApplication, QPixmap, QObject, QWidget

pytestmark = pytest.mark.calibre


SOURCE = 'M8 fixture'
CAPABILITIES = {'identify': [SimpleNamespace(name=SOURCE)], 'cover': []}


def fixture_worker(setup):
    return ('import calibre.customize.ui\n'
            'import runpy\n'
            'from calibre_plugins.calibre_metadata_merge import worker_main\n'
            'def run_with_fixture(d, run=worker_main.run, runpy=runpy):\n'
            + ''.join(f'    {line}\n' for line in setup.splitlines())
            + '    run(d)\n'
            'worker_main.run = run_with_fixture\n'
            'worker_main.main()')


class Action(QObject):
    apply_review = ui.MetadataMergeAction.apply_review


def wait_until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError('Timed out waiting for the review')


def process_is_live(pid):
    try:
        state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state != 'Z'


class ReviewQueueTests(unittest.TestCase):
    def setUp(self):
        location = self.enterContext(TemporaryDirectory(prefix='m8-library-', dir=Path.home() / 'calibre-dev'))
        self.db = LibraryDatabase(location)
        self.addCleanup(self.db.close)
        self.ids = [self.db.new_api.create_book_entry(Metadata(f'Book {n}', ['Author'])) for n in (1, 2, 3)]
        self.gui = QWidget()
        self.addCleanup(self.gui.close)
        self.gui.current_db = self.db
        self.refresh = Mock()
        self.gui.iactions = {'Edit Metadata': SimpleNamespace(refresh_books_after_metadata_edit=self.refresh)}
        self.action = Action()
        self.action.gui = self.gui
        self.action.dialogs = set()
        self.gui.library_view = SimpleNamespace(get_selected_ids=lambda: self.ids)
        self.gui.current_view = lambda: self.gui.library_view
        self.prefs = self.enterContext(patch.object(ui, 'prefs', config.JSONConfig('plugins/m8-test-review')))
        self.prefs.defaults.update(config.prefs.defaults)
        self.prefs.clear()
        self.enterContext(patch.object(ui, 'select_sources',
                                       side_effect=lambda cap, names: {p.name: p for p in CAPABILITIES[cap]}))
        self.addCleanup(self.close)

    @property
    def page(self):
        return next(iter(self.action.dialogs))

    def show(self):
        ui.MetadataMergeAction.show_dialog(self.action)
        return self.page.review_queue

    def close(self):
        if self.action.dialogs:
            self.page.close()
        QApplication.processEvents()

    def test_three_books_prefetch_previous_apply_and_restore_layout(self):
        calls = []
        lock = Lock()

        def fetch(kind, identity, names, *, abort, outcome_cb, cover_cb, **kwargs):
            if kind == 'identify':
                with lock:
                    calls.append(identity.title)
                outcome_cb(model.SourceOutcome(SOURCE, model.Status.OK,
                                               [model.SourceResult(SOURCE, identity.title, ['Author'])]))

        with patch.object(ui, 'fetch_in_worker', side_effect=fetch):
            queue = self.show()
            one = self.page
            wait_until(lambda: not one.fetching and not queue.pages[1].fetching)
            self.assertCountEqual(calls, ['Book 1', 'Book 2'])
            self.assertFalse(one.previous.isEnabled())
            one.resize(1370, 770)
            one.grid.setColumnWidth(2, 333)
            one.grid.setColumnWidth(3, 270)
            one.grid.render()
            self.assertEqual(one.grid.columnWidth(2), 333)
            self.assertEqual(one.grid.columnWidth(3), 270)
            one.state.set_manual('publisher', 'Kept draft')
            one.next.click()
            two = self.page
            self.assertIn('Book 2 of 3', two.heading.text())
            self.assertEqual(two.grid.columnWidth(2), 333)
            self.assertEqual(two.grid.column_keys[1], 'source:' + SOURCE)
            wait_until(lambda: not queue.pages[2].fetching)
            self.assertIn('Book 3', calls)
            library = Path(self.db.new_api.backend.library_path)
            for index, book_id in enumerate(self.ids):
                folder = self.db.new_api.get_book_path(book_id, unsafe=True)
                self.assertEqual(Path(queue.pages[index].grid.book_dir), library / folder)
            two.previous.click()
            self.assertIs(self.page, one)
            self.assertEqual(one.state.fields['publisher'].value, 'Kept draft')
            one.apply_next.click()
            self.assertIs(self.page, two)
            self.refresh.assert_called_once_with([self.ids[0]])
            self.assertEqual(self.db.new_api.get_metadata(self.ids[0]).publisher, 'Kept draft')
            self.assertFalse(self.db.new_api.get_metadata(self.ids[1]).publisher)
            two.previous.click()
            self.assertEqual(self.page.current.publisher, 'Kept draft')
            self.page.next.click()
            self.page.next.click()
            self.assertIn('Book 3 of 3', self.page.heading.text())
            self.assertFalse(self.page.next.isEnabled())
            size = self.page.size()
            self.page.apply_next.click()
            self.assertFalse(self.action.dialogs)
            self.show()
            wait_until(lambda: not self.page.fetching)
            self.assertEqual(self.page.size(), size)
            self.assertEqual(self.page.grid.columnWidth(2), 333)
            self.assertEqual(self.page.grid.columnWidth(3), 270)
            self.close()

    def test_prefetched_book_keeps_shared_author_correction_when_adding_coauthor(self):
        with patch.object(ui, 'fetch_in_worker'):
            queue = self.show()
            first, second = self.ids[:2]
            self.assertEqual(queue.pages[1].current.authors, ['Author'])
            queue.pages[1].state.set_manual('publisher', 'Draft publisher')
            self.page.state.set_manual('authors', ['AUTHOR'])
            self.page.apply_next.click()
            self.assertEqual(self.db.new_api.get_metadata(second).authors, ['AUTHOR'])
            coauthors = [*self.page.state.fields['authors'].value, 'Coauthor']
            self.page.state.set_manual('authors', coauthors)
            self.page.apply_next.click()
            self.assertEqual(self.db.new_api.get_metadata(first).authors, ['AUTHOR'])
            metadata = self.db.new_api.get_metadata(second)
            self.assertEqual(metadata.authors, ['AUTHOR', 'Coauthor'])
            self.assertEqual(metadata.publisher, 'Draft publisher')

    def test_reopened_draft_keeps_concurrent_metadata_edits(self):
        api = self.db.new_api
        first = self.ids[0]
        api.set_field('identifiers', {first: {'keep': 'old', 'remove': 'old', 'external': 'old'}})
        api.set_field('tags', {first: ['Keep', 'Remove', 'External']})
        api.set_field('comments', {first: '<p>Original</p>'})
        with patch.object(ui, 'fetch_in_worker'):
            self.show()
            state = self.page.state
            state.add_identifier('mine', 'draft')
            state.remove_identifier('remove')
            state.toggle_tag('Remove')
            state.add_manual_chips('tags', ['Draft'])
            state.add_outcome(model.SourceOutcome(SOURCE, model.Status.OK, [
                model.SourceResult(SOURCE, 'Book 1', comments='<p>Draft</p>')]))
            state.append_comments('source:' + SOURCE)
            self.page.next.click()
            api.set_field('identifiers', {first: {'keep': 'new', 'remove': 'old', 'new': 'external'}})
            api.set_field('tags', {first: ['Keep', 'Remove', 'New']})
            api.set_field('comments', {first: '<p>Updated</p>'})
            self.page.previous.click()
            self.page.apply_next.click()

        metadata = api.get_metadata(first)
        with self.subTest(field='identifiers'):
            self.assertEqual(metadata.identifiers, {'keep': 'new', 'mine': 'draft', 'new': 'external'})
        with self.subTest(field='tags'):
            self.assertCountEqual(metadata.tags, ['Keep', 'Draft', 'New'])
        with self.subTest(field='comments'):
            self.assertEqual(metadata.comments, '<p>Updated</p>\n<p><br></p>\n<p>Draft</p>')

    def test_draft_edits_survive_matching_then_reversed_library_updates(self):
        api = self.db.new_api
        first = self.ids[0]
        identifiers = {'remove': 'old', 'switch': 'old'}
        tags = ['Remove', 'Keep']
        api.set_field('identifiers', {first: identifiers})
        api.set_field('tags', {first: tags})
        with patch.object(ui, 'fetch_in_worker'):
            self.show()
            state = self.page.state
            state.add_identifier('switch', 'draft')
            state.add_identifier('add', 'draft')
            state.remove_identifier('remove')
            state.toggle_tag('Remove')
            state.add_manual_chips('tags', ['Add'])
            self.page.next.click()
            api.set_field('identifiers', {first: {'switch': 'draft', 'add': 'draft'}})
            api.set_field('tags', {first: ['Keep', 'add']})
            self.page.previous.click()
            self.assertEqual(state.value('identifiers', model.RESULT), {'switch': 'draft', 'add': 'draft'})
            self.assertCountEqual(state.value('tags', model.RESULT), ['Keep', 'add'])
            state.add_manual_chips('identifiers', {'later': 'draft'})
            state.toggle_tag('Later')
            self.page.next.click()
            api.set_field('identifiers', {first: identifiers})
            api.set_field('tags', {first: tags})
            self.page.previous.click()
            self.page.apply_next.click()

        metadata = api.get_metadata(first)
        with self.subTest(field='identifiers'):
            self.assertEqual(metadata.identifiers, {'switch': 'draft', 'add': 'draft', 'later': 'draft'})
        with self.subTest(field='tags'):
            self.assertCountEqual([tag.casefold() for tag in metadata.tags], ['keep', 'add', 'later'])

    def test_matching_library_comment_is_not_appended_twice(self):
        api = self.db.new_api
        first = self.ids[0]
        api.set_field('comments', {first: '<p>Original</p>'})
        with patch.object(ui, 'fetch_in_worker'):
            self.show()
            state = self.page.state
            state.add_outcome(model.SourceOutcome(SOURCE, model.Status.OK, [
                model.SourceResult(SOURCE, 'Book 1', comments='<p>Draft &amp; details</p>')]))
            state.append_comments('source:' + SOURCE)
            self.page.next.click()
            matching = '<p>Updated</p><div><P>Draft   &amp; details</P></div>'
            api.set_field('comments', {first: matching})
            self.page.previous.click()
            self.page.apply_next.click()

        self.assertEqual(api.get_metadata(first).comments, matching)

    def test_checking_unrequested_source_starts_a_new_fetch(self):
        self.gui.library_view.get_selected_ids = lambda: self.ids[:1]
        initial, added = SimpleNamespace(name='Initial'), SimpleNamespace(name='Added')
        plugins = {'identify': [initial, added], 'cover': []}
        self.prefs['sources'] = [initial.name]

        def select_sources(capability, names):
            return {p.name: p for p in plugins[capability] if names is None or p.name in names}

        calls = []

        def worker(kind, identity, names, *, abort, outcome_cb, cover_cb, **kwargs):
            calls.append((kind, tuple(names)))
            for name in names:
                outcome_cb(model.SourceOutcome(name, model.Status.OK, [
                    model.SourceResult(name, identity.title, identity.authors)]))

        with patch.object(ui, 'select_sources', side_effect=select_sources), \
                patch.object(ui, 'fetch_in_worker', side_effect=worker):
            queue = self.show()
            wait_until(lambda: not self.page.fetching)
            self.assertEqual(calls, [('identify', (initial.name,))])
            queue.change_sources(self.page, {initial.name, added.name})
            wait_until(lambda: len(calls) == 2 and not self.page.fetching)
            self.assertEqual(calls[1], ('identify', (added.name,)))
            self.assertIn('source:' + added.name, self.page.grid.column_keys)

    def test_added_source_is_fetched_when_a_prefetched_page_is_shown(self):
        self.gui.library_view.get_selected_ids = lambda: self.ids[:2]
        initial, added = SimpleNamespace(name='Initial'), SimpleNamespace(name='Added')
        plugins = {'identify': [initial, added], 'cover': []}
        self.prefs['sources'] = [initial.name]

        def select_sources(capability, names):
            return {p.name: p for p in plugins[capability] if names is None or p.name in names}

        calls = []

        def worker(kind, identity, names, *, abort, outcome_cb, cover_cb, **kwargs):
            calls.append((kind, tuple(names), identity.title))
            for name in names:
                outcome_cb(model.SourceOutcome(name, model.Status.OK, [
                    model.SourceResult(name, identity.title, identity.authors)]))

        with patch.object(ui, 'select_sources', side_effect=select_sources), \
                patch.object(ui, 'fetch_in_worker', side_effect=worker):
            queue = self.show()
            first = self.page
            wait_until(lambda: not queue.pages[0].fetching and not queue.pages[1].fetching)
            queue.change_sources(first, {initial.name, added.name})
            wait_until(lambda: len(calls) == 3 and not first.fetching)
            self.assertEqual(calls[2], ('identify', (added.name,), 'Book 1'))
            first.next.click()
            second = self.page
            wait_until(lambda: len(calls) == 4 and not second.fetching)
            self.assertEqual(calls[3], ('identify', (added.name,), 'Book 2'))
            self.assertIn('source:' + added.name, second.grid.column_keys)

    def test_rechecking_an_in_flight_source_does_not_duplicate_fetch(self):
        self.gui.library_view.get_selected_ids = lambda: self.ids[:1]
        started, release = Event(), Event()
        calls = []

        def worker(kind, identity, names, *, abort, outcome_cb, cover_cb, **kwargs):
            calls.append((kind, tuple(names)))
            started.set()
            release.wait(2)
            for name in names:
                outcome_cb(model.SourceOutcome(name, model.Status.OK, [
                    model.SourceResult(name, identity.title, identity.authors)]))

        with patch.object(ui, 'fetch_in_worker', side_effect=worker):
            queue = self.show()
            self.assertTrue(started.wait(2))
            queue.change_sources(self.page, set())
            queue.change_sources(self.page, {SOURCE})
            self.assertEqual(calls, [('identify', (SOURCE,))])
            release.set()
            wait_until(lambda: not self.page.fetching)
            self.assertIn('source:' + SOURCE, self.page.grid.column_keys)
            self.assertEqual(calls, [('identify', (SOURCE,))])
            queue.change_sources(self.page, set())
            self.assertNotIn('source:' + SOURCE, self.page.grid.column_keys)
            queue.change_sources(self.page, {SOURCE})
            self.assertIn('source:' + SOURCE, self.page.grid.column_keys)
            self.assertEqual(calls, [('identify', (SOURCE,))])

    def test_customization_defaults_and_per_source_timeout(self):
        plugins = [SimpleNamespace(name=name) for name in (SOURCE, 'Extra')]
        plugin = MetadataMergePlugin(None)
        self.assertTrue(plugin.is_customizable())
        with patch.object(config, 'prefs', self.prefs), patch.object(config, 'metadata_plugins', return_value=plugins):
            widget = plugin.config_widget()
            self.assertTrue(widget.use_enabled.isChecked())
            self.assertFalse(widget.rows[SOURCE][0].isEnabled())
            widget.use_enabled.setChecked(False)
            widget.rows['Extra'][0].setChecked(False)
            widget.rows[SOURCE][1].setValue(12)
            plugin.save_settings(widget)
            self.assertEqual(self.prefs['sources'], [SOURCE])
            self.assertEqual(self.prefs['timeouts'], {SOURCE: 12})
            reopened = plugin.config_widget()
            self.assertFalse(reopened.rows['Extra'][0].isChecked())
            self.assertEqual(reopened.rows[SOURCE][1].value(), 12)
        with patch.object(ui, 'fetch_in_worker') as worker, patch.object(ui, 'select_sources',
                side_effect=lambda kind, names: {p.name: p for p in plugins if names is None or p.name in names}
                if kind == 'identify' else {}):
            self.show()
            wait_until(lambda: not self.page.fetching)
            calls = [call for call in worker.call_args_list if call.args[0] == 'identify']
            self.assertEqual(len(calls), 2)
            for call in calls:
                self.assertEqual(call.args[2], (SOURCE,))
                self.assertEqual(call.kwargs['timeouts'], {SOURCE: 12})
            self.close()

    def test_customization_preserves_hidden_source_preferences(self):
        hidden = SimpleNamespace(name='Disabled source')
        visible = SimpleNamespace(name='Enabled source')
        self.prefs['sources'] = [hidden.name, visible.name]
        self.prefs['timeouts'] = {hidden.name: 19, visible.name: 25}
        with patch.object(config, 'prefs', self.prefs), \
                patch.object(config, 'metadata_plugins', return_value=[visible]) as plugins:
            widget = config.ConfigWidget()
            widget.rows[visible.name][0].setChecked(False)
            widget.rows[visible.name][1].setValue(config.DEFAULT_TIMEOUT)
            widget.save()
            plugins.return_value = [hidden, visible]
            reopened = config.ConfigWidget()
            self.assertEqual((reopened.rows[hidden.name][0].isChecked(), reopened.rows[hidden.name][1].value()),
                             (True, 19))
            self.assertFalse(reopened.rows[visible.name][0].isChecked())
            self.assertEqual(self.prefs['timeouts'], {hidden.name: 19})

    @unittest.skipUnless(os.name == 'posix', 'POSIX process containment')
    def test_stop_ignores_obsolete_zero_sessions_and_unowned_groups(self):
        process = Mock(pid=100)
        process.poll.return_value = 0
        groups = {100: 100, 101: 101, 102: 0, 103: 10, 104: 11, 200: 200}
        sessions = {0: 10, 11: 10, 100: 100, 101: 100, 102: 100, 103: 100, 104: 100, 200: 200}
        process_table = ['11 S\n100 Z\n101 S\n102 S\n103 S\n104 S\n200 S\n', '11 S\n200 S\n']

        def ps(args, **kwargs):
            if 'sess=' in ' '.join(args):
                return '11 11 0 S\n100 100 0 S\n101 101 0 S\n200 200 0 S\n'
            return process_table.pop(0)

        with patch.object(sys, 'platform', 'darwin'), \
                patch.object(worker_process, 'start_pipe_worker', return_value=process), \
                patch.object(worker_process.os, 'getsid', side_effect=sessions.__getitem__), \
                patch.object(worker_process.os, 'getpgrp', return_value=11), \
                patch.object(worker_process.os, 'getpgid', side_effect=lambda pid: groups.get(pid, pid)), \
                patch.object(worker_process.subprocess, 'check_output', side_effect=ps), \
                patch.object(worker_process, 'kill_group') as kill_group:
            worker = worker_process.WorkerProcess('', Path('.'), None)
            worker.stop()
            self.assertEqual(kill_group.call_args_list, [call(101)])
            for invalid_session in (None, 0, 10, 11):
                self.assertEqual(worker_process.posix_worker_groups(invalid_session), set())

    def test_caches_are_reused_by_cover_and_retry_workers_for_the_same_book(self):
        fixture = Path(__file__).with_name('queue_worker_source.py').resolve()
        command = fixture_worker(f'runpy.run_path({str(fixture)!r})["register_cached_source"](d)')
        with patch.object(worker_process, 'WORKER', command), \
                patch.object(ui, 'select_sources', return_value={SOURCE: CAPABILITIES['identify'][0]}):
            queue = self.show()
            wait_until(lambda: not self.page.fetching and not queue.pages[1].fetching)
            for index in (0, 1):
                page = queue.pages[index]
                outcome = page.cover_outcomes[SOURCE]
                self.assertIn(f'Reused cache for Book {index + 1}', outcome.log)
                self.assertIn('Fixture cover failed; retry it', outcome.log)
            self.page.show_log('cover', SOURCE).retry.click()
            wait_until(lambda: ('cover', SOURCE) not in self.page.retrying)
            outcome = self.page.cover_outcomes[SOURCE]
            self.assertEqual(outcome.status, model.Status.EMPTY, outcome.log)
            self.assertIn('Reused cache for Book 1', outcome.log)

    def test_cover_retry_reuses_cache_from_metadata_retry(self):
        fixture = Path(__file__).with_name('queue_worker_source.py').resolve()
        command = fixture_worker(f'runpy.run_path({str(fixture)!r})["register_cached_source"](d, fail_initial=True)')
        gui_thread = get_ident()

        def browser_environment():
            self.assertEqual(get_ident(), gui_thread)
            return {ENV_VAR: 'fixture-browser-socket'}

        source = SimpleNamespace(name=SOURCE, uses_camoufox_worker=True)
        with patch.object(worker_process, 'WORKER', command), \
                patch.object(ui, 'env_for_metadata_jobs', side_effect=browser_environment) as browser_env, \
                patch.object(worker_process, 'start_pipe_worker', wraps=worker_process.start_pipe_worker) as launch, \
                patch.object(ui, 'select_sources', return_value={SOURCE: source}):
            queue = self.show()
            wait_until(lambda: not self.page.fetching and not queue.pages[1].fetching)
            self.assertEqual(self.page.outcomes[SOURCE].status, model.Status.ERROR)
            self.assertEqual(self.page.cover_outcomes[SOURCE].status, model.Status.ERROR)
            self.page.show_log('metadata', SOURCE).retry.click()
            wait_until(lambda: self.page.outcomes[SOURCE].status == model.Status.OK)
            self.page.show_log('cover', SOURCE).retry.click()
            wait_until(lambda: ('cover', SOURCE) not in self.page.retrying)
            outcome = self.page.cover_outcomes[SOURCE]
            self.assertEqual(outcome.status, model.Status.EMPTY, outcome.log)
            self.assertIn('Reused cache for Book 1', outcome.log)
            browser_env.assert_called_once_with()
            self.assertEqual(launch.call_count, 6)  # Both phases on two books, plus both retries.
            for request in launch.call_args_list:
                env = request.kwargs['env']
                self.assertEqual(env[ENV_VAR], 'fixture-browser-socket')
                self.assertTrue(Path(env['METADATA_MERGE_REQUEST']).is_absolute())

    def test_excluded_browser_source_does_not_start_shared_browser(self):
        class PlainSource(Source):
            name = SOURCE
            capabilities = frozenset({'identify'})

        class BrowserSource(Source):
            name = 'Browser source'
            capabilities = frozenset({'cover'})
            uses_camoufox_worker = True

        self.prefs['sources'] = [SOURCE]
        browser = BrowserSource(None)
        self.assertTrue(browser.is_configured())
        with patch.object(calibre_plugins_ui, '_initialized_plugins', [PlainSource(None), browser]), \
                patch.object(ui, 'select_sources', wraps=fetch.select_sources), \
                patch.object(ui, 'env_for_metadata_jobs') as browser_env, \
                patch.object(ui, 'fetch_in_worker') as worker:
            queue = self.show()
            wait_until(lambda: not self.page.fetching and not queue.pages[1].fetching)
            browser_env.assert_not_called()
            requests = [c for c in worker.call_args_list if c.args[0] == 'identify']
            self.assertEqual(len(requests), 2)
            for request in requests:
                self.assertEqual(request.args[2], (SOURCE,))
                self.assertEqual(request.kwargs['worker_env'], {})

    def test_browser_start_waits_for_selected_source_to_be_configured(self):
        class BrowserSource(Source):
            name = SOURCE
            capabilities = frozenset({'cover'})
            uses_camoufox_worker = True

        browser = BrowserSource(None)
        browser.is_configured = Mock(side_effect=ValueError('broken source configuration'))
        with patch.object(calibre_plugins_ui, '_initialized_plugins', [browser]), \
                patch.object(ui, 'select_sources', wraps=fetch.select_sources), \
                patch.object(ui, 'env_for_metadata_jobs', return_value={ENV_VAR: 'fixture-browser-socket'}) as browser_env, \
                patch.object(ui, 'fetch_in_worker') as worker:
            queue = self.show()
            wait_until(lambda: not self.page.fetching and not queue.pages[1].fetching)
            browser_env.assert_not_called()
            browser.is_configured.side_effect = None
            browser.is_configured.return_value = True
            self.page.next.click()
            wait_until(lambda: not queue.pages[2].fetching)
            browser_env.assert_called_once_with()
            self.assertEqual(worker.call_args.kwargs['worker_env'], {ENV_VAR: 'fixture-browser-socket'})

    def test_cache_hooks_skip_unselected_sources_and_isolate_failures(self):
        class CacheSource(Source):
            capabilities = frozenset({'identify', 'cover'})

        broken, unselected, healthy = [CacheSource(None) for _ in range(3)]
        broken.name, unselected.name, healthy.name = 'Broken', 'Unselected', 'Healthy'
        healthy.cache_identifier_to_cover_url('id', 'https://example.com/cover')
        expected = healthy.dump_caches()
        for source in (unselected, broken):
            source.dump_caches = Mock(side_effect=ValueError('cache dump failed'))
            source.load_caches = Mock(side_effect=ValueError('cache load failed'))

        def run(kind, caches):
            with TemporaryDirectory() as path:
                directory = Path(path)
                with (directory / 'request').open('wb') as stream:
                    pickle.dump((kind, identity, names, {}, False, caches), stream)
                fetch_worker.run(directory)
                with (directory / '0').open('rb') as stream:
                    return pickle.load(stream)

        identity = model.Identity('Book', ['Author'], {})
        names = (broken.name, healthy.name)
        with patch.object(calibre_plugins_ui, '_initialized_plugins', [unselected, broken, healthy]), \
                patch.object(fetch_worker, 'safe_patch_plugins'), \
                patch.object(fetch_worker, 'fetch_all') as identify, \
                patch.object(fetch_worker, 'fetch_covers') as cover, \
                patch.object(fetch_worker.traceback, 'print_exc') as report:
            self.assertEqual(run('identify', {}), ('done', {healthy.name: expected}))
            identify.assert_called_once()
            broken.dump_caches.assert_called_once_with()
            unselected.dump_caches.assert_not_called()

            healthy.cache_identifier_to_cover_url('id', 'https://example.com/stale')
            caches = {source.name: expected for source in (unselected, broken, healthy)}
            self.assertEqual(run('cover', caches), ('done', None))
            cover.assert_called_once()
            broken.load_caches.assert_called_once_with(expected)
            unselected.load_caches.assert_not_called()
            self.assertEqual(healthy.dump_caches(), expected)
            self.assertEqual(report.call_count, 2)

    def test_configuration_failure_does_not_block_initial_fetch_or_retry(self):
        class TestSource(Source):
            capabilities = frozenset({'identify'})

            def identify(self, log, result_queue, abort, **kwargs):
                result_queue.put(Metadata('Found Book', ['Author']))

        healthy, broken, unselected = [TestSource(None) for _ in range(3)]
        healthy.name, broken.name, unselected.name = SOURCE, 'Broken', 'Unselected'
        for source in (broken, unselected):
            source.is_configured = Mock(side_effect=ValueError('broken configuration'))
        identity = model.Identity('Book', ['Author'], {})

        def run(kind, names):
            with TemporaryDirectory() as path:
                directory = Path(path)
                with (directory / 'request').open('wb') as stream:
                    pickle.dump((kind, identity, names, {}, False, {}), stream)
                fetch_worker.run(directory)
                return [pickle.loads(event.read_bytes()) for event in sorted(directory.glob('[0-9]*'))]

        with patch.object(calibre_plugins_ui, '_initialized_plugins', [unselected, broken, healthy]):
            initial = run('identify', (healthy.name, broken.name))
            retry = run('retry-metadata', (healthy.name,))
            failed_retry = run('retry-metadata', (broken.name,))
            unselected.is_configured.assert_not_called()
            self.assertEqual(broken.is_configured.call_args_list, [call(), call()])
            self.assertEqual([(k, o.source_name, o.status) for k, o in initial[:-1]],
                             [('outcome', broken.name, model.Status.ERROR), ('outcome', healthy.name, model.Status.OK)])
            self.assertEqual([(k, o.source_name, o.status) for k, o in retry[:-1]],
                             [('outcome', healthy.name, model.Status.OK)])
            for event in (initial[0], failed_retry[0]):
                self.assertEqual(event[0], 'outcome')
                self.assertEqual(event[1].error, 'broken configuration')
                self.assertIn('ValueError: broken configuration', event[1].log)

    def test_configuration_exception_has_a_failure_chip_log_and_retry(self):
        class TestSource(Source):
            capabilities = frozenset({'identify'})

        broken, healthy, unconfigured = [TestSource(None) for _ in range(3)]
        broken.name, healthy.name, unconfigured.name = SOURCE, 'Healthy fixture', 'Unconfigured fixture'
        broken.is_configured = Mock(side_effect=ValueError('malformed source settings'))
        unconfigured.is_configured = Mock(return_value=False)
        self.prefs['sources'] = [p.name for p in (broken, healthy, unconfigured)]
        fixture = Path(__file__).with_name('queue_worker_source.py').resolve()
        directory = self.enterContext(TemporaryDirectory())
        configured_flag = str(Path(directory) / 'configured')
        command = fixture_worker(f'register = runpy.run_path({str(fixture)!r})["register_cached_source"]\n'
                                 f'register(d, configured_flag={configured_flag!r})\n'
                                 f'register(d, source_name={healthy.name!r})')
        with patch.object(worker_process, 'WORKER', command), \
                patch.object(ui, 'fetch_in_worker', wraps=worker_process.fetch_in_worker) as worker, \
                patch.object(ui, 'select_sources', wraps=fetch.select_sources), \
                patch.object(calibre_plugins_ui, '_initialized_plugins', [broken, healthy, unconfigured]):
            queue = self.show()
            prefetched = queue.pages[1]
            wait_until(lambda: not self.page.fetching and not prefetched.fetching)
            self.assertEqual(set(self.page.outcomes), {broken.name, healthy.name})
            self.assertEqual(self.page.outcomes[healthy.name].status, model.Status.OK)
            self.assertEqual(prefetched.outcomes[broken.name].status, model.Status.ERROR)
            chip = self.page.chips.button_for('metadata', broken.name)
            self.assertIn('malformed source settings', chip.text())
            chip.click()
            viewer = self.page.log_dialogs[('metadata', broken.name)]
            self.assertIn('ValueError: malformed source settings', viewer.browser.toPlainText())
            self.assertTrue(viewer.retry.isEnabled())
            viewer.retry.click()
            wait_until(lambda: self.page.outcomes[broken.name].status == model.Status.OK)
            self.assertIsNone(self.page.chips.button_for('metadata', broken.name))
            self.page.next.click()
            self.assertIs(self.page, prefetched)
            wait_until(lambda: prefetched.outcomes[broken.name].status == model.Status.OK)
            requests = [c.args[2] for c in worker.call_args_list if c.args[0] == 'identify' and c.args[1].title == 'Book 2']
            self.assertEqual(requests[-1], (broken.name,))
            self.page.next.click()
            wait_until(lambda: not self.page.fetching)
            self.assertEqual(self.page.outcomes[broken.name].status, model.Status.OK)

    def test_installed_action_uses_packaged_icon_and_short_label(self):
        plugin = next(p for p in calibre_plugins_ui.interface_actions() if isinstance(p, MetadataMergePlugin))
        action = plugin.load_actual_plugin(self.gui)
        action.plugin_path = plugin.plugin_path
        action.do_genesis()
        expected = QPixmap()
        with ZipFile(plugin.plugin_path) as archive:
            self.assertTrue(expected.loadFromData(archive.read('images/review-metadata.svg')))
        for qaction in (action.qaction, action.menuless_qaction):
            self.assertEqual(qaction.text(), 'Review metadata')
            self.assertEqual(qaction.toolTip(), 'Review metadata from all sources')
            self.assertFalse(qaction.icon().isNull())
            self.assertEqual(qaction.icon().pixmap(expected.size()).toImage(), expected.toImage())

    def test_installed_worker_handles_prefetch(self):
        queue = self.show()
        prefetched = queue.pages[1]
        wait_until(lambda: not self.page.fetching and not prefetched.fetching)
        for page in (self.page, prefetched):
            self.assertEqual(page.outcomes[SOURCE].error, 'source not enabled', page.outcomes[SOURCE].log)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'process liveness assertion uses Linux procfs')
    def test_close_joins_running_prefetch_retry_and_their_process_trees(self):
        fixture = Path(__file__).with_name('queue_worker_source.py').resolve()
        directory = self.enterContext(TemporaryDirectory(prefix='m8-worker-test-'))
        command = fixture_worker(f'runpy.run_path({str(fixture)!r})["register"](d, {directory!r})')
        seen = Path(directory)
        baseline = set(threads())
        shared = self.enterContext(worker_process.start_pipe_worker('import sys; sys.stdin.read()'))
        source = SimpleNamespace(name=SOURCE, uses_camoufox_worker=True)
        with patch.object(worker_process, 'WORKER', command), \
                patch.object(ui, 'select_sources', side_effect=lambda cap, names: {SOURCE: source} if cap == 'identify' else {}), \
                patch.object(ui, 'env_for_metadata_jobs', return_value={ENV_VAR: 'fixture-browser-socket'}):
            queue = self.show()
            first = self.page
            wait_until(lambda: not first.fetching and (seen / 'prefetch').exists())
            outcome = first.outcomes[SOURCE]
            self.assertEqual(outcome.error, 'HTTP 403', outcome.log)
            self.assertIn('Fixture initial failure', outcome.log)
            viewer = first.show_log('metadata', SOURCE)
            viewer.retry.click()
            wait_until(lambda: (seen / 'retry').exists())
            process_ids = [int(pid) for name in ('prefetch', 'retry') for pid in (seen / name).read_text().split()]
            self.assertEqual(len(process_ids), 4)
            self.assertTrue(all(map(process_is_live, process_ids)), process_ids)
            self.assertNotIn(os.getsid(shared.pid), {os.getsid(pid) for pid in process_ids})
            active = [t for t in threads() if t not in baseline and t.name.startswith('MetadataMerge-review')]
            self.assertEqual(len(active), 2)
            self.close()
            self.assertTrue(queue.closed)
            self.assertTrue(first.abort.is_set())
            self.assertFalse(any(t.is_alive() for t in active))
            self.assertFalse(any(map(process_is_live, process_ids)), process_ids)
            self.assertIsNone(shared.poll())
            self.assertEqual(first.outcomes[SOURCE].status, model.Status.ERROR)


if __name__ == '__main__':
    app = QApplication.instance() or Application([])
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ReviewQueueTests))
    raise SystemExit(not result.wasSuccessful())
