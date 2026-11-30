"""Differential tests of halvaro-hr: each function over seeded random worlds against a plain loop written the slow way (a day by day sum, a row by row filter). Gaps, overlaps, leavers, open terms, part
time, two legal entities. Synthetic only; seeded, so a failure repeats."""
import datetime as dt
import itertools
import random

import pandas as pd
import pytest
from halvaro.core import FrameError, is_working_day, region_of
from halvaro.hr import (
    allocation_load,
    availability_hours,
    headcount_on,
    holiday_balance,
    status_on,
    tenure_years,
)

D = dt.date
NO_LEAVE = pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []})


def day(rng, start=None, span=120):
    return (start or D(2025, 1, 1)) + dt.timedelta(days=rng.randint(0, span))


def world(rng, n):
    emps, terms = [], []
    for i in range(n):
        hired = day(rng, D(2024, 1, 1), 500)
        left = None if rng.random() < 0.6 else hired + dt.timedelta(days=rng.randint(0, 300))
        key = f"EMP-{i + 1:06d}"
        emps.append({"emp_key": key, "gender": rng.choice("FM"), "hire_date": hired, "leave_date": left, "legal_entity_key": rng.choice(["LE-01", "LE-02"])})
        cur = max(hired, D(2023, 1, 1))
        for j in range(rng.randint(1, 3)):
            end = None if j == 2 else cur + dt.timedelta(days=rng.randint(10, 200))
            if left is not None and (end is None or end >= left):
                end = left
            terms.append({"emp_key": key, "valid_from": cur, "valid_to": end, "team_key": rng.choice(["T1", "T2"]), "fte": rng.choice([0.5, 0.8, 1.0])})
            if end is None or end == left:
                break
            cur = end + dt.timedelta(days=1)
    return pd.DataFrame(emps), pd.DataFrame(terms), pd.DataFrame({"team_key": ["T1", "T2"], "dep_key": ["D1", "D2"], "site_key": ["SITE-01", "SITE-05"]})


def test_allocation_load_equals_the_sum_of_the_stints_of_each_day_and_never_overlaps_itself():
    rng = random.Random(5)
    for trial in range(120):
        rows = []
        for i in range(rng.randint(0, 10)):
            start = day(rng, span=40)
            rows.append({"alc_key": f"A{i}", "emp_key": rng.choice(["W1", "W2", "W3"]), "prj_key": f"P{i}", "start": start, "end": start + dt.timedelta(days=rng.randint(0, 30)), "percent": rng.choice([5, 10, 20, 50, 60, 100])})
        al = pd.DataFrame(rows, columns=["alc_key", "emp_key", "prj_key", "start", "end", "percent"])
        got = allocation_load(al, limit=100)
        for e in ("W1", "W2", "W3"):
            for k in range(-2, 90):
                d = D(2025, 1, 1) + dt.timedelta(days=k)
                want = al[(al["emp_key"] == e) & (al["start"] <= d) & (al["end"] >= d)]["percent"].sum() if len(al) else 0
                seg = got[(got["emp_key"] == e) & (got["start"] <= pd.Timestamp(d)) & (got["end"] >= pd.Timestamp(d))] if len(got) else got
                assert len(seg) <= 1, (trial, e, d)
                assert (seg["load"].sum() if len(seg) else 0) == want, (trial, e, d)
                if len(seg):
                    assert bool(seg["over_limit"].iloc[0]) == (want > 100), (trial, e, d)


def test_headcount_fte_and_status_equal_a_person_by_person_check_on_random_days():
    rng = random.Random(6)
    for trial in range(100):
        emp, term, team = world(rng, rng.randint(1, 15))
        for _ in range(6):
            d = day(rng, D(2024, 1, 1), 600)
            active = emp[(emp["hire_date"] <= d) & (emp["leave_date"].isna() | (emp["leave_date"] >= d))]
            valid = term[(term["valid_from"] <= d) & (term["valid_to"].isna() | (term["valid_to"] >= d))]
            if set(active["emp_key"]) - set(valid["emp_key"]):
                with pytest.raises(FrameError, match="no employment term on that date"):
                    headcount_on(emp, term, team, d)
                continue
            got = headcount_on(emp, term, team, d, "team").set_index("team_key")
            want = active.merge(valid, on="emp_key").groupby("team_key").agg(headcount=("emp_key", "nunique"), fte=("fte", "sum"))
            pd.testing.assert_frame_equal(got[["headcount", "fte"]].sort_index(), want.sort_index(), check_dtype=False)
            status = status_on(emp, NO_LEAVE, d).set_index("emp_key")["status"]
            for r in emp.itertuples():
                expected = "left" if (r.leave_date is not None and r.leave_date < d) else "not_hired" if r.hire_date > d else "available"
                assert status[r.emp_key] == expected, (trial, r.emp_key, d)
            tenure = tenure_years(emp, d)
            for r in emp.itertuples():
                end = r.leave_date if (r.leave_date is not None and r.leave_date < d) else d
                if end < r.hire_date:
                    assert pd.isna(tenure[r.emp_key])
                else:
                    assert abs(tenure[r.emp_key] - (end - r.hire_date).days / 365.25) < 1e-9


def test_availability_hours_equal_a_day_by_day_count_of_working_days_less_leave_times_the_fte():
    rng = random.Random(7)
    for trial in range(40):
        emp, term, team = world(rng, rng.randint(1, 6))
        emp["hire_date"] = D(2024, 1, 1)
        emp["leave_date"] = None
        term = term.assign(valid_from=D(2024, 1, 1), valid_to=None, fte=1.0).drop_duplicates("emp_key").reset_index(drop=True)
        leave = pd.DataFrame([{"emp_key": rng.choice(emp["emp_key"].tolist()), "leave_type": "holiday", "start": (s := day(rng, span=200)), "end": s + dt.timedelta(days=rng.randint(0, 15))} for _ in range(rng.randint(0, 8))],
                             columns=["emp_key", "leave_type", "start", "end"])
        first = day(rng, span=100)
        last = first + dt.timedelta(days=rng.randint(0, 90))
        got = availability_hours(emp, term, leave, team, [(first, last)]).set_index("emp_key")
        site = team.set_index("team_key")["site_key"]
        for r in term.itertuples():
            region = region_of(site[r.team_key])
            working = [d for d in (first + dt.timedelta(days=i) for i in range((last - first).days + 1)) if is_working_day(d, region)]
            covered = {s + dt.timedelta(days=i) for s, e in zip(leave[leave["emp_key"] == r.emp_key]["start"], leave[leave["emp_key"] == r.emp_key]["end"]) for i in range((e - s).days + 1)}
            net = len([d for d in working if d not in covered])
            assert (got.loc[r.emp_key, "working_days"], got.loc[r.emp_key, "net_days"]) == (len(working), net), (trial, r.emp_key)
            assert abs(got.loc[r.emp_key, "hours"] - net * 7.4 * r.fte) < 1e-6


def test_the_holiday_balance_follows_the_identity_for_random_ledgers_and_months():
    rng = random.Random(8)
    for trial in range(80):
        months = [f"2025-{m:02d}" for m in range(9, 13)] + [f"2026-{m:02d}" for m in range(1, 9)]
        carried, entitled = round(rng.uniform(0, 6), 1), 25.0
        ent = pd.DataFrame({"emp_key": ["EMP-000001"], "holiday_year": ["2025/26"], "entitlement_days": [entitled], "carried_in_days": [carried], "carry_over_agreement": [False], "opening_balance": [False], "payout_days": [0.0]})
        acc = pd.DataFrame({"emp_key": "EMP-000001", "holiday_year": "2025/26", "period": months, "accrued_days": [round(rng.uniform(1.5, 2.5), 2) for _ in months], "taken_days": [rng.choice([0.0, 0.0, 1.0, 2.0, 5.0]) for _ in months]})
        for upto in rng.sample(range(len(months)), 3):
            as_of = D(int(months[upto][:4]), int(months[upto][5:]), 28)
            b = holiday_balance(ent, acc, "EMP-000001", "2025/26", as_of).to_dict()
            used = acc.iloc[: upto + 1]
            assert abs(b["accrued_days_ytd"] - used["accrued_days"].sum()) < 0.011 and abs(b["taken_days_ytd"] - used["taken_days"].sum()) < 0.011, (trial, as_of)
            assert abs(b["balance_days"] - (carried + used["accrued_days"].sum() - used["taken_days"].sum())) < 0.02, (trial, as_of)


def test_every_pair_of_a_hire_day_and_a_leave_day_gives_the_same_status_whatever_the_order_of_the_rows():
    emp = pd.DataFrame({"emp_key": ["EMP-000001", "EMP-000002", "EMP-000003"], "hire_date": [D(2025, 1, 10), D(2025, 1, 10), D(2025, 3, 1)], "leave_date": [None, D(2025, 2, 1), None], "legal_entity_key": ["LE-01"] * 3})
    for d, order in itertools.product([D(2025, 1, 9), D(2025, 1, 10), D(2025, 2, 1), D(2025, 2, 2), D(2025, 3, 1)], itertools.permutations(range(3))):
        a = status_on(emp, NO_LEAVE, d).set_index("emp_key")["status"]
        b = status_on(emp.iloc[list(order)].reset_index(drop=True), NO_LEAVE, d).set_index("emp_key")["status"]
        assert a.to_dict() == b.to_dict()
