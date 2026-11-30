"""Edges of the most used functions of halvaro-esg, on small hand made frames (no release). The boundaries that the other test files do not hold (the turn of the year, a value exactly at a limit, a
length of zero, an entity without revenue) and four properties of every function: an empty frame gives an empty result or a typed error, the order of the rows changes nothing but the order of the result,
a duplicated row gives a typed error or the same result, and the input frame is not changed."""
from __future__ import annotations

import pandas as pd
import pytest
from halvaro import esg
from halvaro.core import Context
from halvaro.core.errors import FrameError, HalvaroError

CTX = Context(stage="month12", role="analyst")
COLUMNS = ["le_key", "period", "scope", "category", "line_no", "ghg_category", "method", "kgco2e", "restated_from_period", "supersedes_line_no", "is_superseded"]


def lines(extra=()) -> pd.DataFrame:
    rows = [("LE-01", "2025-01", 1, "mobile_combustion", 1, "1", None, 100.0, None, None, True), ("LE-01", "2025-01", 1, "mobile_combustion", 2, "1", None, 110.0, "2026-01", 1, False),
            ("LE-01", "2025-12", 1, "mobile_combustion", 1, "1", None, 50.0, None, None, False), ("LE-01", "2026-01", 1, "mobile_combustion", 1, "1", None, 5.0, None, None, False),
            ("LE-01", "2025-01", 2, "purchased_electricity", 1, "2", "location", 40.0, None, None, False), ("LE-01", "2025-01", 2, "purchased_electricity", 2, "2", "market", 80.0, None, None, False),
            ("LE-02", "2025-02", 3, "purchased_goods", 1, "3.1", None, 1000.0, None, None, False), ("LE-02", "2025-02", 3, "fuel_and_energy_related", 2, "3.3", None, 20.0, None, None, False), *extra]
    return pd.DataFrame(rows, columns=COLUMNS).astype({"supersedes_line_no": "Int64"})


def statutory() -> pd.DataFrame:
    return pd.DataFrame({"le_key": ["LE-01", "LE-02", None], "scope": ["entity", "entity", "group"], "fiscal_year": [2025] * 3, "revenue": [100_000_000.0, 10_000_000.0, 190_000_000.0],
                         "average_employees": [50.0, 20.0, 70.0], "currency": ["DKK", "EUR", "DKK"]})


def footprint() -> pd.DataFrame:
    rows = [(p, f"2025-{m:02d}", 100.0, 20.0, 10.0, 5.0, 135.0) for p in ("P1", "P2", "P3") for m in (1, 2)]
    return pd.DataFrame(rows, columns=["prj_key", "period", "materials_kgco2e", "transport_kgco2e", "site_kgco2e", "subcontractor_kgco2e", "total_kgco2e"])


def project(lengths=(1000.0, 500.0, None)) -> pd.DataFrame:
    return pd.DataFrame({"prj_key": ["P1", "P2", "P3"], "route_length_m": list(lengths), "start": pd.to_datetime(["2025-01-01"] * 3).date, "status": ["completed", "active", "active"]})


def requests() -> pd.DataFrame:
    return pd.DataFrame({"cus_key": ["C1", "C1", "C2"], "request_no": [1, 2, 1], "request_type": ["annual_questionnaire", "annual_questionnaire", "tender_requirement"],
                         "received": ["2026-01-10", "2026-03-01", "2026-02-09"], "due": ["2026-02-10", "2026-04-01", "2026-12-11"], "answered_date": ["2026-02-01", None, None],
                         "status": ["answered", "open", "open"], "opp_key": [None, None, "OPP-1"], "limit_kgco2e_per_m": [None, None, 90.0]})


# ---------------------------------------------------------------------------------------------------------------------- boundaries
def test_a_year_takes_the_periods_from_january_to_december_and_not_the_neighbours():
    v = esg.scope_totals(lines(), 2025, context=CTX).value.set_index("le_key")
    assert v.loc["LE-01", "scope1"] == 160.0 and v.loc["LE-01", "months"] == 2          # 2025-01 restated (110) and 2025-12 (50); 2026-01 is another year
    assert esg.scope_totals(lines(), 2026, context=CTX).value.set_index("le_key").loc["LE-01", "scope1"] == 5.0


def test_the_two_scope_2_totals_are_never_added_and_the_totals_use_one_method_each():
    v = esg.scope_totals(lines(), 2025, context=CTX).value.set_index("le_key").loc["LE-01"]
    assert (v["scope2_location"], v["scope2_market"]) == (40.0, 80.0)
    assert v["total_location_based"] == 160.0 + 40.0 and v["total_market_based"] == 160.0 + 80.0


def test_a_restated_line_counts_on_the_current_basis_and_the_original_on_the_first_booked_basis():
    cur = esg.scope_totals(lines(), 2025, "current", context=CTX).value.set_index("le_key").loc["LE-01", "scope1"]
    first = esg.scope_totals(lines(), 2025, "first_booked", context=CTX).value.set_index("le_key").loc["LE-01", "scope1"]
    assert (cur, first) == (160.0, 150.0)


def test_a_year_without_lines_gives_no_row_and_not_a_row_of_zeros():
    assert esg.scope_totals(lines(), 2019, context=CTX).value.empty


def test_a_statutory_report_in_euro_is_converted_at_the_fixed_rate_and_a_year_without_a_row_has_null_denominators():
    got = esg.intensity(lines(), statutory(), 2025, context=CTX).value.set_index("le_key")
    assert got.loc["LE-02", "revenue_dkk_m"] == pytest.approx(10.0 * 7.46) and got.loc["LE-01", "revenue_dkk_m"] == pytest.approx(100.0)
    none = esg.intensity(lines(), statutory().assign(fiscal_year=2024), 2025, context=CTX).value
    assert none["revenue_dkk_m"].isna().all() and none["employees"].isna().all()


def test_a_project_without_a_route_length_has_no_value_per_metre_and_a_length_of_zero_or_below_is_refused():
    pm = esg.per_metre(footprint(), project(), context=CTX).value.set_index("prj_key")
    assert pm.loc["P1", "kgco2e_per_m"] == pytest.approx(2 * 135.0 / 1000.0) and pd.isna(pm.loc["P3", "kgco2e_per_m"])
    for bad in (0.0, -5.0):
        with pytest.raises(FrameError, match="route_length_m must be positive or null"):
            esg.per_metre(footprint(), project((bad, 500.0, None)), context=CTX)


def test_a_value_exactly_at_the_limit_is_neither_above_nor_below():
    pm = esg.per_metre(footprint(), project(), context=CTX).value
    at = float(pm.set_index("prj_key").loc["P1", "kgco2e_per_m"])
    got = esg.limit_check(pm, pd.DataFrame({"prj_key": ["P1", "P2", "P3"]}), at, context=CTX)
    assert got.n_at == 1 and got.n_null == 1 and got.n_above + got.n_below == 1
    assert esg.limit_check(pm, pd.DataFrame({"prj_key": ["P1", "P9"]}), at * 2, context=CTX).n_null == 1, "a project of the set that is not in the frame counts as null"


def test_litres_need_the_fuel_content_and_kwh_are_divided_by_a_thousand():
    consumption = pd.DataFrame({"mtr_key": ["M1", "M2"], "period": ["2025-01"] * 2, "quantity": [3000.0, 100.0], "unit": ["kWh", "l"], "contract_type": [None, None], "cost_amount": [1.0, 1.0],
                                "currency": ["DKK", "DKK"], "source_sinv_key": [None, None]})
    meter = pd.DataFrame({"mtr_key": ["M1", "M2"], "carrier": ["electricity", "diesel"], "unit": ["kWh", "l"], "scope": [2, 1], "site_key": ["S1", "S1"], "kind": ["building", "vehicle_pool"]})
    with pytest.raises(FrameError, match="kWh per litre"):
        esg.energy_use_mwh(consumption, meter, context=CTX)
    got = esg.energy_use_mwh(consumption, meter, kwh_per_litre={"diesel": 10.0}, context=CTX).set_index("carrier")
    assert got.loc["electricity", "mwh"] == 3.0 and got.loc["diesel", "mwh"] == 1.0


@pytest.mark.parametrize("as_of,status", [("2026-02-09", "open"), ("2026-02-10", "open"), ("2026-02-11", "overdue")])
def test_a_request_is_overdue_the_day_after_it_was_due(as_of, status):
    r = requests().assign(answered_date=None)
    got = esg.open_requests(r, as_of, context=CTX).set_index(["cus_key", "request_no"])
    assert got.loc[("C1", 1), "status_as_of"] == status


# ---------------------------------------------------------------------------------------------------------------------- four properties of every function
def frames() -> dict:
    return {"L": lines(), "SR": statutory(), "PF": footprint(), "P": project(), "R": requests()}


CALLS = {
    "scope_totals": lambda f: esg.scope_totals(f["L"], 2025, context=CTX).value,
    "scope2_dual": lambda f: esg.scope2_dual(f["L"], 2025, context=CTX).value,
    "scope3_coverage": lambda f: esg.scope3_coverage(f["L"], year=2025, context=CTX).value,
    "intensity": lambda f: esg.intensity(f["L"], f["SR"], 2025, context=CTX).value,
    "per_metre": lambda f: esg.per_metre(f["PF"], f["P"], context=CTX).value,
    "component_split": lambda f: esg.component_split(f["PF"], f["P"], pd.DataFrame({"prj_key": ["P1", "P2"]}), context=CTX),
    "open_requests": lambda f: esg.open_requests(f["R"], "2026-04-02", context=CTX),
    "request_timeliness": lambda f: esg.request_timeliness(f["R"], context=CTX),
}


def normal(r):
    return r.sort_values(list(r.columns), kind="stable").reset_index(drop=True) if isinstance(r, pd.DataFrame) and len(r.columns) else r


@pytest.mark.parametrize("name", sorted(CALLS))
def test_an_empty_frame_gives_an_empty_result_or_a_typed_error(name):
    f = {k: v.iloc[:0].copy() for k, v in frames().items()}
    try:
        r = CALLS[name](f)
    except HalvaroError:
        return
    assert len(r) == 0 or name in EMPTY_BY_DESIGN and all(r[c].isna().all() or (r[c] == 0).all() or (r[c] == False).all() for c in r.columns if r[c].dtype.kind in "fib")


EMPTY_BY_DESIGN = ("component_split", "scope3_coverage")          # four components and fifteen categories are always listed, with no value (component_split) or with present false and zero kilograms


@pytest.mark.parametrize("name", sorted(CALLS))
def test_the_order_of_the_rows_of_the_input_changes_nothing_but_the_order_of_the_rows_of_the_result(name):
    f = frames()
    shuffled = {k: v.sample(frac=1.0, random_state=11).reset_index(drop=True) for k, v in f.items()}
    pd.testing.assert_frame_equal(normal(CALLS[name](f)), normal(CALLS[name](shuffled)))


@pytest.mark.parametrize("name", sorted(CALLS))
def test_a_duplicated_row_is_a_typed_error_or_leaves_the_result_as_it_was(name):
    f = frames()
    dup = {k: pd.concat([v, v.iloc[:1]], ignore_index=True) for k, v in f.items()}
    try:
        got = CALLS[name](dup)
    except HalvaroError:
        return
    pd.testing.assert_frame_equal(normal(CALLS[name](f)), normal(got))


@pytest.mark.parametrize("name", sorted(CALLS))
def test_the_input_frames_are_not_changed(name):
    f = frames()
    before = {k: v.copy(deep=True) for k, v in f.items()}
    CALLS[name](f)
    for k in f:
        pd.testing.assert_frame_equal(f[k], before[k])


# ---------------------------------------------------------------------------------------------------------------------- scope 3 coverage
def test_scope3_coverage_lists_all_fifteen_categories_with_the_reason_of_each_absent_one():
    got = esg.scope3_coverage(lines(), screening={"3.2": "screened out: capital goods are in 3.1"}, year=2025, context=CTX)
    v = got.value.set_index("ghg_category")
    assert len(v) == 15 and v.index.tolist()[:4] == ["3.1", "3.2", "3.3", "3.4"]
    assert v.loc["3.1", ["present", "n_lines", "kgco2e"]].tolist() == [True, 1, 1000.0] and v.loc["3.1", "reason"] is None
    assert v.loc["3.2", "reason"] == "screened out: capital goods are in 3.1" and not v.loc["3.2", "present"]
    assert v.loc["3.4", "reason"] == "not screened: decision needed", "an absent category without an entry is not silently screened out"


def test_a_reason_given_for_a_category_that_has_lines_is_ignored_with_a_warning():
    got = esg.scope3_coverage(lines(), screening={"3.1": "screened out"}, year=2025, context=CTX)
    assert got.value.set_index("ghg_category").loc["3.1", "reason"] is None and any("ignored" in w for w in got.warnings)


def test_a_year_without_lines_has_no_present_category_and_every_reason_is_given():
    v = esg.scope3_coverage(lines(), year=2019, context=CTX).value
    assert not v["present"].any() and (v["kgco2e"] == 0).all() and v["reason"].eq("not screened: decision needed").all()


# ---------------------------------------------------------------------------------------------------------------------- unusable values are a typed error, not a pandas error
def test_a_request_number_of_text_is_a_frame_error_in_the_tender_limits():
    with pytest.raises(FrameError, match=r"esg_data_request\.request_no holds a value that is not a whole number: '1x'"):
        esg.tender_limit(requests().assign(request_no=["1", "2", "1x"]), context=CTX)


def test_a_bid_deadline_of_text_is_a_frame_error_in_the_tender_limits():
    ot = pd.DataFrame({"opp_key": ["OPP-1"], "bid_deadline": ["2026-12-01x"]})
    with pytest.raises(FrameError, match=r"open_tenders frame bid_deadline holds a value that is not a date"):
        esg.tender_limit(requests(), None, ot, context=CTX)


@pytest.mark.parametrize("column", ["le_key", "period", "scope", "category", "is_superseded", "restated_from_period"])
@pytest.mark.parametrize("name", ["scope_totals", "scope2_dual", "scope3_coverage"])
def test_a_lines_frame_without_a_needed_column_is_a_frame_error_that_names_it(name, column):
    call = {"scope_totals": esg.scope_totals, "scope2_dual": esg.scope2_dual, "scope3_coverage": lambda L, y, context: esg.scope3_coverage(L, year=y, context=context)}[name]
    with pytest.raises(FrameError, match=rf"lacks column\(s\) .*{column}"):
        call(lines().drop(columns=[column]), 2025, context=CTX)


def test_a_target_without_a_number_and_a_lines_frame_without_kgco2e_are_frame_errors_in_the_progress_and_the_winter_ratio():
    t = pd.DataFrame({"target_no": [1.0, None], "scope": ["1", "3"], "baseline_year": [2023, 2023], "target_year": [2030, 2030], "baseline_value": [1000.0, 500.0], "target_value": [500.0, 250.0]})
    with pytest.raises(FrameError, match="a row without a target_no"):
        esg.target_progress(t, lines(), "2026-11-30", context=CTX)
    with pytest.raises(FrameError, match=r"lacks column\(s\) .*kgco2e"):
        esg.winter_ratio(lines().drop(columns=["kgco2e"]), context=CTX)
