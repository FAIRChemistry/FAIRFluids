"""L2 — state-space consistency (SS00x) and condition forms (CND00x).

The schema declares, per ``(DataSet, Series)``, which quantities are held fixed
(``condition``) and which vary (``inputValue``), each dimension's role, its
``appliesTo`` obligation and ``axisIndex`` ordering. These rules enforce that
structure: fix XOR varies (R3.1), ``appliesTo`` presence (R3.3, via the shared
``core.quantity_rules`` classification), ``axisIndex`` order (R3.4),
``referenceState`` presence (R3.6) and input/output role coherence.

v3.3 additions: the QuantityKind grouping is advisory — an atypical side is
INFO, never an error (SS006); measurement parameters are dimension-bound or
``Method.parameter``, never free metadata conditions (SS007); ``molarBasis``
belongs on mole-based quantities only (SS008); a Condition takes exactly one of
its three forms (CND001) and carries a phase only where the axis does not
already (CND002).
"""

from __future__ import annotations

from fairfluids.core.quantity_rules import (
    AppliesTo,
    QuantityGroup,
    applies_to_rule,
    is_measurement_parameter,
    may_carry_molar_basis,
    quantity_group,
    requires_reference_state,
)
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


@rule("SS006", level=2, severity=Severity.INFO)
def ss006_atypical_role(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """The QuantityKind grouping is advisory (v3.3): a state variable declared
    as an output (tie-line x/y, measured a_w) or a property as an input is
    legitimate and reported as INFO only. A measurement parameter as an output
    is physically meaningless and reported as WARNING.
    """
    issues: list[Issue] = []
    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key, role in (("inputDimension", "input"), ("outputDimension", "output")):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                group = quantity_group(dim.get("quantity"))
                path = json_pointer("stateSpace", ssi, key, dmi, "quantity")
                q = dim.get("quantity")
                if group is QuantityGroup.MEASUREMENT_PARAMETER and role == "output":
                    issues.append(
                        Issue("SS006", cfg.severity_for("SS006", Severity.WARNING), path,
                              f"measurement parameter {q!r} as an output dimension "
                              f"is not an observable property",
                              {"quantity": q, "role": role, "group": group.value})
                    )
                elif group is QuantityGroup.STATE and role == "output":
                    issues.append(
                        Issue("SS006", Severity.INFO, path,
                              f"state variable {q!r} used as an output dimension "
                              f"(legitimate for phase-equilibrium outputs: y(T,p,x), "
                              f"tie lines, measured activities)",
                              {"quantity": q, "role": role, "group": group.value})
                    )
                elif group is QuantityGroup.PROPERTY and role == "input":
                    issues.append(
                        Issue("SS006", Severity.INFO, path,
                              f"property {q!r} used as an input dimension",
                              {"quantity": q, "role": role, "group": group.value})
                    )
    return issues


@rule("SS007", level=2, severity=Severity.ERROR)
def ss007_measurement_parameter_binding(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A measurement-parameter quantity (wavelength, frequency, shear rate) in a
    Series condition MUST be bound to a declared axis (``dimensionID`` set).

    A free metadata condition of these kinds duplicates ``Method.parameter``,
    the single encoding for fixed instrument settings (v3.3, D6).
    """
    sev = cfg.severity_for("SS007", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                q = cond.get("quantity")
                if is_measurement_parameter(q) and cond.get("dimensionID") is None:
                    issues.append(
                        Issue("SS007", sev,
                              json_pointer("dataset", di, "series", si, "condition", ci),
                              f"measurement parameter {q!r} as a free metadata condition; "
                              f"bind it to a declared axis (dimensionID) or record the "
                              f"fixed setting in Method.parameter",
                              {"quantity": q})
                    )
    return issues


@rule("SS008", level=2, severity=Severity.ERROR)
def ss008_molar_basis(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``molarBasis`` only makes sense on mole-based quantities (WARNING), and
    its constituents must carry positive stoichiometric coefficients (ERROR).
    Constituent compound resolution is REF004's job.
    """
    issues: list[Issue] = []
    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputDimension", "outputDimension"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                mb = dim.get("molarBasis")
                if not isinstance(mb, dict):
                    continue
                base = json_pointer("stateSpace", ssi, key, dmi, "molarBasis")
                q = dim.get("quantity")
                if not may_carry_molar_basis(q):
                    issues.append(
                        Issue("SS008", cfg.severity_for("SS008", Severity.WARNING), base,
                              f"molarBasis on quantity {q!r}, which is not mole-based — "
                              f"the declaration has no effect on its value",
                              {"quantity": q})
                    )
                for ki, con in enumerate(mb.get("constituent", []) or []):
                    coeff = con.get("stoichiometricCoefficient")
                    try:
                        bad = coeff is None or float(coeff) <= 0
                    except (TypeError, ValueError):
                        bad = True
                    if bad:
                        issues.append(
                            Issue("SS008", cfg.severity_for("SS008", Severity.ERROR),
                                  base + json_pointer("constituent", ki,
                                                      "stoichiometricCoefficient"),
                                  f"stoichiometricCoefficient must be > 0, got {coeff!r}",
                                  {"value": coeff, "compoundID": con.get("compoundID")})
                        )
    return issues


@rule("CND001", level=2, severity=Severity.ERROR)
def cnd001_condition_forms(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A Condition takes exactly one of its three forms (v3.3, D11): scalar
    (``quantity`` + ``value`` + ``unit``), composition, or constraint
    (``quantity`` + ``constraint``, no numeric value)."""
    sev = cfg.severity_for("CND001", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                path = json_pointer("dataset", di, "series", si, "condition", ci)
                forms = {
                    name
                    for name, present in (
                        ("scalar", cond.get("value") is not None),
                        ("composition", cond.get("composition") is not None),
                        ("constraint", cond.get("constraint") is not None),
                    )
                    if present
                }
                if len(forms) != 1:
                    issues.append(
                        Issue("CND001", sev, path,
                              f"condition must take exactly one form "
                              f"(scalar value | composition | constraint), got "
                              f"{sorted(forms) or 'none'}",
                              {"forms": sorted(forms)})
                    )
                    continue
                form = forms.pop()
                if form == "scalar" and (
                    cond.get("quantity") is None or cond.get("unit") is None
                ):
                    issues.append(
                        Issue("CND001", sev, path,
                              "scalar condition requires quantity and unit",
                              {"quantity": cond.get("quantity"),
                               "has_unit": cond.get("unit") is not None})
                    )
                elif form == "constraint" and cond.get("quantity") is None:
                    issues.append(
                        Issue("CND001", sev, path,
                              "constraint condition must name the constrained quantity",
                              {"constraint": cond.get("constraint")})
                    )
    return issues


@rule("CND002", level=2, severity=Severity.ERROR)
def cnd002_condition_phase_guard(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``Condition.phase`` is forbidden when ``dimensionID`` is set (the
    referenced Dimension already carries the phase) and on the composition form
    (``Composition.phase`` is that form's carrier) (v3.3, D11)."""
    sev = cfg.severity_for("CND002", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            for ci, cond in enumerate(series.get("condition", []) or []):
                if cond.get("phase") is None:
                    continue
                path = json_pointer("dataset", di, "series", si, "condition", ci, "phase")
                if cond.get("dimensionID") is not None:
                    issues.append(
                        Issue("CND002", sev, path,
                              "Condition.phase set although dimensionID is — the "
                              "referenced Dimension carries the phase",
                              {"dimensionID": cond.get("dimensionID")})
                    )
                elif cond.get("composition") is not None:
                    issues.append(
                        Issue("CND002", sev, path,
                              "Condition.phase on the composition form; use "
                              "Composition.phase instead",
                              {})
                    )
    return issues
