"""View helpers for a cockpit app on the pharma API (templates/fastapi-htmx, kind cockpit): pure functions on the answers the client returned. No call, no estate layer, no credential.

    api = PharmaApi(client)
    answer = api.item_profile(as_of, "PHITM-000001", top=5)
    frame = cockpit.cover_by_warehouse(answer)              # a frame for a table of the screen
    prov = cockpit.trace(answer, "cover.n_customers_running_out", table="pharma_core.item")     # the fields of the template's Prov (api(...))

The new operations take an `as_of` day the way the finance cockpit takes a month: `as_of_of(value, data_date)` is the equal of `period_of`, `as_of_choices` fills the selector, `SCREENS` lists the
screens with the operation each reads. A composite list of an answer ({rows, shown, total}) becomes a frame whose `attrs` hold `shown` and `total`, so a screen can say "3 of 150".
Restricted columns are never in these frames: the client refuses an answer that holds one.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from .client import APP
from .keys import check_as_of
from .results import Answer

SOURCE = "Pharma API"            # the label of the source band, as the API's title says it (HalSupply)


@dataclasses.dataclass(frozen=True)
class Screen:
    """One screen of the cockpit: its key, address, title, the question it answers and the operation (or list) it reads."""

    key: str
    path: str
    title: str
    question: str
    operation: str


SCREENS: tuple[Screen, ...] = (
    Screen("overview", "", "Overview", "Which items depend on one supplier or one site, and does anything need attention?", "getSupplyDependency"),
    Screen("item", "item", "Item", "How long does the stock last, and which signals point at this item?", "getItemProfile"),
    Screen("cover", "cover", "Cover", "Which customers run out within the horizon, and where?", "getCoverProjection"),
    Screen("signals", "signals", "Signals", "What do the internal and external signals say, and how high is the score?", "getSupplySignals"),
    Screen("case", "case", "Case", "What was decided in the case, by whom, and what did it cost?", "getCaseDossier"),
    Screen("recall", "recall", "Recall", "Which customers got the batch, and which steps are open?", "getBatchTrace"),
    Screen("customer", "customer", "Customer", "What did this customer receive, and which cases touch it?", "getCustomerExposure"),
    Screen("supplier", "supplier", "Supplier", "Which items and sites depend on this supplier?", "getSupplierProfile"),
)
BY_KEY = {s.key: s for s in SCREENS}


def as_of_of(value: Any, data_date: str | dt.date, default: str | dt.date | None = None) -> dt.date:
    """The day to show: `value` when it is a real day not after the data date, else `default`, else the data date. Never raises on a bad value from a URL."""
    last = check_as_of(data_date)
    fallback = check_as_of(default, last) if default is not None else last
    try:
        return check_as_of(value, last)
    except Exception:
        return fallback


def as_of_choices(data_date: str | dt.date, *, months: int = 6, extra: Sequence[str | dt.date] = ()) -> list[tuple[str, str]]:
    """(day, label) for a selector: the data date, the end of each of the `months` months before it, and the `extra` days, latest first, no day twice."""
    last = check_as_of(data_date)
    days = {last}
    year, month = last.year, last.month
    for _ in range(months):
        first = dt.date(year, month, 1)
        days.add(first - dt.timedelta(days=1))
        year, month = (first - dt.timedelta(days=1)).year, (first - dt.timedelta(days=1)).month
    days |= {check_as_of(d, last) for d in extra}
    return [(d.isoformat(), f"{d.day} {d.strftime('%B %Y')}" + (" (data date)" if d == last else "")) for d in sorted(days, reverse=True)]


def context_line(screen: str, as_of: str | dt.date) -> str:
    """Where a question was asked, for the assistant: the screen, its question and the day."""
    s = BY_KEY.get(screen)
    where = f"the {s.title} screen ({s.question})" if s else "the cockpit"
    return f"(Asked on {where}, as of {check_as_of(as_of).isoformat()}.)"


def _node(body: Mapping[str, Any], dotted: str) -> Any:
    node: Any = body
    for part in dotted.split("."):
        if not isinstance(node, Mapping) or part not in node:
            raise KeyError(f"the answer has no field {dotted!r} (stopped at {part!r}); fields: {', '.join(sorted(node)) if isinstance(node, Mapping) else type(node).__name__}")
        node = node[part]
    return node


def rows(answer: Answer, field: str) -> pd.DataFrame:
    """The records at a field of the answer as a frame: a list, or a composite {rows, shown, total} (then `attrs` hold shown and total). An empty list is an empty frame."""
    node = _node(answer.body, field)
    attrs: dict[str, Any] = {}
    if isinstance(node, Mapping) and "rows" in node:
        attrs = {"shown": node.get("shown"), "total": node.get("total")}
        node = node["rows"]
    if not isinstance(node, list):
        raise TypeError(f"field {field!r} of the answer is not a list of records")
    frame = pd.DataFrame(node)
    frame.attrs.update({"field": field, "operation": answer.operation, "as_of": answer.as_of, **attrs})
    return frame


def trace(answer: Answer, field: str | None = None, *, table: str | None = None) -> dict[str, Any]:
    """The keyword arguments of the template's `Prov` for a value read from this answer (a governed number): summary, source, app_url, operation, field, data_date, kind and, when given, the catalog table. `Prov(**trace(answer, "score.total", table="pharma_core.external_signal"))`; do not pass `kind` again. `trace_tables(answer)` names the tables the API read."""
    prov = answer.provenance
    data_date = (prov.data_date if prov else None) or answer.data_date
    rule = answer.rule_id
    summary = f"{SOURCE} · {answer.operation}" + (f" · {field}" if field else "") + (f" · rule {rule}" if rule else "") + (f" · data of {data_date}" if data_date else "")
    out: dict[str, Any] = {"summary": summary, "source": SOURCE, "app_url": APP, "operation": answer.operation, "field": field, "data_date": data_date, "kind": "governed_number", "table": table}
    return {k: v for k, v in out.items() if v is not None}


def trace_tables(answer: Answer) -> tuple[str, ...]:
    """The tables the API says it read (`provenance.source_tables`), for the catalog links."""
    prov = answer.provenance
    return prov.source_tables if prov else ()


# ---- frames of the screens ----------------------------------------------------------------------------------------------------------------------------
def dependency(answer: Answer) -> pd.DataFrame:
    """Items that depend on the anchor (a site or a substance) of a supply-dependency answer: share, packs, customers and the supplier."""
    return rows(answer, "items")


def cover_by_warehouse(answer: Answer) -> pd.DataFrame:
    """The warehouses of a cover projection or an item profile: on hand, daily demand, cover days, the day the stock runs out (`runs_out_day`, whole days after as_of, and `runs_out_on`, the date; both None when the API gives no run-out day)."""
    return rows(answer, "cover.warehouses" if "cover" in answer.body else "warehouses")


def customers_running_out(answer: Answer) -> pd.DataFrame:
    """The customers that run out, from a cover projection (`customers=running_out`) or a case dossier of a shortage; sorted by `runs_out_day` (a whole number of days after as_of), then by key. `runs_out_on` is the same day as a date."""
    field = "customers" if "customers" in answer.body else "shortage.customers_running_out"
    frame = rows(answer, field)
    if frame.empty or "runs_out_day" not in frame:
        return frame
    out = frame.sort_values(["runs_out_day", "cus_key"], kind="stable").reset_index(drop=True)
    out.attrs.update(frame.attrs)
    return out


def running_out_by_warehouse(answer: Answer) -> pd.DataFrame:
    """The count of customers that run out, by warehouse, from the answer's own counts."""
    body = answer.body
    node = body.get("totals", {}).get("by_warehouse_running_out") or body.get("cover", {}).get("by_warehouse_running_out") or body.get("shortage", {}).get("by_warehouse_running_out") or {}
    return pd.DataFrame(sorted(node.items()), columns=["wh_key", "n_customers_running_out"])


def signals(answer: Answer) -> pd.DataFrame:
    """The external signals of a supply-signals answer (all columns) or of an item profile (`signals.external`, fewer columns: no text, no fictional mark), newest first (supply-signals rows are marked fictional by the API). The internal warnings are `internal_warnings`; the score is `answer.body["score"]` (notes/cockpit-frames.md)."""
    frame = rows(answer, "external_signals" if "external_signals" in answer.body else "signals.external")
    if frame.empty:
        return frame
    out = frame.sort_values(["signal_date", "sig_key"], ascending=False, kind="stable").reset_index(drop=True)
    out.attrs.update(frame.attrs)
    return out


def score_components(answer: Answer) -> pd.DataFrame:
    """The parts of the score of a supply-signals answer: kind, count, weight and points (they add up to `score.total`; `alert_score` and `watch_score` are thresholds)."""
    return rows(answer, "score.components")


def internal_warnings(answer: Answer) -> pd.DataFrame:
    """The purchase order lines behind the internal warnings, one frame with the kind: pushed dates, short deliveries and unconfirmed lines."""
    parts = []
    for kind, field in (("pushed_date", "pushed_dates"), ("short_delivery", "short_deliveries"), ("unconfirmed_line", "unconfirmed_lines")):
        part = rows(answer, field)
        if not part.empty:
            parts.append(part.assign(kind=kind))
    if not parts:
        return pd.DataFrame(columns=["kind", "po_key", "line_no"])
    out = pd.concat(parts, ignore_index=True)
    return out[["kind", "po_key", "line_no", *[c for c in out.columns if c not in ("kind", "po_key", "line_no")]]]


def case_options(answer: Answer) -> pd.DataFrame:
    """The options of a case log or case dossier in their order, with the decision (pending, approved, rejected) and the cost."""
    return rows(answer, "options")


def recall_steps(answer: Answer) -> pd.DataFrame:
    """The steps of every recall of a batch trace, one row each with its rcl_key and level; open steps first."""
    parts = []
    for recall in answer.body.get("recalls") or []:
        steps = pd.DataFrame(recall.get("steps") or [])
        if not steps.empty:
            parts.append(steps.assign(rcl_key=recall["rcl_key"], level=recall.get("level")))
    if not parts:
        return pd.DataFrame(columns=["rcl_key", "level", "rac_key", "action_type", "status"])
    out = pd.concat(parts, ignore_index=True)
    return out.sort_values(["status", "rcl_key", "action_date"], kind="stable").reset_index(drop=True)


def batch_customers(answer: Answer) -> pd.DataFrame:
    """The customers that got the batch of a batch trace or batch dossier, with packs and the shipping days."""
    return rows(answer, "customers")


def exposure(answer: Answer, part: str = "received") -> pd.DataFrame:
    """One part of a customer-exposure answer: `received` (the items the customer got: item, lines, batches, packs, first and last shipped, under_open_case), `open_cases` or `recalled_batches`. A cut list: see `attrs["shown"]` and `["total"]`."""
    if part not in ("received", "open_cases", "recalled_batches"):
        raise ValueError(f"part must be received, open_cases or recalled_batches, got {part!r}")
    return rows(answer, part)


def supplier_items(answer: Answer) -> pd.DataFrame:
    """The items that depend on the supplier of a supplier profile."""
    return rows(answer, "items")


def supplier_sites(answer: Answer) -> pd.DataFrame:
    """The sites of a supplier profile with the packs that depend on each."""
    return rows(answer, "sites")


def headline(answer: Answer) -> dict[str, Any]:
    """The figures a screen shows at the top, as the answer states them (never recounted): the scalars of `totals`, and of `cover` (item profile) or `shortage` (case dossier); `totals` wins on a name both have."""
    out: dict[str, Any] = {}
    for key in ("totals", "cover", "shortage"):
        node = answer.body.get(key)
        if isinstance(node, Mapping):
            for name, value in node.items():
                if not isinstance(value, (Mapping, list)):
                    out.setdefault(name, value)
    return out
