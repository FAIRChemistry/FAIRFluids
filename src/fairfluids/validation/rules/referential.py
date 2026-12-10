"""L1 — referential integrity (REF00x).

Every ``*ID`` must be unique within its scope (R1.1) and every reference must
resolve to exactly one target (R1.2). These rules read the shared
:class:`~validation.index.Indexes` and never crash on a missing target — they
emit an issue and move on, so higher layers stay meaningful even here.
"""

from __future__ import annotations

from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule


@rule("REF001", level=1, severity=Severity.ERROR)
def ref001_unique_ids(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Every id is unique within its declared scope (R1.1)."""
    sev = cfg.severity_for("REF001", Severity.ERROR)
    issues: list[Issue] = []
    for dup in idx.duplicates:
        issues.append(
            Issue(
                "REF001",
                sev,
                dup.paths[0],
                f"duplicate id {dup.id!r} in scope {dup.scope!r} "
                f"({len(dup.paths)} occurrences)",
                {"id": dup.id, "scope": dup.scope, "paths": list(dup.paths)},
            )
        )
    return issues


@rule("REF002", level=1, severity=Severity.ERROR)
def ref002_dataset_refs(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``DataSet.systemID / stateSpaceID / methodID`` resolve (R1.2)."""
    sev = cfg.severity_for("REF002", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        base = json_pointer("dataset", di)
        for field_name, resolver, kind in (
            ("systemID", idx.system, "System"),
            ("stateSpaceID", idx.statespace, "StateSpace"),
            ("methodID", idx.method, "Method"),
        ):
            ref = ds.get(field_name)
            if ref is not None and resolver(ref) is None:
                issues.append(
                    Issue(
                        "REF002",
                        sev,
                        base + json_pointer(field_name),
                        f"{field_name} {ref!r} does not resolve to a {kind}",
                        {"field": field_name, "value": ref},
                    )
                )
    return issues


@rule("REF003", level=1, severity=Severity.ERROR)
def ref003_dimension_refs(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Every ``dimensionID`` names a dimension of the dataset's StateSpace (R3.2).

    ``Condition.dimensionID`` is optional (pure-metadata conditions omit it);
    ``DimensionValue.dimensionID`` is required, so a missing one is flagged too.
    """
    sev = cfg.severity_for("REF003", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        ssid = ds.get("stateSpaceID")
        for si, series in enumerate(ds.get("series", []) or []):
            sbase = json_pointer("dataset", di, "series", si)
            for ci, cond in enumerate(series.get("condition", []) or []):
                ref = cond.get("dimensionID")
                if ref is not None and idx.dimension(ssid, ref) is None:
                    issues.append(
                        Issue(
                            "REF003",
                            sev,
                            sbase + json_pointer("condition", ci, "dimensionID"),
                            f"Condition.dimensionID {ref!r} is not a dimension of "
                            f"StateSpace {ssid!r}",
                            {"dimensionID": ref, "stateSpaceID": ssid},
                        )
                    )
            for pi, dp in enumerate(series.get("datapoint", []) or []):
                for role in ("inputValue", "outputValue"):
                    for vi, dv in enumerate(dp.get(role, []) or []):
                        ref = dv.get("dimensionID")
                        if ref is None or idx.dimension(ssid, ref) is None:
                            issues.append(
                                Issue(
                                    "REF003",
                                    sev,
                                    sbase
                                    + json_pointer("datapoint", pi, role, vi, "dimensionID"),
                                    f"DimensionValue.dimensionID {ref!r} is not a "
                                    f"dimension of StateSpace {ssid!r}",
                                    {"dimensionID": ref, "stateSpaceID": ssid, "role": role},
                                )
                            )
    return issues


@rule("REF004", level=1, severity=Severity.ERROR)
def ref004_compound_refs(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``appliesTo``, ``CompositionEntry.compoundID``, ``Component.compoundID``
    and ``MolarBasisConstituent.compoundID`` resolve to a document-global
    Compound (R1.2, R2.5)."""
    sev = cfg.severity_for("REF004", Severity.ERROR)
    issues: list[Issue] = []

    def check(ref, path: str, what: str) -> None:
        if ref is not None and idx.compound(ref) is None:
            issues.append(
                Issue(
                    "REF004",
                    sev,
                    path,
                    f"{what} {ref!r} does not resolve to a Compound",
                    {"value": ref, "field": what},
                )
            )

    for si, sys in enumerate(doc.get("system", []) or []):
        for ci, comp in enumerate(sys.get("component", []) or []):
            check(
                comp.get("compoundID"),
                json_pointer("system", si, "component", ci, "compoundID"),
                "Component.compoundID",
            )

    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputParameter", "outputProperty"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                check(
                    dim.get("appliesTo"),
                    json_pointer("stateSpace", ssi, key, dmi, "appliesTo"),
                    "Dimension.appliesTo",
                )
                mb = dim.get("molarBasis")
                if isinstance(mb, dict):
                    for ki, con in enumerate(mb.get("constituent", []) or []):
                        check(
                            con.get("compoundID"),
                            json_pointer(
                                "stateSpace", ssi, key, dmi,
                                "molarBasis", "constituent", ki, "compoundID",
                            ),
                            "MolarBasisConstituent.compoundID",
                        )

    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                cbase = json_pointer("dataset", di, "series", si, "condition", ci)
                check(cond.get("appliesTo"), cbase + json_pointer("appliesTo"), "Condition.appliesTo")
                comp = cond.get("composition")
                if isinstance(comp, dict):
                    for ei, entry in enumerate(comp.get("entry", []) or []):
                        check(
                            entry.get("compoundID"),
                            cbase + json_pointer("composition", "entry", ei, "compoundID"),
                            "CompositionEntry.compoundID",
                        )
    return issues


@rule("REF005", level=1, severity=Severity.ERROR)
def ref005_provenance_refs(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``Derivation`` and ``FittedModel`` source references resolve (R7.2)."""
    sev = cfg.severity_for("REF005", Severity.ERROR)
    issues: list[Issue] = []

    def check_sources(obj: dict, path: str, what: str) -> None:
        for field_name, pool, kind in (
            ("sourceSeries", idx.series_ids, "Series"),
            ("sourceDatapoint", idx.datapoint_ids, "DataPoint"),
            ("sourceFittedModel", idx.fitted_model_ids, "FittedModel"),
        ):
            # All three are Identifier[] in the schema. Foreign documents may
            # still carry a bare string, so accept both shapes.
            refs = obj.get(field_name)
            if refs is None:
                continue
            if not isinstance(refs, list):
                refs = [refs]
            for ri, ref in enumerate(refs):
                if isinstance(ref, (list, dict)) or ref in pool:
                    continue
                issues.append(
                    Issue(
                        "REF005",
                        sev,
                        path + json_pointer(field_name, ri),
                        f"{what}.{field_name} {ref!r} does not resolve to a {kind}",
                        {"field": field_name, "value": ref},
                    )
                )

    for di, ds in enumerate(doc.get("dataset", []) or []):
        for mi, fm in enumerate(ds.get("fittedModel", []) or []):
            check_sources(fm, json_pointer("dataset", di, "fittedModel", mi), "FittedModel")
    for di, deriv in enumerate(doc.get("derivation", []) or []):
        if isinstance(deriv, dict):
            check_sources(deriv, json_pointer("derivation", di), "Derivation")
    return issues


@rule("REF006", level=1, severity=Severity.ERROR)
def ref006_derivation_refs(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Every ``derivationID`` reference — on a Dimension, a DataPoint, or a
    DimensionValue — resolves to a document-level Derivation, and a referenced
    derivation's ``sourceDimension`` axes exist in the state space of every
    dataset it is referenced from (v3.3, D8).
    """
    sev = cfg.severity_for("REF006", Severity.ERROR)
    issues: list[Issue] = []
    # derivationID -> set of stateSpaceIDs of referencing datasets.
    referenced_from: dict[str, set] = {}

    def check(ref, path: str, what: str, ssid) -> None:
        if ref is None:
            return
        if idx.derivation(ref) is None:
            issues.append(
                Issue("REF006", sev, path,
                      f"{what} {ref!r} does not resolve to a document-level Derivation",
                      {"value": ref, "field": what})
            )
        else:
            referenced_from.setdefault(ref, set()).add(ssid)

    # Dimension level: a dimension belongs to a state space that several
    # datasets may share, so collect the state space's own id.
    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputParameter", "outputProperty"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                check(
                    dim.get("derivationID"),
                    json_pointer("stateSpace", ssi, key, dmi, "derivationID"),
                    "Dimension.derivationID",
                    ss.get("stateSpaceID"),
                )

    for di, ds in enumerate(doc.get("dataset", []) or []):
        ssid = ds.get("stateSpaceID")
        for si, series in enumerate(ds.get("series", []) or []):
            for pi, dp in enumerate(series.get("datapoint", []) or []):
                pb = json_pointer("dataset", di, "series", si, "datapoint", pi)
                check(dp.get("derivationID"), pb + json_pointer("derivationID"),
                      "DataPoint.derivationID", ssid)
                for role in ("inputValue", "outputValue"):
                    for vi, dv in enumerate(dp.get(role, []) or []):
                        check(
                            dv.get("derivationID"),
                            pb + json_pointer(role, vi, "derivationID"),
                            "DimensionValue.derivationID",
                            ssid,
                        )

    # sourceDimension axes must exist wherever the derivation is used.
    for di, deriv in enumerate(doc.get("derivation", []) or []):
        did = deriv.get("derivationID")
        src = deriv.get("sourceDimension")
        if not src or did not in referenced_from:
            continue
        if not isinstance(src, list):
            src = [src]
        for ssid in sorted(referenced_from[did], key=str):
            dims = idx.dimensions.get(ssid, {})
            for ri, ref in enumerate(src):
                if ref not in dims:
                    issues.append(
                        Issue("REF006", sev,
                              json_pointer("derivation", di, "sourceDimension", ri),
                              f"sourceDimension {ref!r} is not a dimension of "
                              f"StateSpace {ssid!r}, from which derivation {did!r} "
                              f"is referenced",
                              {"value": ref, "stateSpaceID": ssid, "derivationID": did})
                    )
    return issues


@rule("REF007", level=1, severity=Severity.ERROR)
def ref007_sample_refs(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``Series.sampleID`` resolves to a Sample, ``Preparation.sourceLot`` to a
    ChemicalLot, and a preparation names at most one lot per compound (v3.4)."""
    sev = cfg.severity_for("REF007", Severity.ERROR)
    issues: list[Issue] = []
    for dsi, ds in enumerate(doc.get("dataset", []) or []):
        for sei, series in enumerate(ds.get("series", []) or []):
            ref = series.get("sampleID")
            if ref is not None and idx.sample(ref) is None:
                issues.append(Issue(
                    "REF007", sev,
                    json_pointer("dataset", dsi, "series", sei, "sampleID"),
                    f"sampleID {ref!r} does not resolve to a Sample",
                    {"field": "sampleID", "value": ref},
                ))
    for si, sample in enumerate(doc.get("sample", []) or []):
        by_compound: dict[str, str] = {}
        for li, lid in enumerate((sample.get("preparation") or {}).get("sourceLot") or []):
            path = json_pointer("sample", si, "preparation", "sourceLot", li)
            hit = idx.lot(lid)
            if hit is None:
                issues.append(Issue(
                    "REF007", sev, path,
                    f"sourceLot {lid!r} does not resolve to a ChemicalLot",
                    {"field": "sourceLot", "value": lid},
                ))
                continue
            cid = hit[0]
            if cid in by_compound and by_compound[cid] != lid:
                issues.append(Issue(
                    "REF007", sev, path,
                    f"preparation names two lots of compound {cid!r} "
                    f"({by_compound[cid]!r}, {lid!r}); at most one per compound",
                    {"compoundID": cid, "lots": [by_compound[cid], lid]},
                ))
            by_compound.setdefault(cid, lid)
    return issues


@rule("REF008", level=1, severity=Severity.ERROR)
def ref008_sample_lineage_and_methods(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """MIDES references of a sample (v3.4): ``Sample.derivedFrom`` resolves and
    the chain never returns to a sample; every ``Weighing.lotID`` is one of
    its preparation's ``sourceLot``, at most once; ``waterContentMethodID``
    of a Preparation or SampleStorage resolves to a Method."""
    sev = cfg.severity_for("REF008", Severity.ERROR)
    issues: list[Issue] = []
    samples = doc.get("sample", []) or []
    parent = {s.get("sampleID"): s.get("derivedFrom") for s in samples if s.get("sampleID")}

    def method_ref(ref, path: str) -> None:
        if ref is not None and idx.method(ref) is None:
            issues.append(Issue("REF008", sev, path,
                                f"waterContentMethodID {ref!r} does not resolve to a Method",
                                {"field": "waterContentMethodID", "value": ref}))

    for si, sample in enumerate(samples):
        sid = sample.get("sampleID")
        ref = sample.get("derivedFrom")
        base = json_pointer("sample", si)
        if ref is not None:
            if ref not in parent:
                issues.append(Issue("REF008", sev, base + json_pointer("derivedFrom"),
                                    f"derivedFrom {ref!r} does not resolve to a Sample",
                                    {"field": "derivedFrom", "value": ref}))
            else:
                seen, cur = {sid}, ref
                while cur is not None and cur in parent:
                    if cur in seen:
                        issues.append(Issue("REF008", sev, base + json_pointer("derivedFrom"),
                                            f"derivedFrom chain of {sid!r} returns to {cur!r}",
                                            {"field": "derivedFrom", "value": ref}))
                        break
                    seen.add(cur)
                    cur = parent[cur]
        prep = sample.get("preparation") or {}
        lots = set(prep.get("sourceLot") or [])
        weighed: set[str] = set()
        for wi, w in enumerate(prep.get("weighing") or []):
            lid = w.get("lotID")
            path = base + json_pointer("preparation", "weighing", wi, "lotID")
            if lid not in lots:
                issues.append(Issue("REF008", sev, path,
                                    f"weighed lot {lid!r} is not in the preparation's sourceLot",
                                    {"field": "lotID", "value": lid}))
            elif lid in weighed:
                issues.append(Issue("REF008", sev, path,
                                    f"lot {lid!r} is weighed twice in one preparation",
                                    {"field": "lotID", "value": lid}))
            weighed.add(lid)
        method_ref(prep.get("waterContentMethodID"),
                   base + json_pointer("preparation", "waterContentMethodID"))
    for dsi, ds in enumerate(doc.get("dataset", []) or []):
        for sei, series in enumerate(ds.get("series", []) or []):
            storage = series.get("sampleStorage") or {}
            method_ref(storage.get("waterContentMethodID"),
                       json_pointer("dataset", dsi, "series", sei, "sampleStorage",
                                    "waterContentMethodID"))
    return issues
