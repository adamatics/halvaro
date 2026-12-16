"""Documentation quality gate (standard 1.5 and 3.1): every public function has the use-this-when line, Args with every parameter, Returns, Raises, a runnable Example and types.
The gate of halvaro-finance (tests/test_slice_docs_quality.py), for every registered function of __all__."""
from __future__ import annotations

import inspect
import re

import halvaro.pharma as lib

SECTION = re.compile(r"^(Args|Returns|Raises|Example):\s*$", re.M)
PUBLIC = [n for n in lib.__all__ if inspect.isfunction(getattr(lib, n))]       # every exported function, registered or not: the gate reports the ones that are not


def doc_problems(name: str, fn) -> list[str]:
    """Everything that is missing in the documentation of one function; an empty list means it passes."""
    doc = inspect.getdoc(fn) or ""
    if not doc:
        return [f"{name}: no docstring"]
    out = []
    first = doc.splitlines()[0]
    if not (first.startswith("Use this when") and first.endswith(".")):
        out.append(f"{name}: the first line must be one sentence that starts with 'Use this when'")
    found = SECTION.findall(doc)
    out += [f"{name}: no {s} section" for s in ("Args", "Returns", "Raises", "Example") if s not in found]
    if "Example" in found and ">>>" not in doc:
        out.append(f"{name}: the Example has no >>> line, so it cannot run")
    sig = inspect.signature(fn)
    if "Args" in found:
        block = re.split(r"^(?:Returns|Raises|Example):\s*$", doc.split("Args:", 1)[1], flags=re.M)[0]
        out += [f"{name}: parameter {p} is not described in Args" for p in sig.parameters if not re.search(rf"^\s+{p}:", block, re.M)]
    out += [f"{name}: parameter {p.name} has no type" for p in sig.parameters.values() if p.annotation is p.empty]
    if sig.return_annotation is sig.empty:
        out.append(f"{name}: no return type")
    meta = getattr(fn, "__halvaro__", None)
    if meta is None:
        out.append(f"{name}: not registered with @function of halvaro.core.registry")
    elif meta.summary != first:
        out.append(f"{name}: the registry summary is not the first docstring line")
    return out


def test_every_public_function_passes_the_documentation_gate():
    assert PUBLIC, "no registered public function"
    problems = [p for n in PUBLIC for p in doc_problems(n, getattr(lib, n))]
    assert not problems, "\n".join(problems)


# The estate layer (ADR 0026) and the view helpers are not domain functions: they are used through their module (`load.items(api)`, `cockpit.signals(answer)`), not through __all__.
ESTATE_LAYER = ("client", "load", "cockpit")


def test_the_export_list_is_the_contract_every_public_function_of_the_package_is_exported():
    import importlib
    import pkgutil
    hidden = []
    for info in pkgutil.iter_modules(lib.__path__, lib.__name__ + "."):
        if info.name.rsplit(".", 1)[1] in ESTATE_LAYER:
            continue
        module = importlib.import_module(info.name)
        for name, obj in vars(module).items():
            if inspect.isfunction(obj) and obj.__module__ == module.__name__ and not name.startswith("_") and name not in lib.__all__:
                hidden.append(f"{info.name}.{name}")
    assert hidden == [], f"public functions that are not in __all__ (export them or make them private with a leading _): {hidden}"


def test_the_gate_finds_what_is_missing():
    def no_doc(x):
        return x

    def bad(x: int) -> int:
        """Computes something.

        Args:
            y: not the parameter.
        """
        return x
    assert doc_problems("f", no_doc) == ["f: no docstring"]
    text = " ".join(doc_problems("g", bad))
    assert "Use this when" in text and "no Returns" in text and "no Example" in text and "parameter x is not described" in text and "not registered" in text
