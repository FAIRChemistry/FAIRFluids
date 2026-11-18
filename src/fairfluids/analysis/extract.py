"""Extract a tidy per-measurement DataFrame from new-schema documents.

This is the single schema seam on the *input* side of the analysis stack. The
regression engine (and, later, the Bayesian stack) consume a flat DataFrame with
a fixed column contract; this module produces that contract from one or more
``core.lib.FAIRFluidsDocument`` (v3.3) instances, dicts, or JSON paths.

Column contract (one row per DataPoint that reports ``property_type``)::

    temperature                    absolute temperature in K
    <property_type>_value          the measured property value
    <property_type>_uncertainty    its standard uncertainty (NaN if none)
    source_doi                     document DOI / documentID (grouping key)
    fluid_compounds                tuple[str, ...]  — the system's compounds
    mole_fractions                 tuple[float, ...] — parallel to fluid_compounds
    mole_fraction_<compound>       one column per compound (0.0 when absent)
    measurement_id                 the DataPoint identifier (provenance)

Composition handling reflects the v3.2 model: mole fractions live either as
fixed ``Series.condition`` (an isocompositional T-scan — the common ThermoML
case) or as per-``DataPoint`` input values (in-situ varying composition). Both
are merged. When exactly one component of the system has no reported fraction it
is completed as ``1 − Σ(reported)`` (the implied solvent of a binary/ternary);
otherwise unreported components are treated as absent (0.0), per the schema's
"absence encodes zero" principle.
"""

from __future__ import annotations

from collections.abc import Mapping as MappingABC
from collections.abc import Sequence as SequenceABC
from pathlib import Path
from typing import Any, Optional

import pandas as pd

_MOLE_FRACTION = "mole_fraction"
_TEMPERATURE = "temperature"
_COMPOSITION_TOL = 1e-9


# ---------------------------------------------------------------------------
# Document normalisation
# ---------------------------------------------------------------------------


def _as_dict(doc: Any) -> dict:
    if hasattr(doc, "model_dump"):
        return doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(doc, (str, Path)):
        import json

        return json.loads(Path(doc).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        return doc
    raise TypeError(f"Unsupported document type: {type(doc)!r}")


def _iter_documents(
    doc: Any,
) -> list[tuple[Optional[str], dict]]:
    """Normalise the ``doc`` argument to a list of ``(label, document-dict)``."""
    if isinstance(doc, (str, Path)) or hasattr(doc, "model_dump") or (
        isinstance(doc, dict) and "dataset" in doc
    ):
        return [(None, _as_dict(doc))]
    if isinstance(doc, MappingABC):
        return [(str(k), _as_dict(v)) for k, v in doc.items()]
    if isinstance(doc, SequenceABC) and not isinstance(doc, (str, bytes)):
        return [(None, _as_dict(d)) for d in doc]
    return [(None, _as_dict(doc))]


# ---------------------------------------------------------------------------
# Dimension / value helpers
# ---------------------------------------------------------------------------


def _dim_index(doc: dict) -> dict[str, dict[str, dict]]:
    """Map ``stateSpaceID -> {dimensionID -> dimension}``."""
    index: dict[str, dict[str, dict]] = {}
    for ss in doc.get("stateSpace", []):
        dims = {
            d["dimensionID"]: d
            for d in ss.get("inputDimension", []) + ss.get("outputDimension", [])
            if d.get("dimensionID")
        }
        index[ss.get("stateSpaceID")] = dims
    return index


def _system_index(doc: dict) -> dict[str, list[str]]:
    """Map ``systemID -> [compoundID, ...]`` in declaration order."""
    return {
        s.get("systemID"): [
            c.get("compoundID") for c in s.get("component", []) if c.get("compoundID")
        ]
        for s in doc.get("system", [])
    }


def _source_doi(doc: dict) -> Optional[str]:
    citation = doc.get("citation") or {}
    return citation.get("doi") or doc.get("documentID")


def _complete_composition(components: list[str], reported: dict[str, float]) -> dict[str, float]:
    """Fill exactly one missing component as ``1 − Σ(reported)``; else leave absent."""
    out = {c: float(reported.get(c, 0.0)) for c in components}
    missing = [c for c in components if c not in reported]
    if len(missing) == 1:
        rest = sum(v for c, v in reported.items() if c in out)
        out[missing[0]] = max(0.0, 1.0 - rest)
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_property_dataframe(
    doc: Any,
    property_type: str,
    *,
    components: Optional[list[str]] = None,
    exact_component_match: bool = False,
    sort_by: Optional[str] = "temperature",
    ascending: bool = True,
    **_ignored: Any,
) -> pd.DataFrame:
    """Build the analysis DataFrame for ``property_type`` from ``doc``.

    Args:
        doc: A ``FAIRFluidsDocument`` (model / dict / JSON path), or a sequence /
            ``label -> document`` mapping of them.
        property_type: Output quantity to extract, e.g. ``"viscosity"`` /
            ``"density"`` (matched against ``Dimension.quantity``).
        components: Optional compound filter. With ``exact_component_match`` the
            system must be exactly this set; otherwise these must all be present.
        sort_by / ascending: Optional final sort.
        **_ignored: Extra keyword args are accepted and ignored for call-site
            compatibility with the legacy extractor.
    """
    prop = property_type.strip().lower()
    frames: list[pd.DataFrame] = []
    for _label, document in _iter_documents(doc):
        rows = _rows_for_document(document, prop)
        if rows:
            frames.append(pd.DataFrame(rows))

    if not frames:
        return pd.DataFrame()

    df = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
    df = _fill_missing_component_columns(df)

    if components:
        df = _filter_components(df, components, exact=exact_component_match)
    if sort_by and sort_by in df.columns:
        df = df.sort_values(sort_by, ascending=ascending).reset_index(drop=True)
    return df


def _rows_for_document(document: dict, prop: str) -> list[dict[str, Any]]:
    dim_index = _dim_index(document)
    system_index = _system_index(document)
    source_doi = _source_doi(document)

    rows: list[dict[str, Any]] = []
    for ds in document.get("dataset", []):
        dims = dim_index.get(ds.get("stateSpaceID"), {})
        components = system_index.get(ds.get("systemID"), [])

        prop_dim = _find_dim(dims, prop)
        temp_dim = _find_dim(dims, _TEMPERATURE)
        if prop_dim is None or temp_dim is None:
            continue

        for series in ds.get("series", []):
            fixed = _fixed_values(series)
            # Composition is pinned per-series as a mole-fraction Composition object.
            comp_fracs = _complete_composition(components, _series_mole_fractions(series))
            for dp in series.get("datapoint", []):
                point = _point_values(dp)
                value = point.get(prop_dim["dimensionID"])
                temperature = point.get(temp_dim["dimensionID"], fixed.get(temp_dim["dimensionID"]))
                if value is None or temperature is None:
                    continue

                row: dict[str, Any] = {
                    "temperature": float(temperature),
                    f"{prop}_value": float(value),
                    f"{prop}_uncertainty": point.get(f"__unc__{prop_dim['dimensionID']}", float("nan")),
                    "source_doi": source_doi,
                    "fluid_compounds": tuple(components),
                    "mole_fractions": tuple(comp_fracs[c] for c in components),
                    "measurement_id": dp.get("datapointID"),
                }
                for compound, frac in comp_fracs.items():
                    row[f"mole_fraction_{compound}"] = frac
                rows.append(row)
    return rows


def _series_mole_fractions(series: dict) -> dict[str, float]:
    """Read {compoundID: mole_fraction} from a series' Composition conditions.

    Composition is canonicalised to a mole-fraction ``Composition`` object at
    ingest; a legacy scalar ``mole_fraction`` condition (with ``appliesTo``) is
    also honoured for backward compatibility.
    """
    reported: dict[str, float] = {}
    for cond in series.get("condition", []):
        comp = cond.get("composition")
        if comp and (comp.get("type") or "") == _MOLE_FRACTION:
            for e in comp.get("entry", []):
                if e.get("compoundID") and e.get("value") is not None:
                    reported[e["compoundID"]] = float(e["value"])
        elif (cond.get("quantity") or "") == _MOLE_FRACTION and cond.get("appliesTo") and cond.get("value") is not None:
            reported[cond["appliesTo"]] = float(cond["value"])
    return reported


def _find_dim(dims: dict[str, dict], quantity: str) -> Optional[dict]:
    for d in dims.values():
        if (d.get("quantity") or "").lower() == quantity:
            return d
    return None


def _fixed_values(series: dict) -> dict[str, float]:
    """dimensionID -> value for every fixed Series.condition."""
    out: dict[str, float] = {}
    for cond in series.get("condition", []):
        dim_id = cond.get("dimensionID")
        if dim_id is not None and cond.get("value") is not None:
            out[dim_id] = float(cond["value"])
    return out


def _point_values(dp: dict) -> dict[str, Any]:
    """dimensionID -> value (plus ``__unc__<id>`` uncertainties) for a DataPoint."""
    out: dict[str, Any] = {}
    for slot in ("inputValue", "outputValue"):
        for dv in dp.get(slot, []):
            dim_id = dv.get("dimensionID")
            if dim_id is None or dv.get("value") is None:
                continue
            out[dim_id] = float(dv["value"])
            unc = (dv.get("uncertainty") or {}).get("value")
            if unc is not None:
                out[f"__unc__{dim_id}"] = float(unc)
    return out


def _fill_missing_component_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure every ``mole_fraction_<compound>`` column exists (absent → 0.0)."""
    frac_cols = [c for c in df.columns if c.startswith("mole_fraction_")]
    if frac_cols:
        df[frac_cols] = df[frac_cols].fillna(0.0)
    return df


def _filter_components(df: pd.DataFrame, components: list[str], *, exact: bool) -> pd.DataFrame:
    wanted = {c.strip().lower() for c in components}
    frac_cols = {c[len("mole_fraction_"):].lower(): c for c in df.columns if c.startswith("mole_fraction_")}

    def keep(row: pd.Series) -> bool:
        present = {name for name, col in frac_cols.items() if float(row[col]) > _COMPOSITION_TOL}
        if exact:
            return present == wanted
        return wanted <= present

    if not frac_cols:
        return df
    return df[df.apply(keep, axis=1)].reset_index(drop=True)


__all__ = ["extract_property_dataframe"]
