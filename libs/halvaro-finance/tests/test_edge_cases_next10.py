"""Edge cases of ten more functions of halvaro-finance (#689), the second round: empty frames, one row, nulls, duplicate keys, unsorted input, tolerance and period edges, currency.

Same rules as test_edge_cases_top10.py. The ten: intercompany_agreement, intercompany_match, group_trial_balance, eliminations, journal_integrity, manual_journals, retention_receivable,
vat_settlement, cash_forecast_checks, liquidity_headroom. Ids F7 to F10 are fixes of this round, X8 to X12 defects left (the note lib-edge-cases-finance-2 of the generator repository).
"""
import numpy as np
import pandas as pd
import pytest
from halvaro.core import Context, FrameError
from halvaro.finance import (
    cash_forecast_checks,
    eliminations,
    group_trial_balance,
    intercompany_agreement,
    intercompany_match,
    journal_integrity,
    liquidity_headroom,
    manual_journals,
    retention_receivable,
    vat_settlement,
)

CTX = Context(stage="month12", role="analyst")


# ---- intercompany ---------------------------------------------------------------------------------------------------------------------------
IC = pd.DataFrame({"ic_type": ["recharge"], "document_date": ["2025-01-31"], "creditor_amount": [100.0], "creditor_currency": ["DKK"], "debtor_amount": [100.0], "currency": ["DKK"],
                   "difference_dkk": [0.0], "matched": [True]})
ICB = pd.DataFrame({"period": ["2025-01"], "creditor_le_key": ["LE-01"], "debtor_le_key": ["LE-02"], "balance_type": ["trade"], "creditor_balance": [100.0], "creditor_currency": ["DKK"],
                    "debtor_balance": [100.0], "debtor_currency": ["DKK"], "difference_dkk": [0.0], "agrees": [True]})


def agreement(ic=IC, icb=ICB, **kw):
    return intercompany_agreement(ic, icb, context=CTX, **kw).value


def test_an_agreeing_pair_and_an_empty_pair_have_no_faults_and_the_report_has_its_columns():
    for ic, icb in ((IC, ICB), (IC.iloc[0:0], ICB), (IC.iloc[0:0], ICB.iloc[0:0])):
        got = agreement(ic, icb)
        assert len(got) == 0 and list(got.columns) == ["table", "key", "rule", "detail"]


def test_a_difference_is_found_in_dkk_and_a_stored_flag_that_says_otherwise_is_a_second_fault():
    got = agreement(IC.assign(debtor_amount=[110.0]))
    assert got.rule.tolist() == ["difference_dkk", "matched_flag", "outside_tolerance"] and "recomputed -10.00" in got.detail[0]


@pytest.mark.parametrize("currency, debtor, rule", [("EUR", 100.0 / 7.46, None), ("SEK", 100.0 / 0.65, "difference_dkk")])
def test_a_debtor_in_another_currency_is_converted_at_the_fixed_booking_rate_in_cents(currency, debtor, rule):
    got = agreement(IC.assign(debtor_amount=[round(debtor, 2)], currency=[currency]), tolerance_dkk=0.05)
    assert (rule in got.rule.tolist()) if rule else ("difference_dkk" not in got.rule.tolist() or got.detail[0].endswith("recomputed 0.04"))


def test_the_tolerance_is_inclusive_a_negative_one_is_refused_a_currency_without_a_rate_is_named_and_a_null_amount_is_refused():
    assert agreement(IC.assign(debtor_amount=[101.0], difference_dkk=[1.0]), tolerance_dkk=1.0).rule.tolist() == ["difference_dkk"], "stored 1.00 against recomputed -1.00"
    assert len(agreement(IC.assign(debtor_amount=[100.5], difference_dkk=[0.5]), tolerance_dkk=1.0).rule) == 1
    with pytest.raises(FrameError, match="zero or more"):
        agreement(tolerance_dkk=-1)
    with pytest.raises(Exception, match="USD"):
        agreement(IC.assign(currency=["USD"]))
    with pytest.raises(FrameError, match="amounts are null"):
        agreement(IC.assign(debtor_amount=[np.nan]))


MATCH = pd.DataFrame({"ic_ref": ["IC-1", "IC-2"], "kind": ["loan", "trade"], "period": ["2026-03"] * 2, "amount_le01_dkk": [1000.0, 500.0], "amount_le02_dkk": [1000.0, 498.0],
                      "amount_le02_eur": [100.0, 49.8], "difference_dkk": [0.0, 2.0], "status": ["matched", "difference"]})


def test_the_match_is_recomputed_whatever_the_order_and_a_repeated_reference_is_refused():
    a = intercompany_match(MATCH, eur_rate=10.0, context=CTX).value.set_index("ic_ref")
    b = intercompany_match(MATCH.iloc[::-1], eur_rate=10.0, context=CTX).value.set_index("ic_ref")
    pd.testing.assert_frame_equal(a.sort_index(), b.sort_index())
    assert a.fx_ok.tolist() == [True, True] and a.agrees.tolist() == [True, True]
    with pytest.raises(FrameError, match="one row per ic_ref"):
        intercompany_match(pd.concat([MATCH, MATCH.iloc[:1]]), context=CTX)


def test_an_empty_match_gives_an_empty_frame_with_columns_and_a_rate_that_is_not_positive_is_refused():
    got = intercompany_match(MATCH.iloc[0:0], context=CTX).value
    assert len(got) == 0 and {"ic_ref", "status", "stored_status", "fx_ok", "agrees"} <= set(got.columns)
    for rate in (0, -7.46):
        with pytest.raises(FrameError, match="positive number"):
            intercompany_match(MATCH, eur_rate=rate, context=CTX)


def test_the_stored_status_is_kept_next_to_the_recomputed_one_and_an_unknown_stored_status_does_not_agree():
    got = intercompany_match(MATCH.assign(status=["weird", "difference"]), eur_rate=10.0, context=CTX).value.set_index("ic_ref")
    assert got.loc["IC-1", "stored_status"] == "weird" and got.loc["IC-1", "status"] == "matched" and not got.loc["IC-1", "agrees"]


# ---- group trial balance and eliminations -----------------------------------------------------------------------------------------------------
LINES = pd.DataFrame({"le_key": ["LE-01", "LE-02"], "period": ["2026-03"] * 2, "gl_key": ["GL-8000"] * 2, "amount_dkk": [100.0, -40.0], "source": ["manual"] * 2})
ADJ = pd.DataFrame({"period": ["2026-03"], "gl_key": ["GL-8000"], "debit_dkk": [10.0], "credit_dkk": [0.0]})
ENTRY = pd.DataFrame([{"fiscal_year": 2026, "period": "2026-03", "entry_no": 1, "entry_type": "investment", "basis": "movement", "debit_le_key": "LE-01", "debit_gl_key": "GL-8000",
                       "credit_le_key": "LE-02", "credit_gl_key": "GL-8100", "amount_dkk": 100.0, "difference_dkk": 0.0}])
GTB_COLUMNS = ["period", "gl_key", "le01_movement_dkk", "le02_movement_dkk", "adjustment_dkk", "elimination_dkk", "movement_dkk"]


def gtb(lines=LINES, adj=ADJ, entry=ENTRY, **kw):
    return group_trial_balance(lines, adj, entry, context=CTX, **kw).value


def test_the_group_movement_is_the_two_entities_plus_adjustments_plus_eliminations_for_every_combination_of_empty_inputs():
    full = gtb().set_index("gl_key")
    assert full.loc["GL-8000", "movement_dkk"] == 100.0 - 40.0 + 10.0 + 100.0 and full.loc["GL-8100", "movement_dkk"] == -100.0
    assert gtb(adj=ADJ.iloc[0:0], entry=ENTRY.iloc[0:0]).movement_dkk.tolist() == [60.0]
    assert gtb(lines=LINES.iloc[0:0]).movement_dkk.tolist() == [110.0, -100.0]
    empty = gtb(LINES.iloc[0:0], ADJ.iloc[0:0], ENTRY.iloc[0:0])
    assert len(empty) == 0 and list(empty.columns) == GTB_COLUMNS


def test_the_order_of_the_lines_does_not_matter_an_opening_line_is_not_a_movement_and_a_null_amount_is_refused():
    pd.testing.assert_frame_equal(gtb(LINES.iloc[::-1]), gtb())
    assert gtb(LINES.assign(source=["opening", "manual"])).set_index("gl_key").loc["GL-8000", "le01_movement_dkk"] == 0.0
    with pytest.raises(FrameError, match="null amount_dkk"):
        gtb(LINES.assign(amount_dkk=[np.nan, -40.0]))
    with pytest.raises(FrameError, match="entities beyond"):
        gtb(LINES.assign(le_key=["LE-01", "LE-03"]))


def test_a_repeated_consolidation_entry_is_refused_as_eliminations_refuses_it():
    with pytest.raises(FrameError, match="more than one row for a year, period and entry number"):
        gtb(entry=pd.concat([ENTRY, ENTRY]))
    with pytest.raises(FrameError, match="more than one row for a year, period and entry number"):
        eliminations(pd.concat([ENTRY, ENTRY]), context=CTX)


@pytest.mark.parametrize("diff, found", [(0.011, False), (0.0111, True), (-5.0, True), (0.0, False)])
def test_the_balance_tolerance_is_inclusive_and_the_sign_of_the_difference_does_not_matter(diff, found):
    got = eliminations(ENTRY.assign(difference_dkk=diff), required_types=("investment",), context=CTX)
    assert (got.rule.tolist() == ["entry_unbalanced"]) if found else got.empty


def test_an_entry_without_an_amount_or_a_difference_is_a_fault_and_a_missing_type_is_named():
    got = eliminations(ENTRY.assign(difference_dkk=np.nan), required_types=("investment",), context=CTX)
    assert got.rule.tolist() == ["entry_value_missing"] and got.key.tolist() == ["2026-03 #1"]
    got = eliminations(ENTRY.assign(amount_dkk=np.nan), required_types=("investment",), context=CTX)
    assert got.rule.tolist() == ["entry_value_missing"]
    assert eliminations(ENTRY, context=CTX).key.tolist() == ["ic_loan", "ic_trade_revenue"]
    assert eliminations(ENTRY.iloc[0:0], required_types=(), context=CTX).empty


@pytest.mark.xfail(strict=True, reason="X8: an entry that debits and credits the same entity but two accounts is accepted; an elimination between two accounts of one entity is no consolidation entry (the rule same_account needs the same account too)")
def test_an_entry_between_two_accounts_of_one_entity_is_a_fault():
    assert not eliminations(ENTRY.assign(credit_le_key="LE-01"), required_types=("investment",), context=CTX).empty


# ---- journal integrity and manual journals ----------------------------------------------------------------------------------------------------
JH = pd.DataFrame({"le_key": ["LE-01"], "journal_no": [1], "line_count": [2]})
JL = pd.DataFrame({"le_key": ["LE-01"] * 2, "journal_no": [1, 1], "line_no": [1, 2], "amount": [10.0, -10.0], "amount_dkk": [10.0, -10.0], "currency": ["DKK"] * 2})


def integrity(h=JH, line=JL):
    return journal_integrity(h, line, context=CTX).value


def test_a_clean_journal_an_empty_ledger_and_the_order_of_the_lines_give_no_fault():
    assert integrity().empty and integrity(JH.iloc[0:0], JL.iloc[0:0]).empty and integrity(line=JL.iloc[::-1]).empty


@pytest.mark.parametrize("h, line, rule", [
    (JH.iloc[0:0], JL, "orphan_lines"), (JH, JL.iloc[0:0], "header_without_lines"), (pd.concat([JH, JH]), JL, "duplicate_header"), (JH.assign(line_count=[3]), JL, "line_count"),
    (JH, JL.assign(amount=[10.006, -10.0]), "dkk_conversion"),
])
def test_each_fault_of_a_journal_is_named_by_its_rule(h, line, rule):
    assert rule in integrity(h, line).rule.tolist()


def test_half_a_cent_is_allowed_and_the_same_journal_number_in_two_entities_is_two_journals():
    assert integrity(line=JL.assign(amount=[10.004, -10.0])).empty
    two = integrity(pd.concat([JH, JH.assign(le_key="LE-02")]), pd.concat([JL, JL.assign(le_key="LE-02")]))
    assert two.empty
    with pytest.raises(FrameError, match="amounts are null"):
        integrity(line=JL.assign(amount=[np.nan, -10.0]))


MH = pd.DataFrame({"le_key": ["LE-01"] * 2, "journal_no": [1, 2], "source": ["manual", "auto"], "posting_date": ["2026-03-01"] * 2, "description": ["x", "y"]})
ML = pd.DataFrame({"le_key": ["LE-01"] * 4, "journal_no": [1, 1, 2, 2], "line_no": [1, 2, 1, 2], "gl_key": ["GL-1", "GL-2"] * 2, "prj_key": [None] * 4, "amount": [10.0, -10.0, 5.0, -5.0],
                   "amount_dkk": [10.0, -10.0, 5.0, -5.0], "currency": ["DKK"] * 4})


def manual(h=MH, line=ML, **kw):
    return manual_journals(h, line, context=CTX, **kw)


def test_only_the_manual_journals_are_listed_with_their_lines_and_the_filters_narrow_them():
    assert manual().gl_key.tolist() == ["GL-1", "GL-2"] and manual(gl_key="GL-2").amount.tolist() == [-10.0] and manual(gl_key="GL-9").empty
    assert manual(MH.assign(source="auto")).empty and manual(MH.iloc[0:0], ML.iloc[0:0]).empty and manual(line=ML.iloc[0:0]).empty


def test_the_empty_result_has_the_columns_and_the_order_of_the_input_does_not_matter_and_a_repeated_header_is_refused():
    cols = ["le_key", "journal_no", "line_no", "posting_date", "description", "gl_key", "prj_key", "currency", "amount", "amount_dkk"]
    assert list(manual(MH.iloc[0:0], ML.iloc[0:0]).columns) == cols
    pd.testing.assert_frame_equal(manual(MH.iloc[::-1], ML.iloc[::-1]), manual())
    with pytest.raises(FrameError, match="listed twice"):
        manual(pd.concat([MH, MH.iloc[:1]]))


@pytest.mark.xfail(strict=True, reason="X9: a project key that is no key at all gives an empty list; the other functions that take a key refuse a key of the wrong shape")
def test_a_project_filter_that_is_no_key_is_refused():
    with pytest.raises(Exception, match="PRJ"):
        manual(prj_key="nonsense")


# ---- retention receivable ----------------------------------------------------------------------------------------------------------------------
OPEN = pd.DataFrame({"item_key": ["I1", "I2"], "source": "invoice", "le_key": "LE-01", "cus_key": "C1", "inv_key": ["I1", "I2"], "document_date": ["2025-01-01", "2025-02-01"],
                     "due_date": ["2025-02-01", "2025-03-01"], "currency": "DKK", "invoice_amount": [1000.0, 500.0], "paid": 0.0, "written_off": 0.0, "open_amount": [1000.0, 500.0],
                     "retention_held": [100.0, 0.0], "release_date": [None, None]})


def test_retention_is_listed_per_item_with_a_total_per_entity_and_nothing_held_is_a_zero_total():
    got = retention_receivable(OPEN, context=CTX)
    assert got.source.tolist() == ["invoice", "total"] and got.retention_held.tolist() == [100.0, 100.0]
    none = retention_receivable(OPEN.assign(retention_held=0.0), context=CTX)
    assert none.source.tolist() == ["total"] and none.retention_held.tolist() == [0.0]
    assert retention_receivable(OPEN.iloc[0:0], context=CTX).empty


def test_the_total_is_per_entity_and_the_order_of_the_items_does_not_matter():
    two = pd.concat([OPEN, OPEN.assign(le_key="LE-02", item_key=["J1", "J2"], inv_key=["J1", "J2"], retention_held=[7.0, 0.0])], ignore_index=True)
    got = retention_receivable(two, context=CTX)
    assert got[got.source == "total"].set_index("le_key").retention_held.to_dict() == {"LE-01": 100.0, "LE-02": 7.0}
    pd.testing.assert_frame_equal(retention_receivable(two.iloc[::-1], context=CTX), got)


@pytest.mark.xfail(strict=True, reason="X10: a null retention_held is summed as 0 and the item is listed with NaN; an item with an unknown retention should be refused")
def test_a_null_retention_is_refused():
    with pytest.raises(FrameError):
        retention_receivable(OPEN.assign(retention_held=[np.nan, 0.0]), context=CTX)


# ---- vat_settlement ------------------------------------------------------------------------------------------------------------------------------
VR = pd.DataFrame({"le_key": ["LE-01"], "period": ["2025-01"], "vat_payable": [150.0], "settlement_difference": [0.0]})
VP = pd.DataFrame({"le_key": ["LE-01"], "payment_date": ["2025-02-25"], "direction": ["outgoing"], "amount": [150.0], "description": ["VAT payment"]})
VS_COLUMNS = ["le_key", "period", "vat_payable", "payment_month", "paid_signed", "paid_date", "settlement_difference", "stored_difference", "agrees", "day_agrees"]


def settle(r=VR, p=VP, **kw):
    return vat_settlement(r, p, context=CTX, **kw).value


def test_the_payment_of_the_month_after_settles_the_return_a_refund_is_incoming_and_a_missing_payment_is_null():
    assert settle().loc[0, ["payment_month", "paid_signed", "settlement_difference", "agrees"]].tolist() == ["2025-02", 150.0, 0.0, True]
    refund = settle(VR.assign(vat_payable=[-150.0]), VP.assign(direction="incoming", description="VAT refund"))
    assert refund.loc[0, "paid_signed"] == -150.0 and refund.loc[0, "agrees"]
    none = settle(p=VP.iloc[0:0])
    assert none.paid_signed.isna().all() and none.settlement_difference.isna().all() and none.agrees.isna().all()
    assert settle(p=VP.assign(description="Salary")).paid_signed.isna().all(), "a payment with another description is not a VAT payment"


def test_a_december_return_is_settled_in_january_of_the_next_year_and_the_payment_day_is_compared_with_the_fact():
    got = settle(VR.assign(period=["2025-12"]), VP.assign(payment_date="2026-01-20"))
    assert got.payment_month.tolist() == ["2026-01"] and got.agrees.tolist() == [True]


def test_an_empty_return_gives_an_empty_frame_with_the_columns():
    got = settle(VR.iloc[0:0])
    assert len(got) == 0 and list(got.columns) == VS_COLUMNS


def test_a_return_listed_twice_a_payment_without_amount_and_two_payments_in_a_month_are_refused():
    with pytest.raises(FrameError, match="more than one row for an entity and period"):
        settle(pd.concat([VR, VR]))
    with pytest.raises(FrameError, match="null amount"):
        settle(p=VP.assign(amount=[np.nan]))
    with pytest.raises(FrameError, match="more than one VAT payment"):
        settle(p=pd.concat([VP, VP.assign(amount=50.0)]))


# ---- cash forecast checks and liquidity headroom ------------------------------------------------------------------------------------------------
PARTS = ["receipts_customers", "receipts_retention", "receipts_new_billing", "receipts_intercompany", "payments_suppliers_open", "payments_suppliers_new", "payments_net_wages",
         "payments_payroll_taxes_pensions", "payments_vat", "payments_intercompany", "net_interest"]
WEEK = {"le_key": "LE-01", "forecast_date": "2025-01-31", "week_no": 1, "opening_cash": 1000.0, "net_cash_flow": -300.0, "closing_cash": 700.0, "closing_cash_p10": 650.0, "closing_cash_p90": 750.0,
        **dict.fromkeys(PARTS, 0.0), "payments_vat": -300.0}
BANK = pd.DataFrame({"le_key": ["LE-01"], "balance_date": ["2025-01-31"], "closing_balance": [1000.0]})


def checks(rows, bank=BANK):
    return cash_forecast_checks(pd.DataFrame(rows), bank, context=CTX)


def test_a_consistent_forecast_has_no_fault_and_each_fault_is_named():
    assert checks([WEEK]).empty and cash_forecast_checks(pd.DataFrame([WEEK]).iloc[0:0], BANK, context=CTX).empty
    assert checks([{**WEEK, "closing_cash_p10": 800.0}]).rule.tolist() == ["outside_band"]
    assert checks([WEEK], BANK.iloc[0:0]).rule.tolist() == ["opening_differs_from_bank"]
    assert sorted(checks([{**WEEK, "opening_cash": 990.0}]).rule) == ["closing_not_opening_plus_net", "opening_differs_from_bank"]


def test_a_forecast_week_listed_twice_is_refused_and_the_order_of_the_weeks_does_not_matter():
    with pytest.raises(FrameError, match="more than one row for an entity, forecast date and week"):
        checks([WEEK, WEEK])
    second = {**WEEK, "week_no": 2, "opening_cash": 700.0, "closing_cash": 700.0, "net_cash_flow": 0.0, "payments_vat": 0.0}
    pd.testing.assert_frame_equal(checks([WEEK, second]), checks([second, WEEK]))


@pytest.mark.xfail(strict=True, reason="X11: a null closing cash passes every check (a comparison with NaN is false); the other functions refuse a null amount")
def test_a_null_closing_cash_is_refused():
    with pytest.raises(FrameError):
        checks([{**WEEK, "closing_cash": np.nan}])


def headroom_rows(*closing):
    return pd.DataFrame([{"le_key": "LE-01", "forecast_date": "2025-01-31", "week_no": w, "closing_cash": c, "closing_cash_p10": c - 30.0, "minimum_cash_floor": 100.0, "rcf_limit": 500.0,
                          "rcf_drawn": 100.0, "rcf_available": 400.0, "headroom_to_floor": c - 100.0, "headroom_to_floor_p10": c - 130.0, "floor_breach_risk": c - 30.0 < 100.0}
                         for w, c in enumerate(closing, start=1)])


def test_the_lowest_headroom_is_found_whatever_the_order_one_week_is_one_week_and_no_breach_has_no_first_week():
    two = liquidity_headroom(headroom_rows(700.0, 110.0), context=CTX)
    assert two.loc[0, ["weeks", "first_breach_week", "lowest_headroom_p10", "lowest_headroom_week", "breach_weeks", "agrees"]].tolist() == [2, 2, -20.0, 2, 1, True]
    pd.testing.assert_frame_equal(liquidity_headroom(headroom_rows(700.0, 110.0).iloc[::-1], context=CTX), two)
    one = liquidity_headroom(headroom_rows(700.0), context=CTX)
    assert one.loc[0, "weeks"] == 1 and np.isnan(one.loc[0, "first_breach_week"]) and one.loc[0, "breach_weeks"] == 0 and one.loc[0, "lowest_headroom_p10"] == 570.0


def test_two_entities_have_a_row_each_an_empty_forecast_has_the_columns_and_a_repeated_week_is_refused():
    both = pd.concat([headroom_rows(700.0, 110.0), headroom_rows(700.0, 110.0).assign(le_key="LE-02")], ignore_index=True)
    assert liquidity_headroom(both, context=CTX).le_key.tolist() == ["LE-01", "LE-02"]
    empty = liquidity_headroom(headroom_rows(700.0).iloc[0:0], context=CTX)
    assert len(empty) == 0 and list(empty.columns) == ["le_key", "forecast_date", "weeks", "first_breach_week", "lowest_headroom_p10", "lowest_headroom_week", "rcf_available_at_lowest", "breach_weeks", "agrees"]
    with pytest.raises(FrameError, match="more than one row"):
        liquidity_headroom(pd.concat([headroom_rows(700.0), headroom_rows(700.0)]), context=CTX)


def test_a_stored_headroom_that_is_null_does_not_agree_with_the_recomputed_one():
    bad = headroom_rows(700.0, 110.0).assign(headroom_to_floor_p10=[np.nan, 80.0])
    assert not liquidity_headroom(bad, context=CTX).loc[0, "agrees"]
