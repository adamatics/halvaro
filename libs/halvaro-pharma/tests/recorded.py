"""The recorded answers of the pharma API (tests/fixtures/answers.json) as two fake transports: an httpx-like client with get(path, params=...), and a Transport for an EstateClient.

Not a test file. A request that was not recorded is an AssertionError that names it, so a test never answers from thin air. The file is written by tools/record_answers.py from a build of the generator profile pharma-island.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from halvaro.core.estate import Request, Response

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "answers.json"
RECORDED: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
CALLS: dict[str, dict[str, Any]] = {c["request"]: c for c in RECORDED["calls"]}


def canonical(path: str, params: dict[str, Any] | None = None) -> str:
    items = sorted((k, str(v)) for k, v in (params or {}).items() if v is not None)
    return path + ("?" + urlencode(items) if items else "")


def recorded(path: str, **params: Any) -> dict[str, Any]:
    """The recorded call of a request, for a test that wants the body the API sent."""
    return CALLS[canonical(path, params)]


def available() -> list[str]:
    """Every request that was recorded (path and sorted parameters), for a user who wants to know which `limit` or `top` the offline client knows."""
    return sorted(CALLS)


class _Response:
    def __init__(self, call: dict[str, Any]) -> None:
        self.status_code = call["status"]
        self.headers = {"x-data-date": call["data_date"]} if call["data_date"] else {}
        self._body = call["body"]

    def json(self) -> Any:
        return self._body


class RecordedApi:
    """An httpx-like client of the API: get(path, params=None). `calls` lists the requests it got, in order."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, path: str, params: dict[str, Any] | None = None) -> _Response:
        key = canonical(path, params)
        self.calls.append(key)
        if key not in CALLS:
            raise AssertionError(f"not recorded: {key}; add it to tools/record_answers.py and record again")
        return _Response(CALLS[key])


class RecordedTransport:
    """The Transport of an EstateClient: the url of the app, the query, the answer of the recording."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.headers: list[dict[str, str]] = []

    def send(self, request: Request, timeout_s: float) -> Response:
        parts = urlsplit(request.url)
        path = "/" + parts.path.split("/apps/halvaro-pharma-api/", 1)[1]
        key = canonical(path, dict(parse_qsl(parts.query)))
        self.calls.append(key)
        self.headers.append(dict(request.headers))
        if key not in CALLS:
            raise AssertionError(f"not recorded: {key}")
        call = CALLS[key]
        return Response(call["status"], {"x-data-date": call["data_date"]} if call["data_date"] else {}, json.dumps(call["body"]).encode("utf-8"))
