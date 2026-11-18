"""FAIRFluids — a FAIR data model for thermophysical property data of fluids.

The schema itself (:class:`~fairfluids.core.lib.FAIRFluidsDocument`) is generated
from ``specifications/model3.3.md`` by md-models. Around it sit the ingest
adapters, the semantic validator, the tidy-table/plotting layer, and the
analysis stack.

Convenience imports for the most common entry points::

    from fairfluids import FAIRFluidsDocument, validate, to_dataframe, DocumentStore

    doc = fairfluids.ingest.thermoml.from_thermoml("paper.xml")
    report = validate(doc)
    df = to_dataframe(doc)
    store = DocumentStore.from_folder("examples")

Subpackages with optional dependencies (``analysis``, ``semantics``) are
imported lazily, so ``import fairfluids`` never pulls in SciPy or rdflib.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from .core.lib import FAIRFluidsDocument
from .store import DocumentStore
from .validation import Config, Issue, Report, Severity, validate
from .viz import summary, to_dataframe, uncertainty_budget

__version__ = "3.3.1"

#: Subpackages resolved on first attribute access (see :pep:`562`).
_LAZY = (
    "analysis",
    "core",
    "enrichment",
    "export",
    "ingest",
    "semantics",
    "store",
    "validation",
    "viz",
)

if TYPE_CHECKING:  # pragma: no cover - import-time typing only
    from . import analysis, core, enrichment, export, ingest, semantics, store, validation, viz

__all__ = [
    "FAIRFluidsDocument",
    "validate",
    "to_dataframe",
    "uncertainty_budget",
    "DocumentStore",
    "summary",
    "Report",
    "Issue",
    "Severity",
    "Config",
    "__version__",
    *_LAZY,
]


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        module = importlib.import_module(f".{name}", __name__)
        globals()[name] = module
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
