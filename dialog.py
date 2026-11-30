from threading import Event

from qt.core import QAbstractItemDelegate, QDialog, QDialogButtonBox, QLabel, QVBoxLayout, Qt, pyqtSignal

from .coverstrip import CoverStrip
from .grid import MetadataGrid
from .model import ResultState, SourceResult, Status


class MetadataMergeDialog(QDialog):
    apply_requested = pyqtSignal()

    def __init__(self, current=None, outcomes=(), parent=None, total_sources=None,
                 book_number=1, book_count=1, lang_name=lambda code: code, abort=None,
                 current_cover=None, language_ok=None):
        super().__init__(parent)
        self.abort = abort if abort is not None else Event()
        self.current = current or SourceResult('Current', '')
        self.state = ResultState(self.current, outcomes)
        self.outcomes = {o.source_name: o for o in outcomes}
        self.total_sources = len(self.outcomes) if total_sources is None else total_sources
        self.closed = False
        self.cover_outcomes = {}
        self.cover_total = None
        self.setWindowTitle('Metadata Merge')
        layout = QVBoxLayout(self)
        self.heading = QLabel(f'{self.current.title} — {" & ".join(self.current.authors)}\nBook {book_number} of {book_count}', self)
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)
        self.status = QLabel(self)
        layout.addWidget(self.status)
        layout.addWidget(QLabel('Click a value to select it · Click a column heading to take all · Double-click Result or press F2 to edit', self))
        layout.addWidget(QLabel('Toggle tags · Click Result chips to remove them · Type new tags or identifiers and press Enter · Append comments with + or Shift-click', self))
        self.grid = MetadataGrid(self.state, lang_name, self, language_ok)
        layout.addWidget(self.grid, 1)
        self.covers = CoverStrip(self.state, current_cover, self)
        layout.addWidget(self.covers)
        self.chips = QLabel(self)
        self.chips.setTextFormat(Qt.TextFormat.PlainText)
        self.chips.setWordWrap(True)
        layout.addWidget(self.chips)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.previous = self.buttons.addButton('Previous', QDialogButtonBox.ButtonRole.ActionRole)
        self.previous.setEnabled(False)
        self.apply_next = self.buttons.addButton('Apply', QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_next.clicked.connect(self.request_apply)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.finished.connect(self._finished)
        self.update_status()
        self.resize(1180, min(945, self.screen().availableGeometry().height() - 48))

    def request_apply(self):
        editor = self.grid.active_editor
        if editor is not None:
            if not self.grid.commit_edit(self.grid.currentRow(), editor.text()):
                return
            self.grid.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)
        if self.grid.invalid_edits:
            row = next(iter(self.grid.invalid_edits))
            self.grid.show_edit_error(row, self.grid.invalid_edits[row][1])
            self.grid.setCurrentCell(row, self.grid.columnCount() - 1)
            self.grid.editItem(self.grid.currentItem())
            return
        if self.grid.focus_pending_chip_entry():
            return
        self.apply_requested.emit()

    def _finished(self, result):
        self.closed = True
        self.abort.set()

    def add_outcome(self, outcome):
        if self.closed:
            return
        self.outcomes[outcome.source_name] = outcome
        if self.state.add_outcome(outcome):
            self.grid.render()
        self.update_status()

    def set_total_sources(self, total):
        self.total_sources = total
        self.update_status()

    def start_covers(self, total):
        if not self.closed:
            self.cover_total = total
            self.update_status()

    def add_cover(self, cover):
        if not self.closed:
            self.covers.add_cover(cover)
            self.update_status()

    def add_cover_outcome(self, outcome):
        if not self.closed:
            self.cover_outcomes[outcome.source_name] = outcome
            self.update_status()

    def update_status(self):
        finished = sum(o.status != Status.RUNNING for o in self.outcomes.values())
        self.status.setText(f'Fetching {finished} of {self.total_sources} sources…' if finished < self.total_sources else f'Finished {finished} sources')
        if self.cover_total is not None:
            completed = len(self.cover_outcomes)
            phase = 'Fetching covers' if completed < self.cover_total else 'Finished covers'
            self.status.setText(f'{phase}: {completed} of {self.cover_total} sources · {self.covers.count() - 1} covers')
        hidden = [f'{o.source_name}: {o.status.value if isinstance(o.status, Status) else o.status}' +
                  (f' ({o.error})' if o.error else '') for o in self.outcomes.values()
                  if o.status != Status.OK or not any(c.label == o.source_name for c in self.state.columns)]
        hidden.extend(f'{o.source_name} covers: {o.status.value}' + (f' ({o.error})' if o.error else '')
                      for o in self.cover_outcomes.values() if o.status != Status.OK)
        self.chips.setText(' · '.join(hidden) if hidden else 'All completed sources returned metadata.')
