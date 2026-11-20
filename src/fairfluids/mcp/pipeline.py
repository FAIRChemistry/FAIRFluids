"""The workflow behind the MCP tools.

Kept free of MCP decorators so it can be driven and tested directly;
:mod:`fairfluids.mcp.server` is a thin wrapper that exposes these as tools.

Every function takes a workspace name and returns a plain dict, so the whole
extraction is scriptable without an LLM in the loop.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from . import jobs
from .anchors import unanchored_numbers, verify_across
from .assemble import AssemblyError, assemble, promoted_status
from .checks import run_all
from .fragments import Anchor, Fragment, FragmentError, validate_payload
from .parse import (
    DEFAULT_TIER,
    ParsedDocument,
    ParsedTable,
    ParseError,
    parse_pdf,
    sha256_of,
    verify_text_layer,
)
from .textlayer import summary as text_layer_summary
from .workspace import ENV_PDF_ROOTS, PRIMARY_SOURCE, Source, Workspace, slugify, workspace_root


def _ws(name: str, *, root: Optional[Path] = None, create: bool = False) -> Workspace:
    return Workspace.open(name, root=root, create=create)


def _jobs_dir(workspace: Workspace) -> Path:
    return workspace.path / "jobs"


def _busy_slots(workspace: Workspace) -> dict[str, str]:
    """Source slots a running parse is about to fill, mapped to the job's id."""
    return {
        job["args"]["source_id"]: job["job_id"]
        for job in jobs.running(_jobs_dir(workspace))
        if job.get("kind") == "ingest_pdf"
    }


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
    busy = _busy_slots(workspace)

    def _busy_refusal(sid: str) -> dict:
        return {
            "error": f"source {sid!r} in workspace {workspace.name!r} is being parsed "
                     f"right now (job {busy[sid]})",
            "hint": "Call job_status to follow it, or cancel_job to stop it first.",
            "job_id": busy[sid],
        }

    if source is None:
        if not existing and not busy:
            return PRIMARY_SOURCE, None
        if not existing and PRIMARY_SOURCE in busy:
            refusal = _busy_refusal(PRIMARY_SOURCE)
            refusal["hint"] = ("Name the slot for a further file (source='si'), or call "
                               "job_status to follow the running parse.")
            return None, refusal
        return None, {
            "error": f"workspace {workspace.name!r} already has source(s) {existing}",
            "hint": "Name the file's slot: source='si' for the supporting information, "
                    "or source=<existing id> with replace=True to re-parse one.",
            "sources": existing,
        }

    sid = slugify(source)
    if sid in busy:
        return None, _busy_refusal(sid)
    if sid in existing and not replace:
        n_mappings = len([m for m in workspace.mapped_tables() if m.startswith(f"{sid}_")])
        return None, {
            "error": f"source {sid!r} is already registered in workspace {workspace.name!r}",
            "hint": f"Pass replace=True to re-parse it. Its {n_mappings} mapping(s) will be "
                    "dropped, because a re-parse may move the columns they name.",
            "sources": existing,
        }
    return sid, None


def _not_found(given: str, resolved: Path, what: str) -> dict:
    """Say which machine looked, and where, before saying the file is not there.

    The server runs on the user's machine; the agent calling it may not. A bare
    "not found" cannot distinguish a mistyped path from a path that is perfectly
    valid somewhere else, and the caller has no way to find out which.
    """
    import os
    import socket

    parent = resolved.parent
    nearby = []
    if parent.exists():
        nearby = sorted(p.name for p in parent.iterdir() if p.is_file())[:12]
    return {
        "error": f"{what} not found: {resolved}",
        "given": given,
        "looked_on_host": socket.gethostname(),
        "working_directory": os.getcwd(),
        "parent_exists": parent.exists(),
        "files_in_parent": nearby,
        "hint": (
            f"The server resolved {given!r} to {resolved} on {socket.gethostname()}, "
            "where it does not exist. Paths are read on the machine running the "
            "server, not on yours — if the file is somewhere else, give the path "
            "as that machine sees it."
            if not parent.exists()
            else f"The directory {parent} exists but holds no such file."
        ),
    }


def _materialize_pdf(
    b64: str,
    *,
    name: Optional[str],
    filename: Optional[str],
    root: Optional[Path],
) -> tuple[Optional[Path], Optional[dict]]:
    """Decode uploaded bytes onto this machine so MinerU can read them."""
    import base64
    import binascii

    try:
        raw = base64.b64decode(b64, validate=False)
    except (binascii.Error, ValueError) as exc:
        return None, {
            "error": f"pdf_base64 is not valid base64: {exc}",
            "hint": "Pass the file's bytes encoded as standard base64, not a path.",
        }
    if len(raw) > _MAX_UPLOAD:
        return None, {
            "error": f"refusing an upload of {len(raw)} bytes (limit {_MAX_UPLOAD})",
        }
    if not raw.lstrip().startswith(b"%PDF"):
        return None, {
            "error": "the bytes are not a PDF",
            "hint": "A PDF starts with '%PDF'. If this is a spreadsheet, call "
                    "ingest_table_file instead.",
        }
    stem = slugify(name or Path(filename or "upload").stem)
    dest_dir = (Path(root) if root is not None else workspace_root()) / ".uploads"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{stem}.pdf"
    dest.write_bytes(raw)
    return dest, None


#: Spreadsheet suffixes SI files actually arrive as — MinerU is the wrong tool.
_TABLE_SUFFIXES = {".csv", ".tsv", ".tab", ".xlsx", ".xlsm", ".xls"}
_MAX_UPLOAD = 100 * 1024 * 1024


def ingest_pdf(
    pdf_path: Optional[str] = None,
    *,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    root: Optional[Path] = None,
    tier: str = DEFAULT_TIER,
    pdf_base64: Optional[str] = None,
    background: bool = False,
    wait_seconds: float = 0.0,
) -> dict:
    """Parse a PDF into a workspace. Deterministic; no model involved.

    The first file registered becomes ``paper``. An article's supporting
    information is a *second* source in the *same* workspace
    (``source="si"``), so it shares the citation, compounds and methods while
    keeping its own text, tables and content hash.

    Give a path on this machine, or ``pdf_base64`` when the file is not here —
    an agent in a sandbox cannot see the user's disk, and a path-only tool then
    has no way to start.

    With ``background=True`` the parse runs as a detached job (see
    :mod:`fairfluids.mcp.jobs`), so it survives a client that stops waiting.
    The call waits up to ``wait_seconds``; a parse finished by then returns its
    result as usual, a longer one returns a ``job_id`` for :func:`job_status`.
    """
    if pdf_base64:
        pdf, refusal = _materialize_pdf(
            pdf_base64, name=name, filename=pdf_path, root=root
        )
        if refusal:
            return refusal
    elif pdf_path:
        pdf = Path(pdf_path).expanduser().resolve()
        if not pdf.exists():
            return _not_found(pdf_path, pdf, "PDF")
    else:
        return {
            "error": "give a path to a PDF, or pdf_base64 if the file is not on this machine",
            "hint": "The server reads files on the host it runs on. Call find_pdf to "
                    "search this machine, ingest_doi for an open-access paper, or pass "
                    "the bytes.",
        }

    workspace = _ws(name or pdf.stem, root=root, create=True)
    with workspace.locked():
        sid, refusal = _resolve_source(workspace, source, replace=replace)
        if refusal:
            return refusal
        args = {
            "pdf": str(pdf), "name": workspace.name, "source_id": sid, "label": label,
            "root": str(root) if root is not None else None,
            "tier": tier,
        }
        # A background parse takes its slot while the lock is held, so a second
        # call sees it as busy. A foreground parse runs outside the lock: it
        # would otherwise block every other tool on this workspace for minutes.
        if background:
            job = jobs.start(_jobs_dir(workspace), "ingest_pdf", args, label=pdf.name)
    if not background:
        return run_ingest_job(**args)

    return _job_outcome(workspace, sid, jobs.wait(_jobs_dir(workspace) / job["job_id"],
                                                  wait_seconds))


def run_ingest_job(
    *,
    pdf: str,
    name: str,
    source_id: str,
    label: Optional[str] = None,
    root: Optional[str] = None,
    tier: str = DEFAULT_TIER,
) -> dict:
    """Parse one PDF and store it in its slot — the body of an ``ingest_pdf`` job.

    The slot was already decided by the caller; this does the slow part and the
    storing, so a job leaves a complete source behind without anyone collecting it.
    """
    workspace = _ws(name, root=Path(root) if root else None, create=True)
    try:
        parsed = parse_pdf(
            Path(pdf), workspace.parsed_dir(source_id) / "mineru",
            tier=tier,
        )
    except ParseError as exc:
        return {"error": str(exc), "workspace": workspace.name, "source": source_id}
    return _store_parsed(workspace, parsed, Path(pdf), source_id=source_id, label=label)


def _job_outcome(workspace: Workspace, source_id: str, job: dict) -> dict:
    """Turn a job's status into what the tool returns at that moment."""
    head = {"workspace": workspace.name, "source": source_id, "job_id": job["job_id"]}
    if job["state"] == "succeeded":
        return {**job.get("result", {}), "job_id": job["job_id"]}
    if job["state"] in ("failed", "cancelled"):
        return {
            **head,
            **{k: v for k, v in (job.get("result") or {}).items() if k != "error"},
            "state": job["state"],
            "error": job.get("error") or f"the parse was {job['state']}",
            "log_tail": job.get("log_tail"),
        }
    return {
        **head,
        "state": job["state"],
        "elapsed_s": job.get("elapsed_s"),
        "next": "MinerU is still parsing — about 5 s per page on a CPU. It runs on its "
                "own and keeps going if this call ends. Call job_status with this "
                "job_id to follow it; the source appears in the workspace when it is done.",
    }


def job_status(
    name: str, job_id: Optional[str] = None, *, root: Optional[Path] = None
) -> dict:
    """One job's state and log tail, or every job in the workspace."""
    workspace = _ws(name, root=root)
    if job_id is None:
        listed = jobs.list_jobs(_jobs_dir(workspace))
        return {
            "workspace": workspace.name,
            "jobs": [
                {k: job.get(k) for k in ("job_id", "kind", "label", "state",
                                         "created", "elapsed_s", "error")}
                for job in listed
            ],
        }
    job_dir = _jobs_dir(workspace) / job_id
    if not (job_dir / jobs.JOB_FILE).exists():
        return {
            "error": f"no job {job_id!r} in workspace {workspace.name!r}",
            "hint": "Call job_status without job_id to list this workspace's jobs.",
        }
    job = jobs.status(job_dir)
    return _job_outcome(workspace, job["args"].get("source_id"), job) | {
        "state": job["state"],
        "elapsed_s": job.get("elapsed_s"),
        "log_tail": job.get("log_tail"),
    }


def cancel_job(name: str, job_id: str, *, root: Optional[Path] = None) -> dict:
    """Stop a running job and everything it started (MinerU included)."""
    workspace = _ws(name, root=root)
    job_dir = _jobs_dir(workspace) / job_id
    if not (job_dir / jobs.JOB_FILE).exists():
        return {"error": f"no job {job_id!r} in workspace {workspace.name!r}"}
    job = jobs.cancel(job_dir)
    return {
        "workspace": workspace.name,
        "job_id": job_id,
        "state": job["state"],
        "note": "The slot is free again; nothing from this parse was stored."
        if job["state"] == "cancelled"
        else "The job had already finished; nothing was stopped.",
    }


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
            parser=parsed.parser,
            label=label,
        ),
        parsed.markdown,
        [t.as_dict() for t in parsed.tables],
    )

    tables = workspace.tables(source_id)
    for table, parsed_table in zip(tables, parsed.tables, strict=True):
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
    pdf_path: Optional[str] = None,
) -> dict:
    """Register a MinerU content list produced elsewhere (cloud run, cache).

    Give *pdf_path* too, and the tables are checked against the PDF's text
    layer as after ``ingest_pdf``; without it they stay unverified.
    """
    from .parse import read_content_list

    path = Path(content_list_path).expanduser().resolve()
    if not path.exists():
        return _not_found(content_list_path, path, "content list")
    workspace = _ws(name or path.stem.replace("_content_list", ""), root=root, create=True)
    sid, refusal = _resolve_source(workspace, source, replace=replace)
    if refusal:
        return refusal
    parsed = read_content_list(path, source_hash=sha256_of(path))
    pdf = None
    if pdf_path:
        pdf = Path(pdf_path).expanduser().resolve()
        if not pdf.exists():
            return _not_found(pdf_path, pdf, "PDF")
        verify_text_layer(parsed, pdf)
    return _store_parsed(workspace, parsed, pdf, source_id=sid, label=label)


def find_pdf(
    query: str,
    *,
    roots: Optional[list[str]] = None,
    max_results: int = 20,
) -> dict:
    """Search this machine for a PDF by filename fragment, title word or year.

    The server cannot see the agent's disk, and the agent cannot see the
    server's. Asking the user to type a path is what A1 then fails on. This
    looks in ``FAIRFLUIDS_PDF_ROOTS`` (or, if unset, cwd, ~/Downloads,
    ~/Zotero/storage and ./papers) and returns paths as *this* host sees them.
    """
    import os
    import socket

    text = str(query or "").strip()
    if not text:
        return {
            "error": "give a filename fragment, a title word or a year",
            "hint": "e.g. find_pdf('sharma 2022') or find_pdf('120278').",
        }
    searched = _pdf_roots(roots)
    if not searched:
        return {
            "error": "no directories to search",
            "hint": f"Set {ENV_PDF_ROOTS} to a {os.pathsep}-separated list "
                    "(~/Downloads, ~/Zotero/storage, …).",
            "looked_on_host": socket.gethostname(),
        }

    needles = text.lower().split()
    hits: list[dict] = []
    scanned = 0
    truncated = False
    for root in searched:
        for path in _iter_pdfs(root):
            scanned += 1
            if scanned > 8000:
                truncated = True
                break
            score = _pdf_score(path, needles, text.lower())
            if score:
                hits.append({
                    "path": str(path),
                    "name": path.name,
                    "score": score,
                    "bytes": path.stat().st_size,
                })
        if truncated:
            break
    hits.sort(key=lambda h: (-h["score"], h["name"]))
    return {
        "query": text,
        "n_hits": min(len(hits), max_results),
        "hits": hits[:max_results],
        "roots": [str(r) for r in searched],
        "looked_on_host": socket.gethostname(),
        "scanned": scanned,
        "truncated": truncated,
        "next": "Call ingest_pdf with the path of the right file — it is a path "
                "on this host, not on yours.",
    }


def _pdf_roots(explicit: Optional[list[str]]) -> list[Path]:
    import os

    if explicit:
        raw = explicit
    else:
        env = os.environ.get(ENV_PDF_ROOTS)
        raw = (
            env.split(os.pathsep)
            if env
            else [
                os.getcwd(),
                str(Path.home() / "Downloads"),
                str(Path.home() / "Zotero" / "storage"),
                str(Path.cwd() / "papers"),
            ]
        )
    out: list[Path] = []
    seen: set[Path] = set()
    for item in raw:
        path = Path(item).expanduser()
        if not path.is_dir():
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        out.append(resolved)
    return out


def _iter_pdfs(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part.startswith(".") for part in path.relative_to(root).parts[:-1]):
            continue
        if path.suffix.lower() == ".pdf":
            yield path


def _pdf_score(path: Path, words: list[str], query: str) -> int:
    stem = path.stem.lower()
    hay = str(path).lower()
    if query == stem:
        return 100
    if query in stem:
        return 80
    if all(w in stem for w in words):
        return 60
    if all(w in hay for w in words):
        return 30
    return 0


def ingest_table_file(
    path: str,
    *,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    root: Optional[Path] = None,
) -> dict:
    """Register a CSV or Excel file as a source of tables, without MinerU.

    Supporting information arrives as `.xlsx` more and more. Running it through
    a PDF parser would throw away structure the file already has. Each sheet
    becomes one table; `map_table` then describes it the same way it describes
    a parsed PDF table.
    """
    file = Path(path).expanduser().resolve()
    if not file.exists():
        return _not_found(path, file, "table file")
    if file.suffix.lower() not in _TABLE_SUFFIXES:
        return {
            "error": f"{file.name} is not a spreadsheet",
            "hint": "ingest_table_file reads csv, tsv and xlsx. For a PDF call "
                    "ingest_pdf; for a Word file, pandoc -t markdown first.",
        }

    workspace = _ws(name or file.stem, root=root, create=True)
    sid, refusal = _resolve_source(workspace, source, replace=replace)
    if refusal:
        return refusal

    try:
        parsed = _parse_spreadsheet(file)
    except Exception as exc:  # noqa: BLE001 — file boundary
        return {
            "error": f"could not read {file.name}: {exc}",
            "hint": "An empty sheet, a password-protected workbook, or a file "
                    "that is Excel in name only.",
        }
    if not parsed.tables:
        return {
            "error": f"{file.name} contains no tables",
            "hint": "A sheet with only a header, or an Elsevier supplement that "
                    "is figures saved as a workbook, has nothing to ingest.",
        }
    return _store_parsed(workspace, parsed, file, source_id=sid, label=label)


def _parse_spreadsheet(path: Path) -> ParsedDocument:
    """Turn a CSV or workbook into the same shape MinerU produces."""
    import pandas as pd

    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls"):
        book = pd.read_excel(path, sheet_name=None, dtype=str, keep_default_na=False)
    else:
        sep = "\t" if suffix in (".tsv", ".tab") else None
        book = {
            path.stem: pd.read_csv(
                path, sep=sep, engine="python", dtype=str, keep_default_na=False
            )
        }

    tables: list = []
    lines = [f"# {path.name}", "Spreadsheets ingested as tables, not parsed as PDF."]
    for i, (sheet, frame) in enumerate(book.items(), 1):
        cells = _cells_from_frame(frame)
        if len(cells) < 2:
            continue
        table = ParsedTable(
            table_id=f"t{i}", caption=str(sheet), page=None, cells=cells
        )
        tables.append(table)
        lines.append(f"[TABLE {table.table_id}] {sheet}")

    return ParsedDocument(
        markdown="\n\n".join(lines),
        tables=tables,
        backend="spreadsheet",
        source_hash=sha256_of(path),
        parser={"format": suffix.lstrip("."), "n_sheets": len(tables)},
    )


def _cells_from_frame(frame: Any) -> list[list[str]]:
    header = [str(c) for c in frame.columns]
    body = [
        ["" if v is None else str(v) for v in row]
        for row in frame.itertuples(index=False, name=None)
    ]
    # Drop trailing blank rows so a spreadsheet's unused range does not become
    # empty series.
    while body and all(not cell.strip() for cell in body[-1]):
        body.pop()
    if not body:
        return []
    return [header] + body


def ingest_doi(
    doi: str,
    *,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    root: Optional[Path] = None,
    background: bool = False,
    wait_seconds: float = 0.0,
) -> dict:
    """Fetch an open-access paper by DOI and ingest it. Needs the network.

    Asks Crossref for the citation and Unpaywall for a free PDF. Publisher
    pages are never scraped: a closed article has to be brought in as a local
    file. This is the one ingest path that leaves the machine, so it is a
    separate tool — `ingest_pdf` still promises that nothing does.
    """
    from fairfluids.enrichment import crossref, unpaywall

    key = crossref.normalize_doi(doi)
    if not key:
        return {"error": "give a DOI", "hint": "e.g. 10.1016/j.molliq.2022.120278"}

    citation = crossref.fetch_citation(key)
    url, host = unpaywall.pdf_url(key)
    if not url:
        return {
            "doi": key,
            "found": False,
            "oa_pdf": False,
            "payload": citation or None,
            "error": "no open-access PDF at Unpaywall",
            "hint": "This tool only fetches papers Unpaywall lists as open. "
                    "Download the PDF yourself and call ingest_pdf with its path, "
                    "or find_pdf if it is already on this machine.",
            "next": "If Crossref knew the work, register the citation from `payload` "
                    "once the PDF is ingested, with a quote of the DOI.",
        }

    workspace_name = name or slugify((citation or {}).get("title") or key)
    workspace = _ws(workspace_name, root=root, create=True)
    dest = workspace.path / "incoming" / f"{workspace.name}.pdf"
    try:
        unpaywall.download_pdf(url, dest)
    except Exception as exc:  # noqa: BLE001 — network boundary
        return {
            "doi": key,
            "error": f"download failed: {exc}",
            "oa_url": url,
            "hint": "Unpaywall listed a PDF but fetching it failed. Call ingest_pdf "
                    "with a local copy, or find_pdf.",
            "payload": citation or None,
        }

    result = ingest_pdf(
        str(dest), name=workspace.name, source=source, label=label,
        replace=replace, root=root, background=background, wait_seconds=wait_seconds,
    )
    result["doi"] = key
    result["fetched_from"] = host or "unpaywall"
    result["oa_url"] = url
    if citation:
        result["citation"] = citation
        register = (
            "Register the citation with a quote of the DOI from the parsed text "
            "(often under 'Document metadata'). The payload is in `citation`."
        )
        still_parsing = result.get("state") in ("queued", "running")
        result["next"] = f"{result['next']} Then: {register}" if still_parsing else register
    return result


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


def mark_source_no_data(
    name: str, source: str, reason: Optional[str], *, root: Optional[Path] = None
) -> dict:
    """Record that a parsed file holds nothing to ingest, and why.

    A supporting information whose only table compares this work against the
    literature has no measurements of its own to take; neither has one that is
    all figures. Without somewhere to put that conclusion, the workspace keeps
    reporting the file as unmapped forever, and a to-do list that never empties
    stops being read — the same reason the numeric checks are kept from crying
    wolf.

    The reason is required, because a silenced warning with no reason is
    indistinguishable from a file nobody looked at. Pass ``reason=None`` to
    clear the mark.
    """
    workspace = _ws(name, root=root)
    sid = slugify(source)
    if workspace.get_source(sid) is None:
        return {
            "error": f"no source {source!r} in workspace {workspace.name!r}",
            "known_sources": workspace.source_ids(),
            "hint": "Call list_sources to see the files this workspace holds.",
        }

    mapped = [m for m in workspace.mapped_tables() if m.startswith(f"{sid}_")]
    if reason and mapped:
        return {
            "error": f"source {sid!r} has {len(mapped)} mapping(s), so it does hold data",
            "mapped": mapped,
            "hint": "Clear those mappings first if they were written in error.",
        }

    updated = workspace.set_no_data_reason(sid, reason)
    return {
        "workspace": workspace.name,
        "source": sid,
        "no_data_reason": updated.no_data_reason if updated else None,
        "effect": "the workspace no longer reports this file as unmapped"
        if reason
        else "the file counts as unmapped again",
    }


def drop_source(name: str, source: str, *, root: Optional[Path] = None) -> dict:
    """Remove one parsed file, its tables and its mappings."""
    workspace = _ws(name, root=root)
    busy = _busy_slots(workspace)
    if slugify(source) in busy:
        return {
            "error": f"source {source!r} is being parsed right now (job {busy[slugify(source)]})",
            "hint": "Call cancel_job first; the parse would otherwise store it again.",
        }
    if workspace.get_source(slugify(source)) is None:
        return {
            "error": f"no source {source!r} in workspace {workspace.name!r}",
            "known_sources": workspace.source_ids(),
            "hint": "Call list_sources to see the files this workspace holds.",
        }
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
                "text_layer": text_layer_summary(t.get("text_layer")),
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
    body = cells[1:]
    # Head *and* foot. What a mapping author most needs to see is often at the
    # bottom: the pure-component endpoint (x1 = 1.0000) and the footnote row
    # stating the uncertainties both sit there, and a head-only preview of a
    # long table hides exactly those.
    head, tail = body[:max_rows], []
    if len(body) > max_rows:
        keep = min(max(2, max_rows // 4), max(1, max_rows - 1))
        head, tail = body[: max_rows - keep], body[-keep:]
    return {
        "table_id": table_id,
        "source": source_id,
        "caption": table["caption"],
        "page": table["page"],
        "shape": [table["n_rows"], table["n_cols"]],
        "header": cells[0] if cells else [],
        "rows": head,
        "rows_omitted": max(0, len(body) - len(head) - len(tail)),
        "last_rows": tail,
        "context": _context_around(workspace.markdown(source_id or ""), table["caption"]),
        "csv": str(workspace.table_csv_path(table_id)),
        "text_layer": table.get("text_layer") or {"status": "unverified"},
        "next": _text_layer_caution(table)
                + "Write a TableSpec describing what each column means, then call "
                "map_table. Do not retype the values — the engine reads the CSV.",
    }


def _text_layer_caution(table: dict) -> str:
    """A warning to put first when the parser added numbers the PDF does not print."""
    result = table.get("text_layer") or {}
    if result.get("status") != "mismatch":
        return ""
    cells = [
        f"row {c['row']} col {c['col']} {c['cell']!r}"
        for item in result.get("invented", [])
        for c in item["cells"]
    ]
    return (
        "CAUTION: the parser put numbers into this table that the PDF's text does "
        f"not contain — suspect cells: {'; '.join(cells[:12])}. A dash or blank in "
        "the paper is often read as '1'. Leave such a column unmapped, or have a "
        "person correct the cell before mapping it. "
    )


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
    name: str,
    table_id: str,
    spec: Any,
    *,
    preview: int = 3,
    commit: bool = True,
    root: Optional[Path] = None,
) -> dict:
    """Attach a mapping to a table and report what it produces.

    The spec says what the columns *mean*; the engine reads the values. A
    mapping that cannot build is rejected here with the reason, so a broken
    spec never reaches the assembled document.

    With ``commit=False`` nothing is written: the same report comes back, so a
    mapping that combines a reshape with group rows can be looked at before it
    replaces one that worked.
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

    if commit:
        workspace.write_mapping(table_id, dump_spec(spec))
    series = [s for ds in doc.dataset for s in ds.series]
    return {
        "table_id": table_id,
        "committed": commit,
        "mapping": str(workspace.mapping_path(table_id)) if commit else None,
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
        "next": _text_layer_caution(workspace.get_table(table_id) or {})
                + "Map the remaining tables, register the citation/compounds/method "
                "fragments, then call build_document.",
    }


def _merged_text_layer(workspace: Workspace, table_ids: list[str]) -> dict:
    """A merged table is as verified as its least verified piece."""
    parts = {t: (workspace.get_table(t) or {}).get("text_layer") or {} for t in table_ids}
    statuses = {r.get("status") for r in parts.values()}
    if "mismatch" in statuses:
        status = "mismatch"
    elif statuses == {"ok"}:
        status = "ok"
    else:
        status = "unverified"
    return {
        "status": status,
        "scope": "merged",
        "parts": {t: r.get("status", "unverified") for t, r in parts.items()},
        "invented": [
            {**item, "table": t} for t, r in parts.items() for item in r.get("invented", [])
        ],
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


def merge_tables(
    name: str,
    table_ids: list[str],
    *,
    into: Optional[str] = None,
    root: Optional[Path] = None,
) -> dict:
    """Join a table that the page broke into pieces back into one.

    A long table carries on over several pages as "Table 2 (continued)", and
    the parser returns each page as a table of its own. Mapping seven pieces
    separately gives seven datasets of what is one table.

    Not automatic, and deliberately so. On a real review the same header came
    back as 9, 10, 11 and 12 columns on successive pages, and twice as a single
    cell holding the whole header line — a machine matching "same header" would
    have joined the wrong things confidently. The caller names the pieces, in
    order, having looked at them.

    Each piece's repeated header is already its CSV header, so only bodies are
    joined. Widths must agree: lining up 9 columns against 11 is guesswork, and
    guessing here shifts every value into the wrong column.
    """
    from fairfluids.ingest.tabular import read_table as read_csv

    workspace = _ws(name, root=root)
    if len(table_ids) < 2:
        return {
            "error": "merge_tables needs at least two tables",
            "hint": "Pass the pieces in the order they appear in the paper.",
        }

    frames, widths, headers, sources = [], [], [], []
    for table_id in table_ids:
        csv_path = workspace.table_csv_path(table_id)
        if not csv_path.exists():
            return {
                "error": f"no parsed table {table_id!r} in workspace {workspace.name!r}",
                "known_tables": [t["table_id"] for t in workspace.tables()],
            }
        frame = read_csv(csv_path)
        # The repeated header is already the continuation's CSV header, so it
        # never reaches the body — the pieces concatenate as they are.
        frames.append(frame)
        widths.append(frame.shape[1])
        headers.append(list(frame.columns))
        sources.append(workspace.source_of_table(table_id))

    if len(set(widths)) > 1:
        return {
            "error": "the pieces have different numbers of columns: "
            + ", ".join(f"{t} has {w}" for t, w in zip(table_ids, widths, strict=True)),
            "hint": "The parser read the header differently on each page. Check "
                    "describe_table for each piece; they may not be one table.",
        }
    if len(set(sources)) > 1:
        return {
            "error": f"the pieces come from different files: {sources}",
            "hint": "A table continued across two files is two tables.",
        }

    import pandas as pd

    merged = pd.concat(frames, ignore_index=True)
    merged.columns = headers[0]

    target = into or f"{table_ids[0]}_merged"
    cells = [list(headers[0])] + merged.astype(str).values.tolist()
    _write_table_csv(workspace, target, cells)
    workspace.add_table(
        {
            "table_id": target,
            "source": sources[0],
            "caption": f"{table_ids[0]} and {len(table_ids) - 1} continuation(s), merged",
            "page": None,
            "n_rows": len(cells),
            "n_cols": len(headers[0]),
            "cells": cells,
            "merged_from": list(table_ids),
            "text_layer": _merged_text_layer(workspace, table_ids),
        },
        sources[0],
    )

    # The header a continuation carries is the same header re-recognised, and
    # it frequently comes back different. Saying which ones disagreed is the
    # only way to notice that the pieces were not aligned after all.
    differing = [
        {"table": t, "header": h}
        for t, h in zip(table_ids[1:], headers[1:], strict=True)
        if h != headers[0]
    ]
    return {
        "table_id": target,
        "merged": table_ids,
        "n_rows": len(cells) - 1,
        "n_cols": len(headers[0]),
        "header": headers[0],
        "headers_that_differ": differing,
        "next": "Check the merged table with describe_table before mapping it; the "
                "pieces above were joined on position, not on header text."
        if differing
        else "Map the merged table; the pieces are gone from nothing, the originals stay.",
    }


def copy_mapping(
    name: str,
    from_table: str,
    to_table: str,
    *,
    changes: Optional[dict] = None,
    commit: bool = True,
    root: Optional[Path] = None,
) -> dict:
    """Reuse a mapping on a table laid out the same way.

    A paper that reports density and viscosity prints them as twin tables: same
    groups, same compositions, same temperatures, one column renamed. Writing
    the mapping twice by hand is not just duplicated work, it is where the two
    drift apart — and a drifted mapping reads the right cells under the wrong
    name, which no numeric check can see.

    ``changes`` is merged into the copy one key deep, so the measured column can
    be replaced without restating the rest::

        changes={"columns": {"viscosity": {"role": "output",
                                           "quantity": "viscosity",
                                           "unit": "mPa.s"}}}

    The copy is built against the target table before it is written, so a
    layout that turns out not to match is refused here rather than at assembly.
    """
    import copy as copy_module

    from fairfluids.ingest.tabular import load_spec

    workspace = _ws(name, root=root)
    source_path = workspace.mapping_path(from_table)
    if not source_path.exists():
        return {
            "error": f"no mapping for {from_table!r} in workspace {workspace.name!r}",
            "mapped": workspace.mapped_tables(),
        }
    if not workspace.table_csv_path(to_table).exists():
        return {
            "error": f"no parsed table {to_table!r} in workspace {workspace.name!r}",
            "known_tables": [t["table_id"] for t in workspace.tables()],
        }

    spec = load_spec(source_path).model_dump(exclude_none=True)
    for key, value in (changes or {}).items():
        if isinstance(value, dict) and isinstance(spec.get(key), dict):
            merged = copy_module.deepcopy(spec[key])
            for inner, replacement in value.items():
                # An explicit null removes a key, which is how the column that
                # differs between the twins gets dropped.
                if replacement is None:
                    merged.pop(inner, None)
                else:
                    merged[inner] = replacement
            spec[key] = merged
        else:
            spec[key] = value

    result = map_table(name, to_table, spec, commit=commit, root=root)
    result["copied_from"] = from_table
    return result


# ---------------------------------------------------------------------------
# 4. Register a fact
# ---------------------------------------------------------------------------


def resolve_compound(query: str) -> dict:
    """Look a compound up at PubChem and hand back its identifiers, unstored.

    Asked for an InChIKey, a model will produce a well-formed one whether or
    not it knows the right answer, and a well-formed wrong key survives every
    offline check. Resolving first, from the name or CAS number the paper
    prints, removes the temptation rather than catching it afterwards.

    Nothing is written. The result is a payload for `register_extraction`,
    which still needs a quote from the paper: the *name* is the paper's claim
    and must be anchored there, while the identifiers are PubChem's and carry
    `pubChemID` as their provenance.
    """
    from fairfluids.enrichment import pubchem

    text = str(query or "").strip()
    if not text:
        return {"error": "give a name, a CAS number, a SMILES or an InChI"}

    attempts = (
        ("name or CAS number", pubchem.search_cid_by_name),
        ("SMILES", pubchem.search_cid_by_smiles),
        ("InChI", pubchem.search_cid_by_inchi),
    )
    cid, how = None, ""
    for label, resolve in attempts:
        try:
            cid = resolve(text)
        except Exception:  # noqa: BLE001 — network boundary
            cid = None
        if cid:
            how = label
            break

    if not cid:
        return {
            "query": text,
            "found": False,
            "hint": "PubChem does not know it. A deep eutectic solvent is a mixture "
                    "and has no record of its own — resolve its constituents instead.",
        }

    record = pubchem.fetch_compound_from_pubchem(cid)
    payload = {
        k: record.get(k)
        for k in ("commonName", "iupacName", "standardInChI", "standardInChIKey",
                  "smiles", "molecularFormula", "molecularWeight")
        if record.get(k)
    }
    payload["pubChemID"] = cid
    cas = pubchem.cas_numbers(cid)
    if len(cas) == 1:
        payload["casNumber"] = cas[0]

    return {
        "query": text,
        "found": True,
        "resolved_by": how,
        "payload": payload,
        "cas_numbers": cas,
        "next": "Add `compoundID`, keep the name the paper uses, and register it "
                "with a quote naming the compound in the paper.",
        "note": f"PubChem lists {len(cas)} CAS numbers for this compound; pick the "
                "one the paper states." if len(cas) > 1 else None,
    }


def fetch_citation(doi: str) -> dict:
    """Fetch a paper's bibliographic record from Crossref, unstored.

    The DOI is printed on the page and can be quoted; the volume, pages and
    author list hanging off it are what a model most readily writes from
    memory, plausibly and wrongly.
    """
    from fairfluids.enrichment import crossref

    key = crossref.normalize_doi(doi)
    if not key:
        return {"error": "give a DOI"}

    record = crossref.fetch_citation(key)
    if not record:
        return {
            "doi": key,
            "found": False,
            "hint": "Crossref does not have it — a preprint, a very new paper, or a "
                    "mistyped DOI. Read the citation off the page instead; the "
                    "journal line is in the parsed text under 'Document metadata'.",
        }
    return {
        "doi": key,
        "found": True,
        "payload": record,
        "next": "Register it with a quote that states the DOI or the journal line, "
                "so the citation is anchored in the paper and not only in Crossref.",
    }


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

    # The quote exists in the paper — but that proves nothing about the numbers
    # stored next to it. Every number in the payload must be printed in the
    # quote. pubChemID is an identifier resolve_compound looked up, not a
    # measurement; a molecularWeight that came with it is PubChem's too.
    exempt = {"pubChemID"}
    if kind == "compound" and clean_payload.get("pubChemID") is not None:
        exempt.add("molecularWeight")
    # A purity is stored in percent (PurityPayload); a paper printing the mass
    # fraction 0.98 anchors 98 %.
    percent = frozenset({"value"}) if kind == "purity" else frozenset()
    unanchored = unanchored_numbers(
        clean_payload, quote, exempt=frozenset(exempt), percent=percent
    )
    if unanchored:
        return {
            "error": "numbers in the payload are not printed in the quote",
            "fields": unanchored,
            "hint": "Quote the sentence that states each number, written as the "
                    "paper writes it (decimal, same digits).",
            "stored": False,
        }

    # Id allocation and write under one lock: parallel calls each get their own.
    fragment = workspace.store_new_fragment(
        kind,
        lambda fid: Fragment(
            fragmentID=fid,
            kind=kind,  # type: ignore[arg-type]
            payload=clean_payload,
            anchor=Anchor(quote=quote, source=found_in, page=page, section=section),
            anchor_check=check.as_dict(),
            extractor=extractor,
            confidence=confidence,
        ),
        fragment_id,
    )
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
    name: str,
    *,
    document_id: Optional[str] = None,
    online: bool = False,
    root: Optional[Path] = None,
) -> dict:
    """Assemble the workspace into a document and run every deterministic check.

    With *online*, the compounds are additionally confirmed against PubChem.
    Everything else is offline, so the build is reproducible without a network.
    """
    workspace = _ws(name, root=root)
    try:
        document = assemble(workspace, document_id=document_id)
    except AssemblyError as exc:
        return {"error": str(exc)}

    previous = None
    if workspace.document_path.exists():
        previous = json.loads(workspace.document_path.read_text(encoding="utf-8"))
    changed = _document_diff(previous, document)

    checks = run_all(workspace, document, online=online)
    report_path = workspace.write_report(
        {
            "checks": checks,
            "sources": [s.as_dict() for s in workspace.sources()],
            "changed_since_previous_build": changed,
        }
    )
    # The verdict travels with the document, not only in report.json: the
    # status it earns, and a hash of the check results that earned it. Only
    # the checks are hashed — the report also says what changed since the
    # previous build, and the document must stay byte-identical on a rebuild.
    curation = document.setdefault("curation", {})
    curation["reviewStatus"] = promoted_status(workspace, checks_passed=checks["passed"])
    checks_hash = hashlib.sha256(
        json.dumps(checks, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    curation["description"] = (
        (curation.get("description") or "").rstrip(".")
        + f". Checks {'passed' if checks['passed'] else 'FAILED'}"
        + f" (checks sha256 {checks_hash}, see {report_path.name})."
    )
    workspace.write_document(document)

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
        "changed_since_previous_build": changed,
        "reviewStatus": (document.get("curation") or {}).get("reviewStatus"),
    }


def _document_diff(previous: Optional[dict], current: dict) -> Optional[dict]:
    """What this build changed about the last one, in the terms that matter.

    A re-build overwrites in place. Without a summary of what moved, correcting
    one mapping and silently losing half the datapoints looks exactly like a
    successful re-run — every check still passes, on less data.
    """
    if previous is None:
        return None

    def counts(document: dict) -> dict:
        series = [s for ds in document.get("dataset", []) for s in ds.get("series", [])]
        return {
            "datapoints": sum(len(s.get("datapoint", [])) for s in series),
            "series": len(series),
            "datasets": len(document.get("dataset", [])),
            "compounds": len(document.get("compound", [])),
        }

    before, after = counts(previous), counts(current)
    moved = {
        key: {"before": before[key], "after": after[key], "delta": after[key] - before[key]}
        for key in before
        if before[key] != after[key]
    }
    return moved or "nothing the counts can see"


def _workspace_summary(name: str, root: Optional[Path]) -> dict:
    """One line per paper: enough to pick up work put down weeks ago.

    A bare list of names says nothing about which of six papers is finished and
    which was abandoned halfway, which is the only question being asked when
    the list is called for.
    """
    try:
        workspace = _ws(name, root=root)
    except (OSError, ValueError) as exc:
        return {"workspace": name, "error": str(exc)}

    mapped = workspace.mapped_tables()
    document = workspace.document_path
    return {
        "workspace": name,
        "sources": workspace.source_ids(),
        "running_jobs": len(jobs.running(_jobs_dir(workspace))),
        "tables": f"{len(mapped)}/{len(workspace.tables())} mapped",
        "fragments": len(list(workspace.fragments())),
        "document_built": document.exists(),
        "checks_passed": (workspace.report or {}).get("checks", {}).get("passed"),
        "last_touched": _last_touched(workspace.path),
    }


def _last_touched(path: Path) -> Optional[str]:
    from datetime import datetime

    times = [p.stat().st_mtime for p in path.rglob("*") if p.is_file()]
    if not times:
        return None
    return datetime.fromtimestamp(max(times)).isoformat(timespec="seconds")


def drop_workspace(name: str, *, root: Optional[Path] = None) -> dict:
    """Delete a whole workspace: parsed text, tables, mappings and fragments.

    `drop_source` and `drop_fragment` exist one level down; without this, a
    workspace created by a typo can only be removed outside the server, which
    is how a directory nobody recognises ends up being kept forever.
    """
    import shutil

    workspace = _ws(name, root=root)
    active = jobs.running(_jobs_dir(workspace))
    if active:
        return {
            "error": f"workspace {name!r} has {len(active)} job(s) still running",
            "running_jobs": [j["job_id"] for j in active],
            "hint": "Call cancel_job for each, or wait for them, then drop the workspace.",
        }
    removed = {
        "sources": workspace.source_ids(),
        "mappings": workspace.mapped_tables(),
        "fragments": len(list(workspace.fragments())),
    }
    shutil.rmtree(workspace.path)
    return {"workspace": name, "dropped": True, "removed": removed}


def read_document(name: str, *, root: Optional[Path] = None) -> dict:
    """Read back the assembled document, with what changed since the build before.

    A re-build overwrites in place, so without this the only way to see what a
    corrected mapping did to the document is to have kept a copy beforehand.
    """
    workspace = _ws(name, root=root)
    if not workspace.document_path.exists():
        return {
            "error": f"workspace {name!r} has no document yet",
            "hint": "Call build_document first.",
        }
    document = json.loads(workspace.document_path.read_text(encoding="utf-8"))
    report = workspace.report or {}
    return {
        "workspace": name,
        "document": document,
        "checks_passed": report.get("checks", {}).get("passed"),
        "changed_since_previous_build": report.get("changed_since_previous_build"),
    }


def workspace_status(name: Optional[str] = None, *, root: Optional[Path] = None) -> dict:
    """What is done and what is missing — the to-do list for this paper."""
    if name is None:
        return {"workspaces": [_workspace_summary(n, root) for n in Workspace.list_all(root=root)]}

    workspace = _ws(name, root=root)
    fragments = list(workspace.fragments())
    by_kind: dict[str, int] = {}
    for f in fragments:
        by_kind[f.kind] = by_kind.get(f.kind, 0) + 1

    sources = workspace.sources()
    tables = workspace.tables()
    mapped = workspace.mapped_tables()
    # Tables in a file someone has read and set aside are not waiting for
    # anyone. A review of other laboratories' data is all table and no
    # measurement, and nagging about it forever teaches people to ignore the list.
    set_aside = {s.source_id for s in sources if s.no_data_reason}
    open_tables = [
        t for t in tables
        if workspace.source_of_table(t["table_id"]) not in set_aside
    ]

    active = jobs.running(_jobs_dir(workspace))
    todo = []
    for job in active:
        todo.append(
            f"{job['kind']} {job['job_id']} is {job['state']} — call job_status"
        )
    if not sources and not active:
        todo.append("no parsed source — run ingest_pdf")
    if open_tables and not mapped:
        todo.append(f"{len(open_tables)} table(s) parsed, none mapped yet — call map_table")
    elif len(mapped) < len(open_tables):
        todo.append(
            f"{len(open_tables) - len(mapped)} of {len(open_tables)} table(s) still "
            "unmapped (fine if they hold no measurements)"
        )
    # A source with no mapped table is usually a forgotten supporting
    # information file — the measurements are frequently only in there. Unless
    # someone has read it and recorded that there is nothing to take.
    for source in sources:
        if (
            source.n_tables
            and not source.no_data_reason
            and not any(m.startswith(f"{source.source_id}_") for m in mapped)
        ):
            todo.append(
                f"source {source.source_id!r} has {source.n_tables} table(s), none mapped"
            )
    for required in ("citation", "compound", "method"):
        if not by_kind.get(required):
            todo.append(f"no {required} fragment yet — register_extraction")
    unreviewed = [f.fragmentID for f in fragments if f.review == "unreviewed"]
    if unreviewed:
        todo.append(f"{len(unreviewed)} fragment(s) not second-pass verified")

    if sources and len(set_aside) == len(sources) and not fragments:
        todo = ["every file here was read and set aside — see no_data_reason"]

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
        "running_jobs": [
            {k: j.get(k) for k in ("job_id", "kind", "label", "state", "elapsed_s")}
            for j in active
        ],
        "todo": todo,
    }


def _fragments_by_source(fragments: list) -> dict[str, int]:
    out: dict[str, int] = {}
    for fragment in fragments:
        key = fragment.anchor.source or "unknown"
        out[key] = out.get(key, 0) + 1
    return out
