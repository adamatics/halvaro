"""The protocol part of the estate client, without I/O: requests to build and answers to read, for the Halvaro APIs and the MCP servers of the estate (ADR 0026).

Nothing here opens a connection, reads a clock or the environment: a transport sends a `Request` and hands back a `Response` (client.py), so every rule below is
tested with plain values. The rules:

- an address is `<base>/apps/<app>/<path>`: `app` is a plain app name of AdaLab and `path` a relative path inside the app; anything that could send the token to
  another host or to the platform's own API is refused (the visitor's token carries all their rights on the platform);
- an API answer that is not 200 is a problem: a redirect or 401 means the sign-in was not accepted (`SignInNeeded`), anything else an `EstateError` with the `code`
  and the `try` sentence of the problem document of the Halvaro APIs;
- the data date of an API answer is its `X-Data-Date` header (the date of the data release, not the clock of the server);
- an MCP call is three requests on one session (initialize, notifications/initialized, tools/call) and a fourth that ends the session; an answer is one JSON body
  or a stream of server-sent events, and the response to the request id is picked from it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

MCP_PROTOCOL = "2025-06-18"
CLIENT_INFO = {"name": "halvaro-estate", "version": "1"}
APP_NAME = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
UNSAFE_PATH = re.compile(r"(^|/)\.\.(/|$)|://|^/|\\|%2e|%2f", re.I)
SIGN_IN = {301, 302, 303, 307, 308, 401}


class EstateError(Exception):
    """A call to the estate failed. `code` and `try_next` are set when the service answered with a problem document."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None, try_next: str | None = None):
        super().__init__(message)
        self.status, self.code, self.try_next = status, code, try_next


class SignInNeeded(EstateError):
    """No token, or AdaLab did not accept it (a token lives about five minutes): get a fresh one and try again."""


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: dict[str, str]
    body: bytes | None = None


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str] = field(default_factory=dict)     # names in lower case
    body: bytes = b""

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


@dataclass(frozen=True)
class ApiResult:
    """One answer of a Halvaro API: the JSON body, the status and the data date of the release (the X-Data-Date header, None when absent)."""

    data: Any
    status: int
    data_date: str | None


def app_url(base: str, app: str, path: str = "") -> str:
    """The address of `path` inside the estate app `app`; refuses anything that is not a plain app name and a relative path."""
    if not APP_NAME.match(app or ""):
        raise EstateError(f"not an app name of the estate: {app!r}")
    if UNSAFE_PATH.search(path):
        raise EstateError(f"not a relative path inside the app: {path!r}")
    return f"{base.rstrip('/')}/apps/{app}/{path}"


def api_request(base: str, app: str, path: str, params: dict[str, Any] | None, auth: dict[str, str]) -> Request:
    """GET of one operation of a Halvaro API."""
    url = app_url(base, app, path)
    query = {k: v for k, v in (params or {}).items() if v is not None}
    if query:
        url += "?" + urlencode(query, doseq=True)
    return Request("GET", url, {**auth, "Accept": "application/json"})


def problem(resp: Response, app: str) -> EstateError:
    """The error of an answer that is not 200."""
    if resp.status in SIGN_IN:
        return SignInNeeded("AdaLab did not accept the token (it lives about five minutes): get a fresh one", status=resp.status)
    try:
        doc = json.loads(resp.body or b"{}")
    except ValueError:
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    detail = doc.get("detail") or doc.get("title") or f"{app} answered {resp.status}"
    return EstateError(str(detail), status=resp.status, code=doc.get("code"), try_next=doc.get("try"))


def api_result(resp: Response, app: str) -> ApiResult:
    """The result of an API answer, or its error."""
    if resp.status != 200:
        raise problem(resp, app)
    try:
        data = json.loads(resp.body)
    except ValueError:
        raise EstateError(f"{app} answered something that is not JSON", status=resp.status) from None
    return ApiResult(data, resp.status, resp.headers.get("x-data-date"))


def mcp_headers(auth: dict[str, str], session: str | None = None) -> dict[str, str]:
    h = {**auth, "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if session:
        h["Mcp-Session-Id"] = session
    return h


def mcp_initialize(url: str, auth: dict[str, str]) -> Request:
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": MCP_PROTOCOL, "capabilities": {}, "clientInfo": CLIENT_INFO}}
    return Request("POST", url, mcp_headers(auth), json.dumps(body).encode())


def mcp_initialized(url: str, auth: dict[str, str], session: str | None) -> Request:
    return Request("POST", url, mcp_headers(auth, session), json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode())


def mcp_call(url: str, auth: dict[str, str], session: str | None, name: str, arguments: dict[str, Any] | None, request_id: int = 2) -> Request:
    body = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}}
    return Request("POST", url, mcp_headers(auth, session), json.dumps(body).encode())


def mcp_end(url: str, auth: dict[str, str], session: str) -> Request:
    return Request("DELETE", url, mcp_headers(auth, session))


def messages(resp: Response) -> list[dict[str, Any]]:
    """The JSON-RPC messages of an MCP answer: one JSON body, or the events of a server-sent stream (a multi-line data field is joined)."""
    if "text/event-stream" not in resp.headers.get("content-type", ""):
        texts = [resp.text()]
    else:
        texts, data = [], []
        for line in [*resp.text().splitlines(), ""]:
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line.strip() and data:
                texts.append("\n".join(data))
                data = []
    out: list[dict[str, Any]] = []
    for t in texts:
        try:
            m = json.loads(t)
        except ValueError:
            continue
        out += [x for x in (m if isinstance(m, list) else [m]) if isinstance(x, dict)]
    return out


def answer(resp: Response, request_id: int, app: str) -> dict[str, Any]:
    """The response to `request_id` among the messages of an answer (a server may send notifications first)."""
    if resp.status != 200:
        raise problem(resp, app)
    for m in messages(resp):
        if m.get("id") == request_id and ("result" in m or "error" in m):
            return m
    raise EstateError(f"{app} sent no answer to the request", status=resp.status)


def tool_result(msg: dict[str, Any], name: str, status: int = 200) -> Any:
    """The value of a tools/call answer: its structured content, else its text parsed as JSON, else the text. A tool error is an EstateError."""
    if "error" in msg:
        err = msg["error"] if isinstance(msg["error"], dict) else {"message": str(msg["error"])}
        raise EstateError(str(err.get("message", f"the tool {name} failed")), status=status, code=str(err.get("code")))
    result = msg.get("result") or {}
    texts = [c.get("text", "") for c in result.get("content", []) if isinstance(c, dict) and c.get("type") == "text"]
    if result.get("isError"):
        raise EstateError(" ".join(texts) or f"the tool {name} failed", status=status)
    if "structuredContent" in result:
        return result["structuredContent"]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except ValueError:
        return joined
