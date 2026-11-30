"""Edge cases of ten more functions of halvaro-finance, third round (#689): budget_variance, forecast_vs_budget, mgmt_pl_check, utilisation, project_margin, cost_to_completion,
margin_trail, finance_exposure, price_steps, supplier_spend. Empty frames, one row, nulls, repeated keys, unsorted input, boundaries, tolerances, currency.

Ids F11 to F13 are fixes of this round, X13 a defect left (the note lib-edge-cases-finance-3 of the generator repository). A strict xfail names what the function should do and does not yet.
"""
import datetime as dt

import numpy as np
import pandas as pd
import pytest
from halvaro.core import Context, FrameError

from halvaro.finance import (
    budget_variance,
    cost_to_completion,
    finance_exposure,
    forecast_vs_budget,
    margin_trail,
    mgmt_pl_check,
    price_steps,
    project_margin,
    supplier_spend,
    utilisation,
)

CTX = Context(stage="month12", role="analyst")


# ---- budget_variance ------------------------------------------------------------------------------------------------------------------------------
BUDGET = pd.DataFrame({"le_key": ["LE-01"] * 2, "budget_version": ["BUD-2026"] * 2, "cc_key": ["CC-1"] * 2, "gl_key": ["GL-6000", "GL-6100"], "period": ["2026-01"] * 2,
                       "amount": [100.0, 50.0], "amount_dkk": [100.0, 50.0]})
ACTUAL = pd.DataFrame({"le_key": ["LE-01"] * 2, "cc_key": ["CC-1"] * 2, "gl_key": ["GL-6000", "GL-6200"], "period": ["2026-01"] * 2, "amount": [130.0, 20.0], "amount_dkk": [130.0, 20.0]})


def variance(b=BUDGET, a=ACTUAL, version="BUD-2026"):
    return budget_variance(b, a, version=version, context=CTX)


def test_an_account_in_only_one_of_the_two_is_a_line_with_zero_on_the_other_side_and_the_order_does_not_matter():
    got = variance()
    assert got[["gl_key", "budget", "actual", "variance"]].values.tolist() == [["GL-6000", 100.0, 130.0, 30.0], ["GL-6100", 50.0, 0.0, -50.0], ["GL-6200", 0.0, 20.0, 20.0]]
    pd.testing.assert_frame_equal(variance(BUDGET.iloc[::-1], ACTUAL.iloc[::-1]), got)
    assert np.isnan(got.variance_percent[2]), "no percent of a budget of zero"


def test_the_actuals_of_other_months_are_left_out_and_another_version_of_the_same_months_is_left_out():
    far = ACTUAL.assign(period="2027-05", amount=999.0, amount_dkk=999.0)
    pd.testing.assert_frame_equal(variance(a=pd.concat([ACTUAL, far])), variance())
    other = BUDGET.assign(budget_version="BUD-2025", amount=7.0, amount_dkk=7.0)
    pd.testing.assert_frame_equal(variance(pd.concat([BUDGET, other])), variance())


def test_an_empty_actual_frame_is_all_budget_and_a_version_without_lines_is_refused_by_name():
    assert variance(a=ACTUAL.iloc[0:0]).actual.tolist() == [0.0, 0.0]
    for b, version in ((BUDGET.iloc[0:0], "BUD-2026"), (BUDGET, "BUD-2025")):
        with pytest.raises(FrameError, match=f"budget version '{version}' has no lines"):
            variance(b, version=version)


def test_a_repeated_line_is_refused_and_two_entities_stay_apart():
    with pytest.raises(FrameError, match="one row per entity, cost centre, account and period"):
        variance(pd.concat([BUDGET, BUDGET.iloc[:1]]))
    two = variance(pd.concat([BUDGET, BUDGET.assign(le_key="LE-02")]), pd.concat([ACTUAL, ACTUAL.assign(le_key="LE-02", amount=1.0, amount_dkk=1.0)]))
    assert two.groupby("le_key").actual.sum().to_dict() == {"LE-01": 150.0, "LE-02": 2.0}


@pytest.mark.parametrize("which", ["budget", "actual"])
@pytest.mark.parametrize("column", ["amount", "amount_dkk"])
def test_a_null_amount_is_refused_and_not_counted_as_zero(which, column):
    b, a = (BUDGET.assign(**{column: [np.nan, 50.0]}), ACTUAL) if which == "budget" else (BUDGET, ACTUAL.assign(**{column: [np.nan, 20.0]}))
    with pytest.raises(FrameError, match="2? ?amounts are null|1 amounts are null"):
        variance(b, a)


@pytest.mark.xfail(strict=True, reason="X13: a period that is not text like 2026-01 is accepted and listed as it is; the other period functions refuse it")
def test_a_period_that_is_not_a_month_is_refused():
    with pytest.raises(FrameError):
        variance(BUDGET.assign(period="2026-1"))


# ---- forecast_vs_budget ---------------------------------------------------------------------------------------------------------------------
FC = pd.DataFrame({"le_key": ["LE-01"] * 2, "forecast_version": ["FC-1"] * 2, "cc_key": ["CC-1"] * 2, "gl_key": ["GL-6000"] * 2, "period": ["2026-01", "2026-02"], "amount_dkk": [110.0, 120.0],
                   "basis": ["actual", "projected"]})
FV = pd.DataFrame({"forecast_version": ["FC-1"], "actuals_through_period": ["2026-01"], "budget_version": ["BUD-2026"]})
BL = pd.DataFrame({"le_key": ["LE-01"], "budget_version": ["BUD-2026"], "cc_key": ["CC-1"], "gl_key": ["GL-6000"], "period": ["2026-01"], "amount_dkk": [100.0]})


def versus(f=FC, v=FV, b=BL):
    return forecast_vs_budget(f, v, b, context=CTX)


def test_a_month_without_budget_has_zero_budget_and_the_basis_follows_the_last_actual_month():
    got = versus()
    assert got[["period", "forecast_dkk", "budget_dkk", "difference_dkk", "basis_ok"]].values.tolist() == [["2026-01", 110.0, 100.0, 10.0, True], ["2026-02", 120.0, 0.0, 120.0, True]]
    assert versus(v=FV.assign(actuals_through_period="2026-02")).basis_ok.tolist() == [True, False], "a projected month inside the actual months has the wrong basis"
    assert versus(f=FC.assign(basis=["projected", "actual"])).basis_ok.tolist() == [False, False]


def test_empty_inputs_give_an_empty_frame_or_a_forecast_without_budget_and_an_unknown_version_is_named():
    assert versus(FC.iloc[0:0], FV.iloc[0:0], BL.iloc[0:0]).empty and versus(f=FC.iloc[0:0]).empty
    assert versus(b=BL.iloc[0:0]).budget_dkk.tolist() == [0.0, 0.0]
    with pytest.raises(FrameError, match="forecast version 'FC-9' is not in finance.forecast_version"):
        versus(FC.assign(forecast_version="FC-9"))
    with pytest.raises(FrameError, match="one row per key"):
        versus(pd.concat([FC, FC.iloc[:1]]))
    with pytest.raises(FrameError, match="one row per key"):
        versus(v=pd.concat([FV, FV]))
    pd.testing.assert_frame_equal(versus(FC.iloc[::-1]), versus())


# ---- mgmt_pl_check and utilisation ------------------------------------------------------------------------------------------------------------
COSTS = ["project_labour_cost", "project_other_direct_cost", "service_direct_cost", "stock_and_inventory_cost", "staff_cost", "labour_absorbed", "overhead_cost", "overhead_allocated",
         "depreciation_and_amortisation", "other_operating_cost"]
PL = pd.DataFrame({"le_key": ["LE-01"], "dep_key": ["DEP-1"], "period": ["2026-01"], "total_revenue": [100.0], "total_cost": [60.0], "operating_result": [40.0], **{c: [0.0] for c in COSTS}})
PL["project_labour_cost"] = 60.0
TB = pd.DataFrame({"le_key": ["LE-01"] * 2, "period": ["2026-01"] * 2, "gl_key": ["GL-5100", "GL-6000"], "debit": [0.0, 60.0], "credit": [100.0, 0.0]})


def mgmt(p=PL, t=TB, **kw):
    return mgmt_pl_check(p, t, context=CTX, **kw)


def test_a_consistent_management_result_has_no_fault_and_each_difference_is_named_with_its_rule():
    assert mgmt().empty
    assert mgmt(PL.assign(operating_result=[30.0])).rule.tolist() == ["result_differs_from_ledger", "result_not_revenue_less_cost"]
    assert mgmt(PL.assign(total_revenue=[np.nan])).rule.tolist()[0] == "revenue_differs_from_ledger"


def test_the_tolerance_of_the_result_check_is_inclusive_and_two_departments_do_not_hide_a_gap_in_the_sum():
    assert mgmt(PL.assign(operating_result=[41.0])).rule.tolist() == ["result_not_revenue_less_cost"], "revenue less cost is 40, the stored 41 is a fault of its own line; the ledger gap of 1.00 is inside the tolerance"
    assert "result_differs_from_ledger" in mgmt(PL.assign(operating_result=[41.01])).rule.tolist()
    two = mgmt(pd.concat([PL, PL.assign(dep_key="DEP-2")]))
    assert "result_differs_from_ledger" in two.rule.tolist()
    with pytest.raises(FrameError, match="more than one row for an entity, department and period"):
        mgmt(pd.concat([PL, PL]))


def test_an_empty_management_table_or_ledger_is_a_difference_not_a_pass():
    assert not mgmt(PL.iloc[0:0]).empty and not mgmt(t=TB.iloc[0:0]).empty


HOURS = pd.DataFrame({"le_key": ["LE-01"] * 2, "dep_key": ["DEP-1"] * 2, "period": ["2026-01", "2026-02"], "utilisation_pct": [75.0, 80.0], "project_hours": [100.0, 120.0],
                      "service_hours": [20.0, 20.0], "available_hours": [160.0, 175.0]})


def test_utilisation_by_period_and_by_department_and_the_empty_frames_have_their_columns():
    assert utilisation(HOURS, context=CTX).agrees.tolist() == [True, True]
    assert utilisation(HOURS, by="department", context=CTX).utilisation_pct.tolist() == [77.61]
    assert list(utilisation(HOURS.iloc[0:0], by="department", context=CTX).columns) == ["le_key", "dep_key", "project_hours", "service_hours", "available_hours", "utilisation_pct"]
    assert len(utilisation(HOURS.iloc[0:0], context=CTX)) == 0


def test_no_available_hours_gives_no_percent_a_percent_above_100_is_kept_and_a_repeated_row_is_refused():
    zero = utilisation(HOURS.assign(available_hours=[0.0, 175.0]), context=CTX)
    assert np.isnan(zero.utilisation_pct[0]) and zero.utilisation_pct[1] == 80.0
    over = utilisation(HOURS.assign(project_hours=[200.0, 120.0], utilisation_pct=[137.5, 80.0]), context=CTX)
    assert over.utilisation_pct[0] == 137.5 and bool(over.agrees[0])
    with pytest.raises(FrameError, match="more than one row"):
        utilisation(pd.concat([HOURS, HOURS.iloc[:1]]), context=CTX)
    with pytest.raises(FrameError, match="'period' or 'department'"):
        utilisation(HOURS, by="year", context=CTX)


# ---- project_margin, cost_to_completion, margin_trail, finance_exposure ------------------------------------------------------------------------
PF = pd.DataFrame({"prj_key": ["PRJ-1", "PRJ-2"], "period": ["2026-03"] * 2, "contract_value": [1000.0, 1000.0], "eac": [800.0, 1200.0], "actual_cost": [400.0, 600.0],
                   "revenue_recognised": [500.0, 500.0], "loss_provision": [0.0, 100.0]})


def test_the_margin_in_percent_and_the_cases_where_it_has_no_percent():
    got = project_margin(PF, context=CTX).set_index("prj_key")
    assert got.margin_pct.to_dict() == {"PRJ-1": 20.0, "PRJ-2": -40.0} and got.forecast_margin_pct.to_dict() == {"PRJ-1": 20.0, "PRJ-2": -20.0}
    assert np.isnan(project_margin(PF.assign(contract_value=[0.0, 1000.0]), context=CTX).forecast_margin_pct[0]), "no percent of a contract of zero"
    assert np.isnan(project_margin(PF.assign(revenue_recognised=[0.0, 500.0]), context=CTX).margin_pct[0]), "no percent of revenue of zero"
    assert len(project_margin(PF.iloc[0:0], context=CTX)) == 0 and project_margin(PF.iloc[::-1], context=CTX).index.tolist() == [1, 0]


PC = pd.DataFrame({"prj_key": ["PRJ-1"], "period": ["2026-03"], "currency": ["DKK"], "eac": [800.0], "actual_cost": [400.0], "committed_cost": [100.0]})


def to_complete(f=PC, keys=("PRJ-1",), period="2026-03"):
    return cost_to_completion(f, keys, period, context=CTX)


def test_the_cost_to_completion_of_a_project_without_a_row_names_the_reason_and_one_key_may_be_a_text():
    got = to_complete(keys=("PRJ-1", "PRJ-9")).set_index("prj_key")
    assert got.loc["PRJ-1", ["cost_to_completion", "uncommitted"]].tolist() == [400.0, 300.0] and got.loc["PRJ-9", "reason"] == "no finance row"
    assert to_complete(keys="PRJ-1").prj_key.tolist() == ["PRJ-1"] and to_complete(keys=()).empty
    assert to_complete(PC.iloc[0:0]).reason.tolist() == ["no finance row"] and to_complete(period="2026-04").reason.tolist() == ["no finance row"]


def test_a_repeated_key_or_row_and_a_period_that_is_not_text_like_2025_11_are_refused():
    with pytest.raises(FrameError, match="repeated keys"):
        to_complete(keys=("PRJ-1", "PRJ-1"))
    with pytest.raises(FrameError, match="more than one row for a project in 2026-03"):
        to_complete(pd.concat([PC, PC]))
    with pytest.raises(FrameError, match="period must be text like 2025-11"):
        to_complete(period="2026-3")


def test_a_cost_above_the_estimate_gives_a_negative_cost_to_completion_and_a_commitment_above_it_a_negative_uncommitted():
    assert to_complete(PC.assign(actual_cost=[900.0])).cost_to_completion.tolist() == [-100.0]
    assert to_complete(PC.assign(committed_cost=[900.0])).uncommitted.tolist() == [-500.0]


TRAIL = pd.DataFrame({"prj_key": ["PRJ-1", "PRJ-1"], "period": ["2026-02", "2026-03"], "currency": ["EUR", "EUR"], "contract_value": [1000.0, 1000.0], "eac": [800.0, 800.0],
                      "actual_cost": [300.0, 400.0], "revenue_recognised": [400.0, 500.0], "loss_provision": [0.0, 0.0]})
WRITE_DOWN = pd.DataFrame({"posting_date": ["2026-03-15"], "amount": [40.0], "amount_dkk": [300.0]})


def test_a_write_down_marks_the_month_of_its_posting_date_from_the_first_to_the_last_day():
    for day, month in (("2026-03-01", "2026-03"), ("2026-03-15", "2026-03"), ("2026-03-31", "2026-03"), ("2026-02-28", "2026-02")):
        got = margin_trail(TRAIL, "PRJ-1", WRITE_DOWN.assign(posting_date=day), context=CTX)
        assert got[got.write_down_period].period.tolist() == [month], day
    assert not margin_trail(TRAIL, "PRJ-1", context=CTX).write_down_period.any() and not margin_trail(TRAIL, "PRJ-1", WRITE_DOWN.iloc[0:0], context=CTX).write_down_period.any()


def test_a_write_down_in_a_month_without_a_row_a_project_without_rows_and_a_repeated_period_are_refused_and_the_order_does_not_matter():
    for bad in ("2026-04-01", "2025-01-01"):
        with pytest.raises(FrameError, match="a month without a finance.project_financials row"):
            margin_trail(TRAIL, "PRJ-1", WRITE_DOWN.assign(posting_date=bad), context=CTX)
    with pytest.raises(FrameError, match="PRJ-9 has no rows"):
        margin_trail(TRAIL, "PRJ-9", context=CTX)
    with pytest.raises(FrameError, match="more than one row of PRJ-1 in a period"):
        margin_trail(pd.concat([TRAIL, TRAIL.iloc[:1]]), "PRJ-1", WRITE_DOWN, context=CTX)
    pd.testing.assert_frame_equal(margin_trail(TRAIL.iloc[::-1], "PRJ-1", WRITE_DOWN, context=CTX), margin_trail(TRAIL, "PRJ-1", WRITE_DOWN, context=CTX))


EXPOSURE = pd.DataFrame({"prj_key": ["PRJ-1"], "period": ["2026-03"], "currency": ["EUR"], "price_exposure": [100.0], "price_recoverable": [40.0]})


def test_the_exposure_is_converted_at_the_fixed_booking_rate_per_currency_and_a_month_without_exposure_is_empty():
    got = finance_exposure(pd.concat([EXPOSURE, EXPOSURE.assign(prj_key="PRJ-2", currency="DKK")]), "2026-03", context=CTX).set_index("prj_key")
    assert got.loc["PRJ-2", "price_exposure_dkk"] == 100.0 and got.loc["PRJ-1", "price_exposure_dkk"] == pytest.approx(100.0 * 7.46)
    assert finance_exposure(EXPOSURE, "2026-04", context=CTX).empty and finance_exposure(EXPOSURE.iloc[0:0], "2026-03", context=CTX).empty
    assert finance_exposure(EXPOSURE.assign(price_exposure=0.0, price_recoverable=0.0), "2026-03", context=CTX).empty, "a project without exposure is not listed"


@pytest.mark.parametrize("period", ["2026-3", "202603", "2026-13", None, 202603])
def test_a_period_that_is_not_text_like_2026_03_is_refused_not_answered_with_an_empty_frame(period):
    with pytest.raises(FrameError, match="period must be text like 2025-11"):
        finance_exposure(EXPOSURE, period, context=CTX)


def test_a_repeated_project_a_null_amount_are_refused():
    with pytest.raises(FrameError, match="more than one row for a project in 2026-03"):
        finance_exposure(pd.concat([EXPOSURE, EXPOSURE]), "2026-03", context=CTX)
    with pytest.raises(FrameError, match="amounts are null"):
        finance_exposure(EXPOSURE.assign(price_exposure=[np.nan]), "2026-03", context=CTX)


# ---- price_steps ------------------------------------------------------------------------------------------------------------------------------
BEFORE = pd.DataFrame({"sup_key": ["SUP-1"], "itm_key": ["ITM-1"], "unit_price": [10.0], "currency": ["EUR"], "change_reason": ["list"]})
AFTER = pd.DataFrame({"sup_key": ["SUP-1"], "itm_key": ["ITM-1"], "unit_price": [11.0], "currency": ["EUR"], "change_reason": ["framework_amendment"]})


def test_a_price_step_is_the_difference_in_percent_and_it_is_amended_when_the_reason_says_so():
    got = price_steps(BEFORE, AFTER, context=CTX)
    assert got[["step", "step_percent", "amended", "side"]].values.tolist() == [[1.0, 10.0, True, "both"]]
    assert not price_steps(BEFORE, AFTER, reason="list", context=CTX).amended[0]
    assert price_steps(BEFORE, AFTER.assign(unit_price=[10.0], change_reason=["list"]), context=CTX).step.tolist() == [0.0]


def test_an_item_on_one_side_only_is_listed_with_its_side_and_no_step_and_a_price_of_zero_has_no_percent():
    assert price_steps(BEFORE.iloc[0:0], AFTER, context=CTX).side.tolist() == ["after_only"]
    assert price_steps(BEFORE, AFTER.iloc[0:0], context=CTX).side.tolist() == ["before_only"] and price_steps(BEFORE.iloc[0:0], AFTER.iloc[0:0], context=CTX).empty
    zero = price_steps(BEFORE.assign(unit_price=[0.0]), AFTER, context=CTX)
    assert zero.step.tolist() == [11.0] and np.isnan(zero.step_percent[0])


def test_a_repeated_price_a_null_price_and_a_change_of_currency_are_refused():
    with pytest.raises(FrameError, match="more than one price for a supplier and item"):
        price_steps(pd.concat([BEFORE, BEFORE]), AFTER, context=CTX)
    with pytest.raises(FrameError):
        price_steps(BEFORE, AFTER.assign(unit_price=[np.nan]), context=CTX)
    with pytest.raises(FrameError):
        price_steps(BEFORE, AFTER.assign(currency=["DKK"]), context=CTX)


# ---- supplier_spend ---------------------------------------------------------------------------------------------------------------------------
INVOICES = pd.DataFrame({"sup_key": ["SUP-1"] * 2, "invoice_type": ["invoice", "credit_note"], "invoice_date": ["2026-01-05", "2026-01-20"], "net_amount_dkk": [100.0, 30.0]})
SUPPLIERS = pd.DataFrame({"sup_key": ["SUP-1"], "category": ["steel"]})


def spend(i=INVOICES, s=SUPPLIERS, a="2026-01-01", b="2026-01-31"):
    return supplier_spend(i, s, a, b, context=CTX)


def test_a_credit_note_is_taken_off_and_both_ends_of_the_period_are_inside_it():
    assert spend().values.tolist() == [["SUP-1", "steel", 2, 70.0]]
    assert spend(a="2026-01-05", b="2026-01-05").spend_dkk.tolist() == [100.0] and spend(a="2026-01-06", b="2026-01-20").spend_dkk.tolist() == [-30.0]
    assert spend(a="2026-01-06", b="2026-01-19").empty and spend(INVOICES.iloc[0:0]).empty
    pd.testing.assert_frame_equal(spend(INVOICES.iloc[::-1]), spend())


def test_a_supplier_that_is_not_known_a_repeated_supplier_a_period_the_wrong_way_round_and_a_null_amount_are_refused():
    with pytest.raises(FrameError, match="suppliers with invoices are not in procurement.supplier"):
        spend(s=SUPPLIERS.iloc[0:0])
    with pytest.raises(FrameError, match="duplicate sup_key"):
        spend(s=pd.concat([SUPPLIERS, SUPPLIERS]))
    with pytest.raises(FrameError, match="after end"):
        spend(a="2026-02-01", b="2026-01-01")
    with pytest.raises(FrameError, match="amounts are null"):
        spend(INVOICES.assign(net_amount_dkk=[np.nan, 30.0]))
    assert spend(a=dt.date(2026, 1, 1), b=dt.date(2026, 1, 31)).spend_dkk.tolist() == [70.0]


def test_an_invoice_type_that_is_neither_invoice_nor_credit_note_is_refused_and_named():
    with pytest.raises(FrameError, match="invoice_type weird is neither invoice nor credit_note"):
        spend(INVOICES.assign(invoice_type=["weird", "credit_note"]))
    assert spend(INVOICES.assign(invoice_type=["weird", "credit_note"]), a="2026-01-10", b="2026-01-31").spend_dkk.tolist() == [-30.0], "a type outside the period is not looked at"
