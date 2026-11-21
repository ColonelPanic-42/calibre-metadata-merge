from threading import Event, Thread

from qt.core import QObject, Qt, pyqtSignal
from calibre.customize.ui import metadata_plugins
from calibre.ebooks.metadata.sources.update import update_sources
from calibre.gui2 import info_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.utils.localization import calibre_langcode_to_name

from .dialog import MetadataMergeDialog
from .apply import read_current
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
        current = read_current(self.gui.current_db, ids[0])
        sources = [p for p in metadata_plugins(['identify']) if p.is_configured()]
        abort = Event()
        dialog = MetadataMergeDialog(current, parent=self.gui, total_sources=len(sources),
                                     lang_name=calibre_langcode_to_name, abort=abort)
        dialog.book_id = ids[0]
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
