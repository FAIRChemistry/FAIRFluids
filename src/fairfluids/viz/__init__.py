"""
Small visualization / inspection toolkit for FAIRFluids (v3.2) documents.

The schema stores measurements as a *state-space* model: a ``DataSet`` points at
a ``StateSpace`` (which names the input/output ``Dimension``s), and each
``DataPoint`` carries values keyed by ``dimensionID``. Fixed quantities live once
per ``Series`` as ``condition``s. That normalization is great for storage but
awkward to eyeball, so this module reassembles it into a flat table you can plot.

Main entry points
-----------------
- :func:`to_dataframe`  – flatten a document into a tidy ``pandas.DataFrame``
  (one row per DataPoint; one column per quantity).
- :func:`plot_property` – quick property-vs-input scatter/line plot.
- :func:`summary`       – counts of compounds / systems / datasets / points.
- :func:`compact_jsonld`– hoist the repeated per-node ``@context`` to the root,
  which removes most of the JSON-LD size overhead (see :func:`size_report`).

Inputs may be a :class:`core.lib.FAIRFluidsDocument`, a plain dict, or a path to
a JSON file — :func:`load` normalises all three.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional, Union

import pandas as pd

from . import units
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

DocLike = Union["Any", dict, str, Path]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load(doc: DocLike) -> dict:
    """Return a plain JSON-LD dict from a model, dict, or path."""
    if hasattr(doc, "model_dump"):  # a pydantic FAIRFluidsDocument
        return doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(doc, (str, Path)):
        return json.loads(Path(doc).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        return doc
    raise TypeError(f"Unsupported document type: {type(doc)!r}")


# ---------------------------------------------------------------------------
# Table reconstruction
# ---------------------------------------------------------------------------


def _unit_label(unit: Optional[dict]) -> str:
    if not unit:
        return ""
    code = unit.get("ucumCode") or unit.get("name") or ""
    return "" if code in ("", "1") else code


def _col_name(dim: dict) -> str:
    """Human-readable column label for a dimension, e.g. ``density [kg/m3]``."""
    q = dim.get("quantity") or dim.get("dimensionID") or "value"
    if dim.get("appliesTo"):
        q = f"{q}({dim['appliesTo']})"
    unit = _unit_label(dim.get("unit"))
    return f"{q} [{unit}]" if unit else q


def _dim_index(state_spaces: list[dict]) -> dict[str, dict[str, dict]]:
    """Map ``stateSpaceID -> {dimensionID -> dimension}`` for both in/out dims."""
    index: dict[str, dict[str, dict]] = {}
    for ss in state_spaces:
        dims: dict[str, dict] = {}
        for d in ss.get("inputDimension", []) + ss.get("outputDimension", []):
            if d.get("dimensionID"):
                dims[d["dimensionID"]] = d
        index[ss.get("stateSpaceID")] = dims
    return index


def to_dataframe(
    doc: DocLike,
    *,
    include_uncertainty: bool = True,
    units: Optional[dict[str, str]] = None,
) -> pd.DataFrame:
    """Flatten every DataPoint of *doc* into one tidy :class:`pandas.DataFrame`.

    Each row is one measurement. Columns are the physical quantities (fixed
    conditions and varying inputs/outputs alike), plus provenance columns
    (``datasetID``, ``seriesID``, ``systemID``, ``method``, ``datapointID``).
    When *include_uncertainty* is True, a ``<column> ±`` sibling column carries
    the standard uncertainty where present.

    Pass ``units`` to convert columns on the fly, keyed by quantity name or
    source UCUM code, e.g. ``units={"temperature": "Cel", "viscosity": "mPa.s"}``.
    """
    d = load(doc)
    dim_index = _dim_index(d.get("stateSpace", []))
    method_name = {m.get("methodID"): (m.get("name") or m.get("type")) for m in d.get("method", [])}

    rows: list[dict[str, Any]] = []
    for ds in d.get("dataset", []):
        dims = dim_index.get(ds.get("stateSpaceID"), {})
        base_meta = {
            "datasetID": ds.get("datasetID"),
            "systemID": ds.get("systemID"),
            "method": method_name.get(ds.get("methodID")),
        }
        for series in ds.get("series", []):
            # Fixed conditions apply to every DataPoint in the series.
            fixed: dict[str, Any] = {}
            for cond in series.get("condition", []):
                composition = cond.get("composition")
                if composition:
                    # A series' composition is a state coordinate, so it belongs
                    # in the tidy view: property-vs-composition analysis should
                    # not need a join back into the document.
                    ctype = composition.get("type") or "mole_fraction"
                    for entry in composition.get("entry", []) or []:
                        cid = entry.get("compoundID")
                        if cid is not None:
                            fixed[f"{ctype}({cid})"] = entry.get("value")
                    continue
                dim = dims.get(cond.get("dimensionID"))
                label = _col_name(dim) if dim else (cond.get("quantity") or "condition")
                fixed[label] = cond.get("value")

            for dp in series.get("datapoint", []):
                row = dict(base_meta)
                row["seriesID"] = series.get("seriesID")
                row["datapointID"] = dp.get("datapointID")
                row.update(fixed)
                for slot in ("inputValue", "outputValue"):
                    for dv in dp.get(slot, []):
                        dim = dims.get(dv.get("dimensionID"))
                        label = _col_name(dim) if dim else dv.get("dimensionID")
                        row[label] = dv.get("value")
                        unc = (dv.get("uncertainty") or {}).get("value")
                        if include_uncertainty and unc is not None:
                            row[f"{label} ±"] = unc
                rows.append(row)

    df = pd.DataFrame(rows)
    if units:
        df = convert_units(df, units)
    return df


def convert_units(df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    """Return a copy of *df* with matching columns converted to target units.

    *mapping* maps a quantity name (``"temperature"``) or a source UCUM code
    (``"K"``) to a target unit (``"Cel"``). Columns are labelled
    ``"<quantity> [<ucum>]"``; a matching, dimensionally-compatible column is
    converted in place, relabelled to the target unit, and its ``± `` uncertainty
    sibling is rescaled (offsets cancel for uncertainties). Non-matching or
    incompatible columns are left untouched.
    """
    out = df.copy()
    rename: dict[str, str] = {}
    for col in list(out.columns):
        if col.endswith("±") or " [" not in col or not col.endswith("]"):
            continue
        qname, ucum = col[:-1].split(" [", 1)
        base = qname.split("(", 1)[0].strip()
        target = mapping.get(qname) or mapping.get(base) or mapping.get(ucum)
        if not target or not units.compatible(ucum, target):
            continue
        out[col] = units.convert(out[col], ucum, target)
        new_col = f"{qname} [{target}]"
        rename[col] = new_col
        unc = f"{col} ±"
        if unc in out.columns:
            out[unc] = out[unc] * units.scale_factor(ucum, target)
            rename[unc] = f"{new_col} ±"
    return out.rename(columns=rename)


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
    if key in df.columns:
        return key
    lowered = key.lower()
    for c in df.columns:
        if c.lower().startswith(lowered):
            return c
    for c in df.columns:
        if lowered in c.lower() and not c.endswith("±"):
            return c
    return None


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
    "units",
    "summary",
    "plot_property",
    "plot_fitted_models",
    "compact_jsonld",
    "size_report",
]
