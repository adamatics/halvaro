"""Typed results of halvaro-pharma (standard 3.1): one frozen model per result, every field with a description and a unit. The pattern of halvaro-hr (holiday_results.py)
and halvaro-finance: `Model.columns()` lists the fields, a container of rows is read like a tuple and `to_frame()` gives the DataFrame. Importing this module does no I/O."""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

# The units a field may carry (never a free text unit).
UNITS = ("key", "date", "count", "flag", "text", "version", "list")


def _field(description: str, unit: str) -> Any:
    """A dataclass field that carries its description and unit as metadata."""
    if unit not in UNITS:
        raise ValueError(f"unit {unit!r} is not one of {UNITS}")
    return dataclasses.field(metadata={"description": description, "unit": unit})


@dataclasses.dataclass(frozen=True)
class ColumnSpec:
    """One field of a result: its name, type as text, description and unit."""

    name: str
    type: str
    description: str
    unit: str


@dataclasses.dataclass(frozen=True)
class _Result:
    """Base of the result models."""

    @classmethod
    def columns(cls) -> tuple[ColumnSpec, ...]:
        """The fields of the model in order, each with type, description and unit."""
        return tuple(ColumnSpec(f.name, str(f.type), f.metadata["description"], f.metadata["unit"]) for f in dataclasses.fields(cls))

    def to_dict(self) -> dict[str, Any]:
        """The fields as a dict in field order."""
        return {f.name: getattr(self, f.name) for f in dataclasses.fields(self)}


@dataclasses.dataclass(frozen=True)
class Provenance(_Result):
    """What the API says about the origin of an answer (the `provenance` object of every operation)."""

    source_tables: tuple[str, ...] = _field("Tables the answer was computed from.", "list")
    as_of: str | None = _field("The day the answer is as of, YYYY-MM-DD; None for a table list without as_of.", "date")
    data_date: str | None = _field("Last day of the data of the release, YYYY-MM-DD.", "date")
    data_contract: str | None = _field("Data contract and version, for example urn:halvaro:contract:pharma-core 0.1.0-proposed.", "version")
    facts_version: str | None = _field("Version of the facts the operation read.", "version")
    procedure_rule_id: str | None = _field("The procedure rule the answer applies (PH.PRC.001 and so on); None when no rule applies.", "key")
    procedure_rule_ids: tuple[str, ...] = _field("Every procedure rule of the facts the operation read.", "list")


@dataclasses.dataclass(frozen=True)
class Answer:
    """One answer of the pharma API as the client got it: the body as the API sent it, with the call that asked for it. Not a frame: the loaders and the view helpers cut frames from it."""

    operation: str
    path: str
    params: Mapping[str, Any]
    body: Mapping[str, Any]
    data_date: str | None

    @property
    def as_of(self) -> str | None:
        """The day the answer is as of (YYYY-MM-DD), None for a table list without as_of."""
        value = self.body.get("as_of")
        return str(value) if value else None

    @property
    def provenance(self) -> Provenance | None:
        """The provenance of the answer, None when the API sent none (a table call without as_of)."""
        return _provenance_of(self.body.get("provenance"))

    @property
    def rule_id(self) -> str | None:
        """The procedure rule the answer applies, None when no rule applies or the answer has no provenance."""
        prov = self.provenance
        return prov.procedure_rule_id if prov else None


@dataclasses.dataclass(frozen=True)
class Page:
    """One page of a table list: its records, the cursor of the next page (None on the last) and the answer it came from."""

    items: tuple[Mapping[str, Any], ...]
    next_cursor: str | None
    answer: Answer


def _provenance_of(raw: Any) -> Provenance | None:
    """The `provenance` object of an answer as a model, or None when there is none."""
    if not isinstance(raw, Mapping):
        return None
    contract = raw.get("data_contract")
    text = f"{contract.get('id')} {contract.get('version')}" if isinstance(contract, Mapping) else (str(contract) if contract else None)
    return Provenance(tuple(raw.get("source_tables") or ()), raw.get("as_of"), raw.get("data_date"), text, raw.get("facts_version"), raw.get("procedure_rule_id"),
                      tuple(raw.get("procedure_rule_ids") or ()))


RESULT_MODELS: dict[str, type[_Result]] = {}
RESULT_CONTAINERS: dict[str, type] = {}
