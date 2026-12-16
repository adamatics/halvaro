"""Unit tests of the key and date checks: the rule, the message that names the value, and the entity table."""
from __future__ import annotations

import datetime as dt

import pytest

import halvaro.core as core
from halvaro.pharma import ENTITIES, check_as_of, check_key
from halvaro.pharma.keys import KEY_COLUMNS
from halvaro.pharma.keys import _entity as entity


@pytest.mark.parametrize("column", sorted(KEY_COLUMNS))
def test_every_key_column_accepts_its_own_example_and_refuses_the_others(column):
    prefix = KEY_COLUMNS[column]
    assert check_key(column, f"{prefix}-000123") == f"{prefix}-000123"
    other = next(p for c, p in KEY_COLUMNS.items() if p != prefix)
    with pytest.raises(core.FrameError, match=column):
        check_key(column, f"{other}-000123")


@pytest.mark.parametrize("bad", ["", "PHITM-1", "phitm-000001", "PHITM-0000011", " PHITM-000001", "PHITM-000001\n", None, 7, ["PHITM-000001"]])
def test_a_key_that_is_not_prefix_dash_six_digits_is_refused(bad):
    with pytest.raises(core.FrameError, match="PHITM-000001"):
        check_key("itm_key", bad)


def test_an_unknown_column_lists_the_known_ones():
    with pytest.raises(core.FrameError) as e:
        check_key("emp_key", "EMP-000001")
    assert "itm_key" in str(e.value) and "emp_key" in str(e.value)


def test_the_entity_table_has_unique_keys_prefixes_and_paths():
    cols = [e.key_column for e in ENTITIES.values()]
    prefixes = [e.prefix for e in ENTITIES.values()]
    paths = [e.path for e in ENTITIES.values()]
    assert len(set(cols)) == len(set(prefixes)) == len(set(paths)) == len(ENTITIES) == 8
    assert all(e.pattern.fullmatch(e.example) and e.path.startswith("/") for e in ENTITIES.values())
    assert entity("item").key_column == "itm_key"
    with pytest.raises(core.FrameError, match="supplier"):
        entity("people")


def test_as_of_takes_a_date_or_text_and_nothing_else():
    assert check_as_of("2026-11-09") == dt.date(2026, 11, 9) == check_as_of(dt.date(2026, 11, 9))
    for bad in ("2026-02-30", "2026-11-9", "09/11/2026", "2026-11-09T00:00:00", 20261109, None):
        with pytest.raises(core.FrameError, match="as_of"):
            check_as_of(bad)
    with pytest.raises(core.FrameError, match="time"):
        check_as_of(dt.datetime(2026, 11, 9, 12, 0))


def test_a_day_after_the_data_date_is_refused_and_the_data_date_itself_is_not():
    assert check_as_of("2026-11-30", data_date="2026-11-30") == dt.date(2026, 11, 30)
    with pytest.raises(core.FrameError, match="data date"):
        check_as_of("2026-12-01", data_date=dt.date(2026, 11, 30))
    with pytest.raises(core.FrameError, match="data_date"):
        check_as_of("2026-11-01", data_date="soon")
