"""One directory per paper, holding a document under construction.

MCP tool calls are individually stateless, but extracting a paper is not: it is
a sequence of small decisions that a person may spread over days and revisit.
Everything therefore lives in plain files on disk — readable, diffable,
resumable, and inspectable without the server running. There is no hidden state
in the process.

Layout::

    <root>/<slug>/
      source.json              # where the PDF came from, and its sha256
      parsed/markdown.md       # the parsed text — what anchors are checked against
      parsed/tables.json       # table blocks: caption, page, cells
      tables/<id>.csv          # one parsed table, as the mapping engine reads it
      mappings/<id>.yaml       # a TableSpec (see fairfluids.ingest.tabular)
      fragments/<id>.json      # one extracted fact + its source anchor
      document.json            # the assembled document
      report.json              # validator report + the deterministic checks
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional

from .fragments import Fragment

#: Where workspaces live unless the caller says otherwise.
ENV_ROOT = "FAIRFLUIDS_MCP_WORKSPACE"
DEFAULT_ROOT = Path("~/.fairfluids/workspaces").expanduser()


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


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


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

    @classmethod
    def list_all(cls, *, root: Optional[Path] = None) -> list[str]:
        base = Path(root) if root is not None else workspace_root()
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / "parsed").is_dir())

    @property
    def name(self) -> str:
        return self.path.name

    # -- source ----------------------------------------------------------

    @property
    def source(self) -> dict:
        return _read_json(self.path / "source.json", {}) or {}

    @source.setter
    def source(self, value: dict) -> None:
        _write_json(self.path / "source.json", value)

    # -- parsed artifacts -------------------------------------------------

    @property
    def markdown_path(self) -> Path:
        return self.path / "parsed" / "markdown.md"

    @property
    def markdown(self) -> str:
        p = self.markdown_path
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def write_parsed(self, markdown: str, tables: list[dict]) -> None:
        self.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        self.markdown_path.write_text(markdown, encoding="utf-8")
        _write_json(self.path / "parsed" / "tables.json", tables)

    @property
    def tables(self) -> list[dict]:
        return _read_json(self.path / "parsed" / "tables.json", []) or []

    def table_csv_path(self, table_id: str) -> Path:
        return self.path / "tables" / f"{slugify(table_id)}.csv"

    # -- mappings ---------------------------------------------------------

    def mapping_path(self, table_id: str) -> Path:
        return self.path / "mappings" / f"{slugify(table_id)}.yaml"

    def mapped_tables(self) -> list[str]:
        return sorted(p.stem for p in (self.path / "mappings").glob("*.yaml"))

    def write_mapping(self, table_id: str, spec_yaml: str) -> Path:
        path = self.mapping_path(table_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(spec_yaml, encoding="utf-8")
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
        existing = {f.fragmentID for f in self.fragments()}
        n = 1
        while f"{kind}_{n}" in existing:
            n += 1
        return f"{kind}_{n}"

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
