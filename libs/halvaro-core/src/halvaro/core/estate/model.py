"""Entity models of the estate's tables, as data: what a library's generated `model.py` is made of (ADR 0026). A `TableSpec` holds what the data contract says about a
table: its source and name, its columns in order with their logical type, whether they are required, the primary key and where a key points. `to_frame` turns rows
of a SQL answer into a frame typed by the spec; `check` says whether a frame keeps the spec.

Logical types (the data contract's, ODCS v3): string, date, timestamp, number, integer, boolean. In a frame: text stays text, a date or timestamp becomes a time zone
naive datetime64, a number a float, an integer an int64 (Int64 when there are gaps), a boolean a bool (boolean when there are gaps).
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from ..errors import FrameError

IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
LOGICAL = ("string", "date", "timestamp", "number", "integer", "boolean")


@dataclass(frozen=True)
class Column:
    """One column of a table: `primary_key` is its position in the key (0 when it is not part of it); `references` is "table.column" of a foreign key or None."""

    name: str
    logical: str
    required: bool = False
    primary_key: int = 0
    references: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        if not IDENT.match(self.name):
            raise ValueError(f"not a plain column name: {self.name!r}")
        if self.logical not in LOGICAL:
            raise ValueError(f"{self.name}: unknown logical type {self.logical!r}")


@dataclass(frozen=True)
class TableSpec:
    """One table of a source (a data contract): `source` as the contract names it (for example finance, energy-esg), `table` its name, `columns` in contract order."""

    source: str
    table: str
    columns: tuple[Column, ...]
    description: str = ""

    def __post_init__(self) -> None:
        if not IDENT.match(self.table) or not re.match(r"^[a-z][a-z0-9-]*$", self.source):
            raise ValueError(f"not a plain table or source name: {self.source}.{self.table}")

    @property
    def name(self) -> str:
        """`source.table`, as the libraries name a source table."""
        return f"{self.source}.{self.table}"

    @property
    def schema(self) -> str:
        """The database schema of the source (a hyphen of the source name is an underscore in the database)."""
        return self.source.replace("-", "_")

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.columns]

    @property
    def key(self) -> list[str]:
        """The primary key columns in key order (empty when the table has none)."""
        return [c.name for c in sorted((c for c in self.columns if c.primary_key), key=lambda c: c.primary_key)]

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise FrameError(f"{self.name} has no column {name!r}; its columns: {', '.join(self.names)}")


def _typed(values: list[Any], logical: str) -> pd.Series:
    s = pd.Series(values, dtype="object")
    gaps = s.isna().any()
    if logical in ("date", "timestamp"):
        return pd.to_datetime(s, errors="raise", utc=False)
    if logical == "number":
        return pd.to_numeric(s, errors="raise").astype("float64")
    if logical == "integer":
        return pd.to_numeric(s, errors="raise").astype("Int64" if gaps else "int64")
    if logical == "boolean":
        return s.astype("boolean" if gaps else "bool")
    return s


def to_frame(spec: TableSpec, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> pd.DataFrame:
    """A frame of `rows` (one list of values per row, in the order of `columns`) typed by the spec."""
    cols = list(columns)
    for c in cols:
        spec.column(c)
    data = {c: _typed([r[i] for r in rows], spec.column(c).logical) for i, c in enumerate(cols)}
    return pd.DataFrame(data, columns=cols)


def check(frame: pd.DataFrame, spec: TableSpec, columns: Sequence[str] | None = None) -> None:
    """Raise FrameError when the frame does not keep the spec: the columns (all of the spec, or `columns`) in that order, no gap in a required column, no repeated
    primary key when every key column is present."""
    want = list(columns) if columns is not None else spec.names
    if list(frame.columns) != want:
        raise FrameError(f"{spec.name}: columns {list(frame.columns)} differ from {want}")
    for c in want:
        if spec.column(c).required and frame[c].isna().any():
            raise FrameError(f"{spec.name}.{c} is required but has {int(frame[c].isna().sum())} empty values")
    key = spec.key
    if key and set(key) <= set(want) and frame.duplicated(key).any():
        raise FrameError(f"{spec.name}: the primary key ({', '.join(key)}) repeats in {int(frame.duplicated(key).sum())} rows")
