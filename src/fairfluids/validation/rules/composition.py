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

from fairfluids.core.lib import CompositionClosure, CompositionType, WaterBasis
from fairfluids.core.precision import rounding_budget
from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule

# Simplex fractions: these — and only these — must sum to 1. Component-specific
# non-fraction measures (molality, molar/mass concentration, partial pressure)
# do NOT close to 1 and are excluded. The quantity value doubles as the
# CompositionType value ("mole_fraction" etc.).
_FRACTIONS = frozenset(t.value for t in CompositionType)
_COMPLETE = {None, CompositionClosure.COMPLETE.value}


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iter_composition_objects(
    doc: dict, idx: Indexes
) -> Iterator[tuple[str, dict, Optional[str]]]:
    """Yield (path, composition, systemID) for every Composition object —
    wherever the model allows one (core.walk), not only under a Series."""
    for node in idx.nodes_of("Composition"):
        dataset = node.nearest("DataSet")
        yield node.pointer, node.value, (dataset.value.get("systemID") if dataset else None)


# ---------------------------------------------------------------------------
# CMP001 — sum ~ 1 (closure-aware), both encodings
# ---------------------------------------------------------------------------


@rule("CMP001", level=3, severity=Severity.ERROR)
def cmp001_sum_to_one(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    issues: list[Issue] = []
    _check_object_form(doc, idx, cfg, issues)
    _check_scalar_form(doc, idx, cfg, issues)
    return issues


def _check_object_form(doc: dict, idx: Indexes, cfg: Config, issues: list[Issue]) -> None:
    floor = cfg.composition_tol
    for path, comp, _sysid in _iter_composition_objects(doc, idx):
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
    for path, comp, _ in _iter_composition_objects(doc, idx):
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
    for path, comp, _ in _iter_composition_objects(doc, idx):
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


@rule("CMP008", level=3, severity=Severity.ERROR)
def cmp008_stored_as_mole_fraction(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A stored Composition is a mole fraction (R2.7).

    Mole fraction is the one normalisation target. A mass or volume fraction
    is the *source* of a composition and belongs in the entries'
    ``sourceBasis``/``sourceValue``; stored as the Composition's type it makes
    two documents of the same mixture incomparable. An invalid type is left to
    CMP003, so a document is not told twice.
    """
    sev = cfg.severity_for("CMP008", Severity.ERROR)
    issues: list[Issue] = []
    for path, comp, _ in _iter_composition_objects(doc, idx):
        if not (comp.get("entry") or []):
            continue
        ctype = comp.get("type")
        if ctype in _FRACTIONS and ctype != "mole_fraction":
            issues.append(
                Issue(
                    "CMP008",
                    sev,
                    path + json_pointer("type"),
                    f"composition is stored as {ctype!r}; store mole fractions and keep "
                    "the reported value in the entries' sourceBasis/sourceValue",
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
    {water, glycerol, chcl}.

    The test is whether some **measured** mixture contains all the others. A
    ternary study that also measures its binary edges — {LiCl, water},
    {ZnCl2, water} and {LiCl, ZnCl2, water} — has pairwise *incomparable*
    memberships, yet the ternary contains them all: the binaries are its edges,
    one mixture sampled across its composition simplex. The three eutectic
    solvents have no such maximum, because the mixture over all four compounds
    was never prepared — the union is an artefact of filing them together.

    (Pairwise comparability was the earlier, stricter test. A sweep over 6305
    ThermoML files showed it warning on 245 legitimate edge studies for every
    2 genuine defects, which is how a rule teaches people to ignore it.)

    A warning rather than an error: it is a modelling judgement, and a document
    that never recorded composition has nothing to judge.
    """
    sev = cfg.severity_for("CMP005", Severity.WARNING)
    memberships: dict[Optional[str], list[frozenset[str]]] = defaultdict(list)
    for _, comp, sysid in _iter_composition_objects(doc, idx):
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
        if len(distinct) < 2:
            continue
        # One measured mixture containing all the others means the rest are its
        # edges or dilutions — one mixture across its simplex, not several.
        if any(all(b <= a for b in distinct) for a in distinct):
            continue
        a, b = max(
            ((x, y) for i, x in enumerate(distinct) for y in distinct[i + 1 :]),
            key=lambda pair: len(pair[0] ^ pair[1]),
        )
        issues.append(
            Issue(
                "CMP005",
                sev,
                json_pointer("system", si),
                f"system {sysid!r} is measured on mixtures of different composition "
                f"({sorted(a)} and {sorted(b)}) and no measured mixture contains all "
                f"the others, so it describes {len(distinct)} mixtures rather than one. "
                "Give each its own System and point the DataSets at them.",
                {
                    "systemID": sysid,
                    "memberships": [sorted(m) for m in distinct],
                },
            )
        )
    return issues


@rule("CMP006", level=3, severity=Severity.ERROR)
def cmp006_entry_binding_resolves(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A ``CompositionEntry.dimensionID`` binds the entry to its axis (v3.3, D1):
    it must name an INPUT dimension of the dataset's state space whose quantity
    equals the composition's type, whose ``appliesTo`` is the entry's
    compound, and whose ``phase`` is the composition's (both absent for the
    overall composition). Anything else corrupts the ID join."""
    sev = cfg.severity_for("CMP006", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        ssid = ds.get("stateSpaceID")
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                comp = cond.get("composition")
                if not isinstance(comp, dict):
                    continue
                ctype = comp.get("type")
                cbase = json_pointer(
                    "dataset", di, "series", si, "condition", ci, "composition"
                )
                for ei, entry in enumerate(comp.get("entry", []) or []):
                    ref = entry.get("dimensionID")
                    if ref is None:
                        continue
                    path = cbase + json_pointer("entry", ei, "dimensionID")
                    dim = idx.dimension(ssid, ref)
                    if dim is None:
                        issues.append(
                            Issue("CMP006", sev, path,
                                  f"entry dimensionID {ref!r} is not a dimension of "
                                  f"StateSpace {ssid!r}",
                                  {"dimensionID": ref, "stateSpaceID": ssid})
                        )
                        continue
                    if idx.dimension_role.get((ssid, ref)) != "input":
                        issues.append(
                            Issue("CMP006", sev, path,
                                  f"entry dimensionID {ref!r} names an output "
                                  f"dimension; composition coordinates are inputs",
                                  {"dimensionID": ref})
                        )
                    if dim.get("quantity") != ctype:
                        issues.append(
                            Issue("CMP006", sev, path,
                                  f"entry bound to axis of quantity "
                                  f"{dim.get('quantity')!r}, composition type is "
                                  f"{ctype!r}",
                                  {"dimensionID": ref, "quantity": dim.get("quantity"),
                                   "type": ctype})
                        )
                    if dim.get("appliesTo") != entry.get("compoundID"):
                        issues.append(
                            Issue("CMP006", sev, path,
                                  f"entry for compound {entry.get('compoundID')!r} "
                                  f"bound to axis of {dim.get('appliesTo')!r}",
                                  {"dimensionID": ref,
                                   "compoundID": entry.get("compoundID"),
                                   "appliesTo": dim.get("appliesTo")})
                        )
                    if dim.get("phase") != comp.get("phase"):
                        issues.append(
                            Issue("CMP006", sev, path,
                                  f"entry of a composition of phase "
                                  f"{comp.get('phase')!r} bound to an axis of phase "
                                  f"{dim.get('phase')!r}",
                                  {"dimensionID": ref, "phase": comp.get("phase"),
                                   "dimensionPhase": dim.get("phase")})
                        )
    return issues


@rule("CMP007", level=3, severity=Severity.ERROR)
def cmp007_signature_coverage(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Composition coordinates are part of the signature (v3.3, D1).

    Two findings, aggregated per dataset to keep reports readable:

    * an entry whose matching axis IS declared but not bound
      (``dimensionID`` missing) — the ID join silently drops the coordinate;
    * entries with no matching axis declared at all — one finding naming the
      missing axes.

    Both are ERRORs since the corpus was re-ingested (Phase 5): in v3.3 a fixed
    composition coordinate *is* an input dimension, so a document that keeps it
    outside the signature is not an incomplete v3.3 document but a 3.2 one. The
    ThermoML and tabular writers bind every entry (747008/747008 over the
    6305-file corpus); legacy documents are re-ingested (the 3.2 -> 3.3
    migration script was retired with v3.4). To inspect a pre-v3.3 document without the noise,
    relax it per call: ``Config(severity_overrides={"CMP007":
    Severity.WARNING})``.
    """
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        ssid = ds.get("stateSpaceID")
        dims = idx.dimensions.get(ssid, {})
        missing: dict[tuple, str] = {}  # (type, compound) -> first path
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                comp = cond.get("composition")
                if not isinstance(comp, dict):
                    continue
                ctype = comp.get("type")
                for ei, entry in enumerate(comp.get("entry", []) or []):
                    if entry.get("dimensionID") is not None:
                        continue
                    cpid = entry.get("compoundID")
                    declared = next(
                        (
                            dimid
                            for dimid, dim in dims.items()
                            if dim.get("quantity") == ctype
                            and dim.get("appliesTo") == cpid
                            and idx.dimension_role.get((ssid, dimid)) == "input"
                        ),
                        None,
                    )
                    path = json_pointer(
                        "dataset", di, "series", si, "condition", ci,
                        "composition", "entry", ei,
                    )
                    if declared is not None:
                        issues.append(
                            Issue("CMP007",
                                  cfg.severity_for("CMP007", Severity.ERROR), path,
                                  f"axis {declared!r} is declared for "
                                  f"({ctype}, {cpid}) but the entry is not bound "
                                  f"to it (dimensionID missing)",
                                  {"dimensionID": declared, "compoundID": cpid})
                        )
                    else:
                        missing.setdefault((ctype, cpid), path)
        if missing:
            keys = sorted(f"{t}:{c}" for t, c in missing)
            issues.append(
                Issue("CMP007", cfg.severity_for("CMP007", Severity.ERROR),
                      json_pointer("dataset", di),
                      f"composition coordinates not declared as input dimensions "
                      f"({', '.join(keys)}) — the v3.3 signature rule expects one "
                      f"axis per fixed composition coordinate",
                      {"missing": keys, "stateSpaceID": ssid})
            )
    return issues


@rule("CMP004", level=3, severity=Severity.ERROR)
def cmp004_compound_in_system(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Each entry ``compoundID`` is a component of the Series' system (R2.5).

    The nominal composition of a Sample stands under no dataset: its compounds
    are those of the systems the sample's series belong to. A sample no series
    stands on has no system to check against.
    """
    sev = cfg.severity_for("CMP004", Severity.ERROR)
    issues: list[Issue] = []
    of_sample: dict[str, set[str]] = defaultdict(set)
    for ds in doc.get("dataset", []) or []:
        for series in ds.get("series", []) or []:
            if series.get("sampleID"):
                of_sample[series["sampleID"]] |= idx.components_of(ds.get("systemID"))
    for node in idx.nodes_of("Composition"):
        path, comp = node.pointer, node.value
        sample, dataset = node.nearest("Sample"), node.nearest("DataSet")
        if sample is not None:
            sysid, components = None, of_sample.get(sample.value.get("sampleID"))
            if components is None:
                continue
        else:
            sysid = dataset.value.get("systemID") if dataset else None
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
                        + (f"system {sysid!r}" if sample is None else "the system of its series"),
                        {"compoundID": cpid, "systemID": sysid},
                    )
                )
    return issues


# ---------------------------------------------------------------------------
# CMP009 — the nominal composition is nominal
# ---------------------------------------------------------------------------


@rule("CMP009", level=3, severity=Severity.ERROR)
def cmp009_nominal_is_nominal(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``Preparation.nominalComposition`` states what was mixed, so it cannot
    include water that was found by analysis."""
    sev = cfg.severity_for("CMP009", Severity.ERROR)
    return [
        Issue(
            "CMP009",
            sev,
            node.pointer + json_pointer("waterBasis"),
            "nominalComposition is the composition as mixed; the composition with "
            "the water as measured belongs to the series",
        )
        for node in idx.nodes_of("Composition")
        if node.nearest("Sample") is not None
        and node.value.get("waterBasis") == WaterBasis.WATER_INCLUDED.value
    ]
