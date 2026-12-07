"""Plain Python fetch values. Downloaded ratings are on the 0–5 scale."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from copy import deepcopy

from .merge import (
    append_comments, identifier_alternatives, merge_identifiers, normalize_identifiers,
    toggle_tag, unique_tags, without_identifier,
)


class Status(str, Enum):
    RUNNING = 'running'
    OK = 'ok'
    EMPTY = 'empty'
    ERROR = 'error'
    ABORTED = 'aborted'


@dataclass
class Identity:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    identifiers: dict[str, str] = field(default_factory=dict)


@dataclass
class SourceResult:
    source_name: str
    title: str
    authors: list[str] = field(default_factory=list)
    series: str | None = None
    series_index: float | None = None
    tags: list[str] = field(default_factory=list)
    publisher: str | None = None
    pubdate: datetime | None = None
    rating: float | None = None
    languages: list[str] = field(default_factory=list)
    identifiers: dict[str, str] = field(default_factory=dict)
    comments: str | None = None
    relevance: int = 0


@dataclass
class SourceOutcome:
    source_name: str
    status: Status = Status.RUNNING
    results: list[SourceResult] = field(default_factory=list)
    log: str = ''
    elapsed: float = 0.0
    error: str | None = None
    configuration_error: bool = False


@dataclass
class CoverResult:
    source_name: str
    width: int
    height: int
    fmt: str | None
    data: bytes


def is_junk(result: SourceResult) -> bool:
    return (not result.title or result.title == 'Unknown') and (
        not result.authors or result.authors == ['Unknown'])


def decide_status(result_count: int, error: str | None = None,
                  aborted: bool = False) -> Status:
    if aborted:
        return Status.ABORTED
    if error is not None:
        return Status.ERROR
    return Status.OK if result_count else Status.EMPTY


def merge_identifiers_for_covers(current: dict[str, str],
                                 outcomes: list[SourceOutcome]) -> dict[str, str]:
    """Keep current identifiers; first encountered value wins for missing keys."""
    merged = dict(current)
    for outcome in outcomes:
        for result in outcome.results:
            if not is_junk(result):
                for key, value in result.identifiers.items():
                    merged.setdefault(key, value)
    return merged


CHIP_REASON_LIMIT = 60


@dataclass(frozen=True)
class FailureChip:
    kind: str  # 'metadata' or 'cover'
    source_name: str
    label: str
    tooltip: str
    failed: bool


def failure_chips(outcomes, cover_outcomes=(), shown=()):
    """Split finished outcomes into (failed, quiet) chips, in the given order.

    Failed: error or aborted, labelled with the short reason. Quiet: sources
    hidden from the grid because they returned nothing usable (empty, or ok
    with no column in `shown`). Running sources and shown columns get no chip.
    """
    failed, quiet = [], []
    for kind, items in (('metadata', outcomes), ('cover', cover_outcomes)):
        suffix = '' if kind == 'metadata' else ' covers'
        for outcome in items:
            name = outcome.source_name
            status = Status(outcome.status)
            if status in (Status.ERROR, Status.ABORTED):
                reason = outcome.error or status.value
                short = reason if len(reason) <= CHIP_REASON_LIMIT else reason[:CHIP_REASON_LIMIT - 1] + '…'
                failed.append(FailureChip(kind, name, f'{name}{suffix}: {short}',
                                          f'{name}{suffix} {status.value}: {reason}. Click to show the log.', True))
            elif status == Status.EMPTY or (kind == 'metadata' and status == Status.OK and name not in shown):
                quiet.append(FailureChip(kind, name, name + suffix,
                                         f'{name}{suffix} returned nothing usable. Click to show the log.', False))
    return failed, quiet


MERGE_FIELDS = ('tags', 'identifiers', 'comments')
FIELDS = ('title', 'authors', 'series', 'publisher', 'pubdate', 'rating', 'languages', *MERGE_FIELDS)
FIELD_LABELS = dict(zip(FIELDS, ('Title', 'Authors', 'Series', 'Publisher', 'Published', 'Rating', 'Languages',
                                 'Tags', 'Identifiers', 'Comments')))
CURRENT = 'current'
RESULT = 'result'


@dataclass
class Column:
    key: str
    label: str
    result: SourceResult | None = None


class CellKind(str, Enum):
    SAME = 'same'
    MISSING = 'missing'
    DIFFERS = 'differs'


@dataclass
class CellState:
    kind: CellKind
    is_selected: bool


@dataclass
class FieldValue:
    value: object
    selected_column: str | None = CURRENT
    manual: bool = False
    replace_tags: bool = False
    current_appends: tuple[str, ...] = ()
    collection_edits: dict[str, str | None] = field(default_factory=dict)


def field_value(result, field):
    return (result.series, result.series_index) if field == 'series' else getattr(result, field)


def collection_items(field, value):
    return {tag.casefold(): tag for tag in value} if field == 'tags' else value


class ResultState:
    def __init__(self, current, outcomes=()):
        self.current = current
        self.columns = [Column(CURRENT, 'Current', current), Column(RESULT, 'Result')]
        self.fields = {f: FieldValue(deepcopy(self.value(f, CURRENT))) for f in FIELDS}
        self.selected_cover: CoverResult | None = None
        for outcome in outcomes:
            self.add_outcome(outcome)

    def add_outcome(self, outcome):
        results = [r for r in outcome.results if not is_junk(r)]
        if outcome.status != Status.OK or not results:
            return False
        key = 'source:' + outcome.source_name
        column = Column(key, outcome.source_name, min(results, key=lambda r: r.relevance))
        for i, existing in enumerate(self.columns):
            if existing.key == key:
                self.columns[i] = column
                return True
        self.columns.insert(-1, column)
        return True

    def remove_outcome(self, source_name):
        """Remove a source column without discarding values the user already chose."""
        key = 'source:' + source_name
        for i, existing in enumerate(self.columns):
            if existing.key == key:
                del self.columns[i]
                return True
        return False

    def refresh_current(self, current):
        previous = {field: self.value(field, CURRENT) for field in FIELDS}
        self.current = current
        self.columns[0] = Column(CURRENT, 'Current', current)
        for field, selected in self.fields.items():
            latest = self.value(field, CURRENT)
            if latest == previous[field]:
                continue
            if field == 'identifiers' or (field == 'tags' and not selected.replace_tags):
                items = dict(collection_items(field, latest))
                for key, value in selected.collection_edits.items():
                    if value is None:
                        items.pop(key, None)
                    elif field == 'tags':
                        items.setdefault(key, value)
                    else:
                        items[key] = value
                selected.value = list(items.values()) if field == 'tags' else items
            elif field == 'comments' and selected.current_appends:
                from .textutil import append_missing_comment

                for fragment in selected.current_appends:
                    latest = append_missing_comment(latest, fragment)
                selected.value = latest
            elif selected.selected_column == CURRENT and selected.value == previous[field]:
                selected.value = deepcopy(latest)

    def edit_collection(self, field, value, column=None, *, manual=False):
        selected = self.fields[field]
        edits = selected.collection_edits.copy()
        if not selected.replace_tags:
            before = collection_items(field, selected.value)
            after = collection_items(field, value)
            baseline = collection_items(field, self.value(field, CURRENT))
            for key in dict.fromkeys((*before, *after)):
                if before.get(key) == after.get(key):
                    continue
                new_value = after.get(key)
                matches_baseline = (key in after) == (key in baseline) if field == 'tags' else new_value == baseline.get(key)
                if matches_baseline:
                    edits.pop(key, None)
                else:
                    edits[key] = new_value
        self.fields[field] = FieldValue(value, column, manual, replace_tags=selected.replace_tags, collection_edits=edits)

    def value(self, field, column):
        if column == RESULT:
            return self.fields[field].value
        result = next(c.result for c in self.columns if c.key == column)
        value = field_value(result, field)
        if field == 'tags':
            return unique_tags(value)
        if field == 'identifiers':
            return normalize_identifiers(value)
        return value

    def select(self, field, column):
        from .textutil import normalized

        if column == RESULT:
            return False
        value = self.value(field, column)
        if field == 'identifiers':
            if not value:
                return False
            self.edit_collection(field, merge_identifiers(self.value(field, RESULT), value), column)
            return True
        if field != 'tags' and normalized(field, value) is None:
            return False
        self.fields[field] = FieldValue(deepcopy(value), column, replace_tags=field == 'tags' and column != CURRENT)
        return True

    def take_all(self, column):
        if column == RESULT:
            return
        for field in FIELDS:
            if field != 'identifiers' and (column == CURRENT or field in ('tags', 'comments')):
                self.fields[field] = FieldValue(deepcopy(self.value(field, column)), column,
                                                replace_tags=field == 'tags' and column != CURRENT)
            else:
                self.select(field, column)

    def toggle_tag(self, tag):
        self.edit_collection('tags', toggle_tag(self.value('tags', RESULT), tag))

    def add_identifier(self, key, value):
        selected = self.value('identifiers', RESULT)
        self.edit_collection('identifiers', merge_identifiers(selected, normalize_identifiers({key: value})))

    def remove_identifier(self, key):
        self.edit_collection('identifiers', without_identifier(self.value('identifiers', RESULT), key))

    def add_manual_chips(self, field, values):
        selected = self.fields[field]
        if field == 'tags':
            merged = unique_tags([*selected.value, *values])
        else:
            merged = merge_identifiers(selected.value, normalize_identifiers(values))
        if merged == selected.value:
            return False
        self.edit_collection(field, merged, manual=True)
        return True

    def identifier_alternatives(self, key, value):
        return identifier_alternatives(key, value, (self.value('identifiers', c.key) for c in self.columns))

    def append_comments(self, column):
        from .textutil import append_missing_comment

        selected = self.fields['comments']
        fragment = self.value('comments', column)
        if not fragment or not fragment.strip():
            return
        if selected.current_appends or selected.selected_column == CURRENT:
            appends = selected.current_appends
            if fragment not in appends:
                appends = (*appends, fragment)
            self.fields['comments'] = FieldValue(append_missing_comment(selected.value, fragment), None,
                                                  current_appends=appends)
        else:
            self.fields['comments'] = FieldValue(append_comments(selected.value, fragment), None)

    def set_manual(self, field, value):
        if field == 'tags':
            value = unique_tags(value)
        elif field == 'identifiers':
            self.edit_collection(field, normalize_identifiers(value), manual=True)
            return
        self.fields[field] = FieldValue(deepcopy(value), None, True, replace_tags=field == 'tags')

    def select_cover(self, cover: CoverResult | None):
        self.selected_cover = deepcopy(cover)

    def cell_state(self, field, column):
        from .textutil import normalized

        value = normalized(field, self.value(field, column))
        current = normalized(field, field_value(self.current, field))
        kind = CellKind.MISSING if value is None else CellKind.SAME if value == current else CellKind.DIFFERS
        return CellState(kind, self.fields[field].selected_column == column)
