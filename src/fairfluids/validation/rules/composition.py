"""L3 — composition semantics (CMP00x).

The simplex invariant (fractions sum to 1, R2.3) is the star rule. It is
*closure-aware*: a ``Composition`` marked with a non-COMPLETE
:class:`CompositionClosure` (or a varying scalar composition the ingest could
not close) is expected to sum to less than one, and that is reported as INFO,
not ERROR (see ``docs/rules-and-best-practices.md`` R2.x and the closure
decision in ``docs/validator-architecture.md``).

Two encodings carry a composition:

* the **object form** — a ``Composition`` on a ``Condition`` (fixed for the
  series), which carries the stored ``closure`` marker;
* the **scalar form** — per-component ``mole/mass/volume_fraction`` conditions
  (fixed) and input values (varying), whose closure is computed *per state*
  (per DataPoint) because it has no stored marker.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterator, Optional

from fairfluids.core.precision import rounding_budget
from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule

# Simplex fractions: these — and only these — must sum to 1. Component-specific
# non-fraction measures (molality, molar/mass concentration, partial pressure)
# do NOT close to 1 and are excluded. The quantity value doubles as the
# CompositionType value ("mole_fraction" etc.).
_FRACTIONS = frozenset({"mole_fraction", "mass_fraction", "volume_fraction"})
_COMPLETE = {None, "complete"}


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iter_composition_objects(doc: dict) -> Iterator[tuple[str, dict, Optional[str]]]:
    """Yield (path, composition, systemID) for every Composition object."""
    for di, ds in enumerate(doc.get("dataset", []) or []):
        sysid = ds.get("systemID")
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                comp = cond.get("composition")
                if isinstance(comp, dict):
                    path = json_pointer(
                        "dataset", di, "series", si, "condition", ci, "composition"
                    )
                    yield path, comp, sysid


# ---------------------------------------------------------------------------
# CMP001 — sum ~ 1 (closure-aware), both encodings
# ---------------------------------------------------------------------------


@rule("CMP001", level=3, severity=Severity.ERROR)
def cmp001_sum_to_one(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    issues: list[Issue] = []
    _check_object_form(doc, cfg, issues)
    _check_scalar_form(doc, idx, cfg, issues)
    return issues


def _check_object_form(doc: dict, cfg: Config, issues: list[Issue]) -> None:
    floor = cfg.composition_tol
    for path, comp, _sysid in _iter_composition_objects(doc):
        entries = comp.get("entry", []) or []
        if not entries:
            continue
        vals = [_num(e.get("value")) or 0.0 for e in entries]
        total = sum(vals)
        tol = rounding_budget(vals, floor)  # tolerance from reported precision
        closure = comp.get("closure")
        ctx = {"sum": total, "tol": tol, "closure": closure}

        if total > 1 + tol:
            # The hard invariant — always an error, whatever the marker.
            issues.append(
                Issue("CMP001", Severity.ERROR, path,
                      f"composition sums to {total:.6g} > 1", ctx)
            )
        elif closure in _COMPLETE:
            if abs(total - 1.0) > tol:
                issues.append(
                    Issue("CMP001", cfg.severity_for("CMP001", Severity.ERROR), path,
                          f"composition sums to {total:.6g}, expected 1 "
                          f"(closure={closure or 'complete'})", ctx)
                )
        else:  # marked intentionally partial
            if abs(total - 1.0) <= tol:
                issues.append(
                    Issue("CMP001", cfg.severity_for("CMP001", Severity.WARNING), path,
                          f"composition marked {closure!r} but sums to 1", ctx)
                )
            else:
                issues.append(
                    Issue("CMP001", Severity.INFO, path,
                          f"composition intentionally partial ({closure}), "
                          f"sums to {total:.6g}", ctx)
                )


def _check_scalar_form(doc: dict, idx: Indexes, cfg: Config, issues: list[Issue]) -> None:
    """Scalar fraction closure, computed per state (per DataPoint).

    No stored marker exists for this form, so a sum below one is WARNING
    (advisory) rather than INFO — the validator cannot tell an intended partial
    from a defective one.
    """
    floor = cfg.composition_tol
    for di, ds in enumerate(doc.get("dataset", []) or []):
        ssid = ds.get("stateSpaceID")
        for si, series in enumerate(ds.get("series", []) or []):
            sbase = json_pointer("dataset", di, "series", si)

            # Fixed fraction conditions: {ctype: {compound: value}}.
            fixed: dict[str, dict[str, float]] = defaultdict(dict)
            for cond in series.get("condition", []) or []:
                q = cond.get("quantity")
                if q in _FRACTIONS and cond.get("composition") is None:
                    v = _num(cond.get("value"))
                    if v is not None:
                        fixed[q][cond.get("appliesTo")] = v

            # Which input dimensions are varying fractions?
            varying_dims = {
                dimid: dim
                for dimid, dim in idx.dimensions.get(ssid, {}).items()
                if dim.get("quantity") in _FRACTIONS
                and idx.dimension_role.get((ssid, dimid)) == "input"
            }

            if not fixed and not varying_dims:
                continue

            if not varying_dims:
                # Static composition — one state, check the fixed sum once.
                _emit_scalar(fixed, {}, sbase, floor, cfg, issues)
                continue

            for pi, dp in enumerate(series.get("datapoint", []) or []):
                point: dict[str, dict[str, float]] = defaultdict(dict)
                for dv in dp.get("inputValue", []) or []:
                    dim = varying_dims.get(dv.get("dimensionID"))
                    if dim is None:
                        continue
                    v = _num(dv.get("value"))
                    if v is not None:
                        point[dim.get("quantity")][dim.get("appliesTo")] = v
                _emit_scalar(fixed, point, sbase + json_pointer("datapoint", pi), floor, cfg, issues)


def _emit_scalar(fixed, point, path, floor, cfg, issues) -> None:
    ctypes = set(fixed) | set(point)
    for ctype in ctypes:
        merged = dict(fixed.get(ctype, {}))
        merged.update(point.get(ctype, {}))
        total = sum(merged.values())
        tol = rounding_budget(merged.values(), floor)  # tolerance from reported precision
        ctx = {"sum": total, "tol": tol, "type": ctype, "form": "scalar"}
        if total > 1 + tol:
            issues.append(
                Issue("CMP001", Severity.ERROR, path,
                      f"scalar {ctype} composition sums to {total:.6g} > 1", ctx)
            )
        elif total < 1 - tol:
            issues.append(
                Issue("CMP001", cfg.severity_for("CMP001", Severity.WARNING), path,
                      f"scalar {ctype} composition sums to {total:.6g} < 1 "
                      f"(no closure marker)", ctx)
            )


# ---------------------------------------------------------------------------
# CMP002 / CMP003 / CMP004 — object-form structural invariants
# ---------------------------------------------------------------------------


@rule("CMP002", level=3, severity=Severity.ERROR)
def cmp002_entries_positive(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Every entry value MUST be > 0; absence encodes zero (R2.1, R2.2)."""
    sev = cfg.severity_for("CMP002", Severity.ERROR)
    issues: list[Issue] = []
    for path, comp, _ in _iter_composition_objects(doc):
        for ei, entry in enumerate(comp.get("entry", []) or []):
            v = _num(entry.get("value"))
            if v is None or v <= 0:
                issues.append(
                    Issue(
                        "CMP002",
                        sev,
                        path + json_pointer("entry", ei, "value"),
                        f"composition entry value must be > 0, got {entry.get('value')!r}",
                        {"value": entry.get("value"), "compoundID": entry.get("compoundID")},
                    )
                )
    return issues


@rule("CMP003", level=3, severity=Severity.ERROR)
def cmp003_single_type(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A non-empty Composition declares exactly one valid CompositionType (R2.4)."""
    sev = cfg.severity_for("CMP003", Severity.ERROR)
    issues: list[Issue] = []
    for path, comp, _ in _iter_composition_objects(doc):
        if not (comp.get("entry") or []):
            continue
        ctype = comp.get("type")
        if ctype not in _FRACTIONS:
            issues.append(
                Issue(
                    "CMP003",
                    sev,
                    path + json_pointer("type"),
                    f"composition type must be one of {sorted(_FRACTIONS)}, got {ctype!r}",
                    {"type": ctype},
                )
            )
    return issues


@rule("CMP005", level=3, severity=Severity.WARNING)
def cmp005_one_system_one_mixture(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """One System should describe one mixture, not a family of them (R2.5).

    CMP004 guards one direction — a composition may not name a compound outside
    its system. This is the other, and it is how a table of several mixtures
    goes wrong: three eutectic solvents (betcl/ga, betcl/meg, betcl/gly) filed
    under one system over all four compounds passes every other rule, including
    "each component occurs somewhere", while claiming in the one field that says
    what was measured a quaternary mixture nobody prepared.

    What separates that from legitimate modelling is not which compounds occur
    but *how the samples' memberships relate*. Leaving a component out of some
    samples is fine — absence encodes zero, and a ternary study whose samples
    are sometimes binary has memberships that nest: {water, glycerol} ⊂
    {water, glycerol, chcl}. Two memberships that are **incomparable** — neither
    contained in the other — are not one mixture measured at different amounts.
    They are different mixtures, and the schema has a place for that: a System
    each, referenced by ``DataSet.systemID``.

    A warning rather than an error: it is a modelling judgement, and a document
    that never recorded composition has nothing to judge.
    """
    sev = cfg.severity_for("CMP005", Severity.WARNING)
    memberships: dict[Optional[str], list[frozenset[str]]] = defaultdict(list)
    for _, comp, sysid in _iter_composition_objects(doc):
        members = frozenset(
            e["compoundID"]
            for e in comp.get("entry", []) or []
            if e.get("compoundID") is not None
        )
        if members and members not in memberships[sysid]:
            memberships[sysid].append(members)

    issues: list[Issue] = []
    for si, system in enumerate(doc.get("system", []) or []):
        sysid = system.get("systemID")
        distinct = memberships.get(sysid, [])
        incomparable = [
            (a, b)
            for i, a in enumerate(distinct)
            for b in distinct[i + 1 :]
            if not (a <= b or b <= a)
        ]
        if not incomparable:
            continue
        a, b = incomparable[0]
        issues.append(
            Issue(
                "CMP005",
                sev,
                json_pointer("system", si),
                f"system {sysid!r} is measured on mixtures of different composition "
                f"({sorted(a)} and {sorted(b)}, neither contained in the other), so it "
                f"describes {len(distinct)} mixtures rather than one. Give each its own "
                "System and point the DataSets at them.",
                {
                    "systemID": sysid,
                    "memberships": [sorted(m) for m in distinct],
                },
            )
        )
    return issues


@rule("CMP004", level=3, severity=Severity.ERROR)
def cmp004_compound_in_system(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Each entry ``compoundID`` is a component of the Series' system (R2.5)."""
    sev = cfg.severity_for("CMP004", Severity.ERROR)
    issues: list[Issue] = []
    for path, comp, sysid in _iter_composition_objects(doc):
        components = idx.components_of(sysid)
        for ei, entry in enumerate(comp.get("entry", []) or []):
            cpid = entry.get("compoundID")
            if cpid is not None and cpid not in components:
                issues.append(
                    Issue(
                        "CMP004",
                        sev,
                        path + json_pointer("entry", ei, "compoundID"),
                        f"composition compound {cpid!r} is not a component of "
                        f"system {sysid!r}",
                        {"compoundID": cpid, "systemID": sysid},
                    )
                )
    return issues
