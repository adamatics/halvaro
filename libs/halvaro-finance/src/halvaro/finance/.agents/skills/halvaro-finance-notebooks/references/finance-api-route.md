# From the Finance and Procurement APIs to a trial balance check

Notebook `notebooks/finance-api-route.ipynb` of halvaro-finance, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** How does an app get the trial balance, the project figures and the purchase orders from the Finance and Procurement APIs, and what does it get when the API does not know the entity, has no data for a month, or hides rows behind a default filter?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `translation_check` | you check the rounding of the line by line EUR to DKK translation of a trial balance at each fiscal year end. | [translation_check](../../halvaro-finance-reference/references/translation_check.md) |

## Steps

The library never opens a connection: the app hands it a client, anything with `get(path, params=...)` such as an `httpx.Client` that carries the base address and the token. The finance loaders in `halvaro.finance.load` (`api_trial_balance`, `api_project_financials`, `api_purchase_orders`, `api_price_lists`, `api_suppliers`) call the one loader of the estate, `halvaro.core.load_api_table`, and raise its errors. This notebook has no network: a small service made of `httpx.MockTransport` answers from frames made in the notebook, in pages, and fails once to show a retry. The frames play the part of the tables behind the API.

```python
import json

import httpx
import pandas as pd
import yaml

from halvaro.core import snapshot
from halvaro.finance import load

BASE = "https://api.halvaro.example/finance/v1"
KINDS = {"str": {"type": "string"}, "int": {"type": "integer"}, "float": {"type": "number"}, "date": {"type": "string", "format": "date"}, "bool": {"type": "boolean"}}


def columns_of(table, kinds):
    """The columns of a table in the order of the snapshot, with the kind of each (text unless the kinds say otherwise)."""
    return {c.rsplit(".", 1)[1]: kinds.get(c.rsplit(".", 1)[1], "str") for c in snapshot.load()["columns"] if c.startswith(table + ".")}


def document(paths):
    """A small OpenAPI document: path -> (columns with kinds, filters). The service gives its real one at /openapi.yaml."""
    def item(cols):
        return {"properties": {c: KINDS[k] for c, k in cols.items()}}
    return {"paths": {p: {"get": {"parameters": [{"name": n, "in": "query"} for n in ("limit", "cursor", *filters)],
                                  "responses": {"200": {"content": {"application/json": {"schema": {"properties": {"items": {"type": "array", "items": item(cols)}, "next_cursor": {}}}}}}}}}
                      for p, (cols, filters) in paths.items()}}


def records(frame):
    return json.loads(frame.to_json(orient="records", date_format="iso", date_unit="s"))


def problem(status, code, detail, advice):
    return httpx.Response(status, json={"status": status, "code": code, "detail": detail, "try": advice})
```

Step 1. The tables behind the APIs: the trial balance of the two companies for two months (the German one in EUR, translated at the fixed rate), the figures of one project in two months, and six purchase orders in three statuses.

```python
TB_KINDS = {"opening_balance": "float", "debit": "float", "credit": "float", "closing_balance": "float", "closing_balance_dkk": "float"}
PF_KINDS = {c: "float" for c in columns_of("finance.project_financials", {}) if c not in ("le_key", "prj_key", "period", "currency")}
PO_KINDS = {"line_count": "int", "payment_terms_days": "int", "total_value": "float", "expedite": "bool", "order_date": "date", "promised_date": "date", "requested_date": "date"}
TB, PF, PO = (columns_of(t, k) for t, k in (("finance.trial_balance", TB_KINDS), ("finance.project_financials", PF_KINDS), ("procurement.purchase_order", PO_KINDS)))

rate = 7.46      # the fixed rate of the estate (the library reads it as a fact; the notebook only needs it to make EUR lines that agree with it)
tb_rows = [("LE-01", p, g, 0.0, 1000.0 + i, 0.0, 1000.0 + i, "DKK", 1000.0 + i) for p in ("2025-11", "2025-12") for i, g in enumerate(("GL-1000", "GL-2000"))]
tb_rows += [("LE-02", p, g, 0.0, 100.0 + i, 0.0, 100.0 + i, "EUR", round((100.0 + i) * rate, 2)) for p in ("2025-11", "2025-12") for i, g in enumerate(("GL-1000", "GL-2000"))]
tb_src = pd.DataFrame(tb_rows, columns=["le_key", "period", "gl_key", "opening_balance", "debit", "credit", "closing_balance", "currency", "closing_balance_dkk"])[list(TB)]
pf_src = pd.DataFrame([{**{c: 0.0 for c in PF}, "le_key": "LE-01", "prj_key": "PRJ-900001", "period": p, "currency": "DKK", "contract_value": 500000.0 + n} for n, p in enumerate(("2025-11", "2025-12"))])[list(PF)]
po_src = pd.DataFrame([{**{c: "x" for c in PO}, "po_key": f"PO-{n:06d}", "status": s, "line_count": 1, "payment_terms_days": 30, "total_value": 100.0 * n, "expedite": False,
                        "order_date": pd.Timestamp("2025-03-01").date(), "promised_date": None, "requested_date": pd.Timestamp("2025-03-15").date()}
                       for n, s in enumerate(["open", "open", "received", "received", "received", "cancelled"], 1)])[list(PO)]
DOC = document({"/trial-balance": (TB, ("le_key", "period")), "/project-financials/{prj_key}": (PF, ("period",)), "/purchase-orders": (PO, ("status", "prj_key"))})
busy = {"left": 1}


def handler(request):
    path, q = request.url.path.removeprefix("/finance/v1"), dict(request.url.params)
    if path == "/openapi.yaml":
        return httpx.Response(200, text=yaml.safe_dump(DOC))
    if path == "/trial-balance":
        if q["le_key"] not in set(tb_src.le_key):
            return problem(404, "not_found", f"No legal entity with key {q['le_key']}.", "Check the key.")
        return httpx.Response(200, json={"items": records(tb_src[(tb_src.le_key == q["le_key"]) & (tb_src.period == q["period"])]), "totals": {}})       # a month without rows is an empty list
    if path.startswith("/project-financials/"):
        rows = pf_src[pf_src.prj_key == path.rsplit("/", 1)[1]]
        if "period" in q:
            rows = rows[rows.period == q["period"]]
        if rows.empty:
            return problem(404, "not_found", "No project financials for that project and month.", "Check the key and the month.")        # as the real API: 404 also for a month without data
        return httpx.Response(200, json={"items": records(rows), "totals": {}})
    if path == "/purchase-orders":
        if busy["left"]:
            busy["left"] -= 1
            return problem(503, "unavailable", "The service is busy.", "Try again.")
        rows = po_src[po_src.status == q.get("status", "open")].sort_values("po_key")                       # the default filter of the document: open orders only
        if "cursor" in q:
            rows = rows[rows.po_key > q["cursor"]]
        page, limit = rows.iloc[: int(q["limit"])], int(q["limit"])
        return httpx.Response(200, json={"items": records(page), "next_cursor": page.po_key.iloc[-1] if len(rows) > limit else None})
    return problem(404, "not_found", f"No such path {path}.", "Check the path.")


client = httpx.Client(transport=httpx.MockTransport(handler), base_url=BASE)
```

Step 2. The trial balance. One call for each entity and month (the API has no list of entities or months, so the app names them). The frame has the columns of the table in the order of the API, the amounts as numbers and the rows in the order of the table key.

```python
spec = load.api_document(client)                  # read once, passed to every loader
tb = load.api_trial_balance(client, ["LE-02", "LE-01"], ["2025-12", "2025-11"], spec=spec)
tb[["le_key", "period", "gl_key", "currency", "closing_balance", "closing_balance_dkk"]]
```

Step 3. The library runs on the loaded frame as on any frame: `translation_check` checks the EUR to DKK translation at the fiscal year end.

```python
from halvaro.core import Context
from halvaro.finance import translation_check

ctx = Context(stage="month12", role="analyst")
check = translation_check(tb, context=ctx).value
check[["period", "n_lines", "rounding_dkk"]]
```

Step 4. What the API does not say with a status. An entity the API does not know is `ApiNotFound`, never an empty ledger. A month without rows of a known entity is an empty frame that has the columns. A project read for a month that has no data is `PeriodWithoutData`, a finance error that is a kind of `ApiNotFound`: the API answers 404 for it, and the loader tells it from an unknown project.

```python
from halvaro.core import ApiNotFound
from halvaro.finance.load import PeriodWithoutData

caught = {}
for label, call in {
    "unknown entity": lambda: load.api_trial_balance(client, ["LE-99"], ["2025-12"], spec=spec),
    "unknown project": lambda: load.api_project_financials(client, ["PRJ-999999"], spec=spec),
    "month without data": lambda: load.api_project_financials(client, ["PRJ-900001"], "2024-01", spec=spec),
}.items():
    try:
        call()
    except ApiNotFound as error:
        caught[label] = error
empty = load.api_trial_balance(client, ["LE-01"], ["1999-01"], spec=spec)
{label: (type(e).__name__, e.status) for label, e in caught.items()}, empty.shape
```

Step 5. The purchase orders. The list of the API has a default filter, `status=open`, so a call without a filter gets two orders of six. The loader reads all four statuses (the service is busy on the first call and the loader tries again; the wait is the default one of 0.5 s).

```python
only_open = load.api_purchase_orders(client, ["open"], spec=spec)
everything = load.api_purchase_orders(client, spec=spec)
(len(only_open), len(everything), everything.po_key.tolist())
```

Check. The trial balance and the orders equal the tables behind the API (same columns, types and order), the translation check finds the cents of the rounding and nothing more, and each failure has its own error.

```python
pd.testing.assert_frame_equal(tb, tb_src.sort_values(["le_key", "period", "gl_key"], ignore_index=True), check_exact=True)
pd.testing.assert_frame_equal(everything, po_src.sort_values("po_key", ignore_index=True), check_exact=True)
eur = tb_src[(tb_src.currency == "EUR") & (tb_src.period == "2025-12")]
assert check.n_lines.tolist() == [len(eur)] and abs(check.rounding_dkk.iloc[0] - (eur.closing_balance_dkk.sum() - (eur.closing_balance * rate).round(2).sum())) < 10 ** -6
assert set(caught) == {"unknown entity", "unknown project", "month without data"}
assert isinstance(caught["month without data"], PeriodWithoutData) and not isinstance(caught["unknown project"], PeriodWithoutData)
assert "LE-99" in str(caught["unknown entity"]) and "PRJ-999999" in str(caught["unknown project"]) and empty.empty and list(empty.columns) == list(TB)
assert len(only_open) == (po_src.status == "open").sum() and len(everything) == len(po_src)
```
