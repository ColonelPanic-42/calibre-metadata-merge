import pytest

from support import model, module


def state():
    current, outcomes = module('tests.fixtures').fixtures()
    return model.ResultState(current, outcomes)


def test_columns_defaults_states():
    s = state()
    assert [c.label for c in s.columns] == ['Current', 'FictionDB', 'Goodreads', 'Google', 'Result']
    assert all(v.selected_column == model.CURRENT and not v.manual for v in s.fields.values())
    assert s.cell_state('title', 'source:Goodreads').kind == model.CellKind.SAME
    assert s.cell_state('title', 'source:Google').kind == model.CellKind.DIFFERS
    assert s.cell_state('publisher', 'source:FictionDB').kind == model.CellKind.MISSING
    assert s.cell_state('languages', 'source:Goodreads').kind == model.CellKind.SAME
    assert s.cell_state('series', 'source:FictionDB').kind == model.CellKind.DIFFERS
    assert s.cell_state('title', model.CURRENT).is_selected


def test_select_take_all_and_manual():
    s = state()
    assert not s.select('publisher', 'source:FictionDB')
    assert s.select('publisher', 'source:Google')
    assert s.fields['publisher'].value == 'Tor Publishing Group'
    s.take_all('source:FictionDB')
    assert s.fields['publisher'].selected_column == 'source:Google'
    assert s.fields['series'].value == ('Murderbot Diaries', 1.0)
    s.set_manual('rating', 3.5)
    assert s.fields['rating'].manual and s.fields['rating'].selected_column is None
    s.take_all(model.CURRENT)
    assert all(v.selected_column == model.CURRENT and not v.manual for v in s.fields.values())
    assert s.fields['rating'].value == 4.0


def test_progressive_preserves_edits_and_top_relevance():
    current, outcomes = module('tests.fixtures').fixtures()
    s = model.ResultState(current)
    s.set_manual('title', 'Mine')
    s.add_outcome(outcomes[0])
    s.select('series', 'source:FictionDB')
    s.add_outcome(outcomes[1])
    assert s.fields['title'].value == 'Mine' and s.fields['title'].manual
    assert s.fields['series'].selected_column == 'source:FictionDB'
    extra = model.SourceResult('Extra', 'Low', relevance=5)
    top = model.SourceResult('Extra', 'Top', relevance=0)
    s.add_outcome(model.SourceOutcome('Extra', model.Status.OK, [extra, top]))
    assert s.value('title', 'source:Extra') == 'Top'
    junk = model.SourceResult('Junk only', 'Unknown', ['Unknown'])
    assert not s.add_outcome(model.SourceOutcome('Junk only', model.Status.OK, [junk]))
    s.take_all(model.CURRENT)
    assert s.fields['title'].value == current.title


def test_empty_current_can_be_reset_and_values_are_copied():
    s = model.ResultState(model.SourceResult('Current', ''))
    s.set_manual('publisher', 'Mine')
    s.take_all(model.CURRENT)
    assert s.fields['publisher'].value is None
    s.set_manual('authors', ['A'])
    assert s.current.authors == []


def test_current_refresh_preserves_explicit_replacements():
    current = model.SourceResult('Current', 'Old title', tags=['Keep'], comments='<p>Old</p>')
    source = model.SourceResult('Source', 'Downloaded', tags=['Keep'], comments='<p>Downloaded</p>')
    s = model.ResultState(current, [model.SourceOutcome('Source', model.Status.OK, [source])])
    s.take_all('source:Source')
    s.select('title', model.CURRENT)
    s.toggle_tag('Extra')
    s.add_manual_chips('tags', ['Manual'])
    s.append_comments('source:Source')
    s.refresh_current(model.SourceResult('Current', 'New title', tags=['External'], comments='<p>New</p>'))
    assert s.value('title', model.RESULT) == 'New title'
    assert s.value('tags', model.RESULT) == ['Keep', 'Extra', 'Manual']
    assert s.value('comments', model.RESULT) == '<p>Downloaded</p>\n<p><br></p>\n<p>Downloaded</p>'


def test_comment_append_remains_pending_after_a_matching_refresh():
    current = model.SourceResult('Current', 'Book', comments='<p>Original</p>')
    source = model.SourceResult('Source', 'Book', comments='Art')
    s = model.ResultState(current, [model.SourceOutcome('Source', model.Status.OK, [source])])
    s.append_comments('source:Source')
    s.append_comments('source:Source')
    assert s.value('comments', model.RESULT) == '<p>Original</p>\n<p><br></p>\n<p>Art</p>'
    s.refresh_current(model.SourceResult('Current', 'Book', comments='<div>Original and <b>Art</b></div>'))
    assert s.value('comments', model.RESULT) == '<div>Original and <b>Art</b></div>'
    s.refresh_current(model.SourceResult('Current', 'Book', comments='<p>Artful</p>'))
    assert s.value('comments', model.RESULT) == '<p>Artful</p>\n<p><br></p>\n<p>Art</p>'


@pytest.mark.parametrize(('incoming', 'different_target', 'matching_target'), [
    ('<p><a href="https://example.test/new">Art</a></p>',
     '<p><a href="https://example.test/old">Art</a></p>',
     '<div><a href="https://example.test/new"><b>Art</b></a></div>'),
    ('<p>Art<img src="new.png" /></p>',
     '<p>Art<img src="old.png"></p>',
     '<div><b>Art</b><img alt="Art" src="new.png"></div>'),
    ('<img src="new.png" />', '<img src="old.png">', '<div><img alt="Art" src="new.png"></div>'),
], ids=['link', 'image', 'image-only'])
@pytest.mark.parametrize('refresh', [False, True], ids=['direct', 'refresh'])
def test_comment_append_keeps_new_targets(incoming, different_target, matching_target, refresh):
    current = model.SourceResult('Current', 'Book', comments='<p>Original</p>' if refresh else different_target)
    source = model.SourceResult('Source', 'Book', comments=incoming)
    s = model.ResultState(current, [model.SourceOutcome('Source', model.Status.OK, [source])])
    s.append_comments('source:Source')
    if refresh:
        s.refresh_current(model.SourceResult('Current', 'Book', comments=different_target))
    assert s.value('comments', model.RESULT) == different_target + '\n<p><br></p>\n' + incoming
    s.refresh_current(model.SourceResult('Current', 'Book', comments=matching_target))
    assert s.value('comments', model.RESULT) == matching_target
