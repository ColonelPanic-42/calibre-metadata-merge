"""Library boundary: convert library ratings to the model's 0–5 stars."""

from datetime import timezone

from calibre.utils.date import is_date_undefined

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
