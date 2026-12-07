"""Pure field presentation, comparison and manual-input parsing."""

from datetime import datetime, timezone
from html import escape
from html.parser import HTMLParser
import math
import re
import unicodedata

from .merge import append_comments, comment_fragment, has_markup, normalize_identifiers
from .resources import relative_resource_key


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
        if not text:
            return {}
        key, _, value = text.partition(':')
        key, value = key.strip().lower(), value.strip()
        if not key or ',' in key or not value:
            raise ValueError('Enter one identifier in key:value format.')
        return normalize_identifiers({key: value})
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


BLOCK_TAGS = frozenset(('p', 'br', 'div', 'li', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
                        'blockquote', 'ul', 'ol', 'tr', 'table', 'pre'))
CELL_TAGS = frozenset(('td', 'th'))
PREVIEW_LIMIT = 120


class _CommentText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip += 1
        elif tag in BLOCK_TAGS:
            self.parts.append('\n')
        elif tag in CELL_TAGS:
            self.parts.append(' ')

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK_TAGS:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCK_TAGS:
            self.parts.append('\n')
        elif tag in CELL_TAGS:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.skip:
            # Source line breaks inside HTML are plain whitespace.
            self.parts.append(' '.join(data.split('\n')))


def comment_text(text):
    """Plain text of comments: block tags become line breaks, other tags are
    dropped, entities decoded, whitespace collapsed and blank lines removed."""
    parser = _CommentText()
    parser.feed(comment_fragment(text))
    parser.close()
    lines = (' '.join(line.split()) for line in ''.join(parser.parts).split('\n'))
    return '\n'.join(line for line in lines if line)


VOID_TAGS = frozenset('area base br col embed hr img input link meta param source track wbr'.split())
ACTIVE_TAGS = frozenset('base embed iframe link meta object script style'.split())


class _CommentFragment(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens = []
        self.open_tags = []
        self.safe = True

    def handle_starttag(self, tag, attrs):
        names = {name for name, _ in attrs}
        if tag in ACTIVE_TAGS or len(names) != len(attrs) or any(name.startswith('on') for name in names):
            self.safe = False
            return
        attributes = tuple((name, (relative_resource_key(value) or value)
                            if name in ('href', 'src') and value else value) for name, value in sorted(attrs))
        self.tokens.append(('start', tag, attributes))
        if tag not in VOID_TAGS:
            self.open_tags.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag in VOID_TAGS:
            self.handle_starttag(tag, attrs)
        else:
            self.safe = False

    def handle_endtag(self, tag):
        if self.open_tags and self.open_tags[-1] == tag:
            self.open_tags.pop()
            self.tokens.append(('end', tag))
        else:
            self.safe = False

    def handle_data(self, data):
        value = data if 'pre' in self.open_tags else re.sub(r'[ \t\n\f\r]+', ' ', data)
        self.tokens.append(('text', value))

    def handle_comment(self, data):
        self.tokens.append(('comment', data))

    def handle_decl(self, decl):
        self.safe = False

    handle_pi = unknown_decl = handle_decl


def _normalized_fragment(text):
    parser = _CommentFragment()
    try:
        parser.feed(comment_fragment(text).strip())
        parser.close()
    except (AssertionError, ValueError):
        return []
    return parser.tokens if parser.safe and not parser.open_tags else []


def append_missing_comment(current, incoming):
    fragment = _normalized_fragment(incoming)
    if fragment:
        existing = _normalized_fragment(current)
        size = len(fragment)
        if any(token == fragment[0] and existing[i:i + size] == fragment for i, token in enumerate(existing)):
            return current
    return append_comments(current, incoming)


def clip(text, limit=PREVIEW_LIMIT):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = max(cut.rfind(' '), cut.rfind('\n'))
    if space > limit * 2 // 3:
        cut = cut[:space]
    return cut.rstrip(' \n.,;:') + '…'


def comment_preview(text, limit=PREVIEW_LIMIT):
    return clip(comment_text(text), limit)


TRACEBACK = 'Traceback (most recent call last):'


def log_html(text):
    """Escaped, preformatted log with traceback blocks and source banners in bold.

    Log text is plain and may contain fetched HTML; it is never interpreted.
    """
    if not (text or '').strip():
        return '<p><i>This source produced no log output.</i></p>'
    lines, in_traceback = [], False
    for line in text.splitlines():
        if line.startswith(TRACEBACK):
            in_traceback = True
            bold = True
        elif in_traceback and line and not line[0].isspace():
            in_traceback = False  # the exception summary closes the block
            bold = True
        else:
            bold = in_traceback or line.startswith('*' * 10)
        lines.append(f'<b>{escape(line)}</b>' if bold else escape(line))
    return '<pre style="white-space:pre-wrap">' + '\n'.join(lines) + '</pre>'
