# api_data_date

```python
api_data_date(client: Any, *, attempts: int = 3, sleep: Callable[[float], None] = <built-in function sleep>) -> dt.date
```

Use this when you need the data date of the release behind an API (the "now" of its data), which every Halvaro API sends in the header X-Data-Date.

Rule: one call to /health, with the retry rule of load_api_table. The header is left out by the service while its database cannot be reached, so a missing header is an ApiUnavailable error, not a guess. The API sends the date only: the other columns of data_release (release, generated_at, seed, increment) are not available through an API.

## Args

client: An object with get(path, params=...), as for load_api_table.
attempts: The most calls (1 means no retry).
sleep: The function that waits between two attempts.

## Returns

datetime.date: the data date.

## Raises

ApiBadRequest: attempts is less than 1.
ApiUnavailable: no header, or 429, 502, 503, 504 on every attempt.
ApiTruncated: the header is not a date.
ApiRefused: 401 or 403, or a redirect to a sign-in page.

## Example

```python
>>> from halvaro.core import api_data_date
>>> class Client:
...     def get(self, path, params=None):
...         class R:
...             status_code, headers = 200, {"X-Data-Date": "2026-11-30"}
...         return R()
>>> api_data_date(Client())
datetime.date(2026, 11, 30)
```

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): none.

Source columns: none (inputs are passed in).
