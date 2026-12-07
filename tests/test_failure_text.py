import pytest

from support import model, module, textutil as text

pytestmark = pytest.mark.pure


fixtures = module('tests.fixtures')
Status, SourceOutcome = model.Status, model.SourceOutcome


def test_fixture_chips_split_failed_and_quiet():
    current, outcomes = fixtures.fixtures()
    state = model.ResultState(current, outcomes)
    shown = {c.label for c in state.columns[1:-1]}
    failed, quiet = model.failure_chips(outcomes, (), shown)
    assert [(c.source_name, c.label) for c in failed] == [('ISFDB3', 'ISFDB3: HTTP 403'), ('Wikidata', 'Wikidata: HTTP 429')]
    assert all(c.failed and c.kind == 'metadata' for c in failed)
    assert [c.source_name for c in quiet] == ['OpenLibraryPlus', 'Barnes & Noble', 'Smashwords Metadata', 'Edelweiss']
    assert not any(c.failed for c in quiet)
    assert 'HTTP 403' in failed[0].tooltip and 'log' in failed[0].tooltip


def test_running_and_shown_get_no_chip_and_junk_only_ok_is_quiet():
    outcomes = [SourceOutcome('Running'), SourceOutcome('Shown', Status.OK), SourceOutcome('JunkOnly', Status.OK)]
    failed, quiet = model.failure_chips(outcomes, (), {'Shown'})
    assert failed == [] and [c.source_name for c in quiet] == ['JunkOnly']


def test_cover_chips_aborted_and_long_reason():
    long = 'ValueError: ' + 'x' * 300
    failed, quiet = model.failure_chips(
        [SourceOutcome('Slow', Status.ABORTED), SourceOutcome('Broken', Status.ERROR, error=long)],
        [SourceOutcome('Google Images', Status.ERROR, error='timed out'), SourceOutcome('Open Library', Status.EMPTY),
         SourceOutcome('Goodreads', Status.OK)])
    assert [c.label for c in failed[:1]] == ['Slow: aborted']
    assert len(failed[1].label) == len('Broken: ') + model.CHIP_REASON_LIMIT and failed[1].label.endswith('…')
    assert long in failed[1].tooltip
    assert (failed[2].kind, failed[2].label) == ('cover', 'Google Images covers: timed out')
    assert [(c.kind, c.label) for c in quiet] == [('cover', 'Open Library covers')]


def test_string_statuses_are_accepted():
    failed, quiet = model.failure_chips([SourceOutcome('A', 'error', error='HTTP 500'), SourceOutcome('B', 'empty')])
    assert [c.label for c in failed] == ['A: HTTP 500'] and [c.label for c in quiet] == ['B']


LOG = '''Running identify query with parameters:
****************************** ISFDB3 (1, 0, 0) ******************************
Found 0 results
Plugin ISFDB3 failed
Traceback (most recent call last):
  File "isfdb.py", line 12, in <module>
    raise HTTPError(url, 403)
urllib.error.HTTPError: HTTP Error 403: Forbidden <b>&amp;</b>
Result <p>Comments</p> & more'''


def test_log_html_escapes_and_emphasises_traceback():
    html = text.log_html(LOG)
    assert html.startswith('<pre style="white-space:pre-wrap">') and html.endswith('</pre>')
    assert '<b>Traceback (most recent call last):</b>' in html
    assert '<b>  File &quot;isfdb.py&quot;, line 12, in &lt;module&gt;</b>' in html
    assert '<b>urllib.error.HTTPError: HTTP Error 403: Forbidden &lt;b&gt;&amp;amp;&lt;/b&gt;</b>' in html
    assert '\nResult &lt;p&gt;Comments&lt;/p&gt; &amp; more</pre>' in html
    assert '<b>****************************** ISFDB3' in html
    assert '\nFound 0 results\n' in html and '\nPlugin ISFDB3 failed\n' in html


def test_log_html_chained_and_empty():
    chained = 'Traceback (most recent call last):\n  x\nKeyError: 1\n\nDuring handling\nTraceback (most recent call last):\n  y\nValueError: 2\nafter'
    lines = text.log_html(chained).removesuffix('</pre>').split('\n')
    assert lines[2:5] == ['<b>KeyError: 1</b>', '', 'During handling']
    assert lines[-2:] == ['<b>ValueError: 2</b>', 'after']
    assert 'no log output' in text.log_html('  \n')
    assert 'no log output' in text.log_html(None)
