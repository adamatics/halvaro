"""load_hr_frames: the masters by key, the key lists and the options (gaps that a mutation run of the module found in test_apiframes.py). Synthetic rows, no network."""
import copy
import datetime as dt

import pytest
import test_apiframes as T
from halvaro.core import ApiUnavailable
from halvaro.hr import load_hr_frames


@pytest.fixture()
def terms(monkeypatch):
    """The terms of the three people with the team keys out of order and one team key and one site missing."""
    t = copy.deepcopy(T.TERMS)
    t["EMP-000001"][0]["team_key"], t["EMP-000003"][0]["team_key"] = "TEAM-003", "TEAM-001"
    monkeypatch.setattr(T, "TERMS", t)
    return t


def test_the_masters_are_read_in_the_order_of_their_keys_not_the_order_of_the_people(terms):
    api = T.Api()
    f = load_hr_frames(api, ["team"])
    teams = [p for p, _ in api.calls if p.startswith("/teams/")]
    assert teams == ["/teams/TEAM-001", "/teams/TEAM-002", "/teams/TEAM-003"] and f["team"]["team_key"].tolist() == ["TEAM-001", "TEAM-002", "TEAM-003"]


def test_a_term_without_a_team_is_not_asked_for_and_the_other_teams_are_read(terms):
    terms["EMP-000002"][0]["team_key"] = None
    api = T.Api()
    f = load_hr_frames(api, ["team"])
    assert [p for p, _ in api.calls if p.startswith("/teams/")] == ["/teams/TEAM-001", "/teams/TEAM-003"] and len(f["team"]) == 2


def test_a_team_without_a_site_is_not_asked_for_a_site(monkeypatch):
    team = copy.deepcopy(T.TEAM)
    for t in team.values():
        t["site_key"] = None
    monkeypatch.setattr(T, "TEAM", team)
    api = T.Api()
    f = load_hr_frames(api, ["site"])
    assert not [p for p, _ in api.calls if p.startswith("/sites/")] and len(f["site"]) == 0


def test_a_table_named_twice_is_read_once_and_returned_once():
    api = T.Api()
    f = load_hr_frames(api, ["employee", "employee"])
    assert list(f) == ["employee"] and [p for p, _ in api.calls] == ["/employees"]


def test_every_date_column_of_every_table_is_a_date():
    f = load_hr_frames(T.Api(), ["employment_term", "leave_record", "allocation", "employee"])
    assert f["employment_term"]["valid_from"].tolist() == [dt.date(2023, 1, 1)] * 3 and f["employment_term"]["valid_to"].tolist() == [None] * 3
    assert f["leave_record"]["start"].tolist() == [dt.date(2025, 7, 1)] * 3 and f["leave_record"]["end"].tolist() == [dt.date(2025, 7, 4)] * 3
    assert f["allocation"]["start"].tolist() == [dt.date(2025, 1, 1)] and f["allocation"]["end"].tolist() == [dt.date(2025, 2, 1)]
    assert f["employee"]["hire_date"].tolist() == [dt.date(2020, 1, 1)] * 3


def test_a_department_asked_alone_is_found_from_the_teams_and_from_the_roles_of_the_terms():
    api = T.Api()
    f = load_hr_frames(api, ["department"])
    assert f["department"]["dep_key"].tolist() == ["DEP-01", "DEP-02"], "DEP-01 is the department of the teams, DEP-02 the one of the roles"
    assert any(p.startswith("/roles/") for p, _ in api.calls) and any(p.startswith("/teams/") for p, _ in api.calls)


def test_attempts_and_the_waits_reach_the_reads_by_key():
    class Busy(T.Api):
        def get(self, path, params=None):
            if path == "/grades/GRA-01":
                self.calls.append((path, dict(params or {})))
                return T.R(503, {"code": "unavailable", "detail": "Busy.", "try": "Wait."})
            return super().get(path, params)
    waits = []
    api = Busy()
    with pytest.raises(ApiUnavailable):
        load_hr_frames(api, ["grade"], attempts=1, sleep=waits.append)
    assert [p for p, _ in api.calls].count("/grades/GRA-01") == 1 and waits == []
    api = Busy()
    with pytest.raises(ApiUnavailable):
        load_hr_frames(api, ["grade"], attempts=3, sleep=waits.append)
    assert [p for p, _ in api.calls].count("/grades/GRA-01") == 3 and waits == [0.5, 1.0]
