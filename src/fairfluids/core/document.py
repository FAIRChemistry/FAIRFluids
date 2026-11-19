"""Split a document into per-DataSet parts and merge parts back — by the model.

Two writers needed this: the RO-Crate export (one self-contained payload per
DataSet entry) and the PDF-extraction pipeline (one document assembled from
per-source parts). Both used hand-written lists of top-level fields, and both
lists missed the v3.3 top-level ``derivation``, leaving dangling
``derivationID`` references in "lossless" payloads.

The layout now comes from the generated model plus
:data:`core.identity.ID_SCOPES`:

* **define-once** sections — top-level lists of a document-unique class
  (``compound``, ``system``, ``stateSpace``, ``method``, ``derivation`` …),
  merged by their identifier, first occurrence wins;
* the **entries** — ``dataset``, concatenated in order;
* **document-level** fields — everything else at the top (``documentID``,
  ``citation``, ``externalReference`` …), taken from the first part that has
  them (lists of references are unioned by identifier).

A section the schema adds is handled the moment ``lib.py`` is regenerated.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from fairfluids.core.walk import ROOT, children_of

__all__ = ["Layout", "entry_subset", "layout", "merge_documents"]

ENTRY_FIELD = "dataset"


@dataclass(frozen=True)
class Layout:
    define_once: dict[str, str]   # top-level field -> identifier field
    entries: str                  # the per-entry list ("dataset")
    document_level: tuple[str, ...]  # every other top-level field
    keyed_document_lists: dict[str, str]  # document-level lists with an identifier


@lru_cache(maxsize=1)
def layout() -> Layout:
    """The top-level sections of a FAIRFluids document, from the model."""
    from fairfluids.core.identity import ID_SCOPES
    from fairfluids.core.lib import FAIRFluidsDocument

    define_once: dict[str, str] = {}
    keyed: dict[str, str] = {}
    for field_name, child_cls, is_list in children_of(ROOT):
        id_field, scope = ID_SCOPES.get(child_cls, (None, None))
        if not is_list or field_name == ENTRY_FIELD or not id_field or scope != ROOT:
            continue
        define_once[field_name] = id_field
    # A document-level list nothing points at by ID (the paper's external
    # references) belongs to the whole document, not to an entry.
    for field_name in ("externalReference",):
        if field_name in define_once:
            keyed[field_name] = define_once.pop(field_name)
    document_level = tuple(
        f
        for f in FAIRFluidsDocument.model_fields
        if not f.startswith("ld_") and f not in define_once and f != ENTRY_FIELD
    )
    return Layout(
        define_once=define_once,
        entries=ENTRY_FIELD,
        document_level=document_level,
        keyed_document_lists=keyed,
    )


def _referenced_ids(node: Any, key: str) -> set[str]:
    """Every string value of *key* anywhere below *node*."""
    found: set[str] = set()
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            value = cur.get(key)
            if isinstance(value, str):
                found.add(value)
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return found


def entry_subset(doc: dict, dataset: dict) -> dict:
    """A self-contained document holding *dataset* and everything it refers to.

    Define-once objects are pulled in transitively: the dataset names its
    System, the System its Compounds, the StateSpace's Dimensions a Method and
    Derivations. Dataset-level ``citation``/``curation`` override the
    document's, as the RO-Crate entry describes the dataset.
    """
    lay = layout()
    pools = {
        field: {obj.get(id_field): obj for obj in doc.get(field, []) or [] if isinstance(obj, dict)}
        for field, id_field in lay.define_once.items()
    }
    wanted: dict[str, list[str]] = {field: [] for field in lay.define_once}
    frontier: list[Any] = [dataset]
    while frontier:
        node = frontier.pop()
        for field, id_field in lay.define_once.items():
            for ref in sorted(_referenced_ids(node, id_field)):
                if ref in pools[field] and ref not in wanted[field]:
                    wanted[field].append(ref)
                    frontier.append(pools[field][ref])

    sub: dict[str, Any] = {}
    for field in lay.document_level:
        value = dataset.get(field) if field in ("citation", "curation") else None
        value = value or doc.get(field)
        if value is not None:
            sub[field] = value
    for field in lay.define_once:
        # document order, not discovery order, so a payload is reproducible
        keep = set(wanted[field])
        sub[field] = [
            obj for obj in doc.get(field, []) or []
            if isinstance(obj, dict) and obj.get(lay.define_once[field]) in keep
        ]
    sub[lay.entries] = [dataset]
    return sub


def merge_documents(docs: list[dict]) -> dict:
    """Merge per-entry documents into one.

    Entries are concatenated in order; define-once objects are unioned by
    identifier (first occurrence wins); document-level fields come from the
    first part that has them, and identified document-level lists (external
    references) are unioned by identifier.
    """
    if not docs:
        return {}
    lay = layout()
    merged: dict[str, Any] = {}
    for field in lay.document_level:
        if field in lay.keyed_document_lists:
            continue
        for d in docs:
            if d.get(field) is not None:
                merged[field] = d[field]
                break

    for field, id_field in {**lay.define_once, **lay.keyed_document_lists}.items():
        seen: dict[Any, dict] = {}
        for d in docs:
            for item in d.get(field, []) or []:
                key = item.get(id_field, id(item)) if isinstance(item, dict) else id(item)
                seen.setdefault(key, item)
        if seen or field in lay.define_once:
            merged[field] = list(seen.values())

    merged[lay.entries] = [ds for d in docs for ds in (d.get(lay.entries) or [])]
    return merged
