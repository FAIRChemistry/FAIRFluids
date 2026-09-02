"""L4 — units & uncertainty (UNI00x, UNC00x).

Units are UCUM (R5.1); uncertainties are GUM-aligned (R6.x). These rules walk
every UnitDefinition and Uncertainty in the document, wherever they are nested.
Full unit-dimension-vs-quantity checking needs QUDT dimension vectors and is
deferred (P6); UNI002 does the achievable slice — flag a ucumCode the QUDT
crosswalk does not know.
"""

from __future__ import annotations

from typing import Iterator

from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule

# Uncertainty types that describe a coverage interval (need coverageProbability).
_INTERVAL_TYPES = frozenset({"confidence_interval", "credible_interval"})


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
    """``coverageFactor`` is required for expanded uncertainty; ``coverageProbability``
    for coverage intervals (R6.2)."""
    sev = cfg.severity_for("UNC001", Severity.ERROR)
    issues: list[Issue] = []
    for path, unc in iter_by_key(doc, _UNC_KEYS):
        utype = unc.get("type")
        if utype == "expanded_uncertainty" and unc.get("coverageFactor") is None:
            issues.append(
                Issue("UNC001", sev, path,
                      "expanded_uncertainty requires coverageFactor", {"type": utype})
            )
        if utype in _INTERVAL_TYPES and unc.get("coverageProbability") is None:
            issues.append(
                Issue("UNC001", sev, path,
                      f"{utype} requires coverageProbability", {"type": utype})
            )
    return issues


@rule("UNC002", level=4, severity=Severity.ERROR)
def unc002_value_form(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Uncertainty ``value`` is >= 0; asymmetric uncertainty uses
    ``lowerValue``+``upperValue`` instead of ``value`` (R6.1, R6.3)."""
    sev = cfg.severity_for("UNC002", Severity.ERROR)
    issues: list[Issue] = []
    for path, unc in iter_by_key(doc, _UNC_KEYS):
        value = unc.get("value")
        lower = unc.get("lowerValue")
        upper = unc.get("upperValue")

        if value is not None:
            try:
                if float(value) < 0:
                    issues.append(
                        Issue("UNC002", sev, path + json_pointer("value"),
                              f"uncertainty value must be >= 0, got {value!r}",
                              {"value": value})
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
    return issues
