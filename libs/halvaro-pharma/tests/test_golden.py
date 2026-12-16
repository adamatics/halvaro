"""Golden cases (standard 3.2): tests/golden/<module>/*.yaml, written by the domain expert. Each case names the function, its arguments, the input rows and either the expected
rows or the error it must raise. The runner is the one of halvaro-hr and halvaro-finance, cut to what this library needs, and a case may have no input frame (arguments only) and a scalar expect_value."""
from __future__ import annotations

import inspect
from pathlib import Path

import pandas as pd
import pytest
import yaml

import halvaro.pharma as lib

GOLDEN = Path(__file__).resolve().parent / "golden"
CASES = sorted(GOLDEN.rglob("*.yaml"))


def test_there_are_golden_cases_for_every_public_function():
    named = {yaml.safe_load(p.read_text(encoding="utf-8"))["function"] for p in CASES}
    public = {n for n in lib.__all__ if inspect.isfunction(getattr(lib, n))}
    assert public <= named, f"no golden case for {sorted(public - named)}"


@pytest.mark.parametrize("path", CASES, ids=[p.stem for p in CASES])
def test_golden_case(path):
    case = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert case["id"] == path.stem and case.get("rule"), "a case has an id equal to its file name and states its rule"
    fn = getattr(lib, case["function"])
    call = (lambda: fn(pd.DataFrame(case["input"]), **case["args"])) if "input" in case else (lambda: fn(**case["args"]))      # a case without input calls the function with its arguments only
    if "raises" in case:
        with pytest.raises(Exception) as e:
            call()
        assert type(e.value).__name__ == case["raises"]["error"]
        assert all(w in str(e.value) for w in case["raises"].get("contains", []))
        return
    got = call()
    if "expect_value" in case:      # a scalar result, written as text (a date as YYYY-MM-DD)
        assert str(got) == str(case["expect_value"])
        return
    assert [r.to_dict() for r in got] == case["expect"]
