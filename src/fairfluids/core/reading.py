"""How a document's values are read — shared by every reader of a document.

Three readers turn a document into rows: ``viz.to_dataframe`` (tidy view),
``analysis.resolve`` (semantic series view, feeds ``fit_resolved`` and the
Bayesian stack) and ``analysis.extract`` (feeds ``fit_documents``). Each used to
implement the same decisions on its own, and they disagreed:

* a censored value (``limitType`` upper/lower bound) was dropped by two of them
  and fitted as exact by the third;
* a ``relativeValue`` or asymmetric uncertainty reached only one of them;
* the vapour and liquid mole fraction of a phase-split state space collapsed
  onto one key in one of them;
* composition reported on the DataPoint was read by two and replaced by 0.0 in
  the third.

The decisions live here now, once, and ``tests/test_reader_conformance.py``
puts the same documents through all three readers and compares the answers.
Everything is plain dict access — no pandas, base runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator, Optional

__all__ = [
    "CENSORED",
    "PointValue",
    "UncertaintyParts",
    "as_str",
    "dimension_index",
    "is_censored",
    "limit_type",
    "mole_fractions",
    "phase_split_state_spaces",
    "point_values",
    "system_compounds",
    "uncertainty_parts",
]

#: ``limitType`` values that bound a value rather than state it. The spec:
#: bounded values MUST NOT be consumed as exact.
CENSORED = frozenset({"upper_bound", "lower_bound"})

_MOLE_FRACTION = "mole_fraction"


def as_str(value: Any) -> Optional[str]:
    """An enum member or a string, as its string value (``None`` stays ``None``)."""
    if value is None:
        return None
    if hasattr(value, "value") and not isinstance(value, (str, bytes)):
        value = value.value
    text = str(value)
    return text or None


def limit_type(dv: dict) -> str:
    return as_str(dv.get("limitType")) or "exact"


def is_censored(dv: dict) -> bool:
    """True for an upper/lower bound — never to be read as an exact value."""
    return limit_type(dv) in CENSORED


@dataclass(frozen=True)
class UncertaintyParts:
    """An Uncertainty as magnitudes in the value's unit.

    ``symmetric`` is set for a ±u (a ``relativeValue`` converted to u_r·|x|);
    ``lower``/``upper`` for an asymmetric interval. Never both.
    """

    symmetric: Optional[float] = None
    lower: Optional[float] = None
    upper: Optional[float] = None
    relative: Optional[float] = None  # as reported, when it was relative

    @property
    def standard(self) -> Optional[float]:
        """The one number a weighted fit can use: ±u, or ``None`` when the
        source gave an asymmetric interval (no single standard uncertainty)."""
        return self.symmetric


def uncertainty_parts(unc: Optional[dict], measured: Any = None) -> UncertaintyParts:
    """Read an Uncertainty object (v3.3: absolute, relative, or asymmetric)."""
    if not unc:
        return UncertaintyParts()
    lower, upper = unc.get("lowerValue"), unc.get("upperValue")
    relative = unc.get("relativeValue")
    if lower is not None or upper is not None:
        return UncertaintyParts(
            lower=None if lower is None else float(lower),
            upper=None if upper is None else float(upper),
        )
    value = unc.get("value")
    if value is not None:
        return UncertaintyParts(symmetric=float(value))
    if relative is not None and measured is not None:
        try:
            return UncertaintyParts(
                symmetric=abs(float(relative) * float(measured)), relative=float(relative)
            )
        except (TypeError, ValueError):
            return UncertaintyParts()
    return UncertaintyParts()


def dimension_index(doc: dict) -> dict[Any, dict[str, tuple[dict, str]]]:
    """``{stateSpaceID: {dimensionID: (dimension, "input" | "output")}}``."""
    index: dict[Any, dict[str, tuple[dict, str]]] = {}
    for ss in doc.get("stateSpace", []) or []:
        dims: dict[str, tuple[dict, str]] = {}
        for role, key in (("input", "inputDimension"), ("output", "outputDimension")):
            for dim in ss.get(key, []) or []:
                if isinstance(dim, dict) and dim.get("dimensionID"):
                    dims[dim["dimensionID"]] = (dim, role)
        index[ss.get("stateSpaceID")] = dims
    return index


def system_compounds(doc: dict) -> dict[Any, list[str]]:
    """``{systemID: [compoundID, …]}`` in component order."""
    return {
        sys.get("systemID"): [
            c["compoundID"] for c in sys.get("component", []) or [] if c.get("compoundID")
        ]
        for sys in doc.get("system", []) or []
    }


def phase_split_state_spaces(doc_or_spaces: Any) -> set[str]:
    """StateSpaces where two dimensions share quantity and compound but differ
    in phase — the z/x/y of a VLE set. Readers must keep their phase in the key
    there, or the liquid and vapour mole fraction become one column."""
    spaces = (
        doc_or_spaces.get("stateSpace", []) if isinstance(doc_or_spaces, dict) else doc_or_spaces
    )
    split: set[str] = set()
    for ss in spaces or []:
        seen: dict[tuple[Any, Any], set[Optional[str]]] = {}
        for dim in (ss.get("inputDimension", []) or []) + (ss.get("outputDimension", []) or []):
            key = (as_str(dim.get("quantity")), dim.get("appliesTo"))
            seen.setdefault(key, set()).add(as_str(dim.get("phase")))
        if any(len(phases) > 1 for phases in seen.values()):
            sid = ss.get("stateSpaceID")
            if sid is not None:
                split.add(sid)
    return split


@dataclass(frozen=True)
class PointValue:
    """One DimensionValue of a DataPoint, with the decisions applied."""

    dimension_id: str
    role: str  # "input" | "output"
    value: float
    censored: bool
    limit_type: str
    uncertainty: UncertaintyParts
    derivation_id: Optional[str]


def point_values(dp: dict) -> Iterator[PointValue]:
    """Every numeric value of a DataPoint, censored ones flagged (not dropped:
    whether to drop, keep or refuse them is the caller's documented choice)."""
    for role, slot in (("input", "inputValue"), ("output", "outputValue")):
        for dv in dp.get(slot, []) or []:
            if not isinstance(dv, dict):
                continue
            dim_id, raw = dv.get("dimensionID"), dv.get("value")
            if dim_id is None or raw is None:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            yield PointValue(
                dimension_id=dim_id,
                role=role,
                value=value,
                censored=is_censored(dv),
                limit_type=limit_type(dv),
                uncertainty=uncertainty_parts(dv.get("uncertainty"), value),
                derivation_id=dv.get("derivationID"),
            )


def mole_fractions(
    series: dict,
    dp: Optional[dict],
    dims: dict[str, tuple[dict, str]],
    compounds: list[str],
) -> dict[str, float]:
    """The mole fractions that hold at one DataPoint.

    Fixed composition (a Composition object, or scalar ``mole_fraction``
    conditions) is overlaid by mole fractions the DataPoint itself reports as
    input values of a single-phase axis. Exactly one unreported compound is
    completed as ``1 − Σ``; otherwise unreported compounds are absent (0.0).
    A phase-qualified fraction (the vapour ``y``) is an observation of another
    phase, not the sample's composition, and is not mixed in — whether it is a
    per-point axis or a fixed ``Composition`` with a ``phase``.
    """
    reported: dict[str, float] = {}
    for cond in series.get("condition", []) or []:
        comp = cond.get("composition")
        if isinstance(comp, dict):
            if (as_str(comp.get("type")) or _MOLE_FRACTION) != _MOLE_FRACTION:
                continue
            if comp.get("phase") is not None:
                continue
            for e in comp.get("entry", []) or []:
                if e.get("compoundID") and e.get("value") is not None:
                    reported[e["compoundID"]] = float(e["value"])
        elif (
            as_str(cond.get("quantity")) == _MOLE_FRACTION
            and cond.get("appliesTo")
            and cond.get("value") is not None
        ):
            reported[cond["appliesTo"]] = float(cond["value"])
    if dp is not None:
        for pv in point_values(dp):
            dim, _role = dims.get(pv.dimension_id, ({}, ""))
            if (
                pv.role == "input"
                and not pv.censored
                and as_str(dim.get("quantity")) == _MOLE_FRACTION
                and dim.get("appliesTo")
                and dim.get("phase") is None
            ):
                reported[dim["appliesTo"]] = pv.value
    out = {c: reported.get(c, 0.0) for c in compounds}
    missing = [c for c in compounds if c not in reported]
    if len(missing) == 1:
        out[missing[0]] = max(0.0, 1.0 - sum(reported.get(c, 0.0) for c in compounds))
    return out
