"""Fetch a paper's bibliographic record from Crossref, by DOI.

A citation is the one part of an extraction that a model is most tempted to
write from memory: it recognises the paper, and the volume and page numbers it
produces are plausible and often wrong. The DOI is printed on the page and can
be quoted; everything hanging off it is better fetched than recalled.

Opt-in, like the PubChem cross-check: nothing here runs during a parse.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional
from urllib.parse import quote

logger = logging.getLogger(__name__)

_BASE = "https://api.crossref.org/works"
_RETRYABLE = {429, 500, 502, 503}

#: Crossref asks callers to identify themselves; it gets a faster pool for it.
_UA = "fairfluids (+https://github.com/fairfluids) python-requests"

# In-process cache: DOI -> record (or {} for a known miss).
_CACHE: dict[str, dict[str, Any]] = {}


def _get_json(url: str, *, timeout: int = 30, max_retries: int = 3, retry_delay: float = 2.0):
    import requests  # noqa: PLC0415

    for attempt in range(max_retries):
        try:
            resp = requests.get(url, timeout=timeout, headers={"User-Agent": _UA})
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in _RETRYABLE and attempt < max_retries - 1:
                time.sleep(retry_delay * (2**attempt))
                continue
            return None
        except Exception as exc:  # noqa: BLE001 — network boundary
            if attempt < max_retries - 1:
                time.sleep(retry_delay * (2**attempt))
                continue
            logger.warning("Crossref request failed (%s): %s", url, exc)
            return None
    return None


def normalize_doi(doi: str) -> str:
    """Strip the prefixes a DOI is printed with, keeping the DOI itself."""
    text = str(doi or "").strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi.org/", "doi:", "DOI:"):
        if text.lower().startswith(prefix.lower()):
            text = text[len(prefix):]
    return text.strip().strip(".,;()")


def fetch_citation(doi: str, *, use_cache: bool = True) -> dict[str, Any]:
    """The Crossref record for *doi*, in the fields a Citation carries.

    Returns ``{}`` when Crossref does not know the DOI — a preprint, a very
    recent paper, or a typo. An empty result is not an error: it means the
    citation has to be read off the page instead.
    """
    key = normalize_doi(doi)
    if not key:
        return {}
    if use_cache and key in _CACHE:
        return dict(_CACHE[key])

    data = _get_json(f"{_BASE}/{quote(key, safe='/')}")
    record = _from_crossref((data or {}).get("message") or {})
    _CACHE[key] = dict(record)
    return record


def _from_crossref(message: dict) -> dict[str, Any]:
    if not message:
        return {}

    authors = []
    for author in message.get("author") or []:
        name = " ".join(p for p in (author.get("given"), author.get("family")) if p)
        if name:
            authors.append(name)

    out: dict[str, Any] = {
        "doi": message.get("DOI"),
        "title": _first(message.get("title")),
        "pubName": _first(message.get("container-title")),
        "publicationYear": _year(message),
        "volume": message.get("volume"),
        "issue": message.get("issue"),
        "page": message.get("page") or message.get("article-number"),
        "authors": authors,
        "publisher": message.get("publisher"),
        "type": message.get("type"),
    }
    return {k: v for k, v in out.items() if v}


def _first(value: Any) -> Optional[str]:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _year(message: dict) -> Optional[str]:
    for key in ("issued", "published-print", "published-online", "created"):
        parts = (message.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return str(parts[0][0])
    return None


def clear_cache() -> None:
    _CACHE.clear()
