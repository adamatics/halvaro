# From the pharma API to a cockpit table

Notebook `notebooks/api-to-cockpit-table.ipynb` of halvaro-pharma, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** Which customers run out of an item within the horizon, as of a day, and where does each number on the screen come from?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `check_key` | you need to know that a key has the form the pharma API accepts for its column, before you send it. | [check_key](../../halvaro-pharma/references/check_key.md) |
| `check_as_of` | you need the as-of day of a call as a real date, and want a day after the data date refused before the call. | [check_as_of](../../halvaro-pharma/references/check_as_of.md) |

## Steps

The notebook runs offline. A small client answers from the recorded answers of the API in `tests/fixtures/answers.json`, so no token and no network are needed. In an app the client is `PharmaApi(EstateClient(...))` and nothing else changes. The API answers as of a day, the way a finance cockpit answers for a month: `check_as_of` makes the day, `check_key` the key.

```python
import json
from pathlib import Path
from urllib.parse import urlencode

from halvaro.pharma import PharmaApi, check_as_of, check_key, cockpit, load

RECORDED = {c["request"]: c for c in json.loads(Path("../tests/fixtures/answers.json").read_text(encoding="utf-8"))["calls"]}


class Response:
    def __init__(self, call):
        self.status_code, self._body = call["status"], call["body"]
        self.headers = {"x-data-date": call["data_date"]} if call["data_date"] else {}

    def json(self):
        return self._body


class RecordedClient:
    """Answers GET path?params from the recording, the way the API did."""

    def get(self, path, params=None):
        query = urlencode(sorted((k, str(v)) for k, v in (params or {}).items() if v is not None))
        return Response(RECORDED[path + ("?" + query if query else "")])


api = PharmaApi(RecordedClient())
api
```

Step 1. Find the item by a part of its name. `q` is a substring search in the text columns of the list; the frame has the columns of the API document and says where it came from. `limit=5` is the page size of the recording (a real client uses the default of 200).

```python
items = load.items(api, q="qorvel", limit=5)
item_key = check_key("itm_key", items["itm_key"].iloc[0])
items[["itm_key", "description", "strength_value", "strength_unit"]], items.attrs["provenance"]["source"]
```

Step 2. Ask for the cover as of a day. The answer lists the customers whose stock runs out within the horizon; the API states the count itself.

```python
day = check_as_of("2026-11-09", data_date="2026-11-30")
answer = api.cover_projection(day, item_key, customers="running_out")
stated = cockpit.headline(answer)["n_customers_running_out"]
stated, answer.rule_id
```

Step 3. The cockpit table is a frame of the answer. It is sorted by the day the customer runs out. The warehouse table shows where the stock stands.

```python
table = cockpit.customers_running_out(answer)
by_warehouse = cockpit.cover_by_warehouse(answer)
table[["cus_key", "name", "wh_key", "runs_out_on"]].head(5), by_warehouse[["wh_key", "on_hand", "runs_out_on"]]
```

Step 4. Every value on the screen carries its source. `trace` gives the fields of the template's `Prov`: the API, the operation, the field and the data date.

```python
trace = cockpit.trace(answer, "totals.n_customers_running_out", table="pharma_core.item_site")
trace["summary"]
```

Check. The table has as many customers as the API states, no customer twice, and the frame says which operation it came from.

```python
assert len(table) == stated and table["cus_key"].is_unique
assert table["runs_out_day"].is_monotonic_increasing
assert table.attrs["operation"] == "getCoverProjection" and trace["operation"] == "getCoverProjection"
assert items.attrs["provenance"]["rows"] == len(items)
```
