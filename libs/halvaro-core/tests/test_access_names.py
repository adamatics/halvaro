"""The guard reads a restricted column by the name an API or a file gives it: short, in other letter case, with blanks, and as a full id. Synthetic frames."""
import pandas as pd
import pytest
from halvaro.core import (
    Context,
    RestrictedColumnRefusal,
    require_columns,
    strip_restricted,
)

NO = Context(stage="day1", role="mcp_people", restricted_ok=False)
YES = Context(stage="day1", role="mcp_people_hr", restricted_ok=True)


@pytest.mark.parametrize("name", ["base_salary", "BASE_SALARY", " Base_Salary ", "birth_date", "hr.employment_term.base_salary", "hr.employee.birth_date"])
def test_a_restricted_column_is_refused_by_any_name_it_comes_with(name):
    with pytest.raises(RestrictedColumnRefusal) as e:
        require_columns(NO, [name])
    assert ("hr.employment_term.base_salary" in str(e.value)) or ("hr.employee.birth_date" in str(e.value))
    require_columns(YES, [name])


@pytest.mark.parametrize("name", ["team_key", "salary_band", "hr.nope.x", "finance.journal_line.amount", "base_salary_band", ""])
def test_other_columns_pass_the_guard(name):
    require_columns(NO, [name])


@pytest.mark.parametrize("header", ["base_salary", "BASE_SALARY", " base_salary", "base_salary ", "hr.employment_term.BASE_SALARY", "Hr.Employee.Birth_Date", "birth_date"])
def test_strip_restricted_drops_a_restricted_column_whatever_its_letter_case_or_blanks(header):
    frame = pd.DataFrame({"emp_key": ["EMP-000001"], header: [1], "team": ["a"], "salary_band": [2]})
    assert list(strip_restricted(frame, NO).columns) == ["emp_key", "team", "salary_band"]
    assert list(strip_restricted(frame, YES).columns) == list(frame.columns)


def test_the_message_names_the_full_id_when_the_short_name_was_given():
    with pytest.raises(RestrictedColumnRefusal, match="hr.employment_term.base_salary is restricted; role mcp_people"):
        require_columns(NO, ["base_salary"])
