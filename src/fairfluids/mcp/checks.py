"""Deterministic checks on an assembled document.

Prompting cannot make an extraction trustworthy; checking can. Everything here
runs without an LLM and either passes or names the value, field or rule that
failed:

``validator``        the full L1–L7 semantic validator, as a hard gate.
``sources``          every mapping still names a table of a registered file, so
                     a re-parse cannot leave a mapping describing a different
                     table than the one it was written for.
``round_trip``       every measured value in the document must occur in a
                     parsed table cell — the check that turns "the code copies
                     the numbers" from a claim into something verified.
``declared_values``  the coordinates a mapping *declares* (what "x1 = 0.25" in
                     a header means) must be supported by that header's text.
                     This is the one place a number is typed into a mapping.
``anchors``          every fragment's quote is re-checked against the parsed
                     source, so a document cannot carry an unverified claim.
``identity``         compound identifiers are checked against each other
                     offline (CAS check digit, InChIKey shape, formula vs.
                     molecular weight), catching plausible-looking inventions.

What none of them can catch is a mapping that reads the right cells under the
wrong name — density declared as viscosity. That is what human review is for,
and why nothing is promoted past ``unreviewed`` automatically.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from fairfluids.ingest.tabular import read_table

from .anchors import verify_across
from .workspace import Workspace


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    findings: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "check": self.name,
            "passed": self.passed,
            "detail": self.detail,
            "findings": self.findings[:50],
            "n_findings": len(self.findings),
        }


# ---------------------------------------------------------------------------
# Numeric round trip
# ---------------------------------------------------------------------------


def check_round_trip(workspace: Workspace, document: dict) -> CheckResult:
    """Every per-point value in the document must occur in a parsed table cell.

    This is the check that makes "the code copies the numbers" verifiable rather
    than merely asserted: a value the tables do not contain was invented or
    mistyped somewhere between cell and document.

    Membership, not multiplicity. Melting a wide table repeats its id column
    once per melted column, so counts legitimately differ; requiring them to
    match would fail on correct input, and a check that cries wolf gets ignored.

    Only per-point values are compared. Fixed conditions — a constant, or the
    composition a wide table encodes in its header — are declared in the
    mapping rather than read from cells, so they are checked against the header
    text by :func:`check_declared_values` instead.

    What it cannot catch: a mapping that reads the right cells under the wrong
    name (density declared as viscosity), or a duplicated row. No numeric check
    can — that is what human review is for.
    """
    findings: list[dict] = []
    mapped = workspace.mapped_tables()
    if not mapped:
        return CheckResult("round_trip", True, "no mapped tables to compare")

    stored = _datapoint_values(document)

    source: list[float] = []
    for table_id in mapped:
        csv_path = workspace.table_csv_path(table_id)
        if not csv_path.exists():
            findings.append({"table": table_id, "issue": "parsed CSV missing"})
            continue
        source.extend(_numbers_in_frame(read_table(csv_path)))

    in_source = {round(v, 12) for v in source}
    invented = sorted({v for v in stored if round(v, 12) not in in_source})
    for value in invented[:50]:
        findings.append(
            {"issue": "value in the document does not occur in any parsed table", "value": value}
        )

    unused = len({round(v, 12) for v in source} - {round(v, 12) for v in stored})
    detail = f"{len(stored)} measured value(s), all found in the tables"
    if invented:
        detail = f"{len(invented)} distinct value(s) are in no parsed table"
    elif unused:
        detail += f"; {unused} distinct table number(s) not ingested (unmapped columns)"
    return CheckResult("round_trip", not invented, detail, findings)


def check_declared_values(workspace: Workspace, document: dict) -> CheckResult:
    """Numbers the mapping *declares* must be supported by the table's header.

    A wide table's composition comes from reading "x1 = 0.25" in the header, and
    that reading is the one place where a person types a number into the
    mapping. So each declared coordinate is checked against the header it claims
    to interpret — a mistyped or invented coordinate is caught here.
    """
    from fairfluids.ingest.tabular import load_spec

    from .anchors import _numbers

    findings: list[dict] = []
    checked = 0
    for table_id in workspace.mapped_tables():
        spec = load_spec(workspace.mapping_path(table_id))
        if spec.reshape is None:
            continue
        for header, coordinates in spec.reshape.columns.items():
            in_header = set(_numbers(header))
            for name, value in coordinates.items():
                checked += 1
                if not _numbers(str(value)):
                    continue
                token = _numbers(str(value))[0]
                # A complement (0.75 from "x1 = 0.25") is legitimate and cannot
                # be read off the header, so only a stated value is required.
                if token not in in_header and _complement_token(value) not in in_header:
                    findings.append(
                        {
                            "table": table_id,
                            "column": header,
                            "issue": f"{name} = {value} is not supported by the header text",
                        }
                    )
    return CheckResult(
        "declared_values",
        not findings,
        f"{checked} declared coordinate(s) checked against their column headers",
        findings,
    )


def _complement_token(value: Any) -> str:
    from .anchors import _numbers

    try:
        tokens = _numbers(str(round(1.0 - float(value), 12)))
    except (TypeError, ValueError):
        return ""
    return tokens[0] if tokens else ""


def _datapoint_values(document: dict) -> list[float]:
    """Every number attached to a DataPoint — the values read from cells."""
    out: list[float] = []
    for dataset in document.get("dataset", []) or []:
        for series in dataset.get("series", []) or []:
            for point in series.get("datapoint", []) or []:
                for slot in ("inputValue", "outputValue"):
                    for value in point.get(slot, []) or []:
                        if isinstance(value.get("value"), (int, float)):
                            out.append(float(value["value"]))
    return out


_CELL_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _numbers_in_frame(df: Any) -> list[float]:
    """Every number appearing in a parsed table, including inside a cell.

    A published cell is often not just a number: ``416.0 ± 2.4`` carries the
    uncertainty with the value, ``3.17 @30°C`` carries a condition. Coercing the
    column would read all of those as missing, and then every genuine value
    would look invented — a check that fails on correct input gets switched off.
    So numbers are read out of the cell's text.
    """
    out: list[float] = []
    for column in df.columns:
        for cell in df[column].tolist():
            if isinstance(cell, (int, float)):
                if cell == cell:  # not NaN
                    out.append(float(cell))
                continue
            if isinstance(cell, str):
                out.extend(float(t) for t in _CELL_NUMBER.findall(cell))
    return out


# ---------------------------------------------------------------------------
# Validator
# ---------------------------------------------------------------------------


def check_validator(document: dict, *, allow_external: bool = False) -> CheckResult:
    from fairfluids.validation import Config, validate

    report = validate(document, config=Config(allow_external=allow_external))
    findings = [i.to_dict() for i in report.issues if str(i.severity) != "INFO"]
    return CheckResult(
        "validator",
        report.ok(),
        f"{len(report.errors())} error(s), {len(report.warnings())} warning(s)",
        findings,
    )


# ---------------------------------------------------------------------------
# Anchors
# ---------------------------------------------------------------------------


def check_anchors(workspace: Workspace) -> CheckResult:
    """Re-verify every fragment's quote against the file it was found in.

    Against *that* file specifically, not against the workspace at large. A
    fragment records which source it came from, so re-parsing or replacing that
    source must invalidate it rather than let a quote drift to a coincidental
    match elsewhere in the submission.
    """
    texts = workspace.texts()
    findings: list[dict] = []
    n = 0
    for fragment in workspace.fragments():
        if fragment.review == "rejected":
            continue
        n += 1
        claimed = fragment.anchor.source
        if claimed is not None and claimed not in texts:
            findings.append(
                {
                    "fragment": fragment.fragmentID,
                    "kind": fragment.kind,
                    "issue": f"anchored in source {claimed!r}, which is no longer registered",
                    "score": 0.0,
                }
            )
            continue

        scope = {claimed: texts[claimed]} if claimed else texts
        _, result = verify_across(fragment.anchor.quote, scope)
        if not result.verified:
            findings.append(
                {
                    "fragment": fragment.fragmentID,
                    "kind": fragment.kind,
                    "source": claimed,
                    "issue": result.reason,
                    "score": round(result.score, 3),
                }
            )

    return CheckResult(
        "anchors",
        not findings,
        f"{n - len(findings)}/{n} fragment(s) anchored in the source they name",
        findings,
    )


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


def check_sources(workspace: Workspace) -> CheckResult:
    """Every mapping must still name a table of a registered source.

    A mapping describes the columns of one specific parsed table. If its source
    is gone or was re-parsed, the mapping may now be reading a *different*
    table — the article's densities replaced by the supporting information's
    viscosities, with the old column names still attached. No numeric check can
    see that afterwards, because the values are all genuinely present in a
    parsed cell. So it is caught structurally, here.
    """
    findings: list[dict] = []
    known = set(t["table_id"] for t in workspace.tables())
    registered = set(workspace.source_ids())

    for table_id in workspace.mapped_tables():
        if table_id in known:
            continue
        source_id = workspace.source_of_table(table_id)
        findings.append(
            {
                "table": table_id,
                "issue": "mapped, but no such table exists"
                + (
                    f"; its source {source_id!r} is not registered"
                    if source_id and source_id not in registered
                    else " in any registered source"
                ),
            }
        )

    unmapped_sources = [
        s.source_id
        for s in workspace.sources()
        if s.n_tables and not any(m.startswith(f"{s.source_id}_") for m in workspace.mapped_tables())
    ]
    detail = f"{len(workspace.mapped_tables())} mapping(s) over {len(registered)} source(s)"
    if unmapped_sources and not findings:
        detail += f"; nothing mapped from {unmapped_sources} yet"
    return CheckResult("sources", not findings, detail, findings)


# ---------------------------------------------------------------------------
# Compound identity
# ---------------------------------------------------------------------------


def check_identity(document: dict) -> CheckResult:
    """Cross-check each compound's identifiers against each other, offline.

    An LLM asked for a CAS number will produce a well-formed one whether or not
    it knows the right answer, so the identifiers are checked for internal
    agreement rather than taken on trust.
    """
    findings: list[dict] = []
    n = 0
    for compound in document.get("compound", []) or []:
        n += 1
        cid = compound.get("compoundID")
        formula = compound.get("molecularFormula")
        inchi_key = compound.get("standardInChIKey")
        cas = compound.get("casNumber")

        if inchi_key and not _inchikey_well_formed(inchi_key):
            findings.append(
                {"compound": cid, "issue": f"InChIKey {inchi_key!r} is malformed"}
            )
        if cas and not _cas_checksum_ok(cas):
            findings.append(
                {"compound": cid, "issue": f"CAS {cas!r} fails its check digit"}
            )
        if formula:
            try:
                from fairfluids.enrichment.formula import molar_mass_from_formula

                mass = molar_mass_from_formula(formula)
            except Exception:
                findings.append(
                    {"compound": cid, "issue": f"formula {formula!r} cannot be parsed"}
                )
            else:
                stated = compound.get("molecularWeight")
                if stated and abs(stated - mass) > max(0.5, 0.01 * mass):
                    findings.append(
                        {
                            "compound": cid,
                            "issue": f"molecularWeight {stated} disagrees with "
                            f"{formula} ({mass:.2f} g/mol)",
                        }
                    )
    return CheckResult(
        "identity", not findings, f"{n} compound(s) checked", findings
    )


def _inchikey_well_formed(key: str) -> bool:
    import re

    return bool(re.fullmatch(r"[A-Z]{14}-[A-Z]{10}-[A-Z]", str(key).strip()))


def _cas_checksum_ok(cas: str) -> bool:
    """CAS numbers carry a check digit; a fabricated one usually fails it."""
    import re

    m = re.fullmatch(r"(\d{2,7})-(\d{2})-(\d)", str(cas).strip())
    if not m:
        return False
    digits = (m.group(1) + m.group(2))[::-1]
    total = sum((i + 1) * int(d) for i, d in enumerate(digits))
    return total % 10 == int(m.group(3))


# ---------------------------------------------------------------------------
# Suite
# ---------------------------------------------------------------------------


def run_all(
    workspace: Workspace, document: dict, *, allow_external: bool = False
) -> dict:
    """Run every check and summarise. ``passed`` is the gate for publishing."""
    results = [
        check_validator(document, allow_external=allow_external),
        check_sources(workspace),
        check_round_trip(workspace, document),
        check_declared_values(workspace, document),
        check_anchors(workspace),
        check_identity(document),
    ]
    return {
        "passed": all(r.passed for r in results),
        "checks": [r.as_dict() for r in results],
    }
