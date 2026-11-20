"""L7 — cross-document / ontology consistency (EXT00x).

Opt-in (``Config.allow_external``): these check a document against external or
ontological references. They are written to work offline where possible — InChI
formula consistency and QUDT-crosswalk resolution need no network; only live DOI
resolution would, and EXT003 validates DOI *form* offline (live resolution is a
further extension).
"""

from __future__ import annotations

import re

from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def _inchi_formula(inchi) -> str | None:
    """The molecular-formula layer of a standard InChI, or None (multi-component
    or malformed InChIs are skipped)."""
    if not isinstance(inchi, str) or not inchi.startswith("InChI="):
        return None
    parts = inchi.split("/")
    if len(parts) < 2:
        return None
    formula = parts[1]
    if not formula or "." in formula or ";" in formula:
        return None
    return formula


@rule("EXT001", level=7, severity=Severity.WARNING)
def ext001_formula_consistency(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``molecularFormula`` agrees with the formula layer of ``standardInChI``."""
    sev = cfg.severity_for("EXT001", Severity.WARNING)
    issues: list[Issue] = []
    for ci, comp in enumerate(doc.get("compound", []) or []):
        declared = comp.get("molecularFormula")
        from_inchi = _inchi_formula(comp.get("standardInChI"))
        if declared and from_inchi and declared.strip() != from_inchi:
            issues.append(
                Issue("EXT001", sev, json_pointer("compound", ci, "molecularFormula"),
                      f"molecularFormula {declared!r} disagrees with standardInChI "
                      f"formula {from_inchi!r}",
                      {"molecularFormula": declared, "inchiFormula": from_inchi})
            )
    return issues


@rule("EXT002", level=7, severity=Severity.WARNING)
def ext002_quantity_in_qudt(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Each ``QuantityKind`` resolves in the QUDT crosswalk (else 'unmapped')."""
    sev = cfg.severity_for("EXT002", Severity.WARNING)
    from fairfluids.semantics.qudt import quantity_iri, unmapped_reason

    issues: list[Issue] = []

    def check(quantity, path: str) -> None:
        if quantity and quantity_iri(quantity) is None:
            reason = unmapped_reason(quantity)
            issues.append(
                Issue("EXT002", sev, path,
                      f"QuantityKind {quantity!r} is not mapped in the QUDT crosswalk"
                      + (f" ({reason})" if reason else ""),
                      {"quantity": quantity, "reason": reason})
            )

    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputDimension", "outputDimension"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                check(dim.get("quantity"), json_pointer("stateSpace", ssi, key, dmi, "quantity"))
    return issues


@rule("EXT003", level=7, severity=Severity.WARNING)
def ext003_doi_form(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Citation DOIs are well-formed (``10.<registrant>/<suffix>``). Live
    resolution against doi.org is a further opt-in extension."""
    sev = cfg.severity_for("EXT003", Severity.WARNING)
    issues: list[Issue] = []

    def check(cit, path: str) -> None:
        if not isinstance(cit, dict):
            return
        doi = cit.get("doi")
        if doi is not None and not _DOI_RE.match(str(doi)):
            issues.append(
                Issue("EXT003", sev, path + json_pointer("doi"),
                      f"malformed DOI {doi!r}", {"doi": doi})
            )

    check(doc.get("citation"), json_pointer("citation"))
    for di, ds in enumerate(doc.get("dataset", []) or []):
        check(ds.get("citation"), json_pointer("dataset", di, "citation"))
    return issues
