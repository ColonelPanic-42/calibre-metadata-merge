from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Event
import traceback

from qt.core import QIcon, QObject, Qt, pyqtSignal
from calibre.customize.zipplugin import get_icons
from calibre.gui2 import error_dialog, info_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.utils.localization import calibre_langcode_to_name, lang_map
from calibre.web.automate.metadata import env_for_metadata_jobs

from .dialog import MetadataMergeDialog
from .apply import apply_plan, book_folder, read_cover, read_current
from .applyplan import plan_writes, ValidationError
from .config import prefs
from .fetch import safe_patch_plugins, select_sources
from .model import Identity, SourceOutcome, Status, merge_identifiers_for_covers
from .worker_process import fetch_in_worker


class FetchSignals(QObject):
    outcome = pyqtSignal(object)
    cover_started = pyqtSignal(int)
    cover = pyqtSignal(object)
    cover_outcome = pyqtSignal(object)
    done = pyqtSignal()


FETCHING_MESSAGE = ('Retry is available once the initial download has finished, so that it does not '
                    'run alongside this source\'s cover download.')
BUSY_MESSAGE = ('An earlier request to this source is still running in the background (for example a '
                'timed-out attempt, or its cover download). Try again when it has finished.')


def start_retry(owner, dialog, kind, name, *, submit, worker, busy=None):
    if dialog.closed or (kind, name) in dialog.retrying:
        return
    if dialog.fetching:
        dialog.retry_refused(kind, name, FETCHING_MESSAGE)
        return
    if busy is not None and busy(name):
        dialog.retry_refused(kind, name, BUSY_MESSAGE)
        return
    covers = kind == 'cover'
    current, abort = dialog.current, dialog.abort
    identifiers = current.identifiers
    if covers:
        # Same precedence as the original cover phase: source order, not completion order.
        order = {n: i for i, n in enumerate(dialog.source_order)}
        ok = sorted((o for o in dialog.outcomes.values() if o.status == Status.OK),
                    key=lambda o: order.get(o.source_name, len(order)))
        identifiers = merge_identifiers_for_covers(identifiers, ok)
    identity = Identity(current.title, current.authors, identifiers)
    signals = FetchSignals(owner)
    if covers:
        signals.cover.connect(dialog.add_cover, Qt.ConnectionType.QueuedConnection)
        signals.cover_outcome.connect(dialog.add_cover_outcome, Qt.ConnectionType.QueuedConnection)
        emit = signals.cover_outcome.emit
    else:
        signals.outcome.connect(dialog.add_outcome, Qt.ConnectionType.QueuedConnection)
        emit = signals.outcome.emit
    signals.done.connect(signals.deleteLater)
    dialog.retry_started(kind, name)

    def run():
        try:
            outcomes = []
            cover_cb = (lambda c: signals.cover.emit(c) if not abort.is_set() else None) if covers else None
            worker('retry-' + kind, identity, (name,), abort, outcomes.append, cover_cb)
            if not abort.is_set() and outcomes:
                emit(outcomes[-1])
        except Exception as err:
            if not abort.is_set():
                emit(SourceOutcome(name, Status.ERROR, log=traceback.format_exc(), error=str(err)[:200] or type(err).__name__))
        finally:
            signals.done.emit()

    submit(run)


class ReviewQueue(QObject):
    def __init__(self, action, book_ids):
        super().__init__(action)
        self.action = action
        self.db = action.gui.current_db
        self.book_ids = tuple(book_ids)
        self.position = 0
        self.pages = {}
        self.closed = False
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='MetadataMerge-review')
        self.widths = dict(prefs['column_widths'])
        self.size = prefs['size']
        self.timeouts = dict(prefs['timeouts'])
        safe_patch_plugins()
        self.browser_env = {}
        self.worker = partial(fetch_in_worker, timeouts=self.timeouts)
        selection = prefs['sources']
        self.catalog = {cap: tuple(select_sources(cap, None)) for cap in ('identify', 'cover')}
        available = set(self.catalog['identify']) | set(self.catalog['cover'])
        self.selected_sources = available if selection is None else available & set(selection)
        self.sources = {
            cap: tuple(name for name in self.catalog[cap] if name in self.selected_sources)
            for cap in ('identify', 'cover')
        }

    def browser_env_for(self, requests):
        if not self.browser_env and any(
            getattr(source, 'uses_camoufox_worker', False)
            for capability, names in requests.items() if names
            for source in select_sources(capability, names).values()
        ):
            try:
                self.browser_env = env_for_metadata_jobs()
            except Exception:
                # Calibre checks source configuration before its worker-start error handler.
                traceback.print_exc()
        return self.browser_env

    def prepare(self, index, *, prefetch=False):
        if index in self.pages:
            return self.pages[index]
        book_id = self.book_ids[index]
        current = read_current(self.db, book_id)
        abort = Event()
        dialog = MetadataMergeDialog(current, parent=self.action.gui, total_sources=len(self.sources['identify']),
                                     book_number=index + 1, book_count=len(self.book_ids),
                                     lang_name=calibre_langcode_to_name, abort=abort,
                                     current_cover=read_cover(self.db, book_id),
                                     language_ok=lambda code: code in lang_map(), column_widths=self.widths,
                                     book_dir=book_folder(self.db, book_id), total_covers=len(self.sources['cover']))
        dialog.book_id = book_id
        dialog.source_order = self.sources['identify']
        dialog.configure_sources(self.catalog, self.selected_sources, self.sources)
        dialog.db = self.db
        dialog.review_queue = self
        dialog.prefetched = prefetch
        dialog.fetch_sources = partial(self.fetch, caches={})
        dialog.apply_requested.connect(lambda: self.action.apply_review(dialog, self.db, book_id))
        dialog.retry_requested.connect(partial(self.retry, dialog))
        dialog.sources_selected.connect(partial(self.change_sources, dialog))
        dialog.navigate.connect(lambda offset: self.show(self.position + offset))
        dialog.finished.connect(self.close)
        self.pages[index] = dialog
        self.start_download(dialog, refresh_sources=index == 0)
        return dialog

    def start_download(self, dialog, *, refresh_sources=False, recheck=None):
        requests = (self.sources if recheck is None else
                    {kind: tuple(recheck.get(kind, ())) for kind in ('identify', 'cover')})
        worker_env = self.browser_env_for(requests)
        dialog.fetching = True
        for kind, names in requests.items():
            dialog.mark_requested(kind, names)
        if requests['identify']:
            dialog.source_order = tuple(dict.fromkeys((*dialog.source_order, *requests['identify'])))
        signals = FetchSignals(self)
        signals.outcome.connect(dialog.add_outcome, Qt.ConnectionType.QueuedConnection)
        signals.cover_started.connect(dialog.start_covers, Qt.ConnectionType.QueuedConnection)
        signals.cover.connect(dialog.add_cover, Qt.ConnectionType.QueuedConnection)
        signals.cover_outcome.connect(dialog.add_cover_outcome, Qt.ConnectionType.QueuedConnection)
        signals.done.connect(partial(self.download_finished, dialog), Qt.ConnectionType.QueuedConnection)
        signals.done.connect(signals.deleteLater)
        fetch = partial(dialog.fetch_sources, worker_env=worker_env)
        self.executor.submit(self.download, dialog.current, signals, dialog.abort, refresh_sources, fetch,
                             requests, dict(dialog.outcomes) if recheck is not None else {},
                             dialog.source_order, recheck is None)

    def download_finished(self, dialog):
        if not dialog.closed:
            dialog.fetch_finished()
            self.recheck_prefetch(dialog)
            self.ensure_selected_sources(dialog)

    def change_sources(self, dialog, selected):
        if self.closed:
            return
        available = set(self.catalog['identify']) | set(self.catalog['cover'])
        self.selected_sources = set(selected) & available
        self.sources = {
            cap: tuple(name for name in self.catalog[cap] if name in self.selected_sources)
            for cap in ('identify', 'cover')
        }
        for page in self.pages.values():
            page.set_selected_sources(self.selected_sources)
        self.ensure_selected_sources(dialog)

    def missing_selected_sources(self, dialog):
        return {
            cap: tuple(name for name in self.catalog[cap]
                       if name in self.selected_sources and name not in dialog.requested_sources[cap])
            for cap in ('identify', 'cover')
        }

    def ensure_selected_sources(self, dialog):
        if self.closed or dialog.closed or dialog.fetching:
            return
        missing = self.missing_selected_sources(dialog)
        if any(missing.values()):
            self.start_download(dialog, recheck=missing)

    def recheck_prefetch(self, dialog):
        if not dialog.prefetched or dialog.fetching or dialog not in self.action.dialogs:
            return
        dialog.prefetched = False
        names = {kind: tuple(name for name, outcome in outcomes.items() if outcome.configuration_error)
                 for kind, outcomes in (('identify', dialog.outcomes), ('cover', dialog.cover_outcomes))}
        if any(names.values()):
            self.start_download(dialog, recheck=names)

    def retry(self, dialog, kind, name):
        capability = 'cover' if kind == 'cover' else 'identify'
        worker_env = self.browser_env_for({capability: (name,)})
        start_retry(self, dialog, kind, name, submit=self.executor.submit,
                    worker=partial(dialog.fetch_sources, worker_env=worker_env))

    def fetch(self, kind, identity, names, abort, outcome_cb, cover_cb=None, refresh_sources=False, *, caches, worker_env):
        updated = self.worker(kind, identity, names, abort=abort, outcome_cb=outcome_cb,
                              cover_cb=cover_cb, refresh_sources=refresh_sources, caches=caches.copy(),
                              worker_env=worker_env)
        if updated and not abort.is_set():
            caches.update(updated)

    def download(self, current, signals, abort, refresh_sources, fetch, requests, metadata, identify_order, initial):
        identifiers = current.identifiers
        try:
            for kind, emit in (('identify', signals.outcome.emit), ('cover', signals.cover_outcome.emit)):
                if abort.is_set():
                    break
                names = requests[kind]
                outcomes = {}

                def outcome(value):
                    if not abort.is_set():
                        outcomes[value.source_name] = value
                        emit(value)

                if kind == 'cover' and initial:
                    signals.cover_started.emit(len(names))
                identity = Identity(current.title, current.authors, identifiers)
                try:
                    if names:
                        fetch(kind, identity, names, abort, outcome, signals.cover.emit if kind == 'cover' else None,
                              refresh_sources=refresh_sources and kind == 'identify')
                except Exception:
                    detail = traceback.format_exc()
                    for name in names:
                        if name not in outcomes:
                            outcome(SourceOutcome(name, Status.ERROR, log=detail, error='metadata worker failed'))
                if kind == 'identify':
                    metadata.update(outcomes)
                    identifiers = merge_identifiers_for_covers(
                        identifiers, [metadata[name] for name in identify_order
                                      if name in metadata and metadata[name].status == Status.OK])
        finally:
            signals.done.emit()

    def show(self, index=0):
        if self.closed or not 0 <= index < len(self.book_ids):
            return
        previous = next(iter(self.action.dialogs), None)
        try:
            existing = index in self.pages
            dialog = self.prepare(index)
            if existing:
                dialog.refresh_current(read_current(self.db, dialog.book_id), book_folder(self.db, dialog.book_id))
        except Exception as err:
            error_dialog(self.action.gui, 'Metadata Merge', 'Could not read a book from the review queue.',
                         det_msg=str(err), show=True)
            self.close()
            return
        if previous is not None and previous is not dialog:
            self.size = (previous.width(), previous.height())
            for viewer in previous.log_dialogs.values():
                viewer.hide()
            previous.hide()
        self.position = index
        self.action.dialogs.clear()
        self.action.dialogs.add(dialog)
        if self.size:
            available = dialog.screen().availableGeometry()
            dialog.resize(min(self.size[0], available.width()), min(self.size[1], available.height()))
        dialog.grid.restore_widths()
        dialog.show()
        self.recheck_prefetch(dialog)
        self.ensure_selected_sources(dialog)
        if index + 1 < len(self.book_ids):
            try:
                self.prepare(index + 1, prefetch=True)
            except Exception:
                pass  # If the user opens this book, show the read error then.

    def applied(self, dialog):
        if self.position == len(self.book_ids) - 1:
            dialog.accept()
            return
        self.pages.pop(self.position)
        dialog.abort.set()
        # Navigation hides the old page and displays the prefetched page. If
        # revisited, an applied book must be read again from the library.
        self.show(self.position + 1)
        dialog.closed = True
        dialog.deleteLater()

    def close(self, *_):
        if self.closed:
            return
        self.closed = True
        for page in self.pages.values():
            page.abort.set()
        self.executor.shutdown(wait=True, cancel_futures=True)
        dialog = next(iter(self.action.dialogs), None)
        self.action.dialogs.clear()
        if dialog is not None:
            with prefs:
                prefs['size'] = [dialog.width(), dialog.height()]
                prefs['column_widths'] = self.widths
        for page in self.pages.values():
            page.closed = True
            page.hide()
            page.deleteLater()
        self.pages.clear()
        self.deleteLater()


class MetadataMergeAction(InterfaceAction):
    name = 'Metadata Merge'
    action_spec = ('Review metadata', None, 'Review metadata from all sources', None)
    dont_add_to = frozenset(('toolbar-device', 'context-menu-device', 'menubar-device'))

    def genesis(self):
        path = getattr(self, 'plugin_path', None)
        icon = get_icons(path, 'images/review-metadata.svg', self.name) if path else QIcon()
        if icon.isNull():
            icon = QIcon.ic('merge.png')
        self.qaction.setIcon(icon)
        self.menuless_qaction.setIcon(icon)
        self.dialogs = set()
        self.qaction.triggered.connect(self.show_dialog)

    def shutting_down(self):
        if self.dialogs:
            next(iter(self.dialogs)).reject()

    def show_dialog(self):
        if self.gui.current_view() is not self.gui.library_view:
            info_dialog(self.gui, 'Metadata Merge', 'Switch to the library to review metadata.', show=True)
            return
        ids = self.gui.library_view.get_selected_ids()
        if self.dialogs:
            dialog = next(iter(self.dialogs))
            if dialog.isMinimized():
                dialog.showNormal()
            dialog.raise_()
            dialog.activateWindow()
            # Book ids repeat across libraries, so compare the library too.
            review = getattr(dialog, 'review_queue', None)
            open_ids = review.book_ids if review else (dialog.book_id,)
            if self.gui.current_db is not dialog.db or (ids and tuple(ids) != open_ids):
                info_dialog(self.gui, 'Metadata Merge', 'Finish or cancel the open review first.', show=True)
            return
        if not ids:
            info_dialog(self.gui, 'Metadata Merge', 'Select a book to review metadata.', show=True)
            return
        ReviewQueue(self, ids).show()

    def apply_review(self, dialog, db, book_id):
        if self.gui.current_db is not db:
            error_dialog(dialog, 'Metadata Merge', 'The library changed. Close and reopen this review.', show=True)
            return
        try:
            writes = plan_writes(dialog.current, {field: selected.value for field, selected in dialog.state.fields.items()},
                                 selected_cover=dialog.state.selected_cover)
        except ValidationError as err:
            error_dialog(dialog, 'Invalid metadata', str(err), show=True)
            return
        try:
            written = apply_plan(db, book_id, writes, initial_identifiers=dialog.current.identifiers)
        except Exception as err:
            # Fields are written one by one, so some may already be saved. The review
            # compares against its original snapshot, which is now out of date, so a
            # retry could skip a needed write. Close it; reopening reads fresh values.
            error_dialog(dialog, 'Could not apply metadata',
                         'Some fields may already have been written. This review will now close; '
                         'reopen it to see the current state of the book.',
                         det_msg=str(err), show=True)
            try:
                self.gui.iactions['Edit Metadata'].refresh_books_after_metadata_edit([book_id])
            except Exception:
                pass
            dialog.reject()
            return
        if written:
            self.gui.iactions['Edit Metadata'].refresh_books_after_metadata_edit([book_id])
        review = getattr(dialog, 'review_queue', None)
        if review is None:
            dialog.accept()
        else:
            review.applied(dialog)
