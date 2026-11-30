"""Pure field presentation, comparison and manual-input parsing."""

from datetime import datetime, timezone
import math
import re
import unicodedata

from .merge import normalize_identifiers


def clean(value):
    return ' '.join(unicodedata.normalize('NFC', value or '').split())


def local_date(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    try:
        return value.astimezone().date()
    except (OSError, OverflowError, ValueError):
        return value.astimezone(datetime.now().astimezone().tzinfo).date()


def normalized(field, value):
    if field in ('title', 'publisher'):
        return clean(value) or None
    if field == 'authors':
        return tuple(clean(x) for x in (value or []) if clean(x)) or None
    if field == 'series':
        name, index = value or (None, None)
        return (clean(name).casefold(), 1.0 if index is None else float(index)) if clean(name) else None
    if field == 'pubdate':
        return local_date(value)
    if field == 'rating':
        return math.floor(float(value) * 2 + 0.5) / 2 if value is not None else None
    if field == 'languages':
        return tuple(sorted(set(value or []))) or None
    if field == 'tags':
        return frozenset(tag.casefold() for tag in (value or [])) or None
    if field == 'identifiers':
        return normalize_identifiers(value) if value else None
    if field == 'comments':
        return (value or '').strip() or None
    raise KeyError(field)


def display(field, value, lang_name=lambda code: code):
    norm = normalized(field, value)
    if norm is None:
        return '—'
    if field == 'authors':
        return ' & '.join(value)
    if field == 'series':
        return f'{clean(value[0])} [{norm[1]:g}]'
    if field == 'pubdate':
        return norm.isoformat()
    if field == 'rating':
        return f'{norm:g} ★'
    if field == 'languages':
        return ', '.join(lang_name(code) or code for code in value)
    return clean(value)


def number_text(value):
    """Shortest text that parses back to exactly the same float (4.0 -> '4')."""
    text = repr(float(value))
    return text[:-2] if text.endswith('.0') else text


def edit_text(field, value):
    if normalized(field, value) is None:
        return ''
    if field == 'rating':
        return number_text(value)
    if field == 'series':
        name, index = value
        return f'{clean(name)} [{number_text(1.0 if index is None else index)}]'
    if field == 'languages':
        return ', '.join(value)
    if field == 'authors':
        return ' & '.join(author.replace('&', '&&') for author in value if author)
    return display(field, value)


def edit_unchanged(field, text, value):
    """True when editor text is exactly what editing started with."""
    return text.strip() == edit_text(field, value).strip()


def parse_manual(field, text, language_ok=None):
    """language_ok: optional callable(code) -> bool, injected by the Calibre layer."""
    text = text.strip()
    if field == 'tags':
        return [tag.strip() for tag in text.split(',') if tag.strip()]
    if field == 'identifiers':
        values = {}
        for entry in text.split(',') if text else ():
            key, _, value = entry.partition(':')
            key, value = key.strip().lower(), value.strip()
            if not key or not value:
                raise ValueError('Use key:value for each identifier, separated by commas.')
            values[key] = value
        return normalize_identifiers(values)
    if not text:
        return [] if field in ('authors', 'languages') else (None, None) if field == 'series' else None
    if field in ('title', 'publisher'):
        return text
    if field == 'authors':
        text = text.replace('&&', '\uffff')
        return [author.strip().replace('\uffff', '&') for author in text.split('&') if author.strip()]
    if field == 'series':
        match = re.fullmatch(r'(.+?)\s*\[([^\[\]]+)\]', text)
        if match:
            index = float(match[2])
            if not math.isfinite(index):
                raise ValueError('Series index must be a finite number')
            return match[1].strip(), index
        if '[' in text or ']' in text:
            raise ValueError('Use Name [index]')
        return text, 1.0
    if field == 'pubdate':
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
            raise ValueError('Use YYYY-MM-DD')
        value = datetime.strptime(text, '%Y-%m-%d')
        try:
            return value.astimezone()
        except (OSError, OverflowError, ValueError):
            return value.replace(tzinfo=datetime.now().astimezone().tzinfo)
    if field == 'rating':
        rating = float(text)
        if not math.isfinite(rating) or not 0 <= rating <= 5:
            raise ValueError('Rating must be between 0 and 5 stars')
        return rating
    if field == 'languages':
        codes = [x.strip() for x in text.split(',')]
        if not all(re.fullmatch(r'[a-z]{3}', x) for x in codes):
            raise ValueError('Use comma-separated three-letter language codes')
        unknown = [x for x in dict.fromkeys(codes) if language_ok is not None and not language_ok(x)]
        if unknown:
            raise ValueError('Unknown language code: ' + ', '.join(unknown))
        return list(dict.fromkeys(codes))
    raise KeyError(field)
