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


def test_edit_text_round_trips_series_index_and_rating():
    assert text.edit_text('series', ('Original Series', 12.34567)) == 'Original Series [12.34567]'
    assert text.parse_manual('series', text.edit_text('series', ('S', 12.34567))) == ('S', 12.34567)
    assert text.edit_text('series', ('S', 1.0)) == 'S [1]'
    assert text.edit_text('series', ('S', None)) == 'S [1]'
    assert text.edit_text('series', (None, None)) == ''
    assert text.edit_text('rating', 4.0) == '4'
    assert text.edit_text('rating', 4.123456789) == '4.123456789'
    assert text.parse_manual('rating', text.edit_text('rating', 4.123456789)) == 4.123456789


def test_edit_unchanged_detects_untouched_editor_text():
    google = datetime(2017, 5, 2, 5, 33, 2, 841866, tzinfo=timezone.utc)
    assert text.edit_unchanged('pubdate', text.edit_text('pubdate', google), google)
    assert text.edit_unchanged('pubdate', ' 2017-05-02 ', google)
    assert not text.edit_unchanged('pubdate', '2017-05-03', google)
    assert text.edit_unchanged('series', 'S [12.5]', ('S', 12.5))
    assert not text.edit_unchanged('series', 'S [12.6]', ('S', 12.5))
    assert text.edit_unchanged('publisher', '', None)


def test_language_codes_are_validated_when_a_validator_is_supplied():
    known = {'eng', 'fra'}.__contains__
    assert text.parse_manual('languages', 'eng, fra', known) == ['eng', 'fra']
    with pytest.raises(ValueError, match='Unknown language code: egn'):
        text.parse_manual('languages', 'eng, egn', known)
    with pytest.raises(ValueError, match='three-letter'):
        text.parse_manual('languages', 'english', known)
    assert text.parse_manual('languages', 'egn') == ['egn']  # shape-only without a validator
