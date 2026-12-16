# Result models

Frozen dataclasses for the results of the holiday functions. `holiday_balance` returns a `HolidayBalance`; every other function with a table as result returns a container, an immutable sequence of the row model below (`result[0]`, `for row in result`, `len(result)`) with `result.to_frame()` for the DataFrame. `Model.columns()` lists the fields.

## HolidayBalance (result of `holiday_balance`, returned as is)

Result of `holiday_balance`: the balance of one person and holiday year at the end of a month.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the holiday year the balance belongs to. |
| `as_of` | `str` | date | Date asked for, as ISO text. Its month is the last month counted. |
| `entitlement_days` | `float` | days | Full-year entitlement of the person in this holiday year; 0 without an entitlement row. Reported, not part of the balance. |
| `carried_in_days` | `float` | days | Days carried into the holiday year; 0 without an entitlement row. |
| `carry_over_agreement` | `bool` | flag | True when the person has a carry-over agreement in this holiday year. |
| `accrued_days_ytd` | `float` | days | Days accrued from the start of the holiday year to the month of as_of. |
| `taken_days_ytd` | `float` | days | Days taken from the start of the holiday year to the month of as_of. |
| `balance_days` | `float` | days | carried_in_days plus accrued_days_ytd minus taken_days_ytd, rounded to 2 decimals. |
| `has_entitlement_row` | `bool` | flag | True when an entitlement row exists for the person and holiday year. |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## LedgerRow (result of `holiday_ledger`, returned as `LedgerRows`)

One row of the frame of `holiday_ledger`: the running balance of a person and holiday year after one month.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the holiday year. |
| `period` | `str` | month | Month of the row as YYYY-MM. |
| `accrued_days` | `float` | days | Days accrued in the month. |
| `taken_days` | `float` | days | Days taken in the month. |
| `balance` | `float` | days | carried_in_days plus the running sum of accrued_days minus taken_days up to and including this month, rounded to 2 decimals. |
| `opening_balance` | `bool` | flag | True when carried_in_days of the year is the start value of the data window, not a carry-over. |
| `missing_entitlement` | `bool` | flag | True when the person has no entitlement row for the holiday year; carried_in_days then counts as 0. |
| `negative` | `bool` | flag | True when balance is below zero. |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## CarryOverRow (result of `carry_over_position`, returned as `CarryOverRows`)

One row of the frame of `carry_over_position`: the days carried into a holiday year against the cap of their basis.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the holiday year the days were carried into. |
| `carried_in_days` | `float` | days | Days carried into the holiday year. |
| `carry_over_agreement` | `bool` | flag | True when the person has a carry-over agreement in this holiday year. |
| `opening_balance` | `bool` | flag | True when carried_in_days is the start value of the data window, not a carry-over. |
| `country` | `str` | text | Country whose holiday year label the row has: DK or DE. |
| `basis` | `str` | text | Basis of the cap: agreement or default. |
| `cap` | `float | None` | days | Most days the basis lets the person carry in; None on an opening row. |
| `headroom` | `float | None` | days | cap minus carried_in_days; negative when the carry-in is above the cap; None on an opening row. |
| `at_cap` | `bool` | flag | True when headroom is zero; always False on an opening row. |
| `deadline` | `dt.date | None` | date | Date by which the carried-in days are to be used (DE rows); None for DK rows. |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## CarryOverProjectionRow (result of `carry_over_projection`, returned as `CarryOverProjectionRows`)

One row of the frame of `carry_over_projection`: the carry-in the next holiday year should start with, against the stored one.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the closing holiday year. |
| `year_end_balance` | `float` | days | Balance of the last ledger period of the closing holiday year. |
| `country` | `str` | text | Country whose holiday year label the row has: DK or DE. |
| `next_holiday_year` | `str` | label | Label of the holiday year that follows. |
| `basis` | `str` | text | Basis of the cap: agreement or default. |
| `cap` | `float` | days | Most days the basis lets the person carry in. |
| `projected_carry_in` | `float` | days | year_end_balance limited to zero at the bottom and to cap at the top, rounded to 2 decimals. |
| `stored_carry_in` | `float | None` | days | carried_in_days of the next holiday year; None when the next year has no row. |
| `difference` | `float | None` | days | projected_carry_in minus stored_carry_in; None without a stored value. |
| `matches` | `bool | None` | flag | True when the size of difference is within the tolerance; None without a stored value. |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## AccrualRow (result of `accrual_expected`, returned as `AccrualRows`)

One row of the frame of `accrual_expected`: stored and expected accrual of a person in a month.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the holiday year. |
| `period` | `str` | month | Month of the row as YYYY-MM. |
| `accrued_days` | `float | None` | days | Days accrued in the month as stored; None on a month that is missing in the ledger. |
| `expected_days` | `float` | days | Monthly rate times the employed share of the month minus days of non-accruing leave, rounded to 2 decimals. |
| `missing_month` | `bool` | flag | True when the month should exist and is missing in the ledger. |
| `difference` | `float | None` | days | accrued_days minus expected_days; None on a missing month. |
| `within_tolerance` | `bool` | flag | True when the size of difference is within the tolerance; False on a missing month. |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## LeaveLedgerRow (result of `leave_vs_ledger`, returned as `LeaveLedgerRows`)

One row of the frame of `leave_vs_ledger`: holiday leave days against taken days of a person and holiday year.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str | None` | label | Label of the holiday year; None for a leave record of a person without ledger rows. |
| `leave_days` | `float` | days | Days of the holiday leave records that ended by the data date and lie in this holiday year. |
| `taken_days` | `float` | days | Sum of taken_days of the ledger in this holiday year. |
| `difference` | `float` | days | taken_days minus leave_days, rounded to 2 decimals. |
| `total_difference_days` | `float` | days | Sum of difference over all rows; the same value on every row. |
| `within_total_tolerance` | `bool` | flag | True when the size of total_difference_days is within the tolerance. |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## HighCarryOverRow (result of `high_carry_over`, returned as `HighCarryOverRows`)

One row of the frame of `high_carry_over`: a person whose carry-in is above the threshold.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the holiday year the days were carried into. |
| `carried_in_days` | `float` | days | Days carried into the holiday year. |
| `carry_over_agreement` | `bool` | flag | True when the person has a carry-over agreement in this holiday year. |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## PlannedHolidaySplit (result of `planned_holiday_split`, returned as is)

Result of `planned_holiday_split`: approved holiday of one person after a date, split at a deadline.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `deadline` | `str | None` | date | The deadline the records are split at, as ISO text; None when it is not known and every day counts as after it. |
| `before_deadline_days` | `float` | days | Approved days on or before the deadline, rounded to 2 decimals. |
| `after_deadline_days` | `float` | days | Approved days after the deadline, rounded to 2 decimals. |
| `records` | `tuple[PlannedHolidayRow, ...]` | rows | The records counted, in the order of the frame. |

## LapsePosition (result of `lapse_position`, returned as is)

Result of `lapse_position`: what is left of one person's Danish holiday year at a date under the law, against what the HR system carried into the next year.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the holiday year whose taking period is looked at. |
| `next_holiday_year` | `str` | label | Label of the holiday year that follows it. |
| `as_of` | `str` | date | Date asked for, as ISO text. |
| `year_end_carried_in_days` | `float` | days | Days carried into the holiday year (holiday_balance at its last day). |
| `year_end_accrued_days` | `float` | days | Days accrued in the holiday year (holiday_balance at its last day). |
| `year_end_taken_days` | `float` | days | Days taken in the holiday year (holiday_balance at its last day). |
| `year_end_balance` | `float` | days | Balance at the last day of the holiday year: carried in plus accrued minus taken, rounded to 2 decimals. |
| `taken_since` | `float` | days | Days taken in the next holiday year from its first month to the month of as_of. |
| `open_old_days` | `float` | days | Days of the holiday year still open: max(year_end_balance - taken_since, 0); old days are used first. |
| `planned_before_deadline` | `float` | days | Approved holiday after as_of on or before the deadline. |
| `planned_after_deadline` | `float` | days | Approved holiday after the deadline (every approved day when the deadline is not known). |
| `fifth_week_days` | `float` | days | Open days beyond the planned ones that the fifth-week rule can save: min(max(open_old_days - planned_before_deadline, 0), fifth-week fact). |
| `at_risk_days` | `float` | days | Open days that neither planned holiday nor the fifth week covers: max(open_old_days - planned_before_deadline - fifth-week fact, 0). |
| `system_carried` | `float` | days | carried_in_days of the next holiday year in the HR data; 0 without a row. |
| `system_dropped` | `float` | days | Days the HR data dropped at the turn of the year: max(year_end_balance - system_carried, 0). |
| `carry_over_agreement` | `bool` | flag | True when the next holiday year's row has a carry-over agreement. |
| `deadline` | `str | None` | date | Last day of the taking period, as ISO text; None when the number of months is not known. |
| `days_left` | `int | None` | count | Days from as_of to the deadline; None without a deadline. |
| `flags` | `tuple[str, ...]` | key | Keys of the flags that apply, in this order: dropped, house_rule, review_list, approved_after. |
| `planned` | `tuple[PlannedHolidayRow, ...]` | rows | The approved records after as_of, split at the deadline. |
| `fifth_week_cap_days` | `float` | days | Value of the fifth-week fact used (legal.DK.holiday.carryover.default_max_days). |
| `review_threshold_days` | `float` | days | Carried-in days above which the review_list flag is set (default: the policy fact policy.holiday.high_carry_over_days). |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## LapsePosition (result of `lapse_positions`, returned as `LapsePositions`)

Result of `lapse_position`: what is left of one person's Danish holiday year at a date under the law, against what the HR system carried into the next year.

| Field | Type | Unit | Description |
|---|---|---|---|
| `emp_key` | `str` | key | Key of the person (EMP-). |
| `holiday_year` | `str` | label | Label of the holiday year whose taking period is looked at. |
| `next_holiday_year` | `str` | label | Label of the holiday year that follows it. |
| `as_of` | `str` | date | Date asked for, as ISO text. |
| `year_end_carried_in_days` | `float` | days | Days carried into the holiday year (holiday_balance at its last day). |
| `year_end_accrued_days` | `float` | days | Days accrued in the holiday year (holiday_balance at its last day). |
| `year_end_taken_days` | `float` | days | Days taken in the holiday year (holiday_balance at its last day). |
| `year_end_balance` | `float` | days | Balance at the last day of the holiday year: carried in plus accrued minus taken, rounded to 2 decimals. |
| `taken_since` | `float` | days | Days taken in the next holiday year from its first month to the month of as_of. |
| `open_old_days` | `float` | days | Days of the holiday year still open: max(year_end_balance - taken_since, 0); old days are used first. |
| `planned_before_deadline` | `float` | days | Approved holiday after as_of on or before the deadline. |
| `planned_after_deadline` | `float` | days | Approved holiday after the deadline (every approved day when the deadline is not known). |
| `fifth_week_days` | `float` | days | Open days beyond the planned ones that the fifth-week rule can save: min(max(open_old_days - planned_before_deadline, 0), fifth-week fact). |
| `at_risk_days` | `float` | days | Open days that neither planned holiday nor the fifth week covers: max(open_old_days - planned_before_deadline - fifth-week fact, 0). |
| `system_carried` | `float` | days | carried_in_days of the next holiday year in the HR data; 0 without a row. |
| `system_dropped` | `float` | days | Days the HR data dropped at the turn of the year: max(year_end_balance - system_carried, 0). |
| `carry_over_agreement` | `bool` | flag | True when the next holiday year's row has a carry-over agreement. |
| `deadline` | `str | None` | date | Last day of the taking period, as ISO text; None when the number of months is not known. |
| `days_left` | `int | None` | count | Days from as_of to the deadline; None without a deadline. |
| `flags` | `tuple[str, ...]` | key | Keys of the flags that apply, in this order: dropped, house_rule, review_list, approved_after. |
| `planned` | `tuple[PlannedHolidayRow, ...]` | rows | The approved records after as_of, split at the deadline. |
| `fifth_week_cap_days` | `float` | days | Value of the fifth-week fact used (legal.DK.holiday.carryover.default_max_days). |
| `review_threshold_days` | `float` | days | Carried-in days above which the review_list flag is set (default: the policy fact policy.holiday.high_carry_over_days). |
| `legal_status` | `str` | status | Combined status of the legal facts behind the result (VERIFY, verified, synthetic or proposed). |

## LapseSummary (result of `lapse_summary`, returned as is)

Result of `lapse_summary`: counts and days over a list of lapse positions.

| Field | Type | Unit | Description |
|---|---|---|---|
| `department` | `str | None` | label | The department the positions were filtered to; None for all. |
| `people` | `int` | count | People in the positions. |
| `people_open` | `int` | count | People with open days (open_old_days at least 0.005). |
| `open_days` | `float` | days | Open days of those people, summed to 2 decimals. |
| `median_open` | `float` | days | Median of the open days of those people, to 1 decimal half up. |
| `max_open` | `float` | days | Largest open days of one person, to 1 decimal half up. |
| `people_over` | `tuple[tuple[float, int], ...]` | rows | (bin, people with open days strictly above the bin) for each report bin. |
| `people_at_risk` | `int` | count | People with days at risk. |
| `at_risk_days` | `float` | days | Days at risk, summed to 2 decimals. |
| `people_dropped` | `int` | count | People for whom the HR data dropped more than 0.1 day. |
| `dropped_days` | `float` | days | Days dropped for those people, summed to 2 decimals. |
| `people_with_agreement` | `int` | count | People whose next holiday year has a carry-over agreement. |
| `flags` | `tuple[LapseFlagCount, ...]` | rows | People per flag, in the order of the flags of lapse_position. |
| `by_department` | `tuple[DepartmentLapse, ...]` | rows | One row per department, most days at risk first, then most open days, then the name. |

## HandlerOption (result of `handler_options`, returned as is)

One option the handler has for a person's open days (part of `handler_options`).

| Field | Type | Unit | Description |
|---|---|---|---|
| `key` | `str` | key | Key of the option: plan, transfer, payout or nothing. |
| `settles_days` | `float` | days | Days this option settles. |
| `deadline` | `str | None` | date | The deadline the option is measured against, as ISO text; None when it is not known. |
| `rules` | `tuple[str, ...]` | key | Ids of the provisions behind the option in kb-dk-law-hr. |
