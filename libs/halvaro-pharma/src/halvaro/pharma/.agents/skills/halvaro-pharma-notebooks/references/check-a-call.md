# Check a call to the pharma API before it is sent

Notebook `notebooks/check-a-call.ipynb` of halvaro-pharma, as text without outputs. Generated from the notebook; run the notebook to see the results.

**Question.** Are the keys and the as-of day of a call to the pharma API in the form the API accepts, and what does the library say when they are not?

## Functions used

| Function | Use this when | Reference |
|---|---|---|
| `check_key` | you need to know that a key has the form the pharma API accepts for its column, before you send it. | [check_key](../../halvaro-pharma/references/check_key.md) |
| `check_as_of` | you need the as-of day of a call as a real date, and want a day after the data date refused before the call. | [check_as_of](../../halvaro-pharma/references/check_as_of.md) |

## Steps

The notebook needs no data and no network. It uses `check_key` and `check_as_of`. Every call of the API needs an as-of day, and the key of a site, an item or a case has a fixed form. A wrong value is refused here, before anything is sent.

```python
import datetime as dt

from halvaro.core import FrameError
from halvaro.pharma import ENTITIES, check_as_of, check_key

call = {"as_of": "2026-11-09", "itm_key": "PHITM-000001"}
call
```

Step 1. The day becomes a real date. The data date is the last day of the data, which the API names in the header X-Data-Date; a later day is refused.

```python
day = check_as_of(call["as_of"], data_date="2026-11-30")
day
```

Step 2. The key has its prefix and six digits. The column names the kind of key.

```python
key = check_key("itm_key", call["itm_key"])
key
```

Step 3. A key of another kind is refused with a message that names the column, the value and an example.

```python
try:
    check_key("sit_key", call["itm_key"])
except FrameError as error:
    message = str(error)
message
```

Check. The key of every record kind starts with the prefix of its own column, and the refused call named both the column and the value.

```python
assert all(check_key(e.key_column, e.example).startswith(e.prefix) for e in ENTITIES.values())
assert "sit_key" in message and call["itm_key"] in message
assert isinstance(day, dt.date) and day.isoformat() == call["as_of"]
```
