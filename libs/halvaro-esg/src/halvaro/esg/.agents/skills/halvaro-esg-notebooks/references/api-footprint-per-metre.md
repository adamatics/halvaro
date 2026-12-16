# From the energy API to the footprint per metre

Notebook `notebooks/api-footprint-per-metre.ipynb` of halvaro-esg, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** How does an app load project footprints and projects from the APIs, check that the frames equal the tables behind them, and read the footprint per route metre with the library?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `per_metre` | you need the kilograms CO2e per planned route metre of each project. | [per_metre](../../halvaro-esg/references/per_metre.md) |

## Steps

The energy API lists the footprint of one project at a time and the projects API lists the projects. `per_metre` works on the two frames. This notebook has no network: a small table API (`serve`) answers from frames made in the notebook. Only two lists of the energy API exist (data requests and project footprints); the emission lines themselves are not served, so the functions that need them cannot run over API data.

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


def serve(tables, flaky=(), base="https://api.halvaro.example/energy/v1"):
    """A tiny table API of the notebook (no network): tables = {path: (frame, cursor column, default filters)}. A page holds `limit` rows in the order of the cursor column, next_cursor is the last cursor
    value, a path that is not in tables answers 404, a path in `flaky` answers 503 once, and a default filter applies when the call leaves the filter out, as in the API documents."""
    failed = set()

    def handler(request):
        path, q = request.url.path.removeprefix("/energy/v1"), request.url.params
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

Step 1. The tables behind the APIs: three projects, one without a route length, and the footprint of each by month.

```python
import datetime as dt

import pandas as pd

project_src = pd.DataFrame({"prj_key": ["PRJ-900001", "PRJ-900002", "PRJ-900003"], "route_length_m": [5000.0, 2000.0, None], "start": [dt.date(2025, 3, 1), dt.date(2025, 6, 1), dt.date(2025, 9, 1)],
                            "status": ["completed", "active", "active"]})
rows = [(p, f"2025-{m:02d}", 400.0 * (i + 1) + m, 100.0 + m, 50.0 + i, 20.0, 0.0) for i, p in enumerate(project_src.prj_key) for m in (10, 11, 12)]
footprint_src = pd.DataFrame(rows, columns=["prj_key", "period", "materials_kgco2e", "transport_kgco2e", "site_kgco2e", "subcontractor_kgco2e", "total_kgco2e"])
footprint_src["total_kgco2e"] = footprint_src[["materials_kgco2e", "transport_kgco2e", "site_kgco2e", "subcontractor_kgco2e"]].sum(axis=1)
projects_api = serve({"/projects/comparable": (project_src, "prj_key", {}), **{f"/projects/{k}/footprint": (footprint_src[footprint_src.prj_key == k], "period", {}) for k in project_src.prj_key}}, base="https://api.halvaro.example/energy/v1")
PROJECT = {"prj_key": "str", "route_length_m": "float", "start": "date", "status": "str"}
FOOTPRINT = {"prj_key": "str", "period": "str", "materials_kgco2e": "float", "transport_kgco2e": "float", "site_kgco2e": "float", "subcontractor_kgco2e": "float", "total_kgco2e": "float"}
DOC = document({"/projects/comparable": PROJECT, "/projects/{id}/footprint": FOOTPRINT})
```

Step 2. Load the frames. The projects come from the list of all projects; the footprints are loaded per project.

```python
project = load_api_table(projects_api, "/projects/comparable", spec=DOC, limit=2)
footprint = pd.concat([load_api_table(projects_api, f"/projects/{key}/footprint", spec=DOC) for key in project["prj_key"]], ignore_index=True)
(len(project), len(footprint), project["start"].iloc[0])
```

Step 3. The footprint per route metre. A project without a route length has no per metre value.

```python
from halvaro.core import Context
from halvaro.esg import per_metre

ctx = Context(stage="month12", role="analyst")
result = per_metre(footprint, project, context=ctx)
result.value[["prj_key", "kgco2e_per_m", "route_length_m"]]
```

Check. The loaded frames equal the tables behind the API, the result equals the same call on the source frames, and the project without a route length has no value per metre.

```python
pd.testing.assert_frame_equal(project, project_src, check_exact=True)
pd.testing.assert_frame_equal(footprint, footprint_src, check_exact=True)
direct = per_metre(footprint_src, project_src, context=ctx)
pd.testing.assert_frame_equal(result.value, direct.value, check_exact=True)
by_project = result.value.set_index("prj_key")
assert by_project["kgco2e_per_m"].isna().tolist() == project_src.set_index("prj_key")["route_length_m"].isna().tolist()
```
