"""Loaders of halvaro-finance (ADR 0026): the input frames of the finance functions, read from the estate through the business database's SQL (MCP) server and typed
and checked by the entity models (model.py, generated from the data contract), and the computed results the finance API owns. The domain functions of this
library never import this module.

    from halvaro.core.estate import EstateClient, HeadersHelper
    from halvaro.finance import budget_variance, load
    client = EstateClient(token=HeadersHelper("python3 ~/.kb-mcp/headers.py"))     # in a Lab; in an app: ForwardedToken of the request
    budget_line, cost_centre_actual = load.budget_inputs(client, "CC-0001", "2026-03")
    result = budget_variance(budget_line, cost_centre_actual, version=load.approved_budget_version(budget_line))

Every loader takes the client the caller made (the library reads no credential) and filters on the server: a loader never reads a whole table it does not need.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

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
