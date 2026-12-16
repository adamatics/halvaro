# handler_options

```python
handler_options(position: LapsePosition) -> tuple[HandlerOption, ...]
```

Use this when you need the days each option of a holiday handler settles for one person's lapse position.

Rule: plan holiday before the deadline settles up to open_old_days (ferieloven § 6); a written transfer agreement settles fifth_week_days (§ 21); a payout settles fifth_week_days
(§§ 23 and 24); doing nothing leaves at_risk_days to go to the holiday fund after the deadline (§ 34). No recommendation: the handler decides.

## Args

position: A result of lapse_position.

## Returns

A tuple of four HandlerOption in the order plan, transfer, payout, nothing; each with key, settles_days (days), deadline (ISO text or None) and rules (the ids of the
provisions in kb-dk-law-hr).

## Raises

FrameError: position is not a LapsePosition.

## Example

```python
>>> import datetime as dt
>>> import pandas as pd
>>> from halvaro.hr import handler_options, lapse_position
>>> ent = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "entitlement_days": [25.0], "carried_in_days": [0.0], "carry_over_agreement": [False]})
>>> acc = pd.DataFrame({"emp_key": ["EMP-1"], "holiday_year": ["2025/26"], "period": ["2026-08"], "accrued_days": [3.0], "taken_days": [0.0]})
>>> leave = pd.DataFrame(columns=["emp_key", "leave_type", "status", "start", "end", "days"])
>>> [(o.key, o.settles_days) for o in handler_options(lapse_position(ent, acc, leave, "EMP-1", "2025/26", dt.date(2026, 11, 30), 4))][0]
('plan', 3.0)
```

## Typed result

`HandlerOption`, fields and units on the page `results.md`.

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): `legal.DK.holiday.carryover.default_max_days`.

Source columns: none (inputs are passed in).
