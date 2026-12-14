"""Full API-driven ingest of a FAIRFluids document into eLabFTW (REST API v2).

Unlike the ``.eln`` exporter (``export.rocrate``), this path reaches features the
ELN file format cannot — most importantly the **Compounds inventory**: eLabFTW's
ELN importer has no compound support at all, so compounds can only be created in
(or fetched from) the inventory and linked to entries through the REST API.

Per FAIRFluids ``DataSet`` (or whole document) it:

1. creates an entry (Resource ``item`` or ``experiment``);
2. sets title, HTML body, native extra-fields (``metadata``), tags and category;
3. uploads the lossless ``fairfluids.json`` payload, the auto-generated plot and
   any source files;
4. **find-or-creates each component compound** in the inventory and links it:
   look up by InChIKey; if absent, enrich from PubChem by CID; else create from
   the local fields. eLabFTW itself de-duplicates on unique identifiers.

The presentation layer (HTML summary, extra-fields, plot) is shared verbatim
with the ``.eln`` exporter so both paths stay consistent.

Usage:
    python -m fairfluids.export.elabftw_api ff2.json \
        --url https://demo.elabftw.net --api-key "$ELAB_KEY" --genre item
    # add --dry-run to print the planned calls without touching the instance
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

from fairfluids.console import err, out
from fairfluids.export.rocrate import (
    _DocIndex,
    _elabftw_metadata,
    _field_specs,
    _html_summary,
    _plot_png,
    _sub_document,
)

# genre -> REST path segment / compounds_links entity_type
_GENRE_PATH = {"experiment": "experiments", "item": "items"}


# ---------------------------------------------------------------------------
# thin REST client
# ---------------------------------------------------------------------------

class ElabError(RuntimeError):
    pass


class ElabClient:
    """Minimal eLabFTW API v2 client. Injectable ``session`` for testing."""

    def __init__(self, base_url: str, api_key: str, *, verify: bool = True,
                 dry_run: bool = False, session: Any = None, logger=None):
        self.base = base_url.rstrip("/") + "/api/v2"
        self.dry_run = dry_run
        self._fake_id = 0
        self.log = logger or err.print
        if session is not None:
            self.session = session
        else:
            import requests
            self.session = requests.Session()
            self.session.headers.update({"Authorization": api_key})
            self.session.verify = verify

    # -- low level --------------------------------------------------------
    def _url(self, path: str) -> str:
        return f"{self.base}/{path.lstrip('/')}"

    def _request(self, method: str, path: str, *, expect=(200, 201, 204),
                 retries: int = 4, **kw) -> Any:
        url = self._url(path)
        if self.dry_run:
            if method != "GET":  # only mutating calls are worth narrating
                self.log(f"[dry-run] {method} {url} {kw.get('json') or kw.get('files') or ''}")
            return self._next_fake_location(path)

        import time
        last: Optional[Exception] = None
        for attempt in range(retries):
            try:
                resp = self.session.request(method, url, timeout=30, **kw)
            except Exception as e:  # transient connection/DNS/reset
                last = e
            else:
                if resp.status_code in expect:
                    return resp
                if resp.status_code < 500:  # client error: don't retry
                    raise ElabError(f"{method} {url} -> {resp.status_code}: {resp.text[:300]}")
                last = ElabError(f"{method} {url} -> {resp.status_code}: {resp.text[:200]}")
            if attempt < retries - 1:
                wait = 2 ** attempt
                self.log(f"  transient error on {method} {path}; retry in {wait}s")
                time.sleep(wait)
        raise ElabError(f"{method} {url} failed after {retries} attempts: {last}")

    def _next_fake_location(self, path: str) -> "_FakeResponse":
        self._fake_id += 1
        return _FakeResponse(f"{self._url(path)}/{self._fake_id}")

    @staticmethod
    def _id_from_location(resp: Any) -> int:
        loc = resp.headers.get("Location") or resp.headers.get("location") or ""
        try:
            return int(loc.rstrip("/").rsplit("/", 1)[-1])
        except (ValueError, IndexError) as e:
            raise ElabError(f"no id in Location header: {loc!r}") from e

    # -- entities ---------------------------------------------------------
    def create_entity(self, genre: str) -> int:
        seg = _GENRE_PATH[genre]
        return self._id_from_location(self._request("POST", seg, json={}))

    def patch_entity(self, genre: str, eid: int, **fields: Any) -> None:
        seg = _GENRE_PATH[genre]
        body = {k: v for k, v in fields.items() if v is not None}
        self._request("PATCH", f"{seg}/{eid}", json=body)

    def add_tag(self, genre: str, eid: int, tag: str) -> None:
        seg = _GENRE_PATH[genre]
        self._request("POST", f"{seg}/{eid}/tags", json={"tag": tag})

    def upload(self, genre: str, eid: int, filename: str, data: bytes,
               comment: Optional[str] = None) -> None:
        seg = _GENRE_PATH[genre]
        files = {"file": (filename, data)}
        payload = {"comment": comment} if comment else None
        self._request("POST", f"{seg}/{eid}/uploads", files=files, data=payload)

    # -- categories -------------------------------------------------------
    def find_or_create_category(self, genre: str, name: str) -> Optional[int]:
        types_path = "items_types" if genre == "item" else "experiments_categories"
        try:
            resp = self._request("GET", types_path)
            for row in (resp.json() or []):
                if (row.get("title") or "").strip().lower() == name.lower():
                    return int(row["id"])
            created = self._request("POST", types_path, json={"title": name})
            return self._id_from_location(created)
        except ElabError as e:  # categories are optional; don't abort the import
            self.log(f"category '{name}' unavailable ({e}); continuing without it")
            return None

    # -- compounds --------------------------------------------------------
    def find_compound_by_inchikey(self, inchi_key: str) -> Optional[int]:
        resp = self._request("GET", f"compounds?q={inchi_key}")
        for row in (resp.json() or []):
            if (row.get("inchi_key") or "") == inchi_key:
                return int(row["id"])
        return None

    def create_compound_from_cid(self, cid: int) -> int:
        resp = self._request("POST", "compounds",
                             json={"action": "duplicate", "cid": int(cid)})
        return self._id_from_location(resp)

    def create_compound(self, **fields: Any) -> int:
        body = {k: v for k, v in fields.items() if v is not None}
        return self._id_from_location(self._request("POST", "compounds", json=body))

    def link_compound(self, genre: str, eid: int, compound_id: int) -> None:
        seg = _GENRE_PATH[genre]
        self._request("POST", f"{seg}/{eid}/compounds_links/{compound_id}",
                      json={"action": "create"})


class _FakeResponse:
    """Stand-in returned in dry-run so id extraction still works."""

    def __init__(self, location: str):
        self.headers = {"Location": location}
        self.status_code = 201

    def json(self) -> list:
        return []


# ---------------------------------------------------------------------------
# compound find-or-create
# ---------------------------------------------------------------------------

def _compound_create_fields(compound: dict) -> dict:
    return {
        "name": compound.get("commonName") or compound.get("iupacName"),
        "inchi": compound.get("standardInChI"),
        "inchi_key": compound.get("standardInChIKey"),
        "smiles": compound.get("smiles"),
        "molecular_formula": compound.get("molecularFormula"),
        "cas_number": compound.get("casNumber"),
        "iupac_name": compound.get("iupacName"),
        "pubchem_cid": compound.get("pubChemID"),
    }


def resolve_compound(client: ElabClient, compound: dict, cache: dict[str, int]) -> int:
    """Return an inventory compound id: match by InChIKey, else PubChem CID, else
    create from local fields. Results cached per InChIKey within a run."""
    key = compound.get("standardInChIKey")
    if key and key in cache:
        return cache[key]

    cid: Optional[int] = None
    if key:
        cid = client.find_compound_by_inchikey(key)
    if cid is None and compound.get("pubChemID"):
        cid = client.create_compound_from_cid(compound["pubChemID"])
    if cid is None:
        cid = client.create_compound(**_compound_create_fields(compound))

    if key:
        cache[key] = cid
    return cid


# ---------------------------------------------------------------------------
# document ingest
# ---------------------------------------------------------------------------

def import_document(
    doc: dict,
    client: ElabClient,
    *,
    grain: str = "dataset",
    genre: str = "experiment",
    category: Optional[str] = None,
    source_files: Optional[list[Path]] = None,
    plots: bool = True,
    link_compounds: bool = True,
) -> list[int]:
    """Ingest a FAIRFluids document; return the created entry ids."""
    idx = _DocIndex(doc)
    category_id = client.find_or_create_category(genre, category) if category else None
    compound_cache: dict[str, int] = {}
    created: list[int] = []

    datasets = doc.get("dataset", [])
    entries = ([("document", doc, None)] if grain == "document"
               else [(ds.get("datasetID") or f"dataset_{i+1}", _sub_document(doc, idx, ds), ds)
                     for i, ds in enumerate(datasets)])

    for entry_id, payload_doc, ds in entries:
        eid = client.create_entity(genre)
        created.append(eid)

        if ds is not None:
            title = ds.get("name") or f"FAIRFluids dataset {entry_id}"
            body = _html_summary(doc, idx, ds)
            metadata = _elabftw_metadata(_field_specs(doc, idx, ds))
            system = idx.systems.get(ds.get("systemID"), {})
        else:
            title = f"FAIRFluids document {doc.get('documentID', '')}".strip()
            body = f"<h1>{title}</h1><p>{len(datasets)} datasets attached.</p>"
            metadata = None
            system = {}

        client.patch_entity(genre, eid, title=title, body=body, content_type=1,
                            metadata=metadata)
        # Category/resource-type is set separately and never fatally: its id space
        # differs between eLabFTW versions (items_types vs items_categories), so a
        # rejected category must not lose the entry's title/body/metadata.
        if category_id is not None:
            try:
                client.patch_entity(genre, eid, category=category_id)
            except ElabError as e:
                client.log(f"  category not set on {genre} {eid} ({e})")
        self_log(client, f"created {genre} {eid}: {title}")

        # tags: system name + compound common names
        tags = [system.get("name")] + [
            idx.compounds.get(c.get("compoundID"), {}).get("commonName")
            for c in system.get("component", [])
        ]
        for tag in dict.fromkeys(t for t in tags if t):
            client.add_tag(genre, eid, tag)

        # uploads: lossless payload, plot, source files
        payload_bytes = json.dumps(payload_doc or doc, indent=2, ensure_ascii=False).encode()
        client.upload(genre, eid, "fairfluids.json", payload_bytes,
                      comment="Complete FAIRFluids document as JSON-LD (lossless payload).")
        if plots and ds is not None:
            ss = idx.state_spaces.get(ds.get("stateSpaceID"), {})
            png = _plot_png(payload_doc, ss) if ss else None
            if png:
                client.upload(genre, eid, "plot.png", png,
                              comment="Property vs. temperature (auto-generated).")
        for sf in source_files or []:
            client.upload(genre, eid, sf.name, sf.read_bytes(), comment="Original source record.")

        # compounds inventory: find-or-create + link
        if link_compounds and ds is not None:
            for comp in system.get("component", []):
                cpd = idx.compounds.get(comp.get("compoundID"))
                if not cpd:
                    continue
                compound_id = resolve_compound(client, cpd, compound_cache)
                client.link_compound(genre, eid, compound_id)
                self_log(client, f"  linked compound {compound_id} "
                                 f"({cpd.get('commonName') or comp.get('compoundID')})")

    return created


def self_log(client: ElabClient, msg: str) -> None:
    client.log(msg)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Ingest a FAIRFluids document into eLabFTW via REST API v2.")
    p.add_argument("input", type=Path, help="FAIRFluids document JSON (e.g. ff2.json)")
    p.add_argument("--url", required=True, help="eLabFTW base URL, e.g. https://demo.elabftw.net")
    p.add_argument("--api-key", default="", help="API key (or set ELAB_API_KEY)")
    p.add_argument("--grain", choices=["dataset", "document"], default="dataset")
    p.add_argument("--genre", choices=["experiment", "item"], default="experiment",
                   help="entity kind for the measurement entries (default: experiment)")
    p.add_argument("--category", default=None,
                   help="resource type / category name to find-or-create and assign "
                        "(best-effort; id space is version-specific). Off by default.")
    p.add_argument("--source", type=Path, action="append", default=[])
    p.add_argument("--no-plots", dest="plots", action="store_false")
    p.add_argument("--no-compounds", dest="link_compounds", action="store_false",
                   help="skip compound inventory find-or-create + linking")
    p.add_argument("--insecure", dest="verify", action="store_false", help="skip TLS verification")
    p.add_argument("--dry-run", action="store_true", help="print planned calls, change nothing")
    args = p.parse_args(argv)

    import os
    api_key = args.api_key or os.environ.get("ELAB_API_KEY", "")
    if not api_key and not args.dry_run:
        p.error("an --api-key (or ELAB_API_KEY) is required unless --dry-run")

    doc = json.loads(args.input.read_text(encoding="utf-8"))
    client = ElabClient(args.url, api_key, verify=args.verify, dry_run=args.dry_run)
    ids = import_document(doc, client, grain=args.grain, genre=args.genre,
                          category=args.category, source_files=args.source,
                          plots=args.plots, link_compounds=args.link_compounds)
    out.print(f"created {len(ids)} {args.genre}(s): {ids}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
