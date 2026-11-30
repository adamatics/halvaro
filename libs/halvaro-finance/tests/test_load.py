"""The estate layer of halvaro-finance (ADR 0026, halvaro-generator#696): the generated entity models, the loaders against a fake SQL server (SQLite with the answers
of the estate's SQL servers), a domain function fed by them, and the import boundary (no domain module imports the estate layer). No network."""
from __future__ import annotations

import ast
from pathlib import Path

import pandas as pd
import pytest

from halvaro.core import Context
from halvaro.core.estate import EstateError, check
from halvaro.core.estate.fake import FakeSqlServer
from halvaro.finance import budget_variance, load, model

CTX = Context(stage="month12", role="analyst")
PKG = Path(__file__).resolve().parents[1] / "src" / "halvaro" / "finance"
ESTATE_MODULES = {"load", "model"}


def budget_frames() -> dict[str, pd.DataFrame]:
    b = pd.DataFrame({"le_key": ["LE-01"] * 4, "budget_version": ["BUD-2026", "BUD-2026", "BUD-2026", "BUD-2025"], "cc_key": ["CC-0001"] * 3 + ["CC-0001"],
                      "gl_key": ["GL-6000", "GL-6100", "GL-6000", "GL-6000"], "period": ["2026-03", "2026-03", "2026-04", "2026-03"],
                      "amount": [100.0, 50.0, 70.0, 90.0], "currency": ["DKK"] * 4, "amount_dkk": [100.0, 50.0, 70.0, 90.0]})
    a = pd.DataFrame({"le_key": ["LE-01"] * 3, "cc_key": ["CC-0001", "CC-0001", "CC-0002"], "gl_key": ["GL-6000", "GL-6200", "GL-6000"], "period": ["2026-03"] * 3,
                      "amount": [130.0, 20.0, 999.0], "currency": ["DKK"] * 3, "amount_dkk": [130.0, 20.0, 999.0]})
    return {"finance.budget_line": b, "finance.cost_centre_actual": a}


def test_the_models_cover_the_contract_and_name_their_keys():
    assert len(model.TABLES) == 37
    for name, spec in model.TABLES.items():
        assert name == spec.name and spec.source == "finance"
        assert len(set(spec.names)) == len(spec.names), name
    assert model.TABLES["finance.trial_balance"].key == ["le_key", "period", "gl_key"]
    assert model.TABLES["finance.budget_line"].column("amount").logical == "number"


def test_budget_inputs_feed_budget_variance():
    server = FakeSqlServer(budget_frames())
    budget_line, actual = load.budget_inputs(server, "CC-0001", "2026-03")
    assert sorted(budget_line["budget_version"]) == ["BUD-2025", "BUD-2026", "BUD-2026"] and len(actual) == 2
    check(budget_line, model.TABLES["finance.budget_line"])
    bud = budget_line[budget_line["budget_version"] == "BUD-2026"]
    out = budget_variance(bud, actual, version=load.approved_budget_version(bud), context=CTX)
    assert out[["gl_key", "budget", "actual", "variance"]].values.tolist() == [["GL-6000", 100.0, 130.0, 30.0], ["GL-6100", 50.0, 0.0, -50.0], ["GL-6200", 0.0, 20.0, 20.0]]
    assert all("\"cc_key\" = 'CC-0001'" in s and "\"period\" = '2026-03'" in s for s in server.statements)


def test_an_ambiguous_budget_version_is_named():
    budget_line, _ = load.budget_inputs(FakeSqlServer(budget_frames()), "CC-0001", "2026-03")
    with pytest.raises(EstateError, match="2 versions"):
        load.approved_budget_version(budget_line)


def test_statement_inputs_read_the_twelve_months_of_one_company_in_pages():
    rows = [{"le_key": le, "period": f"2025-{m:02d}", "gl_key": f"GL-{g}", "opening_balance": 0.0, "debit": 1.0, "credit": 1.0, "closing_balance": 0.0,
             "currency": "DKK", "closing_balance_dkk": 0.0} for le in ("LE-01", "LE-02") for m in range(1, 13) for g in range(1000, 1100)]
    rows += [{**rows[0], "period": "2024-12"}]
    gl = pd.DataFrame({c.name: [None] for c in model.TABLES["finance.gl_account"].columns}).assign(gl_key=["GL-1000"], posting_allowed=[True])
    smap = pd.DataFrame({c.name: ["x"] for c in model.TABLES["finance.statutory_map_line"].columns}).assign(line_order=[1])
    server = FakeSqlServer({"finance.trial_balance": pd.DataFrame(rows), "finance.gl_account": gl, "finance.statutory_map_line": smap}, booleans={"posting_allowed"})
    tb, gl_out, smap_out = load.statement_inputs(server, "LE-01", 2025)
    assert len(tb) == 1200 and set(tb["le_key"]) == {"LE-01"} and tb["period"].min() == "2025-01"
    assert sum("trial_balance" in s for s in server.statements) == 2, "1200 rows: two pages of at most 1000"
    assert len(gl_out) == 1 and len(smap_out) == 1


def test_the_domain_modules_never_import_the_estate_layer():
    for path in sorted(PKG.glob("*.py")):
        if path.stem in ESTATE_MODULES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            bad = [n for n in names if n and (n.split(".")[-1] in ESTATE_MODULES | {"estate"} or "estate" in n.split("."))]
            assert not bad, f"{path.name} imports {bad}: domain modules stay pure (ADR 0026)"
