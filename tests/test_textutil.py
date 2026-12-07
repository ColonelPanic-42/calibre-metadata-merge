from datetime import datetime, timezone
import os
import time

import pytest

from support import textutil as text

pytestmark = pytest.mark.pure


@pytest.fixture(autouse=True)
def brisbane():
    old = os.environ.get('TZ')
    os.environ['TZ'] = 'Australia/Brisbane'
    time.tzset()
    yield
    if old is None:
        os.environ.pop('TZ', None)
    else:
        os.environ['TZ'] = old
    time.tzset()


def test_strings_authors_series():
    assert text.normalized('title', '  Cafe\u0301  Book ') == 'Café Book'
    assert text.normalized('title', 'Book') != text.normalized('title', 'book')
    assert text.normalized('publisher', ' A\n B ') == 'A B'
    assert text.normalized('authors', [' A  B', ' C ']) == ('A B', 'C')
    assert text.display('authors', ['A', 'B']) == 'A & B'
    assert text.normalized('series', ('THE Murderbot Diaries', None)) == text.normalized('series', ('The Murderbot Diaries', 1))
    assert text.normalized('series', ('Murderbot Diaries', 1)) != text.normalized('series', ('The Murderbot Diaries', 1))
    assert text.display('series', ('The Murderbot Diaries', None)) == 'The Murderbot Diaries [1]'
    assert text.display('series', ('Series', 1.5)) == 'Series [1.5]'


@pytest.mark.parametrize('stamp,expected', [
    ('2017-04-30T14:00:00+00:00', '2017-05-01'),
    ('2017-05-02T07:00:00+00:00', '2017-05-02'),
    ('2017-05-02T05:33:02.841866+00:00', '2017-05-02'),
    ('2017-04-30T14:00:00', '2017-05-01'),
])
def test_local_dates(stamp, expected):
    value = datetime.fromisoformat(stamp)
    assert text.display('pubdate', value) == expected
    assert text.normalized('pubdate', value).isoformat() == expected


def test_rating_languages_and_empty():
    assert text.normalized('rating', 4.1) == text.normalized('rating', 4) == 4.0
    assert text.display('rating', 4.1) == '4 ★'
    assert text.normalized('rating', 4.25) == 4.5
    assert text.edit_text('rating', 4.1) == '4.1'
    assert text.normalized('languages', ['eng', 'fra']) == text.normalized('languages', ['fra', 'eng'])
    assert text.display('languages', ['eng'], lambda _: 'English') == 'English'
    for field, value in [('title', ''), ('authors', []), ('series', (None, 1)),
                         ('publisher', None), ('pubdate', None), ('rating', None), ('languages', [])]:
        assert text.display(field, value) == '—'
    assert text.display('rating', 0) == '0 ★'


def test_manual_parsing():
    assert text.parse_manual('authors', 'A & B') == ['A', 'B']
    assert text.parse_manual('series', 'Series [2.5]') == ('Series', 2.5)
    assert text.parse_manual('series', 'Series') == ('Series', 1.0)
    assert text.parse_manual('rating', '4.1') == 4.1
    assert text.parse_manual('languages', 'eng, fra') == ['eng', 'fra']
    date = text.parse_manual('pubdate', '2017-05-01')
    assert date.tzinfo is not None and text.display('pubdate', date) == '2017-05-01'
    assert text.parse_manual('publisher', '') is None


@pytest.mark.parametrize('field,value', [('rating', '6'), ('rating', 'nan'),
    ('pubdate', '2017-02-30'), ('pubdate', 'yesterday'), ('series', 'Series [nan]'),
    ('series', 'Series [bad]'), ('languages', 'English'), ('languages', 'eng,')])
def test_invalid_manual(field, value):
    with pytest.raises(ValueError):
        text.parse_manual(field, value)


@pytest.mark.parametrize('error', [OSError, OverflowError, ValueError])
def test_historical_date_fallback(monkeypatch, error):
    class HistoricalDate(datetime):
        def astimezone(self, tz=None):
            if tz is None:
                raise error('Unsupported historical timestamp')
            return super().astimezone(tz)

    class Clock:
        now = staticmethod(datetime.now)
        strptime = staticmethod(lambda text, fmt: HistoricalDate.strptime(text, fmt))

    monkeypatch.setattr(text, 'datetime', Clock)
    assert text.local_date(HistoricalDate(1900, 1, 1, 20, tzinfo=timezone.utc)).isoformat() == '1900-01-02'
    parsed = text.parse_manual('pubdate', '1900-01-01')
    assert parsed.date().isoformat() == '1900-01-01'
    assert parsed.utcoffset().total_seconds() == 10 * 3600


def test_escaped_author_ampersands():
    authors = ['A & B', 'C', 'D && E']
    edited = text.edit_text('authors', authors)
    assert edited == 'A && B & C & D &&&& E'
    assert text.parse_manual('authors', edited) == authors
    assert text.parse_manual('authors', 'A && B & C & D') == ['A & B', 'C', 'D']
    assert text.edit_text('authors', []) == ''
    assert text.parse_manual('authors', ' & & ') == []


def test_author_names_containing_and_with_round_trip():
    authors = ['American Academy of Arts and Sciences', 'An Author with Friends']
    assert text.parse_manual('authors', text.edit_text('authors', authors)) == authors
