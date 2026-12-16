"""Loaders of halvaro-pharma (ADR 0026): the table lists of the pharma API (HalSupply) as typed pandas frames with provenance. The domain modules of this library never import this module.

    from halvaro.core.estate import EstateClient, HeadersHelper
    from halvaro.pharma import PharmaApi, load
    api = PharmaApi(EstateClient(token=HeadersHelper("python3 ~/.kb-mcp/headers.py")))     # in a Lab; in an app: ForwardedToken of the request
    items = load.items(api, q="qorvelta")                      # q is a substring search in the text columns the API names
    recalls = load.cases(api, case_type="recall")              # a filter is field=value or field="contains:text"

Every loader takes the PharmaApi the caller made (the library reads no credential), follows the cursor to the last page and returns one frame. The frame has the columns of the API
document in its order, dates as `datetime.date`, numbers as numbers and an empty result with its columns. A list longer than `max_rows` is `ApiTruncated`, never a shorter frame: narrow it
with q or a filter, or raise `max_rows` on purpose.

Provenance: `frame.attrs["provenance"]` is a dict (source, transform, version, as_of, data_date, query, rows) and the columns `_source`, `_transform` and `_version` repeat the first three
on every row, so the origin survives a merge or a copy to a file. `markers=False` leaves out the three columns; the attrs stay.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any

import pandas as pd

from halvaro.core.errors import ApiTruncated

from ._version import __version__
from .client import APP, PharmaApi
from .columns import API_VERSION, COLUMNS, CONTRACT
from .keys import ENTITIES, _entity

MAX_ROWS = 10_000          # the default cap of one loader call; batches and purchase orders are longer than this: filter them
_NAME = {"substance": "substances", "item": "items", "site": "sites", "supplier": "suppliers", "purchase_order": "purchase_orders", "customer": "customers", "case": "cases", "batch": "batches"}
MARKERS = ("_source", "_transform", "_version")


def _typed(kind: str, values: pd.Series) -> pd.Series:
    if kind == "date":
        return values.map(lambda v: dt.date.fromisoformat(v) if isinstance(v, str) and v else None).astype(object)
    if kind == "number":
        return pd.to_numeric(values, errors="coerce")
    return values


def table(api: PharmaApi, entity: str, *, q: str | None = None, as_of: Any = None, limit: int = 200, max_rows: int = MAX_ROWS, markers: bool = True, **filters: Any) -> pd.DataFrame:
    """The records of one list as a frame: every page, typed, with the provenance markers (see the module text). `entity` is substance, item, site, supplier, purchase_order, customer, case or batch."""
    e = _entity(entity)
    if not isinstance(max_rows, int) or isinstance(max_rows, bool) or max_rows < 1:
        raise ValueError(f"max_rows must be a positive whole number, got {max_rows!r}")
    rows: list[Mapping[str, Any]] = []
    answer = None
    for page in api.pages(entity, q=q, limit=limit, as_of=as_of, **filters):
        rows.extend(page.items)
        answer = page.answer
        if len(rows) > max_rows or (len(rows) == max_rows and page.next_cursor is not None):
            raise ApiTruncated(f"{e.path} holds more than {max_rows} rows for this query; narrow it with q or a filter, or pass a larger max_rows on purpose",
                               status=200, code="too_many_rows", path=e.path, value=max_rows)
    spec = COLUMNS[entity]
    known = [name for name, _ in spec]
    extra = sorted({k for r in rows for k in r} - set(known))
    frame = pd.DataFrame(rows, columns=known + extra) if rows else pd.DataFrame({name: pd.Series(dtype=object) for name in known})
    for name, kind in spec:
        frame[name] = _typed(kind, frame[name])
    prov = answer.provenance if answer is not None else None
    contract = prov.data_contract if prov and prov.data_contract else f"{CONTRACT[0]} {CONTRACT[1]}"
    query = {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in {"q": q, "as_of": as_of, **filters}.items() if v is not None}
    source, transform, version = f"{APP}:{e.path}", f"halvaro.pharma.load.{_NAME[entity]}", f"pharma-api {API_VERSION}; {contract}"
    frame.attrs["provenance"] = {"source": source, "transform": transform, "version": version, "library": f"halvaro-pharma {__version__}",
                                 "as_of": prov.as_of if prov else None, "data_date": answer.data_date if answer is not None else None, "query": query, "rows": len(frame)}
    if markers:
        frame["_source"], frame["_transform"], frame["_version"] = source, transform, version
    return frame


def substances(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Active substances (sub_key, substance_code, name, atc_code, valid_from, valid_to); options as in `table`."""
    return table(api, "substance", **options)


def items(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Items, the medicinal products (itm_key, item_code, description, strength, dosage_form, mah_pty_key and more); q searches item_code and description."""
    return table(api, "item", **options)


def sites(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Manufacturing and storage sites (sit_key, pty_key, name, country, site_role)."""
    return table(api, "site", **options)


def suppliers(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Suppliers and other parties (pty_key, name, country, party_type, le_key)."""
    return table(api, "supplier", **options)


def purchase_orders(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Purchase orders (po_key, pty_key, wh_key, ordered_on, status): thousands of rows, filter by ordered_on or status."""
    return table(api, "purchase_order", **options)


def customers(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Customers, pharmacies and hospital pharmacies (cus_key, name, customer_type, town, region, latitude, longitude, wh_key)."""
    return table(api, "customer", **options)


def cases(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Supply cases: shortage and recall (cas_key, case_type, status, itm_key, opened_on, closed_on, customers_ran_out, outcome_text)."""
    return table(api, "case", **options)


def batches(api: PharmaApi, **options: Any) -> pd.DataFrame:
    """Batches (bat_key, batch_number, itm_key, sit_key, manufactured_on, expiry_on, release_status): tens of thousands of rows, filter by itm_key or expiry_on."""
    return table(api, "batch", **options)


LOADERS = {"substance": substances, "item": items, "site": sites, "supplier": suppliers, "purchase_order": purchase_orders, "customer": customers, "case": cases, "batch": batches}
assert set(LOADERS) == set(ENTITIES)
