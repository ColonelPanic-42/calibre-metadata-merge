"""Library boundary: convert library ratings to the model's 0–5 stars."""

from datetime import timezone
import os

from calibre.utils.date import is_date_undefined

from .merge import normalize_identifiers
from .model import SourceResult


def read_current(db, book_id):
    mi = db.new_api.get_metadata(book_id)
    pubdate = None if is_date_undefined(mi.pubdate) else mi.pubdate
    if pubdate is not None and pubdate.tzinfo is None:
        pubdate = pubdate.replace(tzinfo=timezone.utc)
    return SourceResult(
        source_name='Current', title=mi.title or '', authors=list(mi.authors or []),
        series=mi.series, series_index=mi.series_index,
        tags=list(mi.tags or []), publisher=mi.publisher, pubdate=pubdate,
        rating=float(mi.rating) / 2 if mi.rating is not None else None,
        languages=list(mi.languages or []), identifiers=dict(mi.get_identifiers()),
        comments=mi.comments)


def book_folder(db, book_id):
    """Absolute path of the book's library folder, or None. Does not create it."""
    path = db.new_api.get_book_path(book_id, unsafe=True)
    return os.path.join(db.new_api.backend.library_path, path) if path else None


def read_cover(db, book_id):
    return db.new_api.cover(book_id)


def apply_plan(db, book_id, writes, *, initial_identifiers=None):
    written = []
    for write in writes:
        if write.field == 'series':
            name, index = write.value
            db.new_api.set_field('series', {book_id: name})
            db.new_api.set_field('series_index', {book_id: index})
            written.extend(('series', 'series_index'))
        elif write.field == 'cover':
            db.new_api.set_cover({book_id: write.value})
            written.append('cover')
        elif write.field == 'tags':
            db.new_api.set_field('tags', {book_id: write.value}, allow_case_change=False)
            written.append('tags')
        elif write.field == 'identifiers' and initial_identifiers is not None:
            live = db.new_api.field_for('identifiers', book_id)
            initial = normalize_identifiers(initial_identifiers)
            removed = initial_identifiers.keys() - write.value.keys()
            merged = {key: value for key, value in live.items() if key not in removed}
            merged.update((key, value) for key, value in write.value.items()
                          if initial.get(key) != value)
            if merged != live:
                db.new_api.set_field('identifiers', {book_id: merged})
                written.append('identifiers')
        else:
            db.new_api.set_field(write.field, {book_id: write.value})
            written.append(write.field)
    return written
