"""The stage guard every finance function calls first (library-plans/halvaro-finance.md section 5)."""
from __future__ import annotations

import functools
import inspect
from typing import Any, Callable, Sequence, TypeVar

import pandas as pd
from halvaro.core import Context, FrameError, HalvaroError, require_sources
from halvaro.core.registry import function


F = TypeVar("F", bound=Callable[..., Any])
# what pandas, numpy and python raise when a column holds text, a null or a type that does not fit (a frame from JSON or CSV): the caller gets a FrameError that names the function
_DATA_ERRORS = (TypeError, ValueError, KeyError, IndexError, AttributeError, pd.errors.InvalidIndexError)      # AttributeError: a value that is no Series or frame where one is meant (a tuple, a list)


def _with_context(sig: inspect.Signature) -> inspect.Signature:
    kw = inspect.Parameter("context", inspect.Parameter.KEYWORD_ONLY, annotation=Context)
    params = [p for p in sig.parameters.values() if p.kind is not inspect.Parameter.VAR_KEYWORD]
    tail = [p for p in sig.parameters.values() if p.kind is inspect.Parameter.VAR_KEYWORD]
    return sig.replace(parameters=[*params, kw, *tail])


def staged(*, sources: Sequence[str], **meta: Any) -> Callable[[F], F]:
    """Register a function with the core registry and refuse it above the stage of its `context` before it runs.

    The wrapped function takes `context` (a halvaro.core.Context) as a required keyword argument; the function itself does not see it.
    A source above the context stage raises StageRefusal naming the source and the stage where it appears. Unknown meta goes to `registry.function`.
    """
    if isinstance(sources, str) or not sources or not all(isinstance(s, str) and s for s in sources):
        raise TypeError("staged(sources=...) needs a non-empty tuple of source names such as 'finance.journal_line.amount'; a function without sources needs no guard")
    sources = tuple(sources)
    names = sorted({s.split(".")[0] for s in sources})

    def deco(fn: Any) -> Any:
        code = fn.__code__
        own = tuple(code.co_varnames[:code.co_argcount + code.co_kwonlyargcount])
        if hasattr(fn, "__halvaro__"):
            raise TypeError(f"{fn.__name__} is already registered ({fn.__halvaro__.id}); apply staged() once")
        if "context" in own:
            raise TypeError(f"{fn.__name__} has a parameter called context; staged() adds it as a required keyword argument, rename yours")
        function(sources=sources, **{"parameters": own + ("context",), **meta})(fn)
        fid = fn.__halvaro__.id
        bound = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(*args: Any, context: Any, **kwargs: Any) -> Any:
            if not isinstance(context, Context):
                raise FrameError(f"{fid} needs context= a halvaro.core.Context (stage and role of the session), not {type(context).__name__}")
            require_sources(context, names, function=fid)
            bound.bind(*args, **kwargs)      # a wrong call (a missing or unknown argument) stays the TypeError of python
            try:
                return fn(*args, **kwargs)
            except HalvaroError:
                raise
            except _DATA_ERRORS as e:
                raise FrameError(f"{fid} cannot read a frame: {type(e).__name__}: {str(e)[:200]}. A column probably holds text, a null or a type that does not fit (numbers must be numbers, "
                                 "the key columns of two frames must hold the same type); load the source columns without renaming them and check the dtypes") from e

        wrapper.__signature__ = _with_context(inspect.signature(fn))  # type: ignore[attr-defined]  # functools.wraps result has no __signature__ in typeshed
        return wrapper

    return deco
