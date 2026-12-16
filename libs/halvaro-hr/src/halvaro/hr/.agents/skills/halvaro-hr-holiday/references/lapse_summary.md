# lapse_summary

```python
lapse_summary(positions: Sequence[LapsePosition], departments: Mapping[str, str], department: str | None = None, bins: Sequence[float] = (5, 10)) -> LapseSummary
```

Use this when you need counts and days over a list of lapse positions, in total and per department.

Rule: people_open, open_days, median_open and max_open are over the people with open days (at least 0.005 day); people over a bin have open days strictly above it; people at risk have
at least 0.005 day at risk; people dropped have more than 0.1 day dropped. Sums are exact over the two-decimal values; median, max and the department average are to 1 decimal half up.
The bins are report bins, not legal values.

## Args

positions: Results of lapse_position or lapse_positions.
departments: Department name by emp_key; a person not in it counts as 'unknown'.
department: Only the people of this department; None, '' or 'all' for everyone.
bins: Report bins in days (default 5 and 10).

## Returns

LapseSummary, a frozen model whose fields carry a description and a unit (LapseSummary.columns()): department (the filter or None), people, people_open, open_days,
median_open, max_open, people_over ((bin, people) pairs), people_at_risk, at_risk_days, people_dropped, dropped_days, people_with_agreement, flags (LapseFlagCount: flag,
people) and by_department (DepartmentLapse: department, people, people_open, open_days, average_open, people_at_risk, at_risk_days, flags).

## Raises

FrameError: an item of positions is not a LapsePosition.

## Example

```python
>>> import datetime as dt
>>> import pandas as pd
>>> from halvaro.hr import lapse_positions, lapse_summary
>>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2025/26", "2025/26"], "entitlement_days": [25.0, 25.0],
...                     "carried_in_days": [0.0, 0.0], "carry_over_agreement": [False, False], "opening_balance": [False, False]})
>>> acc = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2025/26", "2025/26"], "period": ["2026-08", "2026-08"],
...                     "accrued_days": [3.0, 0.0], "taken_days": [0.0, 0.0]})
>>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
>>> ps = lapse_positions(ent, acc, leave, ["EMP-1", "EMP-2"], "2025/26", dt.date(2026, 11, 30), 4)
>>> s = lapse_summary(ps, {"EMP-1": "Service", "EMP-2": "Service"})
>>> s.people, s.people_open, s.open_days
(2, 1, 3.0)
```

## Typed result

`LapseSummary`, fields and units on the page `results.md`.

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): none.

Source columns: none (inputs are passed in).
