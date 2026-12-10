"""One-pass, scope-aware index over a FAIRFluids document dict.

Built once and handed to every rule so the ruleset stays O(n) rather than
O(n·rules). It provides the ID-resolution and containment lookups the L1/L3
rules need, and records duplicate IDs per their declared scope (R1.1):

* document-wide: ``compoundID``, ``systemID``, ``stateSpaceID``, ``methodID``,
  ``datasetID``, ``derivationID``, ``referenceID``, ``seriesID``, ``modelID``
  and ``datapointID`` (document-unique since v3.3 — it is referenced
  document-wide);
* per StateSpace: ``dimensionID``;
* per Series: ``conditionID``;
* per Composition: ``CompositionEntry.compoundID``.

The scopes are :data:`fairfluids.core.identity.ID_SCOPES`; which top-level
lists hold the document-unique classes is read from the generated model.

The index follows :mod:`analysis.resolve` as a blueprint but is independent of
it (no pandas, no ``analysis`` dependency), and is richer: it is scope-aware and
carries JSON-Pointer paths so rules can point straight at a finding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

from fairfluids.core.walk import Node, walk
from fairfluids.validation.model import json_pointer

DocLike = Union[Any, dict, str, Path]


def _top_level_scopes() -> dict[str, str]:
    """Top-level list key -> identifier field, for every document-unique class.

    Read from :func:`fairfluids.core.document.layout` (the generated model plus
    :data:`core.identity.ID_SCOPES`), so a define-once list added to the schema
    is checked for duplicates without anyone remembering to add it here.
    """
    from fairfluids.core.document import layout
    from fairfluids.core.identity import ID_SCOPES

    lay = layout()
    return {
        **lay.define_once,
        lay.entries: ID_SCOPES["DataSet"][0],
        **lay.keyed_document_lists,
    }


_TOP_LEVEL_SCOPES = _top_level_scopes()


def as_dict(doc: DocLike) -> dict:
    """Normalize a model instance, dict, or JSON path to a plain dict."""
    if hasattr(doc, "model_dump"):
        return doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(doc, (str, Path)):
        return json.loads(Path(doc).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        return doc
    raise TypeError(f"Unsupported document type: {type(doc)!r}")


@dataclass(frozen=True)
class DuplicateID:
    """A collision of an ID within its scope."""

    scope: str          # e.g. "compound", "stateSpace:ss1/dimension"
    id: str
    paths: tuple[str, ...]  # JSON pointers of every node carrying the id


@dataclass
class Indexes:
    """Resolution and containment lookups over one document dict."""

    doc: dict

    # Document-wide id -> object.
    compounds: dict[str, dict] = field(default_factory=dict)
    systems: dict[str, dict] = field(default_factory=dict)
    statespaces: dict[str, dict] = field(default_factory=dict)
    methods: dict[str, dict] = field(default_factory=dict)
    datasets: dict[str, dict] = field(default_factory=dict)
    derivations: dict[str, dict] = field(default_factory=dict)
    samples: dict[str, dict] = field(default_factory=dict)
    # lotID -> (compoundID of the compound the lot is listed under, lot)
    lots: dict[str, tuple[str, dict]] = field(default_factory=dict)

    # Derived containment.
    system_components: dict[str, set[str]] = field(default_factory=dict)
    dimensions: dict[str, dict[str, dict]] = field(default_factory=dict)  # ssID -> {dimID -> dim}
    dimension_role: dict[tuple[str, str], str] = field(default_factory=dict)  # (ssID,dimID) -> in/out

    # Loose global id sets for provenance resolution (REF005/REF006).
    series_ids: set[str] = field(default_factory=set)
    datapoint_ids: set[str] = field(default_factory=set)
    fitted_model_ids: set[str] = field(default_factory=set)

    duplicates: list[DuplicateID] = field(default_factory=list)

    # True when validate() received a model instance rather than a dict: the
    # document then passed Pydantic on construction (STR000 skips it).
    from_model: bool = False

    # Model-driven traversal, built lazily (see nodes_of).
    _nodes: Optional[list[Node]] = field(default=None, repr=False)
    _by_class: Optional[dict[str, list[Node]]] = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self._build()

    # -- resolution helpers -------------------------------------------------

    def compound(self, cid: Optional[str]) -> Optional[dict]:
        return self.compounds.get(cid) if cid is not None else None

    def system(self, sid: Optional[str]) -> Optional[dict]:
        return self.systems.get(sid) if sid is not None else None

    def statespace(self, ssid: Optional[str]) -> Optional[dict]:
        return self.statespaces.get(ssid) if ssid is not None else None

    def method(self, mid: Optional[str]) -> Optional[dict]:
        return self.methods.get(mid) if mid is not None else None

    def dataset(self, dsid: Optional[str]) -> Optional[dict]:
        return self.datasets.get(dsid) if dsid is not None else None

    def derivation(self, did: Optional[str]) -> Optional[dict]:
        return self.derivations.get(did) if did is not None else None

    def sample(self, sid: Optional[str]) -> Optional[dict]:
        return self.samples.get(sid) if sid is not None else None

    def lot(self, lid: Optional[str]) -> Optional[tuple[str, dict]]:
        return self.lots.get(lid) if lid is not None else None

    def dimension(self, ssid: Optional[str], dimid: Optional[str]) -> Optional[dict]:
        return self.dimensions.get(ssid, {}).get(dimid) if ssid and dimid else None

    def components_of(self, sid: Optional[str]) -> set[str]:
        return self.system_components.get(sid, set())

    # -- model-driven traversal --------------------------------------------

    def nodes_of(self, cls: str) -> list[Node]:
        """Every object of schema class *cls* in the document, wherever the
        model puts it — a Condition under a Series *and* under a
        FittedModel's ``appliesTo``. Built on first use by :func:`core.walk`."""
        self._ensure_walked()
        return self._by_class.get(cls, [])  # type: ignore[union-attr]

    def all_nodes(self) -> list[Node]:
        """Every schema object of the document, in document order."""
        self._ensure_walked()
        return self._nodes  # type: ignore[return-value]

    def _ensure_walked(self) -> None:
        if self._nodes is not None:
            return
        self._nodes = list(walk(self.doc))
        by_class: dict[str, list[Node]] = {}
        for node in self._nodes:
            by_class.setdefault(node.cls, []).append(node)
        self._by_class = by_class

    # -- build --------------------------------------------------------------

    def _register(
        self,
        table: dict[str, dict],
        seen_paths: dict[str, list[str]],
        obj: dict,
        id_key: str,
        path: str,
    ) -> None:
        """Insert *obj* into *table* under its id, tracking duplicate paths."""
        oid = obj.get(id_key)
        if oid is None:
            return
        seen_paths.setdefault(oid, []).append(path)
        table.setdefault(oid, obj)

    @staticmethod
    def _collect_dupes(scope: str, seen_paths: dict[str, list[str]], out: list) -> None:
        for oid, paths in seen_paths.items():
            if len(paths) > 1:
                out.append(DuplicateID(scope=scope, id=oid, paths=tuple(paths)))

    def _build(self) -> None:
        doc = self.doc

        # Document-wide scopes of the top-level lists, from core.identity.ID_SCOPES.
        tables = {
            "compound": self.compounds,
            "system": self.systems,
            "stateSpace": self.statespaces,
            "method": self.methods,
            "dataset": self.datasets,
            "derivation": self.derivations,
            "sample": self.samples,
        }
        for key, id_key in _TOP_LEVEL_SCOPES.items():
            seen: dict[str, list[str]] = {}
            table = tables.get(key, {})
            for i, obj in enumerate(doc.get(key, []) or []):
                self._register(table, seen, obj, id_key, json_pointer(key, i))
            self._collect_dupes(key, seen, self.duplicates)

        # Chemical lots live under their compound but are document-unique.
        seen_lots: dict[str, list[str]] = {}
        for ci, comp in enumerate(doc.get("compound", []) or []):
            for li, lot in enumerate(comp.get("lot", []) or []):
                lid = lot.get("lotID")
                if lid is None:
                    continue
                seen_lots.setdefault(lid, []).append(json_pointer("compound", ci, "lot", li))
                self.lots.setdefault(lid, (comp.get("compoundID"), lot))
        self._collect_dupes("lot", seen_lots, self.duplicates)

        # System -> component compoundIDs.
        for sid, sys in self.systems.items():
            self.system_components[sid] = {
                c.get("compoundID")
                for c in (sys.get("component") or [])
                if c.get("compoundID")
            }

        # StateSpace -> dimensions (input + output), scope = per StateSpace.
        for si, ss in enumerate(doc.get("stateSpace", []) or []):
            ssid = ss.get("stateSpaceID")
            dims: dict[str, dict] = {}
            seen_dims: dict[str, list[str]] = {}
            for role, key in (("input", "inputDimension"), ("output", "outputDimension")):
                for di, dim in enumerate(ss.get(key, []) or []):
                    dimid = dim.get("dimensionID")
                    path = json_pointer("stateSpace", si, key, di)
                    if dimid is None:
                        continue
                    seen_dims.setdefault(dimid, []).append(path)
                    dims.setdefault(dimid, dim)
                    self.dimension_role[(ssid, dimid)] = role
            if ssid is not None:
                self.dimensions[ssid] = dims
            self._collect_dupes(f"stateSpace:{ssid}/dimension", seen_dims, self.duplicates)

        # Per-Series conditionID and per-Composition entry scopes; datapointID
        # is document-unique since v3.3 (referenced document-wide), so its
        # duplicate scope is the whole document.
        seen_dp: dict[str, list[str]] = {}
        # seriesID and modelID are document-unique too (spec, ID_SCOPES): a
        # Derivation or a fit names them by ID alone, document-wide.
        seen_series: dict[str, list[str]] = {}
        seen_models: dict[str, list[str]] = {}
        for dsi, ds in enumerate(doc.get("dataset", []) or []):
            for fmi, fm in enumerate(ds.get("fittedModel", []) or []):
                mid = fm.get("modelID")
                if mid is not None:
                    self.fitted_model_ids.add(mid)
                    seen_models.setdefault(mid, []).append(
                        json_pointer("dataset", dsi, "fittedModel", fmi)
                    )
            for sei, series in enumerate(ds.get("series", []) or []):
                sid = series.get("seriesID")
                base = json_pointer("dataset", dsi, "series", sei)
                if sid is not None:
                    self.series_ids.add(sid)
                    seen_series.setdefault(sid, []).append(base)

                seen_cond: dict[str, list[str]] = {}
                for ci, cond in enumerate(series.get("condition", []) or []):
                    cid = cond.get("conditionID")
                    if cid is not None:
                        seen_cond.setdefault(cid, []).append(base + json_pointer("condition", ci))
                    self._index_composition_entries(cond, base, ci)
                self._collect_dupes(f"series:{sid}/condition", seen_cond, self.duplicates)

                for pi, dp in enumerate(series.get("datapoint", []) or []):
                    dpid = dp.get("datapointID")
                    if dpid is not None:
                        seen_dp.setdefault(dpid, []).append(base + json_pointer("datapoint", pi))
                        self.datapoint_ids.add(dpid)
        self._collect_dupes("datapoint", seen_dp, self.duplicates)
        self._collect_dupes("series", seen_series, self.duplicates)
        self._collect_dupes("fittedModel", seen_models, self.duplicates)

    def _index_composition_entries(self, cond: dict, series_base: str, ci: int) -> None:
        """Record per-Composition duplicate entry compoundIDs (R2.5)."""
        comp = cond.get("composition")
        if not isinstance(comp, dict):
            return
        cbase = series_base + json_pointer("condition", ci, "composition")
        seen: dict[str, list[str]] = {}
        for ei, entry in enumerate(comp.get("entry", []) or []):
            cpid = entry.get("compoundID")
            if cpid is not None:
                seen.setdefault(cpid, []).append(cbase + json_pointer("entry", ei))
        self._collect_dupes(
            f"composition:{comp.get('compositionID')}/entry", seen, self.duplicates
        )
