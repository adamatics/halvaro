"""Edges of the most used functions of halvaro-delivery, table driven on small hand made frames (no release): the date rules of the docstrings at their boundaries (the day a project starts, the day it ends,
the day a price stops), the refusals (two valid prices, a negative day count, a frame of another project), and four properties of every function: an empty frame gives an empty result or a typed error,
the order of the rows changes nothing but the order of the result, a duplicated row gives a typed error or the same result, and the input frame is not changed."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest
from halvaro import delivery
from halvaro.core import Context
from halvaro.core.errors import AmbiguousKey, FrameError, HalvaroError

CTX = Context(stage="month12", role="analyst")
D = dt.date


def projects() -> pd.DataFrame:
    return pd.DataFrame({"prj_key": ["P1", "P2", "P3", "P4", "P5"], "status": ["completed", "completed", "active", "active", "completed"], "start": [D(2026, 1, 1)] * 5,
                         "planned_end": [D(2026, 1, 10)] * 5, "actual_end": [D(2026, 1, 20), D(2026, 1, 5), None, None, D(2026, 1, 10)], "forecast_end": [None, None, D(2026, 3, 1), None, None],
                         "type": ["dh_network"] * 5, "data_depth": ["full"] * 5, "legacy": [False] * 5, "country": ["DE"] * 5, "route_length_m": [1000.0, 2000.0, 3000.0, None, 5000.0], "contract_value": [1.0e6] * 5, "currency": ["EUR"] * 5})


# ---------------------------------------------------------------------------------------------------------------------- date rules at their boundaries
@pytest.mark.parametrize("day,expected", [
    (D(2025, 12, 31), ["planned"] * 5), (D(2026, 1, 1), ["active"] * 5),                                      # a project is active on the day it starts
    (D(2026, 1, 5), ["active", "active", "active", "active", "active"]),                                      # and on the day it ends (actual_end is not before the date)
    (D(2026, 1, 6), ["active", "completed", "active", "active", "active"]),
    (D(2026, 1, 11), ["active", "completed", "active", "active", "completed"]), (D(2026, 1, 21), ["completed", "completed", "active", "active", "completed"])])
def test_the_status_is_computed_from_the_dates_with_the_start_day_and_the_end_day_still_active(day, expected):
    got = delivery.project_status_on(projects(), day, context=CTX)
    assert got["status"].tolist() == expected and got["prj_key"].tolist() == ["P1", "P2", "P3", "P4", "P5"]


def test_the_status_column_of_the_table_is_not_read_and_the_index_of_the_input_is_kept():
    p = projects().assign(status="completed").set_axis([10, 20, 30, 40, 50])
    got = delivery.project_status_on(p, D(2026, 1, 1), context=CTX)
    assert got["status"].tolist() == ["active"] * 5 and got.index.tolist() == [10, 20, 30, 40, 50]


def test_active_on_lists_the_projects_that_started_and_did_not_end_before_the_day():
    assert delivery.active_on(projects(), D(2026, 1, 10), context=CTX) == ["P1", "P3", "P4", "P5"]
    assert delivery.active_on(projects(), D(2025, 12, 31), context=CTX) == []


def test_the_overrun_is_the_days_after_the_planned_end_over_the_planned_days_and_is_negative_for_an_early_end():
    got = delivery.schedule_overrun(projects(), D(2026, 11, 30), context=CTX).set_index("prj_key")
    assert got.loc["P1", ["planned_days", "overrun_days", "overrun"]].tolist() == [10.0, 10.0, 1.0]          # 20 Jan against 10 Jan, over the 10 planned days of 1 to 10 Jan
    assert got.loc["P2", "overrun"] == -0.5 and got.loc["P5", "overrun"] == 0.0 and got.loc["P3", "overrun_days"] == 50.0
    assert "P4" not in got.index, "an active project without a forecast is not listed"


@pytest.mark.parametrize("day,basis", [(D(2026, 11, 29), "current forecast"), (D(2026, 11, 30), "forecast"), (D(2027, 1, 1), "forecast")])
def test_a_forecast_before_the_release_date_is_called_the_current_forecast(day, basis):
    got = delivery.schedule_overrun(projects(), day, context=CTX).set_index("prj_key")
    assert got.loc["P3", "basis"] == basis


def test_without_the_forecast_the_active_projects_are_not_listed():
    got = delivery.schedule_overrun(projects(), D(2026, 11, 30), include_forecast=False, context=CTX)
    assert got["prj_key"].tolist() == ["P1", "P2", "P5"] and set(got["basis"]) == {"actual"}


def price_rows(**kw) -> pd.DataFrame:
    base = {"sup_key": "SUP-1", "itm_key": "ITM-1", "valid_from": D(2026, 1, 1), "valid_to": D(2026, 12, 31), "unit_price": 10.0, "currency": "DKK", "con_key": None, "change_reason": "initial"}
    base.update(kw)
    return pd.DataFrame([base])


@pytest.mark.parametrize("day,hit", [(D(2025, 12, 31), 0), (D(2026, 1, 1), 1), (D(2026, 12, 31), 1), (D(2027, 1, 1), 0)])
def test_a_price_is_valid_on_its_first_and_its_last_day(day, hit):
    assert len(delivery.price_list_on(price_rows(), day, context=CTX)) == hit


def test_a_price_without_an_end_is_valid_for_ever_and_keeps_its_own_currency():
    prices = pd.concat([price_rows(valid_to=None), price_rows(itm_key="ITM-2", currency="EUR", unit_price=1.5)], ignore_index=True)
    got = delivery.price_list_on(prices, D(2030, 1, 1), context=CTX)
    assert got["itm_key"].tolist() == ["ITM-1"] and got["currency"].tolist() == ["DKK"]
    both = delivery.price_list_on(prices, D(2026, 6, 1), context=CTX).set_index("itm_key")
    assert both.loc["ITM-1", "currency"] == "DKK" and both.loc["ITM-2", "currency"] == "EUR" and both.loc["ITM-2", "unit_price"] == 1.5


def test_two_valid_prices_for_one_item_are_ambiguous_and_one_that_ends_the_day_before_is_not():
    overlap = pd.concat([price_rows(), price_rows(valid_from=D(2026, 6, 1), unit_price=11.0)], ignore_index=True)
    with pytest.raises(AmbiguousKey):
        delivery.price_list_on(overlap, D(2026, 6, 1), context=CTX)
    adjacent = pd.concat([price_rows(valid_to=D(2026, 5, 31)), price_rows(valid_from=D(2026, 6, 1), unit_price=11.0)], ignore_index=True)
    assert delivery.price_list_on(adjacent, D(2026, 5, 31), context=CTX)["unit_price"].tolist() == [10.0]
    assert delivery.price_list_on(adjacent, D(2026, 6, 1), context=CTX)["unit_price"].tolist() == [11.0]


def test_a_valid_row_without_a_price_is_refused_not_passed_on_as_a_missing_number():
    with pytest.raises(FrameError):
        delivery.price_list_on(price_rows(unit_price=None), D(2026, 6, 1), context=CTX)


def contracts(**kw) -> pd.DataFrame:
    base = {"con_key": ["CON-1"], "type": ["supplier_framework"], "sup_key": ["SUP-1"], "status": ["in_force"], "start": [D(2026, 1, 1)], "end": [D(2026, 12, 31)]}
    base.update({k: [v] for k, v in kw.items()})
    return pd.DataFrame(base)


@pytest.mark.parametrize("day,hit", [(D(2025, 12, 31), 0), (D(2026, 1, 1), 1), (D(2026, 12, 31), 1), (D(2027, 1, 1), 0)])
def test_a_framework_agreement_applies_on_its_first_and_its_last_day(day, hit):
    assert len(delivery.framework_for(contracts(), "SUP-1", day, context=CTX)) == hit


@pytest.mark.parametrize("status,hit", [("in_force", 1), ("expired", 1), ("draft", 0), ("awaiting_signature", 0), ("signed", 0)])
def test_a_framework_that_is_not_in_force_yet_is_not_found(status, hit):
    assert len(delivery.framework_for(contracts(status=status), "SUP-1", D(2026, 6, 1), context=CTX)) == hit


def test_another_supplier_or_another_type_is_not_found_and_two_in_force_are_ambiguous():
    assert len(delivery.framework_for(contracts(), "SUP-2", D(2026, 6, 1), context=CTX)) == 0
    assert len(delivery.framework_for(contracts(type="customer_contract"), "SUP-1", D(2026, 6, 1), context=CTX)) == 0
    two = pd.concat([contracts(), contracts(con_key="CON-2")], ignore_index=True)
    with pytest.raises(AmbiguousKey):
        delivery.framework_for(two, "SUP-1", D(2026, 6, 1), context=CTX)
    with pytest.raises(FrameError):
        delivery.framework_for(contracts(), ["SUP-1"], D(2026, 6, 1), context=CTX)


def events(**kw) -> pd.DataFrame:
    base = {"prj_key": ["P1", "P1", "P2"], "seq": [1, 2, 1], "cause_code": ["weather", "permit", "weather"], "responsible_party": ["none", "authority", "none"], "days": [3, 4, 5]}
    base.update(kw)
    return pd.DataFrame(base)


def test_delay_days_adds_the_days_of_the_events_per_cause_and_per_project_and_counts_the_events_it_left_out():
    got = delivery.delay_days(events(), projects().iloc[:1], context=CTX)
    assert got.by_cause[["prj_key", "cause_code", "events", "days"]].values.tolist() == [["P1", "permit", 1, 4], ["P1", "weather", 1, 3]]
    assert got.by_cause.attrs["events_outside_projects"] == 1 and got.tie.attrs["events_outside_projects"] == 1
    assert delivery.delay_days(events(), context=CTX).by_cause["days"].sum() == 12


@pytest.mark.parametrize("bad", [dict(days=[3, 0, 5]), dict(days=[3, -1, 5]), dict(seq=[1, 1, 1])])
def test_an_event_of_zero_or_negative_days_and_a_repeated_event_number_are_refused_not_summed(bad):
    with pytest.raises(FrameError):
        delivery.delay_days(events(**bad), context=CTX)


def test_a_project_frame_that_shares_no_project_with_the_events_is_refused_as_the_wrong_frame():
    with pytest.raises(FrameError):
        delivery.delay_days(events(), projects().assign(prj_key=["X1", "X2", "X3", "X4", "X5"]), context=CTX)


def milestones(**kw) -> pd.DataFrame:
    base = {"prj_key": ["P1"] * 3, "milestone_no": [1, 2, 3], "name": ["a", "b", "c"], "planned_date": [D(2026, 1, 10), D(2026, 1, 10), D(2026, 1, 10)], "actual_date": [D(2026, 1, 8), D(2026, 1, 12), None]}
    base.update(kw)
    return pd.DataFrame(base)


@pytest.mark.parametrize("day,states", [(D(2026, 1, 9), ["done", "open", "open"]), (D(2026, 1, 10), ["done", "open", "open"]), (D(2026, 1, 11), ["done", "open_overdue", "open_overdue"]),
                                        (D(2026, 1, 12), ["done", "done", "open_overdue"])])
def test_a_milestone_is_overdue_the_day_after_its_planned_date_and_done_on_the_day_it_was_reached(day, states):
    got = delivery.milestone_slippage(milestones(), day, context=CTX)
    assert got["state"].tolist() == states


def test_the_slip_of_a_done_milestone_is_actual_minus_planned_and_a_milestone_reached_after_the_day_is_open_with_no_actual_date():
    got = delivery.milestone_slippage(milestones(), D(2026, 1, 9), context=CTX)
    assert got["slip_days"].iloc[0] == -2 and pd.isna(got["actual_date"].iloc[1])


# ---------------------------------------------------------------------------------------------------------------------- four properties of every function
def frames() -> dict:
    return {"project": projects(), "events": events(), "prices": pd.concat([price_rows(), price_rows(itm_key="ITM-2", unit_price=7.0)], ignore_index=True), "contract": contracts(),
            "milestone": milestones()}


CALLS = {
    "project_status_on": lambda f: delivery.project_status_on(f["project"], D(2026, 1, 10), context=CTX),
    "active_on": lambda f: delivery.active_on(f["project"], D(2026, 1, 10), context=CTX),
    "project_frame": lambda f: delivery.project_frame(f["project"], context=CTX).value,
    "schedule_overrun": lambda f: delivery.schedule_overrun(f["project"], D(2026, 11, 30), context=CTX),
    "price_list_on": lambda f: delivery.price_list_on(f["prices"], D(2026, 6, 1), context=CTX),
    "framework_for": lambda f: delivery.framework_for(f["contract"], "SUP-1", D(2026, 6, 1), context=CTX),
    "milestone_slippage": lambda f: delivery.milestone_slippage(f["milestone"], D(2026, 1, 11), context=CTX),
    "delay_days": lambda f: delivery.delay_days(f["events"], context=CTX),
}


def normal(r):
    if isinstance(r, tuple) and hasattr(r, "_fields"):
        return [normal(x) for x in r]
    if isinstance(r, pd.DataFrame):
        return r.sort_values(list(r.columns), kind="stable").reset_index(drop=True) if len(r.columns) else r
    if isinstance(r, list):
        return sorted(r, key=str)
    return r


def same(a, b) -> bool:
    if isinstance(a, list) and a and isinstance(a[0], (pd.DataFrame, list)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, pd.DataFrame):
        pd.testing.assert_frame_equal(a, b)
        return True
    return a == b


@pytest.mark.parametrize("name", sorted(CALLS))
def test_an_empty_frame_gives_an_empty_result_or_a_typed_error(name):
    f = {k: v.iloc[:0].copy() for k, v in frames().items()}
    try:
        r = CALLS[name](f)
    except HalvaroError:
        return
    parts = r if isinstance(r, tuple) else (r,)
    assert all(len(p) == 0 for p in parts if isinstance(p, (pd.DataFrame, list)))


@pytest.mark.parametrize("name", sorted(CALLS))
def test_the_order_of_the_rows_of_the_input_changes_nothing_but_the_order_of_the_rows_of_the_result(name):
    f = frames()
    shuffled = {k: v.sample(frac=1.0, random_state=5).reset_index(drop=True) for k, v in f.items()}
    assert same(normal(CALLS[name](f)), normal(CALLS[name](shuffled)))


@pytest.mark.parametrize("name", sorted(CALLS))
def test_a_duplicated_row_is_a_typed_error_or_leaves_the_result_as_it_was(name):
    f = frames()
    base = CALLS[name](f)
    dup = {k: pd.concat([v, v.iloc[:1]], ignore_index=True) for k, v in f.items()}
    try:
        got = CALLS[name](dup)
    except HalvaroError:
        return
    assert same(normal(base), normal(got))


@pytest.mark.parametrize("name", sorted(CALLS))
def test_the_input_frames_are_not_changed(name):
    f = frames()
    before = {k: v.copy(deep=True) for k, v in f.items()}
    CALLS[name](f)
    for k in f:
        pd.testing.assert_frame_equal(f[k], before[k])


# ---------------------------------------------------------------------------------------------------------------------- the comparable set, the price gaps, the project lists
def cell_projects() -> pd.DataFrame:
    return projects().assign(status="completed", start=[D(2020, 1, 1)] * 5, actual_end=[D(2021, 1, 1)] * 5, soil_class="clay", country=["DE"] * 4 + ["DK"],
                             route_length_m=[3999.0, 4000.0, 7500.0, 7501.0, 5000.0])


def test_the_route_window_of_a_profile_keeps_both_of_its_ends_and_every_removal_is_counted():
    got = delivery.comparable_set(cell_projects(), "de_clay_window", context=CTX)
    assert got.frame["prj_key"].tolist() == ["P2", "P3"] and got.dropped == {"country": 1, "route_window": 2}
    assert got.frame["prj_key"].is_monotonic_increasing, "sorted by prj_key"


def test_a_project_without_a_route_length_is_dropped_by_a_route_window_and_kept_by_a_profile_without_one():
    p = pd.concat([cell_projects().iloc[:3], cell_projects().iloc[:1].assign(prj_key="P6", route_length_m=None)], ignore_index=True)
    window = delivery.comparable_set(p, "de_clay_window", context=CTX)
    assert "P6" not in window.frame["prj_key"].tolist() and window.dropped.get("no_route_length", 0) + window.dropped.get("route_window", 0) == 2
    cell = delivery.comparable_set(p, "cell_de_dh_clay", context=CTX)
    assert "P6" in cell.frame["prj_key"].tolist() and not cell.frame.set_index("prj_key").loc["P6", "route_known"]
    strict = delivery.comparable_set(p, "cell_de_dh_clay", require_route_length=True, context=CTX)
    assert "P6" not in strict.frame["prj_key"].tolist() and strict.dropped["no_route_length"] == 1


def test_a_project_that_ends_after_the_date_is_not_completed_on_it_and_leaves_a_profile_for_completed_projects():
    p = cell_projects().assign(actual_end=[D(2021, 1, 1), D(2027, 1, 1), D(2021, 1, 1), D(2021, 1, 1), D(2021, 1, 1)])
    got = delivery.comparable_set(p, "cell_de_dh_clay", as_of=D(2026, 11, 30), context=CTX)
    assert "P2" not in got.frame["prj_key"].tolist() and got.dropped["status"] == 1


def test_a_gap_in_the_price_dates_is_the_days_between_the_rows_and_a_row_after_the_day_has_no_gap():
    prices = pd.concat([price_rows(valid_from=D(2026, 1, 1), valid_to=D(2026, 1, 31)), price_rows(valid_from=D(2026, 2, 3), valid_to=D(2026, 2, 28), unit_price=11.0),
                        price_rows(valid_from=D(2026, 3, 1), valid_to=None, currency="EUR", unit_price=1.5)], ignore_index=True)
    got = delivery.price_gaps(prices, context=CTX)
    assert [[pd.Timestamp(a), pd.Timestamp(b), n] for a, b, n in got.gaps[["gap_start", "gap_end", "days"]].values.tolist()] == [[pd.Timestamp("2026-02-01"), pd.Timestamp("2026-02-02"), 2]]
    assert [[pd.Timestamp(a), b, c] for a, b, c in got.currency_changes[["valid_from", "currency_before", "currency_after"]].values.tolist()] == [[pd.Timestamp("2026-03-01"), "DKK", "EUR"]]
    assert got.violations["rule"].tolist() == ["gap"]


def test_a_nested_row_makes_no_false_gap_and_a_window_adds_the_days_before_the_first_row():
    nested = pd.concat([price_rows(valid_from=D(2026, 1, 1), valid_to=D(2026, 12, 31)), price_rows(valid_from=D(2026, 2, 1), valid_to=D(2026, 2, 10), unit_price=9.0)], ignore_index=True)
    assert delivery.price_gaps(nested, context=CTX).gaps.empty
    win = delivery.price_gaps(price_rows(), window=(D(2025, 12, 25), D(2026, 1, 5)), context=CTX).gaps
    assert [[pd.Timestamp(a), pd.Timestamp(b), n] for a, b, n in win[["gap_start", "gap_end", "days"]].values.tolist()] == [[pd.Timestamp("2025-12-25"), pd.Timestamp("2025-12-31"), 7]]


def test_a_project_of_the_roster_without_role_rows_is_not_an_error_and_one_that_is_not_in_the_project_frame_is():
    roles = pd.DataFrame({"prj_key": ["P1"], "emp_key": ["EMP-1"], "project_role": ["pm"], "start": [D(2026, 1, 1)], "end": [None], "hours_total": [10.0], "basis": ["time_entry"]})
    got = delivery.roster(roles, projects(), ["P1", "P2"], context=CTX)
    assert got["prj_key"].tolist() == ["P1"]
    with pytest.raises(FrameError):
        delivery.roster(roles, projects(), ["P1", "P99"], context=CTX)


# ---------------------------------------------------------------------------------------------------------------------- tenders and carbon limits
def opportunities(**kw) -> pd.DataFrame:
    base = {"opp_key": ["OPP-1", "OPP-2", "OPP-3", "OPP-4"], "cus_key": ["CUS-1", "CUS-1", "CUS-2", "CUS-2"], "stage": ["tender", "tender", "won", "tender"], "is_open": [True, True, False, True],
            "project_type": ["dh_network"] * 4, "country": ["DE"] * 4, "soil_class": ["clay"] * 4, "route_length_m": [5000.0, None, 4000.0, 3000.0],
            "bid_deadline": [D(2026, 12, 1), D(2026, 11, 30), D(2026, 1, 5), None], "requirements": [None] * 4, "carbon_limit_kgco2e_per_m": [90.0, None, None, 80.0],
            "created_date": [D(2026, 10, 1), D(2026, 10, 1), D(2026, 1, 1), D(2026, 12, 15)], "name": ["a", "b", "c", "d"], "zone_key": [None] * 4}
    base.update(kw)
    return pd.DataFrame(base)


def test_a_tender_whose_deadline_has_passed_is_flagged_not_hidden_and_one_created_after_the_day_is_not_listed():
    got = delivery.open_tenders(opportunities(), D(2026, 11, 30), context=CTX).set_index("opp_key")
    assert got.index.tolist() == ["OPP-2", "OPP-1"], "sorted by bid deadline, a tender created after the day (OPP-4) and a won one (OPP-3) are not listed"
    assert got.loc["OPP-2", "days_to_deadline"] == 0 and not got.loc["OPP-2", "deadline_passed"], "the deadline day itself is not passed"
    late = delivery.open_tenders(opportunities(), D(2026, 12, 2), context=CTX).set_index("opp_key")
    assert late.loc["OPP-1", "days_to_deadline"] == -1 and bool(late.loc["OPP-1", "deadline_passed"]) and "OPP-1" in late.index


def test_a_tender_without_a_deadline_is_listed_last():
    got = delivery.open_tenders(opportunities(), D(2026, 12, 20), context=CTX)
    assert got["opp_key"].tolist() == ["OPP-2", "OPP-1", "OPP-4"] and pd.isna(got["bid_deadline"].iloc[-1])


def test_the_carbon_limits_are_listed_by_opportunity_and_a_limit_of_zero_or_below_is_refused():
    got = delivery.customer_carbon_limit(opportunities(), context=CTX)
    assert got["opp_key"].tolist() == ["OPP-1", "OPP-4"] and got["carbon_limit_kgco2e_per_m"].tolist() == [90.0, 80.0]
    for bad in (0.0, -1.0):
        with pytest.raises(FrameError):
            delivery.customer_carbon_limit(opportunities(carbon_limit_kgco2e_per_m=[bad, None, None, 80.0]), context=CTX)
    assert delivery.customer_carbon_limit(opportunities(carbon_limit_kgco2e_per_m=[None] * 4), context=CTX).empty


def test_the_profile_of_a_tender_is_one_row_and_an_unknown_key_or_a_list_of_keys_is_refused():
    got = delivery.tender_profile(opportunities(), "OPP-1", context=CTX)
    assert got["country"] == "DE" and got["route_length_m"] == 5000.0 and got["bid_deadline"] == pd.Timestamp("2026-12-01")
    assert pd.isna(delivery.tender_profile(opportunities(), "OPP-4", context=CTX)["bid_deadline"])
    for bad in ("OPP-99", ["OPP-1"]):
        with pytest.raises(FrameError):
            delivery.tender_profile(opportunities(), bad, context=CTX)


def test_the_two_views_of_the_delay_causes_each_add_up_to_one():
    ev = events(mtg_key=["MTG-1", None, "MTG-2"])
    shares = delivery.cause_shares(ev, projects(), context=CTX)
    for view, part in shares.groupby("view"):
        assert part["share"].sum() == pytest.approx(1.0), view
    assert set(shares["view"]) <= {"all_events", "full_linked"} and shares.loc[shares["view"] == "all_events", "days"].sum() == 12


# ---------------------------------------------------------------------------------------------------------------------- unusable values are a typed error, not a pandas error
def test_a_carbon_limit_of_text_is_a_frame_error_that_names_the_column():
    with pytest.raises(FrameError, match=r"crm\.opportunity\.carbon_limit_kgco2e_per_m holds a value that is not a number"):
        delivery.customer_carbon_limit(opportunities(carbon_limit_kgco2e_per_m=["90x", None, None, 80.0]), context=CTX)


def test_a_created_date_that_is_no_date_is_a_frame_error_that_names_the_column():
    with pytest.raises(FrameError, match=r"created_date"):
        delivery.open_tenders(opportunities(created_date=["2026-10-01x", D(2026, 10, 1), D(2026, 1, 1), D(2026, 12, 15)]), D(2026, 11, 30), context=CTX)


def test_a_bid_deadline_that_is_no_date_is_a_frame_error_in_the_profile_of_a_tender():
    with pytest.raises(FrameError, match=r"bid_deadline"):
        delivery.tender_profile(opportunities(bid_deadline=["2026-12-01x", D(2026, 11, 30), D(2026, 1, 5), None]), "OPP-1", context=CTX)


def test_hours_of_text_in_the_roles_are_a_frame_error_in_the_experience_network():
    roles = pd.DataFrame({"prj_key": ["P1"], "emp_key": ["EMP-1"], "project_role": ["pm"], "start": [D(2026, 1, 1)], "end": [None], "hours_total": ["80x"], "basis": ["time_entry"]})
    with pytest.raises(FrameError, match=r"projects\.project_role\.hours_total holds a value that is not a number"):
        delivery.experience_network(roles, projects().assign(soil_class="clay"), ["P1"], context=CTX)
