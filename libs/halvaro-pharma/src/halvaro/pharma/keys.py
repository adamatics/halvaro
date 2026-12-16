"""Keys, entities and dates of the pharma API (HalSupply): the checks that run before any call, so a wrong value never leaves the process.

The entity table is the contract of the library with the API document (build/schemas/pharma/api/pharma.openapi.yaml): a test of the repository compares it with the document, so a
renamed path, key or search column fails there and not in the field. Importing this module does no I/O.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import re
from typing import Any

from halvaro.core import FrameError
from halvaro.core.registry import function


@dataclasses.dataclass(frozen=True)
class Entity:
    """One record kind of the API: its key column, key prefix, list path and the columns that `q` searches."""

    name: str
    key_column: str
    prefix: str
    path: str
    search: tuple[str, ...]
    sort: tuple[str, ...]

    @property
    def pattern(self) -> re.Pattern[str]:
        return re.compile(rf"{self.prefix}-[0-9]{{6}}")

    @property
    def example(self) -> str:
        return f"{self.prefix}-000001"


ENTITIES: dict[str, Entity] = {e.name: e for e in (
    Entity("substance", "sub_key", "PHSUB", "/substances", ("substance_code", "name", "atc_code"), ("sub_key",)),
    Entity("item", "itm_key", "PHITM", "/items", ("item_code", "description"), ("itm_key",)),
    Entity("site", "sit_key", "PHSIT", "/sites", ("name", "country"), ("sit_key",)),
    Entity("supplier", "pty_key", "PHPTY", "/suppliers", ("name", "country"), ("pty_key",)),
    Entity("purchase_order", "po_key", "PHPO", "/purchase-orders", ("po_key", "pty_key"), ("po_key",)),
    Entity("customer", "cus_key", "PHCUS", "/customers", ("name", "town", "region"), ("cus_key",)),
    Entity("case", "cas_key", "PHCAS", "/cases", ("cas_key", "case_type", "outcome_text"), ("cas_key",)),
    Entity("batch", "bat_key", "PHBAT", "/batches", ("batch_number", "bat_key"), ("bat_key",)),
)}
# Keys that the operations or the filters of a list take as a parameter but that have no list of their own (the marketing authorisation holder is a party).
EXTRA_KEYS: dict[str, str] = {"rcl_key": "PHRCL", "wh_key": "PHWH", "sig_key": "PHSIG", "mah_pty_key": "PHPTY"}
KEY_COLUMNS: dict[str, str] = {**{e.key_column: e.prefix for e in ENTITIES.values()}, **EXTRA_KEYS}
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _entity(name: str) -> Entity:
    """The record kind called `name`, or a FrameError that lists the kinds."""
    if not isinstance(name, str) or name not in ENTITIES:
        raise FrameError(f"entity {name!r} is not a record kind of the pharma API; use one of {', '.join(ENTITIES)}")
    return ENTITIES[name]


@function(sources=())
def check_key(column: str, key: Any) -> str:
    """Use this when you need to know that a key has the form the pharma API accepts for its column, before you send it.

    Rule: a key is its prefix, a dash and six digits (PHITM-000001). The column names the kind: itm_key, sit_key, sub_key, pty_key, mah_pty_key, po_key, cus_key, cas_key, bat_key, rcl_key, wh_key or sig_key.
    The key is returned unchanged; nothing is sent, nothing is looked up.

    Args:
        column: the key column of the call, for example itm_key.
        key: the key to check, as text.

    Returns:
        str: the key, unchanged.

    Raises:
        FrameError: the column is not a key column of the API, or the key is not text of the form PREFIX-000000 of that column. The message names the column, the value and an example.

    Example:
        >>> check_key("itm_key", "PHITM-000001")
        'PHITM-000001'
    """
    if column not in KEY_COLUMNS:
        raise FrameError(f"check_key: {column!r} is not a key column of the pharma API; use one of {', '.join(sorted(KEY_COLUMNS))}")
    prefix = KEY_COLUMNS[column]
    if not isinstance(key, str) or not re.fullmatch(rf"{prefix}-[0-9]{{6}}", key):
        raise FrameError(f"check_key: {column} {key!r} does not look like {prefix}-000001; pass the key as text (prefix, dash, six digits). Nothing was sent.")
    return key


@function(sources=())
def check_as_of(as_of: Any, data_date: Any = None) -> dt.date:
    """Use this when you need the as-of day of a call as a real date, and want a day after the data date refused before the call.

    Rule: as_of is a calendar day, a date or text YYYY-MM-DD; a time or a time zone is refused. When data_date (the last day of the data, header X-Data-Date) is given, a day after it is refused,
    as the API refuses it (422 as_of_after_data_date).

    Args:
        as_of: the day, as datetime.date or YYYY-MM-DD text.
        data_date: the last day of the data, or None to check the form only.

    Returns:
        datetime.date: the day.

    Raises:
        FrameError: as_of is not a real calendar day in that form, or is after data_date. The message names the value and what is allowed.

    Example:
        >>> check_as_of("2026-11-09", data_date="2026-11-30")
        datetime.date(2026, 11, 9)
    """
    day = _day("as_of", as_of)
    if data_date is not None and day > _day("data_date", data_date):
        raise FrameError(f"check_as_of: as_of {day.isoformat()} is after the data date {_day('data_date', data_date).isoformat()}; pass a day up to the data date")
    return day


def _day(name: str, value: Any) -> dt.date:
    if isinstance(value, dt.datetime):
        raise FrameError(f"check_as_of: {name} {value!r} has a time; pass a calendar day (datetime.date or YYYY-MM-DD)")
    if isinstance(value, dt.date):
        return value
    if not isinstance(value, str) or not DATE.fullmatch(value):
        raise FrameError(f"check_as_of: {name} {value!r} is not a day; pass datetime.date or text YYYY-MM-DD (2026-11-09)")
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise FrameError(f"check_as_of: {name} {value!r} is not a real calendar day; pass YYYY-MM-DD (2026-11-09)") from None
