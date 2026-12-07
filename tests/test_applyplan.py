from copy import deepcopy
import os
import time

import pytest

from support import model, module

pytestmark = pytest.mark.pure


planner = module('applyplan')
fixtures = module('tests.fixtures')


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


def values(current):
    return {field: deepcopy(model.field_value(current, field)) for field in model.FIELDS}


@pytest.mark.parametrize('field,value,library', [
    ('title', 'A new title', 'A new title'), ('authors', ['New Author'], ['New Author']),
    ('series', ('Another Series', 2), ('Another Series', 2.0)),
    ('series', ('The Murderbot Diaries', 2), ('The Murderbot Diaries', 2.0)),
    ('series', ('Another Series', None), ('Another Series', 1.0)),
    ('publisher', 'New Publisher', 'New Publisher'), ('rating', 4.9, 9),
    ('rating', 4.4, 8), ('rating', 3.5, 7), ('rating', 0, 0),
    ('languages', ['fra'], ['fra']),
])
def test_changed_field_only(field, value, library):
    current, _ = fixtures.fixtures()
    result = values(current)
    result[field] = value
    assert planner.plan_writes(current, result) == [planner.Write(field, library)]


def test_unchanged_and_normalized_equal_values():
    current, _ = fixtures.fixtures()
    result = values(current)
    assert planner.plan_writes(current, result) == []
    assert planner.plan_writes(current, {}) == []
    result.update(title='  All  Systems Red ', authors=[' Martha   Wells '],
                  series=('the murderbot diaries', None), rating=4.1,
                  pubdate=fixtures.date('2017-05-01T12:00:00+10:00'))
    assert planner.plan_writes(current, result) == []


def test_date_changed_keeps_aware_value():
    current, _ = fixtures.fixtures()
    date = fixtures.date('2017-05-02T07:00:00+00:00')
    writes = planner.plan_writes(current, {'pubdate': date})
    assert writes == [planner.Write('pubdate', date)]
    assert writes[0].value.tzinfo is not None


def test_cover_selection_and_reset_preserve_exact_data():
    current, outcomes = fixtures.fixtures()
    state = model.ResultState(current)
    assert state.selected_cover is None
    assert planner.plan_writes(current, values(current), state.selected_cover) == []
    cover = model.CoverResult('Source', 100, 200, 'jpeg', b'original image bytes')
    state.select_cover(cover)
    cover.source_name = 'Changed outside state'
    state.add_outcome(outcomes[0])
    assert state.selected_cover.source_name == 'Source'
    assert planner.plan_writes(current, values(current), state.selected_cover) == [
        planner.Write('cover', b'original image bytes')]
    state.select_cover(None)
    assert planner.plan_writes(current, values(current), state.selected_cover) == []


def test_empty_selected_cover_rejects_plan():
    current, _ = fixtures.fixtures()
    with pytest.raises(planner.ValidationError, match='no image data'):
        planner.plan_writes(current, {'publisher': 'Changed'}, model.CoverResult('Source', 0, 0, None, b''))


@pytest.mark.parametrize('field,value,library', [
    ('publisher', '', None), ('pubdate', None, None), ('rating', None, None),
    ('languages', [], []), ('series', ('', None), (None, 1.0)),
])
def test_optional_fields_clear(field, value, library):
    current, _ = fixtures.fixtures()
    assert planner.plan_writes(current, {field: value}) == [planner.Write(field, library)]


@pytest.mark.parametrize('field,value', [('title', ''), ('title', '  '), ('title', None),
                                       ('authors', []), ('authors', [' ']), ('authors', None)])
def test_required_values_reject_entire_plan(field, value):
    current, _ = fixtures.fixtures()
    with pytest.raises(planner.ValidationError, match='empty'):
        planner.plan_writes(current, {'publisher': 'Valid change', field: value})


@pytest.mark.parametrize('rating', [-1, 6, float('nan'), float('inf')])
def test_invalid_ratings(rating):
    current, _ = fixtures.fixtures()
    with pytest.raises(planner.ValidationError, match='Rating'):
        planner.plan_writes(current, {'rating': rating})


def test_write_values_are_copied_and_unknown_fields_rejected():
    current, _ = fixtures.fixtures()
    languages = ['fra']
    write = planner.plan_writes(current, {'languages': languages})[0]
    write.value.append('deu')
    assert languages == ['fra']
    with pytest.raises(planner.ValidationError, match='Unsupported'):
        planner.plan_writes(current, {'custom_field': 'Unsupported'})
