# planned_holiday_split

```python
planned_holiday_split(leave: pd.DataFrame, emp_key: str, deadline: dt.date | None, as_of: dt.date) -> PlannedHolidaySplit
```

Use this when you need a person's approved holiday after a date, split into the days on or before a deadline and the days after it.

Rule: approved holiday records (leave_type holiday, status approved) that end after as_of are counted. A record that ends on or before the deadline counts all its days before it, one
that starts after it counts all after it. A record across the deadline counts its days from its start, one per weekday: min(days, weekdays from start to the deadline) fall before it.
A public holiday before the deadline is not taken out. Without a deadline every day counts as after it.

## Args

leave: Leave frame (hr.leave_record) with emp_key, leave_type, status, start, end, days; lv_key is used when present.
emp_key: Key of the person (EMP-).
deadline: Last day of the taking period, or None when it is not known.
as_of: Records that end on or before this date are left out.

## Returns

PlannedHolidaySplit: emp_key, deadline (ISO text or None), before_deadline_days, after_deadline_days (days, 2 decimals) and records, one PlannedHolidayRow per counted record
(lv_key, start, end, days, before_deadline_days, after_deadline_days).

## Raises

FrameError: the frame lacks a required column.

## Example

```python
>>> import datetime as dt
>>> import pandas as pd
>>> from halvaro.hr import planned_holiday_split
>>> leave = pd.DataFrame({"emp_key": ["EMP-1"], "leave_type": ["holiday"], "status": ["approved"], "start": [dt.date(2026, 12, 28)],
...                       "end": [dt.date(2027, 1, 4)], "days": [5.0]})
>>> s = planned_holiday_split(leave, "EMP-1", dt.date(2026, 12, 31), dt.date(2026, 11, 30))
>>> s.before_deadline_days, s.after_deadline_days
(4.0, 1.0)
```

## Typed result

`PlannedHolidaySplit`, fields and units on the page `results.md`.

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): none.

Source columns: `hr.leave_record.emp_key`, `hr.leave_record.leave_type`, `hr.leave_record.status`, `hr.leave_record.start`, `hr.leave_record.end`, `hr.leave_record.days`, `hr.leave_record.lv_key`.
