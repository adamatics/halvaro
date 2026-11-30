"""A frame that holds text, a null of the wrong kind or a key of another type must give a FrameError of the library, never a raw TypeError, ValueError or KeyError of pandas (#689).

The stage guard (`halvaro.finance._guard.staged`) translates the data errors of pandas, numpy and python into a FrameError that names the function; a wrong call (an unknown argument) stays the
TypeError of python. The sweep takes the frames of the docstring example of every function and changes them one column at a time: text in a number column, a column of nulls as object (what a
frame from JSON has), a column left out, a repeated row, an empty frame. Whatever the function answers, an error must be one of halvaro.core.errors."""
import doctest
import textwrap

import numpy as np
import pandas as pd
import pytest
from halvaro.core import Context, FrameError, HalvaroError, StageRefusal

import halvaro.finance as fin

CTX = Context(stage="month12", role="analyst")


def captured_examples() -> dict[str, tuple[tuple, dict]]:
    """The arguments of the first call of each function in its docstring example (the example runs with the function replaced by a recorder)."""
    found: dict[str, tuple[tuple, dict]] = {}
    for name in sorted(fin.__all__):
        original = getattr(fin, name)
        text = (original.__doc__ or "")
        if "Example:" not in text:
            continue
        examples = doctest.DocTestParser().get_examples(textwrap.dedent(text[text.index("Example:") + 8:]))

        def recorder(*a, _name=name, _fn=original, **k):
            found.setdefault(_name, (a, k))
            return _fn(*a, **k)
        setattr(fin, name, recorder)
        try:
            ns: dict = {}
            for e in examples:
                if name in found:
                    break
                exec(compile(e.source, f"<example of {name}>", "exec"), ns)  # noqa: S102 (the docstring example of the library, as the doctest of the repository runs it)
        except Exception:  # noqa: BLE001, S110 (an example that fails before its call is the doctest's business, not this sweep's)
            pass
        finally:
            setattr(fin, name, original)
    return found


@pytest.fixture(scope="module")
def examples():
    got = captured_examples()
    assert len(got) >= 60, "the docstring examples of the library give the frames of at least 60 functions"
    return got


def perturbed(frame: pd.DataFrame):
    yield "empty frame", frame.iloc[0:0]
    if len(frame):
        yield "repeated row", pd.concat([frame, frame.iloc[:1]], ignore_index=True)
    for c in frame.columns:
        yield f"column {c} left out", frame.drop(columns=[c])
        col = frame[c]
        if pd.api.types.is_numeric_dtype(col) and not pd.api.types.is_bool_dtype(col):
            yield f"text in {c}", frame.assign(**{c: "n/a"})
            yield f"nulls as object in {c}", frame.assign(**{c: pd.Series([None] * len(frame), dtype=object, index=frame.index)})
        elif col.dtype == object:
            yield f"nulls as object in {c}", frame.assign(**{c: pd.Series([None] * len(frame), dtype=object, index=frame.index)})


def test_no_function_gives_a_raw_exception_for_a_changed_example_frame(examples):
    leaks, tried = [], 0
    for name, (args, kwargs) in sorted(examples.items()):
        fn = getattr(fin, name)
        for i, arg in enumerate(args):
            if not isinstance(arg, pd.DataFrame):
                continue
            for label, frame in perturbed(arg):
                changed = list(args)
                changed[i] = frame
                tried += 1
                try:
                    fn(*changed, **kwargs)
                except HalvaroError:
                    pass
                except Exception as e:  # noqa: BLE001 (every other exception type is the failure)
                    leaks.append(f"{name} argument {i}, {label}: {type(e).__name__}: {str(e)[:80]}")
    assert tried > 1500 and leaks == [], "\n".join(leaks[:25])


def test_the_error_names_the_function_the_original_error_and_what_to_do_and_keeps_the_cause():
    pf = pd.DataFrame({"prj_key": ["P1"], "period": ["2026-03"], "contract_value": [1000.0], "eac": [800.0], "actual_cost": ["n/a"]})
    with pytest.raises(FrameError, match=r"halvaro\.finance\.project_view\.percent_complete cannot read a frame: ValueError: could not convert string to float: 'n/a'.*check the dtypes") as e:
        fin.percent_complete(pf, {}, cap=0.95, context=CTX)
    assert isinstance(e.value.__cause__, ValueError)


def test_a_wrong_call_stays_the_type_error_of_python_and_the_refusals_of_the_library_are_not_rewrapped():
    pf = pd.DataFrame({"prj_key": ["P1"], "period": ["2026-03"], "actual_cost": [1.0], "eac": [2.0]})
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        fin.percent_complete(pf, {}, cap=0.95, nonsense=1, context=CTX)  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="missing"):
        fin.percent_complete(pf, context=CTX)  # type: ignore[call-arg]
    with pytest.raises(StageRefusal):
        fin.percent_complete(pf, {}, cap=0.95, context=Context(stage="day1", role="analyst"))
    with pytest.raises(FrameError, match="cap must be a number"):
        fin.percent_complete(pf, {}, cap=7, context=CTX)


def test_a_good_frame_is_untouched_by_the_guard():
    pf = pd.DataFrame({"prj_key": ["P1"], "period": ["2026-03"], "actual_cost": [400.0], "eac": [800.0]})
    assert fin.percent_complete(pf, {}, cap=0.95, context=CTX).tolist() == [50.0]
    assert np.isnan(fin.percent_complete(pf.assign(actual_cost=np.nan), {}, cap=0.95, context=CTX).iloc[0]), "a null cost is still NaN (a documented gap, see the notes), not an error"


SCALARS = [None, "x", "", -1, 0, 1e9, float("nan"), float("inf"), [], {}, 3.5, True, (1, 2), pd.Timestamp("2026-01-01"), "2026-13-45"]


def test_no_function_gives_a_raw_exception_for_an_argument_that_is_not_a_frame_and_is_wrong(examples):
    """The other arguments of the example (a date, a key, a cap, a tolerance, a mapping) are replaced one at a time by values that are wrong in type or range."""
    leaks, tried = [], 0
    for name, (args, kwargs) in sorted(examples.items()):
        fn = getattr(fin, name)
        slots = [(i, None) for i, a in enumerate(args) if not isinstance(a, pd.DataFrame)] + [(None, k) for k, v in kwargs.items() if not isinstance(v, pd.DataFrame)]
        for i, key in slots:
            for value in SCALARS:
                a, k = list(args), dict(kwargs)
                if key is None:
                    a[i] = value
                else:
                    k[key] = value
                tried += 1
                try:
                    fn(*a, **k)
                except HalvaroError:
                    pass
                except Exception as e:  # noqa: BLE001 (every other exception type is the failure)
                    leaks.append(f"{name} {'argument ' + str(i) if key is None else key}={value!r}: {type(e).__name__}: {str(e)[:70]}")
    assert tried > 1000 and leaks == [], "\n".join(leaks[:25])


def _parts(result):
    """The comparable parts of a result: an envelope has a value, a named tuple has several frames, a frame or a series is itself."""
    if hasattr(result, "value") and not isinstance(result, pd.DataFrame):
        return _parts(result.value)
    if isinstance(result, tuple) and hasattr(result, "_fields"):
        return [p for item in result for p in _parts(item)]
    return [result]


def test_no_result_depends_on_the_index_of_a_frame_that_goes_in(examples):
    """A frame that is a filtered or sorted piece of a bigger one has a gappy, descending or text index; the answer must not change (an alignment on the index instead of the position would)."""
    different, tried = [], 0
    for name, (args, kwargs) in sorted(examples.items()):
        fn = getattr(fin, name)
        base = _parts(fn(*args, **kwargs))
        for i, arg in enumerate(args):
            if not isinstance(arg, pd.DataFrame) or len(arg) < 2:
                continue
            for label, index in (("gappy and descending", np.arange(len(arg))[::-1] * 7 + 3), ("text", pd.Index([f"r{j}" for j in range(len(arg))]))):
                moved = arg.copy()
                moved.index = index
                changed = list(args)
                changed[i] = moved
                tried += 1
                for a, b in zip(base, _parts(fn(*changed, **kwargs)), strict=True):
                    same = (a.reset_index(drop=True).equals(b.reset_index(drop=True)) if isinstance(a, (pd.DataFrame, pd.Series)) else a == b)
                    if not same:
                        different.append(f"{name} argument {i}, {label} index")
    assert tried > 60 and different == [], "\n".join(different[:20])
