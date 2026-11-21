import importlib.util
from pathlib import Path
import sys

import pytest


spec = importlib.util.spec_from_file_location('merge_model', Path(__file__).resolve().parents[1] / 'model.py')
model = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = model
spec.loader.exec_module(model)


@pytest.mark.parametrize('title,authors,junk', [
    ('Unknown', ['Unknown'], True), ('Unknown', [], True), ('', [], True),
    ('', ['Unknown'], True), ('All Systems Red', [], False),
    ('Unknown', ['Martha Wells'], False), ('', ['Unknown', 'Martha Wells'], False),
])
def test_junk(title, authors, junk):
    result = model.SourceResult('source', title, authors, identifiers={'openlibrary': 'OL26500848M'})
    assert model.is_junk(result) is junk


@pytest.mark.parametrize('count,error,aborted,status', [
    (1, None, False, 'ok'), (0, None, False, 'empty'),
    (0, 'HTTP 403', False, 'error'), (1, 'timed out', False, 'error'),
    (0, None, True, 'aborted'), (1, 'failure', True, 'aborted'),
])
def test_status(count, error, aborted, status):
    assert model.decide_status(count, error, aborted) == status


def test_identifier_merge():
    current = {'isbn': 'current'}
    first = model.SourceResult('one', 'Book', identifiers={'isbn': 'other', 'goodreads': '1'})
    second = model.SourceResult('two', 'Book', identifiers={'goodreads': '2', 'google': '3'})
    junk = model.SourceResult('junk', 'Unknown', ['Unknown'], identifiers={'openlibrary': 'junk'})
    outcomes = [model.SourceOutcome('one', results=[first]),
                model.SourceOutcome('two', results=[second, junk])]
    assert model.merge_identifiers_for_covers(current, outcomes) == {
        'isbn': 'current', 'goodreads': '1', 'google': '3'}
    assert current == {'isbn': 'current'}
    assert first.identifiers == {'isbn': 'other', 'goodreads': '1'}


def test_empty_identifier_merge_and_independent_defaults():
    assert model.merge_identifiers_for_covers({}, []) == {}
    one, two = model.Identity(), model.Identity()
    one.identifiers['isbn'] = 'one'
    assert two.identifiers == {}
