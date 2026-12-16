"""The generated files equal a fresh build: the skill (shipped in the wheel) and the code index. A change of a docstring without a rebuild fails here."""
from __future__ import annotations

import fnmatch
import importlib.util
import re
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

LIB = Path(__file__).resolve().parents[1]


def _tool(name: str):
    spec = importlib.util.spec_from_file_location(f"lib_{name}", LIB / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_skill_equals_a_fresh_build_and_has_the_open_format_header():
    tool = _tool("build_skill")
    fresh = tool.render()
    for rel, text in fresh.items():
        assert (tool.SKILL / rel).read_text(encoding="utf-8") == text, f"{rel} differs from the docstrings: run tools/build_skill.py"
    assert {str(p.relative_to(tool.SKILL)) for p in tool.SKILL.rglob("*.md")} == set(fresh), "a page that is not generated"
    m = re.match(r"---\nname: (?P<name>[a-z0-9-]+)\ndescription: (?P<d>.+)\n---\n", fresh["SKILL.md"])
    assert m and m["name"] == tool.SKILL.name and 20 < len(m["d"]) <= 1024 and "Use when" in m["d"]
    assert not re.search(r"\b(H\d+b?|E\d{1,2})\b", "\n".join(fresh.values())), "a case id in the skill (ids stay in tags.yaml)"


def test_every_skill_file_ships_in_the_wheel():
    tool = _tool("build_skill")
    pyproject = tomllib.loads((LIB / "pyproject.toml").read_text(encoding="utf-8"))
    package, patterns = next(iter(pyproject["tool"]["setuptools"]["package-data"].items()))
    base = LIB / "src" / Path(*package.split("."))
    for p in tool.SKILL.rglob("*.md"):
        assert any(fnmatch.fnmatch(p.relative_to(base).as_posix(), pat) for pat in patterns), p
    assert "py.typed" in patterns


def test_the_code_index_equals_the_registry():
    assert _tool("build_index").main(["--check"]) == 0, "run tools/build_index.py"
