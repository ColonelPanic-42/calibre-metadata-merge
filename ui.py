from threading import Event, Thread

from qt.core import QObject, Qt, pyqtSignal
from calibre.customize.ui import metadata_plugins
from calibre.ebooks.metadata.sources.update import update_sources
from calibre.gui2 import error_dialog, info_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.utils.localization import calibre_langcode_to_name

from .dialog import MetadataMergeDialog
from .apply import apply_plan, read_cover, read_current
from .applyplan import plan_writes, ValidationError
from .fetch import fetch_all, fetch_covers
from .model import Identity, Status, merge_identifiers_for_covers


class FetchSignals(QObject):
    outcome = pyqtSignal(object)
    cover_started = pyqtSignal(int)
    cover = pyqtSignal(object)
    cover_outcome = pyqtSignal(object)
    done = pyqtSignal()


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
            if ids and ids[0] != dialog.book_id:
                info_dialog(self.gui, 'Metadata Merge', 'Finish or cancel the open review first.', show=True)
            return
        if not ids:
            info_dialog(self.gui, 'Metadata Merge', 'Select a book to review metadata.', show=True)
            return
        update_sources()
        db = self.gui.current_db
        current = read_current(db, ids[0])
        sources = [p for p in metadata_plugins(['identify']) if p.is_configured()]
        cover_sources = [p for p in metadata_plugins(['cover']) if p.is_configured()]
        abort = Event()
        dialog = MetadataMergeDialog(current, parent=self.gui, total_sources=len(sources),
                                     lang_name=calibre_langcode_to_name, abort=abort,
                                     current_cover=read_cover(db, ids[0]))
        dialog.book_id = ids[0]
        dialog.apply_requested.connect(lambda: self.apply_review(dialog, db, ids[0]))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        signals = FetchSignals(self)
        signals.outcome.connect(dialog.add_outcome, Qt.ConnectionType.QueuedConnection)
        signals.cover_started.connect(dialog.start_covers, Qt.ConnectionType.QueuedConnection)
        signals.cover.connect(dialog.add_cover, Qt.ConnectionType.QueuedConnection)
        signals.cover_outcome.connect(dialog.add_cover_outcome, Qt.ConnectionType.QueuedConnection)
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
            written = apply_plan(db, book_id, writes)
        except Exception as err:
            error_dialog(dialog, 'Could not apply metadata',
                         'Some fields may already have been written. Review the library before retrying.',
                         det_msg=str(err), show=True)
            return
        if written:
            self.gui.iactions['Edit Metadata'].refresh_books_after_metadata_edit([book_id])
        dialog.accept()
