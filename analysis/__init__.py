"""Analysis stack for FAIRFluids (v3.2) documents.

Fit thermophysical property models (Arrhenius, extended Arrhenius, VFT, density
polynomials, …) to measured data and write the results back into a document as
first-class :class:`~core.lib.FittedModel` objects.

Layers (all but the two schema seams are format-neutral)::

    models/      one sympy SymbolicModel per property = single source of truth
    fit/         least-squares backend (+ derived-quantity error propagation)
    regression/  model-agnostic engine: group -> fit -> ParameterStack
    extract.py   schema seam IN:  document -> tidy analysis DataFrame
    result.py    schema seam OUT: ParameterStack -> DataSet.fittedModel
    fluids.py    declarative fluid-system row selectors

Typical use::

    from ingest.thermoml import from_thermoml
    from analysis import fit_documents

    doc   = from_thermoml("paper.xml")
    stack = fit_documents("vft", doc, property_type="viscosity")
    stack.to_document(doc)            # attach FittedModels to doc.dataset[0]

The Bayesian (NumPyro/NUTS) stack is phase 2 and requires the ``[bayesian]``
extra (JAX + NumPyro); it is not imported here.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Make ``core.lib`` importable regardless of the caller's working directory.
_FF2_ROOT = Path(__file__).resolve().parents[1]
if str(_FF2_ROOT) not in sys.path:
    sys.path.insert(0, str(_FF2_ROOT))

import importlib  # noqa: E402
from types import ModuleType  # noqa: E402
from typing import Any  # noqa: E402

from . import fluids  # noqa: E402
from . import composition  # noqa: E402
from . import regime  # noqa: E402
from .extract import extract_property_dataframe  # noqa: E402
from .fit_resolved import feature_binding, fit_resolved  # noqa: E402
from .resolve import ResolvedDataset, SeriesView, resolve  # noqa: E402
from .regression import (  # noqa: E402
    FitResult,
    FittedParameter,
    GroupKey,
    ParameterStack,
    WritebackReport,
    clear_fitted_models,
    fit_documents,
    fit_model,
    get_spec,
    list_models,
)


def get_bayesian() -> ModuleType:
    """Return the :mod:`analysis.bayesian` module (NumPyro/JAX/ArviZ backend).

    Importing the base ``analysis`` package never pulls in NumPyro; the Bayesian
    stack is loaded only on demand through this accessor (or an explicit
    ``import analysis.bayesian``).
    """
    try:
        return importlib.import_module("analysis.bayesian")
    except ImportError as exc:
        raise ImportError(
            "analysis.bayesian requires numpyro, jax and arviz. "
            "Install with: pip install 'jax[cpu]' numpyro arviz"
        ) from exc


def __getattr__(name: str) -> Any:
    if name == "bayesian":
        return get_bayesian()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "extract_property_dataframe",
    "fit_model",
    "fit_documents",
    "ParameterStack",
    "WritebackReport",
    "clear_fitted_models",
    "FitResult",
    "FittedParameter",
    "GroupKey",
    "list_models",
    "get_spec",
    "fluids",
    "regime",
    "composition",
    "resolve",
    "fit_resolved",
    "feature_binding",
    "ResolvedDataset",
    "SeriesView",
    "get_bayesian",
]
