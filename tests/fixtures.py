"""PLAN fixtures; Current pubdate is midnight May 1 in Brisbane (UTC+10)."""

from datetime import datetime

from ..model import SourceOutcome, SourceResult, Status


def date(value):
    return datetime.fromisoformat(value)


def fixtures():
    current = SourceResult(
        'Current', 'All Systems Red', ['Martha Wells'], 'The Murderbot Diaries', 1.0,
        tags=['Science Fiction', 'Speculative Fiction'], publisher='Tom Doherty Associates',
        pubdate=date('2017-05-01T00:00:00+10:00'), rating=4.0, languages=['eng'],
        identifiers={'goodreads': '33387769', 'google': 'Zl5s0AEACAAJ',
                     'isbn': '9780765397539', 'amazon': 'B01MYZ8X5C'},
        comments='<p><b>A murderous android discovers itself in All Systems Red...</b></p>')
    results = [
        SourceResult('FictionDB', 'All Systems Red', ['Martha Wells'], 'Murderbot Diaries', 1.0,
                     tags=['Science Fiction', 'Speculative Fiction'],
                     pubdate=date('2017-04-30T14:00:00+00:00'),
                     identifiers={'fictiondb': 'all-systems-red~martha-wells~1640393', 'isbn': '9780765397539'},
                     comments='As a...'),
        SourceResult('Goodreads', 'All Systems Red', ['Martha Wells'], 'The Murderbot Diaries', 1.0,
                     tags=['Science Fiction', 'Fantasy', 'Adult'], publisher='Tor.com',
                     pubdate=date('2017-05-02T07:00:00+00:00'), rating=4.1, languages=['eng'],
                     identifiers={'goodreads': '33387769', 'isbn': '9780765397539'},
                     comments='<p>In a corporate-dominated spacefaring future...</p>'),
        SourceResult('Google', 'All Systems Red: The Murderbot Diaries', ['Martha Wells'],
                     publisher='Tor Publishing Group',
                     pubdate=date('2017-05-02T05:33:02.841866+00:00'), languages=['eng'],
                     tags=['Fiction', 'Science Fiction', 'Androids; Robots & Artificial Intelligences',
                           'Action & Adventure', 'Crime & Mystery'],
                     identifiers={'google': 'Zl5s0AEACAAJ', 'isbn': '9780765397539'},
                     comments='<p>Best NovellaWinner of the Alex AwardA New York Times...</p>'),
        SourceResult('OpenLibraryPlus', 'Unknown', ['Unknown'], identifiers={'openlibrary': 'OL26500848M'}),
    ]
    outcomes = [SourceOutcome(r.source_name, Status.OK, [r]) for r in results[:-1]]
    outcomes.append(SourceOutcome('OpenLibraryPlus', Status.EMPTY, [results[-1]], log='Ignored 1 junk result.'))
    for name, status, error in (
        ('Barnes & Noble', Status.EMPTY, None), ('ISFDB3', Status.ERROR, 'HTTP 403'),
        ('Smashwords Metadata', Status.EMPTY, None), ('Wikidata', Status.ERROR, 'HTTP 429'),
        ('Edelweiss', Status.EMPTY, None),
    ):
        outcomes.append(SourceOutcome(name, status, error=error))
    return current, outcomes
