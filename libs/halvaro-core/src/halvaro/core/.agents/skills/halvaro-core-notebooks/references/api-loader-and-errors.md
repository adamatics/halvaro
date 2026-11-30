# Frames from an API: pages, retries and the error of every answer

Notebook `notebooks/api-loader-and-errors.ipynb` of halvaro-core, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** How does an app turn the pages of an API list into one frame, and what does it get back when the API is busy, does not know a key, refuses a value or sends no data date?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `load_api_table` | you need a frame with every row of a list operation of a Halvaro API, in the order of the API and with the column names of the source. | [load_api_table](../../halvaro-core/references/load_api_table.md) |
| `load_api_records` | you need a frame from an operation that gives one record by key (GET /teams/{key}), one row for each key in the order of the keys. | [load_api_records](../../halvaro-core/references/load_api_records.md) |
| `api_data_date` | you need the data date of the release behind an API (the "now" of its data), which every Halvaro API sends in the header X-Data-Date. | [api_data_date](../../halvaro-core/references/api_data_date.md) |

## Steps

The libraries never open a connection: the app hands them a client, anything with `get(path, params=...)` such as an `httpx.Client`. `load_api_table` reads every page of a list, `load_api_records` reads one record for each key, and `api_data_date` reads the data date of the release from the header every Halvaro API sends. The notebook has no network: a small service made of `httpx.MockTransport` answers with synthetic rows and, on purpose, with the failures a real service can give. The address and the token of an app belong to its client and never to the library.

```python
import datetime as dt

import httpx
import pandas as pd

from halvaro.core import ApiBadRequest, ApiNotFound, ApiUnavailable, api_data_date, load_api_records, load_api_table

PEOPLE = [{"emp_key": f"EMP-{i:06d}", "hire_date": f"2024-{1 + i % 9:02d}-15"} for i in range(1, 8)]       # synthetic rows
TEAMS = {f"TEAM-{i:03d}": {"team_key": f"TEAM-{i:03d}", "name": f"Team {i}"} for i in range(1, 4)}
DATA_DATE = "2026-11-30"
FAILURES = 2                          # the first two list calls answer 503 before the service recovers
BUSY = {"answers_left": FAILURES}


def problem(status, code, detail, advice):
    return httpx.Response(status, json={"status": status, "code": code, "detail": detail, "try": advice})


def service(request: httpx.Request) -> httpx.Response:
    path, query = request.url.path.removeprefix("/hr/v1"), dict(request.url.params)          # the gateway maps the base path to the service
    if path == "/health":
        return httpx.Response(200, json={"status": "ok"}, headers={"X-Data-Date": DATA_DATE})
    if path == "/employees":
        if "from" in query and not query["from"][:4].isdigit():
            return problem(400, "bad_date", f"from must be a date such as YYYY-MM-DD, got {query['from']!r}.", "Pass from as YYYY-MM-DD.")
        if BUSY["answers_left"] > 0:
            BUSY["answers_left"] -= 1
            return problem(503, "database_unavailable", "The service could not get an answer from its database.", "Try again in a few seconds.")
        rest = [p for p in PEOPLE if p["emp_key"] > query.get("cursor", "")]
        page = rest[: int(query["limit"])]
        return httpx.Response(200, json={"items": page, "next_cursor": page[-1]["emp_key"] if len(rest) > len(page) else None})
    if path.startswith("/teams/"):
        key = path.rsplit("/", 1)[1]
        return httpx.Response(200, json=TEAMS[key]) if key in TEAMS else problem(404, "not_found", f"No team with key {key}.", "Check the key, or list the records first.")
    return problem(404, "no_such_path", f"{path} is not an operation of this API.", "Read openapi.yaml.")


TOKEN = "placeholder-token-of-the-notebook"          # a placeholder: the address and the token of an app belong to its client, never to the library
client = httpx.Client(transport=httpx.MockTransport(service), base_url="https://api.halvaro.example/hr/v1", headers={"Authorization": f"Bearer {TOKEN}"})
client.base_url
```

Step 1. A list in pages. The service is busy for its first two calls, so the loader waits and tries again; the waits are passed in so that the notebook does not sleep. Pages of three rows give three calls, and the frame has the rows in the order of the API with the dates as dates.

```python
waits = []
people = load_api_table(client, "/employees", columns=["emp_key", "hire_date"], dates=["hire_date"], limit=3, sleep=waits.append)
people
```

Step 2. One record for each key. A get-by-key operation has no list, so the caller names the keys; the frame has one row per key in the order of the keys.

```python
teams = load_api_records(client, "/teams/{key}", ["TEAM-002", "TEAM-001"], columns=["team_key", "name"])
teams
```

Step 3. Every other answer is one error of `halvaro.core`, named by what happened, the value received and what to do. A key the API does not know, a date it refuses and a service that stays busy are three different errors, and none of them gives a smaller frame.

```python
caught = {}
for label, call in {
    "unknown key": lambda: load_api_records(client, "/teams/{key}", ["TEAM-001", "TEAM-999"], columns=["team_key"]),
    "refused value": lambda: load_api_table(client, "/employees", {"from": "31-12-2025"}, columns=["emp_key"]),
    "busy service": lambda: (BUSY.update(answers_left=99), load_api_table(client, "/employees", columns=["emp_key"], attempts=2, sleep=lambda s: None)),
}.items():
    try:
        call()
    except (ApiNotFound, ApiBadRequest, ApiUnavailable) as error:
        caught[label] = error
{label: (type(e).__name__, e.status, str(e)[:90]) for label, e in caught.items()}
```

Step 4. The data date. Every Halvaro API sends the date of its release in the header `X-Data-Date`; it is the "now" of the data, not the clock of the server.

```python
BUSY["answers_left"] = 0
data_date = api_data_date(client)
data_date
```

Check. The frame holds the rows of the service in its order, the retry waited once for each busy answer and never longer than the limit, the records come back in the order of the keys, each failure has its own error with the status the service sent, and the data date is the one the service sent.

```python
assert people["emp_key"].tolist() == [p["emp_key"] for p in PEOPLE]
assert people["hire_date"].tolist() == [dt.date.fromisoformat(p["hire_date"]) for p in PEOPLE]
assert len(waits) == FAILURES and all(w <= 30 for w in waits) and waits == sorted(waits)
assert teams["team_key"].tolist() == ["TEAM-002", "TEAM-001"]
assert set(caught) == {"unknown key", "refused value", "busy service"}
assert isinstance(caught["unknown key"], ApiNotFound) and caught["unknown key"].status == 404 and "TEAM-999" in str(caught["unknown key"])
assert isinstance(caught["refused value"], ApiBadRequest) and "31-12-2025" in str(caught["refused value"]) and "YYYY-MM-DD" in str(caught["refused value"])
assert isinstance(caught["busy service"], ApiUnavailable) and caught["busy service"].status == 503
assert data_date == dt.date.fromisoformat(DATA_DATE)
```
