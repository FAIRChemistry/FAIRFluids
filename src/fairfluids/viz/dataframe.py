"""Flatten FAIRFluids documents into tidy pandas tables.

Wide format (default) is one row per DataPoint; long format is one row per
observed value. Both are semantically faithful: censored values are not treated
as exact, phase-split dimensions keep distinct column labels, and derived
points are flagged.

Every value joins on ``dimensionID`` — per-point values, fixed scalar
conditions and fixed composition coordinates alike (v3.3, D1). A composition
that is constant for a series therefore lands in the same column as one that is
scanned, instead of in a look-alike column named by its quantity.

Metadata that belongs to a *column* rather than a row — the molar basis of a
molar quantity, a column-wide derivation, the axis' uncertainty budget — is in
``df.attrs["axes"]``, keyed by column label; :func:`uncertainty_budget` returns
the budget as a table of its own.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Literal, Optional, Union

import pandas as pd

from fairfluids.core.version import check_document_version

from . import units

log = logging.getLogger(__name__)

DocLike = Union[Any, dict, str, Path]


def load(doc: DocLike) -> dict:
    """Return a plain JSON-LD dict from a model, dict, or path.

    Refuses pre-v3.3 documents: their composition coordinates carry no axis to
    join on, so reading them here would drop that coordinate silently.
    """
    if hasattr(doc, "model_dump"):  # a pydantic FAIRFluidsDocument
        out = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    elif isinstance(doc, (str, Path)):
        out = json.loads(Path(doc).read_text(encoding="utf-8"))
        check_document_version(out, source=str(doc))
        return out
    elif isinstance(doc, dict):
        out = doc
    else:
        raise TypeError(f"Unsupported document type: {type(doc)!r}")
    check_document_version(out)
    return out


CensoredMode = Literal["drop", "keep", "error"]
TableFormat = Literal["wide", "long"]

_CENSORED = frozenset({"upper_bound", "lower_bound"})
_SIBLING_SUFFIXES = (" ±", " -", " +")
_VALUE_META_SUFFIXES = _SIBLING_SUFFIXES + (" limit",)

_WIDE_META = (
    "documentID",
    "doi",
    "reviewStatus",
    "datasetID",
    "seriesID",
    "systemID",
    "datapointID",
    "method",
    "phase",
    "phaseGroup",
    "derived",
    "replicateGroup",
    "composition_closure",
    "composition_water_basis",
    "state_constraint",
)

_LONG_COLUMNS = (
    "documentID",
    "doi",
    "reviewStatus",
    "datasetID",
    "seriesID",
    "systemID",
    "datapointID",
    "role",
    "quantity",
    "applies_to",
    "phase",
    "value",
    "unit",
    "uncertainty",
    "uncertainty_lower",
    "uncertainty_upper",
    "uncertainty_relative",
    "limit_type",
    "derived",
    "method",
    "replicateGroup",
    "phaseGroup",
    "composition_closure",
    "composition_water_basis",
    "state_constraint",
    "source_basis",
    "molar_basis",
)

_BUDGET_COLUMNS = (
    "documentID",
    "datasetID",
    "stateSpaceID",
    "dimensionID",
    "quantity",
    "applies_to",
    "unit",
    "role",
    "name",
    "value",
    "relative_value",
    "type",
    "evaluation_type",
    "correlation_scope",
    "description",
)


class CensoredValueError(ValueError):
    """Raised when ``censored='error'`` meets an UPPER_BOUND / LOWER_BOUND value."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _as_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "value") and not isinstance(value, (str, bytes)):
        value = value.value
    text = str(value)
    return text or None


def _unit_label(unit: Optional[dict]) -> str:
    if not unit:
        return ""
    code = unit.get("ucumCode") or unit.get("name") or ""
    return "" if code in ("", "1") else code


def _limit_type(dv: dict) -> str:
    return _as_str(dv.get("limitType")) or "exact"


def _is_censored(dv: dict) -> bool:
    return _limit_type(dv) in _CENSORED


def _quantity_core(label: str) -> str:
    """Strip a `` [unit]`` suffix and an optional ``@phase`` from a column stem."""
    stem = label.split(" [", 1)[0]
    if "@" in stem:
        stem = stem.rsplit("@", 1)[0]
    return stem


def _quantity_base(label: str) -> str:
    """``mole_fraction(water)@gas [1]`` → ``mole_fraction``."""
    return _quantity_core(label).split("(", 1)[0].strip()


def _is_value_column(col: Any) -> bool:
    if not isinstance(col, str):
        return False
    if col.endswith(_VALUE_META_SUFFIXES):
        return False
    return " [" in col and col.endswith("]")


def _col_name(dim: Optional[dict], *, phase_suffix: bool = False) -> str:
    """Human-readable column label, e.g. ``density [kg/m3]`` or ``mole_fraction(water)@gas``."""
    if not dim:
        return "value"
    q = dim.get("quantity") or dim.get("dimensionID") or "value"
    q = _as_str(q) or "value"
    if dim.get("appliesTo"):
        q = f"{q}({dim['appliesTo']})"
    if phase_suffix and dim.get("phase"):
        q = f"{q}@{_as_str(dim['phase'])}"
    unit = _unit_label(dim.get("unit"))
    return f"{q} [{unit}]" if unit else q


def _condition_label(cond: dict, dim: Optional[dict], *, phase_suffix: bool) -> str:
    if dim:
        return _col_name(dim, phase_suffix=phase_suffix)
    q = _as_str(cond.get("quantity")) or "condition"
    if cond.get("appliesTo"):
        q = f"{q}({cond['appliesTo']})"
    if cond.get("phase"):  # only the dimension-less form may carry it (v3.3, D11)
        q = f"{q}@{_as_str(cond['phase'])}"
    unit = _unit_label(cond.get("unit"))
    return f"{q} [{unit}]" if unit else q


def _molar_basis_label(dim: Optional[dict]) -> Optional[str]:
    """``ChCl + 2 glycerol`` for a declared pseudo-component mole (v3.3, D9).

    Absent means "per mole of true compounds" — the composition's own basis.
    """
    basis = (dim or {}).get("molarBasis")
    if not basis:
        return None
    parts: list[str] = []
    for con in basis.get("constituent", []) or []:
        cid = con.get("compoundID")
        if cid is None:
            continue
        coeff = con.get("stoichiometricCoefficient")
        parts.append(str(cid) if coeff in (None, 1) else f"{coeff:g} {cid}")
    return " + ".join(parts) or _as_str(basis.get("description"))


def _axis_attrs(state_spaces: list[dict], split_ids: set[str]) -> dict[str, dict]:
    """Column-level metadata, keyed by the column label the table uses.

    A row-oriented table has nowhere to say that ``molar_volume`` counts a
    pseudo-component as one mole, that a whole column is derived, or what the
    axis' uncertainty budget is — so it goes to ``df.attrs["axes"]``.
    """
    attrs: dict[str, dict] = {}
    for ss in state_spaces:
        phase_suffix = ss.get("stateSpaceID") in split_ids
        for role, key in (("input", "inputDimension"), ("output", "outputDimension")):
            for dim in ss.get(key, []) or []:
                label = _col_name(dim, phase_suffix=phase_suffix)
                if label in attrs:
                    continue
                attrs[label] = {
                    "role": role,
                    "quantity": _as_str(dim.get("quantity")),
                    "unit": _unit_label(dim.get("unit")) or None,
                    "applies_to": dim.get("appliesTo"),
                    "phase": _as_str(dim.get("phase")),
                    "molar_basis": _molar_basis_label(dim),
                    "derivation": dim.get("derivationID"),
                    "uncertainty_components": [
                        {
                            "name": con.get("name"),
                            "value": con.get("value"),
                            "relative_value": con.get("relativeValue"),
                            "type": _as_str(con.get("type")),
                            "evaluation_type": _as_str(con.get("evaluationType")),
                            "correlation_scope": _as_str(con.get("correlationScope")),
                        }
                        for con in dim.get("uncertaintyComponent", []) or []
                    ],
                }
    return attrs


def _phase_split_ids(state_spaces: list[dict]) -> set[str]:
    """StateSpaces where two dimensions share quantity+appliesTo but differ in phase."""
    split: set[str] = set()
    for ss in state_spaces:
        seen: dict[tuple[Any, Any], set[Optional[str]]] = {}
        for dim in ss.get("inputDimension", []) + ss.get("outputDimension", []):
            key = (dim.get("quantity"), dim.get("appliesTo"))
            seen.setdefault(key, set()).add(_as_str(dim.get("phase")))
        if any(len(phases) > 1 for phases in seen.values()):
            sid = ss.get("stateSpaceID")
            if sid is not None:
                split.add(sid)
    return split


def _dim_index(state_spaces: list[dict]) -> dict[str, dict[str, dict]]:
    index: dict[str, dict[str, dict]] = {}
    for ss in state_spaces:
        dims: dict[str, dict] = {}
        for dim in ss.get("inputDimension", []) + ss.get("outputDimension", []):
            if dim.get("dimensionID"):
                dims[dim["dimensionID"]] = dim
        index[ss.get("stateSpaceID")] = dims
    return index


def _uncertainty_parts(
    unc: Optional[dict], measured: Any = None
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Return ``(symmetric, lower, upper)`` from an Uncertainty object.

    A ``relativeValue`` (v3.3, D7) is reported as its absolute equivalent
    u_r·|x| — exact arithmetic, and what an error bar needs. The long format
    additionally keeps the relative figure as reported, in
    ``uncertainty_relative``, so the form the source used is not lost.
    """
    if not unc:
        return None, None, None
    lower = unc.get("lowerValue")
    upper = unc.get("upperValue")
    if lower is not None or upper is not None:
        return None, lower, upper
    value = unc.get("value")
    relative = unc.get("relativeValue")
    if value is None and relative is not None and measured is not None:
        try:
            return abs(float(relative) * float(measured)), None, None
        except (TypeError, ValueError):
            return None, None, None
    return value, None, None


def match_column(df: pd.DataFrame, key: str) -> Optional[str]:
    """Find the first value column whose label starts with / contains *key*."""
    if key in df.columns:
        return key
    lowered = key.lower()
    candidates = [
        c for c in df.columns
        if isinstance(c, str) and not c.endswith(_VALUE_META_SUFFIXES)
    ]
    for col in candidates:
        if col.lower().startswith(lowered):
            return col
    for col in candidates:
        stem = col.split(" [", 1)[0].lower()
        core = stem.rsplit("@", 1)[0] if "@" in stem else stem
        if lowered in (stem, core) or lowered in stem:
            return col
    return None


# ---------------------------------------------------------------------------
# Columnar frame builder (avoids pandas' list-of-dicts alignment)
# ---------------------------------------------------------------------------


class _Columnar:
    """Growing list-of-columns builder (long format; rows are sparse)."""

    __slots__ = ("_data", "_n")

    def __init__(self) -> None:
        self._data: dict[str, list[Any]] = {}
        self._n = 0

    def append(self, row: dict[str, Any]) -> None:
        n = self._n
        for key, col in self._data.items():
            col.append(row.get(key))
        for key, value in row.items():
            if key not in self._data:
                self._data[key] = [None] * n + [value]
        self._n = n + 1

    def to_frame(self, columns: tuple[str, ...] | None = None) -> pd.DataFrame:
        if self._n == 0:
            return pd.DataFrame(columns=list(columns) if columns else None)
        frame = pd.DataFrame(self._data, copy=False)
        if columns:
            ordered = [c for c in columns if c in frame.columns]
            rest = [c for c in frame.columns if c not in columns]
            frame = frame[ordered + rest]
        return frame


class _WideStore:
    """Pre-sized column store: one list of length *n* per column, written by index."""

    __slots__ = ("n", "data")

    def __init__(self, n: int, keys: tuple[str, ...] | list[str]) -> None:
        self.n = n
        self.data: dict[str, list[Any]] = {key: [None] * n for key in keys}

    def column(self, key: str) -> list[Any]:
        bucket = self.data.get(key)
        if bucket is None:
            bucket = [None] * self.n
            self.data[key] = bucket
        return bucket

    def to_frame(self) -> pd.DataFrame:
        if self.n == 0:
            return pd.DataFrame()
        frame = pd.DataFrame(self.data, copy=False)
        ordered = [c for c in _WIDE_META if c in frame.columns]
        rest = [c for c in frame.columns if c not in _WIDE_META]
        return frame[ordered + rest]


def _n_points(doc: dict) -> int:
    return sum(
        len(series.get("datapoint", []))
        for ds in doc.get("dataset", [])
        for series in ds.get("series", [])
    )


# ---------------------------------------------------------------------------
# Shared document walk
# ---------------------------------------------------------------------------


def _doc_meta(doc: dict) -> dict[str, Any]:
    citation = doc.get("citation") or {}
    curation = doc.get("curation") or {}
    return {
        "documentID": doc.get("documentID"),
        "doi": citation.get("doi"),
        "reviewStatus": _as_str(curation.get("reviewStatus")),
    }


def _method_lookup(doc: dict) -> dict[Any, Optional[str]]:
    return {
        m.get("methodID"): (m.get("name") or _as_str(m.get("type")))
        for m in doc.get("method", [])
    }


def _effective_method(
    dim: Optional[dict],
    dataset_method_id: Any,
    methods: dict[Any, Optional[str]],
) -> Optional[str]:
    mid = (dim or {}).get("methodID") or dataset_method_id
    return methods.get(mid)


def _handle_censored(dv: dict, label: str, mode: CensoredMode) -> bool:
    """Return True if the value should be omitted. Raise on ``error``."""
    if not _is_censored(dv):
        return False
    if mode == "error":
        raise CensoredValueError(
            f"censored value on {label!r} (limitType={_limit_type(dv)})"
        )
    return mode == "drop"


def _attach_uncertainty(row: dict[str, Any], label: str, dv: dict) -> None:
    sym, lower, upper = _uncertainty_parts(dv.get("uncertainty"), dv.get("value"))
    if sym is not None:
        row[f"{label} ±"] = sym
    if lower is not None:
        row[f"{label} -"] = lower
    if upper is not None:
        row[f"{label} +"] = upper


def _series_conditions(
    series: dict,
    dims: dict[str, dict],
    *,
    phase_suffix: bool,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Fixed wide values, series-level composition/constraint meta, long rows.

    Both condition forms join on ``dimensionID``: the scalar one via
    ``Condition.dimensionID``, each composition coordinate via
    ``CompositionEntry.dimensionID`` (v3.3, D1). Only a document that declares
    no composition axes at all falls back to the quantity label.
    """
    fixed: dict[str, Any] = {}
    meta: dict[str, Any] = {
        "composition_closure": None,
        "composition_water_basis": None,
        "state_constraint": None,
    }
    long_rows: list[dict[str, Any]] = []
    constraints: list[str] = []
    for cond in series.get("condition", []):
        composition = cond.get("composition")
        if composition:
            ctype = _as_str(composition.get("type")) or "mole_fraction"
            closure = _as_str(composition.get("closure"))
            meta["composition_closure"] = closure or meta["composition_closure"]
            meta["composition_water_basis"] = (
                _as_str(composition.get("waterBasis"))
                or meta["composition_water_basis"]
            )
            comp_phase = _as_str(composition.get("phase"))
            for entry in composition.get("entry", []) or []:
                cid = entry.get("compoundID")
                if cid is None:
                    continue
                dim = dims.get(entry.get("dimensionID"))
                label = (
                    _col_name(dim, phase_suffix=phase_suffix) if dim
                    else f"{ctype}({cid})"
                )
                fixed[label] = entry.get("value")
                long_rows.append({
                    "quantity": _as_str((dim or {}).get("quantity")) or ctype,
                    "applies_to": (dim or {}).get("appliesTo") or cid,
                    "phase": _as_str((dim or {}).get("phase")) or comp_phase,
                    "value": entry.get("value"),
                    "unit": _unit_label((dim or {}).get("unit")) or None,
                    "source_basis": _as_str(entry.get("sourceBasis")),
                    "composition_closure": closure,
                    "molar_basis": _molar_basis_label(dim),
                    "limit_type": "exact",
                })
            continue
        dim = dims.get(cond.get("dimensionID"))
        label = _condition_label(cond, dim, phase_suffix=phase_suffix)
        constraint = _as_str(cond.get("constraint"))
        if constraint:
            # There is no number to put in the cell: the quantity is pinned by a
            # state constraint (p = p_sat at each point's T), so name it instead.
            quantity = _as_str((dim or {}).get("quantity") or cond.get("quantity"))
            constraints.append(f"{quantity}={constraint}" if quantity else constraint)
        else:
            fixed[label] = cond.get("value")
        long_rows.append({
            "quantity": _as_str((dim or {}).get("quantity") or cond.get("quantity")) or "condition",
            "applies_to": (dim or {}).get("appliesTo") or cond.get("appliesTo"),
            "phase": _as_str((dim or {}).get("phase") or cond.get("phase")),
            "value": cond.get("value"),
            "unit": _unit_label((dim or {}).get("unit") or cond.get("unit")) or None,
            "limit_type": "exact",
            "state_constraint": constraint,
            "molar_basis": _molar_basis_label(dim),
            **_long_uncertainty(cond.get("uncertainty"), cond.get("value")),
        })
    if constraints:
        meta["state_constraint"] = ";".join(constraints)
    return fixed, meta, long_rows


def _long_uncertainty(unc: Optional[dict], measured: Any = None) -> dict[str, Any]:
    sym, lower, upper = _uncertainty_parts(unc, measured)
    return {
        "uncertainty": sym,
        "uncertainty_lower": lower,
        "uncertainty_upper": upper,
        "uncertainty_relative": (unc or {}).get("relativeValue"),
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def to_dataframe(
    doc: Any,
    *,
    include_uncertainty: bool = True,
    units: Optional[dict[str, str]] = None,
    format: TableFormat = "wide",
    censored: CensoredMode = "drop",
) -> pd.DataFrame:
    """Flatten every DataPoint of *doc* into one tidy :class:`pandas.DataFrame`.

    **Wide** (default): one row per DataPoint, one column per quantity. Column
    labels stay backward-compatible for single-phase data
    (``density [kg/m3]``, ``mole_fraction(water)``). When a StateSpace has
    phase-split dimensions, a ``@phase`` suffix disambiguates them
    (``mole_fraction(water)@liquid``). Symmetric uncertainties use a
    ``<col> ±`` sibling; asymmetric ones use ``<col> -`` / ``<col> +``.

    **Long** (``format="long"``): one row per observed value, with
    ``quantity``, ``value``, ``unit``, ``role`` (``input`` / ``condition`` /
    ``output``) and provenance.

    Censored values (``limitType`` UPPER_BOUND / LOWER_BOUND) default to
    ``censored="drop"`` (omitted, count logged). ``"keep"`` writes the value
    plus a ``<col> limit`` column (wide) or ``limit_type`` (long). ``"error"``
    raises :class:`CensoredValueError`.
    """
    if format not in {"wide", "long"}:
        raise ValueError(f"format must be 'wide' or 'long', got {format!r}")
    if censored not in {"drop", "keep", "error"}:
        raise ValueError(
            f"censored must be 'drop', 'keep' or 'error', got {censored!r}"
        )

    d = load(doc)
    dim_index = _dim_index(d.get("stateSpace", []))
    split_ids = _phase_split_ids(d.get("stateSpace", []))
    axis_attrs = _axis_attrs(d.get("stateSpace", []), split_ids)
    methods = _method_lookup(d)
    meta = _doc_meta(d)

    dropped = 0
    if format == "long":
        builder = _Columnar()
        for ds in d.get("dataset", []):
            dims = dim_index.get(ds.get("stateSpaceID"), {})
            phase_suffix = ds.get("stateSpaceID") in split_ids
            labels = {
                did: _col_name(dim, phase_suffix=phase_suffix)
                for did, dim in dims.items()
            }
            for series in ds.get("series", []):
                dropped += _assemble_long(
                    builder,
                    series=series,
                    dims=dims,
                    labels=labels,
                    phase_suffix=phase_suffix,
                    ds_method_id=ds.get("methodID"),
                    methods=methods,
                    meta=meta,
                    dataset_id=ds.get("datasetID"),
                    system_id=ds.get("systemID"),
                    include_uncertainty=include_uncertainty,
                    censored=censored,
                )
        if dropped:
            log.info("dropped %d censored value(s) (censored='drop')", dropped)
        frame = builder.to_frame(_LONG_COLUMNS)
        frame.attrs["axes"] = axis_attrs
        if units:
            frame = _convert_long_units(frame, units)
        return frame

    store = _WideStore(_n_points(d), _WIDE_META)
    index = 0
    for ds in d.get("dataset", []):
        dims = dim_index.get(ds.get("stateSpaceID"), {})
        phase_suffix = ds.get("stateSpaceID") in split_ids
        labels = {
            did: _col_name(dim, phase_suffix=phase_suffix)
            for did, dim in dims.items()
        }
        for series in ds.get("series", []):
            index, n_drop = _assemble_wide(
                store,
                index,
                series=series,
                dims=dims,
                labels=labels,
                phase_suffix=phase_suffix,
                ds_method_id=ds.get("methodID"),
                methods=methods,
                meta=meta,
                dataset_id=ds.get("datasetID"),
                system_id=ds.get("systemID"),
                include_uncertainty=include_uncertainty,
                censored=censored,
            )
            dropped += n_drop
    if dropped:
        log.info("dropped %d censored value(s) (censored='drop')", dropped)
    frame = store.to_frame()
    frame.attrs["axes"] = axis_attrs
    if units:
        frame = convert_units(frame, units)
    return frame


def _assemble_wide(
    store: _WideStore,
    index: int,
    *,
    series: dict,
    dims: dict[str, dict],
    labels: dict[str, str],
    phase_suffix: bool,
    ds_method_id: Any,
    methods: dict[Any, Optional[str]],
    meta: dict[str, Any],
    dataset_id: Any,
    system_id: Any,
    include_uncertainty: bool,
    censored: CensoredMode,
) -> tuple[int, int]:
    fixed, cmeta, _ = _series_conditions(series, dims, phase_suffix=phase_suffix)
    series_phase = _as_str(series.get("phase"))
    replicate = series.get("replicateGroup")
    dropped = 0
    ds_method = methods.get(ds_method_id)
    series_id = series.get("seriesID")
    col = store.column
    # Bind the columns we write on every row so the inner loop is a list store.
    c_document = col("documentID")
    c_doi = col("doi")
    c_review = col("reviewStatus")
    c_dataset = col("datasetID")
    c_system = col("systemID")
    c_series = col("seriesID")
    c_point = col("datapointID")
    c_phase = col("phase")
    c_group = col("phaseGroup")
    c_derived = col("derived")
    c_rep = col("replicateGroup")
    c_meta = [(col(key), value) for key, value in cmeta.items()]
    c_method = col("method")
    doc_id = meta.get("documentID")
    doi = meta.get("doi")
    review = meta.get("reviewStatus")
    fixed_cols = [(col(key), value) for key, value in fixed.items()]

    for dp in series.get("datapoint", []):
        i = index
        c_document[i] = doc_id
        c_doi[i] = doi
        c_review[i] = review
        c_dataset[i] = dataset_id
        c_system[i] = system_id
        c_series[i] = series_id
        c_point[i] = dp.get("datapointID")
        c_phase[i] = _as_str(dp.get("observedPhase")) or series_phase
        c_group[i] = dp.get("phaseGroup")
        c_derived[i] = (dp.get("derivationID") or dp.get("derivation")) is not None
        c_rep[i] = replicate
        for bucket, value in c_meta:
            bucket[i] = value
        for bucket, value in fixed_cols:
            bucket[i] = value

        out_methods: set[Optional[str]] = set()
        for slot in ("inputValue", "outputValue"):
            for dv in dp.get(slot, []):
                dim_id = dv.get("dimensionID")
                dim = dims.get(dim_id)
                label = labels.get(dim_id) or dim_id
                limit = dv.get("limitType")
                if limit and _handle_censored(dv, label, censored):
                    dropped += 1
                    continue
                col(label)[i] = dv.get("value")
                if include_uncertainty:
                    sym, lower, upper = _uncertainty_parts(
                        dv.get("uncertainty"), dv.get("value")
                    )
                    if sym is not None:
                        col(f"{label} ±")[i] = sym
                    if lower is not None:
                        col(f"{label} -")[i] = lower
                    if upper is not None:
                        col(f"{label} +")[i] = upper
                if censored == "keep":
                    col(f"{label} limit")[i] = _limit_type(dv)
                if slot == "outputValue":
                    out_methods.add(_effective_method(dim, ds_method_id, methods))

        c_method[i] = next(iter(out_methods)) if len(out_methods) == 1 else ds_method
        index = i + 1
    return index, dropped


def _assemble_long(
    builder: _Columnar,
    *,
    series: dict,
    dims: dict[str, dict],
    labels: dict[str, str],
    phase_suffix: bool,
    ds_method_id: Any,
    methods: dict[Any, Optional[str]],
    meta: dict[str, Any],
    dataset_id: Any,
    system_id: Any,
    include_uncertainty: bool,
    censored: CensoredMode,
) -> int:
    _, cmeta, cond_rows = _series_conditions(series, dims, phase_suffix=phase_suffix)
    series_phase = _as_str(series.get("phase"))
    replicate = series.get("replicateGroup")
    dropped = 0
    ds_method = methods.get(ds_method_id)

    for dp in series.get("datapoint", []):
        base = {
            **meta,
            "datasetID": dataset_id,
            "systemID": system_id,
            "seriesID": series.get("seriesID"),
            "datapointID": dp.get("datapointID"),
            "derived": (dp.get("derivationID") or dp.get("derivation")) is not None,
            "replicateGroup": replicate,
            "phaseGroup": dp.get("phaseGroup"),
            **cmeta,
        }
        point_phase = _as_str(dp.get("observedPhase")) or series_phase

        for cond in cond_rows:
            row = dict(base)
            row.update(cond)
            row["role"] = "condition"
            if row.get("phase") is None:
                row["phase"] = point_phase
            if row.get("method") is None:
                row["method"] = ds_method
            builder.append(row)

        for slot, role in (("inputValue", "input"), ("outputValue", "output")):
            for dv in dp.get(slot, []):
                dim = dims.get(dv.get("dimensionID"))
                label = labels.get(dv.get("dimensionID")) or dv.get("dimensionID")
                if _handle_censored(dv, label, censored):
                    dropped += 1
                    continue
                dim_phase = _as_str((dim or {}).get("phase"))
                unc = (
                    _long_uncertainty(dv.get("uncertainty"), dv.get("value"))
                    if include_uncertainty else {}
                )
                builder.append({
                    **base,
                    "role": role,
                    "quantity": _as_str((dim or {}).get("quantity")) or dv.get("dimensionID"),
                    "applies_to": (dim or {}).get("appliesTo"),
                    "phase": dim_phase or point_phase,
                    "value": dv.get("value"),
                    "unit": _unit_label((dim or {}).get("unit")) or None,
                    "limit_type": _limit_type(dv),
                    "molar_basis": _molar_basis_label(dim),
                    "method": _effective_method(dim, ds_method_id, methods),
                    **unc,
                })
    return dropped


def _coalesce_duplicate_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Merge same-labelled columns left to right, keeping the first position.

    A row that carries a value in more than one of them keeps the first; that
    cannot happen for converted unit columns, whose sources come from
    different Dimensions and therefore different rows.
    """
    merged: dict[str, pd.Series] = {}
    for i, label in enumerate(df.columns):
        column = df.iloc[:, i]
        merged[label] = merged[label].combine_first(column) if label in merged else column
    out = pd.DataFrame(merged, index=df.index)
    out.attrs = dict(df.attrs)
    return out


def convert_units(df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    """Return a copy of *df* with matching columns converted to target units.

    *mapping* maps a quantity name (``"temperature"``), a column stem
    (``"mole_fraction(water)"``), or a source UCUM code (``"K"``) to a target
    unit. Symmetric ``±`` and asymmetric ``-`` / ``+`` siblings are rescaled
    with the same factor (offsets cancel). ``limit`` columns are left untouched.
    """
    out = df.copy()
    rename: dict[str, str] = {}
    for col in list(out.columns):
        if not _is_value_column(col):
            continue
        qname, ucum = col[:-1].split(" [", 1)
        core = _quantity_core(qname)
        base = _quantity_base(qname)
        target = (
            mapping.get(qname)
            or mapping.get(core)
            or mapping.get(base)
            or mapping.get(ucum)
        )
        if not target or not units.compatible(ucum, target):
            continue
        factor = units.scale_factor(ucum, target)
        out[col] = units.convert(out[col], ucum, target)
        new_col = f"{qname} [{target}]"
        rename[col] = new_col
        for suffix in _SIBLING_SUFFIXES:
            sib = f"{col}{suffix}"
            if sib in out.columns:
                out[sib] = out[sib] * factor
                rename[sib] = f"{new_col}{suffix}"
    out = out.rename(columns=rename)
    if out.columns.duplicated().any():
        # Two sources of one quantity in different units (rows of two
        # documents, or two datasets of one) now share a label; each row holds
        # a value in at most one of them, so they coalesce into one column.
        out = _coalesce_duplicate_columns(out)
    axes = out.attrs.get("axes")
    if axes and rename:
        remapped: dict[str, dict] = {}
        for label, info in axes.items():
            new_label = rename.get(label, label)
            if new_label != label and new_label.endswith("]"):
                info = {**info, "unit": new_label[:-1].split(" [", 1)[1] or None}
            remapped[new_label] = info
        out.attrs["axes"] = remapped
    return out


def uncertainty_budget(doc: Any) -> pd.DataFrame:
    """One row per declared :class:`UncertaintyComponent` (v3.3, D7).

    The ``±`` columns of the main table carry the *combined* standard
    uncertainty — what sources report and simple consumers use. This table is
    the budget behind it, and its point is ``correlation_scope``: a POINT
    component averages down over repeats, a SERIES or DATASET one does not.
    ``(name, correlation_scope)`` is the correlation key — the same pair on two
    axes of one dataset is one error source, correlated across both, which is
    what a GLS covariance block or a hierarchical offset needs.
    """
    d = load(doc)
    by_space: dict[Any, list[Any]] = {}
    for ds in d.get("dataset", []):
        by_space.setdefault(ds.get("stateSpaceID"), []).append(ds.get("datasetID"))

    rows: list[dict[str, Any]] = []
    for ss in d.get("stateSpace", []):
        ssid = ss.get("stateSpaceID")
        for role, key in (("input", "inputDimension"), ("output", "outputDimension")):
            for dim in ss.get(key, []) or []:
                for con in dim.get("uncertaintyComponent", []) or []:
                    for dataset_id in by_space.get(ssid) or [None]:
                        rows.append({
                            "documentID": d.get("documentID"),
                            "datasetID": dataset_id,
                            "stateSpaceID": ssid,
                            "dimensionID": dim.get("dimensionID"),
                            "quantity": _as_str(dim.get("quantity")),
                            "applies_to": dim.get("appliesTo"),
                            "unit": _unit_label(dim.get("unit")) or None,
                            "role": role,
                            "name": con.get("name"),
                            "value": con.get("value"),
                            "relative_value": con.get("relativeValue"),
                            "type": _as_str(con.get("type")),
                            "evaluation_type": _as_str(con.get("evaluationType")),
                            "correlation_scope": _as_str(con.get("correlationScope")),
                            "description": con.get("description"),
                        })
    return pd.DataFrame(rows, columns=list(_BUDGET_COLUMNS))


def _convert_long_units(df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    """Convert a long-format table using the same *mapping* keys as :func:`convert_units`."""
    if df.empty or "quantity" not in df.columns:
        return df
    out = df.copy()
    for idx, row in out.iterrows():
        quantity = row.get("quantity")
        ucum = row.get("unit")
        if not quantity or not ucum:
            continue
        applies = row.get("applies_to")
        stem = f"{quantity}({applies})" if applies else str(quantity)
        target = mapping.get(stem) or mapping.get(str(quantity)) or mapping.get(ucum)
        if not target or not units.compatible(ucum, target):
            continue
        factor = units.scale_factor(ucum, target)
        out.at[idx, "value"] = units.convert(row["value"], ucum, target)
        out.at[idx, "unit"] = target
        for col in ("uncertainty", "uncertainty_lower", "uncertainty_upper"):
            # uncertainty_relative is dimensionless: it does not rescale.
            if col in out.columns and row.get(col) is not None:
                out.at[idx, col] = row[col] * factor
    return out
