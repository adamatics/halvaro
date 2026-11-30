"""The async estate client (halvaro-generator#697, ADR 0026): the same rules as the sync client, awaited; the httpx adapter (a duck-typed client, and the real
httpx2 when it is installed); a blocking token provider does not hold up the event loop; the async loader pages like the sync one. No network."""
from __future__ import annotations

import asyncio
import json
import time

import pandas as pd
import pytest

from halvaro.core.estate import (AsyncEstateClient, AsyncSqlLoader, Column, EstateError, HeadersHelper, HttpxTransport, Request, Response, SignInNeeded, SqlLoader,
                                 StaticToken, TableSpec, ThreadTransport)
from halvaro.core.estate.fake import FakeSqlServer

BASE = "https://adalab.test"
TOKEN = "fake-token"  # noqa: S105 (a placeholder)


class FakeAsyncTransport:
    def __init__(self, handler):
        self.handler, self.requests = handler, []

    async def send(self, request: Request, timeout_s: float) -> Response:
        self.requests.append(request)
        await asyncio.sleep(0)
        return self.handler(request)


def ok(body, headers=None) -> Response:
    return Response(200, {"content-type": "application/json", **(headers or {})}, json.dumps(body).encode())


def mcp_handler(result):
    def handler(r: Request) -> Response:
        if r.method == "DELETE":
            return Response(200)
        msg = json.loads(r.body or b"{}")
        if msg.get("method") == "initialize":
            return Response(200, {"content-type": "application/json", "mcp-session-id": "s9"}, json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}).encode())
        if msg.get("method") == "notifications/initialized":
            return Response(202)
        return ok({"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": result}})
    return handler


def test_an_awaited_api_call_reads_the_data_and_the_data_date():
    t = FakeAsyncTransport(lambda r: ok({"le_key": "LE-01"}, {"x-data-date": "2026-11-30"}))
    c = AsyncEstateClient(StaticToken(TOKEN), BASE, transport=t)
    res = asyncio.run(c.api("halvaro-finance-api", "legal-entities/LE-01"))
    assert (res.data, res.data_date) == ({"le_key": "LE-01"}, "2026-11-30")
    assert t.requests[0].headers["Authorization"] == f"Bearer {TOKEN}" and t.requests[0].url == f"{BASE}/apps/halvaro-finance-api/legal-entities/LE-01"


def test_an_awaited_tool_call_ends_its_session():
    t = FakeAsyncTransport(mcp_handler({"rows": [[42]]}))
    c = AsyncEstateClient(StaticToken(TOKEN), BASE, transport=t)
    assert asyncio.run(c.tool("halvaro-mcp-business", "run_query", {"sql": "select 42"})) == {"rows": [[42]]}
    assert [r.method for r in t.requests] == ["POST", "POST", "POST", "DELETE"] and t.requests[-1].headers["Mcp-Session-Id"] == "s9"


def test_a_sign_in_refusal_asks_the_provider_once_more_then_raises():
    asked = []

    class Helper(HeadersHelper):
        def headers(self):
            asked.append(1)
            return {"Authorization": f"Bearer t{len(asked)}"}

    t = FakeAsyncTransport(lambda r: Response(307, {"location": "https://adalab.test/login"}))
    with pytest.raises(SignInNeeded):
        asyncio.run(AsyncEstateClient(Helper("x"), BASE, transport=t).api("halvaro-hr-api", "health"))
    assert [r.headers["Authorization"] for r in t.requests] == ["Bearer t1", "Bearer t2"]


def test_a_problem_document_is_an_estate_error():
    body = {"detail": "Your access group does not include finance.", "code": "forbidden", "try": "Ask for the group src-finance."}
    t = FakeAsyncTransport(lambda r: Response(403, {"content-type": "application/problem+json"}, json.dumps(body).encode()))
    with pytest.raises(EstateError) as e:
        asyncio.run(AsyncEstateClient(StaticToken(TOKEN), BASE, transport=t).api("halvaro-finance-api", "ageing", {"type": "ar"}))
    assert (e.value.code, e.value.try_next, e.value.status) == ("forbidden", "Ask for the group src-finance.", 403)


def test_the_token_goes_only_to_an_app_of_the_estate():
    c = AsyncEstateClient(StaticToken(TOKEN), BASE, transport=FakeAsyncTransport(lambda r: ok({})))
    with pytest.raises(EstateError):
        asyncio.run(c.api("halvaro-hr-api", "../../hub/api/user"))
    with pytest.raises(EstateError):
        AsyncEstateClient(StaticToken(TOKEN), "http://adalab.adamatics.com")


def test_a_blocking_token_provider_does_not_hold_up_the_event_loop():
    class SlowHelper(HeadersHelper):
        def headers(self):
            time.sleep(0.3)                                   # a command that takes its time
            return {"Authorization": "Bearer slow"}

    async def main():
        c = AsyncEstateClient(SlowHelper("x"), BASE, transport=FakeAsyncTransport(lambda r: ok({"ok": True})))
        ticks = 0

        async def ticker():
            nonlocal ticks
            for _ in range(20):
                await asyncio.sleep(0.01)
                ticks += 1

        res, _ = await asyncio.gather(c.api("halvaro-hr-api", "health"), ticker())
        return res, ticks

    res, ticks = asyncio.run(main())
    assert res.data == {"ok": True} and ticks == 20


class DuckClient:
    """An httpx-style async client in miniature: request(method, url, *, headers, content, timeout, follow_redirects)."""

    def __init__(self, status=200, body=b'{"a": 1}', headers=None, fail=None):
        self.status, self.body, self.headers, self.fail, self.calls = status, body, headers or {"Content-Type": "application/json", "X-Data-Date": "2026-11-30"}, fail, []

    async def request(self, method, url, *, headers, content, timeout, follow_redirects):
        self.calls.append({"method": method, "url": url, "headers": headers, "content": content, "timeout": timeout, "follow_redirects": follow_redirects})
        if self.fail:
            raise self.fail

        class R:
            status_code, content = self.status, self.body
            headers = self.headers
        return R()


def test_the_httpx_adapter_follows_no_redirect_and_lowers_header_names():
    duck = DuckClient()
    c = AsyncEstateClient(StaticToken(TOKEN), BASE, timeout_s=7, transport=HttpxTransport(duck))
    res = asyncio.run(c.api("halvaro-finance-api", "health"))
    assert res.data == {"a": 1} and res.data_date == "2026-11-30"
    assert duck.calls[0]["follow_redirects"] is False and duck.calls[0]["timeout"] == 7 and duck.calls[0]["method"] == "GET"


def test_an_error_of_the_http_client_names_the_app_and_not_the_token():
    class ConnectError(Exception):
        pass

    c = AsyncEstateClient(StaticToken(TOKEN), BASE, transport=HttpxTransport(DuckClient(fail=ConnectError(f"refused with Bearer {TOKEN}"))))
    with pytest.raises(EstateError) as e:
        asyncio.run(c.api("halvaro-grid-api", "health"))
    assert "halvaro-grid-api could not be reached (ConnectError)" == str(e.value) and TOKEN not in str(e.value)


def test_the_httpx_adapter_with_the_real_httpx2_client():
    httpx2 = pytest.importorskip("httpx2")

    def handler(request):
        if request.url.path.endswith("/redirect"):
            return httpx2.Response(307, headers={"location": "https://adalab.test/login"})
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        return httpx2.Response(200, json={"le_key": "LE-02"}, headers={"x-data-date": "2026-11-30"})

    async def main():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
            c = AsyncEstateClient(StaticToken(TOKEN), BASE, transport=HttpxTransport(http))
            got = await c.api("halvaro-finance-api", "legal-entities/LE-02")
            with pytest.raises(SignInNeeded):
                await c.api("halvaro-finance-api", "redirect")
            return got

    got = asyncio.run(main())
    assert (got.data, got.data_date) == ({"le_key": "LE-02"}, "2026-11-30")


def test_the_thread_transport_runs_a_sync_transport():
    class Sync:
        def send(self, request, timeout_s):
            return ok({"thread": True})

    res = asyncio.run(AsyncEstateClient(StaticToken(TOKEN), BASE, transport=ThreadTransport(Sync())).api("halvaro-hr-api", "health"))
    assert res.data == {"thread": True}


SPEC = TableSpec("finance", "gl_account", (Column("gl_key", "string", True, 1), Column("name", "string"), Column("posting_allowed", "boolean")))


class AsyncFake:
    """The fake SQL server behind an awaited tool call."""

    def __init__(self, server: FakeSqlServer):
        self.server = server

    async def tool(self, app, name, arguments):
        await asyncio.sleep(0)
        return self.server.tool(app, name, arguments)


def test_the_async_loader_pages_like_the_sync_one():
    frame = pd.DataFrame({"gl_key": [f"GL-{1000 + i}" for i in range(23)], "name": [f"Account {i}" for i in range(23)], "posting_allowed": [i % 2 == 0 for i in range(23)]})
    server = FakeSqlServer({"finance.gl_account": frame}, booleans={"posting_allowed"})
    sync = SqlLoader(server, "halvaro-mcp-business", {"finance.gl_account": SPEC}, page_rows=10).load("finance", "gl_account")
    loader = AsyncSqlLoader(AsyncFake(server), "halvaro-mcp-business", {"finance.gl_account": SPEC}, page_rows=10)
    got = asyncio.run(loader.load("finance", "gl_account", where={"posting_allowed": True}))
    assert loader.calls == 2 and len(got) == 12 and got["posting_allowed"].all()
    assert asyncio.run(AsyncSqlLoader(AsyncFake(server), "halvaro-mcp-business", {"finance.gl_account": SPEC}, page_rows=10).load("finance", "gl_account")).equals(sync)
