# The HR tables through the HR API, and the same answer as from the tables

Notebook `notebooks/hr-tables-through-the-api.ipynb` of halvaro-hr, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** How does an app load the HR tables from the HR API into frames, and how does it know that a function of halvaro-hr gives over those frames the same result as over the tables themselves?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `load_hr_frames` | you need the HR tables as frames from the HR API, in the form that the functions of halvaro.hr take, without writing the paging and the per person calls yourself. | [load_hr_frames](../../halvaro-hr-reference/references/load_hr_frames.md) |
| `org_on` | you need one frame with each person on a date: term, employee, team, role, grade, department, country and calendar region. | [org_on](../../halvaro-hr-reference/references/org_on.md) |
| `headcount_on` | you need the number of active people and their full time equivalents on a date, by department, team or legal entity. | [headcount_on](../../halvaro-hr-reference/references/headcount_on.md) |

## Steps

`load_hr_frames` reads the tables that the HR API serves: the lists of employees and allocations, the terms and leave records of each person, and the teams, roles, grades, sites and departments by key, for the keys that the terms use. It never returns pay or birth dates, because the API never sends them. The notebook has no network: a service made of `httpx.MockTransport` answers from small synthetic tables, so the check at the end can compare the API route with the tables themselves. The functions are `org_on` and `headcount_on`.

```python
import datetime as dt

import httpx
import pandas as pd

from halvaro.hr import headcount_on, load_hr_frames, org_on

day = lambda n: dt.date(2024, 1, 1) + dt.timedelta(days=n)
LE = "LE-01"
employee = pd.DataFrame([{"emp_key": f"EMP-{i:06d}", "username": f"person{i}", "email": f"person{i}@halvaro.example", "first_name": f"First{i}", "last_name": f"Last{i}", "gender": "FM"[i % 2],
                          "hire_date": day(i), "leave_date": day(300) if i == 5 else None, "leave_reason": "resignation" if i == 5 else None, "legal_entity_key": LE} for i in range(1, 7)])
term = pd.DataFrame([{"emp_key": f"EMP-{i:06d}", "valid_from": day(i), "valid_to": None, "team_key": f"TEAM-{1 + i % 2:03d}", "role_key": f"ROLE-{1 + i % 3:03d}", "grade_key": f"GRA-{1 + i % 2:02d}",
                      "fte": 1.0 if i % 3 else 0.8, "currency": "DKK", "manager_emp_key": None, "change_reason": "hire"} for i in range(1, 7)])
team = pd.DataFrame([{"team_key": f"TEAM-{n:03d}", "name": f"Team {n}", "dep_key": f"DEP-{n:02d}", "cost_centre_key": f"CC-{n:04d}", "legal_entity_key": LE, "site_key": "SITE-01", "lead_emp_key": None} for n in (1, 2)])
role = pd.DataFrame([{"role_key": f"ROLE-{n:03d}", "name": f"Role {n}", "dep_key": f"DEP-{1 + n % 2:02d}", "gra_key": f"GRA-{1 + n % 2:02d}"} for n in (1, 2, 3)])
grade = pd.DataFrame([{"gra_key": f"GRA-{n:02d}", "level": n, "name": f"Grade {n}", "band_min_dkk": 20000 * n, "band_max_dkk": 30000 * n, "band_min_eur": 2700 * n, "band_max_eur": 4000 * n} for n in (1, 2)])
department = pd.DataFrame([{"dep_key": f"DEP-{n:02d}", "dep_code": f"D{n}", "name": f"Department {n}", "head_emp_key": None} for n in (1, 2)])
site = pd.DataFrame([{"site_key": "SITE-01", "name": "Office", "legal_entity_key": LE, "type": "hq", "city": "Town", "country": "DK", "lat": 56.0, "lon": 10.0}])
leave_record = pd.DataFrame([{"lv_key": "LV-000001", "emp_key": "EMP-000002", "leave_type": "holiday", "start": day(40), "end": day(44), "days": 5, "status": "taken"}])
allocation = pd.DataFrame([{"alc_key": "ALC-000001", "emp_key": "EMP-000003", "prj_key": "PRJ-000321", "start": day(10), "end": day(90), "percent": 50}])
tables = {"employee": employee, "employment_term": term, "team": team, "role": role, "grade": grade, "department": department, "site": site, "leave_record": leave_record, "allocation": allocation}
```

The service below answers the operations of the HR API from these tables: a list with a cursor, the lists of a person, and a record by key. Dates leave it as text, as in a real answer.

```python
def as_json(frame):
    return [{k: (v.isoformat() if isinstance(v, dt.date) else (None if v is None or v != v else v)) for k, v in row.items()} for row in frame.to_dict("records")]


def page(frame, key, query):
    rest = [r for r in as_json(frame) if r[key] > query.get("cursor", "")]
    items = rest[: int(query["limit"])]
    return httpx.Response(200, json={"items": items, "next_cursor": items[-1][key] if len(rest) > len(items) else None})


BY_KEY = {"teams": ("team", "team_key"), "roles": ("role", "role_key"), "grades": ("grade", "gra_key"), "sites": ("site", "site_key"), "departments": ("department", "dep_key")}


def service(request: httpx.Request) -> httpx.Response:
    parts, query = request.url.path.removeprefix("/hr/v1").strip("/").split("/"), dict(request.url.params)
    if parts == ["employees"]:
        return page(employee, "emp_key", query)
    if parts == ["allocations"]:
        return page(allocation, "alc_key", query)
    if len(parts) == 3 and parts[0] == "employees" and parts[2] in ("terms", "leave-records"):
        frame, key = (term, "valid_from") if parts[2] == "terms" else (leave_record, "lv_key")
        return page(frame[frame["emp_key"] == parts[1]], key, query)
    if len(parts) == 2 and parts[0] in BY_KEY:
        name, key = BY_KEY[parts[0]]
        rows = [r for r in as_json(tables[name]) if r[key] == parts[1]]
        return httpx.Response(200, json=rows[0]) if rows else httpx.Response(404, json={"status": 404, "code": "not_found", "detail": f"No record {parts[1]}.", "try": "Check the key."})
    return httpx.Response(404, json={"status": 404, "code": "no_such_path", "detail": request.url.path, "try": "Read openapi.yaml."})


TOKEN = "placeholder-token-of-the-notebook"          # a placeholder: the address and the token of an app belong to its client, never to the library
client = httpx.Client(transport=httpx.MockTransport(service), base_url="https://api.halvaro.example/hr/v1", headers={"Authorization": f"Bearer {TOKEN}"})
client.base_url
```

Step 1. One call loads the tables. The page size is small here so that the pages show: the frames hold every row in the order of the API.

```python
frames = load_hr_frames(client, limit=2)
{name: len(frame) for name, frame in frames.items()}
```

Step 2. The functions take the frames as they take the tables. The organisation on a date, one row for each person, and the headcount per department.

```python
as_of = day(200)
args = ["employee", "employment_term", "team", "role", "grade", "department", "site"]
organisation = org_on(*[frames[n] for n in args], as_of)
headcount = headcount_on(frames["employee"], frames["employment_term"], frames["team"], as_of)
organisation[["emp_key", "team_key", "dep_code", "active"]].head()
```

Check. Each frame equals the table it came from, and the two functions give the same result over the frames of the API and over the tables.

```python
for name, frame in frames.items():
    pd.testing.assert_frame_equal(frame.reset_index(drop=True), tables[name][list(frame.columns)].reset_index(drop=True), check_dtype=False)
pd.testing.assert_frame_equal(organisation, org_on(*[tables[n] for n in args], as_of))
pd.testing.assert_frame_equal(headcount, headcount_on(employee, term, team, as_of))
assert set(frames) == set(tables)
```
