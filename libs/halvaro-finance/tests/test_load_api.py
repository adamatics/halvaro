"""The loaders of halvaro-finance for the Finance and Procurement REST APIs (`halvaro.finance.load.api_*`): they call the one loader of the estate (`halvaro.core.load_api_table`)
and give its errors. A stand-in client answers case by case, no network and no release. The cases: 404 (unknown entity, supplier, project), 400 and 422, 401, 403 and a redirect, an empty page, a
month without data, a truncated page, a restricted column, the four statuses of a purchase order, a price list for each supplier, rows in the order of the key, a key twice."""
from __future__ import annotations

import pandas as pd
import pytest
from halvaro.core import errors as E
from halvaro.core import snapshot
from halvaro.finance import load


def columns(table: str) -> list[str]:
    return load._columns(table)


def doc_for(*tables_paths: tuple[str, str, bool]) -> dict:
    """A small OpenAPI document: (table, path, is_page) -> an operation whose items have the columns of the table as text."""
    paths, schemas = {}, {}
    for i, (table, path, page) in enumerate(tables_paths):
        name = f"Item{i}"
        schemas[name] = {"properties": {c: {"type": "string"} for c in columns(table)}}
        params = [{"name": n, "in": "query"} for n in ("le_key", "period", "prj_key", "sup_key", "itm_key", "status", "limit", "cursor")]
        body = {"properties": {"items": {"type": "array", "items": {"$ref": f"#/components/schemas/{name}"}}, "next_cursor": {}}} if page else {"$ref": f"#/components/schemas/{name}"}
        paths[path] = {"get": {"parameters": params, "responses": {"200": {"content": {"application/json": {"schema": body}}}}}}
    return {"paths": paths, "components": {"schemas": schemas}}


DOC = doc_for(("finance.trial_balance", "/trial-balance", True), ("finance.project_financials", "/project-financials/{prj_key}", True), ("procurement.purchase_order", "/purchase-orders", True),
              ("procurement.price_list", "/price-lists", True), ("procurement.supplier", "/suppliers/{id}", False))


class Answer:
    def __init__(self, status=200, body=None, headers=None, text=""):
        self.status_code, self.body, self.headers, self.text = status, body, headers or {}, text

    def json(self):
        if self.body is None:
            raise ValueError("not json")
        return self.body


class Client:
    """Answers by a function of (path, params) or from a list in order (the last repeats); records the calls."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def get(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        a = self.answer(path, params or {}) if callable(self.answer) else self.answer[min(len(self.calls), len(self.answer)) - 1]
        if isinstance(a, BaseException):
            raise a
        return a


def row(table: str, **kw) -> dict:
    return {**{c: f"{c}-x" for c in columns(table)}, **kw}


def page(items, nxt=None):
    return Answer(200, {"items": items, "next_cursor": nxt})


def problem(status, code, detail="d", hint="Do this."):
    return Answer(status, {"code": code, "title": "t", "detail": detail, "try": hint})


def po(n, status="open"):
    return row("procurement.purchase_order", po_key=f"PO-{n:06d}", status=status)


def fast(monkeypatch):
    monkeypatch.setattr("halvaro.core.apiload.time.sleep", lambda s: None)


# ---- trial balance: an entity and a month ---------------------------------------------------------------------------------------------
def test_the_trial_balance_is_one_report_call_for_each_entity_and_month_in_the_order_of_the_key():
    t = "finance.trial_balance"
    c = Client(lambda path, p: Answer(200, {"items": [row(t, le_key=p["le_key"], period=p["period"], gl_key=g) for g in ("GL-2", "GL-1")], "totals": {}}))
    f = load.api_trial_balance(c, ["LE-02", "LE-01"], ["2026-02", "2026-01"], spec=DOC)
    assert list(f.columns) == columns(t) and len(f) == 8
    assert f[["le_key", "period", "gl_key"]].values.tolist() == sorted(f[["le_key", "period", "gl_key"]].values.tolist())
    assert next(p for _, p in c.calls) == {"le_key": "LE-02", "period": "2026-02"}, "a report: no limit and no cursor"


def test_an_unknown_entity_is_an_api_not_found_that_names_the_key_and_the_first_404_ends_the_read():
    c = Client([problem(404, "not_found", "No legal entity with key LE-99.", "Check the key.")])
    with pytest.raises(E.ApiNotFound, match="LE-99") as e:
        load.api_trial_balance(c, ["LE-99"], ["2026-01", "2026-02"], spec=DOC)
    assert e.value.status == 404 and e.value.code == "not_found" and "No legal entity" in str(e.value) and len(c.calls) == 1


def test_a_month_without_rows_of_a_known_entity_is_an_empty_frame_with_the_columns_and_the_other_months_are_kept():
    t = "finance.trial_balance"
    c = Client(lambda path, p: Answer(200, {"items": [row(t, le_key="LE-01", period="2026-02")] if p["period"] == "2026-02" else []}))
    assert load.api_trial_balance(c, ["LE-01"], ["2026-01", "2026-02"], spec=DOC).period.tolist() == ["2026-02"]
    none = load.api_trial_balance(c, ["LE-01"], ["1999-01"], spec=DOC)
    assert len(none) == 0 and list(none.columns) == columns(t)
    assert list(load.api_trial_balance(Client([page([])]), [], [], spec=DOC).columns) == columns(t)


@pytest.mark.parametrize("le, month, code, shown", [(["LE-1"], ["2025-12"], "bad_le_key", "LE-1"), (["LE-01"], ["2025-13"], "bad_period", "2025-13"), ("LE-01", ["2025-12"], "bad_le_keys", "LE-01")])
def test_a_key_or_month_that_is_wrong_is_refused_before_a_call_and_names_the_value(le, month, code, shown):
    c = Client([page([])])
    with pytest.raises(E.ApiBadRequest) as e:
        load.api_trial_balance(c, le, month, spec=DOC)
    assert c.calls == [] and e.value.code == code and shown in str(e.value)


@pytest.mark.parametrize("status", [400, 422])
def test_a_400_or_422_answer_is_an_api_bad_request_with_the_code_and_the_advice_of_the_api(status):
    c = Client([problem(status, "bad_period", "period must be a month", "Pass period as YYYY-MM.")])
    with pytest.raises(E.ApiBadRequest) as e:
        load.api_trial_balance(c, ["LE-01"], ["2025-12"], spec=DOC)
    assert (e.value.status, e.value.code) == (status, "bad_period") and "period must be a month" in str(e.value) and "Pass period as YYYY-MM." in str(e.value) and len(c.calls) == 1


@pytest.mark.parametrize("answer", [problem(401, "unauthorized", "No token.", "Send a token."), problem(403, "forbidden", "Role may not read.", "Ask for a role."), Answer(302, None, {"Location": "/signin"})])
def test_a_refused_caller_is_an_api_refused_and_is_never_repeated(answer):
    c = Client([answer])
    with pytest.raises(E.ApiRefused) as e:
        load.api_suppliers(c, ["SUP-000999"], spec=DOC)
    assert e.value.status == answer.status_code and len(c.calls) == 1


# ---- project financials: a month without data -------------------------------------------------------------------------------------------
def test_a_month_without_data_of_a_project_that_exists_is_period_without_data_and_an_unknown_project_is_api_not_found():
    pf = "finance.project_financials"

    def answer(path, p):
        if path.endswith("PRJ-000404"):
            return problem(404, "not_found", "No project PRJ-000404.")
        return problem(404, "not_found", "No data in that month.") if "period" in p else Answer(200, {"items": [row(pf, prj_key="PRJ-000001", period="2026-01")]})
    c = Client(answer)
    with pytest.raises(load.PeriodWithoutData, match="PRJ-000001 has no data in 2026-02") as e:
        load.api_project_financials(c, ["PRJ-000001"], "2026-02", spec=DOC)
    assert isinstance(e.value, E.ApiNotFound) and isinstance(e.value, E.ApiError) and e.value.value == "2026-02"
    with pytest.raises(E.ApiNotFound, match="PRJ-000404") as e2:
        load.api_project_financials(Client(answer), ["PRJ-000404"], "2026-02", spec=DOC)
    assert not isinstance(e2.value, load.PeriodWithoutData)
    with pytest.raises(E.ApiNotFound) as e3:
        load.api_project_financials(Client(answer), ["PRJ-000404"], spec=DOC)
    assert not isinstance(e3.value, load.PeriodWithoutData)
    assert load.api_project_financials(Client(answer), ["PRJ-000001"], spec=DOC).period.tolist() == ["2026-01"]


# ---- purchase orders: the four statuses --------------------------------------------------------------------------------------------------
def test_without_a_status_all_four_statuses_are_read_one_after_the_other_and_a_status_outside_the_four_is_refused_before_a_call():
    n = {"open": 1, "partially_received": 2, "received": 3, "cancelled": 4}
    c = Client(lambda path, p: page([po(n[p["status"]], p["status"])]))
    f = load.api_purchase_orders(c, spec=DOC)
    assert [p["status"] for _, p in c.calls] == list(load.PO_STATUSES) and f.po_key.tolist() == [f"PO-00000{i}" for i in (1, 2, 3, 4)]
    for bad in (["recieved"], "open", ["open", "x"]):
        c2 = Client([page([])])
        with pytest.raises(E.ApiBadRequest) as e:
            load.api_purchase_orders(c2, bad, spec=DOC)
        assert c2.calls == [] and e.value.code == "bad_status"
    c3 = Client(lambda path, p: page([po(1)]))
    load.api_purchase_orders(c3, ["open"], "PRJ-000001", spec=DOC)
    assert c3.calls == [("/purchase-orders", {"prj_key": "PRJ-000001", "status": "open", "limit": 200})]


def test_pages_are_followed_and_pages_that_do_not_add_up_are_truncated_not_a_smaller_frame():
    first = [po(n) for n in range(200, 0, -1)]
    c = Client([page(first, "PO-000200"), page([po(201)])])
    f = load.api_purchase_orders(c, ["open"], spec=DOC)
    assert len(f) == 201 and f.po_key[0] == "PO-000001" and f.po_key[200] == "PO-000201"
    assert [p.get("cursor") for _, p in c.calls] == [None, "PO-000200"]
    for answers, code in (([Answer(200, {"items": "x", "next_cursor": None})], "not_a_page"), ([Answer(200, {"items": []})], "not_a_page"), ([page([po(n) for n in range(1, 1002)])], "page_too_long"),
                          ([page([], "PO-000009")], "paging_broken"), ([page([po(1)], "PO-000001"), page([po(2)], "PO-000001")], "paging_broken")):
        with pytest.raises(E.ApiTruncated) as e:
            load.api_purchase_orders(Client(answers), ["open"], spec=DOC)
        assert e.value.code == code


def test_a_key_twice_is_truncated_a_missing_column_is_a_frame_error_and_an_empty_list_is_an_empty_frame():
    with pytest.raises(E.ApiTruncated, match="share a key") as e:
        load.api_purchase_orders(Client([page([po(1), po(1)])]), ["open"], spec=DOC)
    assert e.value.code == "duplicate_key" and e.value.value == ["PO-000001"]
    short = {k: v for k, v in po(1).items() if k != "total_value"}
    with pytest.raises(E.FrameError, match="total_value"):
        load.api_purchase_orders(Client([page([short])]), ["open"], spec=DOC)
    f = load.api_purchase_orders(Client([page([])]), spec=DOC)
    assert len(f) == 0 and list(f.columns) == columns("procurement.purchase_order")


# ---- retries and no answer ---------------------------------------------------------------------------------------------------------------
def test_a_busy_service_is_asked_again_and_a_service_that_stays_busy_is_an_api_unavailable(monkeypatch):
    fast(monkeypatch)
    c = Client([problem(503, "unavailable"), problem(502, "bad_gateway"), page([po(1)])])
    assert len(load.api_purchase_orders(c, ["open"], spec=DOC)) == 1 and len(c.calls) == 3
    c = Client([problem(503, "unavailable", "Restarting.", "Wait.")])
    with pytest.raises(E.ApiUnavailable) as e:
        load.api_purchase_orders(c, ["open"], spec=DOC)
    assert e.value.status == 503 and len(c.calls) == 3
    c = Client([problem(400, "bad_parameter")])
    with pytest.raises(E.ApiBadRequest):
        load.api_purchase_orders(c, ["open"], spec=DOC)
    assert len(c.calls) == 1


def test_a_connection_error_is_retried_and_then_an_api_unavailable_with_status_0_and_a_body_that_is_not_json_is_truncated(monkeypatch):
    fast(monkeypatch)
    c = Client([TimeoutError("slow"), page([po(1)])])
    assert len(load.api_purchase_orders(c, ["open"], spec=DOC)) == 1 and len(c.calls) == 2
    with pytest.raises(E.ApiUnavailable) as e:
        load.api_purchase_orders(Client([ConnectionError("down")]), ["open"], spec=DOC)
    assert e.value.status == 0 and e.value.code == "no_answer"
    with pytest.raises(E.ApiTruncated):
        load.api_purchase_orders(Client([Answer(200, None, text="<html>sign in</html>")]), ["open"], spec=DOC)


# ---- price lists and suppliers -------------------------------------------------------------------------------------------------------------
def test_a_price_list_is_read_for_each_supplier_and_an_empty_list_of_an_unknown_supplier_is_not_found():
    pl = "procurement.price_list"

    def answer(path, p):
        if path == "/price-lists":
            return page([row(pl, sup_key=p["sup_key"], itm_key="ITM-000001", valid_from="2026-01-01")] if p["sup_key"] not in ("SUP-000002", "SUP-999999") else [])
        return problem(404, "not_found", f"No supplier with key {path.rsplit('/', 1)[1]}.") if path.endswith("SUP-999999") else Answer(200, row("procurement.supplier", sup_key=path.rsplit("/", 1)[1]))
    f = load.api_price_lists(Client(answer), ["SUP-000003", "SUP-000001", "SUP-000002"], spec=DOC)
    assert f.sup_key.tolist() == ["SUP-000001", "SUP-000003"], "a known supplier without a price list adds no row and is no error"
    with pytest.raises(E.ApiNotFound, match="SUP-999999"):
        load.api_price_lists(Client(answer), ["SUP-999999"], spec=DOC)
    with pytest.raises(E.ApiBadRequest, match="ITM-1"):
        load.api_price_lists(Client(answer), ["SUP-000001"], "ITM-1", spec=DOC)


def test_a_supplier_that_does_not_exist_is_not_found_and_the_frame_has_one_row_for_each_key():
    def answer(path, p):
        key = path.rsplit("/", 1)[1]
        return problem(404, "not_found", f"No supplier with key {key}.") if key == "SUP-999999" else Answer(200, row("procurement.supplier", sup_key=key))
    f = load.api_suppliers(Client(answer), ["SUP-000002", "SUP-000001"], spec=DOC)
    assert f.sup_key.tolist() == ["SUP-000001", "SUP-000002"]
    with pytest.raises(E.ApiNotFound, match="SUP-999999") as e:
        load.api_suppliers(Client(answer), ["SUP-000001", "SUP-999999"], spec=DOC)
    assert e.value.status == 404


# ---- restricted columns, the document, the shape of the loaders --------------------------------------------------------------------------------
def test_a_restricted_column_of_the_table_in_an_answer_is_refused_and_not_returned(monkeypatch):
    """No column of the finance or the procurement tables is restricted today; the loader passes the table to the loader of the estate, so a column that the snapshot lists later is refused."""
    item = row("procurement.supplier", sup_key="SUP-000001")
    snap = dict(snapshot.load())
    snap["restricted_columns"] = [*snap["restricted_columns"], "procurement.supplier.iban"]
    monkeypatch.setattr("halvaro.core.apiload.snapshot.load", lambda: snap)
    with pytest.raises(E.RestrictedColumnRefusal, match="iban"):
        load.api_suppliers(Client(lambda path, p: Answer(200, item)), ["SUP-000001"], spec=DOC)
    assert "iban" in item


def test_the_document_is_read_from_the_api_when_it_is_not_passed_and_a_missing_document_is_a_typed_error():
    import yaml
    c = Client(lambda path, p: Answer(200, text=yaml.safe_dump(DOC)) if path == "/openapi.yaml" else page([po(1)]))
    assert len(load.api_purchase_orders(c, ["open"])) == 1 and c.calls[0][0] == "/openapi.yaml"
    with pytest.raises(E.ApiUnavailable, match="document"):
        load.api_document(Client([Answer(404)]))
    with pytest.raises(E.ApiTruncated):
        load.api_document(Client([Answer(200, text="a: 1")]))


def test_the_loaders_give_frames_that_are_equal_whatever_the_order_of_the_answer():
    a = load.api_purchase_orders(Client([page([po(2), po(1), po(3)])]), ["open"], spec=DOC)
    b = load.api_purchase_orders(Client([page([po(3), po(2), po(1)])]), ["open"], spec=DOC)
    pd.testing.assert_frame_equal(a, b)


def test_period_without_data_is_the_only_error_class_of_this_module_and_it_is_a_core_error():
    errors = [v for v in vars(load).values() if isinstance(v, type) and issubclass(v, Exception) and v.__module__ == load.__name__]
    assert errors == [load.PeriodWithoutData] and issubclass(load.PeriodWithoutData, E.ApiNotFound) and issubclass(load.PeriodWithoutData, E.ApiError)


def test_a_key_or_status_given_twice_is_read_once_and_does_not_double_the_rows():
    t = "finance.trial_balance"
    c = Client(lambda path, p: Answer(200, {"items": [row(t, le_key=p["le_key"], period=p["period"], gl_key="GL-1")], "totals": {}}))
    f = load.api_trial_balance(c, ["LE-01", "LE-01"], ["2026-01", "2026-01"], spec=DOC)
    assert len(f) == 1 and len(c.calls) == 1
    c2 = Client(lambda path, p: page([po(1, p["status"])]))
    assert len(load.api_purchase_orders(c2, ["open", "open"], spec=DOC)) == 1 and len(c2.calls) == 1
    assert len(load.api_suppliers(Client(lambda path, p: Answer(200, row("procurement.supplier", sup_key=path.rsplit("/", 1)[1]))), ["SUP-000001", "SUP-000001"], spec=DOC)) == 1
