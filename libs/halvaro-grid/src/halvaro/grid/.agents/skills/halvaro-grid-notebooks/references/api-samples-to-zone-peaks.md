# From the grid API to the peak of each zone

Notebook `notebooks/api-samples-to-zone-peaks.ipynb` of halvaro-grid, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** How does an app get load samples, sensors and weather from the grid API, check that the frames equal the tables behind it, and read the peak load of each zone with the library?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `zone_load_percent` | you need the load in percent of the design per heat zone (its root pump) and per electric station, with the quality flag of every sample. | [zone_load_percent](../../halvaro-grid/references/zone_load_percent.md) |
| `peak_load` | you need the peak load of each heat zone (its root) and each electric station, with its time, validity and the outdoor and supply temperature at the peak. | [peak_load](../../halvaro-grid/references/peak_load.md) |

## Steps

The grid API lists sensors, the measurements of one sensor and weather observations, page by page. The library functions `zone_load_percent` and `peak_load` work on frames, so the app loads the frames first. This notebook has no network: a small table API (`serve`) answers from frames made in the notebook, in pages, and fails once to show a retry. The source frames play the part of the release tables.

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


def serve(tables, flaky=(), base="https://api.halvaro.example/grid/v1"):
    """A tiny table API of the notebook (no network): tables = {path: (frame, cursor column, default filters)}. A page holds `limit` rows in the order of the cursor column, next_cursor is the last cursor
    value, a path that is not in tables answers 404, a path in `flaky` answers 503 once, and a default filter applies when the call leaves the filter out, as in the API documents."""
    failed = set()

    def handler(request):
        path, q = request.url.path.removeprefix("/grid/v1"), request.url.params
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

Step 1. The tables behind the API: two sensors of two zones, six hourly samples each (one flagged suspect), and the weather of the station. Samples are 32 bit numbers, as in the release.

```python
import numpy as np
import pandas as pd

hours = pd.date_range("2026-01-10 00:00", periods=6, freq="h")
sensor_src = pd.DataFrame({"sns_key": ["SNS-900001", "SNS-900002"], "zone_key": ["ZONE-0001", "ZONE-0003"], "sensor_type": ["load_percent"] * 2, "interval_s": [3600] * 2,
                           "critical_role": ["root_pump"] * 2, "rated_value": [100.0] * 2, "station_key": ["WST-900001"] * 2})
samples_src = pd.DataFrame({"sns_key": ["SNS-900001"] * 6 + ["SNS-900002"] * 6, "ts": list(hours) * 2,
                            "value": np.array([60, 61, 55, 58, 59, 57, 70, 84, 90, 88, 86, 85], dtype="float32"),
                            "quality_flag": (["ok"] * 5 + ["suspect"]) + ["ok"] * 6})
weather_src = pd.DataFrame({"station_key": ["WST-900001"] * 6, "ts": hours, "temp_c": np.array([-3, -5, -4, -2, -1, 0], dtype="float32")})
api = serve({"/sensors": (sensor_src, "sns_key", {}), "/weather": (weather_src, "ts", {}),
             **{f"/sensors/{k}/measurements": (samples_src[samples_src.sns_key == k], "ts", {}) for k in sensor_src.sns_key}}, flaky=("/weather",))
SENSOR = {"sns_key": "str", "zone_key": "str", "sensor_type": "str", "interval_s": "int", "critical_role": "str", "rated_value": "float", "station_key": "str"}
MEASUREMENT = {"sns_key": "str", "ts": "datetime", "value": "float32", "quality_flag": "str"}
WEATHER = {"station_key": "str", "ts": "datetime", "temp_c": "float32"}
DOC = document({"/sensors": SENSOR, "/sensors/{id}/measurements": MEASUREMENT, "/weather": WEATHER})
DOC = document({"/sensors": SENSOR, "/sensors/{id}/measurements": MEASUREMENT, "/weather": WEATHER})
```

Step 2. Load the frames. The sensors come in pages of one row, the measurements one sensor at a time (the API has no list of all measurements), and the weather answers 503 once and is tried again.

```python
waits = []
sensor = load_api_table(api, "/sensors", spec=DOC, limit=1, sleep=waits.append)
samples = pd.concat([load_api_table(api, f"/sensors/{key}/measurements", spec=DOC, sleep=waits.append) for key in sensor["sns_key"]], ignore_index=True)
weather = load_api_table(api, "/weather", spec=DOC, sleep=waits.append)
(len(sensor), len(samples), len(weather), waits)
```

Step 3. The functions run on the loaded frames, as they would on any frames.

```python
from halvaro.core import Context
from halvaro.grid import peak_load, zone_load_percent

ctx = Context(stage="month12", role="analyst")
load = zone_load_percent(samples, sensor, context=ctx)
peaks = peak_load(load, sensor, weather, context=ctx)
peaks[["zone_key", "peak_percent", "completeness", "valid", "outdoor_c"]]
```

Step 4. A call the API cannot answer is an error that says what to do, not an empty frame: an unknown sensor is `ApiNotFound`.

```python
try:
    load_api_table(api, "/sensors/SNS-999999/measurements", spec=DOC)
except ApiNotFound as error:
    message = str(error)
message
```

Check. Every loaded frame equals the table behind the API (same columns, types and order), and the peaks equal the peaks of the same call on the source frames. A difference here would mean the route loses or changes data.

```python
pd.testing.assert_frame_equal(sensor, sensor_src, check_exact=True)
pd.testing.assert_frame_equal(samples, samples_src, check_exact=True)
pd.testing.assert_frame_equal(weather, weather_src, check_exact=True)
direct = peak_load(zone_load_percent(samples_src, sensor_src, context=ctx), sensor_src, weather_src, context=ctx)
pd.testing.assert_frame_equal(peaks, direct, check_exact=True)
assert "SNS-999999" in message and "404" in message and waits == [0.5]
```
