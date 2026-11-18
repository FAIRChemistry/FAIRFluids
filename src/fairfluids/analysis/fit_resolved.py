"""Fit symbolic models directly on resolved series, binding features by quantity.

This is the StateSpace-native counterpart to :func:`analysis.fit_documents`: it
consumes a :class:`~analysis.resolve.ResolvedDataset` (already filtered/partitioned
by :mod:`analysis.regime`) and binds each model **feature** to a state-space
**dimension by its physical quantity** — not by a hard-coded column name. Because
the binding is by quantity, multi-feature models (``η(T, x)``, ``ρ(T, p)`` …) fall
out naturally.

A model declares what each feature *is* via ``metadata``:

* ``feature_quantity = {"T": "temperature", "x": "mole_fraction[water]"}`` — maps
  a feature to a QuantityKind (or a full ``quantity[compound]`` column key), or
* ``feature_aliases = {"T": "temperature"}`` (the built-in convention) is used as
  a fallback — the alias already equals the quantity value.

Two granularities:

* ``per="series"`` (default) — one fit per Series (one sample lineage / fixed
  composition). Ideal after the ingest splits composition into separate series:
  a clean ``η(T)`` fit per composition.
* ``per="pooled"`` — one fit over *all* datapoints of the resolved set, so a
  composition-dependent model sees ``x`` varying across series.

Results reuse the existing :class:`~analysis.regression.result.ParameterStack`,
so ``.to_dataframe()`` and ``.to_document()`` (writeback to ``FittedModel``) work
unchanged.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Union

import pandas as pd

from .bindings import bindings_for
from .fit.least_squares import fit as _ls_fit
from .models.model import SymbolicModel
from .models.registry import get_model as _get_symbolic_model
from .regression.bridge import build_spec
from .regression.result import FitResult, FittedParameter, GroupKey, ParameterStack
from .resolve import Axis, ResolvedDataset

ModelLike = Union[str, SymbolicModel]
_FRACTIONS = frozenset({"mole_fraction", "mass_fraction", "volume_fraction"})


def _as_model(model: ModelLike) -> SymbolicModel:
    return _get_symbolic_model(model) if isinstance(model, str) else model


def _declared_targets(model: SymbolicModel) -> dict[str, str]:
    """Per feature, the quantity (or full column key) it binds to."""
    meta = model.metadata if isinstance(model.metadata, Mapping) else {}
    fq = dict(meta.get("feature_quantity", {}) or {})
    aliases = dict(meta.get("feature_aliases", {}) or {})
    return {f: fq.get(f) or aliases.get(f) or f for f in model.features}


def feature_binding(
    model: SymbolicModel, axes: Mapping[str, Axis]
) -> dict[str, Optional[str]]:
    """Map each model feature to a column key of ``axes`` by quantity.

    Returns ``{feature: column_key}``; a value is ``None`` when the feature's
    quantity is absent from the state space (the series/set cannot fit the model).
    """
    targets = _declared_targets(model)
    binding: dict[str, Optional[str]] = {}
    for feat, target in targets.items():
        if target in axes:  # already a full column key (e.g. "mole_fraction[water]")
            binding[feat] = target
            continue
        matches = [key for key, ax in axes.items() if ax.quantity == target]
        binding[feat] = matches[0] if matches else None
    return binding


def output_key(model: SymbolicModel, axes: Mapping[str, Axis]) -> Optional[str]:
    for key, ax in axes.items():
        if ax.role == "output" and ax.quantity == model.property:
            return key
    return None


def _composition(compounds: tuple[str, ...], fixed: Mapping[str, float], axes: Mapping[str, Axis]):
    """(fluid_compounds, mole_fractions) from a series' fixed composition."""
    reported: dict[str, float] = {}
    for key, val in fixed.items():
        ax = axes.get(key)
        if ax and ax.quantity == "mole_fraction" and ax.compound:
            reported[ax.compound] = float(val)
    out = {c: reported.get(c, 0.0) for c in compounds}
    missing = [c for c in compounds if c not in reported]
    if len(missing) == 1:
        out[missing[0]] = max(0.0, 1.0 - sum(reported.values()))
    return tuple(compounds), tuple(out[c] for c in compounds)


def _fit_points(
    model: SymbolicModel,
    spec: Any,
    df: pd.DataFrame,
    axes: Mapping[str, Axis],
    *,
    source_doi: Optional[str],
    compounds: tuple[str, ...],
    fixed: Mapping[str, float],
    min_points: Optional[int],
    series_ids: tuple[str, ...] = (),
) -> Optional[FitResult]:
    """Fit ``model`` to one block of points; returns a FitResult or ``None``."""
    binding = feature_binding(model, axes)
    if any(v is None for v in binding.values()):
        return None
    out_key = output_key(model, axes)
    if out_key is None or out_key not in df.columns:
        return None

    cols = [out_key, *binding.values()]
    sub = df.dropna(subset=[c for c in cols if c in df.columns])
    n = len(sub)
    if n < (min_points if min_points is not None else spec.min_points):
        return None

    features = {f: sub[key].to_numpy(dtype=float) for f, key in binding.items()}
    observation = sub[out_key].to_numpy(dtype=float)
    unc_key = f"{out_key} ±"
    unc = sub[unc_key].to_numpy(dtype=float) if unc_key in sub.columns else None

    fit = _ls_fit(model, features, observation, observation_uncertainty=unc)
    if not fit.success:
        return None

    params = {
        name: FittedParameter(name=name, value=float(v), std=None if s is None else float(s),
                              unit=spec.unit(name))
        for name, (v, s) in {**fit.params, **fit.derived}.items()
    }
    fluid_compounds, mole_fractions = _composition(compounds, fixed, axes)

    # temperature range from the feature bound to 'temperature', if any
    t_min = t_max = None
    for key in binding.values():
        if axes[key].quantity == "temperature":
            tv = sub[key].to_numpy(dtype=float)
            if tv.size:
                t_min, t_max = float(tv.min()), float(tv.max())
            break

    ids = tuple(str(m) for m in sub.get("datapoint_id", pd.Series([], dtype=object)).tolist())
    covariance = None
    covariance_params: tuple[str, ...] = ()
    if fit.covariance is not None:
        covariance = tuple(tuple(float(v) for v in row) for row in fit.covariance)
        covariance_params = tuple(fit.params.keys())  # covariance is in params order
    return FitResult(
        model_name=model.name,
        group_key=GroupKey(
            source_doi=source_doi, fluid_compounds=fluid_compounds, mole_fractions=mole_fractions
        ),
        parameters=params,
        n_points=n,
        r_squared=fit.r_squared,
        t_min=t_min,
        t_max=t_max,
        measurement_ids=ids,
        spec=spec,
        covariance=covariance,
        covariance_params=covariance_params,
        # D12: the axes the symbols were fitted on travel with the result, so
        # the FittedModel writer does not have to guess them back.
        variable_bindings=bindings_for(
            model, feature_columns=binding, axes=axes, output_column=out_key
        ),
        source_series=series_ids,
    )


def _axes_union(resolved: ResolvedDataset) -> dict[str, Axis]:
    axes: dict[str, Axis] = {}
    for s in resolved.series:
        for key, ax in s.axes.items():
            axes.setdefault(key, ax)
    return axes


def fit_resolved(
    model: ModelLike,
    resolved: ResolvedDataset,
    *,
    per: str = "series",
    min_points: Optional[int] = None,
    normalize_composition: bool = True,
) -> ParameterStack:
    """Fit ``model`` on a resolved dataset, binding features to dimensions by quantity.

    Args:
        model: a registered symbolic-model name or a :class:`SymbolicModel`.
        resolved: a :class:`ResolvedDataset` (typically already filtered by regime).
        per: ``"series"`` (one fit per Series, default) or ``"pooled"`` (one fit
            over all datapoints — needed for composition-dependent models).
        min_points: override the model's minimum points per fit.
        normalize_composition: when True (default) ensure ``mole_fraction[...]``
            columns exist (derived from mass fraction / molality via molar masses).
            Idempotent — a no-op if already normalised (or filled at ingest).

    Returns:
        A :class:`ParameterStack` (use ``.to_document(doc)`` to write back).
    """
    if normalize_composition:
        resolved.normalize_composition()
    model = _as_model(model)
    spec = build_spec(model)

    if per == "series":
        results: list[FitResult] = []
        for s in resolved.series:
            r = _fit_points(
                model, spec, s.points, s.axes,
                source_doi=s.source_doi, compounds=s.compounds, fixed=s.fixed,
                min_points=min_points,
                series_ids=(s.series_id,) if s.series_id else (),
            )
            if r is not None:
                results.append(r)
        return ParameterStack(results=results)

    if per == "pooled":
        if not resolved.series:
            return ParameterStack(results=[])
        axes = _axes_union(resolved)
        df = resolved.to_dataframe()
        compounds = tuple(dict.fromkeys(c for s in resolved.series for c in s.compounds))
        source = resolved.series[0].source_doi
        r = _fit_points(
            model, spec, df, axes,
            source_doi=source, compounds=compounds, fixed={},  # composition varies -> no fixed
            min_points=min_points,
            # A pooled fit belongs to every series it consumed, so it names
            # them all rather than inventing a group label for the set.
            series_ids=tuple(
                s.series_id for s in resolved.series if s.series_id
            ),
        )
        return ParameterStack(results=[r] if r is not None else [])

    raise ValueError(f"per must be 'series' or 'pooled', got {per!r}.")


__all__ = ["fit_resolved", "feature_binding", "output_key"]
