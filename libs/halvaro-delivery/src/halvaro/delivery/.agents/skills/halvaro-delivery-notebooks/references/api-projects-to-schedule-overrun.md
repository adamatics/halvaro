# From the projects API to the schedule overrun

Notebook `notebooks/api-projects-to-schedule-overrun.ipynb` of halvaro-delivery, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** How does an app load all projects from the projects API without losing rows to a default filter, check that the frame equals the table behind it, and read the schedule overrun with the library?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `schedule_overrun` | you need the schedule overrun of each project on a date, in days and as a fraction of the planned days. | [schedule_overrun](../../halvaro-delivery/references/schedule_overrun.md) |

## Steps

The projects API lists projects page by page. `schedule_overrun` works on the frame of projects. The list of projects has a default filter in its document, `status=open`, and no project has that status: a load without a filter is empty. This notebook has no network: a small table API (`serve`) answers from a frame made in the notebook and has the same default.

The loader is `halvaro.core.load_api_table`, the one documented way to get a frame from a Halvaro API (`apiload.py`; `AGENTS.md` of this library says what it does at every answer of the seam). A library never loads data: the app does, and this is the app part. It pages with `limit` and `next_cursor`, tries 429, 502, 503 and 504 again, takes the types and the declared filters from the OpenAPI document (`spec`), and turns every other answer into an error of `halvaro.core.errors` (`ApiError` and its subclasses) that names the call and what to do.

```python
from halvaro.core import ApiNotFound, load_api_table

KINDS = {"str": {"type": "string"}, "int": {"type": "integer"}, "float": {"type": "number"}, "float32": {"type": "number", "format": "float"}, "date": {"type": "string", "format": "date"},
         "datetime": {"type": "string", "format": "date-time"}, "bool": {"type": "boolean"}}


def document(columns, filters=()):
    """A small OpenAPI document for the notebook: for each path the columns of its rows and their kinds, and the filters it declares. An app does not write this: the service gives its real document
    at /openapi.yaml (read it with yaml.safe_load) and `load_api_table` takes the types and the declared filters from it."""
    page = lambda cols: {"content": {"application/json": {"schema": {"properties": {"items": {"type": "array", "items": {"properties": {c: KINDS[k] for c, k in cols.items()}}}, "next_cursor": {}}}}}}
    names = ("limit", "cursor", *filters)
    return {"paths": {path: {"get": {"parameters": [{"name": n, "in": "query"} for n in names], "responses": {"200": page(cols)}}} for path, cols in columns.items()}}
```

```python
import json

import httpx


def serve(tables, flaky=(), base="https://api.halvaro.example/projects/v1"):
    """A tiny table API of the notebook (no network): tables = {path: (frame, cursor column, default filters)}. A page holds `limit` rows in the order of the cursor column, next_cursor is the last cursor
    value, a path that is not in tables answers 404, a path in `flaky` answers 503 once, and a default filter applies when the call leaves the filter out, as in the API documents."""
    failed = set()

    def handler(request):
        path, q = request.url.path.removeprefix("/projects/v1"), request.url.params
        if path not in tables:
            return httpx.Response(404, json={"status": 404, "code": "not_found", "detail": f"No record for {path}.", "try": "Check the key; take one from a list of this API."})
        if path in flaky and path not in failed:
            failed.add(path)
            return httpx.Response(503, json={"status": 503, "code": "unavailable", "detail": "The service is busy.", "try": "Try again."})
        frame, cursor, defaults = tables[path]
        for col, value in defaults.items():
            frame = frame[frame[col] == q.get(col, value)]
        rows = frame.sort_values(cursor, kind="stable")
        if "cursor" in q:
            rows = rows[rows[cursor].astype(str) > q["cursor"]]
        page, limit = rows.iloc[: int(q["limit"])], int(q["limit"])
        items = json.loads(page.to_json(orient="records", date_format="iso", date_unit="s"))
        return httpx.Response(200, json={"items": items, "next_cursor": str(page[cursor].iloc[-1]) if len(rows) > limit else None})
    return httpx.Client(transport=httpx.MockTransport(handler), base_url=base)
```

Step 1. The table behind the API: four projects with their dates.

```python
import datetime as dt

import pandas as pd

d = dt.date
project_src = pd.DataFrame({"prj_key": ["PRJ-900001", "PRJ-900002", "PRJ-900003", "PRJ-900004"], "status": ["completed", "active", "active", "planned"],
                            "start": [d(2025, 1, 6), d(2025, 5, 5), d(2025, 8, 4), d(2026, 12, 7)], "planned_end": [d(2025, 6, 30), d(2025, 12, 19), d(2026, 3, 27), d(2027, 3, 26)],
                            "actual_end": [d(2025, 8, 29), None, None, None], "forecast_end": [None, d(2026, 2, 13), d(2026, 3, 27), d(2027, 3, 26)]})
api = serve({"/projects": (project_src, "prj_key", {"status": "open"}), "/projects/comparable": (project_src, "prj_key", {})}, base="https://api.halvaro.example/projects/v1")
PROJECT = {"prj_key": "str", "status": "str", "start": "date", "planned_end": "date", "actual_end": "date", "forecast_end": "date"}
DOC = document({"/projects": PROJECT, "/projects/comparable": PROJECT}, filters=("status",))
```

Step 2. The trap. A load of `/projects` without a filter gets the default `status=open`, which matches no project. The answer is a 200 with no row, so the loader gives an empty frame that has the columns, not an error: check the number of rows.

```python
trap = load_api_table(api, "/projects", spec=DOC)
assert len(trap) == 0 and list(trap.columns) == list(PROJECT)
trap.shape
```

Step 3. Two ways that load every project: sweep the filter over its three values, or read the list of comparable projects, which has no default.

```python
swept = load_api_table(api, "/projects", spec=DOC, sweep={"status": ["planned", "active", "completed"]}, limit=2)
comparable = load_api_table(api, "/projects/comparable", spec=DOC, limit=3)
(len(swept), len(comparable))
```

Step 4. The schedule overrun at the data date. The library gets the frame like any other frame.

```python
from halvaro.core import Context
from halvaro.delivery import schedule_overrun

ctx = Context(stage="month12", role="analyst")
overrun = schedule_overrun(comparable, dt.date(2026, 11, 30), context=ctx)
overrun
```

Check. Both loads equal the table behind the API (the sweep in the order of its parts, so sorted by key for the comparison), and the overrun equals the same call on the source frame.

```python
pd.testing.assert_frame_equal(comparable, project_src, check_exact=True)
pd.testing.assert_frame_equal(swept.sort_values("prj_key", ignore_index=True), project_src, check_exact=True)
direct = schedule_overrun(project_src, dt.date(2026, 11, 30), context=ctx)
pd.testing.assert_frame_equal(overrun, direct, check_exact=True)
assert trap.shape == (0, 6)
```
