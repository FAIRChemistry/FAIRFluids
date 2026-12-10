"""Fragments + mapped tables → one FAIRFluidsDocument.

Each mapped table is ingested by the ordinary tabular engine — the same code
path a scientist's spreadsheet takes — and the per-table documents are merged.
The fragments supply everything around the numbers: who published it, what the
compounds are, how the sample was prepared.

Only fragments that survived anchor verification are used. A rejected fragment
stays in the workspace as a record of what was tried, but it never reaches a
document.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from typing import Any, Optional

from fairfluids.core.document import merge_documents
from fairfluids.core.identity import canonical_ids
from fairfluids.ingest.tabular import TabularIngestError, build_document, load_spec, read_table

from .workspace import Workspace

logger = logging.getLogger(__name__)


class AssemblyError(ValueError):
    """The workspace cannot be assembled into a document."""


def _usable(workspace: Workspace, kind: str) -> list:
    """Verified (or at least not rejected) fragments of one kind."""
    return [
        f
        for f in workspace.fragments(kind=kind)
        if f.review != "rejected" and (f.anchor_check or {}).get("verified", False)
    ]


def _compounds(workspace: Workspace) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for fragment in _usable(workspace, "compound"):
        payload = dict(fragment.payload)
        cid = payload.pop("compoundID", None)
        if cid:
            out[cid] = payload
    return out


def _purities(workspace: Workspace) -> list[dict]:
    return [dict(f.payload) for f in _usable(workspace, "purity")]


def _single(workspace: Workspace, kind: str) -> Optional[dict]:
    """The first usable fragment of a kind that may only occur once."""
    found = _usable(workspace, kind)
    return dict(found[0].payload) if found else None


def assemble(workspace: Workspace, *, document_id: Optional[str] = None) -> dict:
    """Build the document this workspace currently describes."""
    mappings = workspace.mapped_tables()
    if not mappings:
        raise AssemblyError(
            "no table has been mapped yet — call map_table for at least one table"
        )

    compounds = _compounds(workspace)
    citation = _single(workspace, "citation")
    method = _single(workspace, "method")
    system = _single(workspace, "system") or {}
    document_id = document_id or _document_id(workspace, citation)

    # Every parsed table is available to a `lookup`: the formulation table that
    # says what a sample is usually holds no measurements and is never mapped.
    related = {
        t["table_id"]: workspace.table_csv_path(t["table_id"])
        for t in workspace.tables()
        if workspace.table_csv_path(t["table_id"]).exists()
    }

    per_table: list[dict] = []
    for table_id in mappings:
        spec = load_spec(workspace.mapping_path(table_id))
        # Identity and context are the workspace's, not the mapping's: a table
        # spec describes columns, everything else comes from fragments.
        from fairfluids.ingest.tabular.spec import CompoundSpec

        spec.document.documentID = document_id
        spec.compounds = {
            cid: CompoundSpec.model_validate(props) for cid, props in compounds.items()
        }
        if system:
            spec.system.name = spec.system.name or system.get("name")
            spec.system.description = spec.system.description or system.get("description")
        if method:
            from fairfluids.ingest.tabular.spec import MethodSpec

            spec.method = MethodSpec(**method)
        if citation:
            from fairfluids.ingest.tabular.spec import CitationSpec

            spec.document.citation = CitationSpec(
                **{k: v for k, v in citation.items() if k != "authors"}
            )

        csv_path = workspace.table_csv_path(table_id)
        if not csv_path.exists():
            raise AssemblyError(f"table {table_id!r} is mapped but its CSV is missing")
        try:
            doc = build_document(read_table(csv_path), spec, related=related)
        except TabularIngestError as exc:
            raise AssemblyError(f"table {table_id!r}: {exc}") from exc

        data = json.loads(doc.model_dump_json(by_alias=True, exclude_none=True))
        _namespace_ids(data, table_id)
        _stamp_source(data, workspace, table_id)
        per_table.append(data)

    merged = merge_documents(per_table)
    _apply_authors(merged, citation)
    _apply_preparation(merged, workspace, _purities(workspace))
    merged["curation"] = _curation(workspace)
    # The per-table documents were stamped before `_namespace_ids` renamed their
    # datasets and before the merge concatenated them, so their @ids no longer
    # address anything. Re-derive them over the assembled document.
    return canonical_ids(merged)


def _document_id(workspace: Workspace, citation: Optional[dict]) -> str:
    from .workspace import slugify

    doi = (citation or {}).get("doi")
    return slugify(doi) if doi else workspace.name


def _namespace_ids(doc: dict, table_id: str) -> None:
    """Make one table's dataset/state-space ids unique before merging.

    Each per-table document is built independently, so they all call their
    dataset ``dataset`` and their state space ``ss``. Merging unions
    define-once entities by id, which would silently collapse two different
    tables into one.
    """
    for state_space in doc.get("stateSpace", []) or []:
        state_space["stateSpaceID"] = f"{table_id}_{state_space['stateSpaceID']}"
    for method in doc.get("method", []) or []:
        method["methodID"] = method.get("methodID") or "method"
    for sample in doc.get("sample", []) or []:
        sample["sampleID"] = f"{table_id}_{sample['sampleID']}"
    for dataset in doc.get("dataset", []) or []:
        dataset["datasetID"] = f"{table_id}_{dataset['datasetID']}"
        dataset["stateSpaceID"] = f"{table_id}_{dataset['stateSpaceID']}"
        for series in dataset.get("series", []) or []:
            series["seriesID"] = f"{table_id}_{series['seriesID']}"
            if series.get("sampleID"):
                series["sampleID"] = f"{table_id}_{series['sampleID']}"
            for point in series.get("datapoint", []) or []:
                point["datapointID"] = f"{table_id}_{point['datapointID']}"


def _stamp_source(doc: dict, workspace: Workspace, table_id: str) -> None:
    """Record on each dataset which file its numbers were read from.

    A paper and its supporting information are different artifacts with
    different hashes, and the measurements are frequently only in the second
    one. ``Curation`` is overridable per DataSet precisely so a document
    assembled from several files can stay honest about which is which; the
    document-level record names the article.
    """
    source_id = workspace.source_of_table(table_id)
    source = workspace.get_source(source_id) if source_id else None
    if source is None:
        return
    for dataset in doc.get("dataset", []) or []:
        curation = dict(dataset.get("curation") or {})
        curation["sourceHash"] = source.sha256
        curation["description"] = (
            f"table {table_id} of {source.label or source.source_id}"
            + (f" ({Path(source.path).name})" if source.path else "")
        )
        dataset["curation"] = curation


def _apply_authors(doc: dict, citation: Optional[dict]) -> None:
    """Split 'Given Family' strings into the schema's Author objects."""
    names = (citation or {}).get("authors") or []
    if not names or not doc.get("citation"):
        return
    authors = []
    for name in names:
        parts = str(name).split()
        if not parts:
            continue
        authors.append(
            {"givenName": " ".join(parts[:-1]) or None, "familyName": parts[-1]}
        )
    doc["citation"]["author"] = [
        {k: v for k, v in a.items() if v is not None} for a in authors
    ]


def _apply_preparation(doc: dict, workspace: Workspace, purities: list[dict]) -> None:
    """Attach sample preparation, source-chemical lots and storage.

    Purity is a property of the chemical as supplied, so each purity statement
    becomes a lot under its compound (``Compound.lot``). Every series stands on
    a sample (``Series.sampleID``) mixed from the lots of its system's
    compounds. The preparation protocol stated in the text is the same for
    every sample of the paper; what a *table* says about an individual sample —
    the temperature it was synthesised at — is more specific, so it is kept:
    the shared record fills the gaps around it rather than replacing it.
    """
    prep = _single(workspace, "preparation")
    storage = _single(workspace, "storage")
    if not (prep or purities or storage):
        return

    lot_of = _attach_lots(doc, purities)
    shared = _with_units(dict(prep or {}))
    storage = _with_units(dict(storage)) if storage else None
    samples = doc.setdefault("sample", [])
    by_id = {s.get("sampleID"): s for s in samples}
    members = {
        s.get("systemID"): [c.get("compoundID") for c in s.get("component", []) or []]
        for s in doc.get("system", []) or []
    }
    for dataset in doc.get("dataset", []) or []:
        lots = [lot_of[c] for c in members.get(dataset.get("systemID"), []) if c in lot_of]
        for series in dataset.get("series", []) or []:
            if shared or lots:
                sample = by_id.get(series.get("sampleID"))
                if sample is None:
                    sample = {"sampleID": f"{series['seriesID']}_sample"}
                    samples.append(sample)
                    by_id[sample["sampleID"]] = sample
                    series["sampleID"] = sample["sampleID"]
                preparation = {**shared, **(sample.get("preparation") or {})}
                if lots:
                    preparation["sourceLot"] = lots
                sample["preparation"] = preparation
            if storage:
                series["sampleStorage"] = storage


def _with_units(fields: dict) -> dict:
    """A fragment states units as UCUM text; the schema holds UnitDefinitions."""
    return {
        k: {"ucumCode": v} if k.endswith("Unit") and isinstance(v, str) else v
        for k, v in fields.items()
    }


def _attach_lots(doc: dict, purities: list[dict]) -> dict[str, str]:
    """Each purity statement as a lot under its compound; compoundID -> lotID.

    A statement about a compound the document does not hold is left out — a
    lot needs its compound — and logged.
    """
    compounds = {c.get("compoundID"): c for c in doc.get("compound", []) or []}
    lot_of: dict[str, str] = {}
    for p in purities:
        cid = p.get("compoundID")
        compound = compounds.get(cid)
        if compound is None:
            logger.warning("purity statement for unknown compound %r left out", cid)
            continue
        lots = compound.setdefault("lot", [])
        lot: dict = {"lotID": f"{cid}_lot_{len(lots) + 1}"}
        for name in ("source", "supplier", "productNumber", "lotNumber"):
            if p.get(name):
                lot[name] = p[name]
        step = _purification_step(p)
        if step:
            lot["step"] = [step]
        lots.append(lot)
        lot_of.setdefault(cid, lot["lotID"])
    return lot_of


#: Water-content units a Materials section uses, as (field, factor to percent).
_WATER_UNITS = {
    "%": ("waterMassPercent", 1.0),
    "wt%": ("waterMassPercent", 1.0),
    "wt %": ("waterMassPercent", 1.0),
    "mass%": ("waterMassPercent", 1.0),
    "mass %": ("waterMassPercent", 1.0),
    "% (w/w)": ("waterMassPercent", 1.0),
    "ppm": ("waterMassPercent", 1e-4),  # Karl Fischer ppm are by mass
    "mol%": ("waterMolePercent", 1.0),
    "mol %": ("waterMolePercent", 1.0),
    "mass_fraction": ("waterMassPercent", 100.0),
    "mole_fraction": ("waterMolePercent", 100.0),
}


def _purification_step(p: dict) -> dict:
    """One purification step from a purity statement (the chemical as used)."""
    step: dict = {"step": 1}
    if p.get("value") is not None:
        step["purity"] = p["value"]
        if p.get("basis"):
            step["purityBasis"] = p["basis"]
    if p.get("purificationMethod"):
        step["purificationMethod"] = [p["purificationMethod"]]
    if p.get("analysisMethod"):
        step["analysisMethod"] = [p["analysisMethod"]]
    if p.get("waterContent") is not None:
        unit = (p.get("waterContentUnit") or "").strip().lower()
        target = _WATER_UNITS.get(unit)
        if target is None:
            logger.warning("water content unit %r not understood; left out", unit)
        else:
            field_name, factor = target
            step[field_name] = p["waterContent"] * factor
    return step if len(step) > 1 else {}


def _curation(workspace: Workspace) -> dict:
    """Record how this document came to exist, and how far it has been checked."""
    fragments = list(workspace.fragments())
    verified = [f for f in fragments if f.review == "verified"]
    extractors = sorted({f.extractor for f in fragments if f.extractor})
    scores = [f.confidence for f in fragments if f.confidence is not None]
    sources = workspace.sources()
    primary = sources[0] if sources else None

    # The document-level hash is the article's; each dataset carries the hash of
    # the file its own numbers came from (see _stamp_source), because a single
    # string cannot honestly stand for two artifacts.
    described = ", ".join(f"{s.source_id} ({s.n_tables} table(s))" for s in sources)

    return {
        "extractionMethod": "llm_extracted",
        "tool": "fairfluids.mcp" + (f" ({', '.join(extractors)})" if extractors else ""),
        "toolVersion": _version(),
        "date": date.today().isoformat(),
        "sourceHash": primary.sha256 if primary else None,
        # Assembly never promotes. build_document may raise this to
        # auto_validated once the checks have run (see promoted_status);
        # human_reviewed is a person's decision and no code path here sets it.
        "reviewStatus": "unreviewed",
        "confidence": round(sum(scores) / len(scores), 3) if scores else None,
        "description": (
            f"{len(workspace.mapped_tables())} table(s) mapped from {len(sources)} source(s)"
            + (f" [{described}]" if described else "")
            + f", {len(fragments)} fragment(s) extracted, {len(verified)} verified."
        ),
    }


def promoted_status(workspace: Workspace, *, checks_passed: bool) -> str:
    """The highest review status the extraction pipeline may give a document.

    ``auto_validated`` when every extracted fragment was confirmed on the
    second pass **and** the whole deterministic check suite passed; otherwise
    ``unreviewed``. The second pass is run by the same kind of model that did
    the extraction, so it can never stand in for a person: ``human_reviewed``
    is set by a human outside this package (or explicitly by a test).
    """
    fragments = list(workspace.fragments())
    all_verified = bool(fragments) and all(f.review == "verified" for f in fragments)
    return "auto_validated" if all_verified and checks_passed else "unreviewed"


def _version() -> str:
    import fairfluids

    return fairfluids.__version__


def clean(doc: Any) -> dict:
    """Drop keys whose value is None, as the serializer would."""
    if isinstance(doc, dict):
        return {k: clean(v) for k, v in doc.items() if v is not None}
    if isinstance(doc, list):
        return [clean(v) for v in doc]
    return doc
