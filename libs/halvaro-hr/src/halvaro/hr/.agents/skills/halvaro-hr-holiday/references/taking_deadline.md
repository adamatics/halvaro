# taking_deadline

```python
taking_deadline(holiday_year: str, taking_months: int) -> dt.date
```

Use this when you need the last day of the taking period of a Danish holiday year.

Rule: the taking period is the holiday year plus the following months (ferieloven § 6 stk. 1); the deadline is the last day of the month that lies taking_months after the last month of
the holiday year (holiday_year_bounds). The number of months is given by the caller, read from the law; the library holds no fact for it.

## Args

holiday_year: Danish holiday year label, for example "2025/26".
taking_months: Months of the taking period after the holiday year, 0 or more.

## Returns

The deadline as a date.

## Raises

FrameError: the label is not a Danish label, or taking_months is negative.

## Example

```python
>>> from halvaro.hr import holiday_year_bounds, taking_deadline
>>> last_day = holiday_year_bounds("2025/26")[1]
>>> taking_deadline("2025/26", 0) == last_day
True
>>> taking_deadline("2025/26", 4) > last_day
True
```

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): `legal.DK.holiday.holiday_year_start.month`, `legal.DE.holiday.holiday_year_start.month`, `legal.DK.holiday.holiday_year_start.day`, `legal.DE.holiday.holiday_year_start.day`, `legal.DK.holiday.label_format`, `legal.DE.holiday.label_format`.

Source columns: none (inputs are passed in).
