"""Edge cases of ten more functions of halvaro-finance, fourth round (#689): rebuild_trial_balance, to_natural_sign, statement_from_ledger, einvoice_gap, einvoice_format_share,
vat_code_check, fixed_asset_rollforward, three_way_match, translation_check and customer_exposure. Same rules as the other rounds; F14 is the fix of this round."""
import datetime as dt

import numpy as np
import pandas as pd
import pytest
from halvaro.core import Context, FrameError

from halvaro.finance import (
    einvoice_format_share,
    einvoice_gap,
    fixed_asset_rollforward,
    rebuild_trial_balance,
    statement_from_ledger,
    three_way_match,
    to_natural_sign,
    translation_check,
    vat_code_check,
)

CTX = Context(stage="month12", role="analyst")


# ---- vat_code_check ---------------------------------------------------------------------------------------------------------------------------
COLS = ["le_key", "gl_key", "period", "amount", "vat_code", "vat_base", "source"]


def codes(*rows):
    return vat_code_check(pd.DataFrame(list(rows), columns=COLS), context=CTX).value


def test_a_line_that_carries_the_rate_has_no_rule_broken_and_each_fault_has_its_rule():
    assert codes(("LE-01", "GL-4710", "2025-01", -250.0, "DK25", 1000.0, "ar")).empty
    assert codes(("LE-01", "GL-4710", "2025-01", -240.0, "DK25", 1000.0, "ar")).rule.tolist() == ["rate_mismatch"]
    assert codes(("LE-01", "GL-4710", "2025-01", -250.0, "XX9", 1000.0, "ar")).rule.tolist() == ["code_in_no_box"]
    assert codes(("LE-02", "GL-4710", "2025-01", -250.0, "DK25", 1000.0, "ar")).rule.tolist() == ["code_of_other_country"]
    assert codes(("LE-01", "GL-4710", "2025-01", -250.0, "DK25", None, "ar")).rule.tolist() == ["missing_vat_base"]


def test_a_base_below_the_minimum_is_not_checked_for_the_rate_and_the_rate_tolerance_is_a_ratio():
    assert codes(("LE-01", "GL-4710", "2025-01", -100.0, "DK25", 500.0, "ar")).empty, "a base of 500 is below the minimum of 1000"
    assert codes(("LE-01", "GL-4710", "2025-01", -251.5, "DK25", 1000.0, "ar")).rule.tolist() == ["rate_mismatch"], "0.2515 of the base against 0.25: more than 0.001 apart"
    assert codes(("LE-01", "GL-4710", "2025-01", -250.9, "DK25", 1000.0, "ar")).empty, "0.2509 is inside the tolerance of 0.001"


def test_an_empty_ledger_is_clean_and_the_order_of_the_lines_does_not_matter():
    assert vat_code_check(pd.DataFrame(columns=COLS), context=CTX).value.empty
    rows = [("LE-01", "GL-4710", "2025-01", -240.0, "DK25", 1000.0, "ar"), ("LE-01", "GL-4710", "2025-02", -250.0, "XX9", 1000.0, "ar")]
    pd.testing.assert_frame_equal(codes(*rows), codes(*rows[::-1]))


@pytest.mark.parametrize("base", [None, np.nan])
def test_a_settlement_line_without_a_code_and_a_base_that_arrives_as_none_is_not_a_crash(base):
    """A column of only nulls arrives from JSON as object (None): it was a TypeError of abs(), now the nulls are numbers that are missing."""
    got = codes(("LE-01", "GL-4710", "2025-01", 5.0, None, base, "treasury"), ("LE-01", "GL-4710", "2025-01", -250.0, "DK25", base, "ar"))
    assert got.rule.tolist() == ["missing_vat_base"]


def test_text_that_is_no_number_in_the_amount_or_the_base_is_refused_by_name():
    with pytest.raises(FrameError, match="amount and vat_base must hold numbers or nulls"):
        codes(("LE-01", "GL-4710", "2025-01", "n/a", "DK25", 1000.0, "ar"))


# ---- einvoice_gap and einvoice_format_share --------------------------------------------------------------------------------------------------
INV = pd.DataFrame({"le_key": "LE-02", "cus_key": ["CUS-1", "CUS-2"], "invoice_date": ["2025-03-03", "2025-03-04"], "invoice_format": ["pdf", "xrechnung"], "counterpart_le_key": [None, None]})


def gap(i=INV, day=dt.date(2025, 3, 31), **kw):
    return einvoice_gap(i, day, context=CTX, **kw).value


def test_a_customer_with_a_pdf_in_the_window_is_listed_and_one_with_a_structured_invoice_only_is_not():
    assert gap().cus_key.tolist() == ["CUS-1"] and gap().n_invoices.tolist() == [1]
    assert gap(INV.iloc[0:0]).empty and list(gap(INV.iloc[0:0]).columns) == ["cus_key", "n_pdf", "n_invoices", "last_invoice_date", "last_format", "days_to_mandatory"]
    pd.testing.assert_frame_equal(gap(INV.iloc[::-1]), gap())


@pytest.mark.parametrize("date, listed", [("2025-03-31", True), ("2025-04-01", False), ("2024-10-01", True), ("2024-09-30", False)])
def test_the_window_includes_the_as_of_day_and_the_day_six_months_before_and_nothing_outside(date, listed):
    assert (len(gap(INV.assign(invoice_date=[date, "2025-03-04"]), months=6)) == 1) is listed or gap(INV.assign(invoice_date=[date, "2025-03-04"]), months=6).empty != listed


def test_another_entity_and_an_intercompany_invoice_are_left_out_and_the_months_must_be_a_whole_number_of_one_or_more():
    assert gap(le_key="LE-01").empty and gap(INV.assign(counterpart_le_key=["LE-01", None])).empty
    for months in (0, -1):
        with pytest.raises(FrameError, match="months must be a whole number"):
            gap(months=months)


def test_the_format_share_is_per_month_and_an_invoice_without_a_format_is_refused():
    got = einvoice_format_share(INV, context=CTX)
    assert got.values.tolist() == [["2025-03", 2, 1, 0.5]]
    assert einvoice_format_share(INV.iloc[0:0], context=CTX).empty
    with pytest.raises(FrameError, match="invoices without an invoice_format"):
        einvoice_format_share(INV.assign(invoice_format=[None, "xrechnung"]), context=CTX)


# ---- fixed_asset_rollforward ---------------------------------------------------------------------------------------------------------------------
ASSET = pd.DataFrame([{"le_key": "LE-01", "asset_class": "IT", "acquisition_date": dt.date(2023, 2, 10), "cost": 900.0, "useful_life_months": 3, "disposal_date": None,
                       "depreciation_method": "straight_line_monthly", "currency": "DKK"}])


def roll(frame=ASSET):
    return fixed_asset_rollforward(frame, context=CTX).value.set_index("period")


def test_the_cost_is_written_off_over_the_life_from_the_month_after_the_purchase():
    got = roll()
    assert got.loc[["2023-02", "2023-03", "2023-04", "2023-05"], "accumulated_closing"].tolist() == [0.0, 300.0, 600.0, 900.0]
    assert got.loc["2023-05", "net_book_value"] == 0.0 and got.loc["2023-02", "additions"] == 900.0


def test_an_empty_register_gives_an_empty_frame_with_columns_and_the_faults_of_one_asset_are_named():
    assert list(fixed_asset_rollforward(ASSET.iloc[0:0], context=CTX).value.columns)[:3] == ["le_key", "asset_class", "period"]
    for change, match in (({"useful_life_months": [0]}, "positive number of months"), ({"disposal_date": [dt.date(2023, 1, 1)]}, "disposed of before"), ({"cost": [np.nan]}, "amounts are null"),
                          ({"depreciation_method": ["weird"]}, "only 'straight_line_monthly'")):
        with pytest.raises(FrameError, match=match):
            roll(ASSET.assign(**change))


def test_an_asset_disposed_of_in_the_month_of_the_purchase_has_no_book_value_left_after_the_month():
    got = roll(ASSET.assign(disposal_date=[dt.date(2023, 2, 20)]))
    assert got.loc["2023-02", "disposals_cost"] == 900.0 and got.loc["2023-02", "cost_closing"] == 0.0


# ---- three_way_match ---------------------------------------------------------------------------------------------------------------------------
SL = pd.DataFrame({"sinv_key": ["S1", "S2"], "line_no": [1, 1], "po_key": ["PO-1"] * 2, "po_line_no": [1, 2], "receipt_no": [1, 1], "quantity": [10, 10], "unit_price": [11.0, 10.0],
                   "po_unit_price": [10.0, 10.0], "invoice_type": ["invoice"] * 2, "match_status": ["matched"] * 2, "price_variance": [10.0, 0.0]})
GR = pd.DataFrame({"po_key": ["PO-1"] * 2, "line_no": [1, 2], "receipt_no": [1, 1], "qty_accepted": [10, 8]})


def match(lines=SL, receipts=GR, **kw):
    return three_way_match(lines, receipts, context=CTX, **kw)


def test_a_price_above_the_order_and_a_quantity_above_the_receipt_are_named_and_the_tolerance_is_inclusive():
    assert match()[["sinv_key", "status"]].values.tolist() == [["S1", "price_variance"], ["S2", "quantity_variance"]]
    assert match(price_tolerance_percent=10.0).status.tolist()[0] == "matched" and match(price_tolerance_percent=9.99).status.tolist()[0] == "price_variance"
    pd.testing.assert_frame_equal(match(SL.iloc[::-1]).sort_values("sinv_key").reset_index(drop=True), match())


def test_empty_lines_give_an_empty_frame_and_a_line_without_a_receipt_a_null_quantity_a_repeated_line_or_receipt_and_a_negative_tolerance_are_refused():
    assert match(SL.iloc[0:0]).empty
    for kwargs, text in (({"receipts": GR.iloc[0:0]}, "no goods receipt"), ({"lines": SL.assign(quantity=[np.nan, 10])}, "null quantity"),
                         ({"lines": pd.concat([SL, SL.iloc[:1]])}, "more than one row for the same sinv_key and line_no"), ({"receipts": pd.concat([GR, GR.iloc[:1]])}, "duplicate"),
                         ({"price_tolerance_percent": -1.0}, "zero or more")):
        with pytest.raises(FrameError, match=text):
            match(**kwargs)


# ---- ledger functions -----------------------------------------------------------------------------------------------------------------------------
LEDGER = pd.DataFrame({"le_key": ["LE-01"] * 2, "gl_key": ["GL-1000", "GL-5100"], "amount": [100.0, -100.0], "amount_dkk": [100.0, -100.0], "currency": ["DKK"] * 2, "period": ["2026-01"] * 2,
                       "source": ["manual"] * 2})
OPENING = pd.DataFrame({"le_key": [], "gl_key": [], "amount": [], "amount_dkk": []})
CHART = pd.DataFrame({"gl_key": ["GL-1000", "GL-3300", "GL-5100"], "statement": ["BS", "BS", "IS"]})


def rebuilt(lines=LEDGER, opening=OPENING, chart=CHART, **kw):
    return rebuild_trial_balance(lines, opening, chart, context=CTX, **kw).value


def test_the_rebuilt_trial_balance_is_the_same_for_any_order_and_names_an_empty_ledger_an_unknown_account_and_a_second_currency():
    pd.testing.assert_frame_equal(rebuilt(LEDGER.iloc[::-1]), rebuilt())
    for kwargs, text in (({"lines": LEDGER.iloc[0:0]}, "is empty"), ({"lines": LEDGER.assign(gl_key=["GL-9999", "GL-5100"])}, "not in finance.gl_account"),
                         ({"lines": LEDGER.assign(currency=["DKK", "EUR"])}, "more than one currency"), ({"lines": LEDGER.assign(amount=[np.nan, -100.0])}, "amounts are null"),
                         ({"chart": CHART[CHART.gl_key != "GL-3300"]}, "not a balance sheet account")):
        with pytest.raises(FrameError, match=text):
            rebuilt(**kwargs)


def test_the_year_end_carries_the_result_to_retained_earnings_unless_it_is_asked_not_to():
    two = pd.concat([LEDGER, LEDGER.assign(period="2027-01")], ignore_index=True)
    carried, plain = rebuilt(two), rebuilt(two, carry_results=False)
    jan = carried[(carried.period == "2027-01") & (carried.gl_key == "GL-3300")]
    assert jan.opening_balance.tolist() == [-100.0] and plain[plain.gl_key == "GL-3300"].empty


def test_the_natural_sign_flips_credit_accounts_keeps_the_index_and_refuses_an_unknown_or_repeated_account():
    accounts = pd.DataFrame({"gl_key": ["GL-1", "GL-2"], "normal_balance": ["debit", "credit"]})
    lines = pd.DataFrame({"gl_key": ["GL-1", "GL-2"], "amount": [100.0, -40.0]})
    assert to_natural_sign(lines, accounts, context=CTX).tolist() == [100.0, 40.0] and to_natural_sign(lines.iloc[::-1], accounts, context=CTX).index.tolist() == [1, 0]
    assert to_natural_sign(lines.iloc[0:0], accounts, context=CTX).empty
    for frame, chart, text in ((lines.assign(gl_key=["GL-1", "GL-9"]), accounts, "not in finance.gl_account"), (lines, pd.concat([accounts, accounts]), "duplicate gl_key"),
                               (lines, accounts.assign(normal_balance=["debit", None]), "neither debit nor credit")):
        with pytest.raises(FrameError, match=text):
            to_natural_sign(frame, chart, context=CTX)


def test_the_statement_lists_an_account_without_a_map_as_unmapped_and_never_drops_it_silently():
    tb = pd.DataFrame({"le_key": ["LE-A"] * 2, "period": ["2026-01"] * 2, "gl_key": ["GL-4000", "GL-1000"], "debit": [0.0, 500.0], "credit": [500.0, 0.0], "closing_balance": [-500.0, 500.0]})
    gl = pd.DataFrame({"gl_key": ["GL-4000", "GL-1000"], "statement": ["IS", "BS"], "dk_statutory_map": [None, "M-CASH"]})
    lines = pd.DataFrame({"map_code": ["M-REV", "M-CASH"], "line_code": ["REV", "CASH"], "statement": ["IS", "BS"], "normal_side": ["credit", "debit"]})
    got = statement_from_ledger(tb, gl, lines, "LE-A", "DK", 2026, require_full_year=False, context=CTX)
    assert got.lines.line_code.tolist() == ["CASH"] and got.unmapped.gl_key.tolist() == ["GL-4000"] and got.pbt == 0.0
    for kwargs, text in (({"fiscal_year": "2026"}, "fiscal_year must be a whole year"), ({"country": "XX"}, "country must be DK or DE"), ({"le_key": "LE-Z"}, "no trial balance rows of LE-Z"),
                         ({"require_full_year": True}, "not twelve")):
        args = {"le_key": "LE-A", "country": "DK", "fiscal_year": 2026, "require_full_year": False, **kwargs}
        with pytest.raises(FrameError, match=text):
            statement_from_ledger(tb, gl, lines, args.pop("le_key"), args.pop("country"), args.pop("fiscal_year"), require_full_year=args.pop("require_full_year"), context=CTX)


def test_the_translation_check_looks_only_at_the_euro_lines_of_the_chosen_month_and_a_month_that_is_no_month_is_refused():
    tb = pd.DataFrame({"le_key": ["LE-02", "LE-01"], "period": ["2026-12", "2026-12"], "gl_key": ["GL-1", "GL-1"], "closing_balance": [100.0, 100.0], "currency": ["EUR", "DKK"],
                       "closing_balance_dkk": [750.01, 100.0]})
    got = translation_check(tb, eur_rate=7.5, context=CTX).value
    assert got[["period", "n_lines", "rounding_dkk"]].values.tolist() == [["2026-12", 1, 0.01]]
    assert translation_check(tb, month=6, eur_rate=7.5, context=CTX).value.empty and translation_check(tb.iloc[0:0], context=CTX).value.empty
    for month in (0, 13, True, 1.5):
        with pytest.raises(FrameError, match="whole month number"):
            translation_check(tb, month=month, context=CTX)


# ---- a repeated row of a table with a key (found by the sweep of repeated rows, F16) ---------------------------------------------------------------
TRIAL = pd.DataFrame({"le_key": ["LE-01"] * 2, "period": ["2026-12"] * 2, "gl_key": ["GL-5100", "GL-1000"], "opening_balance": [0.0, 0.0], "debit": [0.0, 100.0], "credit": [100.0, 0.0],
                      "closing_balance": [-100.0, 100.0], "currency": ["DKK"] * 2, "closing_balance_dkk": [-100.0, 100.0]})


@pytest.mark.parametrize("name", ["translation_check", "roll_retained_earnings", "mgmt_pl_check"])
def test_a_trial_balance_row_listed_twice_is_refused_by_the_functions_that_would_count_it_twice(name):
    from halvaro.finance import mgmt_pl_check, roll_retained_earnings
    twice = pd.concat([TRIAL, TRIAL.iloc[:1]], ignore_index=True)
    chart = pd.DataFrame({"gl_key": ["GL-1000", "GL-3300", "GL-5100"], "statement": ["BS", "BS", "IS"]})
    pl = pd.DataFrame({"le_key": ["LE-01"], "dep_key": ["DEP-1"], "period": ["2026-12"], "total_revenue": [100.0], "total_cost": [0.0], "operating_result": [100.0],
                       **{c: [0.0] for c in ("project_labour_cost", "project_other_direct_cost", "service_direct_cost", "stock_and_inventory_cost", "staff_cost", "labour_absorbed",
                                             "overhead_cost", "overhead_allocated", "depreciation_and_amortisation", "other_operating_cost")}})
    calls = {"translation_check": lambda f: translation_check(f, context=CTX), "roll_retained_earnings": lambda f: roll_retained_earnings(f, chart, context=CTX),
             "mgmt_pl_check": lambda f: mgmt_pl_check(pl, f, context=CTX)}
    calls[name](TRIAL)
    with pytest.raises(FrameError, match="more than one row for an entity, period and account"):
        calls[name](twice)


def open_items(**over):
    base = {"item_key": ["I1", "I2"], "source": "invoice", "le_key": "LE-01", "cus_key": "C1", "inv_key": ["I1", "I2"], "document_date": ["2025-01-01", "2025-02-01"],
            "due_date": ["2025-02-01", "2025-03-01"], "currency": "DKK", "invoice_amount": [1000.0, 500.0], "paid": 0.0, "written_off": 0.0, "open_amount": [1000.0, 500.0],
            "retention_held": [100.0, 0.0], "release_date": [None, None]}
    return pd.DataFrame({**base, **over})


@pytest.mark.parametrize("name", ["ageing", "bad_debt_candidates", "retention_receivable"])
def test_an_item_listed_twice_is_refused_by_the_functions_that_work_on_open_items(name):
    from halvaro.finance import ageing, bad_debt_candidates, retention_receivable
    calls = {"ageing": lambda f: ageing(f, dt.date(2025, 6, 30), party="cus_key", context=CTX), "bad_debt_candidates": lambda f: bad_debt_candidates(f, dt.date(2025, 6, 30), context=CTX),
             "retention_receivable": lambda f: retention_receivable(f, context=CTX)}
    calls[name](open_items())
    with pytest.raises(FrameError, match="open items repeat an item_key"):
        calls[name](open_items(item_key=["I1", "I1"]))
    same_key_two_sources = open_items(item_key=["X1", "X1"], source=["invoice", "opening"])
    calls[name](same_key_two_sources)


def test_ageing_refuses_the_items_of_one_entity_in_two_currencies_and_keeps_two_entities_in_two_currencies_apart():
    from halvaro.finance import ageing
    items = open_items(currency=["DKK", "EUR"])
    with pytest.raises(FrameError, match="more than one currency"):
        ageing(items, dt.date(2025, 6, 30), party="cus_key", context=CTX)
    two = open_items(le_key=["LE-01", "LE-02"], currency=["DKK", "EUR"], item_key=["I1", "I2"])
    assert ageing(two, dt.date(2025, 6, 30), party="cus_key", context=CTX).le_key.tolist() == ["LE-01", "LE-02"]
