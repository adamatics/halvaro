"""Loaders of halvaro-finance (ADR 0026): the input frames of the finance functions, read from the estate through the business database's SQL (MCP) server and typed
and checked by the entity models (model.py, generated from the data contract), and the computed results the finance API owns. The domain functions of this
library never import this module.

    from halvaro.core.estate import EstateClient, HeadersHelper
    from halvaro.finance import budget_variance, load
    client = EstateClient(token=HeadersHelper("python3 ~/.kb-mcp/headers.py"))     # in a Lab; in an app: ForwardedToken of the request
    budget_line, cost_centre_actual = load.budget_inputs(client, "CC-0001", "2026-03")
    result = budget_variance(budget_line, cost_centre_actual, version=load.approved_budget_version(budget_line))

Every loader takes the client the caller made (the library reads no credential) and filters on the server: a loader never reads a whole table it does not need.

The tables of the Finance and Procurement REST APIs have their own functions (`api_trial_balance`, `api_project_financials`, `api_purchase_orders`, `api_price_lists`, `api_suppliers`). They
call the one loader of the estate, `halvaro.core.load_api_table`, and raise its errors (`ApiError` of `halvaro.core.errors` and its subclasses). Only what is specific to these two APIs is
here: which filters a call needs (an entity and a month; a supplier), the default filter of the purchase order list (open orders only), and `PeriodWithoutData`.

    from halvaro.finance import load
    tb = load.api_trial_balance(client, ["LE-01"], ["2026-09", "2026-10"])      # client: httpx.Client with the base address and the token of the Finance API
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd
import yaml
from halvaro.core import load_api_records, load_api_table, snapshot
from halvaro.core.errors import ApiBadRequest, ApiNotFound, ApiTruncated, ApiUnavailable
from halvaro.core.estate import ApiResult, EstateError, SqlLoader

from . import model

SQL_SERVER = "halvaro-mcp-business"       # the SQL (MCP) server of the business database: schema finance among others
FINANCE_API = "halvaro-finance-api"


def loader(client: Any, **options: Any) -> SqlLoader:
    """A SqlLoader for the finance tables (options: page_rows, row_budget)."""
    return SqlLoader(client, SQL_SERVER, model.TABLES, **options)


def months(year: int) -> list[str]:
    """The twelve periods (YYYY-MM) of a calendar year: the fiscal year of both Halvaro companies."""
    return [f"{year:04d}-{m:02d}" for m in range(1, 13)]


def budget_inputs(client: Any, cc_key: str, period: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The inputs of budget_variance for one cost centre and month: (budget_line, cost_centre_actual), every budget version of that month."""
    ld = loader(client)
    return (ld.load("finance", "budget_line", where={"cc_key": cc_key, "period": period}),
            ld.load("finance", "cost_centre_actual", where={"cc_key": cc_key, "period": period}))


def approved_budget_version(budget_line: pd.DataFrame) -> str:
    """The budget version of the lines, when they hold exactly one (the API's getBudgetVariance names the approved one in budget_version)."""
    versions = sorted(budget_line["budget_version"].dropna().unique())
    if len(versions) != 1:
        raise EstateError(f"the budget lines hold {len(versions)} versions ({', '.join(versions) or 'none'}); pass the one you mean")
    return str(versions[0])


def statement_inputs(client: Any, le_key: str, fiscal_year: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """The inputs of statement_from_ledger for one company and fiscal year: (trial_balance of the twelve months, gl_account, statutory_map_line)."""
    ld = loader(client)
    return (ld.load("finance", "trial_balance", where={"le_key": le_key, "period": months(fiscal_year)}),
            ld.load("finance", "gl_account"),
            ld.load("finance", "statutory_map_line"))


def cash_forecast_inputs(client: Any, le_key: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The inputs of cash_forecast_checks for one company: (cash_forecast, bank_balance). The check compares a forecast's opening cash with the bank balances
    of its forecast date, so only the balances of those dates are read (not the daily balances of every year)."""
    ld = loader(client)
    forecast = ld.load("finance", "cash_forecast", where={"le_key": le_key})
    dates = sorted({d.date().isoformat() for d in forecast["forecast_date"].dropna()})
    if not dates:
        return forecast, ld.load("finance", "bank_balance", where={"le_key": le_key, "balance_date": ["1900-01-01"]})
    return forecast, ld.load("finance", "bank_balance", where={"le_key": le_key, "balance_date": dates})


def api_budget_variance(client: Any, cc_key: str, period: str) -> ApiResult:
    """The finance API's computed budget variance of one cost centre and month (getBudgetVariance): the result the service owns, for display or comparison."""
    result: ApiResult = client.api(FINANCE_API, "budget-variance", {"cc_key": cc_key, "period": period})
    return result


# ---- the tables of the Finance and Procurement APIs, through the loader of the estate (halvaro.core.apiload) ----------------------------------------
PO_STATUSES = ("open", "partially_received", "received", "cancelled")       # the values of the status of a purchase order (procurement.openapi.yaml); the API alone answers the open ones
_SORT = {"finance.trial_balance": ["le_key", "period", "gl_key"], "finance.project_financials": ["prj_key", "period"], "procurement.purchase_order": ["po_key"],
         "procurement.price_list": ["sup_key", "itm_key", "valid_from"], "procurement.supplier": ["sup_key"]}      # the key of each table: the order of its frame
_KEYS = {"le_key": (r"LE-[0-9]{2}", "LE-01"), "period": (r"[0-9]{4}-(0[1-9]|1[0-2])", "2026-10"), "prj_key": (r"PRJ-[0-9]{6}", "PRJ-000999"),
         "sup_key": (r"SUP-[0-9]{6}", "SUP-000999"), "itm_key": (r"ITM-[0-9]{6}", "ITM-009999")}


class PeriodWithoutData(ApiNotFound):
    """404 of the Finance API for a month of a project that exists: the project has no row in that month (the API answers 404 for it, a trial balance answers an empty list). A finance case only."""


def api_document(client: Any) -> Mapping[str, Any]:
    """The OpenAPI document that an API serves at /openapi.yaml, parsed. Pass it as `spec` to the loaders below to read it once for several calls.

    Args:
        client: An object with get(path, params=...) for the API.

    Returns:
        dict: the parsed document.

    Raises:
        ApiUnavailable: the API did not serve its document (status other than 200).
        ApiTruncated: the answer is not an OpenAPI document.
    """
    answer = client.get("/openapi.yaml")
    if answer.status_code != 200:
        raise ApiUnavailable(f"GET /openapi.yaml answered {answer.status_code}: the API did not serve its document. Pass spec= (the parsed file) to the loader.", status=int(answer.status_code), code="no_document", path="/openapi.yaml", value=None)
    doc = yaml.safe_load(answer.text)
    if not isinstance(doc, dict) or "paths" not in doc:
        raise ApiTruncated("GET /openapi.yaml answered 200 with something that is not an OpenAPI document. Check the base address of the client.", status=200, code="not_a_document", path="/openapi.yaml", value=None)
    return doc


def _check(name: str, value: Any, path: str) -> str:
    pattern, example = _KEYS[name]
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ApiBadRequest(f"{name} {value!r} does not look like {example}. Pass {name} as in {example}; nothing was sent.", status=400, code=f"bad_{name}", path=path, value=value)
    return value


def _list(name: str, values: Any, path: str) -> list[str]:
    if isinstance(values, str) or not isinstance(values, Iterable):
        raise ApiBadRequest(f"{name} must be a list of keys, not {values!r}. Pass [{values!r}]; nothing was sent.", status=400, code=f"bad_{name}", path=path, value=values)
    return list(dict.fromkeys(_check(name.removesuffix("s"), v, path) for v in values))      # a key given twice is read once: its rows are not doubled


def _finish(frame: pd.DataFrame, table: str, path: str) -> pd.DataFrame:
    """Rows in the order of the key of the table; a key twice means pages that overlapped or an API that repeats a row."""
    key = _SORT[table]
    frame = frame.sort_values(key, kind="stable").reset_index(drop=True)
    twice = frame[frame.duplicated(key, keep=False)]
    if len(twice):
        shown = twice.iloc[0][key].tolist()
        raise ApiTruncated(f"{len(twice)} rows of {table} share a key ({', '.join(key)}), for example {shown}. Pages overlapped or the API repeated a row; call again, and tell the owner of the API if it stays.",
                           status=200, code="duplicate_key", path=path, value=shown)
    return frame


def _columns(table: str) -> list[str]:
    """The columns of a table without the restricted ones, as the loader gives them for an empty answer."""
    snap = snapshot.load()
    cut = {c.rsplit(".", 1)[1] for c in snap["restricted_columns"] if c.startswith(table + ".")}
    return [c.rsplit(".", 1)[1] for c in snap["columns"] if c.startswith(table + ".") and c.rsplit(".", 1)[1] not in cut]


def _put(frames: list[pd.DataFrame], columns: list[str]) -> pd.DataFrame:
    """The frames of the calls one after the other (an empty answer has the columns of the others, or `columns` when there is no call)."""
    full = [f for f in frames if len(f)]
    if full:
        return pd.concat(full, ignore_index=True)
    return frames[0] if frames else pd.DataFrame({c: pd.Series([], dtype=object) for c in columns})


def api_trial_balance(client: Any, le_keys: Iterable[str], periods: Iterable[str], *, spec: Mapping[str, Any] | None = None) -> pd.DataFrame:
    """finance.trial_balance through GET /trial-balance: one call for each legal entity and month, rows in the order of the table key.

    Args:
        client: An object with get(path, params=...) for the Finance API (httpx.Client with the base address and the token).
        le_keys: The legal entity keys (LE-01); the API has no list of them. Pass a list, not one text.
        periods: The months (2026-10), each read for each entity.
        spec: The OpenAPI document of the API (`api_document(client)`); read from the API when left out.

    Returns:
        pandas.DataFrame: the columns of the table; a month without rows of a known entity adds no row, and no row at all gives an empty frame with the columns.

    Raises:
        ApiBadRequest: a key or month that does not look like one (nothing is sent), or 400 or 422 of the API.
        ApiNotFound: an entity that does not exist (404).
        ApiRefused: 401, 403 or a redirect to a sign-in page.
        ApiUnavailable: 429, 502, 503, 504 or no answer after the retries.
        ApiTruncated: an answer that is not JSON or has no items, or a key twice.
        FrameError: a column of the table that the answer lacks.
        RestrictedColumnRefusal: a restricted column in the answer.
    """
    path, spec = "/trial-balance", spec if spec is not None else api_document(client)
    entities, months = _list("le_keys", le_keys, path), _list("periods", periods, path)
    parts = [load_api_table(client, path, {"le_key": le, "period": m}, table="finance.trial_balance", paged=False, spec=spec) for le in entities for m in months]
    return _finish(_put(parts, _columns("finance.trial_balance")), "finance.trial_balance", path)


def api_project_financials(client: Any, prj_keys: Iterable[str], period: str | None = None, *, spec: Mapping[str, Any] | None = None) -> pd.DataFrame:
    """finance.project_financials through GET /project-financials/{prj_key}: every month of each project, or one month.

    Args:
        client: An object with get(path, params=...) for the Finance API.
        prj_keys: The project keys (PRJ-000001); the API has no list of them.
        period: One month (2026-10), or None for every month of each project.
        spec: The OpenAPI document of the API; read from the API when left out.

    Returns:
        pandas.DataFrame: the columns of the table, rows in the order of the table key.

    Raises:
        ApiBadRequest: a key or month that does not look like one (nothing is sent), or 400 or 422 of the API.
        ApiNotFound: a project that does not exist (404).
        PeriodWithoutData: a month without data of a project that exists (the API answers 404; a kind of ApiNotFound).
        ApiRefused: 401, 403 or a redirect to a sign-in page.
        ApiUnavailable: 429, 502, 503, 504 or no answer after the retries.
        ApiTruncated: an answer that is not JSON or has no items, or a key twice.
        FrameError: a column of the table that the answer lacks.
        RestrictedColumnRefusal: a restricted column in the answer.
    """
    path, spec = "/project-financials/{key}", spec if spec is not None else api_document(client)
    projects = _list("prj_keys", prj_keys, path)
    month = {"period": _check("period", period, path)} if period is not None else {}
    parts = []
    for prj in projects:
        try:
            parts.append(load_api_table(client, path, month, keys=[prj], table="finance.project_financials", paged=False, spec=spec))
        except ApiNotFound as e:
            if not month:
                raise
            load_api_table(client, path, {}, keys=[prj], table="finance.project_financials", paged=False, spec=spec)     # a project that does not exist raises here, with its own 404
            raise PeriodWithoutData(f"Project {prj} has no data in {period}. The Finance API answers 404 for a month without a row of a project that exists; read without a period to see its months.",
                                    status=e.status, code=e.code, path=e.path, value=period) from e
    return _finish(_put(parts, _columns("finance.project_financials")), "finance.project_financials", path)


def api_purchase_orders(client: Any, statuses: Iterable[str] | None = None, prj_key: str | None = None, *, spec: Mapping[str, Any] | None = None) -> pd.DataFrame:
    """procurement.purchase_order through GET /purchase-orders. The API alone answers the open orders (1 265 of 72 569 rows): without `statuses` all four statuses are read, one after the other.

    Args:
        client: An object with get(path, params=...) for the Procurement API.
        statuses: A list of open, partially_received, received, cancelled; None reads all four. One text is refused.
        prj_key: Only the orders of this project.
        spec: The OpenAPI document of the API; read from the API when left out.

    Returns:
        pandas.DataFrame: the columns of the table, rows in the order of po_key; no order gives an empty frame with the columns.

    Raises:
        ApiBadRequest: a status that is not one of the four, a project key that does not look like one (nothing is sent), or 400 or 422 of the API.
        ApiRefused: 401, 403 or a redirect to a sign-in page.
        ApiUnavailable: 429, 502, 503, 504 or no answer after the retries.
        ApiTruncated: a page that is not a page, a cursor that does not advance, more than 1000 rows in a page, or a key twice.
        FrameError: a column of the table that the answer lacks.
        RestrictedColumnRefusal: a restricted column in the answer.
    """
    path, spec = "/purchase-orders", spec if spec is not None else api_document(client)
    wanted = list(dict.fromkeys(PO_STATUSES if statuses is None else statuses)) if not isinstance(statuses, str) else [statuses]
    bad = [s for s in wanted if s not in PO_STATUSES] if not isinstance(statuses, str) else wanted
    if bad:
        raise ApiBadRequest(f"A status of a purchase order is one of {', '.join(PO_STATUSES)}, not {bad[0]!r}; the API answers an empty list for another word. Pass statuses as a list of them, or leave it out for all four.",
                            status=400, code="bad_status", path=path, value=statuses)
    params = {"prj_key": _check("prj_key", prj_key, path)} if prj_key is not None else {}
    frame = load_api_table(client, path, params, sweep={"status": wanted}, table="procurement.purchase_order", spec=spec)
    return _finish(frame, "procurement.purchase_order", path)


def api_price_lists(client: Any, sup_keys: Iterable[str], itm_key: str | None = None, *, spec: Mapping[str, Any] | None = None) -> pd.DataFrame:
    """procurement.price_list through GET /price-lists, one supplier at a time (the API refuses the whole list: more than 1 000 rows share one cursor value).

    Args:
        client: An object with get(path, params=...) for the Procurement API.
        sup_keys: The supplier keys (SUP-000001), one list for each.
        itm_key: Only the prices of this item.
        spec: The OpenAPI document of the API; read from the API when left out.

    Returns:
        pandas.DataFrame: the columns of the table, rows in the order of the table key; a known supplier without a price list adds no row.

    Raises:
        ApiBadRequest: a key that does not look like one (nothing is sent), or 400 or 422 of the API.
        ApiNotFound: an empty list of a supplier that does not exist (the supplier is asked).
        ApiRefused: 401, 403 or a redirect to a sign-in page.
        ApiUnavailable: 429, 502, 503, 504 or no answer after the retries.
        ApiTruncated: a page that is not a page, a cursor that does not advance, more than 1000 rows in a page, or a key twice.
        FrameError: a column of the table that the answer lacks.
        RestrictedColumnRefusal: a restricted column in the answer.
    """
    path, spec = "/price-lists", spec if spec is not None else api_document(client)
    suppliers = _list("sup_keys", sup_keys, path)
    parts = []
    for sup in suppliers:
        got = load_api_table(client, path, {"sup_key": sup, **({"itm_key": _check("itm_key", itm_key, path)} if itm_key is not None else {})}, table="procurement.price_list", spec=spec)
        if not len(got):
            load_api_records(client, "/suppliers/{key}", [sup], table="procurement.supplier", spec=spec)      # the API answers an empty list for a supplier it does not know; the supplier itself says 404
        parts.append(got)
    return _finish(_put(parts, _columns("procurement.price_list")), "procurement.price_list", path)


def api_suppliers(client: Any, sup_keys: Iterable[str], *, spec: Mapping[str, Any] | None = None) -> pd.DataFrame:
    """procurement.supplier through GET /suppliers/{id}, one row for each key (the frame never has fewer rows than keys).

    Args:
        client: An object with get(path, params=...) for the Procurement API.
        sup_keys: The supplier keys (SUP-000001).
        spec: The OpenAPI document of the API; read from the API when left out.

    Returns:
        pandas.DataFrame: the columns of the table, one row for each key, in the order of the table key.

    Raises:
        ApiBadRequest: a key that does not look like one (nothing is sent), or 400 or 422 of the API.
        ApiNotFound: a supplier that does not exist (404).
        ApiRefused: 401, 403 or a redirect to a sign-in page.
        ApiUnavailable: 429, 502, 503, 504 or no answer after the retries.
        ApiTruncated: an answer that is not one record, or a key twice.
        FrameError: a column of the table that the answer lacks.
        RestrictedColumnRefusal: a restricted column in the answer.
    """
    path, spec = "/suppliers/{key}", spec if spec is not None else api_document(client)
    return _finish(load_api_records(client, path, _list("sup_keys", sup_keys, path), table="procurement.supplier", spec=spec), "procurement.supplier", path)
