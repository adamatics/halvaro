"""The one way to get a frame from a Halvaro API: pages of a list operation, put together in the order of the API, with a defined answer for every error of the seam. No network of its own: the caller passes the client."""
from __future__ import annotations

import datetime as dt
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

import pandas as pd

from . import snapshot
from .errors import (
    ApiBadRequest,
    ApiError,
    ApiNotFound,
    ApiRefused,
    ApiTruncated,
    ApiUnavailable,
    FrameError,
    RestrictedColumnRefusal,
)
from .registry import function

PAGE_WIDE_MAX = 1000          # a page may be longer than the limit (it never ends inside a run of one cursor value), but never longer than this
PAGE_SIZE = 200               # the largest page the Halvaro APIs give (limit 200); the fewest calls
MAX_PAGES = 1000              # a list of more than 200 000 rows is not read in one call: narrow it with a filter
ATTEMPTS = 3                  # one call and at most two more after a 429, 502, 503 or 504; never a retry after any other answer
FIRST_WAIT, LONGEST_WAIT = 0.5, 30.0     # seconds: 0.5, 1.0, 2.0 ... and never above 30; a Retry-After header is honoured up to the same limit
_RETRY = frozenset({429, 502, 503, 504})
_TIMESTAMP = "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"


def _problem(response: Any) -> tuple[str, str, str]:
    """(code, detail, try) of a problem body; empty strings when the body is not one."""
    try:
        body = response.json()
    except Exception:  # noqa: BLE001  (a body that is not JSON)
        return "", "", ""
    if not isinstance(body, dict):
        return "", "", ""
    return str(body.get("code") or ""), str(body.get("detail") or ""), str(body.get("try") or "")


def _wait(response: Any, attempt: int) -> float:
    asked = (getattr(response, "headers", None) or {}).get("retry-after") or (getattr(response, "headers", None) or {}).get("Retry-After")
    try:
        if asked is not None and float(asked) >= 0:
            return min(float(asked), LONGEST_WAIT)
    except (TypeError, ValueError):
        pass
    return float(min(FIRST_WAIT * 2.0 ** attempt, LONGEST_WAIT))


_TRANSPORT = frozenset({"TransportError", "TimeoutException", "NetworkError", "ConnectionError", "Timeout"})      # the base classes of httpx and requests for a call that got no answer


def _no_answer(error: BaseException) -> bool:
    """True when the client failed to get any answer (refused or dropped connection, timeout): an OSError or TimeoutError, or a class of httpx or requests that says so. A programming error is not one."""
    return isinstance(error, (OSError, TimeoutError)) or any(c.__name__ in _TRANSPORT for c in type(error).__mro__)


def _get(client: Any, path: str, params: Mapping[str, Any], attempts: int, sleep: Callable[[float], None]) -> Any:
    """One call with the retry rule: 429, 502, 503, 504 and a call that got no answer are tried again after a growing wait, nothing else is; the last failure is raised as ApiUnavailable."""
    for attempt in range(attempts):
        try:
            response = client.get(path, params=dict(params))
        except Exception as e:
            if not _no_answer(e):
                raise
            if attempt + 1 < attempts:
                sleep(_wait(None, attempt))
                continue
            given = ", ".join(f"{k}={v!r}" for k, v in sorted(params.items()) if k not in ("limit", "cursor")) or "no filter"
            raise ApiUnavailable(f"GET {path} ({given}) got no answer on each of {attempt + 1} calls: {type(e).__name__}: {str(e)[:120]}. Check the address and the network of the client, then try again later.",
                                 status=0, code="no_answer", path=path, value=dict(params)) from e
        status = int(response.status_code)
        if status == 200:
            return response
        if status in _RETRY and attempt + 1 < attempts:
            sleep(_wait(response, attempt))
            continue
        _raise(response, status, path, params, attempt + 1)
    raise AssertionError("unreachable")  # pragma: no cover


def _raise(response: Any, status: int, path: str, params: Mapping[str, Any], calls: int) -> None:
    code, detail, advice = _problem(response)
    said = f" The API says: {detail}" if detail else ""
    todo = f" {advice}" if advice else ""
    given = ", ".join(f"{k}={v!r}" for k, v in sorted(params.items()) if k not in ("limit", "cursor")) or "no filter"
    where = f"GET {path} ({given})"
    kw: dict[str, Any] = {"status": status, "code": code or str(status), "path": path, "value": dict(params)}
    if status == 404:
        raise ApiNotFound(f"{where} answered 404: the API has no such record or operation.{said}{todo or ' Check the key and the path, or list the records first.'}", **kw)
    if status in (400, 422):
        raise ApiBadRequest(f"{where} answered {status}: the API refused a value.{said}{todo or ' Fix the value named above; the call is not tried again.'}", **kw)
    if status in (401, 403) or 300 <= status < 400:
        what = "the API did not accept the caller" if status in (401, 403) else "the API sent the caller to another address (a sign-in page): the caller is not signed in"
        raise ApiRefused(f"{where} answered {status}: {what}.{said}{todo or ' Check the token and that it may read this source; the call is not tried again.'}", **kw)
    if status in _RETRY:
        raise ApiUnavailable(f"{where} answered {status} on each of {calls} calls.{said}{todo or ' Try again later; the loader never calls faster than its waits.'}", **kw)
    raise ApiError(f"{where} answered {status}, which the loader does not handle.{said}{todo or ' Read the API documents for this status.'}", **kw)


def _items(response: Any, path: str, params: Mapping[str, Any]) -> tuple[list[Any], str | None]:
    where = f"GET {path}"
    try:
        body = response.json()
    except Exception as e:
        raise ApiTruncated(f"{where} answered 200 with a body that is not JSON, so the page is cut off or not from the API. Call again; if it repeats, report the path.", status=200, code="not_json", path=path, value=dict(params)) from e
    if not isinstance(body, dict) or not isinstance(body.get("items"), list) or "next_cursor" not in body:
        shown = sorted(body) if isinstance(body, dict) else type(body).__name__
        raise ApiTruncated(f"{where} answered 200 without a page: items and next_cursor are needed, the answer has {shown}. Check the path is a list operation; an operation that answers all its rows at once (a report) needs paged=False.", status=200, code="not_a_page", path=path, value=dict(params))
    nxt = body["next_cursor"]
    if nxt is not None and not isinstance(nxt, str):
        raise ApiTruncated(f"{where} gave next_cursor {nxt!r}, which is not text or null.", status=200, code="bad_cursor", path=path, value=nxt)
    return body["items"], nxt


def _date(value: Any, column: str) -> Any:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError as e:
        raise FrameError(f"Column {column} holds {value!r}, which is not a date like 2026-01-31. The API gives dates as text; check the column in the API document.") from e


def _rows_of(client: Any, path: str, query: Mapping[str, Any], restricted: set[str], limit: int, max_pages: int, attempts: int, sleep: Callable[[float], None]) -> list[dict[str, Any]]:
    """Every row of one list path: the pages put together, with the checks of the page contract."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursor: str | None = None
    for page_no in range(1, max_pages + 1):
        page = {**query, "limit": limit, **({"cursor": cursor} if cursor is not None else {})}
        items, cursor = _items(_get(client, path, page, attempts, sleep), path, page)
        if not all(isinstance(i, dict) for i in items):
            raise ApiTruncated(f"GET {path} gave items that are not records on page {page_no}.", status=200, code="not_records", path=path, value=page)
        leak = sorted({k for i in items for k in i} & restricted)
        if leak:
            raise RestrictedColumnRefusal(leak[0], "api", "day1")
        if len(items) > PAGE_WIDE_MAX:
            raise ApiTruncated(f"GET {path} gave {len(items)} rows on page {page_no}; a page holds at most {PAGE_WIDE_MAX} (the limit, or the whole run of one cursor value). The service does not keep its rule; check the base address.",
                               status=200, code="page_too_long", path=path, value=len(items))
        rows.extend(items)
        if cursor is None:
            return rows
        if not items or len(items) < limit or cursor in seen:
            why = "no rows" if not items else "fewer rows than limit" if len(items) < limit else "a cursor that was given before"
            raise ApiTruncated(f"GET {path} gave next_cursor {cursor!r} with {why} on page {page_no} (after {len(rows)} rows), so the paging cannot be trusted. Call again; if it repeats, narrow the call with a filter.",
                               status=200, code="paging_broken", path=path, value=cursor)
        seen.add(cursor)
    raise ApiTruncated(f"GET {path} still has pages after {max_pages} pages ({len(rows)} rows). Narrow the call with a filter, or raise max_pages.", status=200, code="too_many_pages", path=path, value=cursor)


def _report_rows(client: Any, path: str, query: Mapping[str, Any], restricted: set[str], attempts: int, sleep: Callable[[float], None]) -> list[dict[str, Any]]:
    """The rows of an operation that answers all its rows in one answer (a report such as /pay-statistics): one call, no limit and no cursor sent, `items` needed, other fields of the answer left out."""
    response = _get(client, path, dict(query), attempts, sleep)
    try:
        body = response.json()
    except Exception as e:
        raise ApiTruncated(f"GET {path} answered 200 with a body that is not JSON, so the answer is cut off or not from the API. Call again; if it repeats, report the path.", status=200, code="not_json", path=path, value=dict(query)) from e
    if not isinstance(body, dict) or not isinstance(body.get("items"), list) or not all(isinstance(i, dict) for i in body["items"]):
        raise ApiTruncated(f"GET {path} answered 200 without a list of records in items (it has {sorted(body) if isinstance(body, dict) else type(body).__name__}). Check the path is an operation that lists rows.", status=200, code="not_a_report", path=path, value=dict(query))
    leak = sorted({k for i in body["items"] for k in i} & restricted)
    if leak:
        raise RestrictedColumnRefusal(leak[0], "api", "day1")
    return list(body["items"])


def _setup(table: str | None, columns: Sequence[str] | None, limit: int, max_pages: int, attempts: int, path: str) -> tuple[list[str] | None, set[str]]:
    if not 1 <= int(limit) <= 200:
        raise ApiBadRequest(f"limit must be a whole number from 1 to 200, got {limit!r}. Pass a limit in that range; the Halvaro APIs refuse more.", status=400, code="bad_limit", path=path, value=limit)
    if int(attempts) < 1 or int(max_pages) < 1:
        raise ApiBadRequest(f"attempts and max_pages must be at least 1, got attempts={attempts!r} and max_pages={max_pages!r}.", status=400, code="bad_loader_option", path=path, value=(attempts, max_pages))
    restricted: set[str] = set()
    expected: list[str] | None = list(columns) if columns is not None else None
    if table is not None:
        snap = snapshot.load()
        known = [c for c in snap["columns"] if c.startswith(table + ".")]
        if not known:
            raise FrameError(f"Table {table!r} is not in the snapshot. Pass a table such as hr.employee, or leave table out.")
        restricted = {c.rsplit(".", 1)[1] for c in snap["restricted_columns"] if c.startswith(table + ".")}
        if expected is None:
            expected = [c.rsplit(".", 1)[1] for c in known if c.rsplit(".", 1)[1] not in restricted]
        asked = restricted & set(expected)
        if asked:
            raise RestrictedColumnRefusal(min(asked), "api", "day1")
    else:      # no table named: a column of the answer that is restricted in any table is refused (an API never returns one)
        restricted = {c.rsplit(".", 1)[1] for c in snapshot.load()["restricted_columns"]}
    return expected, restricted


def _frame(rows: list[dict[str, Any]], expected: list[str] | None, dates: Iterable[str], path: str, by_rows: bool = False) -> pd.DataFrame:
    if expected is not None and by_rows and rows:      # default columns of a table: the order of the API (the order of the source), not the sorted order of the snapshot
        first = [k for k in rows[0] if k in set(expected)]
        expected = first + [c for c in expected if c not in first]
    if expected is None:
        expected = list(rows[0]) if rows else []
    short = sorted({c for c in expected for i in rows if c not in i})
    if short:
        raise FrameError(f"GET {path} gave rows without column {short[0]}. The columns asked for are {expected}; check the column names against the API document.")
    if rows:
        frame = pd.DataFrame({c: [i[c] for i in rows] for c in expected}, columns=expected)
    else:      # no row says the type: object, as the empty frames of the release; a float64 column of no rows fails in a merge with a key column of text
        frame = pd.DataFrame({c: pd.Series([], dtype=object) for c in expected}, columns=expected)
    for c in dates:
        if c not in frame.columns:
            raise FrameError(f"Column {c} is named as a date but is not in the frame ({expected}).")
        frame[c] = pd.Series([_date(v, c) for v in frame[c]], dtype="object", index=frame.index)
    return frame.reset_index(drop=True)


def _resolve(spec: Mapping[str, Any], node: Any) -> Any:
    seen = 0
    while isinstance(node, dict) and "$ref" in node:
        seen += 1
        if seen > 20:
            raise FrameError("The API document has a $ref loop; check the document.")
        cur: Any = spec
        for part in str(node["$ref"]).lstrip("#/").split("/"):
            cur = cur[part]
        node = cur
    return node


def _operation(spec: Mapping[str, Any], path: str) -> dict[str, Any]:
    """The GET operation of the document whose path has the shape of `path` (a filled in key or a {key} matches {name}); the one with the fewest placeholders wins."""
    paths = spec.get("paths") if isinstance(spec, Mapping) else None
    if not isinstance(paths, Mapping):
        raise FrameError("spec is not an OpenAPI document (it has no paths). Pass the document the service gives at /openapi.yaml, read with yaml.safe_load.")
    hits = [t for t in paths if "get" in (paths[t] or {}) and re.fullmatch(re.sub(r"\\\{[^/}]+\\\}", "[^/]+", re.escape(t)), path)]
    if not hits:
        raise ApiBadRequest(f"The API document has no GET operation like {path!r}. Check the path against the document; the call is not sent.", status=400, code="unknown_path", path=path, value=path)
    return dict(paths[min(hits, key=lambda t: (t.count("{"), t))]["get"])


def _query_names(spec: Mapping[str, Any], op: Mapping[str, Any], path: str) -> set[str]:
    names = {"limit", "cursor"}
    for prm in op.get("parameters", []):
        prm = _resolve(spec, prm)
        if isinstance(prm, dict) and prm.get("in") == "query":
            names.add(str(prm["name"]))
    return names


def _kinds(spec: Mapping[str, Any], op: Mapping[str, Any], record: bool) -> dict[str, str]:
    """The kind of each column of the answer: date, datetime, int, float, float32, bool or str, in the order of the document. A page or a report has the records in items, a get by key is the record."""
    try:
        node = _resolve(spec, op["responses"]["200"]["content"]["application/json"]["schema"])
        if not record:
            node = _resolve(spec, node["properties"]["items"]["items"])
        props = node["properties"]
    except (KeyError, TypeError) as e:
        raise FrameError("The 200 answer of this operation has no record schema in the API document, so the columns cannot be typed. Check the document, or leave spec out.") from e
    out: dict[str, str] = {}
    for name, prop in props.items():
        prop = _resolve(spec, prop)
        kind = prop.get("type")
        kind = next((k for k in kind if k != "null"), "string") if isinstance(kind, list) else kind
        fmt = prop.get("format")
        out[name] = {"integer": "int", "number": "float32" if fmt == "float" else "float", "boolean": "bool"}.get(kind, "str")
        if kind == "string" and fmt in ("date", "date-time"):
            out[name] = "date" if fmt == "date" else "datetime"
        elif kind == "string" and str(prop.get("pattern", "")).startswith(_TIMESTAMP):      # the documents describe a timestamp of the release (no offset, UTC) by its pattern, not by format: date-time
            out[name] = "datetime"
    return out


_GOOD = object()
_WORD = {"int": "a whole number", "float": "a number", "float32": "a number", "bool": "true or false", "datetime": "a timestamp like 2026-01-31T10:20:30"}


def _first_bad(s: pd.Series, kind: str) -> Any:
    """The first value of a column that is not of the kind the document names (a whole number, a number, a flag, a timestamp), or _GOOD. A value that would be cut or guessed (1.5 for an integer, "yes" for a flag) is bad too."""
    if kind not in ("int", "float", "float32", "bool", "datetime"):
        return _GOOD
    if kind in ("int", "float", "float32") and s.dtype.kind in "iu":
        return _GOOD
    if kind in ("float", "float32") and s.dtype.kind == "f":
        return _GOOD
    if kind == "int" and s.dtype.kind == "f" and ((s.dropna() % 1 == 0) & (s.dropna().abs() < 2**63)).all():
        return _GOOD
    if kind == "bool" and s.dtype.kind == "b":
        return _GOOD
    if kind == "datetime":
        try:
            pd.to_datetime(s, utc=True, format="ISO8601")
            return _GOOD        # the whole column is read at once; only a column that fails is looked at value by value
        except (ValueError, TypeError, OverflowError):
            pass

    def ok(v: Any) -> bool:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return True
        if kind == "int":
            return (isinstance(v, int) and not isinstance(v, bool) and -(2**63) <= v < 2**63) or (isinstance(v, float) and v.is_integer() and abs(v) < 2**63)
        if kind in ("float", "float32"):
            return isinstance(v, (int, float)) and not isinstance(v, bool)
        if kind == "bool":
            return isinstance(v, bool)
        if not isinstance(v, str):
            return False
        try:
            pd.Timestamp(v)
        except (ValueError, OverflowError):
            return False
        return True
    for v in s:
        if not ok(v):
            return v
    return _GOOD


def _typed(frame: pd.DataFrame, kinds: Mapping[str, str]) -> pd.DataFrame:
    """The columns of rows that came from JSON turned into the types of the release: Int64 where an integer column has a null, float32 for the 32 bit columns, boolean where a flag has a null, timestamps without a zone."""
    for col, kind in kinds.items():
        if col not in frame.columns:
            continue
        s = frame[col]
        bad = _first_bad(s, kind)
        if bad is not _GOOD:
            raise FrameError(f"Column {col} holds {bad!r}, which is not {_WORD.get(kind, kind)} as the API document says. The API does not follow its document: check the column, or leave spec out.")
        if kind == "int":
            frame[col] = s.astype("Int64") if s.isna().any() else s.astype("int64")
        elif kind == "float":
            frame[col] = s.astype("float64")
        elif kind == "float32":
            frame[col] = s.astype("float32")
        elif kind == "bool":
            frame[col] = s.astype("boolean") if s.isna().any() else s.astype(bool)
        elif kind == "datetime":
            frame[col] = pd.to_datetime(s, utc=True, format="ISO8601").dt.tz_localize(None).astype("datetime64[ns]")
    return frame


def _calls(params: Mapping[str, Any] | None, sweep: Mapping[str, Iterable[Any]] | None, allowed: set[str] | None, path: str) -> list[dict[str, Any]]:
    """The filter sets to call: one, or one for each value of the swept filter, in the order of the values. A filter the document does not declare is refused before any call (the service would ignore it and answer the whole list)."""
    base, sw = dict(params or {}), dict(sweep or {})
    if len(sw) > 1:
        raise ApiBadRequest(f"sweep takes one filter, got {sorted(sw)}. Load each filter on its own and put the frames one after the other.", status=400, code="bad_loader_option", path=path, value=sorted(sw))
    clash = sorted(set(base) & set(sw))
    if clash:
        raise ApiBadRequest(f"The filter {clash[0]} is in params and in sweep. Give it in one of them.", status=400, code="bad_loader_option", path=path, value=clash[0])
    if allowed is not None:
        unknown = sorted((set(base) | set(sw)) - allowed)
        if unknown:
            raise ApiBadRequest(f"GET {path}: {unknown[0]!r} is not a parameter of this operation (it takes {sorted(allowed - {'limit', 'cursor'})}). The service would ignore it and answer the whole list. Check the spelling.",
                                status=400, code="unknown_filter", path=path, value=unknown[0])
    if not sw:
        return [base]
    (name, values), = sw.items()
    return [{**base, name: v} for v in values]


def _paths(path: str, keys: Iterable[str] | None) -> list[str]:
    if keys is None:
        return [path]
    if "{key}" not in path:
        raise ApiBadRequest(f"keys are given but the path {path!r} has no {{key}} to put them in. Write the path like /employees/{{key}}/terms.", status=400, code="bad_loader_option", path=path, value=None)
    return [path.replace("{key}", str(k)) for k in keys]


@function(since="0.2.0", sources=(), oracle="py:../libs/halvaro-core/tests/test_apiload.py::test_pages_are_put_together_in_the_order_of_the_api_and_the_cursor_is_sent", parameters=("client", "path", "params", "columns", "dates", "table", "keys", "limit", "max_pages", "attempts", "sleep", "paged", "spec", "sweep"))
def load_api_table(client: Any, path: str, params: Mapping[str, Any] | None = None, *, columns: Sequence[str] | None = None, dates: Iterable[str] = (), table: str | None = None,
                   keys: Iterable[str] | None = None, limit: int = PAGE_SIZE, max_pages: int = MAX_PAGES, attempts: int = ATTEMPTS, sleep: Callable[[float], None] = time.sleep,
                   paged: bool = True, spec: Mapping[str, Any] | None = None, sweep: Mapping[str, Iterable[Any]] | None = None) -> pd.DataFrame:
    """Use this when you need a frame with every row of a list operation of a Halvaro API, in the order of the API and with the column names of the source.

    Rule: pages of `limit` rows are read by next_cursor until it is null. The order is the one of the API (the key of the list, so the same on every call). A call is tried again only after 429, 502, 503, 504 or no answer at all (a refused connection, a timeout), after a wait of 0.5 s that doubles to at most 30 s (a Retry-After header is honoured up to 30 s); any other answer is final. An answer that does not follow the page contract (no items, a cursor that does not move, a short page that still has a cursor, more than max_pages pages) is an ApiTruncated error, not a smaller frame. A list with no rows gives an empty frame that has the columns, all of type object (never float64, which a merge with a text key refuses); with `spec` the numbers, flags and timestamps of the document have their types. The frame holds no time of the load. With keys, the list of each key is read in the order of the keys and the rows are put one after the other (the lists of a person: /employees/{key}/terms).

    Args:
        client: An object with get(path, params=...) that returns a response with status_code, json() and headers (httpx.Client and starlette's TestClient both do). The base address and the token are the client's.
        path: The list path, for example /employees, or a path with {key} when keys are given.
        params: Filters of the list (for example from and to); limit and cursor are set by the loader.
        columns: The columns of the frame, in order; a column the API did not return is a FrameError, a column the API returned and is not named is left out. Default: the columns of `table` in the snapshot without the restricted ones, in the order of the API (the order of the source; an empty answer has the order of the document when `spec` is given, else the sorted order of the snapshot), or the keys of the first row (an empty answer without table has the columns of the document when `spec` is given, else none).
        dates: The columns to turn from text into datetime.date (an empty value becomes None).
        table: The source table (hr.employee) whose snapshot columns give the default columns and whose restricted columns must not be in the answer. Without a table, a column that is restricted in any table is refused when it is in the answer.
        keys: Keys to put into {key} of the path, one list per key.
        limit: Rows per page, 1 to 200.
        max_pages: The most pages to read for one path before the loader gives up.
        attempts: The most calls per page (1 means no retry).
        sleep: The function that waits between two attempts (time.sleep; a test passes a recorder).
        paged: False for an operation that answers all its rows in one answer without a cursor (a report such as /pay-statistics): one call, limit and cursor are not sent and the fields other than items are left out.
        spec: The OpenAPI document of the API (the service gives it at /openapi.yaml; read it with yaml.safe_load). With it the columns get the types of the release (int64, Int64 where a column has a null, float32 for a 32 bit column, boolean, date, timestamp without zone), and a filter the document does not declare is an ApiBadRequest before any call (the service would ignore it and answer the whole list). Without it the values stay as the JSON has them, apart from `dates`.
        sweep: One filter and its values, for example {"status": ["open", "received"]}: the list is read once for each value and the frames are put one after the other in the order of the values. Use it where the API has a default filter that hides rows (the open orders only). Not with a filter that is also in params.

    Returns:
        pandas.DataFrame: one row per item, the columns as asked, a fresh RangeIndex.

    Raises:
        ApiNotFound: 404, naming the path and the filters (with keys: the key that is unknown).
        ApiBadRequest: 400 or 422, with the code and the advice of the API; also a wrong option of the loader, or, with spec, a filter or a path the document does not have.
        ApiRefused: 401 or 403, or a redirect to a sign-in page.
        ApiUnavailable: 429, 502, 503 or 504 on every attempt.
        ApiTruncated: the answer is not a page (or, with paged False, has no list in items), the paging does not end, a page has more than 1000 rows, or a page comes twice.
        RestrictedColumnRefusal: the answer holds a restricted column of `table`, or one was asked for.
        FrameError: an item lacks one of the columns, a date column does not hold dates, or, with spec, a value is not of the kind the document names (1.5 for a whole number, "yes" for a flag).

    Example:
        >>> from halvaro.core import load_api_table
        >>> class Client:
        ...     rows = [{"emp_key": f"EMP-00000{i}", "hire_date": "2020-01-0%d" % i} for i in range(1, 6)]
        ...     def get(self, path, params=None):
        ...         start = int(params["cursor"].split("-")[1]) if "cursor" in params else 0
        ...         page = self.rows[start:start + params["limit"]]
        ...         more = start + params["limit"] < len(self.rows)
        ...         class R:
        ...             status_code, headers = 200, {}
        ...             def json(self_):
        ...                 return {"items": page, "next_cursor": page[-1]["emp_key"] if more else None}
        ...         return R()
        >>> frame = load_api_table(Client(), "/employees", columns=["emp_key", "hire_date"], dates=["hire_date"], limit=2)
        >>> frame["emp_key"].tolist()[-1], str(frame["hire_date"].iloc[0])
        ('EMP-000005', '2020-01-01')
    """
    expected, restricted = _setup(table, columns, limit, max_pages, attempts, path)
    kinds: dict[str, str] = {}
    allowed: set[str] | None = None
    if spec is not None:
        op = _operation(spec, path)
        kinds, allowed = _kinds(spec, op, record=False), _query_names(spec, op, path)
    calls = _calls(params, sweep, allowed, path)
    if columns is None and expected is not None and kinds:      # the default columns are in the sorted order of the snapshot; the document has the order of the source, which a frame with rows takes from the rows
        expected = [c for c in kinds if c in set(expected)] + [c for c in expected if c not in kinds]
    if paged:
        rows = [r for q in calls for p in _paths(path, keys) for r in _rows_of(client, p, q, restricted, int(limit), int(max_pages), int(attempts), sleep)]
    else:
        rows = [r for q in calls for p in _paths(path, keys) for r in _report_rows(client, p, q, restricted, int(attempts), sleep)]
    if not rows and expected is None and kinds:      # no row names the columns: the document does
        expected = list(kinds)
    frame = _frame(rows, expected, [*dates, *(c for c, k in kinds.items() if k == "date" and c not in set(dates))], path, columns is None)
    return _typed(frame, kinds)


@function(since="0.2.0", sources=(), oracle="py:../libs/halvaro-core/tests/test_apiload.py::test_records_by_key_give_one_row_for_each_key_and_an_unknown_key_is_named", parameters=("client", "path", "keys", "columns", "dates", "table", "attempts", "sleep", "spec"))
def load_api_records(client: Any, path: str, keys: Iterable[str], *, columns: Sequence[str] | None = None, dates: Iterable[str] = (), table: str | None = None,
                     attempts: int = ATTEMPTS, sleep: Callable[[float], None] = time.sleep, spec: Mapping[str, Any] | None = None) -> pd.DataFrame:
    """Use this when you need a frame from an operation that gives one record by key (GET /teams/{key}), one row for each key in the order of the keys.

    Rule: the same retry rule, restricted columns and column rules as load_api_table. A key that the API does not know is an ApiNotFound error that names the key: the frame never has fewer rows than keys. No keys give an empty frame that has the columns. The API has no list of such a table, so the caller takes the keys from the frames it has (the team keys of the employment terms).

    Args:
        client: An object with get(path, params=...), as for load_api_table.
        path: The path with {key}, for example /teams/{key}.
        keys: The keys, one call each.
        columns: The columns of the frame, as for load_api_table.
        dates: The columns to turn into datetime.date.
        table: The source table whose snapshot columns and restricted columns are used.
        attempts: The most calls per key (1 means no retry).
        sleep: The function that waits between two attempts.
        spec: The OpenAPI document of the API, as for load_api_table: the columns get the types of the release.

    Returns:
        pandas.DataFrame: one row per key, in the order of the keys.

    Raises:
        ApiNotFound: a key is unknown to the API.
        ApiBadRequest: 400 or 422, or a wrong option of the loader.
        ApiRefused: 401 or 403.
        ApiUnavailable: 429, 502, 503 or 504 on every attempt.
        ApiTruncated: an answer is not one record.
        RestrictedColumnRefusal: the answer holds a restricted column of `table`, or one was asked for.
        FrameError: a record lacks one of the columns.

    Example:
        >>> from halvaro.core import load_api_records
        >>> class Client:
        ...     def get(self, path, params=None):
        ...         class R:
        ...             status_code, headers = 200, {}
        ...             def json(self_):
        ...                 return {"team_key": path.rsplit("/", 1)[1], "name": "Team"}
        ...         return R()
        >>> load_api_records(Client(), "/teams/{key}", ["TEAM-001", "TEAM-002"], columns=["team_key", "name"])["team_key"].tolist()
        ['TEAM-001', 'TEAM-002']
    """
    expected, restricted = _setup(table, columns, 1, 1, attempts, path)
    kinds = _kinds(spec, _operation(spec, path), record=True) if spec is not None else {}
    rows: list[dict[str, Any]] = []
    for p in _paths(path, keys):
        body = _body(_get(client, p, {}, int(attempts), sleep), p)
        leak = sorted(set(body) & restricted)
        if leak:
            raise RestrictedColumnRefusal(leak[0], "api", "day1")
        rows.append(body)
    frame = _frame(rows, expected, [*dates, *(c for c, k in kinds.items() if k == "date" and c not in set(dates))], path, columns is None)
    return _typed(frame, kinds)


def _body(response: Any, path: str) -> dict[str, Any]:
    try:
        body = response.json()
    except Exception as e:
        raise ApiTruncated(f"GET {path} answered 200 with a body that is not JSON. Call again; if it repeats, report the path.", status=200, code="not_json", path=path, value=None) from e
    if not isinstance(body, dict) or "items" in body:
        raise ApiTruncated(f"GET {path} answered 200 but not with one record (it gave {sorted(body) if isinstance(body, dict) else type(body).__name__}). Use load_api_table for a list operation.", status=200, code="not_a_record", path=path, value=None)
    return body


@function(since="0.2.0", sources=(), oracle="py:../libs/halvaro-core/tests/test_apiload.py::test_the_data_date_comes_from_the_header_and_a_missing_header_is_said", parameters=("client", "attempts", "sleep"))
def api_data_date(client: Any, *, attempts: int = ATTEMPTS, sleep: Callable[[float], None] = time.sleep) -> dt.date:
    """Use this when you need the data date of the release behind an API (the "now" of its data), which every Halvaro API sends in the header X-Data-Date.

    Rule: one call to /health, with the retry rule of load_api_table. The header is left out by the service while its database cannot be reached, so a missing header is an ApiUnavailable error, not a guess. The API sends the date only: the other columns of data_release (release, generated_at, seed, increment) are not available through an API.

    Args:
        client: An object with get(path, params=...), as for load_api_table.
        attempts: The most calls (1 means no retry).
        sleep: The function that waits between two attempts.

    Returns:
        datetime.date: the data date.

    Raises:
        ApiBadRequest: attempts is less than 1.
        ApiUnavailable: no header, or 429, 502, 503, 504 on every attempt.
        ApiTruncated: the header is not a date.
        ApiRefused: 401 or 403, or a redirect to a sign-in page.

    Example:
        >>> from halvaro.core import api_data_date
        >>> class Client:
        ...     def get(self, path, params=None):
        ...         class R:
        ...             status_code, headers = 200, {"X-Data-Date": "2026-11-30"}
        ...         return R()
        >>> api_data_date(Client())
        datetime.date(2026, 11, 30)
    """
    if int(attempts) < 1:
        raise ApiBadRequest(f"attempts must be at least 1, got {attempts!r}.", status=400, code="bad_loader_option", path="/health", value=attempts)
    response = _get(client, "/health", {}, int(attempts), sleep)
    headers = getattr(response, "headers", None) or {}
    value = headers.get("X-Data-Date") or headers.get("x-data-date")
    if not value:
        raise ApiUnavailable("GET /health answered without X-Data-Date: the service cannot read its data date, which it leaves out while its database cannot be reached. Try again in a few seconds.",
                             status=200, code="no_data_date", path="/health", value=None)
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError as e:
        raise ApiTruncated(f"GET /health sent X-Data-Date {value!r}, which is not a date like 2026-11-30.", status=200, code="bad_data_date", path="/health", value=value) from e
