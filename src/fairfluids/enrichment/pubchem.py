"""PubChem enrichment — one isolated, reusable I/O boundary.

All PubChem network access funnels through this module so any producer (ThermoML
ingest today, CSV converter tomorrow) can enrich a compound the *same* way. The
public entry point is :func:`enrich_compound`, which resolves a PubChem CID via a
fixed identifier chain and returns new-schema ``Compound`` fields (incl.
``molecularWeight``, which unlocks mass↔mole composition conversion).

Resolution chain (first hit wins):

    pubChemID → InChI → SMILES → commonName (with warning)

Name-based resolution is the least reliable step (a name can be ambiguous), so a
warning is emitted whenever a compound is resolved by name alone.

Fields already known to the caller stay authoritative — enrichment only *fills
gaps*. Results are cached in-process per identifier, and every network failure
degrades gracefully to ``{}`` (never raises), so enrichment is always optional.

Verifying an identifier is the opposite operation: the declared value must not
win, or it would be compared against itself. Callers checking a compound
resolve the CID themselves and read the record with
:func:`fetch_compound_from_pubchem` / :func:`cas_numbers`.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Optional
from urllib.parse import quote

logger = logging.getLogger(__name__)

_BASE = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound"
_PROPS = "IUPACName,MolecularFormula,MolecularWeight,SMILES,InChI,InChIKey,Title"
_RETRYABLE = {429, 500, 502, 503}

#: A CAS registry number, as PubChem lists it among a compound's synonyms.
_CAS_RE = re.compile(r"^\d{2,7}-\d{2}-\d$")

# In-process cache: identifier key -> enriched dict (or {} for a known miss).
_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
# In-process cache: CID -> synonyms (or [] for a known miss).
_SYNONYMS: dict[int, list[str]] = {}


def _requests():
    """Import requests lazily so the module imports without the network stack."""
    import requests  # noqa: PLC0415

    return requests


# ---------------------------------------------------------------------------
# CID resolution
# ---------------------------------------------------------------------------


def _get_json(url: str, *, timeout: int = 30, max_retries: int = 3, retry_delay: float = 2.0):
    requests = _requests()
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, timeout=timeout)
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
            logger.warning("PubChem request failed (%s): %s", url, exc)
            return None
    return None


def search_cid_by_name(name: str) -> Optional[int]:
    if not name:
        return None
    data = _get_json(f"{_BASE}/name/{quote(name)}/cids/JSON")
    cids = (data or {}).get("IdentifierList", {}).get("CID", [])
    return int(cids[0]) if cids else None


def search_cid_by_smiles(smiles: str) -> Optional[int]:
    if not smiles or not smiles.strip():
        return None
    data = _get_json(f"{_BASE}/smiles/{quote(smiles.strip(), safe='')}/cids/JSON")
    cids = (data or {}).get("IdentifierList", {}).get("CID", [])
    return int(cids[0]) if cids else None


def search_cid_by_inchi(inchi: str) -> Optional[int]:
    """Resolve a CID from a full InChI string (PubChem requires POST for InChI)."""
    if not inchi or not inchi.strip():
        return None
    requests = _requests()
    try:
        resp = requests.post(
            f"{_BASE}/inchi/cids/JSON",
            data={"inchi": inchi.strip()},
            timeout=30,
        )
        if resp.status_code == 200:
            cids = resp.json().get("IdentifierList", {}).get("CID", [])
            return int(cids[0]) if cids else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("PubChem InChI search failed: %s", exc)
    return None


# ---------------------------------------------------------------------------
# CID -> metadata
# ---------------------------------------------------------------------------


def fetch_compound_from_pubchem(cid: int) -> dict[str, Any]:
    """Fetch new-schema ``Compound`` fields for a known CID (``{}`` on failure)."""
    data = _get_json(f"{_BASE}/cid/{cid}/property/{_PROPS}/JSON", timeout=15)
    props = (data or {}).get("PropertyTable", {}).get("Properties", [])
    if not props:
        return {}
    p = props[0]
    mw = p.get("MolecularWeight")
    try:
        mw = float(mw) if mw is not None else None
    except (TypeError, ValueError):
        mw = None
    return {
        "pubChemID": cid,
        "commonName": p.get("Title"),
        "iupacName": p.get("IUPACName"),
        "smiles": p.get("SMILES"),
        "standardInChI": p.get("InChI"),
        "standardInChIKey": p.get("InChIKey"),
        "molecularWeight": mw,
        "molecularFormula": p.get("MolecularFormula"),
    }


def fetch_synonyms(cid: int, *, use_cache: bool = True) -> list[str]:
    """Every name PubChem lists for a CID (``[]`` on failure)."""
    cid = int(cid)
    if use_cache and cid in _SYNONYMS:
        return _SYNONYMS[cid]
    data = _get_json(f"{_BASE}/cid/{cid}/synonyms/JSON", timeout=15)
    entries = (data or {}).get("InformationList", {}).get("Information", [])
    names = [str(s) for s in entries[0].get("Synonym", [])] if entries else []
    if use_cache:
        _SYNONYMS[cid] = names
    return names


def cas_numbers(cid: int, *, use_cache: bool = True) -> list[str]:
    """The CAS registry numbers among a CID's synonyms.

    PubChem carries no dedicated CAS field, but its synonym list holds every
    number ever assigned to the substance — current, superseded and the ones
    belonging to hydrates or technical grades. The list is therefore the right
    thing to test *membership* against, not to pick a single answer from.
    """
    return [s for s in fetch_synonyms(cid, use_cache=use_cache) if _CAS_RE.match(s)]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def enrich_compound(
    *,
    pubchem_cid: Optional[int] = None,
    inchi: Optional[str] = None,
    inchikey: Optional[str] = None,
    smiles: Optional[str] = None,
    common_name: Optional[str] = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Enrich one compound from PubChem via ``CID → InChI → SMILES → name``.

    Args:
        pubchem_cid, inchi, inchikey, smiles, common_name: whatever identifiers
            the caller has. Resolution tries them in the fixed order above.
        use_cache: reuse in-process results for repeated identifiers.

    Returns:
        A dict of new-schema ``Compound`` fields (``pubChemID``, ``commonName``,
        ``iupacName``, ``smiles``, ``standardInChI``, ``standardInChIKey``,
        ``molecularWeight``, ``molecularFormula``). Empty ``{}`` when the compound
        cannot be resolved. Caller-supplied identifiers stay authoritative.
    """
    key = (
        "cid" if pubchem_cid else "inchi" if inchi else "smiles" if smiles else "name",
        str(pubchem_cid or inchi or smiles or common_name or ""),
    )
    if use_cache and key in _CACHE:
        fetched = _CACHE[key]
    else:
        cid = pubchem_cid
        if cid is None and inchi:
            cid = search_cid_by_inchi(inchi)
        if cid is None and smiles:
            cid = search_cid_by_smiles(smiles)
        if cid is None and common_name:
            cid = search_cid_by_name(common_name)
            if cid is not None:
                logger.warning(
                    "PubChem: compound %r resolved by name only (ambiguous — verify).",
                    common_name,
                )
        fetched = fetch_compound_from_pubchem(cid) if cid is not None else {}
        if use_cache:
            _CACHE[key] = fetched

    if not fetched:
        return {}

    # Caller-supplied identifiers win; enrichment fills the gaps.
    out = dict(fetched)
    if inchi:
        out["standardInChI"] = inchi
    if inchikey:
        out["standardInChIKey"] = inchikey
    if smiles:
        out["smiles"] = smiles
    if common_name:
        out["commonName"] = common_name
    return out


def clear_cache() -> None:
    """Drop the in-process enrichment cache."""
    _CACHE.clear()
    _SYNONYMS.clear()


__all__ = [
    "enrich_compound",
    "fetch_compound_from_pubchem",
    "fetch_synonyms",
    "cas_numbers",
    "search_cid_by_name",
    "search_cid_by_smiles",
    "search_cid_by_inchi",
    "clear_cache",
]
