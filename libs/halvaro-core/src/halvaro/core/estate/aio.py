"""The async estate client for apps (ADR 0026, halvaro-generator#697): the same calls, errors and rules as EstateClient, awaited.

    from halvaro.core.estate import AsyncEstateClient, ForwardedToken, HttpxTransport
    # in a FastAPI route, with the app's own httpx (or httpx2) AsyncClient: its connection pool, and in tests its MockTransport
    estate = AsyncEstateClient(ForwardedToken(request.headers["x-forwarded-adalabaccesstoken"]), transport=HttpxTransport(request.app.state.http))
    entity = (await estate.api("halvaro-finance-api", "legal-entities/LE-01")).data
    rows = await estate.tool("halvaro-mcp-business", "run_query", {"sql": "select count(*) from finance.gl_account", "max_rows": 1})

Without a transport the client runs the standard-library transport in a worker thread, so the library needs no HTTP package. The httpx adapter needs no import of
httpx either: it takes any client with `async request(method, url, *, headers, content, timeout, follow_redirects)` whose answer has status_code, headers and
content (httpx.AsyncClient and httpx2.AsyncClient both do). A token provider that blocks (the headers helper runs a command) is asked in a worker thread, so it
never holds up the event loop.
"""
from __future__ import annotations

import asyncio
import contextlib
from typing import Any, Protocol

from . import protocol as P
from .client import DEFAULT_BASE, StaticToken, TokenProvider, Transport, UrllibTransport, check_base
from .protocol import ApiResult, EstateError, Request, Response, SignInNeeded


class AsyncTransport(Protocol):
    async def send(self, request: Request, timeout_s: float) -> Response: ...


class ThreadTransport:
    """A sync transport (default: the standard library's) run in a worker thread."""

    def __init__(self, sync: Transport | None = None):
        self._sync = sync or UrllibTransport()

    async def send(self, request: Request, timeout_s: float) -> Response:
        return await asyncio.to_thread(self._sync.send, request, timeout_s)


def _app_of(url: str) -> str:
    return url.split("/apps/", 1)[-1].split("/", 1)[0]


class HttpxTransport:
    """An httpx-style async client used as the transport (see the module docstring). Redirects are never followed; any error of the client is an EstateError
    that names the app and the kind of error, never the token."""

    def __init__(self, client: Any):
        self._client = client

    async def send(self, request: Request, timeout_s: float) -> Response:
        try:
            r = await self._client.request(request.method, request.url, headers=request.headers, content=request.body, timeout=timeout_s, follow_redirects=False)
        except Exception as e:                          # noqa: BLE001 (whatever the HTTP client raised, the service could not be reached)
            raise EstateError(f"{_app_of(request.url)} could not be reached ({type(e).__name__})") from None
        return Response(r.status_code, {str(k).lower(): str(v) for k, v in r.headers.items()}, bytes(r.content))


class AsyncEstateClient:
    """Calls to the estate with the token of `token`, awaited. `transport`: an AsyncTransport (default ThreadTransport, or HttpxTransport of the app's client)."""

    def __init__(self, token: TokenProvider, base_url: str = DEFAULT_BASE, *, timeout_s: float = 60.0, transport: AsyncTransport | None = None):
        self.base_url, self.timeout_s = check_base(base_url), timeout_s
        self._token, self._transport = token, transport or ThreadTransport()

    async def _auth(self) -> dict[str, str]:
        if isinstance(self._token, StaticToken):        # a given token: nothing to wait for
            return self._token.headers()
        return await asyncio.to_thread(self._token.headers)

    async def _send(self, request: Request) -> Response:
        return await self._transport.send(request, self.timeout_s)

    async def api(self, app: str, path: str, params: dict[str, Any] | None = None) -> ApiResult:
        """GET one operation of a Halvaro API. One retry with a fresh token after a sign-in refusal, when the provider can forget its token."""
        for attempt in (1, 2):
            try:
                return P.api_result(await self._send(P.api_request(self.base_url, app, path, params, await self._auth())), app)
            except SignInNeeded:
                forget = getattr(self._token, "forget", None)
                if attempt == 2 or forget is None:
                    raise
                forget()
        raise AssertionError("unreachable")

    async def tool(self, app: str, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """Call one tool of an MCP server (streamable HTTP at /mcp): its structured content, else its text as JSON, else its text."""
        url = P.app_url(self.base_url, app, "mcp")
        auth = await self._auth()
        session = None
        try:
            r = await self._send(P.mcp_initialize(url, auth))
            P.answer(r, 1, app)
            session = r.headers.get("mcp-session-id")
            await self._send(P.mcp_initialized(url, auth, session))
            r = await self._send(P.mcp_call(url, auth, session, name, arguments))
            return P.tool_result(P.answer(r, 2, app), name, r.status)
        finally:
            if session:
                with contextlib.suppress(EstateError):
                    await self._send(P.mcp_end(url, auth, session))
