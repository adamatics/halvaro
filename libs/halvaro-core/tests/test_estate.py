"""The estate layer (ADR 0026, halvaro-generator#696): the protocol rules, the client against a fake transport, and the SQL loader against SQLite behind the same
MCP answers a SQL server gives (rows as lists, at most max_rows, truncated flags), so paging, filters and the loading contract are tested on real SQL. No network."""
from __future__ import annotations

import json
from collections.abc import Callable

import pandas as pd
import pytest

from halvaro.core import loader_contract
from halvaro.core.errors import FrameError
from halvaro.core.estate import (Column, EstateClient, EstateError, HeadersHelper, Request, Response, SignInNeeded, SqlLoader, StaticToken, TableSpec, check,
                                 literal)
from halvaro.core.estate import protocol as P
from halvaro.core.estate.fake import FakeSqlServer

BASE = "https://adalab.test"
TOKEN = "fake-token"  # noqa: S105 (a placeholder)


class FakeTransport:
    """Answers with `handler(request)`; keeps every request."""

    def __init__(self, handler: Callable[[Request], Response]):
        self.handler, self.requests = handler, []

    def send(self, request: Request, timeout_s: float) -> Response:
        self.requests.append(request)
        return self.handler(request)


def client(handler, token=None) -> tuple[EstateClient, FakeTransport]:
    t = FakeTransport(handler)
    return EstateClient(token or StaticToken(TOKEN), BASE, transport=t), t


def ok(body, headers=None) -> Response:
    return Response(200, {"content-type": "application/json", **(headers or {})}, json.dumps(body).encode())


# ---------------------------------------------------------------- protocol and client

@pytest.mark.parametrize("app,path", [("Bad_App", ""), ("halvaro-hr-api", "../x"), ("halvaro-hr-api", "/x"), ("halvaro-hr-api", "https://evil/x"),
                                      ("halvaro-hr-api", "a/%2e%2e/b"), ("halvaro-hr-api", "a\\b")])
def test_the_token_goes_only_to_an_app_of_the_estate(app, path):
    with pytest.raises(EstateError):
        P.app_url(BASE, app, path)


def test_an_api_call_carries_the_token_and_reads_the_data_date():
    c, t = client(lambda r: ok({"le_key": "LE-01"}, {"x-data-date": "2026-11-30"}))
    res = c.api("halvaro-finance-api", "legal-entities/LE-01", {"x": None, "y": 2})
    assert res.data == {"le_key": "LE-01"} and res.data_date == "2026-11-30"
    assert t.requests[0].url == f"{BASE}/apps/halvaro-finance-api/legal-entities/LE-01?y=2"
    assert t.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"


def test_a_problem_document_becomes_an_error_with_its_try_sentence():
    body = {"title": "not_found", "detail": "No legal entity LE-09.", "code": "not_found", "try": "List the keys first."}
    c, _ = client(lambda r: Response(404, {"content-type": "application/problem+json"}, json.dumps(body).encode()))
    with pytest.raises(EstateError) as e:
        c.api("halvaro-finance-api", "legal-entities/LE-09")
    assert (str(e.value), e.value.code, e.value.try_next, e.value.status) == ("No legal entity LE-09.", "not_found", "List the keys first.", 404)


def test_a_redirect_to_the_sign_in_is_sign_in_needed_and_a_helper_is_asked_once_more():
    calls = []

    class Helper(HeadersHelper):
        def headers(self):
            calls.append(1)
            return {"Authorization": f"Bearer t{len(calls)}"}

    c, t = client(lambda r: Response(307, {"location": "https://adalab.test/login"}), token=Helper("x"))
    with pytest.raises(SignInNeeded):
        c.api("halvaro-finance-api", "health")
    assert len(t.requests) == 2 and [r.headers["Authorization"] for r in t.requests] == ["Bearer t1", "Bearer t2"]


def test_a_static_token_is_never_shown():
    assert TOKEN not in repr(StaticToken(TOKEN))
    with pytest.raises(SignInNeeded):
        StaticToken("")


def test_the_headers_helper_is_cached_and_its_failure_names_no_token(tmp_path):
    script = tmp_path / "helper.py"
    script.write_text('import json; print(json.dumps({"Authorization": "Bearer abc"}))\n')
    now = [0.0]
    h = HeadersHelper(f"python3 {script}", cache_s=60, clock=lambda: now[0])
    assert h.headers() == {"Authorization": "Bearer abc"}
    script.write_text('import json; print(json.dumps({"Authorization": "Bearer new"}))\n')
    assert h.headers()["Authorization"] == "Bearer abc"          # cached
    now[0] = 61
    assert h.headers()["Authorization"] == "Bearer new"
    with pytest.raises(SignInNeeded) as e:
        HeadersHelper(f"python3 {tmp_path / 'missing.py'}").headers()
    assert "abc" not in str(e.value)


def test_an_mcp_tool_call_reads_server_sent_events_and_ends_its_session():
    def handler(r: Request) -> Response:
        if r.method == "DELETE":
            return Response(200)
        msg = json.loads(r.body or b"{}")
        if msg.get("method") == "initialize":
            return Response(200, {"content-type": "application/json", "mcp-session-id": "s1"}, json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}).encode())
        if msg.get("method") == "notifications/initialized":
            return Response(202)
        events = ('event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n'
                  'event: message\ndata: {"jsonrpc":"2.0","id":2,\ndata: "result":{"structuredContent":{"rows":[[1]]}}}\n\n')
        return Response(200, {"content-type": "text/event-stream"}, events.encode())

    c, t = client(handler)
    assert c.tool("halvaro-mcp-business", "run_query", {"sql": "select 1"}) == {"rows": [[1]]}
    assert [r.method for r in t.requests] == ["POST", "POST", "POST", "DELETE"]
    assert all(r.headers.get("Mcp-Session-Id") == "s1" for r in t.requests[1:])


def test_a_tool_error_is_an_estate_error():
    def handler(r: Request) -> Response:
        msg = json.loads(r.body or b"{}")
        if msg.get("method") == "tools/call":
            return ok({"jsonrpc": "2.0", "id": 2, "result": {"isError": True, "content": [{"type": "text", "text": "restricted column"}]}})
        return ok({"jsonrpc": "2.0", "id": 1, "result": {}})

    c, _ = client(handler)
    with pytest.raises(EstateError, match="restricted column"):
        c.tool("halvaro-mcp-people", "run_query", {"sql": "select birth_date from hr.employee"})


def test_an_http_address_is_refused():
    with pytest.raises(EstateError):
        EstateClient(StaticToken(TOKEN), "http://adalab.adamatics.com")


# ---------------------------------------------------------------- SQL literals

@pytest.mark.parametrize("value,logical,want", [("LE-01", "string", "'LE-01'"), ("O'Brien", "string", "'O''Brien'"), (3, "integer", "3"), (2.5, "number", "2.5"),
                                                (True, "boolean", "TRUE"), ("2026-11-30", "date", "'2026-11-30'::date")])
def test_literals(value, logical, want):
    assert literal(value, logical) == want


@pytest.mark.parametrize("value,logical", [("1; drop", "integer"), (float("nan"), "number"), ("30-11-2026", "date"), ("yes", "boolean"), (None, "string")])
def test_a_value_that_does_not_fit_its_column_is_refused(value, logical):
    with pytest.raises(FrameError):
        literal(value, logical)


# ---------------------------------------------------------------- the SQL loader on SQLite

SPEC = TableSpec("finance", "trial_balance", (
    Column("le_key", "string", True, 1), Column("period", "string", True, 2), Column("gl_key", "string", True, 3),
    Column("closing_balance", "number"), Column("posted", "boolean"), Column("booked_on", "date"), Column("lines", "integer")))
NOKEY = TableSpec("finance", "intercompany", (Column("le_key", "string"), Column("amount", "number")))


def frame(n: int) -> pd.DataFrame:
    return pd.DataFrame({"le_key": ["LE-01" if i % 3 else "LE-02" for i in range(n)], "period": [f"2025-{1 + i % 12:02d}" for i in range(n)],
                         "gl_key": [f"GL-{1000 + i}" for i in range(n)], "closing_balance": [i * 1.5 for i in range(n)], "posted": [i % 2 == 0 for i in range(n)],
                         "booked_on": [f"2025-{1 + i % 12:02d}-15" for i in range(n)], "lines": list(range(n))})


def SqliteServer(tables: dict[str, pd.DataFrame], max_bytes: int = 1_000_000) -> FakeSqlServer:
    return FakeSqlServer({f"finance.{k}": v for k, v in tables.items()}, booleans={"posted"}, max_bytes=max_bytes)


def test_a_table_is_read_in_pages_by_its_key_and_typed_by_the_spec():
    server = SqliteServer({"trial_balance": frame(25)})
    ld = SqlLoader(server, "halvaro-mcp-business", {"finance.trial_balance": SPEC}, page_rows=10)
    got = ld.load("finance", "trial_balance")
    assert len(got) == 25 and ld.calls == 3 and list(got.columns) == SPEC.names
    assert str(got["booked_on"].dtype) == "datetime64[ns]" and got["posted"].dtype == bool and got["lines"].dtype == "int64"
    assert 'ORDER BY "le_key", "period", "gl_key" LIMIT 10' in server.statements[0]
    assert '("le_key", "period", "gl_key") > (' in server.statements[1]
    check(got, SPEC)


def test_filters_are_written_on_the_server():
    server = SqliteServer({"trial_balance": frame(40)})
    ld = SqlLoader(server, "halvaro-mcp-business", {"finance.trial_balance": SPEC})
    got = ld.load("finance", "trial_balance", columns=["gl_key", "closing_balance"], where={"le_key": "LE-02", "period": ["2025-01", "2025-04"]})
    want = frame(40).query("le_key == 'LE-02' and period in ['2025-01', '2025-04']")
    assert sorted(got["gl_key"]) == sorted(want["gl_key"]) and list(got.columns) == ["gl_key", "closing_balance"]
    assert "WHERE \"le_key\" = 'LE-02' AND \"period\" IN ('2025-01', '2025-04')" in server.statements[0]


def test_a_page_cut_by_the_size_limit_continues_after_its_last_key():
    server = SqliteServer({"trial_balance": frame(30)}, max_bytes=600)
    ld = SqlLoader(server, "halvaro-mcp-business", {"finance.trial_balance": SPEC})
    got = ld.load("finance", "trial_balance")
    assert len(got) == 30 and ld.calls > 1 and not got.duplicated(SPEC.key).any()


def test_the_row_budget_stops_an_oversized_load():
    server = SqliteServer({"trial_balance": frame(30)})
    ld = SqlLoader(server, "halvaro-mcp-business", {"finance.trial_balance": SPEC}, page_rows=10, row_budget=15)
    with pytest.raises(EstateError, match="more than 15 rows"):
        ld.load("finance", "trial_balance")


def test_a_table_without_a_key_must_fit_one_page():
    rows = pd.DataFrame({"le_key": ["LE-01"] * 12, "amount": [1.0] * 12})
    ld = SqlLoader(SqliteServer({"intercompany": rows}), "halvaro-mcp-business", {"finance.intercompany": NOKEY}, page_rows=10)
    with pytest.raises(EstateError, match="no primary key"):
        ld.load("finance", "intercompany")
    assert len(SqlLoader(SqliteServer({"intercompany": rows.head(5)}), "halvaro-mcp-business", {"finance.intercompany": NOKEY}, page_rows=10)
               .load("finance", "intercompany")) == 5


def test_unknown_tables_and_columns_are_refused_before_any_call():
    server = SqliteServer({"trial_balance": frame(3)})
    ld = SqlLoader(server, "halvaro-mcp-business", {"finance.trial_balance": SPEC})
    with pytest.raises(FrameError):
        ld.load("finance", "payment")
    with pytest.raises(FrameError):
        ld.load("finance", "trial_balance", columns=["gl_key; drop table x"])
    with pytest.raises(FrameError):
        ld.load("finance", "trial_balance", where={"amount": 1})
    assert server.statements == []


def test_the_loader_keeps_the_loading_contract():
    server = SqliteServer({"trial_balance": frame(23)})
    ld = SqlLoader(server, "halvaro-mcp-business", {"finance.trial_balance": SPEC}, page_rows=7)
    assert loader_contract(ld, {"finance.trial_balance": SPEC.names}, where={"finance.trial_balance": ("le_key", "LE-02")}) == []


def test_check_finds_a_repeated_key_and_a_gap_in_a_required_column():
    good = frame(4)
    with pytest.raises(FrameError, match="repeats"):
        check(pd.concat([good, good.head(1)], ignore_index=True), SPEC)
    with pytest.raises(FrameError, match="required"):
        check(good.assign(period=[None, "2025-01", "2025-02", "2025-03"]), SPEC)
    with pytest.raises(FrameError, match="differ"):
        check(good[SPEC.names[::-1]], SPEC)
