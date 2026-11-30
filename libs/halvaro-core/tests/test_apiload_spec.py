"""The loader of halvaro-core with the document of the API (spec), a swept filter, a redirect and a page that is too long. Synthetic answers only, no network.

These are the cases that the loaders of the finance and the reference libraries needed on top of `test_apiload.py`: types of the release, a filter that the document does not declare,
a default filter that hides rows, a sign-in redirect and a page above the page rule."""
import datetime as dt

import pandas as pd
import pytest
from halvaro.core import (
    ApiBadRequest,
    ApiNotFound,
    ApiRefused,
    ApiTruncated,
    FrameError,
)
from halvaro.core.apiload import load_api_records, load_api_table

SPEC = {
    "paths": {
        "/orders": {"get": {"parameters": [{"name": "status", "in": "query"}, {"$ref": "#/components/parameters/Supplier"}, {"name": "limit", "in": "query"}, {"name": "cursor", "in": "query"}],
                            "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Page"}}}}}}},
        "/suppliers/{sup_key}": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Supplier"}}}}}}},
        "/suppliers/{sup_key}/orders": {"get": {"parameters": [], "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Page"}}}}}}},
        "/ageing": {"get": {"parameters": [{"name": "as_of", "in": "query"}], "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Report"}}}}}}},
        "/health": {"post": {}},
    },
    "components": {
        "parameters": {"Supplier": {"name": "sup_key", "in": "query"}},
        "schemas": {
            "Page": {"properties": {"items": {"type": "array", "items": {"$ref": "#/components/schemas/Order"}}, "next_cursor": {"type": ["string", "null"]}}},
            "Report": {"properties": {"items": {"type": "array", "items": {"$ref": "#/components/schemas/Order"}}}},
            "Order": {"properties": {"po_key": {"type": "string"}, "ordered": {"type": "string", "format": "date"}, "stamp": {"type": ["string", "null"], "format": "date-time"}, "lines": {"type": ["integer", "null"]},
                                     "count": {"type": "integer"}, "total": {"type": "number"}, "level": {"type": "number", "format": "float"}, "rush": {"type": ["boolean", "null"]}, "done": {"type": "boolean"}}},
            "Supplier": {"properties": {"sup_key": {"type": "string"}, "since": {"type": "string", "format": "date"}, "rank": {"type": ["integer", "null"]}}},
        },
    },
}
COLUMNS = ["po_key", "ordered", "stamp", "lines", "count", "total", "level", "rush", "done"]


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


class Client:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def get(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        a = self.answers[min(len(self.calls) - 1, len(self.answers) - 1)]
        return a(path, params or {}) if callable(a) else a


def order(n, **kw):
    return {"po_key": f"PO-{n:06d}", "ordered": f"2026-03-0{n % 9 + 1}", "stamp": "2026-03-01T10:20:30Z", "lines": n, "count": n, "total": 1.5 * n, "level": 0.1 * n, "rush": False, "done": True, **kw}


def page(items, nxt=None):
    return Resp(200, {"items": items, "next_cursor": nxt})


# ---- the types of the release ---------------------------------------------------------------------------------------------------------
def test_with_the_document_every_column_gets_the_type_of_the_release():
    f = load_api_table(Client(page([order(1), order(2, lines=None, rush=None, stamp=None)])), "/orders", spec=SPEC)
    assert list(f.columns) == COLUMNS
    assert f.ordered.map(type).eq(dt.date).all() and str(f.stamp.dtype) == "datetime64[ns]" and f.stamp.isna().tolist() == [False, True]
    assert str(f.lines.dtype) == "Int64" and f.lines.isna().tolist() == [False, True]
    assert str(f["count"].dtype) == "int64" and str(f.total.dtype) == "float64" and str(f.level.dtype) == "float32"
    assert str(f.rush.dtype) == "boolean" and str(f.done.dtype) == "bool"
    assert f.stamp[0] == pd.Timestamp("2026-03-01 10:20:30") and f.stamp.dt.tz is None


def test_without_the_document_the_values_stay_as_the_json_has_them():
    f = load_api_table(Client(page([order(1), order(2, lines=None)])), "/orders", dates=["ordered"])
    assert f.stamp[0] == "2026-03-01T10:20:30Z" and f.ordered[0] == dt.date(2026, 3, 2) and f.lines.dtype != "Int64"


def test_an_empty_answer_with_the_document_is_an_empty_frame_of_object_columns_with_the_columns_of_the_rows_asked():
    f = load_api_table(Client(page([])), "/orders", columns=COLUMNS, spec=SPEC)
    assert len(f) == 0 and list(f.columns) == COLUMNS and set(map(str, f.dtypes)) == {"object"}


def test_a_report_with_the_document_is_typed_and_sends_no_limit_and_no_cursor():
    c = Client(Resp(200, {"items": [order(1)], "totals": {}}))
    f = load_api_table(c, "/ageing", {"as_of": "2026-03-31"}, paged=False, spec=SPEC)
    assert c.calls == [("/ageing", {"as_of": "2026-03-31"})] and str(f.level.dtype) == "float32"


def test_a_record_by_key_with_the_document_is_typed():
    c = Client(lambda path, p: Resp(200, {"sup_key": path.rsplit("/", 1)[1], "since": "2020-05-01", "rank": None if path.endswith("2") else 3}))
    f = load_api_records(c, "/suppliers/{key}", ["SUP-000001", "SUP-000002"], spec=SPEC)
    assert f.sup_key.tolist() == ["SUP-000001", "SUP-000002"] and f.since[0] == dt.date(2020, 5, 1) and str(f["rank"].dtype) == "Int64"


# ---- the filters the document declares ------------------------------------------------------------------------------------------------
def test_a_filter_the_document_does_not_declare_is_refused_before_any_call():
    c = Client(page([]))
    with pytest.raises(ApiBadRequest, match="zone") as e:
        load_api_table(c, "/orders", {"zone": "ZONE-0001"}, spec=SPEC)
    assert c.calls == [] and e.value.code == "unknown_filter" and e.value.value == "zone" and "status" in str(e.value)


def test_the_filters_of_the_document_and_limit_and_cursor_pass_also_when_a_reference_is_used():
    c = Client(page([order(1)]))
    load_api_table(c, "/orders", {"status": "open", "sup_key": "SUP-000001"}, spec=SPEC)
    assert c.calls[0][1] == {"status": "open", "sup_key": "SUP-000001", "limit": 200}


def test_a_path_with_a_filled_in_key_finds_its_operation_and_a_path_without_one_is_refused():
    c = Client(page([order(1)]))
    assert len(load_api_table(c, "/suppliers/SUP-000001/orders", spec=SPEC)) == 1
    assert len(load_api_table(Client(page([order(1)])), "/suppliers/{key}/orders", keys=["SUP-000001"], spec=SPEC)) == 1
    c2 = Client(page([]))
    with pytest.raises(ApiBadRequest, match="no GET operation") as e:
        load_api_table(c2, "/health", spec=SPEC)
    assert c2.calls == [] and e.value.code == "unknown_path"


def test_a_value_that_is_not_an_api_document_is_a_frame_error_that_says_what_to_pass():
    with pytest.raises(FrameError, match="OpenAPI document"):
        load_api_table(Client(page([])), "/orders", spec={"x": 1})


# ---- sweep ----------------------------------------------------------------------------------------------------------------------------
def test_a_swept_filter_loads_once_for_each_value_in_the_order_of_the_values():
    n = {"open": 1, "received": 2, "cancelled": 3}
    c = Client(lambda path, p: page([order(n[p["status"]])]))
    f = load_api_table(c, "/orders", {"sup_key": "SUP-000001"}, sweep={"status": ["received", "open", "cancelled"]}, spec=SPEC)
    assert [p["status"] for _, p in c.calls] == ["received", "open", "cancelled"] and f.po_key.tolist() == ["PO-000002", "PO-000001", "PO-000003"]
    assert all(p["sup_key"] == "SUP-000001" for _, p in c.calls)


def test_a_sweep_reads_the_pages_of_each_value():
    def answer(path, p):
        k = int(p.get("cursor", "PO-0")[3:] or 0) if "cursor" in p else 0
        base = 10 if p["status"] == "open" else 20
        return page([order(base + k)], f"PO-{k + 1}" if k < 1 else None)
    c = Client(answer)
    f = load_api_table(c, "/orders", sweep={"status": ["open", "received"]}, limit=1)
    assert f.po_key.tolist() == ["PO-000010", "PO-000011", "PO-000020", "PO-000021"] and len(c.calls) == 4


@pytest.mark.parametrize("params, sweep, code", [({}, {"status": ["a"], "sup_key": ["b"]}, "bad_loader_option"), ({"status": "open"}, {"status": ["a"]}, "bad_loader_option")])
def test_a_sweep_of_two_filters_or_of_a_filter_that_is_also_given_is_refused_before_any_call(params, sweep, code):
    c = Client(page([]))
    with pytest.raises(ApiBadRequest) as e:
        load_api_table(c, "/orders", params, sweep=sweep)
    assert c.calls == [] and e.value.code == code


def test_a_swept_filter_is_checked_against_the_document_and_no_value_gives_an_empty_frame():
    with pytest.raises(ApiBadRequest, match="zone"):
        load_api_table(Client(page([])), "/orders", sweep={"zone": ["Z"]}, spec=SPEC)
    c = Client(page([]))
    assert len(load_api_table(c, "/orders", sweep={"status": []}, columns=["po_key"])) == 0 and c.calls == []


def test_the_error_of_a_swept_value_names_that_value():
    c = Client(lambda path, p: Resp(404, {"code": "not_found", "detail": "No such status."}) if p["status"] == "x" else page([order(1)]))
    with pytest.raises(ApiNotFound, match="status='x'"):
        load_api_table(c, "/orders", sweep={"status": ["open", "x"]})


# ---- the redirect and the page rule ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("status", [301, 302, 303, 307])
def test_a_redirect_to_a_sign_in_page_is_a_refusal_that_is_not_repeated(status):
    c = Client(Resp(status, None, {"Location": "/signin"}))
    with pytest.raises(ApiRefused, match="not signed in") as e:
        load_api_table(c, "/orders", columns=["po_key"])
    assert e.value.status == status and len(c.calls) == 1


def test_a_page_may_be_longer_than_the_limit_up_to_1000_rows_and_not_more():
    f = load_api_table(Client(page([order(n) for n in range(1, 1001)])), "/orders", columns=["po_key"], limit=2)
    assert len(f) == 1000
    with pytest.raises(ApiTruncated, match="at most 1000") as e:
        load_api_table(Client(page([order(n) for n in range(1, 1002)])), "/orders", columns=["po_key"], limit=2)
    assert e.value.code == "page_too_long" and e.value.value == 1001


def test_an_empty_answer_with_the_document_has_the_columns_of_the_table_in_the_order_of_the_document():
    """The snapshot lists the columns of a table sorted; the document has the order of the source, which the release tables and every frame with rows have."""
    props = {"emp_key": {"type": "string"}, "last_name": {"type": "string"}, "first_name": {"type": "string"}}
    item = {"properties": {"items": {"type": "array", "items": {"properties": props}}}}
    doc = {"paths": {"/employees": {"get": {"responses": {"200": {"content": {"application/json": {"schema": item}}}}}}}}
    with_doc = load_api_table(Client(page([])), "/employees", table="hr.employee", spec=doc)
    without = load_api_table(Client(page([])), "/employees", table="hr.employee")
    assert list(with_doc.columns)[:3] == ["emp_key", "last_name", "first_name"] and len(with_doc) == 0
    assert list(without.columns) == sorted(without.columns) and set(without.columns) == set(with_doc.columns)
