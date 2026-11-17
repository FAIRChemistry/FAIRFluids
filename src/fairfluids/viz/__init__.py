"""
Small visualization / inspection toolkit for FAIRFluids (v3.3) documents.

The schema stores measurements as a *state-space* model: a ``DataSet`` points at
a ``StateSpace`` (which names the input/output ``Dimension``s), and each
``DataPoint`` carries values keyed by ``dimensionID``. Fixed quantities live once
per ``Series`` as ``condition``s. That normalization is great for storage but
awkward to eyeball, so this module reassembles it into a flat table you can plot.

Main entry points
-----------------
- :func:`to_dataframe`  – flatten a document into a tidy ``pandas.DataFrame``
  (wide: one row per DataPoint; long: one row per observation).
- :func:`uncertainty_budget` – the declared per-axis uncertainty components,
  with the correlation scope that says which values share them.
- :func:`plot_property` – quick property-vs-input scatter/line plot.
- :func:`summary`       – counts of compounds / systems / datasets / points.
- :func:`compact_jsonld`– hoist the repeated per-node ``@context`` to the root,
  which removes most of the JSON-LD size overhead (see :func:`size_report`).

Inputs may be a :class:`core.lib.FAIRFluidsDocument`, a plain dict, or a path to
a JSON file — :func:`load` normalises all three.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import pandas as pd

from . import units
from .dataframe import (
    CensoredValueError,
    convert_units,
    load,
    match_column,
    to_dataframe,
    uncertainty_budget,
)
from .fitted import plot_fitted_models
from .units import (  # re-export scalar conversion + canonicalisation
    CANONICAL_UNITS,
    canonical_unit,
    canonicalize_document,
    canonicalize_units,
    compatible,
    convert,
    reset_canonical_units,
    set_canonical_units,
)

DocLike = Any


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def summary(doc: DocLike) -> dict[str, Any]:
    """Return a small dict of document-level counts and identifiers."""
    d = load(doc)
    n_points = sum(
        len(s.get("datapoint", []))
        for ds in d.get("dataset", [])
        for s in ds.get("series", [])
    )
    return {
        "documentID": d.get("documentID"),
        "title": (d.get("citation") or {}).get("title"),
        "compounds": [c.get("compoundID") for c in d.get("compound", [])],
        "n_systems": len(d.get("system", [])),
        "n_stateSpaces": len(d.get("stateSpace", [])),
        "n_methods": len(d.get("method", [])),
        "n_datasets": len(d.get("dataset", [])),
        "n_datapoints": n_points,
    }


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------


def _match_col(df: pd.DataFrame, key: str) -> Optional[str]:
    """Find the first column whose label starts with / contains *key*."""
    return match_column(df, key)


def plot_property(
    doc: DocLike,
    y: str,
    x: str = "temperature",
    *,
    color_by: Optional[str] = "mole_fraction",
    ax=None,
    kind: str = "scatter",
    x_unit: Optional[str] = None,
    y_unit: Optional[str] = None,
):
    """Plot output quantity *y* against input *x*, optionally grouped by *color_by*.

    ``x``/``y``/``color_by`` are matched loosely against column labels, so
    ``plot_property(doc, y="density", x="temperature")`` works without spelling
    out units. Pass ``x_unit`` / ``y_unit`` (e.g. ``x_unit="Cel"``,
    ``y_unit="mPa.s"``) to convert the axes on the fly. Returns the ``Axes``.
    """
    import matplotlib.pyplot as plt

    convert_map: dict[str, str] = {}
    if x_unit:
        convert_map[x] = x_unit
    if y_unit:
        convert_map[y] = y_unit
    df = to_dataframe(doc, include_uncertainty=False, units=convert_map or None)
    xcol, ycol = _match_col(df, x), _match_col(df, y)
    if xcol is None or ycol is None:
        raise KeyError(
            f"Could not match x={x!r}->{xcol} / y={y!r}->{ycol}. "
            f"Available: {[c for c in df.columns if not c.endswith('±')]}"
        )

    if ax is None:
        _, ax = plt.subplots(figsize=(7, 4.5))

    ccol = _match_col(df, color_by) if color_by else None
    if ccol and ccol not in (xcol, ycol):
        for key, grp in df.groupby(ccol):
            grp = grp.sort_values(xcol)
            label = f"{ccol.split(' [')[0]}={key}"
            if kind == "line":
                ax.plot(grp[xcol], grp[ycol], marker="o", ms=4, label=label)
            else:
                ax.scatter(grp[xcol], grp[ycol], s=18, label=label)
        ax.legend(fontsize=8, title=None)
    else:
        sub = df.sort_values(xcol)
        if kind == "line":
            ax.plot(sub[xcol], sub[ycol], marker="o", ms=4)
        else:
            ax.scatter(sub[xcol], sub[ycol], s=18)

    ax.set_xlabel(xcol)
    ax.set_ylabel(ycol)
    ax.set_title((load(doc).get("citation") or {}).get("title") or ycol, fontsize=9)
    ax.grid(True, alpha=0.3)
    return ax


# ---------------------------------------------------------------------------
# JSON-LD compaction (size overhead)
# ---------------------------------------------------------------------------


def _strip_nested_context(obj: Any, *, at_root: bool = True) -> Any:
    """Recursively drop every ``@context`` except the one at the root node."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "@context" and not at_root:
                continue
            out[k] = _strip_nested_context(v, at_root=False)
        return out
    if isinstance(obj, list):
        return [_strip_nested_context(v, at_root=False) for v in obj]
    return obj


def compact_jsonld(doc: DocLike, *, keep_ids: bool = True) -> dict:
    """Return a compacted copy: a single root ``@context``, no per-node contexts.

    In JSON-LD a child inherits the enclosing ``@context``, so repeating it on
    every object (as the generated models do) is pure overhead. This hoists one
    merged context to the root and removes the rest. When *keep_ids* is False,
    per-node ``@id``/``@type`` are dropped too (smallest, but no longer a graph).
    """
    d = load(doc)

    # Merge every nested @context into one root context.
    merged: dict[str, Any] = {}

    def _collect(o: Any) -> None:
        if isinstance(o, dict):
            ctx = o.get("@context")
            if isinstance(ctx, dict):
                merged.update(ctx)
            for v in o.values():
                _collect(v)
        elif isinstance(o, list):
            for v in o:
                _collect(v)

    _collect(d)
    compacted = _strip_nested_context(d)

    if not keep_ids:
        def _drop_ids(o: Any) -> Any:
            if isinstance(o, dict):
                return {
                    k: _drop_ids(v)
                    for k, v in o.items()
                    if k not in ("@id", "@type")
                }
            if isinstance(o, list):
                return [_drop_ids(v) for v in o]
            return o

        compacted = _drop_ids(compacted)

    compacted["@context"] = merged
    return compacted


def size_report(doc: DocLike) -> dict[str, Any]:
    """Compare serialized size of the full vs. compacted document."""
    d = load(doc)
    full = len(json.dumps(d).encode())
    compact_ids = len(json.dumps(compact_jsonld(d, keep_ids=True)).encode())
    compact_plain = len(json.dumps(compact_jsonld(d, keep_ids=False)).encode())
    return {
        "full_bytes": full,
        "compact_with_ids_bytes": compact_ids,
        "compact_no_ld_bytes": compact_plain,
        "context_overhead_pct": round(100 * (full - compact_ids) / full, 1),
    }


__all__ = [
    "load",
    "to_dataframe",
    "convert_units",
    "convert",
    "compatible",
    "canonicalize_units",
    "canonicalize_document",
    "canonical_unit",
    "set_canonical_units",
    "reset_canonical_units",
    "CANONICAL_UNITS",
    "CensoredValueError",
    "match_column",
    "uncertainty_budget",
    "units",
    "summary",
    "plot_property",
    "plot_fitted_models",
    "compact_jsonld",
    "size_report",
]
