from threading import Event, Thread
import traceback

from qt.core import QObject, Qt, pyqtSignal
from calibre.customize.ui import metadata_plugins
from calibre.ebooks.metadata.sources.update import update_sources
from calibre.gui2 import error_dialog, info_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.utils.localization import calibre_langcode_to_name, lang_map

from .dialog import MetadataMergeDialog
from .apply import apply_plan, book_folder, read_cover, read_current
from .applyplan import plan_writes, ValidationError
from .fetch import fetch_all, fetch_covers, fetch_source, safe_patch_plugins, source_busy
from .model import Identity, SourceOutcome, Status, merge_identifiers_for_covers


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


def start_retry(owner, dialog, kind, name, timeout=60):
    """Re-run one source for an open review on a daemon thread; results arrive by queued signals."""
    if dialog.closed or (kind, name) in dialog.retrying:
        return
    if dialog.fetching:
        dialog.retry_refused(kind, name, FETCHING_MESSAGE)
        return
    if source_busy(name):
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
            fetch_source(identity, name, covers=covers, abort=abort, timeout=timeout,
                         progress_cb=lambda o: emit(o) if not abort.is_set() else None,
                         cover_cb=(lambda c: signals.cover.emit(c) if not abort.is_set() else None) if covers else None)
        except Exception as err:
            if not abort.is_set():
                emit(SourceOutcome(name, Status.ERROR, log=traceback.format_exc(), error=str(err)[:200] or type(err).__name__))
        finally:
            signals.done.emit()

    Thread(target=run, name=f'MetadataMerge-retry-{name}', daemon=True).start()


class MetadataMergeAction(InterfaceAction):
    name = 'Metadata Merge'
    action_spec = ('Review metadata from all sources', None, None, None)
    dont_add_to = frozenset(('toolbar-device', 'context-menu-device', 'menubar-device'))

    def genesis(self):
        self.dialogs = set()
        self.qaction.triggered.connect(self.show_dialog)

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
            if self.gui.current_db is not dialog.db or (ids and ids[0] != dialog.book_id):
                info_dialog(self.gui, 'Metadata Merge', 'Finish or cancel the open review first.', show=True)
            return
        if not ids:
            info_dialog(self.gui, 'Metadata Merge', 'Select a book to review metadata.', show=True)
            return
        update_sources()
        # Apply cached source updates first: patching replaces plugin instances, so
        # anything enumerated earlier would be stale.
        safe_patch_plugins()
        db = self.gui.current_db
        current = read_current(db, ids[0])
        sources = [p for p in metadata_plugins(['identify']) if p.is_configured()]
        abort = Event()
        dialog = MetadataMergeDialog(current, parent=self.gui, total_sources=len(sources),
                                     lang_name=calibre_langcode_to_name, abort=abort,
                                     current_cover=read_cover(db, ids[0]),
                                     language_ok=lambda code: code in lang_map(),
                                     book_dir=book_folder(db, ids[0]))
        dialog.book_id = ids[0]
        dialog.source_order = tuple(p.name for p in sources)
        dialog.fetching = True
        dialog.db = db
        dialog.apply_requested.connect(lambda: self.apply_review(dialog, db, ids[0]))
        dialog.retry_requested.connect(lambda kind, name: start_retry(self, dialog, kind, name))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        signals = FetchSignals(self)
        signals.outcome.connect(dialog.add_outcome, Qt.ConnectionType.QueuedConnection)
        signals.cover_started.connect(dialog.start_covers, Qt.ConnectionType.QueuedConnection)
        signals.cover.connect(dialog.add_cover, Qt.ConnectionType.QueuedConnection)
        signals.cover_outcome.connect(dialog.add_cover_outcome, Qt.ConnectionType.QueuedConnection)
        signals.done.connect(dialog.fetch_finished, Qt.ConnectionType.QueuedConnection)
        signals.done.connect(signals.deleteLater)
        self.dialogs.add(dialog)
        dialog.finished.connect(lambda: self.dialogs.discard(dialog))
        identity = Identity(current.title, current.authors, current.identifiers)

        def finished(outcome):
            if not abort.is_set():
                signals.outcome.emit(outcome)

        def fetch():
            try:
                outcomes = fetch_all(identity, sources=sources, abort=abort, progress_cb=finished)
                if not abort.is_set():
                    # Patch and enumerate now (not before the metadata phase) so a source
                    # update cached during that phase is the instance that downloads.
                    safe_patch_plugins()
                    cover_sources = [p for p in metadata_plugins(['cover']) if p.is_configured()]
                    identifiers = merge_identifiers_for_covers(current.identifiers,
                                                              [o for o in outcomes if o.status == Status.OK])
                    signals.cover_started.emit(len(cover_sources))
                    fetch_covers(Identity(current.title, current.authors, identifiers),
                                 sources=cover_sources, abort=abort,
                                 progress_cb=lambda o: signals.cover_outcome.emit(o) if not abort.is_set() else None,
                                 cover_cb=lambda c: signals.cover.emit(c) if not abort.is_set() else None)
            finally:
                signals.done.emit()

        Thread(target=fetch, daemon=True).start()
        dialog.show()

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
        dialog.accept()
