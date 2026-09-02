"""L6 — provenance & analysis (PRV00x, FIT00x).

Derived DataPoints must declare how they were derived (R7.1); embedded fits must
carry a well-formed covariance (R7.4) and valid ``appliesTo`` conditions.
"""

from __future__ import annotations

from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule

_DERIV_SOURCES = ("sourceDatapoint", "sourceSeries", "sourceFittedModel", "externalSource")


@rule("PRV001", level=6, severity=Severity.ERROR)
def prv001_derivation_wellformed(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A DataPoint's ``derivation`` (marking a non-primary point) declares an
    ``operationType`` and at least one source (R7.1)."""
    sev = cfg.severity_for("PRV001", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            for pi, dp in enumerate(series.get("datapoint", []) or []):
                deriv = dp.get("derivation")
                if not isinstance(deriv, dict):
                    continue
                base = json_pointer(
                    "dataset", di, "series", si, "datapoint", pi, "derivation"
                )
                if deriv.get("operationType") is None:
                    issues.append(
                        Issue("PRV001", sev, base + json_pointer("operationType"),
                              "derivation must declare an operationType", {})
                    )
                if not any(deriv.get(s) is not None for s in _DERIV_SOURCES):
                    issues.append(
                        Issue("PRV001", sev, base,
                              "derivation must name at least one source "
                              "(sourceDatapoint/Series/FittedModel/externalSource)", {})
                    )
    return issues


@rule("FIT001", level=6, severity=Severity.ERROR)
def fit001_covariance_square(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``FittedModel.covariance`` (if present) is n×n with n = number of
    parameters, in parameter order (R7.4)."""
    sev = cfg.severity_for("FIT001", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for mi, fm in enumerate(ds.get("fittedModel", []) or []):
            cov = fm.get("covariance")
            if cov is None:
                continue
            n = len(fm.get("parameter", []) or [])
            base = json_pointer("dataset", di, "fittedModel", mi, "covariance")
            if len(cov) != n or any(not isinstance(r, list) or len(r) != n for r in cov):
                issues.append(
                    Issue("FIT001", sev, base,
                          f"covariance must be {n}x{n} (parameters), got "
                          f"{len(cov)} rows",
                          {"n_param": n, "rows": len(cov)})
                )
    return issues


@rule("FIT002", level=6, severity=Severity.ERROR)
def fit002_applies_to_valid(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Compound references in a ``FittedModel.appliesTo`` condition resolve
    (R1.2, like L1 for the fit's pinned composition)."""
    sev = cfg.severity_for("FIT002", Severity.ERROR)
    issues: list[Issue] = []

    def check(ref, path: str) -> None:
        if ref is not None and idx.compound(ref) is None:
            issues.append(
                Issue("FIT002", sev, path,
                      f"FittedModel.appliesTo references unknown compound {ref!r}",
                      {"value": ref})
            )

    for di, ds in enumerate(doc.get("dataset", []) or []):
        for mi, fm in enumerate(ds.get("fittedModel", []) or []):
            for ci, cond in enumerate(fm.get("appliesTo", []) or []):
                base = json_pointer("dataset", di, "fittedModel", mi, "appliesTo", ci)
                check(cond.get("appliesTo"), base + json_pointer("appliesTo"))
                comp = cond.get("composition")
                if isinstance(comp, dict):
                    for ei, entry in enumerate(comp.get("entry", []) or []):
                        check(
                            entry.get("compoundID"),
                            base + json_pointer("composition", "entry", ei, "compoundID"),
                        )
    return issues
