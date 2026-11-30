"""Edge cases of the ten functions of halvaro-core that every app calls first, table driven and as properties over seeded random inputs: nulls, empty and one row frames, duplicates, unsorted input,
period boundaries, the types an API sends (text dates). Synthetic inputs only; every expected value is worked out by another route than the function."""
import datetime as dt
import fractions
import random

import numpy as np
import pandas as pd
import pytest
from halvaro.core import (
    AmbiguousKey,
    FrameError,
    PeriodError,
    add_months,
    add_working_days,
    check_contiguity,
    convert,
    guarded_sum,
    is_working_day,
    month_end,
    net_working_days,
    period_of,
    period_range,
    public_holidays,
    rdiv,
    rows_on,
    to_cents,
    working_days,
)

D = dt.date
RNG = random.Random(20261129)


# ---- money: a null is never money ---------------------------------------------------------------
@pytest.mark.parametrize("bad", [np.nan, None, np.inf, -np.inf, pd.NA])
def test_rdiv_and_convert_refuse_a_null_or_infinite_value_in_any_container(bad):
    for container in (lambda v: v, lambda v: [1, v], lambda v: pd.Series([1.0, v], dtype="object"), lambda v: np.array([1.0, np.nan if v is None or v is pd.NA else v])):
        for fn in (lambda x: rdiv(x, 2), lambda x: convert(x, "DKK", "EUR", basis="booking")):
            with pytest.raises((FrameError, TypeError)):
                fn(container(bad))


def test_the_refusal_counts_the_bad_values_and_names_the_function():
    with pytest.raises(FrameError, match=r"rdiv got 2 null or infinite value\(s\)"):
        rdiv(pd.Series([1.0, np.nan, np.inf]), 3)
    with pytest.raises(FrameError, match=r"convert got 1 null"):
        convert(pd.Series([100.0, np.nan]), "DKK", "EUR", basis="group_pay")


def test_whole_numbers_in_any_integer_container_still_work_as_before():
    assert rdiv(np.array([7, -7, 6]), 2).tolist() == [4, -4, 3]
    assert rdiv(pd.array([5, 9], dtype="Int64"), 2).tolist() == [3, 5]
    assert convert(pd.Series([746, 0, -746]), "DKK", "DKK", basis="booking").tolist() == [746, 0, -746]
    assert rdiv(np.array([], dtype="int64"), 2).tolist() == [] and rdiv(7.0, 2) == 4


def test_rdiv_equals_exact_fraction_rounding_half_away_from_zero_for_random_inputs():
    for _ in range(500):
        a, b = RNG.randint(-10**9, 10**9), RNG.randint(1, 10**4)
        q = fractions.Fraction(a, b)
        want = int(q + fractions.Fraction(1, 2)) if q >= 0 else -int(-q + fractions.Fraction(1, 2))
        assert int(rdiv(a, b)) == want, (a, b)


def test_a_split_into_equal_shares_with_rdiv_stays_within_one_cent_per_share_of_the_whole():
    for _ in range(200):
        total, n = RNG.randint(0, 10**8), RNG.randint(1, 40)
        share = int(rdiv(total, n))
        assert abs(share * n - total) <= n, (total, n)


def test_to_cents_ties_go_to_the_even_cent_and_negatives_mirror_positives():
    for cents in range(-50, 51):
        assert to_cents(cents / 100) == cents
        assert to_cents(-cents / 100) == -cents
    assert [to_cents(x) for x in (0.125, 0.135, 0.145)] == [12, 14, 14]


# ---- the calendar with the types an API sends --------------------------------------------------------
@pytest.mark.parametrize("make", [lambda d: d, lambda d: d.isoformat(), lambda d: pd.Timestamp(d), lambda d: dt.datetime(d.year, d.month, d.day, 23, 59)])
def test_the_calendar_gives_the_same_answer_for_a_date_a_text_a_timestamp_and_a_datetime(make):
    for day in (D(2026, 12, 24), D(2026, 12, 25), D(2026, 12, 26), D(2026, 11, 30)):
        assert is_working_day(make(day), "DK") == is_working_day(day, "DK")
    assert working_days(make(D(2026, 12, 21)), make(D(2026, 12, 31)), "DK") == working_days(D(2026, 12, 21), D(2026, 12, 31), "DK")
    assert add_working_days(make(D(2026, 12, 23)), 3, "DK") == add_working_days(D(2026, 12, 23), 3, "DK")


@pytest.mark.parametrize("bad", [None, pd.NaT, "31-12-2026", "2026-13-01", 20261231, 1.5, "", "2026-12"])
def test_a_value_that_is_not_a_date_is_a_period_error_that_names_the_value(bad):
    for call in (lambda: is_working_day(bad, "DK"), lambda: working_days(bad, D(2026, 12, 31), "DK"), lambda: working_days(D(2026, 12, 1), bad, "DK"), lambda: add_working_days(bad, 1, "DK")):
        with pytest.raises(PeriodError, match="must be a date like 2026-01-31"):
            call()


def test_working_days_equals_a_day_by_day_count_for_random_ranges_and_regions():
    for _ in range(60):
        start = D(2023, 1, 1) + dt.timedelta(days=RNG.randint(0, 1400))
        end = start + dt.timedelta(days=RNG.randint(0, 120))
        region = RNG.choice(["DK", "DE-HH", "DE-NI"])
        holidays = public_holidays(start.year, region) | public_holidays(end.year, region)
        want = sum(1 for i in range((end - start).days + 1) if (start + dt.timedelta(days=i)).weekday() < 5 and (start + dt.timedelta(days=i)) not in holidays)
        assert working_days(start, end, region) == want, (start, end, region)


def test_an_end_before_the_start_has_no_days_here_and_is_refused_by_net_working_days():
    assert working_days(D(2026, 12, 5), D(2026, 12, 1), "DK") == 0
    with pytest.raises(FrameError, match="is before start"):
        net_working_days(pd.DataFrame({"emp_key": ["a"], "region": ["DK"]}), pd.DataFrame({"emp_key": [], "start": [], "end": []}), D(2026, 12, 5), D(2026, 12, 1))


def test_net_working_days_counts_overlapping_and_repeated_leave_once_and_takes_text_dates():
    persons = pd.DataFrame({"emp_key": ["a", "b"], "region": ["DK", "DK"]})
    leave = pd.DataFrame({"emp_key": ["a"] * 4, "start": ["2026-12-01", "2026-12-02", "2026-12-01", "2026-12-12"], "end": ["2026-12-03", "2026-12-04", "2026-12-01", "2026-12-13"]})
    got = net_working_days(persons, leave, "2026-12-01", "2026-12-31").set_index("emp_key")
    taken = {D(2026, 12, d) for d in (1, 2, 3, 4)}
    assert got.loc["a", "leave_days"] == len(taken) and got.loc["b", "leave_days"] == 0
    assert (got["net_days"] == got["working_days"] - got["leave_days"]).all()


def test_net_working_days_leave_outside_the_period_and_an_empty_leave_frame_change_nothing():
    persons = pd.DataFrame({"emp_key": ["a"], "region": ["DK"]})
    outside = pd.DataFrame({"emp_key": ["a"], "start": [D(2025, 1, 1)], "end": [D(2025, 1, 31)]})
    for leave in (outside, outside.head(0)):
        got = net_working_days(persons, leave, D(2026, 12, 1), D(2026, 12, 31))
        assert got["leave_days"].tolist() == [0] and got["net_days"].tolist() == got["working_days"].tolist()


# ---- periods ------------------------------------------------------------------------------------
def test_add_months_is_reversible_and_period_range_has_one_period_per_month_for_random_periods():
    for _ in range(300):
        y, m, n = RNG.randint(1, 9000), RNG.randint(1, 12), RNG.randint(-2000, 2000)
        p = f"{y:04d}-{m:02d}"
        q = add_months(p, n)
        assert add_months(q, -n) == p
        lo, hi = sorted((p, q))
        assert len(period_range(lo, hi)) == abs(n) + 1 and period_range(lo, hi)[0] == lo and period_range(lo, hi)[-1] == hi


@pytest.mark.parametrize("n", [1.5, "3", None, np.float64(2.0)])
def test_add_months_refuses_a_number_of_months_that_is_not_whole(n):
    with pytest.raises(PeriodError, match="whole number of months"):
        add_months("2026-01", n)


def test_add_months_takes_numpy_integers_and_period_of_a_null_says_what_it_wants():
    assert add_months("2026-11", np.int64(3)) == "2027-02"
    for bad in (pd.NaT, None, "2026-02-28"):
        with pytest.raises(PeriodError, match="period_of takes a date or a timestamp"):
            period_of(bad)


def test_month_end_is_the_day_before_the_next_month_start_in_leap_and_century_years():
    for p, last in (("2024-02", 29), ("2100-02", 28), ("2000-02", 29), ("1900-02", 28), ("2026-12", 31), ("2026-04", 30)):
        assert month_end(p).day == last


# ---- effective dating ----------------------------------------------------------------------------
TERMS = pd.DataFrame({"emp_key": ["a", "a", "b", "c"], "valid_from": [D(2025, 1, 1), D(2026, 1, 1), D(2025, 1, 1), D(2026, 6, 1)], "valid_to": [D(2025, 12, 31), None, D(2026, 6, 1), None]})


@pytest.mark.parametrize("on,expected", [(D(2024, 12, 31), []), (D(2025, 1, 1), ["a", "b"]), (D(2025, 12, 31), ["a", "b"]), (D(2026, 1, 1), ["a", "b"]), (D(2026, 6, 1), ["a", "b", "c"]),
                                         (D(2026, 6, 2), ["a", "c"]), (D(2999, 1, 1), ["a", "c"])])
def test_rows_on_includes_both_ends_of_a_term_and_an_open_term_runs_on(on, expected):
    assert sorted(rows_on(TERMS, on, key="emp_key")["emp_key"]) == expected


def test_rows_on_equals_a_row_by_row_filter_for_random_days_and_takes_text_dates():
    as_text = TERMS.assign(valid_from=TERMS["valid_from"].astype(str), valid_to=TERMS["valid_to"].map(lambda v: None if v is None else str(v)))
    for _ in range(120):
        day = D(2024, 6, 1) + dt.timedelta(days=RNG.randint(0, 900))
        want = sorted(r.emp_key for r in TERMS.itertuples() if r.valid_from <= day and (r.valid_to is None or r.valid_to >= day))
        assert sorted(rows_on(TERMS, day, key="emp_key")["emp_key"]) == want
        assert sorted(rows_on(as_text, day, key="emp_key")["emp_key"]) == want


def test_rows_on_refuses_two_open_terms_and_two_overlapping_terms_of_one_person_and_names_the_key():
    for extra in (TERMS.iloc[[1]], pd.DataFrame({"emp_key": ["b"], "valid_from": [D(2026, 3, 1)], "valid_to": [None]})):
        with pytest.raises(AmbiguousKey, match="Key (a|b) matches 2 candidates"):
            rows_on(pd.concat([TERMS, extra]), D(2026, 4, 1), key="emp_key")


def test_rows_on_of_an_empty_frame_is_empty_and_check_contiguity_of_none_or_one_row_finds_nothing():
    assert rows_on(TERMS.head(0), D(2026, 1, 1), key="emp_key").empty
    assert check_contiguity(TERMS.head(0), key="emp_key").empty and check_contiguity(TERMS.head(1), key="emp_key").empty


def test_check_contiguity_finds_a_gap_and_an_overlap_whatever_the_row_order():
    gap = pd.DataFrame({"emp_key": ["a", "a"], "valid_from": [D(2025, 7, 1), D(2025, 1, 1)], "valid_to": [None, D(2025, 5, 31)]})
    overlap = pd.DataFrame({"emp_key": ["a", "a"], "valid_from": [D(2025, 1, 1), D(2025, 6, 1)], "valid_to": [D(2025, 12, 31), None]})
    assert gap.pipe(check_contiguity, key="emp_key")["rule"].tolist() == ["gap"]
    assert overlap.pipe(check_contiguity, key="emp_key")["rule"].tolist() == ["overlap"]
    assert check_contiguity(TERMS[TERMS["emp_key"] == "a"], key="emp_key").empty


# ---- sums that must not mix -----------------------------------------------------------------------
def test_guarded_sum_of_an_empty_frame_and_of_a_group_with_a_null_amount_and_the_mix_per_group():
    empty = pd.DataFrame({"currency": pd.Series([], dtype=object), "amount": pd.Series([], dtype=float)})
    assert guarded_sum(empty, "amount")["amount"].tolist() == [0.0]
    frame = pd.DataFrame({"g": ["x", "x", "y"], "currency": ["DKK", "DKK", "EUR"], "amount": [1.0, np.nan, 2.0]})
    assert guarded_sum(frame, "amount", by="g")["amount"].tolist() == [1.0, 2.0]
    from halvaro.core import SumGuardError
    with pytest.raises(SumGuardError, match="DKK, EUR"):
        guarded_sum(frame, "amount")
