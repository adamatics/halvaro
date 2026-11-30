"""The seam between the HR API and the pay functions: the API never returns pay, and a function that needs it says so in words that fit the case (synthetic frames, no network)."""
import datetime as dt

import pandas as pd
import pytest
from halvaro.core import Context, RestrictedColumnRefusal
from halvaro.hr import pay_frame, payroll_aggregate

EMP = pd.DataFrame({"emp_key": ["EMP-000001"], "gender": ["F"], "hire_date": [dt.date(2020, 1, 1)], "legal_entity_key": ["LE-01"]})
TERM = pd.DataFrame({"emp_key": ["EMP-000001"], "valid_from": [dt.date(2020, 1, 1)], "valid_to": [None], "team_key": ["TEAM-001"], "grade_key": ["GRA-01"], "fte": [1.0], "currency": ["DKK"]})
TEAM = pd.DataFrame({"team_key": ["TEAM-001"], "dep_key": ["DEP-01"]})
GRADE = pd.DataFrame({"gra_key": ["GRA-01"], "level": [3], "band_min_dkk": [40000.0], "band_max_dkk": [60000.0], "band_min_eur": [5000.0], "band_max_eur": [8000.0]})
MAY_READ = Context(stage="day1", role="mcp_people_hr", restricted_ok=True)
MAY_NOT = Context(stage="day1", role="mcp_people", restricted_ok=False)


def test_a_role_that_may_read_pay_and_gets_a_frame_without_it_is_told_the_column_is_not_in_the_frame():
    with pytest.raises(RestrictedColumnRefusal) as e:
        pay_frame(EMP, TERM, TEAM, GRADE, dt.date(2026, 6, 1), context=MAY_READ)
    assert e.value.absent and "not in the frame" in str(e.value) and "base_salary" in str(e.value) and "database login" in str(e.value)
    assert "may not read it" not in str(e.value), "the role may read pay: the message must not say it may not"


def test_payroll_aggregate_says_the_same_for_a_frame_without_pay():
    with pytest.raises(RestrictedColumnRefusal, match="not in the frame"):
        payroll_aggregate(TERM, TEAM, GRADE, "2026-01", "2026-03", context=MAY_READ)


def test_a_role_that_may_not_read_pay_still_gets_the_refusal_of_the_role():
    with pytest.raises(RestrictedColumnRefusal) as e:
        pay_frame(EMP, TERM, TEAM, GRADE, dt.date(2026, 6, 1), context=MAY_NOT)
    assert not e.value.absent and "may not read it" in str(e.value)
