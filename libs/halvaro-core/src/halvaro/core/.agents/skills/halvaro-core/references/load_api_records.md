# load_api_records

```python
load_api_records(client: Any, path: str, keys: Iterable[str], *, columns: Sequence[str] | None = None, dates: Iterable[str] = (), table: str | None = None, attempts: int = 3, sleep: Callable[[float], None] = <built-in function sleep>, spec: Mapping[str, Any] | None = None) -> pd.DataFrame
```

Use this when you need a frame from an operation that gives one record by key (GET /teams/{key}), one row for each key in the order of the keys.

Rule: the same retry rule, restricted columns and column rules as load_api_table. A key that the API does not know is an ApiNotFound error that names the key: the frame never has fewer rows than keys. No keys give an empty frame that has the columns. The API has no list of such a table, so the caller takes the keys from the frames it has (the team keys of the employment terms).

## Args

client: An object with get(path, params=...), as for load_api_table.
path: The path with {key}, for example /teams/{key}.
keys: The keys, one call each.
columns: The columns of the frame, as for load_api_table.
dates: The columns to turn into datetime.date.
table: The source table whose snapshot columns and restricted columns are used.
attempts: The most calls per key (1 means no retry).
sleep: The function that waits between two attempts.
spec: The OpenAPI document of the API, as for load_api_table: the columns get the types of the release.

## Returns

pandas.DataFrame: one row per key, in the order of the keys.

## Raises

ApiNotFound: a key is unknown to the API.
ApiBadRequest: 400 or 422, or a wrong option of the loader.
ApiRefused: 401 or 403.
ApiUnavailable: 429, 502, 503 or 504 on every attempt.
ApiTruncated: an answer is not one record.
RestrictedColumnRefusal: the answer holds a restricted column of `table`, or one was asked for.
FrameError: a record lacks one of the columns.

## Example

```python
>>> from halvaro.core import load_api_records
>>> class Client:
...     def get(self, path, params=None):
...         class R:
...             status_code, headers = 200, {}
...             def json(self_):
...                 return {"team_key": path.rsplit("/", 1)[1], "name": "Team"}
...         return R()
>>> load_api_records(Client(), "/teams/{key}", ["TEAM-001", "TEAM-002"], columns=["team_key", "name"])["team_key"].tolist()
['TEAM-001', 'TEAM-002']
```

## Facts and sources

Facts (read with `halvaro.core.fact(id)`; values and status are not repeated here): none.

Source columns: none (inputs are passed in).
