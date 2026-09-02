"""L2 — state-space consistency (SS00x).

The schema declares, per ``(DataSet, Series)``, which quantities are held fixed
(``condition``) and which vary (``inputValue``), each dimension's role, its
``appliesTo`` obligation and ``axisIndex`` ordering. These rules enforce that
structure: fix XOR varies (R3.1), ``appliesTo`` presence (R3.3, via the shared
``core.quantity_rules`` classification), ``axisIndex`` order (R3.4),
``referenceState`` presence (R3.6) and input/output role coherence.
"""

from __future__ import annotations

from fairfluids.core.quantity_rules import AppliesTo, applies_to_rule, requires_reference_state
from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule


@rule("SS001", level=2, severity=Severity.ERROR)
def ss001_fix_xor_varies(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A dimension fixed in ``condition`` must not also vary in ``inputValue`` (R3.1)."""
    sev = cfg.severity_for("SS001", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            fixed = {
                c.get("dimensionID")
                for c in (series.get("condition", []) or [])
                if c.get("dimensionID") is not None
            }
            varying = {
                dv.get("dimensionID")
                for dp in (series.get("datapoint", []) or [])
                for dv in (dp.get("inputValue", []) or [])
                if dv.get("dimensionID") is not None
            }
            for dimid in sorted(fixed & varying):
                issues.append(
                    Issue(
                        "SS001",
                        sev,
                        json_pointer("dataset", di, "series", si),
                        f"dimension {dimid!r} is both fixed (condition) and varying "
                        f"(inputValue) in one series",
                        {"dimensionID": dimid},
                    )
                )
    return issues


@rule("SS002", level=2, severity=Severity.ERROR)
def ss002_applies_to(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``appliesTo`` is present iff the quantity is component-specific (R3.3)."""
    sev = cfg.severity_for("SS002", Severity.ERROR)
    issues: list[Issue] = []

    def check(quantity, applies_to, path: str, where: str) -> None:
        if quantity is None:
            return
        rule_ = applies_to_rule(quantity)
        has = applies_to is not None
        if rule_ is AppliesTo.REQUIRED and not has:
            issues.append(
                Issue("SS002", sev, path,
                      f"{where}: quantity {quantity!r} requires appliesTo",
                      {"quantity": quantity, "rule": "required"})
            )
        elif rule_ is AppliesTo.FORBIDDEN and has:
            issues.append(
                Issue("SS002", sev, path,
                      f"{where}: quantity {quantity!r} forbids appliesTo (got {applies_to!r})",
                      {"quantity": quantity, "appliesTo": applies_to, "rule": "forbidden"})
            )

    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputDimension", "outputDimension"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                check(
                    dim.get("quantity"),
                    dim.get("appliesTo"),
                    json_pointer("stateSpace", ssi, key, dmi),
                    "Dimension",
                )

    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                if cond.get("composition") is not None:
                    continue  # object form carries no scalar quantity/appliesTo
                check(
                    cond.get("quantity"),
                    cond.get("appliesTo"),
                    json_pointer("dataset", di, "series", si, "condition", ci),
                    "Condition",
                )
    return issues


@rule("SS003", level=2, severity=Severity.ERROR)
def ss003_axis_index(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``axisIndex`` (if used) is unique and gap-free per group (R3.4)."""
    sev = cfg.severity_for("SS003", Severity.ERROR)
    issues: list[Issue] = []
    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputDimension", "outputDimension"):
            group = ss.get(key, []) or []
            indices = [d.get("axisIndex") for d in group]
            present = [i for i in indices if i is not None]
            if not present:
                continue
            path = json_pointer("stateSpace", ssi, key)
            if len(present) != len(group):
                issues.append(
                    Issue("SS003", sev, path,
                          "axisIndex set on some but not all dimensions of the group",
                          {"group": key, "indices": indices})
                )
                continue
            if len(set(present)) != len(present):
                issues.append(
                    Issue("SS003", sev, path,
                          f"duplicate axisIndex in {key}: {sorted(present)}",
                          {"group": key, "indices": sorted(present)})
                )
                continue
            lo = min(present)
            if lo not in (0, 1) or sorted(present) != list(range(lo, lo + len(present))):
                issues.append(
                    Issue("SS003", sev, path,
                          f"axisIndex must be contiguous from 0 or 1, got {sorted(present)}",
                          {"group": key, "indices": sorted(present)})
                )
    return issues


@rule("SS004", level=2, severity=Severity.ERROR)
def ss004_reference_state(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Excess/relative/apparent quantities MUST carry a ``referenceState`` (R3.6)."""
    sev = cfg.severity_for("SS004", Severity.ERROR)
    issues: list[Issue] = []
    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputDimension", "outputDimension"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                q = dim.get("quantity")
                if requires_reference_state(q) and dim.get("referenceState") is None:
                    issues.append(
                        Issue(
                            "SS004",
                            sev,
                            json_pointer("stateSpace", ssi, key, dmi, "referenceState"),
                            f"quantity {q!r} requires a referenceState",
                            {"quantity": q},
                        )
                    )
    return issues


@rule("SS005", level=2, severity=Severity.ERROR)
def ss005_value_role(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``inputValue`` names an input dimension; ``outputValue`` an output one."""
    sev = cfg.severity_for("SS005", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        ssid = ds.get("stateSpaceID")
        for si, series in enumerate(ds.get("series", []) or []):
            for pi, dp in enumerate(series.get("datapoint", []) or []):
                for role, want in (("inputValue", "input"), ("outputValue", "output")):
                    for vi, dv in enumerate(dp.get(role, []) or []):
                        dimid = dv.get("dimensionID")
                        actual = idx.dimension_role.get((ssid, dimid))
                        if actual is not None and actual != want:
                            issues.append(
                                Issue(
                                    "SS005",
                                    sev,
                                    json_pointer(
                                        "dataset", di, "series", si,
                                        "datapoint", pi, role, vi, "dimensionID",
                                    ),
                                    f"{role} references a {actual} dimension {dimid!r}",
                                    {"dimensionID": dimid, "expected": want, "actual": actual},
                                )
                            )
    return issues
