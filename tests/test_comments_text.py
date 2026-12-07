import pytest

from support import module, textutil as text

pytestmark = pytest.mark.pure


fixtures = module('tests.fixtures')

# Fuller fixture shapes matching the source regression fixtures.
CURRENT = ('<p><b>A murderous android discovers itself in All Systems Red...</b></p>'
           '<p><i>&ldquo;As a heartless killing machine, I was a complete failure.&rdquo;</i></p>'
           '<p>In a corporate-dominated spacefaring future, planetary missions must be approved '
           'and supplied by the Company.</p>')
GOODREADS = ('<p>In a corporate-dominated spacefaring future, planetary missions must be approved and '
             'supplied by the Company.</p><p>Exploratory teams are accompanied by Company-supplied security '
             'androids, for their own safety.</p><p>Cover art by Jaime Jones.</p>')
GOOGLE = ('<p><b>Winner: 2018 Hugo Award for Best Novella</b>Winner of the Alex AwardA New York Times '
          'and USA Today bestseller</p><p>The real blurb.</p>'
          '<p>All Systems RedArtificial ConditionRogue ProtocolExit Strategy</p>')


def test_fixture_previews_and_badges():
    current, outcomes = fixtures.fixtures()
    by_name = {o.source_name: o.results[0].comments for o in outcomes if o.results}
    assert text.comment_preview(current.comments) == 'A murderous android discovers itself in All Systems Red...'
    assert text.has_markup(current.comments)
    assert text.comment_preview(by_name['FictionDB']) == 'As a...'
    assert not text.has_markup(by_name['FictionDB'])
    assert text.comment_preview(by_name['Goodreads']) == 'In a corporate-dominated spacefaring future...'
    assert text.comment_preview(by_name['Google']) == 'Best NovellaWinner of the Alex AwardA New York Times...'
    assert text.comment_preview(by_name['OpenLibraryPlus']) == ''
    assert not text.has_markup(None)


def test_block_tags_become_lines_and_entities_decode():
    assert text.comment_text(CURRENT).split('\n') == [
        'A murderous android discovers itself in All Systems Red...',
        '\u201cAs a heartless killing machine, I was a complete failure.\u201d',
        'In a corporate-dominated spacefaring future, planetary missions must be approved and supplied by the Company.',
    ]
    html = ('<div>a<br>b<br/>c</div><ul><li>one</li><li>two</ul><h1>H1</h1><h6>H6</h6><hr>'
            'x&nbsp;&amp;&nbsp;y &lt;tag&gt; &#169;')
    assert text.comment_text(html) == 'a\nb\nc\none\ntwo\nH1\nH6\nx & y <tag> ©'


def test_adjacent_table_cells_stay_separate():
    html = '<table><tr><th>Series</th><td>Murderbot</td></tr><tr><td>Book</td><td>1</td></tr></table>'
    assert text.comment_text(html) == 'Series Murderbot\nBook 1'


def test_whitespace_collapses_and_odd_markup_does_not_crash():
    assert text.comment_text('<p>  lots \n\t of   space </p>\n\n<p></p><p> next</p>') == 'lots of space\nnext'
    assert text.comment_text('<p>Unclosed <b>bold <i>nest</p></div></span>trailing') == 'Unclosed bold nest\ntrailing'
    assert text.comment_text('<p>a</p><!-- hidden --><script>alert(1)</script><style>p{}</style><p>b') == 'a\nb'
    assert text.comment_text('<p>broken < tag & amp</p><') == 'broken < tag & amp\n<'
    assert text.comment_text('') == text.comment_text(None) == ''


def test_plain_text_is_not_unescaped_and_keeps_lines():
    assert not text.has_markup('Fish &amp; chips\n2 < 3')
    assert text.comment_text('Fish &amp; chips\n2 < 3\n\nlast') == 'Fish &amp; chips\n2 < 3\nlast'


def test_preview_clips_about_120_characters_with_ellipsis():
    preview = text.comment_preview(GOODREADS)
    assert preview.endswith('…')
    assert len(preview) <= text.PREVIEW_LIMIT + 1
    assert preview.startswith('In a corporate-dominated spacefaring future')
    assert not preview[:-1].endswith(' ')
    google = text.comment_preview(GOOGLE)
    # Run together inside the source's own paragraph; the preview cannot split it.
    assert google.startswith('Winner: 2018 Hugo Award for Best NovellaWinner of the Alex AwardA New York')
    assert len(google) <= text.PREVIEW_LIMIT + 1
    unbroken = 'x' * 300
    assert text.comment_preview(unbroken) == 'x' * text.PREVIEW_LIMIT + '…'
    short = 'Exactly short.'
    assert text.comment_preview(short) == short
