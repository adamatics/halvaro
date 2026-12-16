"""The docstring examples run (standard 3.7): an example an agent copies always works."""
import doctest
import importlib
import inspect
import pkgutil

import halvaro.pharma as lib


def test_every_docstring_example_runs_and_every_public_function_has_one():
    runner = doctest.DocTestRunner(optionflags=doctest.ELLIPSIS | doctest.NORMALIZE_WHITESPACE)
    seen = set()
    for info in pkgutil.iter_modules(lib.__path__, lib.__name__ + "."):
        module = importlib.import_module(info.name)
        for test in doctest.DocTestFinder(exclude_empty=True).find(module, info.name):
            runner.run(test)
            if test.examples:
                seen.add(test.name.rsplit(".", 1)[-1])
    result = runner.summarize(verbose=False)
    assert result.failed == 0, f"{result.failed} docstring example(s) fail"
    public = {n for n in lib.__all__ if inspect.isfunction(getattr(lib, n))}
    assert public and public <= seen, f"no example in {sorted(public - seen)}"
