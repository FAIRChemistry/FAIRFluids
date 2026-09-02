"""Fitting backends for :class:`~fairfluids.analysis.models.SymbolicModel`.

A model declares the mathematics once (in :mod:`fairfluids.analysis.models`);
this package fits it. Two backends share the same compiled mean function:

- :func:`fit_least_squares` — SciPy ``curve_fit`` (the light path; needs only
  numpy + SciPy).
- :func:`fit_mcmc` — NumPyro NUTS (the ``[bayesian]`` extra; JAX/NumPyro are
  imported lazily so importing this package never requires them).

The :func:`fit_group` / :func:`fit_dataset` adapters bridge prepared data
containers (``BayesianGroup`` / ``BayesianDataset``-like) to either backend.
"""

from __future__ import annotations

from .adapters import DatasetFit, fit_dataset, fit_group
from .derived import evaluate_derived, scalar_derived_names
from .least_squares import SymbolicFit
from .least_squares import fit as fit_least_squares


# The MCMC backend (NumPyro/JAX) is phase-2 and imported lazily so this
# package never requires the [bayesian] extra just to do least squares.
def __getattr__(name):
    if name in ('fit_mcmc', 'build_numpyro_model'):
        try:
            from . import mcmc
        except ImportError as exc:
            raise ImportError(
                f'analysis.fit.{name} is part of the phase-2 Bayesian backend '
                '(NumPyro/JAX), which is not yet ported. Install numpyro + jax '
                'and add analysis/fit/mcmc.py to enable it.'
            ) from exc
        return getattr(mcmc, name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')

__all__ = [
    # backends
    "fit_least_squares",
    "SymbolicFit",
    "fit_mcmc",
    "build_numpyro_model",
    # convenience adapters (group / dataset)
    "fit_group",
    "fit_dataset",
    "DatasetFit",
    # derived-quantity propagation
    "evaluate_derived",
    "scalar_derived_names",
]
