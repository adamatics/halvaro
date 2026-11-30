"""Errors of halvaro-core. Every message says what, where, and what to do."""
from __future__ import annotations

from typing import Any, Iterable


class HalvaroError(Exception):
    """Base class of all errors raised by the halvaro libraries."""


class StageRefusal(HalvaroError):
    """A function needs sources the caller's stage cannot see."""

    def __init__(self, missing_sources: Iterable[str], stage_needed: str, stage_held: str, function: str | None = None) -> None:
        self.missing_sources = tuple(sorted(missing_sources))
        self.stage_needed, self.stage_held, self.function = stage_needed, stage_held, function
        where = f" ({function})" if function else ""
        super().__init__(f"Sources {', '.join(self.missing_sources)} appear at stage {stage_needed}; the session holds stage {stage_held}{where}. "
                         f"Ask for a session at stage {stage_needed} or use only the sources of stage {stage_held}.")


class RestrictedColumnRefusal(HalvaroError):
    """A restricted column was asked for by a role that may not read it, or a role that may read it was given a frame without it (`absent=True`: an API never returns it)."""

    def __init__(self, column: str, role: str, stage: str, absent: bool = False) -> None:
        self.column, self.role, self.stage, self.absent = column, role, stage, absent
        if absent:
            super().__init__(f"Column {column} is not in the frame. Role {role} at stage {stage} may read it, but the API views leave restricted columns out. "
                             f"Load the table with a database login that may read it, or use an aggregate above the minimum group size.")
        else:
            super().__init__(f"Column {column} is restricted; role {role} at stage {stage} may not read it. Use an aggregate above the minimum group size or a role with restricted access.")


class AmbiguousKey(HalvaroError):
    """One key matched more than one candidate."""

    def __init__(self, key: Any, candidates: Iterable[Any]) -> None:
        self.key, self.candidates = key, tuple(candidates)
        super().__init__(f"Key {key} matches {len(self.candidates)} candidates: {', '.join(map(str, self.candidates[:5]))}. Pass a date or a more specific key.")


class UnmatchedKeys(HalvaroError):
    """Keys on one side of a join have no partner (strict mode only)."""

    def __init__(self, side: str, keys: Iterable[Any]) -> None:
        self.side, self.keys = side, tuple(keys)
        super().__init__(f"{len(self.keys)} keys on the {side} side have no partner, for example {', '.join(map(str, self.keys[:5]))}. Check the report, or join without strict.")


class KeyFormatError(HalvaroError):
    """A text is not a valid typed key or natural label."""


class FrameError(HalvaroError):
    """A frame lacks a table, column or shape the function needs."""


class FrameMissing(HalvaroError):
    """A visible source has no frame; this is a programming error of the caller."""


class ReleaseMismatch(HalvaroError):
    """Frames come from different data releases."""


class SumGuardError(HalvaroError):
    """A sum would mix currencies or units."""


class UnknownRegion(HalvaroError):
    """A site, country or region code the calendar does not know."""


class PeriodError(HalvaroError):
    """A period or an effective dated frame is malformed."""


class FactNotFound(HalvaroError, KeyError):
    """A fact id or config path does not exist in the snapshot."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


class ProfileError(HalvaroError):
    """A database or session profile the guard cannot map to a stage and role."""


class AggregateRefusal(HalvaroError):
    """A frame ties a restricted measure to individual people, or a group is below the minimum size."""


class BasisError(HalvaroError):
    """A currency conversion basis that is missing, unknown or not available in this version."""


class ApiError(HalvaroError):
    """An API answered with something the loader cannot turn into a frame. The attributes hold the facts: `status` (0 when there was no usable answer), `code` (the problem code of the API or a code of the loader), `path` and `value` (the value received)."""

    def __init__(self, message: str, *, status: int = 0, code: str = "", path: str = "", value: Any = None) -> None:
        self.status, self.code, self.path, self.value = status, code, path, value
        super().__init__(message)


class ApiNotFound(ApiError):
    """404: the key or the path is not known to the API (an unknown entity, or a key that does not exist in the release)."""


class ApiBadRequest(ApiError):
    """400 or 422: the API refused a value of the call (a date, a key, a limit, a cursor, a filter)."""


class ApiRefused(ApiError):
    """401 or 403: the API did not accept the caller (no token, an expired token, or a token without access to the source)."""


class ApiUnavailable(ApiError):
    """The API did not answer in a usable way after the allowed attempts (429, 5xx, a connection that failed)."""


class ApiTruncated(ApiError):
    """The answer is cut off or does not follow the page contract (no items, a cursor that does not advance, a short page with a cursor, too many pages)."""
