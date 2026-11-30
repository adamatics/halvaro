"""Edge cases of ten much used functions of halvaro-finance (#689): empty frames, one row, nulls, duplicate keys, unsorted input, period and date boundaries, currency and entity filters.

Each case is a hand made frame. A test that passes states a behaviour that is sound and now fixed in place; a test marked xfail (strict) states what the function should do and does not yet: the id
(X1, X2, ...) is the one of the note lib-edge-cases-finance of the generator repository, and the test starts to fail the day the defect is fixed, so the mark must then be removed.
The ten: ageing, open_items_ar, open_items_ap, percent_complete, revenue_recognised, loss_provision, contract_position, vat_return_from_ledger, bank_reconciliation, committed_cost.
"""
import datetime as dt

import numpy as np
import pandas as pd
import pytest
from halvaro.core import Context, FrameError

from halvaro.finance import (
    ageing,
    bank_reconciliation,
    committed_cost,
    contract_position,
    loss_provision,
    open_items_ap,
    open_items_ar,
    percent_complete,
    revenue_recognised,
    vat_return_from_ledger,
)

CTX = Context(stage="month12", role="analyst")
GL = pd.DataFrame({"gl_key": ["GL-1100", "GL-1190", "GL-2100"], "control_type": ["ar", "retention", "ap"]})
ALLOC = pd.DataFrame(columns=["le_key", "bank_account", "payment_no", "allocation_kind", "document_type", "booked_amount", "inv_key", "sinv_key", "opening_item_ref"])
PAY = pd.DataFrame(columns=["le_key", "bank_account", "payment_no", "payment_date"])
OB = pd.DataFrame({"le_key": ["LE-01"], "gl_key": ["GL-1100"], "item_ref": ["O1"], "document_date": ["2024-12-01"], "due_date": [None], "amount": [0.0], "currency": ["DKK"], "cus_key": [None], "sup_key": [None]})
AS_OF = dt.date(2025, 3, 31)
NAIVE = dt.datetime(2025, 3, 31, 23, 59)  # noqa: DTZ001 (a naive datetime is what the function must accept)


def invoices(**over):
    base = {"inv_key": ["I1", "I2"], "le_key": "LE-01", "cus_key": "CUS-1", "invoice_type": "invoice", "invoice_date": ["2025-01-10", "2025-03-31"], "due_date": ["2025-02-10", "2025-04-30"],
            "gross_amount_le": [1000.0, 500.0], "retention_amount_le": [100.0, 0.0], "retention_release_date": None, "written_off_date": None, "counterpart_le_key": None}
    return pd.DataFrame({**base, **over})


def supplier_invoices(**over):
    base = {"sinv_key": ["S1", "S2"], "le_key": "LE-01", "sup_key": "SUP-1", "invoice_type": "invoice", "invoice_date": ["2025-01-10", "2025-03-31"], "due_date": ["2025-02-10", "2025-04-30"],
            "payable_amount_le": [700.0, 300.0]}
    return pd.DataFrame({**base, **over})


def ar(frame=None, as_of=AS_OF, ob=OB):
    return open_items_ar(invoices() if frame is None else frame, ALLOC, PAY, ob, GL, as_of, context=CTX)


# ---- open_items_ar and open_items_ap --------------------------------------------------------------------------------------------------------------
def test_an_invoice_dated_on_the_as_of_day_is_open_that_day_and_not_the_day_before():
    assert ar(as_of=dt.date(2025, 3, 31)).query("source == 'invoice'").item_key.tolist() == ["I1", "I2"]
    assert ar(as_of=dt.date(2025, 3, 30)).query("source == 'invoice'").item_key.tolist() == ["I1"]


@pytest.mark.parametrize("as_of", ["2025-03-31", NAIVE, pd.Timestamp("2025-03-31")])
def test_the_as_of_date_may_be_a_text_a_datetime_or_a_timestamp_and_gives_the_same_items(as_of):
    pd.testing.assert_frame_equal(ar(as_of=as_of), ar())


def test_an_as_of_of_none_is_refused_and_a_date_before_every_invoice_leaves_the_opening_items_only():
    with pytest.raises(Exception, match="as_of None is not a date"):
        ar(as_of=None)
    assert ar(as_of=dt.date(2024, 1, 1)).source.tolist() == ["opening"]


def test_an_empty_invoice_frame_gives_the_opening_items_and_an_empty_opening_frame_is_refused_by_name():
    assert ar(invoices().iloc[0:0]).source.tolist() == ["opening"]
    with pytest.raises(FrameError, match="finance.opening_balance_item is empty"):
        ar(ob=OB.iloc[0:0])


def test_the_order_of_the_input_rows_does_not_change_the_result_and_the_result_is_sorted():
    pd.testing.assert_frame_equal(ar(invoices().iloc[::-1]), ar())
    assert ar().item_key.tolist() == sorted(ar().item_key.tolist())


def test_a_repeated_invoice_key_is_refused_and_named_for_receivables_and_for_payables():
    with pytest.raises(FrameError, match=r"finance.customer_invoice repeats inv_key 'I1'.*one row per key"):
        ar(invoices(inv_key=["I1", "I1"]))
    with pytest.raises(FrameError, match=r"finance.supplier_invoice repeats sinv_key 'S1'"):
        open_items_ap(supplier_invoices(sinv_key=["S1", "S1"]), ALLOC, PAY, OB, GL, AS_OF, context=CTX)


def test_a_null_amount_is_refused_and_a_null_customer_is_kept():
    with pytest.raises(FrameError, match="amounts are null"):
        ar(invoices(gross_amount_le=[np.nan, 500.0]))
    assert ar(invoices(cus_key=[None, "CUS-2"])).query("source == 'invoice'").cus_key.tolist() == [None, "CUS-2"]


def test_an_intercompany_invoice_is_not_a_receivable():
    assert ar(invoices(counterpart_le_key=["LE-02", None])).query("source == 'invoice'").item_key.tolist() == ["I2"]


def test_the_entity_filter_commutes_with_the_function():
    two = invoices(le_key=["LE-01", "LE-02"])
    ob = pd.concat([OB, OB.assign(le_key="LE-02", item_ref="O2", currency="EUR")], ignore_index=True)
    both = ar(two, ob=ob)
    only = ar(two[two.le_key == "LE-02"], ob=ob[ob.le_key == "LE-02"])
    pd.testing.assert_frame_equal(both[both.le_key == "LE-02"].reset_index(drop=True), only)
    assert set(both.groupby("le_key").currency.first()) == {"DKK", "EUR"}


@pytest.mark.xfail(strict=True, reason="X3: an entity that has invoices and no opening item gets currency NaN without a word; the docstring says the currency comes from the opening items")
def test_an_entity_without_an_opening_item_is_refused_instead_of_getting_a_missing_currency():
    with pytest.raises(FrameError):
        ar(invoices(le_key=["LE-01", "LE-02"]))


def test_the_open_amount_of_a_payable_is_the_payable_amount_less_the_payments_up_to_the_day():
    alloc = pd.DataFrame({"le_key": ["LE-01"], "bank_account": ["BA"], "payment_no": [1], "allocation_kind": ["sinv"], "document_type": ["invoice"], "booked_amount": [200.0], "inv_key": [None],
                          "sinv_key": ["S1"], "opening_item_ref": [None]})
    pay = pd.DataFrame({"le_key": ["LE-01"], "bank_account": ["BA"], "payment_no": [1], "payment_date": ["2025-03-31"]})
    got = open_items_ap(supplier_invoices(), alloc, pay, OB, GL, dt.date(2025, 3, 31), context=CTX).set_index("item_key")
    assert got.loc["S1", "open_amount"] == 500.0 and got.loc["S2", "open_amount"] == 300.0, "a payment on the as of day counts"
    before = open_items_ap(supplier_invoices(), alloc, pay, OB, GL, dt.date(2025, 3, 30), context=CTX).set_index("item_key")
    assert before.loc["S1", "open_amount"] == 700.0, "a payment the day after does not"


# ---- ageing ---------------------------------------------------------------------------------------------------------------------------------------
def items(as_of=AS_OF):
    return ar(as_of=as_of)


@pytest.mark.parametrize("as_of, bucket", [("2025-04-30", "not_due"), ("2025-05-01", "1-30"), ("2025-05-30", "1-30"), ("2025-05-31", "31-60"), ("2025-06-29", "31-60"), ("2025-06-30", "61-90"),
                                           ("2025-07-29", "61-90"), ("2025-07-30", "over_90")])
def test_the_bucket_changes_on_the_day_after_the_day_that_ends_it(as_of, bucket):
    one = items().query("item_key == 'I2'")
    assert ageing(one, as_of, party="cus_key", context=CTX).bucket.tolist() == [bucket]


def test_an_item_without_due_date_has_its_own_bucket_and_an_empty_frame_gives_an_empty_frame_with_columns():
    got = ageing(items().assign(due_date=None), AS_OF, party="cus_key", context=CTX)
    assert got.bucket.unique().tolist() == ["no_due_date"] and got.n_items.sum() == 2
    empty = ageing(items().iloc[0:0], AS_OF, party="cus_key", context=CTX)
    assert len(empty) == 0 and list(empty.columns) == ["le_key", "cus_key", "bucket", "n_items", "amount"]


def test_ageing_keeps_the_amount_of_the_items_less_retention_and_a_null_party_is_a_group_of_its_own():
    got = ageing(items(), AS_OF, party="cus_key", context=CTX)
    it = items().query("source == 'invoice'")
    assert got.amount.sum() == pytest.approx((it.open_amount - it.retention_held).sum())
    nul = ageing(items().assign(cus_key=None), AS_OF, party="cus_key", context=CTX)
    assert nul.cus_key.isna().all() and nul.amount.sum() == pytest.approx(got.amount.sum())


def test_ageing_is_the_same_for_shuffled_items_and_a_party_that_is_not_a_column_is_named():
    pd.testing.assert_frame_equal(ageing(items().iloc[::-1], AS_OF, party="cus_key", context=CTX), ageing(items(), AS_OF, party="cus_key", context=CTX))
    with pytest.raises(FrameError, match="zzz"):
        ageing(items(), AS_OF, party="zzz", context=CTX)


@pytest.mark.xfail(strict=True, reason="X4: a null open_amount is summed as 0 and the item is counted; a null amount of an item should be refused as the null amounts of the ledger functions are")
def test_a_null_open_amount_is_refused():
    with pytest.raises(FrameError):
        ageing(items().assign(open_amount=np.nan), AS_OF, party="cus_key", context=CTX)


# ---- percent_complete, revenue_recognised, loss_provision, contract_position ----------------------------------------------------------------------
def project_rows(**over):
    base = {"prj_key": ["P1", "P2"], "period": "2026-03", "actual_cost": [400.0, 780.0], "eac": [800.0, 800.0], "contract_value": [1000.0, 1000.0], "billed": [0.0, 0.0]}
    return pd.DataFrame({**base, **over})


@pytest.mark.parametrize("fn", [percent_complete, revenue_recognised, loss_provision])
def test_an_empty_frame_gives_an_empty_series_and_one_row_gives_one_value(fn):
    assert len(fn(project_rows().iloc[0:0], {}, cap=0.95, context=CTX)) == 0
    one = fn(project_rows().iloc[:1], {}, cap=0.95, context=CTX)
    assert len(one) == 1 and one.index.tolist() == [0]


def test_the_values_follow_the_rows_not_their_order_and_the_index_is_kept():
    f = project_rows()
    forward, backward = percent_complete(f, {}, cap=0.95, context=CTX), percent_complete(f.iloc[::-1], {}, cap=0.95, context=CTX)
    assert backward.index.tolist() == [1, 0] and backward.sort_index().tolist() == forward.tolist()


@pytest.mark.parametrize("end, done", [("2026-03-31", True), ("2026-03-01", True), ("2026-04-01", False), ("2026-02-28", True)])
def test_a_project_that_ended_in_the_period_or_before_is_done_and_one_that_ends_the_day_after_is_running(end, done):
    got = percent_complete(project_rows().iloc[:1], {"P1": end}, cap=0.95, context=CTX).iloc[0]
    assert got == (100.0 if done else 50.0)


def test_a_done_project_needs_no_eac_a_running_one_does_and_a_period_that_is_not_text_is_refused():
    f = project_rows(eac=[np.nan, 800.0])
    assert percent_complete(f, {"P1": "2026-03-31"}, cap=0.95, context=CTX).tolist() == [100.0, 97.5 if False else 95.0]
    with pytest.raises(FrameError, match="EAC of zero or null"):
        percent_complete(f, {}, cap=0.95, context=CTX)
    with pytest.raises(FrameError, match="period must be text"):
        percent_complete(project_rows(period=[202603, 202603]), {}, cap=0.95, context=CTX)


@pytest.mark.parametrize("cap", [0, -0.1, 1.01, True, "0.9", None])
def test_a_cap_outside_zero_to_one_or_not_a_number_is_refused(cap):
    with pytest.raises(FrameError, match="cap must be a number"):
        percent_complete(project_rows(), {}, cap=cap, context=CTX)


def test_the_cap_limits_a_running_project_and_one_means_no_limit_below_the_estimate():
    f = project_rows(actual_cost=[900.0, 780.0])
    assert percent_complete(f, {}, cap=0.95, context=CTX).tolist() == [95.0, 95.0]
    assert percent_complete(f, {}, cap=1, context=CTX).tolist() == [100.0, 97.5]


def test_revenue_loss_and_position_follow_from_the_fraction_computed_another_way():
    rng = np.random.default_rng(7)
    n = 200
    eac = rng.uniform(100, 2000, n).round(2)
    f = pd.DataFrame({"prj_key": [f"P{i}" for i in range(n)], "period": "2026-03", "actual_cost": (eac * rng.uniform(0, 1.4, n)).round(2), "eac": eac,
                      "contract_value": (eac * rng.uniform(0.7, 1.3, n)).round(2), "billed": (eac * rng.uniform(0, 1.2, n)).round(2)})
    ended = {f"P{i}": "2026-03-15" for i in range(0, n, 7)}
    frac = np.where(f.prj_key.isin(ended), 1.0, np.minimum(f.actual_cost / f.eac, 0.9))
    pc, rev, loss = (fn(f, ended, cap=0.9, context=CTX) for fn in (percent_complete, revenue_recognised, loss_provision))
    assert pc.tolist() == pytest.approx((frac * 100).round(2).tolist(), abs=0.006)
    assert rev.tolist() == pytest.approx((f.contract_value * frac).tolist(), abs=0.006)
    assert (pc.between(0, 100)).all() and (rev <= f.contract_value + 0.006).all() and (loss >= 0).all()
    assert (loss[f.prj_key.isin(ended)] == 0).all(), "a done project has no provision"
    cp = contract_position(f, ended, cap=0.9, context=CTX)
    assert cp.contract_position.tolist() == pytest.approx((rev - f.billed).tolist(), abs=0.006)
    assert (cp.wip - cp.contract_liability).tolist() == pytest.approx(cp.contract_position.tolist(), abs=0.006) and (cp.wip >= 0).all() and (cp.contract_liability >= 0).all()


def test_a_contract_position_of_zero_is_zero_and_never_minus_zero():
    cp = contract_position(project_rows(billed=[400.0, 0.0], actual_cost=[400.0, 780.0], eac=[800.0, 800.0], contract_value=[800.0, 1000.0]), {}, cap=0.95, context=CTX)
    zero = cp[cp.contract_position == 0]
    assert len(zero) == 1 and not np.signbit(zero[["contract_position", "wip", "contract_liability"]].to_numpy(dtype=float)).any()


def test_contract_position_of_an_empty_frame_has_its_columns():
    cp = contract_position(project_rows().iloc[0:0], {}, cap=0.95, context=CTX)
    assert list(cp.columns) == ["prj_key", "period", "revenue_recognised", "billed", "contract_position", "wip", "contract_liability"] and len(cp) == 0


def test_a_loss_is_provided_in_proportion_to_what_is_left_and_not_at_all_for_a_profit():
    f = project_rows(eac=[1200.0, 800.0], actual_cost=[600.0, 400.0])
    assert loss_provision(f, {}, cap=0.95, context=CTX).tolist() == [100.0, 0.0]


@pytest.mark.xfail(strict=True, reason="X1: a negative actual cost gives a negative percent of completion; the docstring says the result is from 0 to 100")
def test_the_percent_of_completion_is_never_negative():
    assert (percent_complete(project_rows(actual_cost=[-50.0, 780.0]), {}, cap=0.95, context=CTX) >= 0).all()


@pytest.mark.xfail(strict=True, reason="X2: a null actual cost of a running project gives NaN without a word, and revenue and the position follow as NaN; a null EAC is refused")
def test_a_null_actual_cost_of_a_running_project_is_refused():
    with pytest.raises(FrameError):
        percent_complete(project_rows(actual_cost=[np.nan, 780.0]), {}, cap=0.95, context=CTX)


# ---- vat_return_from_ledger -----------------------------------------------------------------------------------------------------------------------
LINE = ["le_key", "gl_key", "period", "amount", "vat_code", "vat_base", "currency"]


def vat(rows):
    return vat_return_from_ledger(pd.DataFrame(rows, columns=LINE), context=CTX)


def test_an_empty_ledger_gives_an_empty_return_with_the_documented_columns():
    got = vat([])
    assert len(got.value) == 0 and got.value.columns.tolist()[:4] == ["le_key", "period", "currency", "output_vat_domestic"] and "vat_payable" in got.value.columns


def test_a_vat_code_that_is_in_no_box_of_its_account_is_named_in_the_warnings_and_a_null_code_is_not():
    clean = vat([("LE-01", "GL-4710", "2025-01", -250.0, "DK25", 1000.0, "DKK"), ("LE-01", "GL-4710", "2025-01", 5.0, None, None, "DKK")])
    assert len(clean.warnings) == 1, "the placeholder note only"
    lost = vat([("LE-01", "GL-4710", "2025-01", -250.0, "DK25", 1000.0, "DKK"), ("LE-01", "GL-4710", "2025-01", -10.0, "XX9", 40.0, "DKK"), ("LE-02", "GL-2510", "2025-01", 3.0, "RC-EU", 12.0, "EUR")])
    assert len(lost.warnings) == 2 and "XX9" in lost.warnings[1] and "LE-01" in lost.warnings[1] and "RC-EU" not in lost.warnings[1] and "LE-02" not in lost.warnings[1]
    assert lost.value.set_index("le_key").loc["LE-01", "output_vat_domestic"] == 250.0, "the lost line is not in the return"


def test_the_months_between_the_first_and_the_last_are_listed_and_a_period_boundary_splits_the_year():
    got = vat([("LE-01", "GL-4710", "2025-12", -10.0, "DK25", 40.0, "DKK"), ("LE-01", "GL-4710", "2026-03", -20.0, "DK25", 80.0, "DKK")]).value
    assert got.period.tolist() == ["2025-12", "2026-01", "2026-02", "2026-03"] and got.output_vat_domestic.tolist() == [10.0, 0.0, 0.0, 20.0]


def test_the_order_of_the_lines_does_not_change_the_return_and_each_entity_has_its_own_currency():
    rows = [("LE-01", "GL-4710", "2025-01", -250.0, "DK25", 1000.0, "DKK"), ("LE-01", "GL-2510", "2025-01", 100.0, "DK25", 400.0, "DKK"), ("LE-02", "GL-4720", "2025-01", -190.0, "DE19", 1000.0, "EUR")]
    pd.testing.assert_frame_equal(vat(rows).value, vat(rows[::-1]).value)
    assert vat(rows).value.set_index("le_key").currency.to_dict() == {"LE-01": "DKK", "LE-02": "EUR"}
    with pytest.raises(FrameError, match="more than one currency"):
        vat(rows + [("LE-01", "GL-4710", "2025-01", -1.0, "DK25", 4.0, "EUR")])


@pytest.mark.parametrize("period", ["2025-1", "202501", pd.Timestamp("2025-01-31"), None])
def test_a_period_that_is_not_text_like_2025_01_is_refused(period):
    with pytest.raises(FrameError, match="period like 2025-02"):
        vat([("LE-01", "GL-4710", period, -10.0, "DK25", 40.0, "DKK")])


# ---- bank_reconciliation --------------------------------------------------------------------------------------------------------------------------
BB = pd.DataFrame({"le_key": "LE-01", "bank_account": "BA-1", "balance_date": ["2025-01-02", "2025-01-03"], "closing_balance": [1100.0, 1000.0], "currency": "DKK"})
BP = pd.DataFrame({"bank_account": ["BA-1", "BA-1"], "payment_date": ["2025-01-02", "2025-01-03"], "direction": ["incoming", "outgoing"], "amount": [100.0, 100.0]})
BA = pd.DataFrame({"le_key": ["LE-01"], "bank_account": ["BA-1"], "gl_key": ["GL-1200"]})
BO = pd.DataFrame({"le_key": ["LE-01"], "gl_key": ["GL-1200"], "amount": [1000.0]})


def bank(bb=BB, pay=BP, ba=BA, ob=BO):
    return bank_reconciliation(bb, pay, ba, ob, context=CTX)


def test_a_payment_on_the_balance_day_is_in_the_balance_and_the_difference_is_the_gap_to_the_bank():
    assert bank().difference.tolist() == [0.0, 0.0]
    assert bank(pay=pd.concat([BP, BP.iloc[:1]])).difference.tolist() == [100.0, 100.0], "a payment the bank does not know"
    assert bank(pay=BP.iloc[0:0]).difference.tolist() == [-100.0, 0.0]


@pytest.mark.parametrize("which", ["bb", "ba"])
def test_an_empty_balance_frame_or_no_bank_account_gives_an_empty_frame_with_the_columns(which):
    got = bank(bb=BB.iloc[0:0]) if which == "bb" else bank(ba=BA.iloc[0:0])
    assert len(got) == 0 and list(got.columns) == ["le_key", "bank_account", "balance_date", "computed_balance", "closing_balance", "difference", "currency"]


def test_the_order_of_the_rows_does_not_change_the_result_and_a_direction_that_is_not_known_is_named():
    pd.testing.assert_frame_equal(bank(bb=BB.iloc[::-1], pay=BP.iloc[::-1]), bank())
    with pytest.raises(FrameError, match="neither incoming nor outgoing|other than incoming or outgoing"):
        bank(pay=BP.assign(direction=["in", "outgoing"]))
    with pytest.raises(FrameError, match="amounts are null"):
        bank(pay=BP.assign(amount=[np.nan, 100.0]))


def test_a_repeated_balance_row_or_bank_account_is_refused_and_named():
    with pytest.raises(FrameError, match=r"repeats the account BA-1 on 2025-01-02"):
        bank(bb=pd.concat([BB, BB]))
    with pytest.raises(FrameError, match="lists the account BA-1 twice"):
        bank(ba=pd.concat([BA, BA]))


def test_the_rows_come_sorted_by_entity_account_and_date_whatever_the_order_of_the_bank_accounts():
    bb = pd.concat([BB.assign(le_key="LE-02", bank_account="BA-2"), BB], ignore_index=True)
    ba = pd.concat([BA.assign(le_key="LE-02", bank_account="BA-2"), BA], ignore_index=True)
    ob = pd.concat([BO.assign(le_key="LE-02"), BO], ignore_index=True)
    pay = pd.concat([BP.assign(bank_account="BA-2"), BP], ignore_index=True)
    got = bank_reconciliation(bb, pay, ba, ob, context=CTX)
    assert got.le_key.tolist() == ["LE-01", "LE-01", "LE-02", "LE-02"]
    assert got.sort_values(["le_key", "bank_account", "balance_date"]).index.tolist() == list(range(4))


# ---- committed_cost -------------------------------------------------------------------------------------------------------------------------------
OPEN = pd.DataFrame({"po_key": ["PO-1", "PO-2"], "line_no": [1, 1], "prj_key": ["PRJ-1", "PRJ-1"], "qty_open": [4.0, 2.0]})
LINES = pd.DataFrame({"po_key": ["PO-1", "PO-2"], "line_no": [1, 1], "unit_price": [25.0, 10.0], "currency": ["DKK", "EUR"], "cst_key": ["CST-1", "CST-1"]})
ORDERS = pd.DataFrame({"po_key": ["PO-1", "PO-2"], "delivery_type": ["project_site", "project_site"]})


def committed(open_lines=OPEN, lines=LINES, orders=ORDERS, **kw):
    return committed_cost(open_lines, lines, orders, context=CTX, **kw)


def test_the_commitment_is_open_quantity_times_price_per_currency_and_converted_at_the_fixed_rate():
    got = committed().set_index("currency")
    assert got.loc["DKK", "committed"] == 100.0 and got.loc["EUR", "committed"] == 20.0 and got.loc["EUR", "committed_dkk"] == pytest.approx(20.0 * 7.46)
    assert committed().columns.tolist() == ["prj_key", "cst_key", "currency", "spot", "n_lines", "committed", "committed_dkk"]


def test_no_open_line_gives_an_empty_frame_with_the_columns_and_the_order_of_the_input_does_not_matter():
    assert len(committed(open_lines=OPEN.iloc[0:0])) == 0 and committed(open_lines=OPEN.iloc[0:0]).columns.tolist()[:2] == ["prj_key", "cst_key"]
    pd.testing.assert_frame_equal(committed(open_lines=OPEN.iloc[::-1], lines=LINES.iloc[::-1]), committed())


def test_an_order_of_another_delivery_type_is_not_a_commitment_of_a_project():
    orders = ORDERS.assign(delivery_type=["warehouse", "project_site"])
    assert committed(orders=orders).currency.tolist() == ["EUR"]


@pytest.mark.parametrize("change, match", [
    ({"open_lines": pd.concat([OPEN, OPEN.iloc[:1]])}, "twice|more than once|repeat"),
    ({"open_lines": OPEN.assign(qty_open=[-1.0, 2.0])}, "qty_open of zero or more"),
    ({"open_lines": OPEN.assign(qty_open=[np.nan, 2.0])}, "qty_open of zero or more"),
    ({"lines": pd.concat([LINES, LINES.iloc[:1]])}, "repeated keys"),
    ({"open_lines": OPEN.assign(po_key=["PO-9", "PO-2"])}, "no order line|no line"),
])
def test_an_open_line_that_cannot_be_priced_or_is_listed_twice_is_refused(change, match):
    with pytest.raises(FrameError, match=match):
        committed(**change)
