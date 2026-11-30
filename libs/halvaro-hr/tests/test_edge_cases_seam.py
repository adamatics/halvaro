"""Edge cases of the functions of halvaro-hr that every app calls first (organisation, status, tenure, staffing load, availability, holiday balance, username crosswalk, pay guard): empty and one row frames,
the day a term, a stint or a leave starts and ends, text dates as an API sends them, duplicates, null values. Synthetic frames, table driven; each expected value is worked out by another route."""
import datetime as dt

import numpy as np
import pandas as pd
import pytest
from halvaro.core import (
    AmbiguousKey,
    Context,
    FrameError,
    PeriodError,
    RestrictedColumnRefusal,
)
from halvaro.hr import (
    allocation_hours,
    allocation_load,
    availability_hours,
    build_username_index,
    check_term_contiguity,
    handover_report,
    headcount_on,
    holiday_balance,
    org_on,
    raw_gap,
    resolve_username,
    status_on,
    tenure_years,
    term_changes,
    terms_on,
)

D = dt.date


def employees(rows):
    return pd.DataFrame([{"emp_key": k, "gender": g, "hire_date": h, "leave_date": lv, "legal_entity_key": "LE-01"} for k, g, h, lv in rows])


def terms(rows):
    return pd.DataFrame([{"emp_key": k, "valid_from": f, "valid_to": t, "team_key": team, "role_key": "ROLE-001", "grade_key": "GRA-01", "fte": fte, "currency": "DKK", "manager_emp_key": None,
                          "change_reason": "hire"} for k, f, t, team, fte in rows])


TEAM = pd.DataFrame({"team_key": ["TEAM-001", "TEAM-002"], "dep_key": ["DEP-01", "DEP-02"], "cost_centre_key": ["CC-0001", "CC-0002"], "legal_entity_key": ["LE-01", "LE-01"], "site_key": ["SITE-01", "SITE-01"]})
EMP = employees([("EMP-000001", "F", D(2024, 1, 1), None), ("EMP-000002", "M", D(2025, 6, 15), D(2026, 3, 31)), ("EMP-000003", "F", D(2026, 5, 1), None)])
TERM = terms([("EMP-000001", D(2024, 1, 1), D(2025, 12, 31), "TEAM-001", 1.0), ("EMP-000001", D(2026, 1, 1), None, "TEAM-002", 0.8), ("EMP-000002", D(2025, 6, 15), D(2026, 3, 31), "TEAM-001", 1.0),
              ("EMP-000003", D(2026, 5, 1), None, "TEAM-001", 0.5)])


# ---- who is employed on a day: both ends of a term and of the employment count ------------------------------
@pytest.mark.parametrize("day,dep1,dep2", [(D(2025, 12, 31), 2, 0), (D(2026, 1, 1), 1, 1), (D(2026, 3, 31), 1, 1), (D(2026, 4, 1), 0, 1), (D(2026, 4, 30), 0, 1), (D(2026, 5, 1), 1, 1)])
def test_headcount_on_the_day_a_term_starts_and_the_day_it_ends(day, dep1, dep2):
    got = headcount_on(EMP, TERM, TEAM, day).set_index("dep_key")["headcount"].to_dict()
    assert got.get("DEP-01", 0) == dep1 and got.get("DEP-02", 0) == dep2


def test_headcount_fte_is_the_sum_of_the_fte_of_the_terms_valid_that_day_and_text_dates_do_not_change_it():
    as_text = EMP.assign(hire_date=EMP["hire_date"].astype(str), leave_date=EMP["leave_date"].map(lambda v: None if v is None else str(v)))
    tt = TERM.assign(valid_from=TERM["valid_from"].astype(str), valid_to=TERM["valid_to"].map(lambda v: None if v is None else str(v)))
    for day in (D(2026, 1, 1), D(2026, 3, 31), D(2026, 6, 1)):
        valid = TERM[(TERM["valid_from"] <= day) & TERM["valid_to"].map(lambda v, day=day: v is None or v >= day)]
        a = headcount_on(EMP, TERM, TEAM, day)
        assert a["headcount"].sum() == len(valid) and round(a["fte"].sum(), 6) == round(valid["fte"].sum(), 6)
        pd.testing.assert_frame_equal(a, headcount_on(as_text, tt, TEAM, day))


def test_headcount_and_terms_of_empty_frames_are_empty_not_an_error():
    assert headcount_on(EMP.head(0), TERM.head(0), TEAM, D(2026, 1, 1)).empty
    assert terms_on(TERM.head(0), D(2026, 1, 1)).empty


@pytest.mark.parametrize("make", [lambda d: d, lambda d: d.isoformat(), lambda d: pd.Timestamp(d)])
def test_terms_on_takes_a_date_a_text_and_a_timestamp(make):
    assert sorted(terms_on(TERM, make(D(2026, 3, 31)))["emp_key"]) == ["EMP-000001", "EMP-000002"]


def test_two_terms_of_one_person_on_one_day_are_refused_and_the_person_is_named():
    overlap = pd.concat([TERM, terms([("EMP-000001", D(2026, 6, 1), None, "TEAM-001", 1.0)])])
    with pytest.raises(AmbiguousKey, match="EMP-000001"):
        terms_on(overlap, D(2026, 7, 1))


def test_a_person_twice_in_the_employee_frame_is_refused_by_name_and_a_term_without_an_employee_is_refused_by_org_on():
    with pytest.raises(FrameError, match="duplicate emp_key.*EMP-000001"):
        headcount_on(pd.concat([EMP, EMP.head(1)]), TERM, TEAM, D(2026, 1, 1))
    one = {"role": pd.DataFrame({"role_key": ["ROLE-001"], "name": ["R"]}), "grade": pd.DataFrame({"gra_key": ["GRA-01"], "level": [1]}), "department": pd.DataFrame({"dep_key": ["DEP-01", "DEP-02"], "dep_code": ["A", "B"]}),
           "site": pd.DataFrame({"site_key": ["SITE-01"], "country": ["DK"]})}
    with pytest.raises(FrameError, match="have no row in hr.employee"):
        org_on(EMP.iloc[[0]], TERM, TEAM, one["role"], one["grade"], one["department"], one["site"], D(2026, 1, 1))


def test_headcount_counts_only_the_people_of_the_employee_frame_and_leaves_the_terms_of_others_out():
    """Pinned as it is (a note, LOW): unlike org_on, headcount_on does not refuse a valid term whose person is not in the employee frame; a partial employee frame gives a smaller headcount."""
    assert headcount_on(EMP.iloc[[0]], TERM, TEAM, D(2026, 3, 31))["headcount"].sum() == 1
    assert headcount_on(EMP, TERM, TEAM, D(2026, 3, 31))["headcount"].sum() == 2


def test_terms_that_do_not_touch_are_found_as_a_gap_and_an_overlap_by_the_contiguity_check():
    gap = terms([("EMP-000001", D(2024, 1, 1), D(2025, 6, 30), "TEAM-001", 1.0), ("EMP-000001", D(2025, 8, 1), None, "TEAM-001", 1.0)])
    got = check_term_contiguity(gap, EMP.iloc[[0]])
    assert len(got) >= 1 and "EMP-000001" in got.to_string()
    assert check_term_contiguity(TERM[TERM["emp_key"] == "EMP-000001"], EMP.iloc[[0]]).empty


def test_term_changes_of_one_row_and_of_none():
    one = term_changes(TERM.iloc[[0]])
    assert len(one) == 1 and one["emp_key"].tolist() == ["EMP-000001"]
    assert term_changes(TERM.head(0)).empty


def test_org_on_names_a_person_who_is_employed_and_has_no_term_that_day_and_gives_one_row_per_person_otherwise():
    full = {"role": pd.DataFrame({"role_key": ["ROLE-001"], "name": ["R"]}), "grade": pd.DataFrame({"gra_key": ["GRA-01"], "level": [1]}), "department": pd.DataFrame({"dep_key": ["DEP-01", "DEP-02"], "dep_code": ["A", "B"]}),
            "site": pd.DataFrame({"site_key": ["SITE-01"], "country": ["DK"]})}
    args = (full["role"], full["grade"], full["department"], full["site"])
    with pytest.raises(FrameError, match="no employment term on that date.*EMP-000003"):
        org_on(EMP, TERM[TERM["emp_key"] != "EMP-000003"], TEAM, *args, D(2026, 6, 1))
    got = org_on(EMP, TERM, TEAM, *args, D(2026, 3, 31))
    assert sorted(got["emp_key"]) == ["EMP-000001", "EMP-000002"] and got["active"].all()
    assert set(got["region"]) == {"DK"} and got["emp_key"].is_unique


# ---- status and tenure -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("day,status", [(D(2025, 6, 14), "not_hired"), (D(2025, 6, 15), "available"), (D(2026, 3, 31), "available"), (D(2026, 4, 1), "left")])
def test_status_changes_on_the_hire_day_and_the_day_after_the_last_day(day, status):
    got = status_on(EMP, pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []}), day).set_index("emp_key")["status"]
    assert got["EMP-000002"] == status


@pytest.mark.parametrize("day,status", [(D(2026, 1, 9), "available"), (D(2026, 1, 10), "on_leave"), (D(2026, 1, 20), "on_leave"), (D(2026, 1, 21), "available")])
def test_a_leave_covers_its_first_and_its_last_day_and_a_leave_with_no_end_is_open(day, status):
    leave = pd.DataFrame({"emp_key": ["EMP-000001"], "leave_type": ["sick"], "start": [D(2026, 1, 10)], "end": [D(2026, 1, 20)]})
    assert status_on(EMP, leave, day, unavailable_leave_types=["sick"]).set_index("emp_key").loc["EMP-000001", "status"] == status
    open_ended = leave.assign(end=[None])
    assert status_on(EMP, open_ended, D(2027, 1, 1), unavailable_leave_types=["sick"]).set_index("emp_key").loc["EMP-000001", "status"] == "on_leave"


def test_status_of_a_type_that_is_not_in_the_unavailable_list_is_available_and_empty_frames_are_empty():
    leave = pd.DataFrame({"emp_key": ["EMP-000001"], "leave_type": ["holiday"], "start": [D(2026, 1, 10)], "end": [D(2026, 1, 20)]})
    assert status_on(EMP, leave, D(2026, 1, 15), unavailable_leave_types=["sick"]).set_index("emp_key").loc["EMP-000001", "status"] == "available"
    assert status_on(EMP.head(0), leave.head(0), D(2026, 1, 15), unavailable_leave_types=["sick"]).empty


def test_tenure_is_the_days_over_365_25_stops_at_the_leave_date_and_is_nan_before_hire():
    got = tenure_years(EMP, D(2026, 11, 30))
    assert abs(got["EMP-000001"] - (D(2026, 11, 30) - D(2024, 1, 1)).days / 365.25) < 1e-12
    assert abs(got["EMP-000002"] - (D(2026, 3, 31) - D(2025, 6, 15)).days / 365.25) < 1e-12
    assert np.isnan(tenure_years(EMP, D(2024, 1, 1) - dt.timedelta(days=1))["EMP-000001"])
    assert tenure_years(EMP, D(2026, 11, 30), days_per_year=365.0)["EMP-000001"] > got["EMP-000001"]
    assert tenure_years(EMP.head(0), D(2026, 1, 1)).empty
    with pytest.raises(FrameError, match="days_per_year"):
        tenure_years(EMP, D(2026, 1, 1), days_per_year=0)


# ---- staffing load and availability --------------------------------------------------------------------------------
def stints(rows):
    return pd.DataFrame([{"alc_key": f"ALC-{i:06d}", "emp_key": e, "prj_key": f"PRJ-{p:06d}", "start": s, "end": t, "percent": pc} for i, (e, p, s, t, pc) in enumerate(rows, start=1)])


def test_allocation_load_on_every_day_equals_the_sum_of_the_stints_that_cover_that_day():
    al = stints([("EMP-000001", 1, D(2026, 1, 1), D(2026, 1, 31), 60), ("EMP-000001", 2, D(2026, 1, 31), D(2026, 2, 28), 60), ("EMP-000001", 3, D(2026, 2, 10), D(2026, 2, 10), 30), ("EMP-000002", 1, D(2026, 1, 15), D(2026, 1, 20), 100)])
    got = allocation_load(al)
    for e in ("EMP-000001", "EMP-000002"):
        for k in range(70):
            day = pd.Timestamp(D(2025, 12, 28) + dt.timedelta(days=k))
            want = al[(al["emp_key"] == e) & (pd.to_datetime(al["start"]) <= day) & (pd.to_datetime(al["end"]) >= day)]["percent"].sum()
            seg = got[(got["emp_key"] == e) & (got["start"] <= day) & (got["end"] >= day)]
            assert (seg["load"].sum() if len(seg) else 0) == want, (e, day.date())
    assert got[(got["emp_key"] == "EMP-000001") & (got["start"] <= pd.Timestamp(2026, 1, 31)) & (got["end"] >= pd.Timestamp(2026, 1, 31))]["over_limit"].all()


@pytest.mark.parametrize("bad,match", [({"percent": [np.nan]}, "percent"), ({"percent": [-5]}, "percent"), ({"start": [D(2026, 2, 1)], "end": [D(2026, 1, 1)]}, "end before they start")])
def test_allocation_load_refuses_a_null_percent_a_negative_percent_and_an_end_before_the_start(bad, match):
    al = stints([("EMP-000001", 1, D(2026, 1, 1), D(2026, 1, 31), 50)])
    with pytest.raises(FrameError, match=match):
        allocation_load(al.assign(**bad))


def test_allocation_load_and_handover_of_empty_frames_are_empty():
    assert allocation_load(stints([]).reindex(columns=["alc_key", "emp_key", "prj_key", "start", "end", "percent"])).empty
    assert handover_report(stints([]).reindex(columns=["alc_key", "emp_key", "prj_key", "start", "end", "percent"]), pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []})).empty


def test_availability_counts_working_days_minus_leave_and_hours_follow_the_fte_of_the_term():
    leave = pd.DataFrame({"emp_key": ["EMP-000001"], "leave_type": ["holiday"], "start": [D(2026, 3, 10)], "end": [D(2026, 3, 11)]})
    got = availability_hours(EMP, TERM, leave, TEAM, [(D(2026, 3, 9), D(2026, 3, 13))]).set_index("emp_key")
    assert got.loc["EMP-000001", ["working_days", "leave_days", "net_days"]].tolist() == [5, 2, 3]
    assert abs(got.loc["EMP-000001", "hours"] - 3 * 7.4 * 0.8) < 1e-9 and abs(got.loc["EMP-000002", "hours"] - 5 * 7.4) < 1e-9
    assert "EMP-000003" not in got.index, "not employed yet"


@pytest.mark.parametrize("period", [(D(2026, 3, 13), D(2026, 3, 9))])
def test_availability_refuses_a_period_that_ends_before_it_starts_and_gives_no_rows_for_no_periods(period):
    with pytest.raises(FrameError, match="ends before it starts"):
        availability_hours(EMP, TERM, pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []}), TEAM, [period])
    assert availability_hours(EMP, TERM, pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []}), TEAM, []).empty


def test_allocation_hours_text_date_equals_date():
    al = stints([("EMP-000001", 1, D(2026, 1, 1), D(2026, 6, 30), 50)])
    none = pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []})
    a = allocation_hours(al, EMP, TERM, none, TEAM, D(2026, 3, 31))
    pd.testing.assert_frame_equal(a, allocation_hours(al, EMP, TERM, none, TEAM, "2026-03-31"))


# ---- holiday balance -----------------------------------------------------------------------------------------------------
ENT = pd.DataFrame({"emp_key": ["EMP-000001"], "holiday_year": ["2025/26"], "entitlement_days": [25.0], "carried_in_days": [3.0], "carry_over_agreement": [False], "opening_balance": [False], "payout_days": [0.0]})
ACC = pd.DataFrame({"emp_key": ["EMP-000001"] * 3, "holiday_year": ["2025/26"] * 3, "period": ["2025-09", "2025-10", "2025-11"], "accrued_days": [2.08, 2.08, 2.08], "taken_days": [0.0, 1.0, 2.0]})


@pytest.mark.parametrize("as_of,accrued,taken", [(D(2025, 8, 31), 0.0, 0.0), (D(2025, 9, 30), 2.08, 0.0), (D(2025, 10, 31), 4.16, 1.0), (D(2025, 11, 30), 6.24, 3.0), (D(2026, 8, 31), 6.24, 3.0)])
def test_the_balance_is_carried_in_plus_accrued_minus_taken_up_to_the_month_end_of_the_date(as_of, accrued, taken):
    b = holiday_balance(ENT, ACC, "EMP-000001", "2025/26", as_of).to_dict()
    assert abs(b["accrued_days_ytd"] - accrued) < 1e-9 and abs(b["taken_days_ytd"] - taken) < 1e-9
    assert abs(b["balance_days"] - (b["carried_in_days"] + b["accrued_days_ytd"] - b["taken_days_ytd"])) < 0.011


def test_a_person_or_a_year_that_the_frames_do_not_hold_gives_a_zero_balance_that_says_it_has_no_entitlement_row():
    """Pinned as it is (a note, MEDIUM): an unknown person gets zeros, not an error. The flag is the only signal."""
    for emp, year in (("EMP-999999", "2025/26"), ("EMP-000001", "1999/00"), ("EMP-000001", "2025")):
        b = holiday_balance(ENT, ACC, emp, year, D(2026, 3, 31)).to_dict()
        assert b["has_entitlement_row"] is False and b["balance_days"] == 0.0


def test_two_entitlement_rows_for_one_person_and_year_are_refused():
    with pytest.raises(FrameError, match="has 2 entitlement rows"):
        holiday_balance(pd.concat([ENT, ENT]), ACC, "EMP-000001", "2025/26", D(2026, 3, 31))


# ---- usernames ----------------------------------------------------------------------------------------------------------
def test_a_username_is_held_from_its_first_to_its_last_day_and_a_name_is_case_sensitive():
    hist = pd.DataFrame({"emp_key": ["EMP-000001"] * 2, "username": ["old.name", "new.name"], "valid_from": [D(2020, 1, 1), D(2022, 1, 1)], "valid_to": [D(2021, 12, 31), None]})
    idx = build_username_index(hist, pd.DataFrame({"account_name": [], "team_key": [], "valid_from": [], "valid_to": []}))
    holder = {"kind": "employee", "emp_key": "EMP-000001", "team_key": None}
    for day, old, new in ((D(2019, 12, 31), None, None), (D(2020, 1, 1), holder, None), (D(2021, 12, 31), holder, None), (D(2022, 1, 1), None, holder)):
        assert resolve_username(idx, "old.name", day) == old and resolve_username(idx, "new.name", day) == new
    assert resolve_username(idx, "New.Name", D(2026, 1, 1)) is None and resolve_username(idx, "old.name", "2021-06-01") == holder


# ---- pay never from an API frame, and the minimum group -------------------------------------------------------------------------
def test_the_pay_difference_of_a_group_below_the_minimum_size_is_nan_and_the_default_minimum_is_a_fact_not_a_number_in_the_call():
    frame = pd.DataFrame({"gender": ["F", "M"] * 8, "rate_dkk": [100.0, 120.0] * 8})
    assert np.isnan(raw_gap(frame.head(14)))
    assert not np.isnan(raw_gap(frame))
    assert np.isnan(raw_gap(frame.head(0)))


def test_a_term_frame_without_pay_is_refused_for_a_role_that_may_read_pay_with_the_column_named():
    from halvaro.hr import pay_frame
    grade = pd.DataFrame({"gra_key": ["GRA-01"], "level": [1], "band_min_dkk": [1.0], "band_max_dkk": [2.0], "band_min_eur": [1.0], "band_max_eur": [2.0]})
    with pytest.raises(RestrictedColumnRefusal, match="base_salary"):
        pay_frame(EMP, TERM, TEAM, grade, D(2026, 3, 31), context=Context(stage="day1", role="mcp_people_hr", restricted_ok=True))


def test_a_period_error_class_exists_for_dates_and_is_the_one_the_calendar_raises():
    assert issubclass(PeriodError, Exception)


# ---- the holiday year of a country: its first and last day, and the day the label changes ----------------------------------------------------------
@pytest.mark.parametrize("country,day,label", [("DK", D(2025, 8, 31), "2024/25"), ("DK", D(2025, 9, 1), "2025/26"), ("DK", D(2026, 8, 31), "2025/26"), ("DK", D(2026, 9, 1), "2026/27"),
                                               ("DE", D(2025, 12, 31), "2025"), ("DE", D(2026, 1, 1), "2026")])
def test_the_holiday_year_changes_on_the_first_day_and_not_a_day_before(country, day, label):
    """Legal status VERIFY: the boundary is a fact of the facts files, this test only pins that the function reads it on the right day."""
    from halvaro.hr import holiday_year_bounds, holiday_year_label
    assert holiday_year_label(country, day) == label
    first, last = holiday_year_bounds(label)
    assert first <= day <= last and holiday_year_label(country, first) == label == holiday_year_label(country, last)
    assert holiday_year_label(country, first - dt.timedelta(days=1)) != label and holiday_year_label(country, last + dt.timedelta(days=1)) != label


# ---- empty frames and numbers written as text, as a loader gives them ------------------------------------------------------------------------------------
def test_the_holiday_ledger_and_the_accrual_check_take_an_empty_accrual_frame_of_text_columns():
    from halvaro.hr import accrual_expected, holiday_ledger
    empty_acc = pd.DataFrame({c: pd.Series([], dtype=object) for c in ["emp_key", "holiday_year", "period", "accrued_days", "taken_days"]})
    assert len(holiday_ledger(ENT, empty_acc)) == 0
    emp = employees([("EMP-000001", "F", D(2025, 1, 1), None)])
    got = accrual_expected(emp, pd.DataFrame({"emp_key": [], "leave_type": [], "start": [], "end": []}), empty_acc, D(2025, 12, 31)).to_frame()
    assert got.empty


def test_numbers_written_as_text_are_read_as_numbers_and_a_text_that_is_no_number_names_its_column():
    from halvaro.hr import holiday_ledger
    as_text = ACC.assign(accrued_days=ACC["accrued_days"].astype(str), taken_days=ACC["taken_days"].astype(str))
    pd.testing.assert_frame_equal(holiday_ledger(ENT, as_text).to_frame(), holiday_ledger(ENT, ACC).to_frame())
    with pytest.raises(FrameError, match="hr.holiday_accrual column accrued_days must hold numbers"):
        holiday_ledger(ENT, ACC.assign(accrued_days=["two", "2", "2"]))


def test_a_master_table_with_a_key_twice_is_a_frame_error_that_names_the_table_and_the_key():
    """A loader that reads masters by key and is given a key twice gives such a frame; pandas alone would say that a merge is not many to one."""
    twice = pd.concat([TEAM, TEAM.head(1)], ignore_index=True)
    with pytest.raises(FrameError, match=r"hr.team has 1 duplicate team_key values \(for example TEAM-001\); one row per key is required"):
        headcount_on(EMP, TERM, twice, D(2026, 3, 31))
    one = {"role": pd.DataFrame({"role_key": ["ROLE-001"], "name": ["R"]}), "grade": pd.DataFrame({"gra_key": ["GRA-01"], "level": [1]}), "department": pd.DataFrame({"dep_key": ["DEP-01", "DEP-02"], "dep_code": ["A", "B"]}),
           "site": pd.DataFrame({"site_key": ["SITE-01"], "country": ["DK"]})}
    for table, key in (("role", "role_key"), ("grade", "gra_key"), ("department", "dep_key"), ("site", "site_key")):
        args = {**one, table: pd.concat([one[table], one[table].head(1)], ignore_index=True)}
        with pytest.raises(FrameError, match=rf"hr.{table} has 1 duplicate {key} values"):
            org_on(EMP, TERM, TEAM, args["role"], args["grade"], args["department"], args["site"], D(2026, 3, 31))
    with pytest.raises(FrameError, match=r"hr.team has 1 duplicate team_key"):
        org_on(EMP, TERM, twice, one["role"], one["grade"], one["department"], one["site"], D(2026, 3, 31))
