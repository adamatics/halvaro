"""The estate client: calls to the Halvaro APIs and MCP servers with a token the caller provides (ADR 0026). Standard library only.

    from halvaro.core.estate import EstateClient, HeadersHelper, ForwardedToken
    client = EstateClient(token=HeadersHelper("python3 ~/.kb-mcp/headers.py"))        # in a Lab: the user's own token, fresh for every call
    client = EstateClient(token=ForwardedToken(request.headers["x-forwarded-adalabaccesstoken"]))   # in an app: the visitor's token of this request
    entity = client.api("halvaro-finance-api", "legal-entities/LE-01").data
    rows = client.tool("halvaro-mcp-business", "run_query", {"sql": "select count(*) from finance.gl_account", "max_rows": 1})

The library reads no credential by itself (library standard 3.1): the caller chooses the token provider. A token goes only to an app address of the estate on the
configured AdaLab address (protocol.app_url). Redirects are never followed: AdaLab answers a missing or expired token with a redirect to its sign-in page, which is
`SignInNeeded`. Every call is one request (an API) or four (an MCP tool: initialize, initialized, tools/call, end of session).
"""
from __future__ import annotations

import contextlib
import json
import os
import shlex
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, Protocol

from . import protocol as P
from .protocol import ApiResult, EstateError, Request, Response, SignInNeeded

DEFAULT_BASE = "https://adalab.adamatics.com"
USER_AGENT = "halvaro-estate/1"


class TokenProvider(Protocol):
    """Gives the Authorization header of the next call."""

    def headers(self) -> dict[str, str]: ...


class StaticToken:
    """A token given once (tests, a short script). It is never printed: repr hides it."""

    def __init__(self, token: str):
        if not token:
            raise SignInNeeded("no token given")
        self._token = token

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<hidden>)"


class ForwardedToken(StaticToken):
    """The visitor's token of one request to an app (the header X-Forwarded-AdalabAccessToken that the AdaLab gateway forwards). Make one per request; never keep it."""


class HeadersHelper:
    """A command that prints the request headers as JSON, such as the headers helper of a Lab (`python3 ~/.kb-mcp/headers.py`), which asks JupyterHub for the user's
    current token. The answer is kept for `cache_s` seconds (a token lives about five minutes). `~` and `$VARS` are expanded; it runs without a shell."""

    def __init__(self, command: str, cache_s: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.command, self.cache_s, self._clock = command, cache_s, clock
        self._cached: tuple[float, dict[str, str]] | None = None

    def headers(self) -> dict[str, str]:
        now = self._clock()
        if self._cached and now - self._cached[0] < self.cache_s:
            return self._cached[1]
        try:
            argv = [os.path.expanduser(os.path.expandvars(a)) for a in shlex.split(self.command)]
            out = subprocess.run(argv, capture_output=True, text=True, timeout=15, check=True).stdout  # noqa: S603 (a command the caller chose)
            got = {str(k): str(v) for k, v in json.loads(out).items()}
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError) as e:
            raise SignInNeeded(f"the headers helper failed ({type(e).__name__}); check the command {self.command!r}") from None
        self._cached = (now, got)
        return got

    def forget(self) -> None:
        """Drop the kept headers, so the next call asks the command again (after AdaLab refused a token)."""
        self._cached = None


class Transport(Protocol):
    def send(self, request: Request, timeout_s: float) -> Response: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None                                    # the 3xx comes back as an HTTPError: a sign-in redirect, never followed


class UrllibTransport:
    """HTTP with the standard library; follows no redirect."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_NoRedirect())

    def send(self, request: Request, timeout_s: float) -> Response:
        req = urllib.request.Request(request.url, data=request.body, method=request.method, headers={"User-Agent": USER_AGENT, **request.headers})
        try:
            with self._opener.open(req, timeout=timeout_s) as r:
                return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
        except urllib.error.HTTPError as e:
            body = e.read() if e.fp else b""
            return Response(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, body)
        except (urllib.error.URLError, OSError) as e:
            raise EstateError(f"{request.url.split('/apps/')[-1].split('/')[0]} could not be reached ({type(e).__name__})") from None


def check_base(base_url: str) -> str:
    """The AdaLab address without a trailing slash; refuses anything but https (the token is sent to it), except a local address for development."""
    if not (base_url.startswith("https://") or base_url.startswith(("http://127.0.0.1", "http://localhost"))):
        raise EstateError("the AdaLab address must be https (the token is sent to it)")
    return base_url.rstrip("/")


class EstateClient:
    """Calls to the estate with the token of `token` (see the module docstring). `transport` is for tests: a fake that answers without the network."""

    def __init__(self, token: TokenProvider, base_url: str = DEFAULT_BASE, *, timeout_s: float = 60.0, transport: Transport | None = None):
        self.base_url, self.timeout_s = check_base(base_url), timeout_s
        self._token, self._transport = token, transport or UrllibTransport()

    def _send(self, request: Request) -> Response:
        return self._transport.send(request, self.timeout_s)

    def _auth(self) -> dict[str, str]:
        return self._token.headers()

    def api(self, app: str, path: str, params: dict[str, Any] | None = None) -> ApiResult:
        """GET one operation of a Halvaro API (read its index.md and openapi.yaml for the path and the parameters). One retry with a fresh token after a sign-in refusal."""
        for attempt in (1, 2):
            try:
                return P.api_result(self._send(P.api_request(self.base_url, app, path, params, self._auth())), app)
            except SignInNeeded:
                forget = getattr(self._token, "forget", None)
                if attempt == 2 or forget is None:
                    raise
                forget()
        raise AssertionError("unreachable")

    def tool(self, app: str, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """Call one tool of an MCP server (streamable HTTP at /mcp) and return its structured content, else its text as JSON, else its text."""
        url = P.app_url(self.base_url, app, "mcp")
        auth = self._auth()
        session = None
        try:
            r = self._send(P.mcp_initialize(url, auth))
            P.answer(r, 1, app)
            session = r.headers.get("mcp-session-id")
            self._send(P.mcp_initialized(url, auth, session))
            r = self._send(P.mcp_call(url, auth, session, name, arguments))
            return P.tool_result(P.answer(r, 2, app), name, r.status)
        finally:
            if session:
                with contextlib.suppress(EstateError):
                    self._send(P.mcp_end(url, auth, session))
