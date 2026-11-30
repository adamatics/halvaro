"""A SQL (MCP) server in miniature, for tests without the network (ADR 0026): `run_query` on SQLite with the answers of the estate's SQL servers (rows as lists, at
most max_rows rows, the size cut of max_bytes, the truncated flags). A SqlLoader given a `FakeSqlServer` in place of an EstateClient runs its real statements.

    server = FakeSqlServer({"finance.trial_balance": frame})
    loader = SqlLoader(server, "halvaro-mcp-business", model.TABLES)

SQLite reads the statements a SqlLoader writes once the `::date` and `::timestamp` casts are dropped (its row values, IN lists and quoted names are standard).
Booleans are stored as 0 and 1 and come back as True and False for the columns given in `booleans`.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd


class FakeSqlServer:
    """`tables`: {"schema.table": frame}; `booleans`: names of boolean columns. Keeps every statement in `statements`."""

    def __init__(self, tables: Mapping[str, pd.DataFrame], *, booleans: Iterable[str] = (), max_bytes: int = 1_000_000):
        self.db = sqlite3.connect(":memory:")
        self.booleans, self.max_bytes = set(booleans), max_bytes
        self.statements: list[str] = []
        attached: set[str] = set()
        for name, df in tables.items():
            schema, table = name.split(".", 1)
            if schema not in attached:
                self.db.execute(f"ATTACH ':memory:' AS \"{schema}\"")
                attached.add(schema)
            self.db.execute(f'CREATE TABLE "{schema}"."{table}" ({", ".join(chr(34) + c + chr(34) for c in df.columns)})')
            rows = [[self._plain(v) for v in row] for row in df.itertuples(index=False)]
            self.db.executemany(f'INSERT INTO "{schema}"."{table}" VALUES ({", ".join("?" * len(df.columns))})', rows)

    @staticmethod
    def _plain(v: Any) -> Any:
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, pd.Timestamp):
            return v.date().isoformat() if v == v.normalize() else v.isoformat()
        if v is None or (isinstance(v, float) and v != v) or v is pd.NaT:
            return None
        return v.item() if hasattr(v, "item") else v

    def tool(self, app: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name != "run_query":
            raise ValueError(f"the fake SQL server knows run_query only, not {name}")
        self.statements.append(arguments["sql"])
        cur = self.db.execute(re.sub(r"::(date|timestamp)\b", "", arguments["sql"]))
        cols = [d[0] for d in cur.description]
        limit = int(arguments.get("max_rows", 200))
        rows: list[list[Any]] = []
        size, cut = 0, None
        for row in cur.fetchmany(limit + 1):
            if len(rows) == limit:
                cut = "max_rows"
                break
            size += len(json.dumps(row))
            if size > self.max_bytes:
                cut = "max_bytes"
                break
            rows.append([bool(v) if c in self.booleans and v is not None else v for c, v in zip(cols, row, strict=True)])
        return {"columns": [{"name": c, "type": "text"} for c in cols], "rows": rows, "row_count": len(rows), "truncated": cut is not None,
                **({"truncated_by": cut} if cut else {})}
