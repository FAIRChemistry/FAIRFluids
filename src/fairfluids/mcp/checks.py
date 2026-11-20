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
from typing import Any, Optional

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
    name (density declared as viscosity), a duplicated row, or a declared
    `scale` applied to the wrong column — the factor widens what counts as
    found. No numeric check can — that is what human review is for.
    """
    findings: list[dict] = []
    mapped = workspace.mapped_tables()
    if not mapped:
        return CheckResult("round_trip", True, "no mapped tables to compare")

    stored = _datapoint_values(document)

    from fairfluids.ingest.tabular import load_spec

    source: list[float] = []
    for table_id in mapped:
        csv_path = workspace.table_csv_path(table_id)
        if not csv_path.exists():
            findings.append({"table": table_id, "issue": "parsed CSV missing"})
            continue
        numbers = _numbers_in_frame(read_table(csv_path))
        source.extend(numbers)
        # A column whose header carries a factor ("V_m^E x 10^6") reaches the
        # document scaled, so the printed digits alone would look invented. The
        # factors this table declares are admitted alongside them.
        scales = {
            s.scale for s in load_spec(workspace.mapping_path(table_id)).columns.values()
            if s.scale is not None
        }
        for scale in scales:
            source.extend(v * scale for v in numbers)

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


def check_text_layer(workspace: Workspace, document: dict) -> CheckResult:
    """No value in the document may come from a cell the parser made up.

    At parse time every table is counted against the PDF's own text layer (see
    :mod:`fairfluids.mcp.textlayer`); a number the cells hold more often than the
    typeset text is suspect — an en dash read as ``1`` is the known case. This
    fails only when such a number actually reached the document. A suspect cell
    in a column nobody mapped (a "Lit." column) is reported, not failed on.

    The round trip cannot see this: it asks whether a document value occurs in
    *some* cell, and the invented ``1`` does — it is in the cell it was invented in.

    A table with no text layer to compare against (a scanned PDF, a content list
    registered without its PDF, a workspace parsed before this check existed) is
    listed as unverified. That does not fail the build; it is said, so that
    nobody reads "passed" as "checked".
    """
    from fairfluids.ingest.tabular import load_spec

    mapped = workspace.mapped_tables()
    if not mapped:
        return CheckResult("text_layer", True, "no mapped tables to compare")

    stored = {round(v, 12) for v in _datapoint_values(document)}
    findings: list[dict] = []
    unverified: list[str] = []
    harmless = 0
    for table_id in mapped:
        table = workspace.get_table(table_id) or {}
        result = table.get("text_layer") or {}
        status = result.get("status")
        if status not in ("ok", "mismatch"):
            unverified.append(table_id)
            continue
        if status == "ok":
            continue
        scales = {1.0}
        mapping = workspace.mapping_path(table_id)
        if mapping.exists():
            scales |= {
                s.scale for s in load_spec(mapping).columns.values() if s.scale is not None
            }
        for item in result.get("invented", []):
            value = float(item["number"])
            candidates = {round(sign * value * scale, 12) for scale in scales for sign in (1, -1)}
            if candidates & stored:
                findings.append({
                    "table": item.get("table", table_id),
                    "issue": "a number the PDF text does not contain reached the document",
                    "number": item["number"],
                    "in_cells": item["in_cells"],
                    "in_pdf_text": item["in_pdf_text"],
                    "cells": item["cells"],
                })
            else:
                harmless += 1

    if findings:
        detail = (f"{len(findings)} number(s) the parser added to a table are in the "
                  "document — correct the cell or leave the column unmapped")
    else:
        detail = f"{len(mapped) - len(unverified)} mapped table(s) agree with the PDF text"
        if harmless:
            detail += f"; {harmless} suspect number(s) only in unmapped cells"
    if unverified:
        detail += f"; unverified (no text layer to compare): {', '.join(unverified)}"
    return CheckResult("text_layer", not findings, detail, findings)


#: What a liquid-phase measurement can plausibly be, per QuantityKind, in the
#: SI-ish unit the document stores. Deliberately wide: the point is to catch a
#: misplaced decimal or a unit read off the wrong header, not to second-guess
#: an unusual fluid. A value outside these is reported, never rejected.
_PLAUSIBLE: dict[str, tuple[float, float, str]] = {
    "temperature": (150.0, 800.0, "K"),
    "pressure": (0.1, 1e6, "kPa"),
    "density": (0.3, 4.0, "g/cm3"),
    "speed_of_sound": (500.0, 3000.0, "m/s"),
    "viscosity": (1e-4, 1e6, "mPa.s"),
    "mole_fraction": (0.0, 1.0, "1"),
    "mass_fraction": (0.0, 1.0, "1"),
    "volume_fraction": (0.0, 1.0, "1"),
}


def check_plausibility(document: dict) -> CheckResult:
    """Values that are numerically faithful but physically impossible.

    The round trip proves a number came from a cell; it cannot notice that the
    cell was read under the wrong header, or that a factor of ten went missing
    in a scale. A density of 11.85 g/cm³ passes every other check in this file
    and is wrong on sight.

    Reported, never failed: the ranges are wide but they are still a prior
    about fluids, and a check that blocks a publication on a prior is a check
    people learn to switch off. Unit mismatches are skipped rather than
    converted — saying "this is not in the unit I know how to judge" is honest;
    converting silently is how the wrong number gets confirmed.
    """
    dimensions = {
        d.get("dimensionID"): d
        for space in document.get("stateSpace", []) or []
        for key in ("inputDimension", "outputDimension")
        for d in space.get(key, []) or []
    }

    findings: list[dict] = []
    n = 0
    for dataset in document.get("dataset", []) or []:
        for series in dataset.get("series", []) or []:
            for point in series.get("datapoint", []) or []:
                for key in ("inputValue", "outputValue"):
                    for value in point.get(key, []) or []:
                        dimension = dimensions.get(value.get("dimensionID")) or {}
                        rule = _PLAUSIBLE.get(str(dimension.get("quantity")))
                        if rule is None:
                            continue
                        low, high, unit = rule
                        if (dimension.get("unit") or {}).get("ucumCode") != unit:
                            continue
                        n += 1
                        number = value.get("value")
                        if number is None or low <= number <= high:
                            continue
                        findings.append(
                            {
                                "series": series.get("seriesID"),
                                "datapoint": point.get("datapointID"),
                                "issue": f"{dimension.get('quantity')} = {number} {unit} "
                                f"is outside {low}-{high} {unit} for a liquid",
                                "severity": "warning",
                            }
                        )

    return CheckResult(
        "plausibility",
        True,  # a prior about fluids must not block a publication
        f"{n} value(s) in a range this check knows; {len(findings)} outside it",
        findings[:50],
    )


def check_completeness(document: dict) -> CheckResult:
    """Series of one system that measure different numbers of points.

    Twelve compositions for one mixture and thirteen for the next is usually
    real — but it is also what a dropped row, a mis-set group heading or a
    footnote marker eating a value looks like. Worth a glance, not a refusal.
    """
    findings: list[dict] = []
    n = 0
    for dataset in document.get("dataset", []) or []:
        series = dataset.get("series", []) or []
        if len(series) < 2:
            continue
        n += len(series)
        sizes = {s.get("seriesID"): len(s.get("datapoint", []) or []) for s in series}
        if len(set(sizes.values())) > 1:
            findings.append(
                {
                    "dataset": dataset.get("datasetID"),
                    "issue": "series of one system hold different numbers of points: "
                    f"{sizes}",
                    "severity": "note",
                }
            )
    return CheckResult(
        "completeness",
        True,
        f"{n} series compared within their system; {len(findings)} uneven",
        findings,
    )


def check_duplicates(document: dict) -> CheckResult:
    """The same measurement reported twice, from two tables of one paper.

    Mixture tables run from x₁ = 0.0000 to 1.0000, and those two rows are pure
    compounds — which the paper usually also tabulates separately, alongside
    the literature. Map both tables and the pure-compound points arrive twice.

    The convention this enforces: **an endpoint stays where it was printed, and
    is ingested once.** The engine already gives it its own System (a
    composition of one component is not the mixture), so nothing needs
    dropping — but the same point arriving from two tables does need saying,
    because averaging or double-counting it later is silent.
    """

    def signature(series: dict, point: dict) -> tuple:
        composition = tuple(sorted(
            (e.get("compoundID"), round(float(e.get("value") or 0), 9))
            for condition in series.get("condition", []) or []
            for e in ((condition.get("composition") or {}).get("entry") or [])
        ))
        values = tuple(sorted(
            (v.get("dimensionID"), round(float(v.get("value") or 0), 12))
            for key in ("inputValue", "outputValue")
            for v in point.get(key, []) or []
        ))
        return composition, values

    seen: dict[tuple, list[str]] = {}
    n = 0
    for dataset in document.get("dataset", []) or []:
        for series in dataset.get("series", []) or []:
            for point in series.get("datapoint", []) or []:
                n += 1
                key = signature(series, point)
                seen.setdefault(key, []).append(
                    f"{series.get('seriesID')}/{point.get('datapointID')}"
                )

    findings = [
        {
            "datapoints": where,
            "issue": "the same composition and the same values, reported twice — "
            "usually a pure-component endpoint taken from the mixture table and "
            "from the pure-compound table. Ingest it once.",
            "severity": "warning",
        }
        for key, where in seen.items()
        if len(where) > 1 and key[1]
    ]
    return CheckResult(
        "duplicates",
        not findings,
        f"{n} datapoint(s) compared; {len(findings)} reported more than once",
        findings[:50],
    )


def check_declared_values(workspace: Workspace, document: dict) -> CheckResult:
    """Every number the mapping *declares* must stand in the source.

    A mapping copies cell values, which the round trip checks. The numbers a
    model *types* into it are what no other check sees:

    * a wide table's coordinates, read from headers such as "x1 = 0.25" —
      checked against that header (the complement 0.75 counts);
    * constants held for the whole table (pressure, a molality), a fixed
      composition stated in a caption, and uncertainties from footnotes — each
      needs its ``quote``, the quote must be found in the parsed source, and
      the number must be printed in the quote.
    """
    from fairfluids.ingest.tabular import load_spec

    from .anchors import _numbers, number_in_quote, verify_across

    texts = workspace.texts(None)
    findings: list[dict] = []
    checked = 0

    def anchored(table_id: str, what: str, value: Any, quote: Optional[str], *,
                 complement: bool = False) -> None:
        nonlocal checked
        checked += 1
        if not quote:
            findings.append({"table": table_id, "issue": f"{what} = {value} has no quote"})
            return
        _found_in, check = verify_across(quote, texts)
        if not check.verified:
            findings.append({"table": table_id,
                             "issue": f"{what}: the quote is not in the source ({check.reason})"})
        elif not number_in_quote(value, quote, complement=complement):
            findings.append({"table": table_id,
                             "issue": f"{what} = {value} is not printed in its quote"})

    for table_id in workspace.mapped_tables():
        spec = load_spec(workspace.mapping_path(table_id))
        if spec.reshape is not None:
            for header, coordinates in spec.reshape.columns.items():
                in_header = set(_numbers(header))
                for name, value in coordinates.items():
                    checked += 1
                    if not _numbers(str(value)):
                        continue
                    token = _numbers(str(value))[0]
                    # A complement (0.75 from "x1 = 0.25") is legitimate and
                    # cannot be read off the header; only a stated value is required.
                    if token not in in_header and _complement_token(value) not in in_header:
                        findings.append(
                            {
                                "table": table_id,
                                "column": header,
                                "issue": f"{name} = {value} is not supported by the header text",
                            }
                        )
        for const in spec.constants:
            anchored(table_id, f"constant {const.quantity}", const.value, const.quote)
            if const.uncertainty is not None:
                anchored(table_id, f"u({const.quantity})", const.uncertainty.value,
                         const.uncertainty.quote)
        if spec.composition is not None:
            # A fraction may be printed as its complement (x_water = 0.2 for a
            # glycerol entry of 0.8); a molality has no complement.
            fractions = spec.composition.type != "molality"
            for compound, value in spec.composition.entry.items():
                anchored(table_id, f"composition {compound}", value,
                         spec.composition.quote, complement=fractions)
        for column, unc in spec.uncertainties.items():
            anchored(table_id, f"u({column})", unc.value, unc.quote)
    return CheckResult(
        "declared_values",
        not findings,
        f"{checked} typed number(s) in the mapping checked against the source",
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


def check_uncertainties(workspace: Workspace) -> CheckResult:
    """One paper must not state two different uncertainties for one quantity.

    Papers do it anyway: the article's tables carry u(ρ) = 0.05 g·cm⁻³ while
    the supporting information gives 0.01 g·cm⁻³ for the same pure compounds.
    Whichever is right, taking both and saying nothing publishes a document
    whose error bars disagree with each other. So the contradiction is reported
    with the footnotes that state it, for a person to resolve against the paper.

    Only footnote-stated values are compared. Per-row uncertainties differ
    legitimately from row to row — that is what a column of them is for.
    """
    from fairfluids.ingest.tabular import load_spec

    stated: dict[tuple[str, str], list[dict]] = {}
    for table_id in workspace.mapped_tables():
        spec = load_spec(workspace.mapping_path(table_id))
        for column, u in spec.uncertainties.items():
            quantity = spec.columns[column].quantity or "mole_fraction"
            stated.setdefault((quantity, u.unit or "1"), []).append(
                {"table": table_id, "column": column, "value": u.value, "quote": u.quote}
            )

    findings = []
    for (quantity, unit), entries in sorted(stated.items()):
        values = {e["value"] for e in entries}
        if len(values) > 1:
            findings.append(
                {
                    "quantity": quantity,
                    "unit": unit,
                    "issue": f"stated as {sorted(values)} in different tables of the "
                    "same paper — read both footnotes and keep the one that applies",
                    "stated_in": entries,
                    "severity": "warning",
                }
            )

    n = sum(len(e) for e in stated.values())
    return CheckResult(
        "uncertainties",
        not findings,
        f"{n} uncertainty/ies stated for a whole column, over {len(stated)} quantity/ies",
        findings,
    )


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

    mapped = workspace.mapped_tables()
    for source in workspace.sources():
        has_mappings = any(m.startswith(f"{source.source_id}_") for m in mapped)
        if source.no_data_reason and has_mappings:
            findings.append(
                {
                    "source": source.source_id,
                    "issue": "recorded as holding no data, yet something was mapped from it",
                    "reason": source.no_data_reason,
                }
            )

    unmapped_sources = [
        s.source_id
        for s in workspace.sources()
        if s.n_tables
        and not s.no_data_reason
        and not any(m.startswith(f"{s.source_id}_") for m in mapped)
    ]
    no_data = [s.source_id for s in workspace.sources() if s.no_data_reason]
    detail = f"{len(mapped)} mapping(s) over {len(registered)} source(s)"
    if unmapped_sources and not findings:
        detail += f"; nothing mapped from {unmapped_sources} yet"
    if no_data:
        detail += f"; {no_data} recorded as holding no data"
    return CheckResult("sources", not findings, detail, findings)


# ---------------------------------------------------------------------------
# Compound identity
# ---------------------------------------------------------------------------


def check_identity(document: dict, *, online: bool = False) -> CheckResult:
    """Cross-check each compound's identifiers, offline and — opt-in — at PubChem.

    An LLM asked for a CAS number will produce a well-formed one whether or not
    it knows the right answer, so the identifiers are checked for internal
    agreement rather than taken on trust. Internal agreement is the limit of
    what can be established without leaving the machine: ``67-48-2`` fails its
    check digit and is caught, while ``56-81-5`` on the wrong compound is a
    perfectly valid number and is not.

    With *online*, each compound is additionally looked up at PubChem and its
    identifiers compared with the record — the only way to catch a plausible
    number attached to the wrong substance. It is opt-in because it needs the
    network and because a paper may legitimately describe something PubChem
    does not know.
    """
    findings: list[dict] = []
    n = 0
    n_resolved = 0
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

        if online:
            record, how = _pubchem_record(compound)
            if record:
                n_resolved += 1
                findings.extend(_pubchem_findings(compound, record, resolved_by=how))
            else:
                findings.append(
                    {
                        "compound": cid,
                        "issue": "not found at PubChem"
                        + (f" by {how}" if how else ""),
                        "severity": "note",
                    }
                )

    findings.extend(_shared_identifiers(document.get("compound", []) or []))

    failures = [f for f in findings if f.get("severity") != "note"]
    detail = f"{n} compound(s) checked"
    if online:
        detail += f", {n_resolved} confirmed against PubChem"
    return CheckResult("identity", not failures, detail, findings)


def _shared_identifiers(compounds: list[dict]) -> list[dict]:
    """Two compounds under one CAS number: distinct grade, or the same thing twice.

    PEG 200, 400 and 600 share CAS 25322-68-3 and differ only in average molar
    mass — three real components that an identifier check would otherwise read
    as one substance declared three times. So a shared number is a finding only
    when nothing else tells them apart; when the molar masses differ, the
    declaration is doing exactly what it should and is left alone.
    """
    by_cas: dict[str, list[dict]] = {}
    for compound in compounds:
        cas = compound.get("casNumber")
        if cas:
            by_cas.setdefault(str(cas).strip(), []).append(compound)

    findings = []
    for cas, group in sorted(by_cas.items()):
        if len(group) < 2:
            continue
        ids = [c.get("compoundID") for c in group]
        masses = {c.get("molecularWeight") for c in group}
        if len(masses) == len(group) and None not in masses:
            findings.append(
                {
                    "compounds": ids,
                    "issue": f"share CAS {cas} but differ in molar mass "
                    f"{sorted(m for m in masses if m is not None)} — read as "
                    "distinct grades of one polydisperse substance",
                    "severity": "note",
                }
            )
        else:
            findings.append(
                {
                    "compounds": ids,
                    "issue": f"share CAS {cas} with nothing to tell them apart. "
                    "Give each its average molar mass if they are different "
                    "grades, or declare one compound.",
                }
            )
    return findings


def _pubchem_record(compound: dict) -> tuple[Optional[dict], str]:
    """Look one compound up at PubChem, and say which identifier found it.

    Deliberately not :func:`~fairfluids.enrichment.pubchem.enrich_compound`:
    that lets the caller's identifiers overwrite the fetched ones, which is
    right when filling gaps and useless when checking them — the declared value
    would end up compared against itself.
    """
    from fairfluids.enrichment import pubchem

    attempts = (
        ("pubChemID", lambda v: int(v)),
        ("standardInChI", pubchem.search_cid_by_inchi),
        ("smiles", pubchem.search_cid_by_smiles),
        ("commonName", pubchem.search_cid_by_name),
    )
    tried = ""
    for field_name, resolve in attempts:
        value = compound.get(field_name)
        if not value:
            continue
        tried = field_name
        try:
            cid = resolve(value)
        except (TypeError, ValueError):
            continue
        if cid:
            record = pubchem.fetch_compound_from_pubchem(int(cid))
            if record:
                record["_resolved_cid"] = int(cid)
                return record, field_name
    return None, tried


def _pubchem_findings(compound: dict, record: dict, *, resolved_by: str) -> list[dict]:
    """Compare the declared identifiers with PubChem's record for that compound.

    Only fields the document actually declares are compared, and only against a
    record PubChem returned — a gap is not a disagreement.
    """
    from fairfluids.enrichment import pubchem

    cid = compound.get("compoundID")
    pubchem_cid = record.get("_resolved_cid")
    where = f"PubChem CID {pubchem_cid} (found by {resolved_by})"
    findings: list[dict] = []

    for field_name in ("molecularFormula", "standardInChIKey"):
        declared, found = compound.get(field_name), record.get(field_name)
        if declared and found and str(declared).strip() != str(found).strip():
            findings.append(
                {
                    "compound": cid,
                    "issue": f"{field_name} {declared!r} disagrees with {found!r} "
                    f"at {where}",
                }
            )

    stated, found_mass = compound.get("molecularWeight"), record.get("molecularWeight")
    if stated and found_mass and abs(stated - found_mass) > max(0.5, 0.01 * found_mass):
        findings.append(
            {
                "compound": cid,
                "issue": f"molecularWeight {stated} disagrees with {found_mass} "
                f"at {where}",
            }
        )

    declared_cas = compound.get("casNumber")
    if declared_cas:
        known = pubchem.cas_numbers(pubchem_cid)
        if known and str(declared_cas).strip() not in known:
            findings.append(
                {
                    "compound": cid,
                    "issue": f"CAS {declared_cas!r} is not among the registry numbers "
                    f"{known[:4]} listed at {where}",
                }
            )
    return findings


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
    workspace: Workspace,
    document: dict,
    *,
    allow_external: bool = False,
    online: bool = False,
) -> dict:
    """Run every check and summarise. ``passed`` is the gate for publishing.

    *online* additionally checks the compounds against PubChem. Everything else
    runs offline, so a build without a network is a complete build minus that
    one confirmation.
    """
    results = [
        check_validator(document, allow_external=allow_external),
        check_sources(workspace),
        check_round_trip(workspace, document),
        check_text_layer(workspace, document),
        check_declared_values(workspace, document),
        check_uncertainties(workspace),
        check_plausibility(document),
        check_completeness(document),
        check_duplicates(document),
        check_anchors(workspace),
        check_identity(document, online=online),
    ]
    return {
        "passed": all(r.passed for r in results),
        "checks": [r.as_dict() for r in results],
    }
