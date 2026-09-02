"""The workflow behind the MCP tools.

Kept free of MCP decorators so it can be driven and tested directly;
:mod:`fairfluids.mcp.server` is a thin wrapper that exposes these as tools.

Every function takes a workspace name and returns a plain dict, so the whole
extraction is scriptable without an LLM in the loop.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Optional

from .anchors import verify_across
from .assemble import AssemblyError, assemble
from .checks import run_all
from .fragments import Anchor, Fragment, FragmentError, validate_payload
from .parse import ParsedDocument, ParseError, parse_pdf, sha256_of
from .workspace import PRIMARY_SOURCE, Source, Workspace, slugify


def _ws(name: str, *, root: Optional[Path] = None, create: bool = False) -> Workspace:
    return Workspace.open(name, root=root, create=create)


# ---------------------------------------------------------------------------
# 1. Parse
# ---------------------------------------------------------------------------


def _resolve_source(
    workspace: Workspace, source: Optional[str], *, replace: bool
) -> tuple[Optional[str], Optional[dict]]:
    """Decide which source slot a parse goes into, or refuse to guess.

    Adding a second file to a workspace used to overwrite the first in place
    while leaving its mappings behind, so a mapping written for the article's
    Table 1 silently came to describe the supporting information's Table S1 —
    right cells, wrong name, and no check can see it after the fact. The
    ambiguity is resolved here, by making the caller name the slot.
    """
    existing = workspace.source_ids()

    if source is None:
        if not existing:
            return PRIMARY_SOURCE, None
        return None, {
            "error": f"workspace {workspace.name!r} already has source(s) {existing}",
            "hint": "Name the file's slot: source='si' for the supporting information, "
                    "or source=<existing id> with replace=True to re-parse one.",
            "sources": existing,
        }

    sid = slugify(source)
    if sid in existing and not replace:
        n_mappings = len([m for m in workspace.mapped_tables() if m.startswith(f"{sid}_")])
        return None, {
            "error": f"source {sid!r} is already registered in workspace {workspace.name!r}",
            "hint": f"Pass replace=True to re-parse it. Its {n_mappings} mapping(s) will be "
                    "dropped, because a re-parse may move the columns they name.",
            "sources": existing,
        }
    return sid, None


def ingest_pdf(
    pdf_path: str,
    *,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    root: Optional[Path] = None,
    backend: str = "pipeline",
    device: str = "cpu",
    lang: str = "en",
) -> dict:
    """Parse a PDF into a workspace. Deterministic; no model involved.

    The first file registered becomes ``paper``. An article's supporting
    information is a *second* source in the *same* workspace
    (``source="si"``), so it shares the citation, compounds and methods while
    keeping its own text, tables and content hash.
    """
    pdf = Path(pdf_path).expanduser().resolve()
    if not pdf.exists():
        return {"error": f"PDF not found: {pdf}"}

    workspace = _ws(name or pdf.stem, root=root, create=True)
    sid, refusal = _resolve_source(workspace, source, replace=replace)
    if refusal:
        return refusal

    try:
        parsed = parse_pdf(
            pdf, workspace.parsed_dir(sid) / "mineru", backend=backend, device=device, lang=lang
        )
    except ParseError as exc:
        return {"error": str(exc), "workspace": workspace.name}

    return _store_parsed(workspace, parsed, pdf, source_id=sid, label=label)


def _store_parsed(
    workspace: Workspace,
    parsed: ParsedDocument,
    pdf: Optional[Path],
    *,
    source_id: str,
    label: Optional[str] = None,
) -> dict:
    dropped = None
    if workspace.get_source(source_id) is not None:
        # Only the derived files go; the slot stays, so re-parsing the article
        # does not demote it below the supporting information.
        dropped = workspace.purge_source_files(source_id)

    source = workspace.add_source(
        Source(
            source_id=source_id,
            path=str(pdf) if pdf else None,
            sha256=parsed.source_hash or (sha256_of(pdf) if pdf else None),
            backend=parsed.backend,
            label=label,
        ),
        parsed.markdown,
        [t.as_dict() for t in parsed.tables],
    )

    tables = workspace.tables(source_id)
    for table, parsed_table in zip(tables, parsed.tables):
        _write_table_csv(workspace, table["table_id"], parsed_table.cells)

    result = {
        "workspace": workspace.name,
        "path": str(workspace.path),
        "source": source.source_id,
        "sources": workspace.source_ids(),
        "n_tables": source.n_tables,
        "n_chars": source.n_chars,
        "tables": [
            {"table_id": t["table_id"], "caption": t["caption"], "page": t["page"],
             "n_rows": t["n_rows"], "n_cols": t["n_cols"]}
            for t in tables
        ],
        "next": "Call list_tables / describe_table, then map_table for each table "
                "holding measurements.",
    }
    if dropped:
        result["replaced"] = dropped
        result["next"] = (
            f"Re-parsed {source_id!r}; {len(dropped['mappings'])} mapping(s) were dropped "
            "and must be written again. " + result["next"]
        )
    return result


def _write_table_csv(workspace: Workspace, table_id: str, cells: list[list[str]]) -> Path:
    """Persist a parsed table as the CSV the mapping engine will read.

    The first row becomes the header verbatim — including whatever the parser
    made of it. Headers are the mapping's business, not something to clean up
    here, because a "helpful" rewrite is an unreviewable change to the source.
    """
    path = workspace.table_csv_path(table_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    width = max((len(r) for r in cells), default=0)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        for row in cells:
            writer.writerow(list(row) + [""] * (width - len(row)))
    return path


def register_parsed(
    content_list_path: str,
    *,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    root: Optional[Path] = None,
) -> dict:
    """Register a MinerU content list produced elsewhere (cloud run, cache)."""
    from .parse import read_content_list

    path = Path(content_list_path).expanduser().resolve()
    if not path.exists():
        return {"error": f"content list not found: {path}"}
    workspace = _ws(name or path.stem.replace("_content_list", ""), root=root, create=True)
    sid, refusal = _resolve_source(workspace, source, replace=replace)
    if refusal:
        return refusal
    parsed = read_content_list(path, source_hash=sha256_of(path))
    return _store_parsed(workspace, parsed, None, source_id=sid, label=label)


def list_sources(name: str, *, root: Optional[Path] = None) -> dict:
    """The files this workspace was built from, and what each contributed."""
    workspace = _ws(name, root=root)
    mapped = set(workspace.mapped_tables())
    out = []
    for source in workspace.sources():
        tables = [t["table_id"] for t in workspace.tables(source.source_id)]
        out.append(
            {
                **source.as_dict(),
                "primary": source.source_id == workspace.source_ids()[0],
                "tables": tables,
                "mapped": sorted(t for t in tables if t in mapped),
            }
        )
    return {"workspace": workspace.name, "sources": out}


def drop_source(name: str, source: str, *, root: Optional[Path] = None) -> dict:
    """Remove one parsed file, its tables and its mappings."""
    workspace = _ws(name, root=root)
    if workspace.get_source(slugify(source)) is None:
        return {"error": f"no source {source!r}; this workspace has {workspace.source_ids()}"}
    dropped = workspace.drop_source(source)
    orphaned = [
        f.fragmentID for f in workspace.fragments() if f.anchor.source == dropped["source"]
    ]
    return {
        **dropped,
        "sources": workspace.source_ids(),
        "orphaned_fragments": orphaned,
        "note": "Fragments anchored in the dropped source are kept, but will fail "
                "anchor re-verification until it is registered again."
        if orphaned
        else None,
    }


# ---------------------------------------------------------------------------
# 2. Inspect
# ---------------------------------------------------------------------------


def list_tables(
    name: str, *, source: Optional[str] = None, root: Optional[Path] = None
) -> dict:
    workspace = _ws(name, root=root)
    mapped = set(workspace.mapped_tables())
    return {
        "workspace": workspace.name,
        "sources": workspace.source_ids(),
        "tables": [
            {
                "table_id": t["table_id"],
                "source": t.get("source"),
                "caption": t["caption"],
                "page": t["page"],
                "n_rows": t["n_rows"],
                "n_cols": t["n_cols"],
                "mapped": t["table_id"] in mapped,
            }
            for t in workspace.tables(slugify(source) if source else None)
        ],
    }


def describe_table(
    name: str, table_id: str, *, max_rows: int = 20, root: Optional[Path] = None
) -> dict:
    """Show a table's caption, its header and a preview, plus nearby context.

    The surrounding markdown is included because the caption alone often does
    not say what the columns mean — the units may be defined in the text. It is
    read from the table's *own* source: a caption in the supporting information
    is explained there, not in the article.
    """
    workspace = _ws(name, root=root)
    table = workspace.get_table(table_id)
    if table is None:
        known = [t["table_id"] for t in workspace.tables()]
        return {
            "error": f"no table {table_id!r} in workspace {workspace.name!r}",
            "known_tables": known,
        }

    cells = table["cells"]
    source_id = table.get("source") or workspace.source_of_table(table_id)
    return {
        "table_id": table_id,
        "source": source_id,
        "caption": table["caption"],
        "page": table["page"],
        "shape": [table["n_rows"], table["n_cols"]],
        "header": cells[0] if cells else [],
        "rows": cells[1 : max_rows + 1],
        "context": _context_around(workspace.markdown(source_id or ""), table["caption"]),
        "csv": str(workspace.table_csv_path(table_id)),
        "next": "Write a TableSpec describing what each column means, then call "
                "map_table. Do not retype the values — the engine reads the CSV.",
    }


def _context_around(markdown: str, caption: str, *, window: int = 700) -> str:
    if not caption:
        return ""
    at = markdown.find(caption[:60])
    if at == -1:
        return ""
    return markdown[max(0, at - window) : at + window]


def read_source(
    name: str,
    *,
    source: Optional[str] = None,
    start: int = 0,
    length: int = 4000,
    root: Optional[Path] = None,
) -> dict:
    """Return a slice of one parsed file — what quotes are checked against."""
    workspace = _ws(name, root=root)
    ids = workspace.source_ids()
    if not ids:
        return {"error": f"workspace {workspace.name!r} has no parsed source yet"}
    sid = slugify(source) if source else ids[0]
    if sid not in ids:
        return {"error": f"no source {sid!r}; this workspace has {ids}"}

    text = workspace.markdown(sid)
    return {
        "workspace": workspace.name,
        "source": sid,
        "sources": ids,
        "n_chars": len(text),
        "start": start,
        "text": text[start : start + length],
    }


def find_in_source(
    name: str, query: str, *, source: Optional[str] = None, root: Optional[Path] = None
) -> dict:
    """Locate a phrase across the parsed files, so a quote can be copied exactly."""
    workspace = _ws(name, root=root)
    from .anchors import normalize

    needle = normalize(query)
    hits = []
    for sid, text in workspace.texts(slugify(source) if source else None).items():
        haystack = normalize(text)
        at = haystack.find(needle)
        while at != -1 and len(hits) < 10:
            hits.append(
                {"source": sid, "offset": at, "excerpt": haystack[max(0, at - 120) : at + 240]}
            )
            at = haystack.find(needle, at + 1)
    return {"query": query, "n_hits": len(hits), "hits": hits}


# ---------------------------------------------------------------------------
# 3. Map a table
# ---------------------------------------------------------------------------


def map_table(
    name: str, table_id: str, spec: Any, *, preview: int = 3, root: Optional[Path] = None
) -> dict:
    """Attach a mapping to a table and report what it produces.

    The spec says what the columns *mean*; the engine reads the values. A
    mapping that cannot build is rejected here with the reason, so a broken
    spec never reaches the assembled document.
    """
    from fairfluids.ingest.tabular import TabularIngestError, build_document, dump_spec, load_spec
    from fairfluids.ingest.tabular import read_table as read_csv

    workspace = _ws(name, root=root)
    csv_path = workspace.table_csv_path(table_id)
    if not csv_path.exists():
        return {"error": f"no parsed table {table_id!r} in workspace {workspace.name!r}"}

    # Compounds are registered as fragments and injected at assembly time, so a
    # mapping may legitimately reference one before it has been described.
    # Placeholders keep the two steps independent without loosening the spec
    # model, which is right to insist that a mapping declares its compounds.
    try:
        spec = load_spec(_with_placeholder_compounds(spec))
    except Exception as exc:
        return {"error": f"the mapping is not a valid TableSpec: {exc}"}

    try:
        doc = build_document(read_csv(csv_path), spec, related=_related_tables(workspace))
    except TabularIngestError as exc:
        return {"error": str(exc), "hint": "Correct the mapping and call map_table again."}

    workspace.write_mapping(table_id, dump_spec(spec))
    series = [s for ds in doc.dataset for s in ds.series]
    return {
        "table_id": table_id,
        "mapping": str(workspace.mapping_path(table_id)),
        "n_series": len(series),
        "n_datapoints": sum(len(s.datapoint) for s in series),
        "series": [
            {
                "seriesID": s.seriesID,
                "description": s.description,
                "n_datapoints": len(s.datapoint),
                # What the mapping *derived*, spelled out: a molar ratio turned
                # into mole fractions is the one place the document says
                # something the paper does not print, so it is shown for review.
                "composition": _series_composition(s),
            }
            for s in series[:preview]
        ],
        "next": "Map the remaining tables, register the citation/compounds/method "
                "fragments, then call build_document.",
    }


def _related_tables(workspace: Workspace) -> dict[str, Path]:
    """The workspace's other parsed tables, for a `lookup` to join against."""
    return {
        t["table_id"]: workspace.table_csv_path(t["table_id"])
        for t in workspace.tables()
        if workspace.table_csv_path(t["table_id"]).exists()
    }


def _series_composition(series: Any) -> Optional[dict]:
    for condition in series.condition or []:
        if condition.composition and condition.composition.entry:
            return {
                e.compoundID: round(e.value, 6) for e in condition.composition.entry
            }
    return None


def _with_placeholder_compounds(spec: Any) -> Any:
    """A copy of *spec* declaring every compound its columns mention.

    Identity comes from `compound` fragments, which may not exist yet when a
    table is first mapped; this keeps the two steps independent without
    loosening the spec model, which is right to insist on declared compounds.
    """
    import copy

    if not isinstance(spec, dict):
        return spec
    out = copy.deepcopy(spec)
    compounds = out.setdefault("compounds", {})
    for column in (out.get("columns") or {}).values():
        cid = (column or {}).get("compound")
        if cid and cid not in compounds:
            compounds[cid] = {}
    for constant in out.get("constants") or []:
        cid = (constant or {}).get("compound")
        if cid and cid not in compounds:
            compounds[cid] = {}
    for cid in (out.get("composition") or {}).get("entry", {}):
        compounds.setdefault(cid, {})
    return out


def list_mappings(name: str, *, root: Optional[Path] = None) -> dict:
    workspace = _ws(name, root=root)
    return {
        "workspace": workspace.name,
        "mapped": [
            {"table_id": t, "mapping": str(workspace.mapping_path(t))}
            for t in workspace.mapped_tables()
        ],
    }


def clear_mapping(name: str, table_id: str, *, root: Optional[Path] = None) -> dict:
    workspace = _ws(name, root=root)
    return {"table_id": table_id, "cleared": workspace.clear_mapping(table_id)}


# ---------------------------------------------------------------------------
# 4. Register a fact
# ---------------------------------------------------------------------------


def register_extraction(
    name: str,
    kind: str,
    payload: dict,
    quote: str,
    *,
    source: Optional[str] = None,
    page: Optional[int] = None,
    section: Optional[str] = None,
    extractor: Optional[str] = None,
    confidence: Optional[float] = None,
    fragment_id: Optional[str] = None,
    root: Optional[Path] = None,
) -> dict:
    """Record one non-tabular fact, anchored to a verbatim quote.

    The quote is checked against the parsed sources before the fragment is
    stored. If it is not there, nothing is written and the reason is returned —
    a fact that cannot be pointed at in the paper is not recorded.

    All of the workspace's files are searched unless *source* names one, and the
    file the quote was actually found in is recorded on the anchor. A method
    stated in the supporting information is therefore attributed to the
    supporting information, whatever the submitter assumed.
    """
    workspace = _ws(name, root=root)
    try:
        clean_payload = validate_payload(kind, payload)
    except FragmentError as exc:
        return {"error": str(exc)}

    ids = workspace.source_ids()
    if source is not None and slugify(source) not in ids:
        return {"error": f"no source {source!r}; this workspace has {ids}", "stored": False}

    found_in, check = verify_across(
        quote, workspace.texts(slugify(source) if source else None)
    )
    if not check.verified:
        return {
            "error": "the quote could not be found in the parsed source",
            "reason": check.reason,
            "score": round(check.score, 3),
            "searched": [slugify(source)] if source else ids,
            "best_match_in_source": check.matched_text,
            "hint": "Use find_in_source or read_source to copy the wording exactly.",
            "stored": False,
        }

    fragment = Fragment(
        fragmentID=fragment_id or workspace.next_fragment_id(kind),
        kind=kind,  # type: ignore[arg-type]
        payload=clean_payload,
        anchor=Anchor(quote=quote, source=found_in, page=page, section=section),
        anchor_check=check.as_dict(),
        extractor=extractor,
        confidence=confidence,
    )
    workspace.write_fragment(fragment)
    return {
        "fragmentID": fragment.fragmentID,
        "kind": kind,
        "stored": True,
        "source": found_in,
        "anchor": check.as_dict(),
        "payload": clean_payload,
    }


def list_fragments(name: str, *, kind: Optional[str] = None, root: Optional[Path] = None) -> dict:
    workspace = _ws(name, root=root)
    return {
        "workspace": workspace.name,
        "fragments": [
            {
                "fragmentID": f.fragmentID,
                "kind": f.kind,
                "review": f.review,
                "confidence": f.confidence,
                "source": f.anchor.source,
                "quote": f.anchor.quote[:160],
                "payload": f.payload,
            }
            for f in workspace.fragments(kind=kind)
        ],
    }


def drop_fragment(name: str, fragment_id: str, *, root: Optional[Path] = None) -> dict:
    workspace = _ws(name, root=root)
    return {"fragmentID": fragment_id, "dropped": workspace.drop_fragment(fragment_id)}


def verify_extraction(
    name: str,
    fragment_id: str,
    *,
    agrees: bool,
    note: Optional[str] = None,
    root: Optional[Path] = None,
) -> dict:
    """Second-pass confirmation of one fragment.

    Intended to be answered after re-reading the source region *without* the
    first pass's reasoning. Disagreement marks the fragment rejected and keeps
    it in the workspace as a record; it is never silently reconciled.
    """
    workspace = _ws(name, root=root)
    fragment = workspace.get_fragment(fragment_id)
    if fragment is None:
        return {"error": f"no fragment {fragment_id!r} in workspace {workspace.name!r}"}

    fragment.review = "verified" if agrees else "rejected"
    fragment.review_note = note
    workspace.write_fragment(fragment)
    return {
        "fragmentID": fragment_id,
        "review": fragment.review,
        "note": note,
        "effect": "used when the document is assembled"
        if agrees
        else "kept as a record, but excluded from the document",
    }


# ---------------------------------------------------------------------------
# 5. Assemble and check
# ---------------------------------------------------------------------------


def build_document(
    name: str, *, document_id: Optional[str] = None, root: Optional[Path] = None
) -> dict:
    """Assemble the workspace into a document and run every deterministic check."""
    workspace = _ws(name, root=root)
    try:
        document = assemble(workspace, document_id=document_id)
    except AssemblyError as exc:
        return {"error": str(exc)}

    checks = run_all(workspace, document)
    workspace.write_document(document)
    workspace.write_report(
        {"checks": checks, "sources": [s.as_dict() for s in workspace.sources()]}
    )

    n_points = sum(
        len(s.get("datapoint", []))
        for ds in document.get("dataset", [])
        for s in ds.get("series", [])
    )
    return {
        "workspace": workspace.name,
        "document": str(workspace.document_path),
        "documentID": document.get("documentID"),
        "n_datasets": len(document.get("dataset", [])),
        "n_datapoints": n_points,
        "n_compounds": len(document.get("compound", [])),
        "checks_passed": checks["passed"],
        "checks": checks["checks"],
        "reviewStatus": (document.get("curation") or {}).get("reviewStatus"),
    }


def workspace_status(name: Optional[str] = None, *, root: Optional[Path] = None) -> dict:
    """What is done and what is missing — the to-do list for this paper."""
    if name is None:
        return {"workspaces": Workspace.list_all(root=root)}

    workspace = _ws(name, root=root)
    fragments = list(workspace.fragments())
    by_kind: dict[str, int] = {}
    for f in fragments:
        by_kind[f.kind] = by_kind.get(f.kind, 0) + 1

    sources = workspace.sources()
    tables = workspace.tables()
    mapped = workspace.mapped_tables()
    todo = []
    if not sources:
        todo.append("no parsed source — run ingest_pdf")
    if tables and not mapped:
        todo.append(f"{len(tables)} table(s) parsed, none mapped yet — call map_table")
    elif len(mapped) < len(tables):
        todo.append(
            f"{len(tables) - len(mapped)} of {len(tables)} table(s) still unmapped "
            "(fine if they hold no measurements)"
        )
    # A source with no mapped table is usually a forgotten supporting
    # information file — the measurements are frequently only in there.
    for source in sources:
        if source.n_tables and not any(m.startswith(f"{source.source_id}_") for m in mapped):
            todo.append(
                f"source {source.source_id!r} has {source.n_tables} table(s), none mapped"
            )
    for required in ("citation", "compound", "method"):
        if not by_kind.get(required):
            todo.append(f"no {required} fragment yet — register_extraction")
    unreviewed = [f.fragmentID for f in fragments if f.review == "unreviewed"]
    if unreviewed:
        todo.append(f"{len(unreviewed)} fragment(s) not second-pass verified")

    return {
        "workspace": workspace.name,
        "path": str(workspace.path),
        "sources": [
            {**s.as_dict(), "mapped": len([m for m in mapped if m.startswith(f"{s.source_id}_")])}
            for s in sources
        ],
        "n_tables": len(tables),
        "mapped_tables": mapped,
        "fragments": by_kind,
        "fragments_by_source": _fragments_by_source(fragments),
        "document_built": workspace.document_path.exists(),
        "checks_passed": (workspace.report or {}).get("checks", {}).get("passed"),
        "todo": todo,
    }


def _fragments_by_source(fragments: list) -> dict[str, int]:
    out: dict[str, int] = {}
    for fragment in fragments:
        key = fragment.anchor.source or "unknown"
        out[key] = out.get(key, 0) + 1
    return out
