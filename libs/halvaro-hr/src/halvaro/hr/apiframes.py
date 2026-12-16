"""The frames of the HR tables through the HR API: one call for the tables the API serves, with the paging, the per person lists and the masters by key done in the order that the API allows."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from typing import Any

import pandas as pd
from halvaro.core import ApiBadRequest, FrameError, load_api_records, load_api_table
from halvaro.core.registry import function

# table -> how the HR API 1.5.0 serves it. list: one list operation; per_person: one list per person (/employees/{key}/...); by_key: no list, one operation per key.
SERVED = {"employee": ("list", "/employees"), "allocation": ("list", "/allocations"), "employment_term": ("per_person", "/employees/{key}/terms"),
          "leave_record": ("per_person", "/employees/{key}/leave-records"), "team": ("by_key", "/teams/{key}"), "role": ("by_key", "/roles/{key}"),
          "grade": ("by_key", "/grades/{key}"), "site": ("by_key", "/sites/{key}"), "department": ("by_key", "/departments/{key}")}
NOT_SERVED = ("holiday_entitlement", "holiday_accrual", "username_history", "shared_account", "data_release")
DATES = {"employee": ["hire_date", "leave_date"], "employment_term": ["valid_from", "valid_to"], "leave_record": ["start", "end"], "allocation": ["start", "end"]}
ALL = tuple(SERVED)


def _day(value: Any, name: str) -> str:
    try:
        return dt.date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError as e:
        raise ApiBadRequest(f"{name} must be a date like 2026-01-31, got {value!r}. Pass a datetime.date or a text YYYY-MM-DD.", status=400, code="bad_date", path="", value=value) from e


@function(since="1.1.0", sources=("hr.employee.emp_key", "hr.employment_term.emp_key", "hr.leave_record.lv_key", "hr.allocation.alc_key", "hr.team.team_key", "hr.role.role_key",
                                  "hr.grade.gra_key", "hr.site.site_key", "hr.department.dep_key"),
          oracle="py:../libs/halvaro-hr/tests/test_apiframes.py::test_the_tables_are_loaded_in_the_order_the_api_allows_and_the_masters_come_from_the_keys_in_use",
          parameters=("client", "tables", "period", "as_of", "people", "project", "options"))
def load_hr_frames(client: Any, tables: Sequence[str] = ALL, *, period: tuple[Any, Any] | None = None, as_of: Any = None, people: Iterable[str] | None = None, project: str | None = None,
                   **options: Any) -> dict[str, pd.DataFrame]:
    """Use this when you need the HR tables as frames from the HR API, in the form that the functions of halvaro.hr take, without writing the paging and the per person calls yourself.

    Rule: employee and allocation are lists. employment_term and leave_record are read person by person (the API has no list of them), for every employee or for `people`. team, role, grade, site and department have no list: they are read by key, for the keys that the loaded terms use (team, role, grade), and the site and department keys of those teams and roles. A team, role or grade that no person has ever held is therefore not found, and with as_of only the ones of the terms valid that day are. The tables without an operation (holiday_entitlement, holiday_accrual, username_history, shared_account, data_release) are refused by name. No column is restricted: base_salary and birth_date are never in the frames. Order, retry and error rules are those of load_api_table.

    Args:
        client: An object with get(path, params=...) for the HR API (httpx.Client or a test client); the address and the token are the client's.
        tables: The tables wanted, without the source prefix (employee, employment_term, leave_record, allocation, team, role, grade, site, department). Default all.
        period: (from, to) dates: only the leave records and allocations that overlap the period (days stay the days of the whole record).
        as_of: A date: only the employment terms valid on that day.
        people: The employee keys for the per person tables, each read once in the order given (a key twice would double its rows). Default every employee of the API. An unknown key is an ApiNotFound error that names it.
        project: A project key: only the allocations of that project.
        options: limit, max_pages, attempts and sleep of load_api_table.

    Returns:
        dict: table name to DataFrame, the columns of the source table (the department that the API adds to a term is left out), dates as datetime.date; only the tables asked for.

    Raises:
        FrameError: a table name that is unknown or that the HR API does not serve.
        ApiNotFound: an unknown person.
        ApiBadRequest: a bad date or key, or a wrong option.
        ApiRefused: the token is not accepted.
        ApiUnavailable: the API stayed busy or down.
        ApiTruncated: an answer is cut off or does not follow the page contract.
        RestrictedColumnRefusal: an answer holds a column that is restricted in any table (the HR API never sends one).

    Example:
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
    """
    wanted = list(dict.fromkeys(tables))
    unknown = [t for t in wanted if t not in SERVED]
    if unknown:
        gap = [t for t in unknown if t in NOT_SERVED]
        if gap:
            raise FrameError(f"The HR API has no operation for table {gap[0]}. It serves {', '.join(ALL)}. Take {gap[0]} from the database or the release export, or ask for the operation.")
        raise FrameError(f"Table {unknown[0]!r} is not an HR table. Known: {', '.join(ALL)}.")
    opts: dict[str, Any] = {k: options.pop(k) for k in ("limit", "max_pages", "attempts", "sleep") if k in options}
    if options:
        raise ApiBadRequest(f"Unknown option(s) {sorted(options)}. The options are limit, max_pages, attempts and sleep.", status=400, code="bad_loader_option", path="", value=sorted(options))
    window = {"from": _day(period[0], "from"), "to": _day(period[1], "to")} if period is not None else {}
    out: dict[str, pd.DataFrame] = {}
    table = {t: f"hr.{t}" for t in ALL}

    def read(name: str, path: str, params: dict[str, Any] | None = None, keys: Iterable[str] | None = None) -> pd.DataFrame:
        if SERVED[name][0] == "by_key":
            return load_api_records(client, path, list(keys or ()), table=table[name], dates=DATES.get(name, ()), **{k: v for k, v in opts.items() if k in ("attempts", "sleep")})
        return load_api_table(client, path, params, table=table[name], dates=DATES.get(name, ()), keys=None if keys is None else list(keys), **opts)

    masters = ("team", "role", "grade", "site", "department")
    need_people = any(t in wanted for t in ("employment_term", "leave_record", *masters))
    employees = read("employee", SERVED["employee"][1]) if "employee" in wanted or (need_people and people is None) else None
    keys = list(dict.fromkeys(people)) if people is not None else (employees["emp_key"].tolist() if employees is not None else [])
    if employees is not None and "employee" in wanted:
        out["employee"] = employees
    need_terms = any(t in wanted for t in ("employment_term", "team", "role", "grade", "site", "department"))
    terms = read("employment_term", SERVED["employment_term"][1], {"as_of": _day(as_of, "as_of")} if as_of is not None else None, keys) if need_terms else None
    if terms is not None and "employment_term" in wanted:
        out["employment_term"] = terms
    if "leave_record" in wanted:
        out["leave_record"] = read("leave_record", SERVED["leave_record"][1], window, keys)
    if "allocation" in wanted:
        params = {**window, **({"prj_key": project} if project is not None else {})}
        out["allocation"] = read("allocation", SERVED["allocation"][1], params)
    if any(t in wanted for t in masters):
        assert terms is not None
        found: dict[str, pd.DataFrame] = {}
        for name, col in (("team", "team_key"), ("role", "role_key"), ("grade", "grade_key")):
            if name in wanted or (name == "team" and "site" in wanted) or (name in ("team", "role") and "department" in wanted):
                found[name] = read(name, SERVED[name][1], keys=sorted(terms[col].dropna().unique()))
        if "site" in wanted:
            found["site"] = read("site", SERVED["site"][1], keys=sorted(found["team"]["site_key"].dropna().unique()))
        if "department" in wanted:
            found["department"] = read("department", SERVED["department"][1], keys=sorted(set(found["team"]["dep_key"].dropna()) | set(found["role"]["dep_key"].dropna())))
        out.update({n: f for n, f in found.items() if n in wanted})
    return {t: out[t] for t in wanted}
