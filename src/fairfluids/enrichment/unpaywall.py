"""Look up an open-access PDF at Unpaywall, by DOI.

Fetching a paper by DOI is the one ingest path that *must* leave the machine:
Unpaywall is asked whether a free copy exists, and if it does the PDF is
downloaded. Publisher pages are never scraped — a paywalled article has to be
brought in as a local file, the same way `ingest_pdf` already works.

Opt-in, like the PubChem and Crossref lookups: nothing here runs during a parse.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote

logger = logging.getLogger(__name__)

_BASE = "https://api.unpaywall.org/v2"
_RETRYABLE = {429, 500, 502, 503}
_UA = "fairfluids (+https://github.com/fairfluids) python-requests"
_MAX_PDF = 100 * 1024 * 1024

#: Unpaywall requires a contact address. Override with FAIRFLUIDS_MAILTO.
_DEFAULT_MAILTO = "fairfluids@users.noreply.github.com"


def mailto() -> str:
    return os.environ.get("FAIRFLUIDS_MAILTO", _DEFAULT_MAILTO)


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
            logger.warning("Unpaywall request failed (%s): %s", url, exc)
            return None
    return None


def pdf_url(doi: str) -> tuple[Optional[str], Optional[str]]:
    """The best open-access PDF URL Unpaywall knows, and where it lives.

    Returns ``(None, None)`` when Unpaywall has no PDF — a closed article, a
    record with only an HTML landing page, or a DOI it does not know. That is
    not an error: it means the paper has to be ingested from a local file.
    """
    key = str(doi or "").strip()
    if not key:
        return None, None
    data = _get_json(f"{_BASE}/{quote(key, safe='/')}?email={quote(mailto())}")
    if not data:
        return None, None
    loc = data.get("best_oa_location") or {}
    url = loc.get("url_for_pdf") or None
    return url, (loc.get("host_type") or loc.get("version") or None) if url else None


def download_pdf(url: str, dest: Path, *, timeout: int = 60) -> Path:
    """Fetch *url* onto *dest*, refusing anything that is not a PDF."""
    import requests  # noqa: PLC0415

    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, timeout=timeout, headers={"User-Agent": _UA}, stream=True) as resp:
        resp.raise_for_status()
        chunks: list[bytes] = []
        size = 0
        for chunk in resp.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > _MAX_PDF:
                raise ValueError(f"refusing a download larger than {_MAX_PDF} bytes")
            chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw.lstrip().startswith(b"%PDF"):
        raise ValueError("the URL did not return a PDF")
    dest.write_bytes(raw)
    return dest
