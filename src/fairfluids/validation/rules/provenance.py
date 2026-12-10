"""L6 — provenance & analysis (PRV00x, FIT00x).

Document-level Derivations must declare how the derived data were obtained
(R7.1); embedded fits must carry a well-formed covariance (R7.4) and valid
``appliesTo`` conditions.
"""

from __future__ import annotations

from math import isqrt

from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule

_DERIV_SOURCES = (
    "sourceDatapoint",
    "sourceSeries",
    "sourceFittedModel",
    "sourceDimension",
    "externalSource",
)


@rule("PRV001", level=6, severity=Severity.ERROR)
def prv001_derivation_wellformed(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A document-level ``Derivation`` names at least one source (R7.1).

    ``operationType`` is a required field of ``Derivation``, so its presence is
    STR001's job; this rule owns the cross-field part STR001 cannot express —
    that *some* source is given.
    """
    sev = cfg.severity_for("PRV001", Severity.ERROR)
    issues: list[Issue] = []
    for di, deriv in enumerate(doc.get("derivation", []) or []):
        if not isinstance(deriv, dict):
            continue
        base = json_pointer("derivation", di)
        if not any(deriv.get(s) is not None for s in _DERIV_SOURCES):
            issues.append(
                Issue("PRV001", sev, base,
                      "derivation must name at least one source (sourceDatapoint/"
                      "Series/FittedModel/Dimension/externalSource)", {})
            )
    return issues


@rule("FIT001", level=6, severity=Severity.ERROR)
def fit001_covariance_square(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``FittedModel.covariance`` (if present) is a k×k matrix flattened
    row-major over the leading k of ``parameter``, so len == k² and k <= n
    (R7.4).

    The stored form is flat, not nested: md-models collapses ``float[][]`` to
    ``float[]``, so a matrix type is not expressible in the schema.
    """
    sev = cfg.severity_for("FIT001", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for mi, fm in enumerate(ds.get("fittedModel", []) or []):
            cov = fm.get("covariance")
            if not cov:
                continue
            n = len(fm.get("parameter", []) or [])
            base = json_pointer("dataset", di, "fittedModel", mi, "covariance")
            if any(isinstance(v, (list, dict)) for v in cov):
                issues.append(
                    Issue("FIT001", sev, base,
                          "covariance must be flattened row-major (a flat list "
                          "of numbers), not nested",
                          {"n_param": n, "length": len(cov)})
                )
                continue
            k = isqrt(len(cov))
            if k * k != len(cov) or k > n:
                issues.append(
                    Issue("FIT001", sev, base,
                          f"covariance length {len(cov)} is not k² for any "
                          f"k <= {n} parameters",
                          {"n_param": n, "length": len(cov)})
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


@rule("MTH001", level=6, severity=Severity.WARNING)
def mth001_method_parameter_collision(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A ``Method.parameter`` key MUST NOT duplicate a quantity that a dataset
    using this method declares as a dimension (v3.3, D6): a scanned setting is
    an axis, a fixed setting a method parameter — never both encodings."""
    sev = cfg.severity_for("MTH001", Severity.WARNING)
    issues: list[Issue] = []

    def norm(name) -> str:
        return str(name or "").strip().lower().replace(" ", "_").replace("-", "_")

    # method position for pointing at the offending parameter.
    method_pos = {
        m.get("methodID"): mi for mi, m in enumerate(doc.get("method", []) or [])
    }

    for ds in doc.get("dataset", []) or []:
        ssid = ds.get("stateSpaceID")
        dims = idx.dimensions.get(ssid, {})
        declared = {norm(dim.get("quantity")) for dim in dims.values()}
        declared.discard("")

        effective: set = set()
        if ds.get("methodID") is not None:
            effective.add(ds.get("methodID"))
        for dim in dims.values():
            if dim.get("methodID") is not None:
                effective.add(dim.get("methodID"))

        for mid in sorted(effective, key=str):
            method = idx.method(mid)
            if method is None:
                continue  # REF002's finding
            for ki, kv in enumerate(method.get("parameter", []) or []):
                key = norm(kv.get("name"))
                if key and key in declared:
                    mi = method_pos.get(mid, 0)
                    issues.append(
                        Issue("MTH001", sev,
                              json_pointer("method", mi, "parameter", ki),
                              f"Method {mid!r} parameter {kv.get('name')!r} duplicates "
                              f"quantity {key!r}, which dataset "
                              f"{ds.get('datasetID')!r} declares as a dimension — "
                              f"one encoding only",
                              {"methodID": mid, "name": kv.get("name"),
                               "datasetID": ds.get("datasetID")})
                    )
    return issues


_PERCENT_FIELDS = (
    "purity",
    "waterMassPercent",
    "waterMolePercent",
    "halideMassPercent",
    "halideMolePercent",
)


@rule("SMP001", level=6, severity=Severity.ERROR)
def smp001_purification_percentages(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Purification-step values are percentages: ``purity`` in (0, 100], the
    water and halide contents in [0, 100] (v3.4, ChemicalLot)."""
    sev = cfg.severity_for("SMP001", Severity.ERROR)
    issues: list[Issue] = []
    for ci, comp in enumerate(doc.get("compound", []) or []):
        for li, lot in enumerate(comp.get("lot", []) or []):
            for si, step in enumerate(lot.get("step", []) or []):
                for name in _PERCENT_FIELDS:
                    value = step.get(name)
                    if value is None:
                        continue
                    low_ok = value > 0 if name == "purity" else value >= 0
                    if not (low_ok and value <= 100):
                        bound = "(0, 100]" if name == "purity" else "[0, 100]"
                        issues.append(Issue(
                            "SMP001", sev,
                            json_pointer("compound", ci, "lot", li, "step", si, name),
                            f"{name} = {value} is outside {bound} percent",
                            {"field": name, "value": value},
                        ))
    return issues


def _iso_8601(text: str) -> bool:
    from datetime import date, datetime

    for parse in (date.fromisoformat, datetime.fromisoformat):
        try:
            parse(text)
            return True
        except ValueError:
            continue
    return False


@rule("SMP002", level=6, severity=Severity.ERROR)
def smp002_sample_values(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """MIDES values of a sample (v3.4): ``preparedAt`` is an ISO 8601 date or
    date-time, ``reuseCycle`` is not negative, ``recoveredFraction`` is in
    (0, 1], and a weighed mass and its balance resolution are positive."""
    sev = cfg.severity_for("SMP002", Severity.ERROR)
    issues: list[Issue] = []

    def bad(path: str, field: str, value, why: str) -> None:
        issues.append(Issue("SMP002", sev, path, f"{field} = {value!r} {why}",
                            {"field": field, "value": value}))

    for si, sample in enumerate(doc.get("sample", []) or []):
        base = json_pointer("sample", si)
        at = sample.get("preparedAt")
        if at is not None and not (isinstance(at, str) and _iso_8601(at)):
            bad(base + json_pointer("preparedAt"), "preparedAt", at,
                "is not an ISO 8601 date or date-time")
        cycle = sample.get("reuseCycle")
        if cycle is not None and cycle < 0:
            bad(base + json_pointer("reuseCycle"), "reuseCycle", cycle, "is negative")
        frac = sample.get("recoveredFraction")
        if frac is not None and not (0 < frac <= 1):
            bad(base + json_pointer("recoveredFraction"), "recoveredFraction", frac,
                "is outside (0, 1]")
        for wi, w in enumerate((sample.get("preparation") or {}).get("weighing") or []):
            for field in ("mass", "balanceResolution"):
                value = w.get(field)
                if value is not None and value <= 0:
                    bad(base + json_pointer("preparation", "weighing", wi, field), field,
                        value, "is not positive")
    return issues
