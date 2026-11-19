"""One directory per paper, holding a document under construction.

MCP tool calls are individually stateless, but extracting a paper is not: it is
a sequence of small decisions that a person may spread over days and revisit.
Everything therefore lives in plain files on disk — readable, diffable,
resumable, and inspectable without the server running. There is no hidden state
in the process.

A paper is frequently **more than one file**: the article carries the methods
and the compounds, while the measurements sit in the supporting information. So
a workspace holds several *sources*, each parsed separately and each keeping its
own identity. Table ids are prefixed with their source (``si_t1``), quotes
record which source they were found in, and every dataset carries the hash of
the file its numbers came from. Nothing is pooled into an anonymous blob,
because "which file did this come from" is exactly the question an auditor asks.

Layout::

    <root>/<slug>/
      sources.json               # one entry per parsed file, in order
      parsed/<source>/markdown.md    # the parsed text — what anchors are checked against
      parsed/<source>/tables.json    # table blocks: caption, page, cells
      tables/<source>_<id>.csv       # one parsed table, as the mapping engine reads it
      mappings/<source>_<id>.yaml    # a TableSpec (see fairfluids.ingest.tabular)
      fragments/<id>.json            # one extracted fact + its source anchor
      document.json                  # the assembled document
      report.json                    # validator report + the deterministic checks
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator, Optional

from .fragments import Fragment

#: Where workspaces live unless the caller says otherwise.
ENV_ROOT = "FAIRFLUIDS_MCP_WORKSPACE"
DEFAULT_ROOT = Path("~/.fairfluids/workspaces").expanduser()

#: Directories `find_pdf` searches, ``os.pathsep``-separated.
ENV_PDF_ROOTS = "FAIRFLUIDS_PDF_ROOTS"

#: The source id given to the first file registered in a workspace.
PRIMARY_SOURCE = "paper"

#: ``<source>_t<n>`` — how :meth:`Workspace.add_source` namespaces a table id.
_TABLE_ID = re.compile(r"(.+)_t\d+")


def workspace_root() -> Path:
    root = Path(os.environ.get(ENV_ROOT, DEFAULT_ROOT)).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return root


def slugify(text: str) -> str:
    """A filesystem- and Identifier-safe name (``^[a-z][a-z0-9_-]*$``)."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    if not slug:
        return "paper"
    return slug if slug[0].isalpha() else f"p_{slug}"


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _atomic_write_text(path: Path, text: str) -> None:
    """Write *text* so a reader sees the old file or the new one, never half.

    The MCP server runs tool calls on a thread pool, so two calls can write the
    same workspace at once; a plain ``write_text`` interrupted or overlapped
    left a truncated JSON file that broke every later read of the workspace.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_json(path: Path, data: Any) -> None:
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False))


# One re-entrant lock per workspace directory, shared by every thread of the
# process; plus an advisory file lock where the platform has one, so a second
# server process on the same workspace waits too.
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


@contextmanager
def _workspace_lock(path: Path) -> Iterator[None]:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock:
        handle = None
        try:
            try:
                import fcntl

                path.mkdir(parents=True, exist_ok=True)
                handle = open(path / ".lock", "a")  # noqa: SIM115 — held for the block
                fcntl.flock(handle, fcntl.LOCK_EX)
            except ImportError:  # no fcntl (Windows): the thread lock still holds
                handle = None
            yield
        finally:
            if handle is not None:
                handle.close()  # releases the flock


@dataclass
class Source:
    """One parsed file: the article, its supporting information, an erratum."""

    source_id: str
    path: Optional[str] = None
    sha256: Optional[str] = None
    backend: str = "mineru"
    label: Optional[str] = None
    n_tables: int = 0
    n_chars: int = 0
    #: Why this file contributes no data, once someone has read it and decided.
    #: A supporting information whose only table compares the literature has
    #: nothing to ingest, and saying so is different from not having looked.
    no_data_reason: Optional[str] = None
    #: Which parser build produced the tables, and how it was called. The
    #: content hash identifies the PDF; this identifies the reading of it,
    #: without which "same hash, different tables" after an upgrade has no
    #: explanation anywhere in the record.
    parser: Optional[dict] = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Workspace:
    """A paper's extraction workspace."""

    path: Path

    # -- construction ----------------------------------------------------

    @classmethod
    def open(cls, name: str, *, root: Optional[Path] = None, create: bool = True) -> "Workspace":
        base = Path(root) if root is not None else workspace_root()
        ws = cls(base / slugify(name))
        if create:
            for sub in ("parsed", "tables", "mappings", "fragments"):
                (ws.path / sub).mkdir(parents=True, exist_ok=True)
        elif not ws.path.is_dir():
            raise FileNotFoundError(f"no workspace named {name!r} under {base}")
        return ws

    def locked(self):
        """Hold the workspace lock for a read-modify-write (re-entrant)."""
        return _workspace_lock(self.path)

    @classmethod
    def list_all(cls, *, root: Optional[Path] = None) -> list[str]:
        base = Path(root) if root is not None else workspace_root()
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / "parsed").is_dir())

    @property
    def name(self) -> str:
        return self.path.name

    # -- sources ----------------------------------------------------------

    @property
    def sources_path(self) -> Path:
        return self.path / "sources.json"

    def sources(self) -> list[Source]:
        """Every parsed file, in registration order. The first is the primary."""
        return [Source(**entry) for entry in _read_json(self.sources_path, []) or []]

    def source_ids(self) -> list[str]:
        return [s.source_id for s in self.sources()]

    def get_source(self, source_id: str) -> Optional[Source]:
        return next((s for s in self.sources() if s.source_id == source_id), None)

    def primary_source(self) -> Optional[Source]:
        sources = self.sources()
        return sources[0] if sources else None

    def _write_sources(self, sources: list[Source]) -> None:
        _write_json(self.sources_path, [s.as_dict() for s in sources])

    def parsed_dir(self, source_id: str) -> Path:
        return self.path / "parsed" / slugify(source_id)

    def markdown_path(self, source_id: str) -> Path:
        return self.parsed_dir(source_id) / "markdown.md"

    def markdown(self, source_id: str) -> str:
        path = self.markdown_path(source_id)
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def add_source(self, source: Source, markdown: str, tables: list[dict]) -> Source:
        """Store one parsed file, replacing that source if it already exists.

        Table ids are prefixed with the source id here rather than at parse
        time, so the parser stays unaware of workspaces and two files can both
        contain a "Table 1" without colliding.
        """
        with self.locked():
            sid = slugify(source.source_id)
            source.source_id = sid

            namespaced = []
            for table in tables:
                table = dict(table)
                table["table_id"] = f"{sid}_{table['table_id']}"
                table["source"] = sid
                namespaced.append(table)

            source.n_tables = len(namespaced)
            source.n_chars = len(markdown)

            self.parsed_dir(sid).mkdir(parents=True, exist_ok=True)
            _atomic_write_text(self.markdown_path(sid), markdown)
            _write_json(self.parsed_dir(sid) / "tables.json", namespaced)

            # Replacing a source keeps its position. Order decides which file is
            # primary, and re-parsing the article must not quietly promote the
            # supporting information to stand for the whole document.
            sources = self.sources()
            at = next((i for i, s in enumerate(sources) if s.source_id == sid), None)
            if at is None:
                sources.append(source)
            else:
                sources[at] = source
            self._write_sources(sources)
            return source

    def add_table(self, table: dict, source_id: str) -> dict:
        """Add a table that was derived rather than parsed, keeping its origin.

        Used when several parsed pieces of one table are joined back together.
        The derived table is stored alongside the pieces rather than replacing
        them: the pieces are what the parser actually produced, and the round
        trip still has to be able to find every value in one of them.
        """
        with self.locked():
            sid = slugify(source_id)
            tables = self.tables(sid)
            at = next((i for i, t in enumerate(tables) if t["table_id"] == table["table_id"]), None)
            if at is None:
                tables.append(table)
            else:
                tables[at] = table
            _write_json(self.parsed_dir(sid) / "tables.json", tables)

            sources = self.sources()
            for source in sources:
                if source.source_id == sid:
                    source.n_tables = len(tables)
            self._write_sources(sources)
            return table

    def set_no_data_reason(self, source_id: str, reason: Optional[str]) -> Optional[Source]:
        """Record (or clear) why a source contributes nothing to ingest."""
        with self.locked():
            sid = slugify(source_id)
            sources = self.sources()
            at = next((i for i, s in enumerate(sources) if s.source_id == sid), None)
            if at is None:
                return None
            sources[at].no_data_reason = reason or None
            self._write_sources(sources)
            return sources[at]

    def purge_source_files(self, source_id: str) -> dict:
        """Delete a source's parsed text, tables and mappings, keeping its slot.

        The mappings go too: a mapping names columns of a specific parsed table,
        and after a re-parse those columns may have moved. Silently keeping it
        is how a mapping ends up describing a different table — the failure this
        whole layout exists to prevent.
        """
        sid = slugify(source_id)
        removed_tables = sorted(p.stem for p in (self.path / "tables").glob(f"{sid}_*.csv"))
        removed_mappings = sorted(p.stem for p in (self.path / "mappings").glob(f"{sid}_*.yaml"))

        shutil.rmtree(self.parsed_dir(sid), ignore_errors=True)
        for stem in removed_tables:
            (self.path / "tables" / f"{stem}.csv").unlink(missing_ok=True)
        for stem in removed_mappings:
            (self.path / "mappings" / f"{stem}.yaml").unlink(missing_ok=True)
        return {"source": sid, "tables": removed_tables, "mappings": removed_mappings}

    def drop_source(self, source_id: str) -> dict:
        """Remove a source and everything derived from it."""
        with self.locked():
            removed = self.purge_source_files(source_id)
            self._write_sources([s for s in self.sources() if s.source_id != removed["source"]])
            return removed

    # -- parsed artifacts -------------------------------------------------

    def tables(self, source_id: Optional[str] = None) -> list[dict]:
        """Parsed tables — of one source, or of all sources in source order."""
        if source_id is not None:
            return _read_json(self.parsed_dir(source_id) / "tables.json", []) or []
        out: list[dict] = []
        for source in self.sources():
            out.extend(_read_json(self.parsed_dir(source.source_id) / "tables.json", []) or [])
        return out

    def get_table(self, table_id: str) -> Optional[dict]:
        return next((t for t in self.tables() if t["table_id"] == table_id), None)

    def source_of_table(self, table_id: str) -> Optional[str]:
        """Which source a table id belongs to."""
        table = self.get_table(table_id)
        if table is not None and table.get("source"):
            return str(table["source"])
        # Fall back to the id's prefix, which still resolves after the source
        # was dropped — a dangling mapping has to be able to name what it lost.
        match = _TABLE_ID.fullmatch(table_id)
        return match.group(1) if match else None

    def table_csv_path(self, table_id: str) -> Path:
        return self.path / "tables" / f"{slugify(table_id)}.csv"

    # -- mappings ---------------------------------------------------------

    def mapping_path(self, table_id: str) -> Path:
        return self.path / "mappings" / f"{slugify(table_id)}.yaml"

    def mapped_tables(self) -> list[str]:
        return sorted(p.stem for p in (self.path / "mappings").glob("*.yaml"))

    def write_mapping(self, table_id: str, spec_yaml: str) -> Path:
        path = self.mapping_path(table_id)
        _atomic_write_text(path, spec_yaml)
        return path

    def clear_mapping(self, table_id: str) -> bool:
        path = self.mapping_path(table_id)
        if path.exists():
            path.unlink()
            return True
        return False

    # -- fragments --------------------------------------------------------

    def fragment_path(self, fragment_id: str) -> Path:
        return self.path / "fragments" / f"{slugify(fragment_id)}.json"

    def write_fragment(self, fragment: Fragment) -> Path:
        path = self.fragment_path(fragment.fragmentID)
        _write_json(path, fragment.model_dump(exclude_none=True))
        return path

    def fragments(self, *, kind: Optional[str] = None) -> Iterator[Fragment]:
        for path in sorted((self.path / "fragments").glob("*.json")):
            fragment = Fragment.model_validate(_read_json(path))
            if kind is None or fragment.kind == kind:
                yield fragment

    def get_fragment(self, fragment_id: str) -> Optional[Fragment]:
        data = _read_json(self.fragment_path(fragment_id))
        return Fragment.model_validate(data) if data else None

    def drop_fragment(self, fragment_id: str) -> bool:
        path = self.fragment_path(fragment_id)
        if path.exists():
            path.unlink()
            return True
        return False

    def next_fragment_id(self, kind: str) -> str:
        """The next free ``<kind>_<n>``. Only meaningful under :meth:`locked`
        — :meth:`store_new_fragment` is the race-free way to use it."""
        existing = {f.fragmentID for f in self.fragments()}
        n = 1
        while f"{kind}_{n}" in existing:
            n += 1
        return f"{kind}_{n}"

    def store_new_fragment(self, kind: str, make: Any, fragment_id: Optional[str] = None) -> Fragment:
        """Allocate a fragment id and write the fragment in one locked step.

        Two concurrent ``register_extraction`` calls used to both read
        ``compound_1`` as free and both write it — one fact silently replaced
        the other. *make* turns the id into the Fragment to store.
        """
        with self.locked():
            fragment = make(fragment_id or self.next_fragment_id(kind))
            self.write_fragment(fragment)
            return fragment

    # -- outputs ----------------------------------------------------------

    @property
    def document_path(self) -> Path:
        return self.path / "document.json"

    @property
    def report_path(self) -> Path:
        return self.path / "report.json"

    def write_document(self, document: dict) -> Path:
        _write_json(self.document_path, document)
        return self.document_path

    def write_report(self, report: dict) -> Path:
        _write_json(self.report_path, report)
        return self.report_path

    @property
    def document(self) -> Optional[dict]:
        return _read_json(self.document_path)

    @property
    def report(self) -> Optional[dict]:
        return _read_json(self.report_path)

    def texts(self, source_id: Optional[str] = None) -> dict[str, str]:
        """``{source_id: parsed text}`` — what a quote is checked against."""
        ids = [source_id] if source_id is not None else self.source_ids()
        return {sid: self.markdown(sid) for sid in ids}
