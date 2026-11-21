"""Plain Python fetch values. Downloaded ratings are on the 0–5 scale."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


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
