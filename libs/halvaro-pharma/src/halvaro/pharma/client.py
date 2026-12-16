"""The read-only client of the pharma API (HalSupply): one method for each operation and for the table lists, every value checked before it is sent (ADR 0026).

    from halvaro.core.estate import EstateClient, HeadersHelper
    from halvaro.pharma.client import PharmaApi
    api = PharmaApi(EstateClient(token=HeadersHelper("python3 ~/.kb-mcp/headers.py")))     # in a Lab; in an app: ForwardedToken of the request
    profile = api.item_profile("2026-11-09", "PHITM-000001", top=3)                       # an Answer: .body, .as_of, .provenance, .rule_id
    page = api.list("item", q="qorvel", limit=5)                                           # a Page: .items, .next_cursor

The client takes the one an app or a Lab made: an `EstateClient` (it has `.api(app, path, params)`), or any object with `get(path, params=...)` whose base address is the app (an httpx
client). The library reads no credential by itself. The API answers GET only, so the client has no method that writes. A refusal of the API is an error of halvaro.core.errors that
carries the problem code and the `try` of the API; the library retries nothing (the loaders of halvaro.core do, for the table lists).
Not verified against a live AdaLab app: the tests replay recorded answers.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator, Mapping
from typing import Any

from halvaro.core import snapshot
from halvaro.core.errors import ApiBadRequest, ApiError, ApiNotFound, ApiRefused, ApiTruncated, ApiUnavailable, RestrictedColumnRefusal
from halvaro.core.estate import EstateError

from .keys import ENTITIES, check_as_of, check_key
from .results import Answer, Page

APP = "halvaro-pharma-api"
CUSTOMERS = ("all", "running_out", "none")
RESERVED = ("as_of", "limit", "cursor", "q")
FILTER_NAME = re.compile(r"[a-z][a-z0-9_]*")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
MAX_PAGES = 1000


def _int(name: str, value: Any, low: int, high: int, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ApiBadRequest(f"{name} must be a whole number from {low} to {high}, got {value!r}. Pass a number in that range; nothing was sent.", status=400, code=f"bad_{name}", path=path, value=value)
    return value


def _problem(status: int, body: Any, path: str, params: Mapping[str, Any]) -> ApiError:
    """The error for an answer that is not 200: the class by the status, the message from the problem document (detail and try)."""
    doc = body if isinstance(body, Mapping) else {}
    code, detail, advice = str(doc.get("code") or f"http_{status}"), str(doc.get("detail") or doc.get("title") or f"the API answered {status}"), doc.get("try")
    message = f"{detail} {advice}".strip() if advice else detail
    if status in (401, 403, 301, 302, 303, 307, 308):
        return ApiRefused(f"{message} The API did not accept the caller: get a fresh token.", status=status, code=code, path=path, value=dict(params))
    if status in (400, 422):
        return ApiBadRequest(message, status=status, code=code, path=path, value=dict(params))
    if status == 404:
        return ApiNotFound(message, status=status, code=code, path=path, value=dict(params))
    return ApiUnavailable(f"{message} Try again in a minute; if it stays, report the path and the parameters.", status=status, code=code, path=path, value=dict(params))


class PharmaApi:
    """The client of the pharma API. Every method returns an `Answer` (an operation) or a `Page` (a table list); nothing is written, nothing is cached."""

    def __init__(self, client: Any, *, app: str = APP) -> None:
        if not (callable(getattr(client, "api", None)) or callable(getattr(client, "get", None))):
            raise ApiBadRequest(f"the client {type(client).__name__} has neither api(app, path, params) nor get(path, params=...); pass an EstateClient or an httpx client of the API", status=0, code="bad_client", path="", value=None)
        self._client, self.app = client, app
        self.data_date: str | None = None      # the data date of the release, from the header of the last answer (X-Data-Date)

    # ---- the one call -------------------------------------------------------------------------------------------------------------------------------
    def _get(self, operation: str, path: str, params: Mapping[str, Any]) -> Answer:
        clean = {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in params.items() if v is not None}
        status, data_date, body = self._fetch(path, clean)
        if data_date:
            self.data_date = data_date
        if status != 200:
            raise _problem(status, body, path, clean)
        if not isinstance(body, Mapping):
            raise ApiTruncated(f"GET {path} answered 200 with something that is not a JSON object. Check the base address of the client.", status=200, code="not_an_object", path=path, value=None)
        self._refuse_restricted(body, path)
        return Answer(operation, path, clean, body, data_date or self.data_date)

    def _fetch(self, path: str, params: Mapping[str, Any]) -> tuple[int, str | None, Any]:
        if callable(getattr(self._client, "api", None)):
            try:
                result = self._client.api(self.app, path.lstrip("/"), dict(params))
            except EstateError as e:
                return int(e.status or 503), None, {"code": e.code, "detail": str(e), "try": e.try_next}
            return int(result.status), result.data_date, result.data
        try:
            response = self._client.get(path, params=dict(params))
        except OSError as e:
            return 503, None, {"code": "no_answer", "detail": f"no answer from the API: {type(e).__name__}"}
        try:
            body = response.json()
        except ValueError:
            body = None
        return int(response.status_code), response.headers.get("x-data-date"), body

    @staticmethod
    def _refuse_restricted(body: Any, path: str) -> None:
        """An API never returns a restricted column; if one is in an answer, the answer is refused, not shown."""
        restricted = {c.rsplit(".", 1)[1] for c in snapshot.load()["restricted_columns"]}

        def walk(node: Any) -> None:
            if isinstance(node, Mapping):
                for k, v in node.items():
                    if k in restricted:
                        raise RestrictedColumnRefusal(k, "api", "day1")
                    walk(v)
            elif isinstance(node, (list, tuple)):
                for v in node:
                    walk(v)
        walk(body)

    def _day(self, as_of: Any) -> dt.date:
        return check_as_of(as_of, self.data_date)

    # ---- the operations -----------------------------------------------------------------------------------------------------------------------------
    def supply_dependency(self, as_of: Any, sit_key: str | None = None, sub_key: str | None = None) -> Answer:
        """GET /supply-dependency (getSupplyDependency): the items, suppliers and volume that depend on a manufacturing site or an active substance. Give exactly one of sit_key and sub_key."""
        if (sit_key is None) == (sub_key is None):
            raise ApiBadRequest("pass exactly one of sit_key and sub_key (a site or a substance); nothing was sent", status=400, code="bad_parameter", path="/supply-dependency", value=(sit_key, sub_key))
        return self._get("getSupplyDependency", "/supply-dependency", {"as_of": self._day(as_of), "sit_key": check_key("sit_key", sit_key) if sit_key else None, "sub_key": check_key("sub_key", sub_key) if sub_key else None})

    def supply_signals(self, as_of: Any, itm_key: str) -> Answer:
        """GET /supply-signals (getSupplySignals): the signs of trouble in the supply of one item, the score and the status normal, watch or alert."""
        return self._get("getSupplySignals", "/supply-signals", {"as_of": self._day(as_of), "itm_key": check_key("itm_key", itm_key)})

    def cover_projection(self, as_of: Any, itm_key: str, *, gap_days: int | None = None, horizon_days: int | None = None, customers: str | None = None) -> Answer:
        """GET /cover-projection (getCoverProjection): who runs out of an item and when, per warehouse and customer, for a supply gap of gap_days (0 to 365) over horizon_days (1 to 90)."""
        path = "/cover-projection"
        if customers is not None and customers not in CUSTOMERS:
            raise ApiBadRequest(f"customers must be one of {', '.join(CUSTOMERS)}, got {customers!r}; nothing was sent", status=400, code="bad_customers", path=path, value=customers)
        return self._get("getCoverProjection", path, {"as_of": self._day(as_of), "itm_key": check_key("itm_key", itm_key), "customers": customers,
                                                      "gap_days": None if gap_days is None else _int("gap_days", gap_days, 0, 365, path), "horizon_days": None if horizon_days is None else _int("horizon_days", horizon_days, 1, 90, path)})

    def case_log(self, as_of: Any, cas_key: str) -> Answer:
        """GET /case-log (getCaseLog): the options, the approval, the cost and the outcome of one supply case as of a day."""
        return self._get("getCaseLog", "/case-log", {"as_of": self._day(as_of), "cas_key": check_key("cas_key", cas_key)})

    def batch_trace(self, as_of: Any, bat_key: str | None = None, rcl_key: str | None = None) -> Answer:
        """GET /batch-trace (getBatchTrace): the customers that got a batch, what is left of it and the steps of its recall. Give a batch or a recall."""
        return self._get("getBatchTrace", "/batch-trace", self._batch_params(as_of, bat_key, rcl_key, "/batch-trace"))

    def item_profile(self, as_of: Any, itm_key: str, top: int | None = None) -> Answer:
        """GET /item-profile (getItemProfile): the whole supply picture of one item on a day; lists are cut to `top` rows (1 to 50)."""
        return self._get("getItemProfile", "/item-profile", {"as_of": self._day(as_of), "itm_key": check_key("itm_key", itm_key), "top": self._top(top, "/item-profile")})

    def supplier_profile(self, as_of: Any, pty_key: str, top: int | None = None) -> Answer:
        """GET /supplier-profile (getSupplierProfile): what depends on one supplier, what is open with it and what is known against its sites."""
        return self._get("getSupplierProfile", "/supplier-profile", {"as_of": self._day(as_of), "pty_key": check_key("pty_key", pty_key), "top": self._top(top, "/supplier-profile")})

    def case_dossier(self, as_of: Any, cas_key: str, top: int | None = None) -> Answer:
        """GET /case-dossier (getCaseDossier): one supply case with its item, signal, exposure, decisions and rule."""
        return self._get("getCaseDossier", "/case-dossier", {"as_of": self._day(as_of), "cas_key": check_key("cas_key", cas_key), "top": self._top(top, "/case-dossier")})

    def batch_dossier(self, as_of: Any, bat_key: str | None = None, rcl_key: str | None = None, top: int | None = None) -> Answer:
        """GET /batch-dossier (getBatchDossier): where one batch came from, where it went and whether a recall or a case holds it. Give a batch or a recall."""
        return self._get("getBatchDossier", "/batch-dossier", {**self._batch_params(as_of, bat_key, rcl_key, "/batch-dossier"), "top": self._top(top, "/batch-dossier")})

    def customer_exposure(self, as_of: Any, cus_key: str, *, window_days: int | None = None, top: int | None = None) -> Answer:
        """GET /customer-exposure (getCustomerExposure): what one customer received in the window (1 to 365 days) and which of it is recalled, under an open case or about to run out."""
        path = "/customer-exposure"
        return self._get("getCustomerExposure", path, {"as_of": self._day(as_of), "cus_key": check_key("cus_key", cus_key), "top": self._top(top, path),
                                                       "window_days": None if window_days is None else _int("window_days", window_days, 1, 365, path)})

    def _top(self, top: int | None, path: str) -> int | None:
        return None if top is None else _int("top", top, 1, 50, path)

    def _batch_params(self, as_of: Any, bat_key: str | None, rcl_key: str | None, path: str) -> dict[str, Any]:
        if (bat_key is None) == (rcl_key is None):
            raise ApiBadRequest("pass exactly one of bat_key and rcl_key (a batch or a recall); nothing was sent", status=400, code="bad_parameter", path=path, value=(bat_key, rcl_key))
        return {"as_of": self._day(as_of), "bat_key": check_key("bat_key", bat_key) if bat_key else None, "rcl_key": check_key("rcl_key", rcl_key) if rcl_key else None}

    # ---- the table calls ----------------------------------------------------------------------------------------------------------------------------
    def list(self, entity: str, *, q: str | None = None, limit: int | None = None, cursor: str | None = None, as_of: Any = None, **filters: Any) -> Page:
        """GET one page of a table list (substance, item, site, supplier, purchase_order, customer, case, batch): q searches the text columns, a filter is field=value or field='contains:text'."""
        e = ENTITIES.get(entity)
        if e is None:
            raise ApiBadRequest(f"entity {entity!r} is not a list of the pharma API; use one of {', '.join(ENTITIES)}; nothing was sent", status=400, code="bad_entity", path="", value=entity)
        params: dict[str, Any] = {"limit": None if limit is None else _int("limit", limit, 1, 200, e.path), "cursor": cursor, "as_of": None if as_of is None else self._day(as_of)}
        if q is not None:
            if not isinstance(q, str) or not 2 <= len(q) <= 64 or CONTROL.search(q):
                raise ApiBadRequest(f"q must be 2 to 64 characters without control characters, got {q!r}; nothing was sent", status=400, code="bad_q", path=e.path, value=q)
            params["q"] = q
        for name, value in filters.items():
            if name in RESERVED or not FILTER_NAME.fullmatch(name):
                raise ApiBadRequest(f"{name!r} cannot be a filter (limit, cursor, q and as_of have their own arguments; a filter is a column name); nothing was sent", status=400, code="bad_filter", path=e.path, value=name)
            if isinstance(value, (dt.date, str, int, float)) and not isinstance(value, bool):
                params[name] = value
            else:
                raise ApiBadRequest(f"filter {name} must be text, a number or a date (for several values write 'in:a,b'), got {value!r}; nothing was sent", status=400, code="bad_filter", path=e.path, value=value)
        answer = self._get(f"list{''.join(w.title() for w in entity.split('_'))}s", e.path, params)
        items = answer.body.get("items")
        if not isinstance(items, list) or "next_cursor" not in answer.body:
            raise ApiTruncated(f"GET {e.path} answered 200 without items or next_cursor: it is not a page. Check the base address of the client.", status=200, code="not_a_page", path=e.path, value=None)
        return Page(tuple(items), answer.body["next_cursor"], answer)

    def get(self, entity: str, key: str, as_of: Any = None) -> Answer:
        """GET one record of a table by its key; the record is in body[<name>] ("item", "substance" and so on come as "item": the API calls it `item` for every list)."""
        e = ENTITIES.get(entity)
        if e is None:
            raise ApiBadRequest(f"entity {entity!r} is not a list of the pharma API; use one of {', '.join(ENTITIES)}; nothing was sent", status=400, code="bad_entity", path="", value=entity)
        return self._get(f"get{''.join(w.title() for w in entity.split('_'))}s", f"{e.path}/{check_key(e.key_column, key)}", {"as_of": None if as_of is None else self._day(as_of)})

    def pages(self, entity: str, *, q: str | None = None, limit: int = 200, as_of: Any = None, max_pages: int = MAX_PAGES, **filters: Any) -> Iterator[Page]:
        """The pages of a list one after the other, by next_cursor; a cursor that does not advance or more than max_pages pages is ApiTruncated, never a shorter list."""
        cursor: str | None = None
        seen: set[str] = set()
        for _ in range(max_pages):
            page = self.list(entity, q=q, limit=limit, cursor=cursor, as_of=as_of, **filters)
            yield page
            if page.next_cursor is None:
                return
            if page.next_cursor in seen or page.next_cursor == cursor:
                raise ApiTruncated(f"the cursor {page.next_cursor!r} of {ENTITIES[entity].path} does not advance; the API repeated a page", status=200, code="cursor_loop", path=ENTITIES[entity].path, value=page.next_cursor)
            seen.add(page.next_cursor)
            cursor = page.next_cursor
        raise ApiTruncated(f"{ENTITIES[entity].path} has more than {max_pages} pages of {limit} rows; narrow it with q or a filter", status=200, code="too_many_pages", path=ENTITIES[entity].path, value=max_pages)

    def enums(self) -> Mapping[str, Any]:
        """GET /meta/enums (getMetaEnums): the values of every enum filter of the lists."""
        enums = self._get("getMetaEnums", "/meta/enums", {}).body.get("enums")
        if not isinstance(enums, Mapping):
            raise ApiTruncated("GET /meta/enums answered 200 without enums", status=200, code="not_enums", path="/meta/enums", value=None)
        return enums

    def health(self) -> Mapping[str, Any]:
        """GET /health (getHealth): the status and version of the service; needs no login and reads no database."""
        return self._get("getHealth", "/health", {}).body
