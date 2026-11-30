"""A loader that reads tables of the estate through a SQL (MCP) server, typed and checked by the tables' specs (ADR 0026). It keeps the loading contract of
`halvaro.core.loader_contract`: `load(source, table, columns=None, where=None)` and `iter_chunks(...)`, frames with the source column names in contract order.

    loader = SqlLoader(client, "halvaro-mcp-business", finance.model.TABLES)
    tb = loader.load("finance", "trial_balance", where={"le_key": "LE-01", "period": ["2025-01", "2025-02"]})

The SQL servers answer at most 1000 rows and about 1 MB of JSON per call, so a table is read in pages by its primary key (keyset paging: each page starts after the
last key of the one before), and a page the size limit cut short simply makes the next page start earlier. A request that would pass `row_budget` rows stops with an
error that says to filter. `where` is equality: a value, or a list or tuple of values (IN). Column names come only from the spec and values are written as SQL
literals of the column's type, so no text of the caller reaches the statement unquoted; the server runs it read only, with a time limit, and refuses restricted
columns by itself.
"""
from __future__ import annotations

import datetime as dt
import math
import numbers
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from typing import Any

import pandas as pd

from ..errors import FrameError
from .model import TableSpec, check, to_frame
from .protocol import EstateError

PAGE_ROWS = 1000          # the most rows a SQL server returns per call
ROW_BUDGET = 50_000       # the most rows one load may read; more means: filter or aggregate in SQL


def literal(value: Any, logical: str) -> str:
    """`value` as a SQL literal for a column of the logical type (date and timestamp values are cast)."""
    if value is None:
        raise FrameError("compare with None is not supported; leave the column out of where")
    if logical == "boolean":
        if not isinstance(value, bool):
            raise FrameError(f"a boolean column needs True or False, got {value!r}")
        return "TRUE" if value else "FALSE"
    if logical in ("number", "integer"):
        if isinstance(value, bool) or not isinstance(value, numbers.Real) or not math.isfinite(float(value)):
            raise FrameError(f"a {logical} column needs a finite number, got {value!r}")
        return repr(int(float(value))) if logical == "integer" else repr(float(value))
    if logical in ("date", "timestamp"):
        text = value.isoformat() if isinstance(value, (dt.date, dt.datetime, pd.Timestamp)) else str(value)
        try:
            (dt.datetime if logical == "timestamp" else dt.date).fromisoformat(text)
        except ValueError:
            raise FrameError(f"a {logical} column needs an ISO {logical}, got {value!r}") from None
        return f"'{text}'::{logical}"
    return "'" + str(value).replace("'", "''") + "'"


def _quote(name: str) -> str:
    return f'"{name}"'


class SqlLoader:
    """Tables of `tables` ({"source.table": TableSpec}) read through the SQL (MCP) server `server` with `client` (an EstateClient)."""

    def __init__(self, client: Any, server: str, tables: Mapping[str, TableSpec], *, page_rows: int = PAGE_ROWS, row_budget: int = ROW_BUDGET):
        if not 1 <= page_rows <= PAGE_ROWS:
            raise ValueError(f"page_rows is 1 to {PAGE_ROWS}")
        self.client, self.server, self.tables = client, server, dict(tables)
        self.page_rows, self.row_budget = page_rows, row_budget
        self.calls = 0                                     # SQL calls made, for the record of a run

    def spec(self, source: str, table: str) -> TableSpec:
        try:
            return self.tables[f"{source}.{table}"]
        except KeyError:
            raise FrameError(f"no model of {source}.{table}; the models here: {', '.join(sorted(self.tables))}") from None

    def statement(self, spec: TableSpec, columns: Sequence[str], where: Mapping[str, Any], after: Sequence[Any] | None) -> str:
        """The SELECT of one page: `columns` (plus the key), the conditions of `where`, after the key `after`, ordered by the key."""
        key = spec.key
        select = list(columns) + [k for k in key if k not in columns]
        conds = []
        for name, value in where.items():
            col = spec.column(name)
            if isinstance(value, (list, tuple, set, frozenset)):
                vals = sorted(value, key=str) if isinstance(value, (set, frozenset)) else list(value)
                if not vals:
                    raise FrameError(f"where {name}: an empty list matches nothing")
                conds.append(f"{_quote(name)} IN ({', '.join(literal(v, col.logical) for v in vals)})")
            else:
                conds.append(f"{_quote(name)} = {literal(value, col.logical)}")
        if after is not None:
            conds.append(f"({', '.join(map(_quote, key))}) > ({', '.join(literal(v, spec.column(k).logical) for k, v in zip(key, after, strict=True))})")
        sql = f"SELECT {', '.join(map(_quote, select))} FROM {_quote(spec.schema)}.{_quote(spec.table)}"
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        if key:
            sql += f" ORDER BY {', '.join(map(_quote, key))}"
        return sql + f" LIMIT {self.page_rows}"

    def plan(self, source: str, table: str, columns: Sequence[str] | None, where: Mapping[str, Any] | None) -> tuple[TableSpec, list[str], dict[str, Any]]:
        """The spec, the columns (default all, in contract order) and the conditions of one load, checked against the spec before any call."""
        spec = self.spec(source, table)
        cols = list(columns) if columns is not None else spec.names
        for c in cols:
            spec.column(c)
        where = dict(where or {})
        for name in where:
            spec.column(name)
        return spec, cols, where

    def arguments(self, spec: TableSpec, cols: Sequence[str], where: Mapping[str, Any], after: Sequence[Any] | None) -> dict[str, Any]:
        """The run_query arguments of one page."""
        return {"sql": self.statement(spec, cols, where, after), "max_rows": self.page_rows}

    def page(self, spec: TableSpec, cols: Sequence[str], where: Mapping[str, Any], answer: Any, total: int, first: bool) -> tuple[pd.DataFrame | None, list[Any] | None, int]:
        """Read one run_query answer: (the frame to yield or None, the key to start the next page after or None when this was the last, the rows read so far)."""
        if not isinstance(answer, dict) or "rows" not in answer:
            raise EstateError(f"{self.server} sent no rows for {spec.name}: {str(answer)[:200]}")
        key = spec.key
        names = [c["name"] if isinstance(c, dict) else str(c) for c in answer.get("columns", [])]
        rows = answer["rows"]
        cut = answer.get("truncated_by") if answer.get("truncated") else None
        if cut and not rows:
            raise EstateError(f"one row of {spec.name} is larger than the size limit of {self.server}; select fewer columns")
        if not key and (cut or len(rows) >= self.page_rows):
            raise EstateError(f"{spec.name} has no primary key to page by and more than {self.page_rows} rows match: filter it")
        total += len(rows)
        if total > self.row_budget:
            raise EstateError(f"{spec.name}: more than {self.row_budget} rows match {where or 'no filter'}; filter it (where) or aggregate in SQL")
        frame = to_frame(spec, names, rows)
        out = frame[list(cols)].reset_index(drop=True)
        check(out, spec, cols)
        if not key or (not cut and len(rows) < self.page_rows):
            return (out if len(out) or first else None), None, total
        after = [frame[k].iloc[-1] for k in key]
        after = [v.date() if isinstance(v, pd.Timestamp) and spec.column(k).logical == "date" else v for k, v in zip(key, after, strict=True)]
        return (out if len(out) or first else None), after, total

    def iter_chunks(self, source: str, table: str, columns: Sequence[str] | None = None, where: Mapping[str, Any] | None = None) -> Iterator[pd.DataFrame]:
        """The rows of the table one page at a time, each a frame of `columns` (default all, in contract order) checked by the spec."""
        spec, cols, cond = self.plan(source, table, columns, where)
        after: list[Any] | None = None
        total, first = 0, True
        while True:
            answer = self.client.tool(self.server, "run_query", self.arguments(spec, cols, cond, after))
            self.calls += 1
            out, after, total = self.page(spec, cols, cond, answer, total, first)
            first = False
            if out is not None:
                yield out
            if after is None:
                return

    def load(self, source: str, table: str, columns: Sequence[str] | None = None, where: Mapping[str, Any] | None = None) -> pd.DataFrame:
        """The whole matching table as one frame (the pages put together), checked by the spec."""
        return joined(self.spec(source, table), list(self.iter_chunks(source, table, columns, where)), columns)


def joined(spec: TableSpec, chunks: list[pd.DataFrame], columns: Sequence[str] | None) -> pd.DataFrame:
    """The pages of one load as one frame, checked by the spec."""
    frame = pd.concat(chunks, ignore_index=True) if len(chunks) > 1 else chunks[0]
    check(frame, spec, list(columns) if columns is not None else None)
    return frame


class AsyncSqlLoader(SqlLoader):
    """The SqlLoader for an AsyncEstateClient (apps): the same statements, paging, budget and checks, with `await loader.load(...)` and `async for chunk in
    loader.iter_chunks(...)`. It does not keep the sync loading contract of loader_contract (its methods are coroutines)."""

    async def iter_chunks(self, source: str, table: str, columns: Sequence[str] | None = None,  # type: ignore[override]
                          where: Mapping[str, Any] | None = None) -> AsyncIterator[pd.DataFrame]:
        spec, cols, cond = self.plan(source, table, columns, where)
        after: list[Any] | None = None
        total, first = 0, True
        while True:
            answer = await self.client.tool(self.server, "run_query", self.arguments(spec, cols, cond, after))
            self.calls += 1
            out, after, total = self.page(spec, cols, cond, answer, total, first)
            first = False
            if out is not None:
                yield out
            if after is None:
                return

    async def load(self, source: str, table: str, columns: Sequence[str] | None = None,  # type: ignore[override]
                   where: Mapping[str, Any] | None = None) -> pd.DataFrame:
        spec = self.spec(source, table)
        return joined(spec, [c async for c in self.iter_chunks(source, table, columns, where)], columns)
