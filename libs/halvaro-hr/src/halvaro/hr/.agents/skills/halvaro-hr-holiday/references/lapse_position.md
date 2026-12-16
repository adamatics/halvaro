# lapse_position

```python
lapse_position(ent: pd.DataFrame, acc: pd.DataFrame, leave: pd.DataFrame, emp_key: str, holiday_year: str, as_of: dt.date, taking_months: int | None, review_threshold: float | PolicyDefault = policy:policy.holiday.high_carry_over_days) -> LapsePosition
```

Use this when you need what is left of one person's Danish holiday year at a date under the law, what is at risk at the deadline, and what the HR system dropped.

Rule: year_end_balance is holiday_balance at the last day of the holiday year. taken_since is the taken days of the next holiday year up to the month of as_of. Old days are used first:
open_old_days = max(year_end_balance - taken_since, 0). Approved holiday after as_of is split at the deadline (planned_holiday_split). The fifth-week fact
(legal.DK.holiday.carryover.default_max_days) bounds what a transfer or payout can save: fifth_week_days = min(max(open - planned_before, 0), fact) and
at_risk_days = max(open - planned_before - fact, 0). system_carried is carried_in_days of the next year's row and system_dropped = max(year_end_balance - system_carried, 0).
Flags: dropped (more than 0.1 day dropped), house_rule (carried more than the fifth-week fact), review_list (carried more than the review threshold), approved_after (approved days after
the deadline while days are at risk). All days are rounded to 2 decimals half up.

## Args

ent: Entitlement frame (hr.holiday_entitlement) with emp_key, holiday_year, entitlement_days, carried_in_days, carry_over_agreement.
acc: Accrual frame (hr.holiday_accrual) with emp_key, holiday_year, period (YYYY-MM), accrued_days, taken_days.
leave: Leave frame (hr.leave_record) with emp_key, leave_type, status, start, end, days.
emp_key: Key of the person (EMP-).
holiday_year: Danish holiday year label whose taking period is looked at, for example "2025/26".
as_of: The date of the data.
taking_months: Months of the taking period after the holiday year (ferieloven § 6 stk. 1), or None when not known: the deadline is then None and every approved day counts as after it.
review_threshold: Days. Carried-in days above this set the review_list flag. Default: the policy fact policy.holiday.high_carry_over_days.

## Returns

LapsePosition, a frozen model whose fields carry a description and a unit (LapsePosition.columns()): emp_key, holiday_year, next_holiday_year, as_of; the year end parts
year_end_carried_in_days, year_end_accrued_days, year_end_taken_days and year_end_balance; taken_since, open_old_days, planned_before_deadline, planned_after_deadline,
fifth_week_days, at_risk_days, system_carried, system_dropped (days); carry_over_agreement (flag); deadline (ISO text or None), days_left (or None); flags (keys); planned (the
records, PlannedHolidayRow); fifth_week_cap_days and review_threshold_days (the values used); legal_status. result.to_dict() gives the fields as a dict.

## Raises

FrameError: a frame lacks a required column, the label is not a Danish label, or holiday_balance refuses the frames.

## Example

```python
>>> import datetime as dt
>>> import pandas as pd
>>> from halvaro.core import fact
>>> from halvaro.hr import lapse_position
>>> fifth = fact("legal.DK.holiday.carryover.default_max_days").value
>>> ent = pd.DataFrame({"emp_key": ["EMP-1", "EMP-1"], "holiday_year": ["2025/26", "2026/27"], "entitlement_days": [25.0, 25.0],
...                     "carried_in_days": [0.0, 10.0], "carry_over_agreement": [False, True]})
>>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "period": ["2026-08"], "accrued_days": [16.76], "taken_days": [0.0]})
>>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
>>> p = lapse_position(ent, acc, leave, "EMP-1", "2025/26", dt.date(2026, 11, 30), 4)
>>> p.open_old_days, p.system_dropped
(16.76, 6.76)
>>> p.at_risk_days == round(16.76 - fifth, 2)
True
```

## Typed result

`LapsePosition`, fields and units on the page `results.md`.

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): `legal.DK.holiday.carryover.default_max_days`, `legal.DK.holiday.carryover.agreement_max_days`, `legal.DK.holiday.holiday_year_start.month`, `legal.DE.holiday.holiday_year_start.month`, `legal.DK.holiday.holiday_year_start.day`, `legal.DE.holiday.holiday_year_start.day`, `legal.DK.holiday.label_format`, `legal.DE.holiday.label_format`, `policy.holiday.high_carry_over_days`.

Source columns: `hr.holiday_entitlement.emp_key`, `hr.holiday_entitlement.holiday_year`, `hr.holiday_entitlement.carried_in_days`, `hr.holiday_entitlement.carry_over_agreement`, `hr.holiday_entitlement.opening_balance`, `hr.holiday_accrual.emp_key`, `hr.holiday_accrual.holiday_year`, `hr.holiday_accrual.period`, `hr.holiday_accrual.accrued_days`, `hr.holiday_accrual.taken_days`, `hr.leave_record.emp_key`, `hr.leave_record.leave_type`, `hr.leave_record.status`, `hr.leave_record.start`, `hr.leave_record.end`, `hr.leave_record.days`, `hr.leave_record.lv_key`, `hr.holiday_entitlement.entitlement_days`.
