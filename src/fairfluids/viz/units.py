"""
Unit conversion for FAIRFluids values, backed by QUDT conversion factors.

Every unit in ``semantics/qudt_units.json`` (generated from QUDT by
``semantics/gen_units.py``) carries a multiplier ``m`` and offset ``o`` to its SI
base (``si = value * m + o``) plus a dimension vector ``d``. Converting between
two units of the *same* dimension is then::

    value_to = (value_from * m_from + o_from - o_to) / m_to

which handles both scale (Pa.s ↔ mPa.s) and affine (K ↔ °C) conversions, and
works elementwise on scalars, lists, numpy arrays and pandas Series.

Units are named by their UCUM code (``"K"``, ``"Pa.s"``, ``"kg/m3"``); a few
convenience aliases (``"°C"``, ``"cP"`` …) are accepted too.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Mapping, Optional

_TABLE_PATH = Path(__file__).resolve().parents[1] / "semantics" / "qudt_units.json"
_UNITS: dict[str, dict] = json.loads(_TABLE_PATH.read_text(encoding="utf-8"))["units"]

# Friendly spellings -> canonical UCUM code present in the table.
_ALIASES: dict[str, str] = {
    "°C": "Cel",
    "degC": "Cel",
    "C": "Cel",
    "celsius": "Cel",
    "mPas": "mPa.s",
    "cP": "mPa.s",        # 1 cP = 1 mPa.s exactly
    "cp": "mPa.s",
    "Pas": "Pa.s",
    "K-1": "/K",
}


class IncompatibleUnitsError(ValueError):
    """Raised when two units have different physical dimensions."""


def _resolve(code: str) -> tuple[str, dict]:
    key = _ALIASES.get(code, code)
    entry = _UNITS.get(key)
    if entry is None:
        raise KeyError(f"unknown unit {code!r} (no QUDT ucumCode match)")
    return key, entry


def known(code: str) -> bool:
    """True if *code* (or an alias) resolves to a QUDT unit."""
    return _ALIASES.get(code, code) in _UNITS


def compatible(a: str, b: str) -> bool:
    """True if *a* and *b* are convertible (same physical dimension)."""
    try:
        return _resolve(a)[1]["d"] == _resolve(b)[1]["d"]
    except KeyError:
        return False


def scale_factor(from_unit: str, to_unit: str) -> float:
    """Pure multiplicative factor ``m_from / m_to`` (for scaling uncertainties)."""
    _, ea = _resolve(from_unit)
    _, eb = _resolve(to_unit)
    if ea["d"] != eb["d"]:
        raise IncompatibleUnitsError(f"{from_unit!r} and {to_unit!r} differ in dimension")
    return ea["m"] / eb["m"]


def convert(value: Any, from_unit: str, to_unit: str) -> Any:
    """Convert *value* from *from_unit* to *to_unit* (scalar or array-like).

    Raises :class:`IncompatibleUnitsError` if the units differ in dimension and
    :class:`KeyError` if a unit is unknown.
    """
    _, ea = _resolve(from_unit)
    _, eb = _resolve(to_unit)
    if ea["d"] != eb["d"]:
        raise IncompatibleUnitsError(
            f"cannot convert {from_unit!r} (dim {ea['d']}) to {to_unit!r} (dim {eb['d']})"
        )
    return (value * ea["m"] + ea["o"] - eb["o"]) / eb["m"]


# ---------------------------------------------------------------------------
# Canonicalisation: one target unit per QuantityKind
# ---------------------------------------------------------------------------
#
# Different documents report the same quantity in different units (pressure in
# ``kPa`` here, ``Pa`` there; viscosity in ``mPa.s`` vs ``Pa.s``). Concatenating
# them for a database or a multi-document analysis is only safe once every value
# of a given quantity lives in *one* unit. ``canonicalize_units`` does exactly
# that, driven by the table below.
#
# The table is coherent SI by default (every target has multiplier ``m == 1`` in
# ``qudt_units.json``), but it is a plain dict you can override per call
# (``table={"viscosity": "mPa.s"}``) or globally (mutate ``CANONICAL_UNITS``).
# Quantities absent from the table are left untouched, so adding a new quantity
# is a one-line change here and nowhere else.

CANONICAL_UNITS: dict[str, str] = {
    "temperature": "K",
    "pressure": "Pa",
    "density": "kg/m3",
    "mass_concentration": "kg/m3",
    "viscosity": "Pa.s",
    "dynamic_viscosity": "Pa.s",
    "kinematic_viscosity": "m2/s",
    "speed_of_sound": "m/s",
    "molality": "mol/kg",
    "molar_concentration": "mol/m3",
    "molar_volume": "m3/mol",
    "excess_molar_volume": "m3/mol",
    "surface_tension": "N/m",
    "thermal_expansion": "/K",
    # Dimensionless quantities — no conversion, but listed so the label is tidy.
    "mole_fraction": "1",
    "mass_fraction": "1",
    "volume_fraction": "1",
    "refractive_index": "1",
}

# Pristine snapshot so a notebook can always get back to the SI defaults after
# experimenting with :func:`set_canonical_units`.
_DEFAULT_CANONICAL_UNITS: dict[str, str] = dict(CANONICAL_UNITS)


def canonical_unit(
    quantity: Optional[str], *, table: Optional[Mapping[str, str]] = None
) -> Optional[str]:
    """Target UCUM code for a QuantityKind, or ``None`` if it isn't canonicalised."""
    tbl = CANONICAL_UNITS if table is None else table
    return tbl.get((quantity or "").strip().lower())


def set_canonical_units(
    mapping: Optional[Mapping[str, str]] = None, **overrides: str
) -> dict[str, str]:
    """Adjust the global canonical table in place and return it (notebook-friendly).

    The one-liner for a notebook that wants every default-on pipeline
    (:func:`analysis.resolve.resolve`, ``BayesianDataset.from_documents`` …) to
    target different units — no need to thread ``table=`` everywhere::

        from fairfluids.viz.units import set_canonical_units
        set_canonical_units(viscosity="mPa.s", pressure="kPa")   # kwargs, or
        set_canonical_units({"viscosity": "mPa.s"})              # a dict

    Keys are QuantityKinds, values UCUM codes; an unknown code raises
    :class:`KeyError` early so a typo fails loudly rather than silently skipping.
    Updates the *existing* dict object (every importer sees the change). Call
    :func:`reset_canonical_units` to restore the SI defaults.
    """
    merged = {**(mapping or {}), **overrides}
    for quantity, code in merged.items():
        if not known(code):
            raise KeyError(
                f"canonical unit {code!r} for {quantity!r} is not a known UCUM code"
            )
        CANONICAL_UNITS[quantity.strip().lower()] = code
    return CANONICAL_UNITS


def reset_canonical_units() -> dict[str, str]:
    """Restore :data:`CANONICAL_UNITS` to the built-in SI defaults; return it."""
    CANONICAL_UNITS.clear()
    CANONICAL_UNITS.update(_DEFAULT_CANONICAL_UNITS)
    return CANONICAL_UNITS


def _load_doc(doc: Any) -> dict:
    """Return a fresh JSON-LD dict from a model / dict / path (never aliases input)."""
    if hasattr(doc, "model_dump"):  # a pydantic FAIRFluidsDocument
        return doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(doc, (str, Path)):
        return json.loads(Path(doc).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        return copy.deepcopy(doc)
    raise TypeError(f"Unsupported document type: {type(doc)!r}")


def _convert_value(value: Any, src: Optional[str], tgt: Optional[str]) -> Any:
    """Affine-convert a value, or return it unchanged if that isn't possible.

    Defensive by design: an unknown, missing, incompatible or already-matching
    unit is a no-op rather than an error, which is what makes canonicalisation
    idempotent (a second pass finds everything already at ``tgt``).
    """
    if value is None or not src or not tgt or src == tgt:
        return value
    try:
        if not compatible(src, tgt):
            return value
        return convert(value, src, tgt)
    except (KeyError, IncompatibleUnitsError):
        return value


def _rescale_uncertainty(unc: Optional[dict], src: Optional[str], tgt: Optional[str]) -> None:
    """Rescale an ``uncertainty`` dict in place (offsets cancel for spreads)."""
    if not unc or unc.get("value") is None or not src or not tgt or src == tgt:
        return
    try:
        if compatible(src, tgt):
            unc["value"] = unc["value"] * scale_factor(src, tgt)
    except (KeyError, IncompatibleUnitsError):
        pass


def _retag_unit(unit: Optional[dict], ucum: str) -> None:
    """Rewrite a ``UnitDefinition`` dict's code/name to the canonical unit."""
    if unit is None:
        return
    unit["ucumCode"] = ucum
    # The old ``name`` (e.g. "kilopascal") would now be a lie; keep it honest.
    unit["name"] = ucum


def canonicalize_document(
    doc: Any, *, table: Optional[Mapping[str, str]] = None
) -> dict:
    """Return a copy of *doc* with every dimensioned value in its canonical unit.

    Walks the ``stateSpace`` dimensions, the per-series ``condition``s and every
    ``DataPoint`` input/output value (with uncertainties), converting each to the
    unit given by *table* (defaults to :data:`CANONICAL_UNITS`) for its quantity.
    Dimension and condition ``unit`` tags are rewritten to match.

    The input is never mutated. The operation is **idempotent** — running it on an
    already-canonical document is a no-op — so it is safe to call on the DB-ingest
    path *and* again before analysis without double-converting or raising.

    Composition entries (mole/mass fractions, molality inside a ``Composition``)
    are left untouched; those are normalised by :mod:`fairfluids.core.composition`.
    """
    d = _load_doc(doc)

    # Per state space: dimensionID -> (source_unit, target_unit). DataPoint values
    # only reference a dimensionID, so we resolve their unit through this map.
    space_targets: dict[str, dict[str, tuple[Optional[str], Optional[str]]]] = {}
    for ss in d.get("stateSpace", []):
        dim_map: dict[str, tuple[Optional[str], Optional[str]]] = {}
        for dim in ss.get("inputDimension", []) + ss.get("outputDimension", []):
            src = (dim.get("unit") or {}).get("ucumCode")
            tgt = canonical_unit(dim.get("quantity"), table=table)
            dim_map[dim.get("dimensionID")] = (src, tgt)
            if tgt and src != tgt and compatible(src or "", tgt):
                _retag_unit(dim.get("unit"), tgt)
        space_targets[ss.get("stateSpaceID")] = dim_map

    for ds in d.get("dataset", []):
        dim_map = space_targets.get(ds.get("stateSpaceID"), {})
        for series in ds.get("series", []):
            for cond in series.get("condition", []):
                if cond.get("composition") is not None:
                    continue  # composition basis handled elsewhere
                # A condition carries its own unit; fall back to its dimension's.
                src = (cond.get("unit") or {}).get("ucumCode")
                if src is None:
                    src = dim_map.get(cond.get("dimensionID"), (None, None))[0]
                tgt = canonical_unit(cond.get("quantity"), table=table)
                if tgt is None:
                    tgt = dim_map.get(cond.get("dimensionID"), (None, None))[1]
                if cond.get("value") is not None:
                    cond["value"] = _convert_value(cond["value"], src, tgt)
                _rescale_uncertainty(cond.get("uncertainty"), src, tgt)
                if tgt and src != tgt and compatible(src or "", tgt):
                    _retag_unit(cond.get("unit"), tgt)

            for dp in series.get("datapoint", []):
                for slot in ("inputValue", "outputValue"):
                    for dv in dp.get(slot, []):
                        src, tgt = dim_map.get(dv.get("dimensionID"), (None, None))
                        if dv.get("value") is not None:
                            dv["value"] = _convert_value(dv["value"], src, tgt)
                        _rescale_uncertainty(dv.get("uncertainty"), src, tgt)

    return d


def _canonicalize_dataframe(df: Any, *, table: Optional[Mapping[str, str]] = None) -> Any:
    """Canonicalise a tidy DataFrame whose columns are labelled ``"quantity [ucum]"``.

    Builds a per-column ``{ucum -> canonical}`` mapping and delegates to
    :func:`viz.convert_units`, so it shares the plotting path's conversion and is
    likewise idempotent (a second call finds every column already canonical).
    """
    from .dataframe import convert_units  # local: convert_units lives next to to_dataframe

    mapping: dict[str, str] = {}
    for col in df.columns:
        if not isinstance(col, str) or col.endswith((" ±", " -", " +", " limit", "±")):
            continue
        if " [" not in col or not col.endswith("]"):
            continue
        qname, ucum = col[:-1].split(" [", 1)
        base = qname.split("(", 1)[0].strip()
        tgt = canonical_unit(base, table=table)
        if tgt and compatible(ucum, tgt):
            mapping[ucum] = tgt
    return convert_units(df, mapping) if mapping else df.copy()


def canonicalize_units(obj: Any, *, table: Optional[Mapping[str, str]] = None) -> Any:
    """Normalise every value to one unit per quantity — for documents *and* frames.

    The single entry point shared by DB ingest, analysis and plotting:

    * a **document** (``FAIRFluidsDocument`` / dict / JSON path) → a canonicalised
      copy (see :func:`canonicalize_document`);
    * a **``pandas.DataFrame``** with ``"quantity [ucum]"`` columns → a copy with
      each column converted to its canonical unit.

    *table* overrides the default SI targets per quantity, e.g.
    ``canonicalize_units(df, table={"viscosity": "mPa.s"})``. Idempotent in both
    cases, so calling it twice never raises.
    """
    if hasattr(obj, "columns") and hasattr(obj, "rename"):  # duck-typed DataFrame
        return _canonicalize_dataframe(obj, table=table)
    return canonicalize_document(obj, table=table)


__all__ = [
    "convert",
    "compatible",
    "known",
    "scale_factor",
    "IncompatibleUnitsError",
    "CANONICAL_UNITS",
    "canonical_unit",
    "set_canonical_units",
    "reset_canonical_units",
    "canonicalize_document",
    "canonicalize_units",
]
