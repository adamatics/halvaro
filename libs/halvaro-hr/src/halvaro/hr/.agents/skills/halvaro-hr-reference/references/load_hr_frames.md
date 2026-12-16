# load_hr_frames

```python
load_hr_frames(client: Any, tables: Sequence[str] = ('employee', 'allocation', 'employment_term', 'leave_record', 'team', 'role', 'grade', 'site', 'department'), *, period: tuple[Any, Any] | None = None, as_of: Any = None, people: Iterable[str] | None = None, project: str | None = None, options: Any) -> dict[str, pd.DataFrame]
```

Use this when you need the HR tables as frames from the HR API, in the form that the functions of halvaro.hr take, without writing the paging and the per person calls yourself.

Rule: employee and allocation are lists. employment_term and leave_record are read person by person (the API has no list of them), for every employee or for `people`. team, role, grade, site and department have no list: they are read by key, for the keys that the loaded terms use (team, role, grade), and the site and department keys of those teams and roles. A team, role or grade that no person has ever held is therefore not found, and with as_of only the ones of the terms valid that day are. The tables without an operation (holiday_entitlement, holiday_accrual, username_history, shared_account, data_release) are refused by name. No column is restricted: base_salary and birth_date are never in the frames. Order, retry and error rules are those of load_api_table.

## Args

client: An object with get(path, params=...) for the HR API (httpx.Client or a test client); the address and the token are the client's.
tables: The tables wanted, without the source prefix (employee, employment_term, leave_record, allocation, team, role, grade, site, department). Default all.
period: (from, to) dates: only the leave records and allocations that overlap the period (days stay the days of the whole record).
as_of: A date: only the employment terms valid on that day.
people: The employee keys for the per person tables, each read once in the order given (a key twice would double its rows). Default every employee of the API. An unknown key is an ApiNotFound error that names it.
project: A project key: only the allocations of that project.
options: limit, max_pages, attempts and sleep of load_api_table.

## Returns

dict: table name to DataFrame, the columns of the source table (the department that the API adds to a term is left out), dates as datetime.date; only the tables asked for.

## Raises

FrameError: a table name that is unknown or that the HR API does not serve.
ApiNotFound: an unknown person.
ApiBadRequest: a bad date or key, or a wrong option.
ApiRefused: the token is not accepted.
ApiUnavailable: the API stayed busy or down.
ApiTruncated: an answer is cut off or does not follow the page contract.
RestrictedColumnRefusal: an answer holds a column that is restricted in any table (the HR API never sends one).

## Example

```python
>>> from halvaro.hr import load_hr_frames
>>> class Client:
...     def get(self, path, params=None):
...         class R:
...             status_code, headers = 200, {}
...             def json(self_):
...                 return {"items": [{"emp_key": "EMP-000001", "username": "a.b", "email": "a.b@halvaro.example", "first_name": "A", "last_name": "B", "gender": "F",
...                                    "hire_date": "2020-01-01", "leave_date": None, "leave_reason": None, "legal_entity_key": "LE-01"}], "next_cursor": None}
...         return R()
>>> frames = load_hr_frames(Client(), ["employee"])
>>> frames["employee"]["hire_date"].tolist()
[datetime.date(2020, 1, 1)]
```

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): none.

Source columns: `hr.employee.emp_key`, `hr.employment_term.emp_key`, `hr.leave_record.lv_key`, `hr.allocation.alc_key`, `hr.team.team_key`, `hr.role.role_key`, `hr.grade.gra_key`, `hr.site.site_key`, `hr.department.dep_key`.
