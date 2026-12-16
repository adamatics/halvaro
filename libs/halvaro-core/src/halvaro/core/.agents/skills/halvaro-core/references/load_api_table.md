# load_api_table

```python
load_api_table(client: Any, path: str, params: Mapping[str, Any] | None = None, *, columns: Sequence[str] | None = None, dates: Iterable[str] = (), table: str | None = None, keys: Iterable[str] | None = None, limit: int = 200, max_pages: int = 1000, attempts: int = 3, sleep: Callable[[float], None] = <built-in function sleep>, paged: bool = True, spec: Mapping[str, Any] | None = None, sweep: Mapping[str, Iterable[Any]] | None = None) -> pd.DataFrame
```

Use this when you need a frame with every row of a list operation of a Halvaro API, in the order of the API and with the column names of the source.

Rule: pages of `limit` rows are read by next_cursor until it is null. The order is the one of the API (the key of the list, so the same on every call). A call is tried again only after 429, 502, 503, 504 or no answer at all (a refused connection, a timeout), after a wait of 0.5 s that doubles to at most 30 s (a Retry-After header is honoured up to 30 s); any other answer is final. An answer that does not follow the page contract (no items, a cursor that does not move, a short page that still has a cursor, more than max_pages pages) is an ApiTruncated error, not a smaller frame. A list with no rows gives an empty frame that has the columns, all of type object (never float64, which a merge with a text key refuses); with `spec` the numbers, flags and timestamps of the document have their types. The frame holds no time of the load. With keys, the list of each key is read in the order of the keys and the rows are put one after the other (the lists of a person: /employees/{key}/terms).

## Args

client: An object with get(path, params=...) that returns a response with status_code, json() and headers (httpx.Client and starlette's TestClient both do). The base address and the token are the client's.
path: The list path, for example /employees, or a path with {key} when keys are given.
params: Filters of the list (for example from and to); limit and cursor are set by the loader.
columns: The columns of the frame, in order; a column the API did not return is a FrameError, a column the API returned and is not named is left out. Default: the columns of `table` in the snapshot without the restricted ones, in the order of the API (the order of the source; an empty answer has the order of the document when `spec` is given, else the sorted order of the snapshot), or the keys of the first row (an empty answer without table has the columns of the document when `spec` is given, else none).
dates: The columns to turn from text into datetime.date (an empty value becomes None).
table: The source table (hr.employee) whose snapshot columns give the default columns and whose restricted columns must not be in the answer. Without a table, a column that is restricted in any table is refused when it is in the answer.
keys: Keys to put into {key} of the path, one list per key.
limit: Rows per page, 1 to 200.
max_pages: The most pages to read for one path before the loader gives up.
attempts: The most calls per page (1 means no retry).
sleep: The function that waits between two attempts (time.sleep; a test passes a recorder).
paged: False for an operation that answers all its rows in one answer without a cursor (a report such as /pay-statistics): one call, limit and cursor are not sent and the fields other than items are left out.
spec: The OpenAPI document of the API (the service gives it at /openapi.yaml; read it with yaml.safe_load). With it the columns get the types of the release (int64, Int64 where a column has a null, float32 for a 32 bit column, boolean, date, timestamp without zone), and a filter the document does not declare is an ApiBadRequest before any call (the service would ignore it and answer the whole list). Without it the values stay as the JSON has them, apart from `dates`.
sweep: One filter and its values, for example {"status": ["open", "received"]}: the list is read once for each value and the frames are put one after the other in the order of the values. Use it where the API has a default filter that hides rows (the open orders only). Not with a filter that is also in params.

## Returns

pandas.DataFrame: one row per item, the columns as asked, a fresh RangeIndex.

## Raises

ApiNotFound: 404, naming the path and the filters (with keys: the key that is unknown).
ApiBadRequest: 400 or 422, with the code and the advice of the API; also a wrong option of the loader, or, with spec, a filter or a path the document does not have.
ApiRefused: 401 or 403, or a redirect to a sign-in page.
ApiUnavailable: 429, 502, 503 or 504 on every attempt.
ApiTruncated: the answer is not a page (or, with paged False, has no list in items), the paging does not end, a page has more than 1000 rows, or a page comes twice.
RestrictedColumnRefusal: the answer holds a restricted column of `table`, or one was asked for.
FrameError: an item lacks one of the columns, a date column does not hold dates, or, with spec, a value is not of the kind the document names (1.5 for a whole number, "yes" for a flag).

## Example

```python
>>> from halvaro.core import load_api_table
>>> class Client:
...     rows = [{"emp_key": f"EMP-00000{i}", "hire_date": "2020-01-0%d" % i} for i in range(1, 6)]
...     def get(self, path, params=None):
...         start = int(params["cursor"].split("-")[1]) if "cursor" in params else 0
...         page = self.rows[start:start + params["limit"]]
...         more = start + params["limit"] < len(self.rows)
...         class R:
...             status_code, headers = 200, {}
...             def json(self_):
...                 return {"items": page, "next_cursor": page[-1]["emp_key"] if more else None}
...         return R()
>>> frame = load_api_table(Client(), "/employees", columns=["emp_key", "hire_date"], dates=["hire_date"], limit=2)
>>> frame["emp_key"].tolist()[-1], str(frame["hire_date"].iloc[0])
('EMP-000005', '2020-01-01')
```

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): none.

Source columns: none (inputs are passed in).
