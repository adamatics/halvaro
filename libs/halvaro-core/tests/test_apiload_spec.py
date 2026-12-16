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
    assert len(f) == 0 and list(f.columns) == COLUMNS and {c: str(t) for c, t in f.dtypes.items()}["po_key"] == "object"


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


@pytest.mark.parametrize("column", ["base_salary", "birth_date"])
def test_without_a_table_a_column_that_is_restricted_in_any_table_is_refused_in_a_page_a_report_and_a_record(column):
    from halvaro.core import RestrictedColumnRefusal
    item = {**order(1), column: "x"}
    with pytest.raises(RestrictedColumnRefusal, match=column):
        load_api_table(Client(page([item])), "/orders")
    with pytest.raises(RestrictedColumnRefusal, match=column):
        load_api_table(Client(Resp(200, {"items": [item]})), "/ageing", paged=False)
    with pytest.raises(RestrictedColumnRefusal, match=column):
        load_api_records(Client(Resp(200, {"sup_key": "SUP-000001", column: "x"})), "/suppliers/{key}", ["SUP-000001"])
    assert len(load_api_table(Client(page([order(1)])), "/orders")) == 1, "a column that is not restricted passes"


def test_a_timestamp_that_the_document_describes_by_its_pattern_is_a_timestamp_and_other_patterns_stay_text():
    stamp = "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]{1,6})?$"
    props = {"po_key": {"type": "string", "pattern": "^PO-[0-9]{6}$"}, "raised_ts": {"type": "string", "pattern": stamp}, "cleared_ts": {"type": ["string", "null"], "pattern": stamp}}
    doc = {"paths": {"/alarms": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"properties": {"items": {"type": "array", "items": {"properties": props}}}}}}}}}}}}
    f = load_api_table(Client(Resp(200, {"items": [{"po_key": "PO-000001", "raised_ts": "2026-03-01T10:20:30", "cleared_ts": None}, {"po_key": "PO-000002", "raised_ts": "2026-03-01T10:20:31.5", "cleared_ts": "2026-03-02T00:00:00"}]})), "/alarms", paged=False, spec=doc)
    assert str(f.raised_ts.dtype) == "datetime64[ns]" and f.cleared_ts.isna().tolist() == [True, False] and f.po_key.tolist() == ["PO-000001", "PO-000002"]
    assert f.raised_ts[1] == pd.Timestamp("2026-03-01 10:20:31.5")


def test_an_empty_answer_without_a_table_has_the_columns_of_the_document_when_it_is_given_and_none_otherwise():
    f = load_api_table(Client(page([])), "/orders", spec=SPEC)
    assert len(f) == 0 and list(f.columns) == COLUMNS and {c: str(t) for c, t in f.dtypes.items()}["po_key"] == "object"
    assert list(load_api_table(Client(page([])), "/orders").columns) == []


def test_an_empty_answer_with_the_document_has_typed_numbers_flags_and_timestamps_and_text_stays_object():
    f = load_api_table(Client(page([])), "/orders", spec=SPEC)
    got = {c: str(t) for c, t in f.dtypes.items()}
    assert got == {"po_key": "object", "ordered": "object", "stamp": "datetime64[ns]", "lines": "int64", "count": "int64", "total": "float64", "level": "float32", "rush": "bool", "done": "bool"}
    assert len(f.merge(pd.DataFrame({"po_key": ["PO-000001"]}), on="po_key")) == 0, "a merge with a column of text keys works"


@pytest.mark.parametrize("column, value, word", [("lines", "x", "a whole number"), ("lines", 1.5, "a whole number"), ("lines", True, "a whole number"), ("lines", 2**70, "a whole number"), ("count", {"a": 1}, "a whole number"),
                                                ("total", "x", "a number"), ("total", [1], "a number"), ("total", True, "a number"), ("level", "x", "a number"), ("rush", "yes", "true or false"), ("done", 1, "true or false"),
                                                ("stamp", "notadate", "a timestamp"), ("stamp", 5, "a timestamp"), ("stamp", "2026-13-45T00:00:00", "a timestamp")])
def test_a_value_that_is_not_of_the_kind_the_document_names_is_a_frame_error_that_names_the_column_and_the_value(column, value, word):
    with pytest.raises(FrameError, match=rf"Column {column} holds .*not {word}") as e:
        load_api_table(Client(page([order(1), order(2, **{column: value})])), "/orders", spec=SPEC)
    assert repr(value)[:20] in str(e.value) and "API document" in str(e.value)


def test_a_whole_number_that_the_json_gives_as_a_float_is_an_integer_and_a_null_is_a_missing_value():
    f = load_api_table(Client(page([order(1, count=3.0, lines=None, total=2), order(2, count=4, lines=5, total=None)])), "/orders", spec=SPEC)
    assert f["count"].tolist() == [3, 4] and str(f["count"].dtype) == "int64" and f["lines"].isna().tolist() == [True, False] and f["total"].isna().tolist() == [False, True]


def test_whatever_the_service_gives_in_the_columns_of_the_document_the_loader_returns_a_typed_frame_or_one_error_of_the_library():
    """Seeded fuzz: 1500 pages with random values (null, text, numbers, flags, lists, objects, timestamps, huge numbers) in every typed column. No raw ValueError, TypeError or OverflowError; a frame has
    the types of the document; the loader and the same values read twice agree."""
    import random

    from halvaro.core import HalvaroError
    rng = random.Random(20261130)
    pool = [None, "x", "", 1, 0, -1, 1.5, 2.0, True, False, [], {}, [1], "2026-01-31", "2026-01-31T10:20:30", "2026-01-31T10:20:30.123456", "2026-13-45T00:00:00", 2**70, float("inf"), 1e300]
    kinds = {"lines": {"Int64", "int64"}, "count": {"Int64", "int64"}, "total": {"float64"}, "level": {"float32"}, "rush": {"boolean", "bool"}, "done": {"boolean", "bool"}, "stamp": {"datetime64[ns]"}}
    frames = errors = 0
    for _ in range(1500):
        items = [{**order(n), **{c: rng.choice(pool) for c in rng.sample(list(kinds), rng.randint(0, len(kinds)))}} for n in range(1, rng.randint(1, 4))]
        try:
            f = load_api_table(Client(page(items)), "/orders", spec=SPEC)
        except HalvaroError:
            errors += 1
            continue
        frames += 1
        assert len(f) == len(items)
        for c, allowed in kinds.items():
            assert str(f[c].dtype) in allowed, (c, f[c].dtype, items)
    assert frames > 100 and errors > 100, (frames, errors)


# ---- found by a mutation run of the loader (three changes of apiload.py that no test noticed)
def test_a_short_page_that_still_has_a_cursor_stops_the_read_at_once_and_does_not_ask_again():
    c = Client(page([order(1)], "PO-000001"))
    with pytest.raises(ApiTruncated, match="fewer rows than limit") as e:
        load_api_table(c, "/orders", columns=["po_key"], limit=2)
    assert e.value.code == "paging_broken" and len(c.calls) == 1


def test_a_type_that_lists_null_first_is_read_by_its_other_member():
    props = {"po_key": {"type": "string"}, "lines": {"type": ["null", "integer"]}, "total": {"type": ["null", "number"]}}
    doc = {"paths": {"/orders": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"properties": {"items": {"type": "array", "items": {"properties": props}}}}}}}}}}}}
    f = load_api_table(Client(page([{"po_key": "PO-000001", "lines": 1, "total": 2.5}, {"po_key": "PO-000002", "lines": None, "total": None}])), "/orders", spec=doc)
    assert str(f.lines.dtype) == "Int64" and str(f.total.dtype) == "float64"


def test_the_default_columns_of_a_table_are_in_the_order_of_the_rows_not_the_sorted_order_of_the_snapshot():
    from halvaro.core import snapshot
    names = sorted(c.rsplit(".", 1)[1] for c in snapshot.load()["columns"] if c.startswith("hr.employee.") and c.rsplit(".", 1)[1] not in {x.rsplit(".", 1)[1] for x in snapshot.load()["restricted_columns"]})
    row = {n: f"{n}-x" for n in reversed(names)}
    got = load_api_table(Client(page([row])), "/employees", table="hr.employee")
    assert list(got.columns) == list(reversed(names)) and list(got.columns) != names


def test_a_path_that_fits_a_fixed_path_and_a_path_with_a_placeholder_is_read_with_the_fixed_one():
    def op(columns):
        return {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"properties": {"items": {"type": "array", "items": {"properties": columns}}}}}}}}}}
    doc = {"paths": {"/projects/{id}": op({"prj_key": {"type": "string"}}), "/projects/comparable": op({"prj_key": {"type": "string"}, "n": {"type": "integer"}})}}
    f = load_api_table(Client(page([])), "/projects/comparable", spec=doc)
    assert list(f.columns) == ["prj_key", "n"]
    assert list(load_api_table(Client(page([])), "/projects/PRJ-000001", spec=doc).columns) == ["prj_key"]


# ---- found by a mutation run of the base loader (five changes that no test noticed)
def test_the_wait_after_a_retry_after_of_900_seconds_is_exactly_the_longest_wait_and_a_negative_retry_after_is_not_used():
    waits = []
    c = Client(Resp(429, {"code": "rate_limited"}, {"Retry-After": "900"}), Resp(429, {"code": "rate_limited"}, {"Retry-After": "-0.5"}), page([order(1)]))
    load_api_table(c, "/orders", columns=["po_key"], sleep=waits.append)
    assert waits == [30.0, 1.0], "the cap is 30 s; a negative value falls back to the growing wait of the attempt (0.5 s, then 1 s)"


def test_the_default_limit_of_pages_is_1000_and_the_loader_stops_there_with_the_count():
    def answer(path, p):
        n = int(p["cursor"][3:]) + 1 if "cursor" in p else 1
        return page([order(n)] * 200, f"PO-{n}")
    c = Client(answer)
    with pytest.raises(ApiTruncated, match=r"after 1000 pages \(200000 rows\)") as e:
        load_api_table(c, "/orders", columns=["po_key"])
    assert e.value.code == "too_many_pages" and len(c.calls) == 1000


def test_items_that_are_not_records_are_refused_even_when_they_are_lists():
    with pytest.raises(ApiTruncated, match="not records") as e:
        load_api_table(Client(page([["PO-000001", 1]])), "/orders")
    assert e.value.code == "not_records"


def test_a_key_is_put_into_the_path_as_it_was_given():
    c = Client(Resp(200, {"team_key": "TEAM-001"}))
    load_api_records(c, "/teams/{key}", [" TEAM-001"], columns=["team_key"])
    assert c.calls[0][0] == "/teams/ TEAM-001"
