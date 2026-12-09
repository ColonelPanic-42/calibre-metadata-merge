from collections import Counter
from hashlib import sha256
from threading import Event

from qt.core import (
    QAbstractItemDelegate, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QVBoxLayout, Qt, pyqtSignal,
)

from .coverstrip import CoverStrip
from .grid import MetadataGrid
from .logview import FailureChips, SourceLogDialog
from .model import ResultState, SourceResult, Status, failure_chips
from .sourcesdialog import SourceSelectionDialog


class MetadataMergeDialog(QDialog):
    apply_requested = pyqtSignal()
    navigate = pyqtSignal(int)
    # (kind, source name); kind is 'metadata' or 'cover'. The handler calls
    # retry_started or retry_refused.
    retry_requested = pyqtSignal(str, str)
    sources_selected = pyqtSignal(object)

    def __init__(self, current=None, outcomes=(), parent=None, total_sources=None,
                 book_number=1, book_count=1, lang_name=lambda code: code, abort=None,
                 current_cover=None, language_ok=None, column_widths=None, book_dir=None, total_covers=None):
        super().__init__(parent)
        self.abort = abort if abort is not None else Event()
        self.current = current or SourceResult('Current', '')
        self.state = ResultState(self.current, outcomes)
        self.outcomes = {o.source_name: o for o in outcomes}
        self.total_sources = len(self.outcomes) if total_sources is None else total_sources
        self.closed = False
        self.cover_outcomes = {}
        self.cover_total = total_covers
        self.sources_configured = False
        self.source_catalog = {'identify': (), 'cover': ()}
        self.selected_sources = set()
        self.requested_sources = {'identify': set(), 'cover': set()}
        self.hidden_outcomes = {}
        self.hidden_cover_outcomes = {}
        self.hidden_covers = {}
        self.retrying = set()
        self.retry_covers = Counter()
        self.cover_keys = set()  # (source, image digest): a retry must not add a cover twice
        self.log_dialogs = {}
        self.source_order = ()  # source names in fetch order, for merge precedence
        self.fetching = False  # the initial metadata and cover phases are still running
        self.setWindowTitle('Metadata Merge')
        layout = QVBoxLayout(self)
        self.book_position = f'Book {book_number} of {book_count}'
        self.heading = QLabel(self)
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        self.update_heading()
        layout.addWidget(self.heading)
        progress_row = QHBoxLayout()
        self.progress = QProgressBar(self)
        self.progress.setMinimum(0)
        progress_row.addWidget(self.progress, 1)
        self.sources_button = QPushButton('Sources…', self)
        self.sources_button.setToolTip('Choose which metadata sources are checked in this review')
        self.sources_button.clicked.connect(self.choose_sources)
        progress_row.addWidget(self.sources_button)
        layout.addLayout(progress_row)
        self.status = QLabel(self)
        layout.addWidget(self.status)
        layout.addWidget(QLabel('Click a value to select it · Click a column heading to take all · Double-click Result or press F2 to edit', self))
        layout.addWidget(QLabel('Toggle tags · Click Result chips to remove them · Type new tags or identifiers and press Enter · Append comments with + or Shift-click', self))
        self.grid = MetadataGrid(self.state, lang_name, self, language_ok, column_widths)
        self.grid.book_dir = book_dir  # comment images load only from here
        layout.addWidget(self.grid, 1)
        self.covers = CoverStrip(self.state, current_cover, self)
        layout.addWidget(self.covers)
        self.chips = FailureChips(self)
        self.chips.log_requested.connect(self.show_log)
        layout.addWidget(self.chips)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.previous = self.buttons.addButton('Previous', QDialogButtonBox.ButtonRole.ActionRole)
        self.previous.setEnabled(book_number > 1)
        self.previous.clicked.connect(lambda: self.navigate.emit(-1))
        self.next = self.buttons.addButton('Next', QDialogButtonBox.ButtonRole.ActionRole)
        self.next.setEnabled(book_number < book_count)
        self.next.clicked.connect(lambda: self.navigate.emit(1))
        self.next.setVisible(book_count > 1)
        self.previous.setVisible(book_count > 1)
        self.apply_next = self.buttons.addButton('Apply and next' if book_number < book_count else 'Apply',
                                               QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_next.clicked.connect(self.request_apply)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.finished.connect(self._finished)
        self.update_status()
        self.resize(1180, min(945, self.screen().availableGeometry().height() - 48))

    def update_heading(self):
        self.heading.setText(f'{self.current.title} — {" & ".join(self.current.authors)}\n{self.book_position}')

    def refresh_current(self, current, book_dir):
        if current != self.current or book_dir != self.grid.book_dir:
            self.current = current
            self.state.refresh_current(current)
            self.grid.book_dir = book_dir
            self.update_heading()
            self.grid.render()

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

    def configure_sources(self, catalog, selected, requested):
        self.source_catalog = {kind: tuple(catalog.get(kind, ())) for kind in ('identify', 'cover')}
        self.selected_sources = set(selected)
        self.requested_sources = {kind: set(requested.get(kind, ())) for kind in ('identify', 'cover')}
        self.sources_configured = True
        self.update_status()

    def mark_requested(self, kind, names):
        self.requested_sources[kind].update(names)

    def source_selected(self, name):
        return not self.sources_configured or name in self.selected_sources

    def choose_sources(self):
        if not self.sources_configured or self.closed:
            return
        chooser = SourceSelectionDialog(self.source_catalog, self.selected_sources, self)
        if chooser.exec() == QDialog.DialogCode.Accepted:
            self.sources_selected.emit(frozenset(chooser.selected_sources()))

    def hide_source(self, name):
        outcome = self.outcomes.pop(name, None)
        if outcome is not None:
            self.hidden_outcomes[name] = outcome
        changed = self.state.remove_outcome(name)
        cover_outcome = self.cover_outcomes.pop(name, None)
        if cover_outcome is not None:
            self.hidden_cover_outcomes[name] = cover_outcome
        removed = self.covers.remove_covers(name)
        if removed:
            hidden = self.hidden_covers.setdefault(name, {})
            for cover in removed:
                hidden[sha256(cover.data).digest()] = cover
        self.cover_keys = {key for key in self.cover_keys if key[0] != name}
        for kind in ('metadata', 'cover'):
            viewer = self.log_dialogs.pop((kind, name), None)
            if viewer is not None:
                viewer.close()
        return changed

    def restore_source(self, name):
        changed = False
        outcome = self.hidden_outcomes.pop(name, None)
        if outcome is not None:
            self.outcomes[name] = outcome
            changed = self.state.add_outcome(outcome)
        cover_outcome = self.hidden_cover_outcomes.pop(name, None)
        if cover_outcome is not None:
            self.cover_outcomes[name] = cover_outcome
        for digest, cover in self.hidden_covers.pop(name, {}).items():
            key = (name, digest)
            if key not in self.cover_keys and self.covers.add_cover(cover):
                self.cover_keys.add(key)
        return changed

    def set_selected_sources(self, selected):
        if self.closed or not self.sources_configured:
            return
        selected = set(selected)
        removed = self.selected_sources - selected
        added = selected - self.selected_sources
        self.selected_sources = selected
        changed = False
        for name in sorted(removed, key=str.casefold):
            changed = self.hide_source(name) or changed
        for name in sorted(added, key=str.casefold):
            changed = self.restore_source(name) or changed
        if changed:
            self.grid.render()
        self.update_status()

    def add_outcome(self, outcome):
        if self.closed:
            return
        if not self.source_selected(outcome.source_name):
            self.hidden_outcomes[outcome.source_name] = outcome
            self.outcome_finished('metadata', outcome)
            return
        self.outcomes[outcome.source_name] = outcome
        if self.state.add_outcome(outcome):
            self.grid.render()
        self.update_status()
        self.outcome_finished('metadata', outcome)

    def set_total_sources(self, total):
        self.total_sources = total
        self.update_status()

    def start_covers(self, total):
        if not self.closed:
            self.cover_total = total
            self.update_status()

    def add_cover(self, cover):
        if self.closed:
            return
        digest = sha256(cover.data).digest()
        if not self.source_selected(cover.source_name):
            self.hidden_covers.setdefault(cover.source_name, {})[digest] = cover
            return
        key = (cover.source_name, digest)
        if key in self.cover_keys:
            return
        if self.covers.add_cover(cover):
            self.cover_keys.add(key)
        else:
            return
        if ('cover', cover.source_name) in self.retrying:
            self.retry_covers[cover.source_name] += 1
        self.update_status()

    def add_cover_outcome(self, outcome):
        if self.closed:
            return
        if not self.source_selected(outcome.source_name):
            self.hidden_cover_outcomes[outcome.source_name] = outcome
            self.outcome_finished('cover', outcome)
            return
        self.cover_outcomes[outcome.source_name] = outcome
        self.update_status()
        self.outcome_finished('cover', outcome)

    def outcomes_for(self, kind):
        return self.cover_outcomes if kind == 'cover' else self.outcomes

    def show_log(self, kind, name):
        outcome = self.outcomes_for(kind).get(name)
        if self.closed or outcome is None:
            return None
        viewer = self.log_dialogs.get((kind, name))
        if viewer is None:
            viewer = SourceLogDialog(kind, outcome, self)
            viewer.retry_requested.connect(lambda: self.request_retry(kind, name))
            viewer.finished.connect(lambda: self.log_dialogs.pop((kind, name), None))
            viewer.set_retrying((kind, name) in self.retrying, self.can_retry(kind, name))
            self.log_dialogs[(kind, name)] = viewer
        viewer.show()
        viewer.raise_()
        viewer.activateWindow()
        return viewer

    def fetch_finished(self):
        self.fetching = False
        self.update_status()

    def can_retry(self, kind, name):
        # Once a source has data, re-running it would replace a column the user may
        # have picked values from (or duplicate its covers), so retry is for failures only.
        outcome = self.outcomes_for(kind).get(name)
        if outcome is None:
            return False
        if kind == 'cover':
            return outcome.status != Status.OK
        return not any(c.key == 'source:' + name for c in self.state.columns)

    def request_retry(self, kind, name):
        if not self.closed and (kind, name) not in self.retrying and self.can_retry(kind, name):
            self.retry_requested.emit(kind, name)

    def retry_started(self, kind, name):
        if self.closed:
            return
        self.retrying.add((kind, name))
        if kind == 'cover':
            self.retry_covers.pop(name, None)
        viewer = self.log_dialogs.get((kind, name))
        if viewer is not None:
            viewer.set_retrying(True)
        self.update_status()

    def retry_refused(self, kind, name, message):
        viewer = self.log_dialogs.get((kind, name))
        if viewer is not None:
            viewer.set_note(message)

    def outcome_finished(self, kind, outcome):
        key = (kind, outcome.source_name)
        retried = key in self.retrying
        self.retrying.discard(key)
        if retried:
            self.update_status()
        viewer = self.log_dialogs.get(key)
        if viewer is None:
            if retried and kind == 'cover':
                self.retry_covers.pop(outcome.source_name, None)
            return
        viewer.set_outcome(outcome)
        viewer.set_retrying(False, self.can_retry(kind, outcome.source_name))
        if not retried:
            return
        status = Status(outcome.status)
        if kind == 'cover':
            count = self.retry_covers.pop(outcome.source_name, 0)
            note = f'Retry finished ({status.value}): {count} new cover(s) added to the strip.'
        elif any(c.label == outcome.source_name for c in self.state.columns):
            note = f'Retry returned {len(outcome.results)} result(s); the {outcome.source_name} column was added.'
        else:
            note = f'Retry finished: {status.value}' + (f' ({outcome.error}).' if outcome.error else '; no usable results.')
        viewer.set_note(note)

    def progress_counts(self):
        if self.sources_configured:
            identify_names = [name for name in self.source_catalog['identify'] if name in self.selected_sources]
            cover_names = [name for name in self.source_catalog['cover'] if name in self.selected_sources]
            identify_finished = sum(
                name in self.outcomes and self.outcomes[name].status != Status.RUNNING for name in identify_names)
            cover_finished = sum(
                name in self.cover_outcomes and self.cover_outcomes[name].status != Status.RUNNING for name in cover_names)
            return identify_finished, len(identify_names), cover_finished, len(cover_names)
        identify_finished = sum(o.status != Status.RUNNING for o in self.outcomes.values())
        cover_finished = sum(o.status != Status.RUNNING for o in self.cover_outcomes.values())
        return identify_finished, self.total_sources, cover_finished, self.cover_total or 0

    def update_status(self):
        identify_finished, identify_total, cover_finished, cover_total = self.progress_counts()
        finished, total = identify_finished + cover_finished, identify_total + cover_total
        self.progress.setVisible(total > 0)
        if total:
            self.progress.setMaximum(total)
            self.progress.setValue(min(finished, total))
            self.progress.setFormat('Fetching %v of %m sources' if finished < total else 'Finished %m sources')
        else:
            self.progress.setMaximum(0)
            self.progress.setValue(0)
        parts = []
        if identify_total:
            parts.append(f'Metadata {identify_finished} of {identify_total}')
        if cover_total:
            parts.append(f'Covers {cover_finished} of {cover_total}')
        cover_count = max(0, self.covers.count() - 1)
        if cover_total or cover_count:
            parts.append(f'{cover_count} covers')
        active_retrying = {(kind, name) for kind, name in self.retrying if self.source_selected(name)}
        if active_retrying:
            names = sorted(f'{n} covers' if k == 'cover' else n for k, n in active_retrying)
            parts.append('Retrying ' + ', '.join(names))
        self.status.setText(' · '.join(parts) if parts else 'No sources selected')
        shown = {c.label for c in self.state.columns[1:-1]}
        self.chips.set_chips(*failure_chips(self.outcomes.values(), self.cover_outcomes.values(), shown),
                             active_retrying)
