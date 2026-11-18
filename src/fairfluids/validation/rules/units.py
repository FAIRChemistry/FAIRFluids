"""L4 — units & uncertainty (UNI00x, UNC00x).

Units are UCUM (R5.1); uncertainties are GUM-aligned (R6.x). These rules walk
every UnitDefinition and Uncertainty in the document, wherever they are nested.
Full unit-dimension-vs-quantity checking needs QUDT dimension vectors and is
deferred (P6); UNI002 does the achievable slice — flag a ucumCode the QUDT
crosswalk does not know.
"""

from __future__ import annotations

from typing import Iterator

from fairfluids.core.lib import UncertaintyType
from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule

# Uncertainty types that describe a coverage interval (need coverageProbability).
_INTERVAL_TYPES = frozenset(
    {UncertaintyType.CONFIDENCE_INTERVAL.value, UncertaintyType.CREDIBLE_INTERVAL.value}
)
_EXPANDED = UncertaintyType.EXPANDED_UNCERTAINTY.value


def iter_by_key(doc, keys: frozenset, path: str = "") -> Iterator[tuple[str, dict]]:
    """Yield ``(json_pointer, node)`` for every dict sitting under a key in *keys*,
    at any depth. Lists are indexed per RFC 6901."""
    if isinstance(doc, dict):
        for k, v in doc.items():
            if k.startswith("@"):
                continue
            child = path + json_pointer(k)
            if k in keys and isinstance(v, dict):
                yield child, v
            yield from iter_by_key(v, keys, child)
    elif isinstance(doc, list):
        for i, v in enumerate(doc):
            yield from iter_by_key(v, keys, path + json_pointer(i))


_UNIT_KEYS = frozenset({"unit", "sourceUnit"})
_UNC_KEYS = frozenset({"uncertainty"})


@rule("UNI001", level=4, severity=Severity.ERROR)
def uni001_ucum_syntax(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``ucumCode`` is valid UCUM: non-empty, no parentheses (R5.1)."""
    sev = cfg.severity_for("UNI001", Severity.ERROR)
    issues: list[Issue] = []
    for path, unit in iter_by_key(doc, _UNIT_KEYS):
        code = unit.get("ucumCode")
        if code is None:
            continue
        if code == "":
            issues.append(
                Issue("UNI001", sev, path + json_pointer("ucumCode"),
                      "empty ucumCode; dimensionless must be '1'", {"ucumCode": code})
            )
        elif "(" in code or ")" in code:
            issues.append(
                Issue("UNI001", sev, path + json_pointer("ucumCode"),
                      f"ucumCode {code!r} contains parentheses (UCUM forbids them, "
                      f"e.g. use 'J.mol-1.K-1')", {"ucumCode": code})
            )
    return issues


@rule("UNI002", level=4, severity=Severity.WARNING)
def uni002_ucum_known(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``ucumCode`` resolves in the QUDT crosswalk (advisory; the crosswalk is
    not exhaustive). Full dimension-vs-quantity matching is deferred."""
    sev = cfg.severity_for("UNI002", Severity.WARNING)
    from fairfluids.semantics.qudt import unit_iri

    issues: list[Issue] = []
    for path, unit in iter_by_key(doc, _UNIT_KEYS):
        code = unit.get("ucumCode")
        if not code or code == "1":  # dimensionless is always fine
            continue
        if "(" in code or ")" in code:
            continue  # UNI001 already flagged it
        if unit_iri(code) is None:
            issues.append(
                Issue("UNI002", sev, path + json_pointer("ucumCode"),
                      f"ucumCode {code!r} is not in the QUDT crosswalk (unmapped)",
                      {"ucumCode": code})
            )
    return issues


@rule("UNC001", level=4, severity=Severity.ERROR)
def unc001_coverage_fields(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """An expanded uncertainty states its coverage; a coverage interval states
    its probability (R6.2).

    U = k·u_c means nothing without the coverage, so either ``coverageFactor``
    or ``coverageProbability`` must pin the interval — both forms are GUM-legal
    reports. Where a source states *neither*, the finding is a WARNING rather
    than an ERROR: the statement is incomplete, not inconsistent, and the
    alternatives available to an ingest are all worse than reporting it —
    relabelling U as a standard uncertainty (wrong by a factor of k),
    inventing k = 2, or dropping the uncertainty. A sweep over 6305 ThermoML
    files found 405 such values out of 1.3 M; typing them honestly and warning
    keeps the magnitude, the type and the gap all visible.
    """
    sev = cfg.severity_for("UNC001", Severity.ERROR)
    warn = cfg.severity_for("UNC001", Severity.WARNING)
    issues: list[Issue] = []
    for path, unc in iter_by_key(doc, _UNC_KEYS):
        utype = unc.get("type")
        if utype == _EXPANDED and unc.get("coverageFactor") is None:
            if unc.get("coverageProbability") is None:
                issues.append(
                    Issue("UNC001", warn, path,
                          "expanded_uncertainty states neither coverageFactor nor "
                          "coverageProbability, so the interval it covers is unknown",
                          {"type": utype})
                )
        if utype in _INTERVAL_TYPES and unc.get("coverageProbability") is None:
            issues.append(
                Issue("UNC001", sev, path,
                      f"{utype} requires coverageProbability", {"type": utype})
            )
    return issues


@rule("UNC002", level=4, severity=Severity.ERROR)
def unc002_value_form(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Uncertainty magnitudes are >= 0 and come in exactly one form:
    ``value`` XOR ``relativeValue`` XOR the ``lowerValue``+``upperValue`` pair
    (R6.1, R6.3; relativeValue since v3.3, D7)."""
    sev = cfg.severity_for("UNC002", Severity.ERROR)
    issues: list[Issue] = []
    for path, unc in iter_by_key(doc, _UNC_KEYS):
        value = unc.get("value")
        relative = unc.get("relativeValue")
        lower = unc.get("lowerValue")
        upper = unc.get("upperValue")

        for fname, v in (("value", value), ("relativeValue", relative)):
            if v is None:
                continue
            try:
                if float(v) < 0:
                    issues.append(
                        Issue("UNC002", sev, path + json_pointer(fname),
                              f"uncertainty {fname} must be >= 0, got {v!r}",
                              {fname: v})
                    )
            except (TypeError, ValueError):
                pass

        has_one_bound = (lower is None) != (upper is None)
        if has_one_bound:
            issues.append(
                Issue("UNC002", sev, path,
                      "asymmetric uncertainty needs both lowerValue and upperValue",
                      {"lowerValue": lower, "upperValue": upper})
            )

        forms = [
            f
            for f, present in (
                ("value", value is not None),
                ("relativeValue", relative is not None),
                ("bounds", lower is not None and upper is not None),
            )
            if present
        ]
        if len(forms) > 1:
            issues.append(
                Issue("UNC002", sev, path,
                      f"uncertainty gives several magnitude forms at once "
                      f"({', '.join(forms)}); exactly one of value | "
                      f"relativeValue | lowerValue+upperValue",
                      {"forms": forms})
            )
    return issues


@rule("UNC003", level=4, severity=Severity.ERROR)
def unc003_component_form(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """An ``UncertaintyComponent`` carries exactly one non-negative magnitude:
    ``value`` XOR ``relativeValue`` (v3.3, D7)."""
    sev = cfg.severity_for("UNC003", Severity.ERROR)
    issues: list[Issue] = []
    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputDimension", "outputDimension"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                for ci, con in enumerate(dim.get("uncertaintyComponent", []) or []):
                    path = json_pointer(
                        "stateSpace", ssi, key, dmi, "uncertaintyComponent", ci
                    )
                    value = con.get("value")
                    relative = con.get("relativeValue")
                    if (value is None) == (relative is None):
                        issues.append(
                            Issue("UNC003", sev, path,
                                  "uncertainty component needs exactly one of "
                                  "value | relativeValue",
                                  {"value": value, "relativeValue": relative,
                                   "name": con.get("name")})
                        )
                        continue
                    v = value if value is not None else relative
                    try:
                        if float(v) < 0:
                            issues.append(
                                Issue("UNC003", sev, path,
                                      f"uncertainty component magnitude must be >= 0, "
                                      f"got {v!r}",
                                      {"magnitude": v, "name": con.get("name")})
                            )
                    except (TypeError, ValueError):
                        pass
    return issues


@rule("UNC004", level=4, severity=Severity.INFO)
def unc004_budget_consistency(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """When a value carries a combined uncertainty AND its axis declares an
    uncertainty budget, the combined value should be at least the quadrature
    sum of the components (v3.3, D7). Advisory: INFO, with 10 % slack on the
    variance for rounding."""
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        ssid = ds.get("stateSpaceID")
        dims = idx.dimensions.get(ssid, {})
        budgeted = {
            dimid: dim.get("uncertaintyComponent")
            for dimid, dim in dims.items()
            if dim.get("uncertaintyComponent")
        }
        if not budgeted:
            continue
        for si, series in enumerate(ds.get("series", []) or []):
            for pi, dp in enumerate(series.get("datapoint", []) or []):
                for role in ("inputValue", "outputValue"):
                    for vi, dv in enumerate(dp.get(role, []) or []):
                        comps = budgeted.get(dv.get("dimensionID"))
                        unc = dv.get("uncertainty")
                        if not comps or not isinstance(unc, dict):
                            continue
                        v = dv.get("value")
                        combined = _abs_u(unc, v)
                        if combined is None:
                            continue
                        total_sq = 0.0
                        for con in comps:
                            a = _abs_u(con, v)
                            if a is not None:
                                total_sq += a * a
                        if total_sq and combined * combined < total_sq * 0.9:
                            issues.append(
                                Issue(
                                    "UNC004",
                                    cfg.severity_for("UNC004", Severity.INFO),
                                    json_pointer("dataset", di, "series", si,
                                                 "datapoint", pi, role, vi,
                                                 "uncertainty"),
                                    f"combined uncertainty {combined:.4g} is smaller "
                                    f"than the quadrature sum of the axis' declared "
                                    f"components ({total_sq ** 0.5:.4g})",
                                    {"combined": combined,
                                     "budget": total_sq ** 0.5,
                                     "dimensionID": dv.get("dimensionID")},
                                )
                            )
    return issues


def _abs_u(unc: dict, measured) -> "float | None":
    """Absolute magnitude of an Uncertainty or UncertaintyComponent dict."""
    try:
        if unc.get("value") is not None:
            return abs(float(unc["value"]))
        if unc.get("relativeValue") is not None and measured is not None:
            return abs(float(unc["relativeValue"])) * abs(float(measured))
    except (TypeError, ValueError):
        return None
    return None
