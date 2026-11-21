from threading import Event, Thread

from qt.core import QObject, Qt, pyqtSignal
from calibre.customize.ui import metadata_plugins
from calibre.ebooks.metadata.sources.update import update_sources
from calibre.gui2 import error_dialog, info_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.utils.localization import calibre_langcode_to_name

from .dialog import MetadataMergeDialog
from .apply import apply_plan, read_current
from .applyplan import plan_writes, ValidationError
from .fetch import fetch_all
from .model import Identity


class FetchSignals(QObject):
    outcome = pyqtSignal(object)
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
        abort = Event()
        dialog = MetadataMergeDialog(current, parent=self.gui, total_sources=len(sources),
                                     lang_name=calibre_langcode_to_name, abort=abort)
        dialog.book_id = ids[0]
        dialog.apply_requested.connect(lambda: self.apply_review(dialog, db, ids[0]))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        signals = FetchSignals(self)
        signals.outcome.connect(dialog.add_outcome)
        signals.done.connect(signals.deleteLater)
        self.dialogs.add(dialog)
        dialog.finished.connect(lambda: self.dialogs.discard(dialog))
        identity = Identity(current.title, current.authors, current.identifiers)

        def finished(outcome):
            if not abort.is_set():
                signals.outcome.emit(outcome)

        def fetch():
            try:
                fetch_all(identity, sources=sources, abort=abort, progress_cb=finished)
            finally:
                signals.done.emit()

        Thread(target=fetch, daemon=True).start()
        dialog.show()

    def apply_review(self, dialog, db, book_id):
        if self.gui.current_db is not db:
            error_dialog(dialog, 'Metadata Merge', 'The library changed. Close and reopen this review.', show=True)
            return
        try:
            writes = plan_writes(dialog.current, {field: selected.value for field, selected in dialog.state.fields.items()})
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
            view = self.gui.library_view
            view.model().refresh_ids([book_id], current_row=view.currentIndex().row())
        dialog.accept()
