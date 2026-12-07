import pytest

from support import model, module, textutil

pytestmark = pytest.mark.pure


fixtures = module('tests.fixtures')
planner = module('applyplan')
merge = module('merge')

GOOGLE = 'source:Google'
GOODREADS = 'source:Goodreads'
FICTIONDB = 'source:FictionDB'
EXACT_TAG = 'Androids; Robots & Artificial Intelligences'


def test_tags_preserve_text_and_merge_case_insensitively():
    current, outcomes = fixtures.fixtures()
    current.tags += ['SCIENCE FICTION']
    state = model.ResultState(current, outcomes)
    assert state.value('tags', model.RESULT) == ['Science Fiction', 'Speculative Fiction']
    state.toggle_tag('science fiction')
    state.toggle_tag(EXACT_TAG)
    state.toggle_tag('Fantasy')
    assert state.value('tags', model.RESULT) == ['Speculative Fiction', EXACT_TAG, 'Fantasy']
    assert state.select('tags', GOOGLE)
    assert state.value('tags', model.RESULT) == state.value('tags', GOOGLE)
    assert EXACT_TAG in state.value('tags', model.RESULT)
    assert current.tags == ['Science Fiction', 'Speculative Fiction', 'SCIENCE FICTION']


def test_identifiers_preserve_keys_replace_conflicts_and_remove_explicitly():
    current, outcomes = fixtures.fixtures()
    outcomes[1].results[0].identifiers['goodreads'] = 'alternate'
    state = model.ResultState(current, outcomes)
    assert state.value('identifiers', model.RESULT) == current.identifiers
    assert state.identifier_alternatives('goodreads', 'alternate') == ('33387769',)
    assert state.identifier_alternatives('isbn', '9780765397539') == ()
    state.add_identifier('goodreads', 'alternate')
    state.take_all(FICTIONDB)
    assert state.value('identifiers', model.RESULT) == {
        **current.identifiers, **state.value('identifiers', FICTIONDB), 'goodreads': 'alternate'}
    state.take_all(model.CURRENT)
    assert state.value('identifiers', model.RESULT) == {**current.identifiers, **state.value('identifiers', FICTIONDB)}
    state.remove_identifier('amazon')
    assert 'amazon' not in state.value('identifiers', model.RESULT)
    assert current.identifiers['goodreads'] == '33387769'
    assert 'amazon' in current.identifiers


def test_comments_replace_append_with_break_and_accept_manual_edits():
    current, outcomes = fixtures.fixtures()
    state = model.ResultState(current, outcomes)
    assert state.select('comments', FICTIONDB)
    assert state.value('comments', model.RESULT) == 'As a...'
    state.append_comments(GOODREADS)
    assert state.value('comments', model.RESULT) == (
        '<p>As a...</p>\n<p><br></p>\n' + state.value('comments', GOODREADS))
    state.set_manual('comments', 'Fish & chips\n2 < 3')
    state.append_comments(GOODREADS)
    assert state.value('comments', model.RESULT).startswith('<p>Fish &amp; chips<br>2 &lt; 3</p>')
    state.set_manual('comments', '')
    state.append_comments(FICTIONDB)
    assert state.value('comments', model.RESULT) == 'As a...'
    assert current.comments.startswith('<p><b>A murderous')


def test_take_all_replaces_tags_and_comments_and_adds_identifiers():
    current, outcomes = fixtures.fixtures()
    state = model.ResultState(current, outcomes)
    state.toggle_tag('Fantasy')
    state.append_comments(FICTIONDB)
    state.add_identifier('extra', '123')
    state.take_all(GOOGLE)
    assert state.value('tags', model.RESULT) == state.value('tags', GOOGLE)
    assert state.value('comments', model.RESULT) == state.value('comments', GOOGLE)
    assert state.value('identifiers', model.RESULT) == {**current.identifiers, 'extra': '123'}
    empty = model.SourceResult('Empty fields', 'Known title', ['Known author'])
    state.add_outcome(model.SourceOutcome(empty.source_name, model.Status.OK, [empty]))
    state.take_all('source:Empty fields')
    assert state.value('tags', model.RESULT) == []
    assert state.value('comments', model.RESULT) is None
    assert state.value('identifiers', model.RESULT) == {**current.identifiers, 'extra': '123'}


def test_only_changed_merge_fields_are_planned_and_can_clear():
    current, _ = fixtures.fixtures()
    assert planner.plan_writes(current, dict(
        tags=[*reversed(current.tags), 'SCIENCE FICTION'],
        identifiers=dict(reversed(list(current.identifiers.items()))),
        comments='  ' + current.comments)) == []
    assert planner.plan_writes(current, {'tags': [tag.upper() for tag in current.tags]}) == []
    tags = [EXACT_TAG, EXACT_TAG.lower()]
    assert planner.plan_writes(current, dict(tags=tags)) == [planner.Write('tags', [EXACT_TAG])]
    assert planner.plan_writes(current, dict(tags=[], identifiers={}, comments=' ')) == [
        planner.Write('tags', []), planner.Write('identifiers', {}), planner.Write('comments', None)]


def test_manual_chips_deduplicate_replace_and_flag_conflicts():
    current, outcomes = fixtures.fixtures()
    state = model.ResultState(current, outcomes)
    parse = textutil.parse_manual
    assert state.add_manual_chips('tags', parse('tags', ' fantasy, Science fiction , New Tag, FANTASY'))
    assert state.value('tags', model.RESULT) == [*current.tags, 'fantasy', 'New Tag']
    assert not state.add_manual_chips('tags', parse('tags', 'FANTASY'))
    assert state.add_manual_chips('identifiers', parse('identifiers', 'Goodreads: other'))
    assert state.add_manual_chips('identifiers', parse('identifiers', 'url: https://example.test/book,1'))
    assert state.value('identifiers', model.RESULT)['url'] == 'https://example.test/book,1'
    assert state.identifier_alternatives('goodreads', 'other') == ('33387769',)
    assert state.identifier_alternatives('goodreads', '33387769') == ('other',)
    assert not state.add_manual_chips('identifiers', parse('identifiers', 'GOODREADS:other'))


@pytest.mark.parametrize('text', ['goodreads', 'goodreads:', ':123', 'bad,key:value'])
def test_manual_identifier_requires_nonempty_key_and_value(text):
    with pytest.raises(ValueError, match='key:value'):
        textutil.parse_manual('identifiers', text)


@pytest.mark.parametrize(('value', 'expected'), [
    ('0-7653-9753-6', '9780765397539'), ('0 8044 2957 x', '9780804429573'),
    ('978-0-7653 9753-9', '9780765397539'), ('0-7653-9753-0', '0-7653-9753-0'),
    ('9780765397530', '9780765397530'), ('0000000000', '0000000000'),
])
def test_normalize_isbn(value, expected):
    assert merge.normalize_isbn(value) == expected


def test_equivalent_isbn_encodings_do_not_conflict_or_require_a_write():
    current, outcomes = fixtures.fixtures()
    current.identifiers['isbn'] = '0-7653-9753-6'
    outcomes[0].results[0].identifiers['isbn'] = '0 7653 9753 6'
    state = model.ResultState(current, outcomes)
    for key in (model.CURRENT, model.RESULT, FICTIONDB, GOODREADS):
        assert state.value('identifiers', key)['isbn'] == '9780765397539'
    assert not state.identifier_alternatives('isbn', '9780765397539')
    assert not state.add_manual_chips('identifiers', textutil.parse_manual('identifiers', 'isbn:0-7653-9753-6'))
    assert planner.plan_writes(current, {'identifiers': state.value('identifiers', model.RESULT)}) == []
    writes = planner.plan_writes(current, {'identifiers': {'isbn': '0 8044 2957 X'}})
    assert writes == [planner.Write('identifiers', {'isbn': '9780804429573'})]
