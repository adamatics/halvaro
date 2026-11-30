"""The API loader of halvaro-core (halvaro.core.apiload): paging, the order of rows, the retry rule and one defined answer for each error of the seam. Synthetic responses only, no network."""
import datetime as dt
import doctest

import pandas as pd
import pytest
from halvaro import core
from halvaro.core import (
    ApiBadRequest,
    ApiError,
    ApiNotFound,
    ApiRefused,
    ApiTruncated,
    ApiUnavailable,
    FrameError,
    HalvaroError,
    RestrictedColumnRefusal,
    apiload,
)
from halvaro.core.apiload import load_api_records, load_api_table


class Resp:
    def __init__(self, status=200, body=None, headers=None, text_body=False):
        self.status_code, self._body, self.headers, self._text = status, body, headers or {}, text_body

    def json(self):
        if self._text:
            raise ValueError("not json")
        return self._body


class Client:
    """Answers from a list of responses (one per call, the last repeats) and records the calls."""

    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        return self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]


def page(items, nxt=None):
    return Resp(200, {"items": items, "next_cursor": nxt})


def rows(n, start=1):
    return [{"emp_key": f"EMP-{i:06d}", "hire_date": "2020-01-15" if i % 2 else None} for i in range(start, start + n)]


def test_pages_are_put_together_in_the_order_of_the_api_and_the_cursor_is_sent():
    """Oracle of halvaro.core.apiload.load_api_table: three pages of two rows, put together in the order of the API, with the cursor of each page sent as asked."""
    c = Client(page(rows(2), "EMP-000002"), page(rows(2, 3), "EMP-000004"), page(rows(1, 5)))
    f = load_api_table(c, "/employees", {"username": "a.b"}, columns=["emp_key", "hire_date"], limit=2)
    assert f["emp_key"].tolist() == [f"EMP-00000{i}" for i in range(1, 6)] and list(f.index) == list(range(5))
    assert [p for _, p in c.calls] == [{"username": "a.b", "limit": 2}, {"username": "a.b", "limit": 2, "cursor": "EMP-000002"}, {"username": "a.b", "limit": 2, "cursor": "EMP-000004"}]


def test_dates_become_dates_and_an_empty_date_is_none_and_the_frame_has_no_time_of_the_load():
    f = load_api_table(Client(page(rows(2))), "/employees", columns=["emp_key", "hire_date"], dates=["hire_date"])
    assert f["hire_date"].tolist() == [dt.date(2020, 1, 15), None]
    assert list(f.columns) == ["emp_key", "hire_date"] and not f.attrs


def test_an_empty_list_gives_an_empty_frame_with_the_columns():
    f = load_api_table(Client(page([])), "/allocations", columns=["alc_key", "start"], dates=["start"])
    assert f.empty and list(f.columns) == ["alc_key", "start"]


def test_the_columns_default_to_the_snapshot_without_restricted_columns():
    f = load_api_table(Client(page([])), "/employees/EMP-000001/terms", table="hr.employment_term")
    assert "base_salary" not in f.columns and {"emp_key", "valid_from", "fte"} <= set(f.columns)


def test_a_restricted_column_in_the_answer_is_refused_and_one_asked_for_too():
    leak = [{"emp_key": "EMP-000001", "valid_from": "2020-01-01", "base_salary": 1.0}]
    with pytest.raises(RestrictedColumnRefusal, match="base_salary"):
        load_api_table(Client(page(leak)), "/employees/EMP-000001/terms", table="hr.employment_term", columns=["emp_key", "valid_from"])
    with pytest.raises(RestrictedColumnRefusal, match="base_salary"):
        load_api_table(Client(page([])), "/x", table="hr.employment_term", columns=["emp_key", "base_salary"])


@pytest.mark.parametrize("status,error,word", [(404, ApiNotFound, "no such record"), (400, ApiBadRequest, "refused a value"), (422, ApiBadRequest, "refused a value"),
                                               (401, ApiRefused, "did not accept"), (403, ApiRefused, "did not accept")])
def test_a_final_answer_is_one_call_and_a_typed_error_that_names_the_value_and_the_advice(status, error, word):
    body = {"code": "bad_date", "detail": "from must be a date, got '31-12-2025'.", "try": "Pass from as YYYY-MM-DD."}
    c = Client(Resp(status, body))
    with pytest.raises(error) as e:
        load_api_table(c, "/allocations", {"from": "31-12-2025"}, columns=["alc_key"])
    msg = str(e.value)
    assert word in msg and "from='31-12-2025'" in msg and "Pass from as YYYY-MM-DD." in msg and len(c.calls) == 1
    assert e.value.status == status and e.value.code == "bad_date" and isinstance(e.value, ApiError) and isinstance(e.value, HalvaroError)


def test_a_404_without_a_problem_body_still_says_what_to_do():
    with pytest.raises(ApiNotFound, match="Check the key"):
        load_api_table(Client(Resp(404, None, text_body=True)), "/employees/EMP-999999/terms", columns=["emp_key"])


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_a_busy_api_is_tried_again_with_a_growing_wait_and_then_raised(status):
    waits, c = [], Client(Resp(status, {"code": "busy"}))
    with pytest.raises(ApiUnavailable, match=f"{status} on each of 3 calls"):
        load_api_table(c, "/employees", columns=["emp_key"], sleep=waits.append)
    assert len(c.calls) == 3 and waits == [0.5, 1.0]


def test_a_retry_that_works_gives_the_frame_and_retry_after_is_honoured_up_to_the_limit():
    waits = []
    c = Client(Resp(503, {}, {"Retry-After": "2"}), Resp(429, {}, {"retry-after": "9999"}), page(rows(1)))
    f = load_api_table(c, "/employees", columns=["emp_key"], sleep=waits.append)
    assert len(f) == 1 and waits == [2.0, apiload.LONGEST_WAIT]


def test_attempts_one_means_no_retry_and_a_500_is_never_tried_again():
    waits, c = [], Client(Resp(503, {}))
    with pytest.raises(ApiUnavailable):
        load_api_table(c, "/employees", columns=["emp_key"], attempts=1, sleep=waits.append)
    assert len(c.calls) == 1 and waits == []
    c = Client(Resp(500, {"code": "internal_error"}))
    with pytest.raises(ApiError, match="does not handle") as e:
        load_api_table(c, "/employees", columns=["emp_key"], sleep=waits.append)
    assert len(c.calls) == 1 and not isinstance(e.value, ApiUnavailable)


@pytest.mark.parametrize("body", [None, [], {"items": []}, {"next_cursor": None}, {"items": "x", "next_cursor": None}, {"items": [], "next_cursor": 5}])
def test_an_answer_that_is_not_a_page_is_truncated(body):
    with pytest.raises(ApiTruncated):
        load_api_table(Client(Resp(200, body)), "/employees", columns=["emp_key"])


def test_a_body_that_is_not_json_is_truncated():
    with pytest.raises(ApiTruncated, match="not JSON"):
        load_api_table(Client(Resp(200, text_body=True)), "/employees", columns=["emp_key"])


def test_paging_that_cannot_be_trusted_is_truncated_not_a_smaller_frame():
    with pytest.raises(ApiTruncated, match="no rows"):
        load_api_table(Client(page([], "EMP-000001")), "/employees", columns=["emp_key"], limit=2)
    with pytest.raises(ApiTruncated, match="fewer rows than limit"):
        load_api_table(Client(page(rows(1), "EMP-000001")), "/employees", columns=["emp_key"], limit=2)
    with pytest.raises(ApiTruncated, match="given before"):
        load_api_table(Client(page(rows(2), "EMP-000002"), page(rows(2, 3), "EMP-000002")), "/employees", columns=["emp_key"], limit=2)
    with pytest.raises(ApiTruncated, match="after 2 pages"):
        load_api_table(Client(page(rows(1), "a"), page(rows(1), "b"), page(rows(1), "c")), "/employees", columns=["emp_key"], limit=1, max_pages=2)


def test_a_missing_column_and_a_bad_date_are_frame_errors_that_name_the_column():
    with pytest.raises(FrameError, match="without column fte"):
        load_api_table(Client(page(rows(1))), "/employees", columns=["emp_key", "fte"])
    with pytest.raises(FrameError, match="hire_date holds 'soon'"):
        load_api_table(Client(page([{"hire_date": "soon"}])), "/employees", columns=["hire_date"], dates=["hire_date"])
    with pytest.raises(FrameError, match="not in the frame"):
        load_api_table(Client(page(rows(1))), "/employees", columns=["emp_key"], dates=["nope"])


@pytest.mark.parametrize("kw", [{"limit": 0}, {"limit": 201}, {"attempts": 0}, {"max_pages": 0}])
def test_a_wrong_loader_option_is_refused_before_any_call(kw):
    c = Client(page([]))
    with pytest.raises(ApiBadRequest):
        load_api_table(c, "/employees", columns=["emp_key"], **kw)
    assert c.calls == []


def test_an_unknown_table_names_the_fix():
    with pytest.raises(FrameError, match="not in the snapshot"):
        load_api_table(Client(page([])), "/x", table="hr.nothing")


def test_the_example_of_the_docstring_runs():
    assert doctest.run_docstring_examples(load_api_table, {}, name="load_api_table", verbose=False) is None
    r = doctest.DocTestRunner(verbose=False)
    r.run(doctest.DocTestParser().get_doctest(load_api_table.__doc__, {}, "load_api_table", None, 0))
    assert r.failures == 0 and r.tries >= 3


def test_the_error_classes_are_exported_and_the_function_is_registered():
    assert core.ApiNotFound.__mro__[1] is core.ApiError and hasattr(load_api_table, "__halvaro__")


def test_records_by_key_give_one_row_for_each_key_and_an_unknown_key_is_named():
    """Oracle of halvaro.core.apiload.load_api_records: one row per key in the order of the keys, an unknown key named in the error."""
    class ByKey:
        def __init__(self):
            self.calls = []

        def get(self, path, params=None):
            self.calls.append(path)
            key = path.rsplit("/", 1)[1]
            if key == "TEAM-999":
                return Resp(404, {"code": "not_found", "detail": "No team with key TEAM-999.", "try": "Check the key."})
            return Resp(200, {"team_key": key, "name": "Team " + key, "dep_key": "DEP-01"})
    c = ByKey()
    f = load_api_records(c, "/teams/{key}", ["TEAM-002", "TEAM-001"], columns=["team_key", "name"])
    assert f["team_key"].tolist() == ["TEAM-002", "TEAM-001"] and list(f.columns) == ["team_key", "name"] and c.calls == ["/teams/TEAM-002", "/teams/TEAM-001"]
    with pytest.raises(ApiNotFound, match="TEAM-999"):
        load_api_records(c, "/teams/{key}", ["TEAM-001", "TEAM-999"], columns=["team_key"])
    assert load_api_records(c, "/teams/{key}", [], table="hr.team").empty
    with pytest.raises(ApiTruncated, match="not with one record"):
        load_api_records(Client(page([])), "/teams/{key}", ["TEAM-001"], columns=["team_key"])
    with pytest.raises(ApiBadRequest, match="no {key}"):
        load_api_records(c, "/teams", ["TEAM-001"], columns=["team_key"])


def test_a_list_per_key_puts_the_lists_one_after_the_other_in_the_order_of_the_keys():
    def reply(path, params):
        key = path.split("/")[2]
        return page([{"emp_key": key, "n": i} for i in range(2)])
    class PerKey:
        def get(self, path, params=None):
            return reply(path, params)
    f = load_api_table(PerKey(), "/employees/{key}/terms", columns=["emp_key", "n"], keys=["EMP-000002", "EMP-000001"])
    assert f["emp_key"].tolist() == ["EMP-000002"] * 2 + ["EMP-000001"] * 2
    with pytest.raises(ApiBadRequest, match="no {key}"):
        load_api_table(PerKey(), "/employees", columns=["emp_key"], keys=["EMP-000001"])


def test_the_data_date_comes_from_the_header_and_a_missing_header_is_said():
    """Oracle of halvaro.core.apiload.api_data_date: the date of X-Data-Date, a missing or bad header as a typed error, the retry rule of the loader."""
    from halvaro.core import api_data_date
    assert api_data_date(Client(Resp(200, {}, {"X-Data-Date": "2026-11-30"}))) == dt.date(2026, 11, 30)
    assert api_data_date(Client(Resp(200, {}, {"x-data-date": "2026-11-30"}))) == dt.date(2026, 11, 30)
    with pytest.raises(ApiUnavailable, match="without X-Data-Date"):
        api_data_date(Client(Resp(200, {}, {})))
    with pytest.raises(ApiTruncated, match="not a date"):
        api_data_date(Client(Resp(200, {}, {"X-Data-Date": "soon"})))
    waits = []
    assert api_data_date(Client(Resp(503, {}), Resp(200, {}, {"X-Data-Date": "2026-01-02"})), sleep=waits.append) == dt.date(2026, 1, 2) and waits == [0.5]
    with pytest.raises(ApiRefused):
        api_data_date(Client(Resp(401, {"code": "unauthorized"})))


def test_no_attempt_at_all_is_refused_before_any_call_for_the_data_date_too():
    from halvaro.core import api_data_date
    c = Client(Resp(200, {}, {"X-Data-Date": "2026-11-30"}))
    with pytest.raises(ApiBadRequest, match="attempts must be at least 1"):
        api_data_date(c, attempts=0)
    assert c.calls == []

class Down:
    """A client whose calls fail with the given errors in turn (the last one repeats)."""

    def __init__(self, *errors, then=None):
        self.errors, self.then, self.calls = list(errors), then, 0

    def get(self, path, params=None):
        self.calls += 1
        if self.calls <= len(self.errors):
            raise self.errors[self.calls - 1]
        if self.then is not None:
            return self.then
        raise self.errors[-1]


class TransportError(Exception):
    """Same name as the base class of the transport errors of httpx."""


def test_a_call_that_gets_no_answer_is_tried_again_with_the_waits_and_then_raised_as_unavailable():
    waits, c = [], Down(ConnectionRefusedError("refused"))
    with pytest.raises(ApiUnavailable, match="no answer on each of 3 calls: ConnectionRefusedError: refused") as e:
        load_api_table(c, "/employees", {"username": "a.b"}, columns=["emp_key"], sleep=waits.append)
    assert c.calls == 3 and waits == [0.5, 1.0] and e.value.status == 0 and e.value.code == "no_answer" and "username='a.b'" in str(e.value)


@pytest.mark.parametrize("error", [TimeoutError("slow"), OSError("reset"), TransportError("dropped")])
def test_a_transport_failure_that_goes_away_gives_the_frame(error):
    c = Down(error, then=page(rows(1)))
    f = load_api_table(c, "/employees", columns=["emp_key"], sleep=lambda s: None)
    assert f["emp_key"].tolist() == ["EMP-000001"] and c.calls == 2


@pytest.mark.parametrize("error", [TypeError("a bug of the caller"), KeyError("k"), ValueError("v")])
def test_a_programming_error_is_never_tried_again_or_hidden(error):
    c = Down(error)
    with pytest.raises(type(error)):
        load_api_table(c, "/employees", columns=["emp_key"], sleep=lambda s: None)
    assert c.calls == 1


def test_a_report_that_answers_all_its_rows_at_once_is_read_in_one_call_without_limit_and_cursor():
    body = Resp(200, {"as_of": "2026-11-30", "minimum_group_size": 8, "items": [{"dep_key": "DEP-03", "headcount": 35}, {"dep_key": "DEP-05", "headcount": 12}]})
    c = Client(body)
    f = load_api_table(c, "/pay-statistics", {"dep_key": "DEP-03"}, columns=["dep_key", "headcount"], paged=False)
    assert f["headcount"].tolist() == [35, 12] and c.calls == [("/pay-statistics", {"dep_key": "DEP-03"})]
    assert load_api_table(Client(Resp(200, {"items": []})), "/x", columns=["a"], paged=False).empty


@pytest.mark.parametrize("body", [{"as_of": "2026-11-30"}, {"items": "x"}, {"items": [1]}, [], None])
def test_a_report_answer_without_a_list_of_records_is_truncated_and_a_page_is_not_a_report(body):
    with pytest.raises(ApiTruncated):
        load_api_table(Client(Resp(200, body)), "/pay-statistics", columns=["a"], paged=False)
    with pytest.raises(ApiTruncated, match="without a page"):
        load_api_table(Client(Resp(200, {"items": []})), "/pay-statistics", columns=["a"])


def test_a_report_with_a_restricted_column_in_its_rows_is_refused_and_errors_are_the_same_as_for_a_page():
    with pytest.raises(RestrictedColumnRefusal, match="base_salary"):
        load_api_table(Client(Resp(200, {"items": [{"emp_key": "EMP-000001", "base_salary": 1}]})), "/x", table="hr.employment_term", columns=["emp_key"], paged=False)
    with pytest.raises(ApiBadRequest, match="refused a value"):
        load_api_table(Client(Resp(400, {"code": "bad_key", "detail": "dep_key is no key", "try": "Pass DEP-03."})), "/pay-statistics", {"dep_key": "x"}, columns=["a"], paged=False)
    waits = []
    with pytest.raises(ApiUnavailable):
        load_api_table(Client(Resp(503, {})), "/pay-statistics", columns=["a"], paged=False, sleep=waits.append)
    assert waits == [0.5, 1.0]


# ---- fuzz: whatever the service answers, the loader returns a frame or raises one of its own errors, and never calls more than it may ----------------------
def _random_answer(rng):
    kind = rng.choice(["page", "page", "page", "last", "empty", "status", "junk", "no_json", "bad_cursor", "extra", "no_items", "restricted"])
    row = lambda i: {"emp_key": f"EMP-{i:06d}", "hire_date": rng.choice(["2020-01-01", None, "soon"])}
    if kind == "status":
        return Resp(rng.choice([400, 401, 403, 404, 422, 429, 500, 502, 503, 504, 301, 204]), rng.choice([{"code": "x", "detail": "d", "try": "t"}, None, [], "text"]), rng.choice([{}, {"Retry-After": "1"}, {"Retry-After": "soon"}]))
    if kind == "junk":
        return Resp(200, rng.choice([None, [], "x", 3, {"items": 3}, {"next_cursor": None}, {"items": [1, 2], "next_cursor": None}]))
    if kind == "no_json":
        return Resp(200, text_body=True)
    if kind == "bad_cursor":
        return page([row(1)], rng.choice([3, ["a"], ""]))
    if kind == "no_items":
        return Resp(200, {"next_cursor": "EMP-000001"})
    if kind == "restricted":
        return page([{**row(1), "base_salary": 5}])
    if kind == "empty":
        return page([], rng.choice([None, "EMP-000009"]))
    if kind == "extra":
        return page([{**row(i), "new_field": i} for i in range(1, 4)], None)
    n = 3 if kind == "page" else rng.randint(0, 2)
    return page([row(i) for i in range(1, n + 1)], f"EMP-{rng.randint(1, 5):06d}" if kind == "page" else None)


def test_whatever_the_service_answers_the_loader_returns_a_frame_or_one_of_its_own_errors_within_its_call_budget():
    import random

    from halvaro.core import FrameError, HalvaroError
    rng = random.Random(2026)
    outcomes = {"frame": 0, "error": 0}
    for trial in range(1500):
        answers = [_random_answer(rng) for _ in range(rng.randint(1, 12))]
        client, waits = Client(*answers), []
        try:
            frame = load_api_table(client, "/employees", columns=["emp_key", "hire_date"], dates=["hire_date"], table="hr.employee" if trial % 3 == 0 else None, limit=3, max_pages=6, attempts=3, sleep=waits.append)
        except (HalvaroError, FrameError):
            outcomes["error"] += 1
        else:
            outcomes["frame"] += 1
            assert list(frame.columns) == ["emp_key", "hire_date"] or trial % 3 == 0
        assert len(client.calls) <= 6 * 3, f"trial {trial}: {len(client.calls)} calls; pages times attempts is the most the loader may call"
        assert all(0 < w <= apiload.LONGEST_WAIT for w in waits)
    assert outcomes["frame"] > 100 and outcomes["error"] > 100, outcomes


def test_an_empty_answer_gives_object_columns_so_that_a_merge_with_a_key_column_of_text_works():
    for kw in ({"columns": ["emp_key", "days"]}, {"table": "hr.leave_record"}):
        empty = load_api_table(Client(page([])), "/leave-records", **kw)
        assert empty.empty and all(dtype == object for dtype in empty.dtypes), empty.dtypes.to_dict()
        text_keys = pd.DataFrame({"emp_key": ["EMP-000001"], "x": [1]})
        assert len(text_keys.merge(empty[["emp_key"]], on="emp_key", how="left")) == 1
        assert len(text_keys.merge(empty[["emp_key"]], on="emp_key", how="inner")) == 0
    report = load_api_table(Client(Resp(200, {"items": []})), "/pay-statistics", columns=["dep_key"], paged=False)
    assert report["dep_key"].dtype == object
