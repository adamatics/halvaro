# check_key

```python
check_key(column: str, key: Any) -> str
```

Use this when you need to know that a key has the form the pharma API accepts for its column, before you send it.

Rule: a key is its prefix, a dash and six digits (PHITM-000001). The column names the kind: itm_key, sit_key, sub_key, pty_key, mah_pty_key, po_key, cus_key, cas_key, bat_key, rcl_key, wh_key or sig_key.
The key is returned unchanged; nothing is sent, nothing is looked up.

## Args

column: the key column of the call, for example itm_key.
key: the key to check, as text.

## Returns

str: the key, unchanged.

## Raises

FrameError: the column is not a key column of the API, or the key is not text of the form PREFIX-000000 of that column. The message names the column, the value and an example.

## Example

```python
>>> check_key("itm_key", "PHITM-000001")
'PHITM-000001'
```

## Facts and sources

Facts: none.

Source columns: none (inputs are passed in).
