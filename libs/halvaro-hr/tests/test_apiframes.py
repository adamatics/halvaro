"""load_hr_frames over a small fake HR API (synthetic rows, no network): which operations are called, in which order, with which filters, and what the frames look like."""
import datetime as dt

import pandas as pd
import pytest
from halvaro.core import ApiBadRequest, ApiNotFound, FrameError
from halvaro.hr import load_hr_frames

EMPLOYEES = [{"emp_key": f"EMP-00000{i}", "username": f"u{i}", "email": f"u{i}@halvaro.example", "first_name": "A", "last_name": "B", "gender": "F" if i % 2 else "M",
              "hire_date": "2020-01-01", "leave_date": None, "leave_reason": None, "legal_entity_key": "LE-01"} for i in range(1, 4)]
TERMS = {e["emp_key"]: [{"emp_key": e["emp_key"], "valid_from": "2023-01-01", "valid_to": None, "team_key": f"TEAM-00{i}", "role_key": f"ROLE-00{i}", "grade_key": "GRA-01", "fte": 1.0,
                         "currency": "DKK", "manager_emp_key": None, "change_reason": "hire", "dep_key": "DEP-01"}] for i, e in enumerate(EMPLOYEES, start=1)}
LEAVE = {e["emp_key"]: [{"lv_key": f"LV-00000{i}", "emp_key": e["emp_key"], "leave_type": "holiday", "start": "2025-07-01", "end": "2025-07-04", "days": 4, "status": "taken"}] for i, e in enumerate(EMPLOYEES, start=1)}
ALLOC = [{"alc_key": "ALC-000001", "emp_key": "EMP-000001", "prj_key": "PRJ-000001", "start": "2025-01-01", "end": "2025-02-01", "percent": 50}]
TEAM = {f"TEAM-00{i}": {"team_key": f"TEAM-00{i}", "name": "T", "dep_key": "DEP-01", "cost_centre_key": "CC-0001", "legal_entity_key": "LE-01", "site_key": "SITE-01", "lead_emp_key": None} for i in range(1, 4)}
ROLE = {f"ROLE-00{i}": {"role_key": f"ROLE-00{i}", "name": "R", "dep_key": "DEP-02", "gra_key": "GRA-01"} for i in range(1, 4)}
GRADE = {"GRA-01": {"gra_key": "GRA-01", "level": 1, "name": "G", "band_min_dkk": 1, "band_max_dkk": 2, "band_min_eur": 1, "band_max_eur": 2}}
SITE = {"SITE-01": {"site_key": "SITE-01", "name": "S", "legal_entity_key": "LE-01", "type": "hq", "city": "C", "country": "DK", "lat": 1.0, "lon": 2.0}}
DEP = {"DEP-01": {"dep_key": "DEP-01", "dep_code": "AAA", "name": "D", "head_emp_key": None}, "DEP-02": {"dep_key": "DEP-02", "dep_code": "BBB", "name": "D2", "head_emp_key": None}}


class R:
    def __init__(self, status, body):
        self.status_code, self._b, self.headers = status, body, {}

    def json(self):
        return self._b


class Api:
    def __init__(self):
        self.calls = []

    def get(self, path, params=None):
        params = dict(params or {})
        self.calls.append((path, params))
        parts = path.strip("/").split("/")
        if path == "/employees":
            return R(200, {"items": EMPLOYEES, "next_cursor": None})
        if path == "/allocations":
            items = [a for a in ALLOC if params.get("prj_key") in (None, a["prj_key"])]
            return R(200, {"items": items, "next_cursor": None})
        if parts[0] == "employees" and len(parts) == 3:
            if parts[1] not in TERMS:
                return R(404, {"code": "not_found", "detail": f"No employee with key {parts[1]}.", "try": "Check the key."})
            return R(200, {"items": (TERMS if parts[2] == "terms" else LEAVE)[parts[1]], "next_cursor": None})
        if len(parts) == 2:
            table = {"teams": TEAM, "roles": ROLE, "grades": GRADE, "sites": SITE, "departments": DEP}[parts[0]]
            return R(200, table[parts[1]]) if parts[1] in table else R(404, {"code": "not_found", "detail": f"No record {parts[1]}.", "try": "Check the key."})
        return R(404, {})


def test_the_tables_are_loaded_in_the_order_the_api_allows_and_the_masters_come_from_the_keys_in_use():
    """Oracle of halvaro.hr.load_hr_frames: employees first, then the terms and leave of each person, the allocations, then the masters by key, each master once and in key order."""
    api = Api()
    f = load_hr_frames(api)
    assert list(f) == ["employee", "allocation", "employment_term", "leave_record", "team", "role", "grade", "site", "department"]
    assert f["employee"]["hire_date"].tolist() == [dt.date(2020, 1, 1)] * 3 and f["employee"]["leave_date"].tolist() == [None] * 3
    assert list(f["employment_term"].columns) == ["emp_key", "valid_from", "valid_to", "team_key", "role_key", "grade_key", "fte", "currency", "manager_emp_key", "change_reason"]
    assert "base_salary" not in f["employment_term"].columns and "dep_key" not in f["employment_term"].columns
    assert f["team"]["team_key"].tolist() == ["TEAM-001", "TEAM-002", "TEAM-003"] and f["department"]["dep_key"].tolist() == ["DEP-01", "DEP-02"]
    paths = [p for p, _ in api.calls]
    assert paths[0] == "/employees" and len(paths) == len(set(paths)), "no call is made twice"
    assert paths.count("/grades/GRA-01") == 1 and paths.count("/sites/SITE-01") == 1


def test_only_the_tables_asked_for_are_returned_and_the_calls_follow_them():
    api = Api()
    f = load_hr_frames(api, ["leave_record"], people=["EMP-000002"], period=(dt.date(2025, 7, 1), "2025-07-31"))
    assert list(f) == ["leave_record"] and f["leave_record"]["lv_key"].tolist() == ["LV-000002"]
    assert [p for p, _ in api.calls] == ["/employees/EMP-000002/leave-records"]
    assert api.calls[0][1]["from"] == "2025-07-01" and api.calls[0][1]["to"] == "2025-07-31"


def test_a_master_asked_alone_reads_the_terms_it_needs_without_returning_them():
    api = Api()
    f = load_hr_frames(api, ["site"], as_of=dt.date(2026, 1, 1))
    assert list(f) == ["site"] and f["site"]["site_key"].tolist() == ["SITE-01"]
    assert any(p.endswith("/terms") and q == {"as_of": "2026-01-01", "limit": 200} for p, q in api.calls)


def test_the_project_filter_goes_to_the_allocations():
    f = load_hr_frames(Api(), ["allocation"], project="PRJ-000009")
    assert f["allocation"].empty and "alc_key" in f["allocation"].columns


def test_an_unknown_person_is_named():
    with pytest.raises(ApiNotFound, match="EMP-999999"):
        load_hr_frames(Api(), ["employment_term"], people=["EMP-000001", "EMP-999999"])


@pytest.mark.parametrize("table", ["holiday_entitlement", "holiday_accrual", "username_history", "shared_account", "data_release"])
def test_a_table_without_an_operation_is_refused_by_name_with_what_to_do(table):
    with pytest.raises(FrameError, match=f"no operation for table {table}.*database or the release export"):
        load_hr_frames(Api(), [table])


def test_an_unknown_table_a_bad_date_and_a_bad_option_are_named():
    with pytest.raises(FrameError, match="'nonsense' is not an HR table"):
        load_hr_frames(Api(), ["nonsense"])
    with pytest.raises(ApiBadRequest, match="'31-12-2025'"):
        load_hr_frames(Api(), ["allocation"], period=("31-12-2025", "2026-01-01"))
    with pytest.raises(ApiBadRequest, match="Unknown option"):
        load_hr_frames(Api(), ["employee"], page_size=3)


def test_the_frames_are_the_same_on_every_call():
    a, b = load_hr_frames(Api()), load_hr_frames(Api())
    for t in a:
        pd.testing.assert_frame_equal(a[t], b[t])


def test_a_person_named_twice_is_read_once_and_the_order_of_the_people_is_kept():
    api = Api()
    f = load_hr_frames(api, ["leave_record"], people=["EMP-000003", "EMP-000001", "EMP-000003"])
    assert f["leave_record"]["emp_key"].tolist() == ["EMP-000003", "EMP-000001"]
    assert [p for p, _ in api.calls] == ["/employees/EMP-000003/leave-records", "/employees/EMP-000001/leave-records"]


def test_a_service_that_is_down_stops_the_load_at_the_first_person_and_does_not_call_for_the_other_899():
    class Down:
        calls = 0

        def get(self, path, params=None):
            Down.calls += 1
            return R(503, {"code": "database_unavailable", "detail": "no database", "try": "Try again in a few seconds."})
    from halvaro.core import ApiUnavailable
    people = [f"EMP-{i:06d}" for i in range(1, 900)]
    waits = []
    with pytest.raises(ApiUnavailable, match="no database"):
        load_hr_frames(Down(), ["employment_term", "leave_record"], people=people, sleep=waits.append)
    assert Down.calls == 3 and waits == [0.5, 1.0], "three attempts for the first person, then nothing"
