"""Reverse importer: ELN RO-Crate (``.eln``) -> FAIRFluids document.

Phase 2 of the eLabFTW round-trip. Reads a ``.eln`` produced by
``export.rocrate`` and reconstructs the FAIRFluids document, making eLabFTW a
lossless store rather than a display-only sink.

Resolution order:

1. **Authoritative root payload** — if the crate contains the complete source
   document (``fairfluids.document.json``, attached at the crate root by the
   exporter), it is returned verbatim. This is byte-lossless.
2. **Merge of per-entry payloads** — otherwise the per-entry ``fairfluids.json``
   sub-documents are merged: datasets are concatenated and the define-once
   entities (compound/system/stateSpace/method) are unioned by their local ID.
   This reconstructs everything reachable from at least one dataset.

Usage:
    python -m fairfluids.export.roundtrip urea_water.eln -o restored.json
    python -m fairfluids.export.roundtrip urea_water.eln --validate   # load into the model
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Optional

from fairfluids.export.rocrate import ROOT_DOCUMENT_NAME

# define-once list fields keyed by "<field>ID" for de-duplicated merging
_DEFINE_ONCE = {
    "compound": "compoundID",
    "system": "systemID",
    "stateSpace": "stateSpaceID",
    "method": "methodID",
    "derivation": "derivationID",
}
# document-level scalar/object fields carried from the first payload seen
_DOC_SCALARS = ("documentID", "version", "citation", "curation")


# ---------------------------------------------------------------------------
# crate reading
# ---------------------------------------------------------------------------

def _read_crate(zf: zipfile.ZipFile) -> tuple[str, dict]:
    """Return (root-folder, ro-crate-metadata dict)."""
    root = next((n.split("/", 1)[0] for n in zf.namelist() if "/" in n), "")
    meta_arc = f"{root}/ro-crate-metadata.json" if root else "ro-crate-metadata.json"
    meta = json.loads(zf.read(meta_arc))
    return root, meta


def _file_nodes(meta: dict) -> list[dict]:
    return [n for n in meta.get("@graph", []) if n.get("@type") == "File"]


def _load_json_member(zf: zipfile.ZipFile, root: str, rel_id: str) -> dict:
    """Load a File node's bytes (its ``@id`` is ``./<path>``) as JSON."""
    arc = f"{root}/{rel_id.lstrip('./')}" if root else rel_id.lstrip("./")
    return json.loads(zf.read(arc))


# ---------------------------------------------------------------------------
# merging
# ---------------------------------------------------------------------------

def merge_documents(docs: list[dict]) -> dict:
    """Merge per-entry FAIRFluids sub-documents into one document.

    Datasets are concatenated in order; define-once entities are unioned by ID
    (first occurrence wins). Document-level scalars come from the first doc that
    provides them. External references are unioned by referenceID (or identity).
    """
    if not docs:
        return {}
    merged: dict[str, Any] = {}
    for field in _DOC_SCALARS:
        for d in docs:
            if d.get(field) is not None:
                merged[field] = d[field]
                break

    for field, id_key in _DEFINE_ONCE.items():
        seen: dict[Any, dict] = {}
        for d in docs:
            for item in d.get(field, []) or []:
                key = item.get(id_key, id(item))
                seen.setdefault(key, item)
        merged[field] = list(seen.values())

    merged["dataset"] = [ds for d in docs for ds in (d.get("dataset") or [])]

    ext_seen: dict[Any, dict] = {}
    for d in docs:
        for ref in d.get("externalReference", []) or []:
            ext_seen.setdefault(ref.get("referenceID", id(ref)), ref)
    if ext_seen:
        merged["externalReference"] = list(ext_seen.values())

    return merged


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def read_eln(path: Path, *, prefer_full: bool = True) -> dict:
    """Reconstruct the FAIRFluids document from a ``.eln`` archive."""
    with zipfile.ZipFile(path) as zf:
        root, meta = _read_crate(zf)
        files = _file_nodes(meta)

        if prefer_full:
            full = next((f for f in files if f.get("name") == ROOT_DOCUMENT_NAME), None)
            if full is not None:
                return _load_json_member(zf, root, full["@id"])

        payloads = [
            _load_json_member(zf, root, f["@id"])
            for f in files
            if f.get("name") == "fairfluids.json"
        ]
        if not payloads:
            raise ValueError(
                f"No FAIRFluids payload found in {path} "
                f"(neither {ROOT_DOCUMENT_NAME} nor fairfluids.json entries)."
            )
        return merge_documents(payloads)


def read_eln_as_model(path: Path, *, prefer_full: bool = True):
    """Reconstruct and validate into the generated ``FAIRFluidsDocument`` model.

    JSON-LD keys (``@id``/``@type``/``@context``) are ignored by the model and
    regenerated on next serialisation; scientific content round-trips.
    """
    from fairfluids.core.lib import FAIRFluidsDocument  # local import: heavy, optional

    return FAIRFluidsDocument.model_validate(read_eln(path, prefer_full=prefer_full))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Reconstruct a FAIRFluids document from an ELN RO-Crate.")
    p.add_argument("input", type=Path, help="input .eln archive")
    p.add_argument("-o", "--out", type=Path, help="output JSON path (default: stdout)")
    p.add_argument("--merge", action="store_true",
                   help="force merging per-entry payloads (ignore the root document)")
    p.add_argument("--validate", action="store_true",
                   help="load into the FAIRFluidsDocument model to validate")
    args = p.parse_args(argv)

    doc = read_eln(args.input, prefer_full=not args.merge)
    if args.validate:
        from fairfluids.core.lib import FAIRFluidsDocument
        FAIRFluidsDocument.model_validate(doc)
        print("validated against FAIRFluidsDocument model", file=sys.stderr)

    text = json.dumps(doc, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        n = len(doc.get("dataset", []))
        print(f"wrote {args.out}  ({n} dataset(s), "
              f"{sum(len(doc.get(f, [])) for f in _DEFINE_ONCE)} define-once entities)")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
