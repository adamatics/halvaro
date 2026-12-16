"""Lapse at the end of the Danish taking period (halvaro-hr 1.1, issue #833): hand computed cases over synthetic frames. Legal values are read from core facts, never typed.

The cases come from the harvest proposal of the HR case desk; the baseline values are in repo_tests/test_holiday_lapse_release.py."""
import dataclasses
import datetime as dt

import pandas as pd
import pytest

import halvaro.hr as hr
from halvaro.core import FrameError, fact

D = dt.date
AS_OF = D(2026, 11, 30)
FIFTH = float(fact("legal.DK.holiday.carryover.default_max_days").value)
LEAVE_COLS = ["lv_key", "emp_key", "leave_type", "status", "start", "end", "days"]


def _ent(rows):
    return pd.DataFrame(rows, columns=["emp_key", "holiday_year", "entitlement_days", "carried_in_days", "carry_over_agreement", "opening_balance"])


def _acc(rows):
    return pd.DataFrame(rows, columns=["emp_key", "holiday_year", "period", "accrued_days", "taken_days"])


def _leave(rows=()):
    return pd.DataFrame(list(rows), columns=LEAVE_COLS)


def _one(year_end, carried_next=0.0, taken_since=0.0, agreement=False, opening=False):
    """One person whose 2025/26 year ends at `year_end` days, carried `carried_next` into 2026/27 and took `taken_since` days in Sep to Nov 2026."""
    ent = _ent([("EMP-1", "2025/26", 25.0, 0.0, False, opening), ("EMP-1", "2026/27", 25.0, carried_next, agreement, False)])
    acc = _acc([("EMP-1", "2025/26", "2026-08", year_end, 0.0), ("EMP-1", "2026/27", "2026-10", 0.0, taken_since)])
    return ent, acc


def test_taking_deadline_by_hand():
    last = hr.holiday_year_bounds("2025/26")[1]
    assert hr.taking_deadline("2025/26", 0) == last == D(2026, 8, 31)
    assert hr.taking_deadline("2025/26", 4) == D(2026, 12, 31), "end of the month 4 months after 31 Aug 2026"
    assert hr.taking_deadline("2025/26", 6) == D(2027, 2, 28), "the last day of a short month"
    assert hr.taking_deadline("2025/26", 16) == D(2027, 12, 31), "past a year"
    with pytest.raises(FrameError, match="not a DK label"):
        hr.taking_deadline("2026", 4)
    for bad in (-1, 1.5, True):
        with pytest.raises(FrameError, match="whole number"):
            hr.taking_deadline("2025/26", bad)                             # type: ignore[arg-type]


def test_planned_split_by_hand():
    leave = _leave([("LV-1", "EMP-1", "holiday", "approved", D(2026, 12, 28), D(2027, 1, 4), 5.0),     # Mon 28 to Thu 31 before, Mon 4 Jan after
                    ("LV-2", "EMP-1", "holiday", "approved", D(2026, 12, 7), D(2026, 12, 8), 2.0),      # all before
                    ("LV-3", "EMP-1", "holiday", "approved", D(2027, 2, 1), D(2027, 2, 5), 5.0),        # all after
                    ("LV-4", "EMP-1", "holiday", "approved", D(2026, 11, 2), D(2026, 11, 3), 2.0),      # ended before as_of: left out
                    ("LV-5", "EMP-1", "holiday", "requested", D(2026, 12, 14), D(2026, 12, 14), 1.0),   # not approved: left out
                    ("LV-6", "EMP-1", "sick", "approved", D(2026, 12, 15), D(2026, 12, 15), 1.0),       # not holiday: left out
                    ("LV-7", "EMP-2", "holiday", "approved", D(2026, 12, 15), D(2026, 12, 15), 1.0)])   # someone else
    s = hr.planned_holiday_split(leave, "EMP-1", D(2026, 12, 31), AS_OF)
    assert (s.before_deadline_days, s.after_deadline_days, s.deadline) == (6.0, 6.0, "2026-12-31")
    assert [(r.lv_key, r.before_deadline_days, r.after_deadline_days) for r in s.records] == [("LV-1", 4.0, 1.0), ("LV-2", 2.0, 0.0), ("LV-3", 0.0, 5.0)]
    none = hr.planned_holiday_split(leave, "EMP-1", None, AS_OF)
    assert (none.before_deadline_days, none.after_deadline_days, none.deadline) == (0.0, 12.0, None), "without a deadline every day counts as after it"
    weekend = _leave([("LV-8", "EMP-1", "holiday", "approved", D(2026, 12, 26), D(2027, 1, 5), 2.0)])  # starts on a Saturday, fewer days than weekdays
    assert hr.planned_holiday_split(weekend, "EMP-1", D(2026, 12, 31), AS_OF).before_deadline_days == 2.0
    no_key = hr.planned_holiday_split(leave.drop(columns="lv_key"), "EMP-1", D(2026, 12, 31), AS_OF)
    assert no_key.records[0].lv_key is None


def test_lapse_position_by_hand():
    ent, acc = _one(16.76, carried_next=10.0, agreement=True)
    leave = _leave([("LV-1", "EMP-1", "holiday", "approved", D(2027, 1, 4), D(2027, 1, 15), 10.0)])
    p = hr.lapse_position(ent, acc, leave, "EMP-1", "2025/26", AS_OF, 4)
    assert (p.year_end_balance, p.taken_since, p.open_old_days, p.planned_before_deadline, p.planned_after_deadline) == (16.76, 0.0, 16.76, 0.0, 10.0)
    assert p.fifth_week_days == FIFTH and p.at_risk_days == round(16.76 - FIFTH, 2)
    assert (p.system_carried, p.system_dropped, p.carry_over_agreement) == (10.0, 6.76, True)
    assert (p.deadline, p.days_left, p.next_holiday_year) == ("2026-12-31", 31, "2026/27")
    review = float(fact("policy.holiday.high_carry_over_days").value)
    expected = ["dropped"] + (["house_rule"] if 10.0 > FIFTH else []) + (["review_list"] if 10.0 > review else []) + ["approved_after"]
    assert list(p.flags) == expected and p.fifth_week_cap_days == FIFTH and p.review_threshold_days == review and p.legal_status
    assert (p.year_end_carried_in_days, p.year_end_accrued_days, p.year_end_taken_days) == (0.0, 16.76, 0.0)


def test_lapse_position_uses_old_days_first_and_planned_days_before_the_fifth_week():
    ent, acc = _one(8.0, taken_since=1.0)
    leave = _leave([("LV-1", "EMP-1", "holiday", "approved", D(2026, 12, 7), D(2026, 12, 10), 4.0)])
    p = hr.lapse_position(ent, acc, leave, "EMP-1", "2025/26", AS_OF, 4)
    assert (p.open_old_days, p.planned_before_deadline) == (7.0, 4.0)
    assert p.fifth_week_days == min(3.0, FIFTH) and p.at_risk_days == max(3.0 - FIFTH, 0.0)
    nothing_open = hr.lapse_position(*_one(2.0, taken_since=3.0), _leave(), "EMP-1", "2025/26", AS_OF, 4)
    assert (nothing_open.open_old_days, nothing_open.fifth_week_days, nothing_open.at_risk_days) == (0.0, 0.0, 0.0)


def test_lapse_position_without_a_deadline_and_with_a_given_threshold():
    ent, acc = _one(16.76, carried_next=10.0)
    leave = _leave([("LV-1", "EMP-1", "holiday", "approved", D(2026, 12, 7), D(2026, 12, 8), 2.0)])
    p = hr.lapse_position(ent, acc, leave, "EMP-1", "2025/26", AS_OF, None, review_threshold=100.0)
    assert (p.deadline, p.days_left, p.planned_before_deadline, p.planned_after_deadline) == (None, None, 0.0, 2.0)
    assert "review_list" not in p.flags and p.review_threshold_days == 100.0
    assert p.to_dict()["emp_key"] == "EMP-1" and [c.name for c in hr.LapsePosition.columns()] == list(p.to_dict())
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.at_risk_days = 0.0                                               # type: ignore[misc]


def test_lapse_positions_keeps_the_order_and_leaves_out_opening_rows_and_people_without_a_row():
    ent = pd.concat([_one(3.0)[0], _ent([("EMP-2", "2025/26", 25.0, 0.0, False, True), ("EMP-3", "2025/26", 25.0, 0.0, False, False)])])
    acc = pd.concat([_one(3.0)[1], _acc([("EMP-3", "2025/26", "2026-08", 1.0, 0.0)])])
    ps = hr.lapse_positions(ent, acc, _leave(), ["EMP-3", "EMP-2", "EMP-1", "EMP-9"], "2025/26", AS_OF, 4)
    assert isinstance(ps, hr.LapsePositions) and [p.emp_key for p in ps] == ["EMP-3", "EMP-1"]
    assert dict(ps.policy_status) == {"policy.holiday.high_carry_over_days": fact("policy.holiday.high_carry_over_days").status}
    assert dict(hr.lapse_positions(ent, acc, _leave(), ["EMP-1"], "2025/26", AS_OF, 4, review_threshold=3.0).policy_status) == {}
    assert list(ps.to_frame().columns) == [c.name for c in hr.LapsePosition.columns()]


def test_lapse_summary_by_hand():
    rows = [("EMP-1", 16.76, 10.0, True), ("EMP-2", 6.0, 0.0, False), ("EMP-3", 2.15, 2.15, False), ("EMP-4", 0.0, 0.0, False)]
    ent = _ent([r for k, _, c, a in rows for r in ((k, "2025/26", 25.0, 0.0, False, False), (k, "2026/27", 25.0, c, a, False))])
    acc = _acc([(k, "2025/26", "2026-08", y, 0.0) for k, y, _, _ in rows])
    ps = hr.lapse_positions(ent, acc, _leave(), [r[0] for r in rows], "2025/26", AS_OF, 4)
    deps = {"EMP-1": "Service", "EMP-2": "Service", "EMP-3": "Finance"}
    s = hr.lapse_summary(ps, deps)
    risk = [max(y - FIFTH, 0.0) for _, y, _, _ in rows]
    assert (s.people, s.people_open, s.open_days) == (4, 3, 24.91)
    assert (s.median_open, s.max_open) == (6.0, 16.8), "median of 16.76, 6 and 2.15; max to one decimal"
    assert s.people_over == ((5.0, 2), (10.0, 1))
    assert (s.people_at_risk, s.at_risk_days) == (sum(1 for r in risk if r > 0.005), round(sum(risk), 2))
    assert (s.people_dropped, s.dropped_days, s.people_with_agreement) == (2, 12.76, 1)
    by = {r.department: r for r in s.by_department}
    assert set(by) == {"Service", "Finance", "unknown"} and by["Service"].people_open == 2 and by["Service"].average_open == 11.4 and by["unknown"].people_open == 0
    assert s.by_department[-1].department == "unknown", "least at risk and least open last"
    assert {f.flag: f.people for f in s.flags}["dropped"] == 2
    only = hr.lapse_summary(ps, deps, department="Finance")
    assert (only.department, only.people, only.open_days) == ("Finance", 1, 2.15)
    assert hr.lapse_summary(ps, deps, bins=(1,)).people_over == ((1.0, 3),)
    empty = hr.lapse_summary([], {})
    assert (empty.people, empty.median_open, empty.max_open, empty.by_department) == (0, 0.0, 0.0, ())


def test_handler_options_by_hand():
    ent, acc = _one(16.76, carried_next=10.0)
    p = hr.lapse_position(ent, acc, _leave(), "EMP-1", "2025/26", AS_OF, 4)
    opts = hr.handler_options(p)
    assert [(o.key, o.settles_days) for o in opts] == [("plan", 16.76), ("transfer", FIFTH), ("payout", FIFTH), ("nothing", round(16.76 - FIFTH, 2))]
    assert all(o.deadline == "2026-12-31" and o.rules and all(r.startswith("dk/ferieloven/p-") for r in o.rules) for o in opts)


def test_the_year_end_balance_is_holiday_balance_at_the_last_day_of_the_year():
    ent, acc = _one(7.25)
    p = hr.lapse_position(ent, acc, _leave(), "EMP-1", "2025/26", AS_OF, 4)
    assert p.year_end_balance == hr.holiday_balance(ent, acc, "EMP-1", "2025/26", D(2026, 8, 31)).balance_days == 7.25
