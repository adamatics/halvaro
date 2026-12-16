# lapse_positions

```python
lapse_positions(ent: pd.DataFrame, acc: pd.DataFrame, leave: pd.DataFrame, emp_keys: Sequence[str], holiday_year: str, as_of: dt.date, taking_months: int | None, review_threshold: float | PolicyDefault = policy:policy.holiday.high_carry_over_days) -> LapsePositions
```

Use this when you need lapse_position for a group of people, for example every active employee of one legal entity.

Rule: lapse_position for every key of emp_keys that has an entitlement row of the holiday year that is not an opening row; other keys are left out. The order is the order of emp_keys.

## Args

ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, entitlement_days, carried_in_days, carry_over_agreement, opening_balance.
acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, period (YYYY-MM), accrued_days, taken_days.
leave: Leave frame (hr.leave_record) with emp_key, leave_type, status, start, end, days.
emp_keys: Keys of the people to look at (EMP-).
holiday_year: Danish holiday year label, for example "2025/26".
as_of: The date of the data.
taking_months: Months of the taking period after the holiday year, or None when not known.
review_threshold: Days. Default: the policy fact policy.holiday.high_carry_over_days.

## Returns

LapsePositions: an immutable sequence of LapsePosition with the fields of lapse_position (emp_key, holiday_year, next_holiday_year, as_of, year_end_carried_in_days,
year_end_accrued_days, year_end_taken_days, year_end_balance, taken_since, open_old_days, planned_before_deadline, planned_after_deadline, fifth_week_days, at_risk_days,
system_carried, system_dropped, carry_over_agreement, deadline, days_left, flags, planned, fifth_week_cap_days, review_threshold_days, legal_status). result.to_frame() gives a
DataFrame and result.policy_status the status of the review threshold fact when its default was used.

## Raises

FrameError: a frame lacks a required column or the label is not a Danish label.

## Example

```python
>>> import datetime as dt
>>> import pandas as pd
>>> from halvaro.hr import lapse_positions
>>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-2"], "holiday_year": ["2025/26", "2025/26"], "entitlement_days": [25.0, 25.0],
...                     "carried_in_days": [0.0, 0.0], "carry_over_agreement": [False, False], "opening_balance": [False, True]})
>>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "period": ["2026-08"], "accrued_days": [3.0], "taken_days": [0.0]})
>>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
>>> [p.emp_key for p in lapse_positions(ent, acc, leave, ["EMP-1", "EMP-2", "EMP-3"], "2025/26", dt.date(2026, 11, 30), 4)]
['EMP-1']
```

## Typed result

`LapsePositions`, a sequence of `LapsePosition`; `to_frame()` gives the DataFrame. Fields and units on the page `results.md`.

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): `legal.DK.holiday.carryover.default_max_days`, `legal.DK.holiday.carryover.agreement_max_days`, `legal.DK.holiday.holiday_year_start.month`, `legal.DE.holiday.holiday_year_start.month`, `legal.DK.holiday.holiday_year_start.day`, `legal.DE.holiday.holiday_year_start.day`, `legal.DK.holiday.label_format`, `legal.DE.holiday.label_format`, `policy.holiday.high_carry_over_days`.

Source columns: `hr.holiday_entitlement.emp_key`, `hr.holiday_entitlement.holiday_year`, `hr.holiday_entitlement.carried_in_days`, `hr.holiday_entitlement.carry_over_agreement`, `hr.holiday_entitlement.opening_balance`, `hr.holiday_accrual.emp_key`, `hr.holiday_accrual.holiday_year`, `hr.holiday_accrual.period`, `hr.holiday_accrual.accrued_days`, `hr.holiday_accrual.taken_days`, `hr.leave_record.emp_key`, `hr.leave_record.leave_type`, `hr.leave_record.status`, `hr.leave_record.start`, `hr.leave_record.end`, `hr.leave_record.days`, `hr.leave_record.lv_key`, `hr.holiday_entitlement.entitlement_days`, `hr.holiday_entitlement.opening_balance`.
