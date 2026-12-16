"""halvaro-pharma: read-only client and loaders for the Halvaro Pharma estate (HalSupply API): supply, stock, cases and batches, as frames with provenance.

Import from the package: `from halvaro.pharma import check_key`. The export list `__all__` is the contract (standard 3.1). Importing the package does no I/O and reads no credential, file or
environment; the caller makes the client and chooses the token provider (ADR 0026). Every function is registered in the halvaro.core registry (code-index.yaml).
"""
from __future__ import annotations

from . import cockpit, load
from ._version import __version__
from .client import APP, PharmaApi
from .keys import ENTITIES, Entity, check_as_of, check_key
from .results import Answer, Page, Provenance

__all__ = ["__version__", "check_key", "check_as_of", "ENTITIES", "Entity", "Provenance", "Answer", "Page", "PharmaApi", "APP", "load", "cockpit"]
