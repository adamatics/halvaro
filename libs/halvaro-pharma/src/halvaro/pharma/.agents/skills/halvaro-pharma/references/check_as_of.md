# check_as_of

```python
check_as_of(as_of: Any, data_date: Any = None) -> dt.date
```

Use this when you need the as-of day of a call as a real date, and want a day after the data date refused before the call.

Rule: as_of is a calendar day, a date or text YYYY-MM-DD; a time or a time zone is refused. When data_date (the last day of the data, header X-Data-Date) is given, a day after it is refused,
as the API refuses it (422 as_of_after_data_date).

## Args

as_of: the day, as datetime.date or YYYY-MM-DD text.
data_date: the last day of the data, or None to check the form only.

## Returns

datetime.date: the day.

## Raises

FrameError: as_of is not a real calendar day in that form, or is after data_date. The message names the value and what is allowed.

## Example

```python
>>> check_as_of("2026-11-09", data_date="2026-11-30")
datetime.date(2026, 11, 9)
```

## Facts and sources

Facts: none.

Source columns: none (inputs are passed in).
