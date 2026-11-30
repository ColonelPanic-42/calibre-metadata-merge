"""Pure rules for merging tags, identifiers and comments."""

from html import escape
from html.parser import HTMLParser
import re


def unique_tags(tags):
    by_case = {}
    for tag in tags:
        by_case.setdefault(tag.casefold(), tag)
    return list(by_case.values())


def toggle_tag(tags, tag):
    key = tag.casefold()
    tags = unique_tags(tags)
    if any(value.casefold() == key for value in tags):
        return [value for value in tags if value.casefold() != key]
    return [*tags, tag]


def merge_identifiers(selected, incoming):
    return {**selected, **incoming}


def normalize_isbn(value):
    if not value:
        return value
    isbn = re.sub(r'[^0-9X]', '', value.upper())
    if len(isbn) not in (10, 13) or len(set(isbn)) == 1:
        return value
    if len(isbn) == 10:
        if not isbn[:9].isdigit():
            return value
        check = sum(i * int(digit) for i, digit in enumerate(isbn[:9], 1)) % 11
        if isbn[-1] != ('X' if check == 10 else str(check)):
            return value
        prefix = '978' + isbn[:9]
        return prefix + isbn13_check_digit(prefix)
    if isbn[:12].isdigit() and isbn[-1] == isbn13_check_digit(isbn):
        return isbn
    return value


def isbn13_check_digit(isbn):
    return str(-sum(int(digit) * (3 if i % 2 else 1) for i, digit in enumerate(isbn[:12])) % 10)


def normalize_identifiers(identifiers):
    return {key: normalize_isbn(value) if key == 'isbn' else value
            for key, value in identifiers.items()}


def without_identifier(selected, key):
    return {name: value for name, value in selected.items() if name != key}


def identifier_alternatives(key, value, mappings):
    return tuple(dict.fromkeys(m[key] for m in mappings if key in m and m[key] != value))


def append_comments(current, incoming):
    if not incoming or not incoming.strip():
        return current
    if not current or not current.strip():
        return incoming
    return f'{comment_fragment(current)}\n<p><br></p>\n{comment_fragment(incoming)}'


def comment_fragment(text):
    if re.search(r'</?[a-zA-Z][^>]*>', text):
        return text
    return '<p>' + '<br>'.join(escape(line) for line in text.splitlines()) + '</p>'


class CommentLabel(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.parts = []
        self.feed(comment_fragment(text))
        self.close()

    def handle_data(self, text):
        self.parts.append(text)


def comment_label(text):
    return ' '.join(' '.join(CommentLabel(text or '').parts).split())
