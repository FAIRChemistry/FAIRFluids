"""On-disk workspace that lets MCP tool calls share state across a session.

MCP tools are individual stateless calls, but the ThermoML flow is a pipeline
(search -> download -> convert -> filter -> plot). We persist the intermediate
artifacts to a workspace directory so each tool can pick up where the last left
off, and so the user can inspect the files directly.

Layout::

    <workspace>/
        hits.json          # filtered search hits (full API objects)
        search_meta.json   # query + filter summary from the last search
        xml/               # downloaded ThermoML XML files
        fairfluids/        # converted FAIRFluids JSON documents
        plots/             # rendered PNG figures
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fairfluids.io.thermoml_api import doi_of

_ENV_VAR = "FAIRFLUIDS_MCP_WORKSPACE"
_DEFAULT_DIRNAME = "fairfluids_mcp_workspace"


def workspace_root() -> Path:
    """Return the workspace root, honouring the ``FAIRFLUIDS_MCP_WORKSPACE`` env var."""
    root = os.environ.get(_ENV_VAR)
    path = Path(root).expanduser() if root else Path.cwd() / _DEFAULT_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def xml_dir() -> Path:
    d = workspace_root() / "xml"
    d.mkdir(parents=True, exist_ok=True)
    return d


def fairfluids_dir() -> Path:
    d = workspace_root() / "fairfluids"
    d.mkdir(parents=True, exist_ok=True)
    return d


def plots_dir() -> Path:
    d = workspace_root() / "plots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def doi_slug(doi: str) -> str:
    """Filesystem-safe form of a ThermoML DOI (used as a stable file stem)."""
    return doi.replace("/", "_")


# --- search hits ------------------------------------------------------------

def save_hits(hits: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    root = workspace_root()
    (root / "hits.json").write_text(
        json.dumps(hits, ensure_ascii=False), encoding="utf-8"
    )
    (root / "search_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_hits() -> list[dict[str, Any]]:
    path = workspace_root() / "hits.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def load_search_meta() -> dict[str, Any]:
    path = workspace_root() / "search_meta.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def hits_by_doi() -> dict[str, dict[str, Any]]:
    return {doi_of(hit): hit for hit in load_hits() if doi_of(hit)}


def resolve_doi_selection(dois: list[str] | str | None) -> list[str]:
    """Turn a user DOI selection into a concrete list from the cached hits.

    ``dois`` may be ``"all"`` / ``None`` (every cached hit), a single DOI string,
    or a list of DOIs. Unknown DOIs are dropped silently by the caller's lookup.
    """
    available = list(hits_by_doi().keys())
    if dois is None or dois == "all" or dois == ["all"]:
        return available
    if isinstance(dois, str):
        return [dois]
    return list(dois)


# --- converted FAIRFluids documents -----------------------------------------

def converted_paths() -> list[Path]:
    return sorted(fairfluids_dir().glob("*.json"))
