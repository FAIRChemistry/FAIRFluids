"""In-memory multi-document store — the offline sibling of ``fairfluids_neo4j.query``.

Load a folder of FAIRFluids JSON documents and query them without Neo4j::

    from fairfluids.store import DocumentStore

    store = DocumentStore.from_folder("examples")
    df = store.filter(compounds=["water"]).property_table(
        "density", against="temperature"
    )

``find_systems`` / ``property_table`` / ``sources`` keep the same names as
:class:`fairfluids_neo4j.query.GraphQuery` so callers can switch between the
offline store and the graph without relearning the API.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence, Union

import pandas as pd

from fairfluids.core.version import check_document_version
from fairfluids.viz.dataframe import (
    DocLike,
    convert_units,
    load,
    match_column,
    to_dataframe,
)
from fairfluids.viz.units import canonicalize_units, compatible, convert

PathLike = Union[str, Path]


def _as_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "value") and not isinstance(value, (str, bytes)):
        value = value.value
    text = str(value)
    return text or None


def _compound_aliases(compound: dict) -> set[str]:
    aliases = {
        _as_str(compound.get("compoundID")),
        _as_str(compound.get("commonName")),
        _as_str(compound.get("iupacName")),
        _as_str(compound.get("casNumber")),
    }
    key = _as_str(compound.get("standardInChIKey"))
    if key:
        aliases.add(key.upper())
    return {a.lower() for a in aliases if a}


def _compound_matches(compound: dict, name: str) -> bool:
    return name.strip().lower() in _compound_aliases(compound)


def _system_compound_ids(system: dict) -> list[str]:
    return [
        c.get("compoundID")
        for c in system.get("component", [])
        if c.get("compoundID")
    ]


def _index_compounds(doc: dict) -> dict[str, dict]:
    return {
        c["compoundID"]: c
        for c in doc.get("compound", [])
        if c.get("compoundID")
    }


def _system_has_compounds(
    system: dict,
    compounds: dict[str, dict],
    names: Sequence[str],
    *,
    require_all: bool,
) -> bool:
    members = [
        compounds[cid]
        for cid in _system_compound_ids(system)
        if cid in compounds
    ]
    hits = [
        any(_compound_matches(member, name) for member in members)
        for name in names
    ]
    return all(hits) if require_all else any(hits)


def _output_quantities(doc: dict, state_space_id: Any) -> set[str]:
    for ss in doc.get("stateSpace", []):
        if ss.get("stateSpaceID") == state_space_id:
            return {
                _as_str(d.get("quantity"))
                for d in ss.get("outputDimension", [])
                if d.get("quantity")
            }
    return set()


def _dims_of(doc: dict, state_space_id: Any) -> dict[str, dict]:
    for ss in doc.get("stateSpace", []):
        if ss.get("stateSpaceID") == state_space_id:
            return {
                d["dimensionID"]: d
                for d in ss.get("inputDimension", []) + ss.get("outputDimension", [])
                if d.get("dimensionID")
            }
    return {}


def _to_kelvin(value: Any, ucum: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not ucum or ucum == "K":
        return number
    if compatible(ucum, "K"):
        return float(convert(number, ucum, "K"))
    return number


def _series_temperature_k(series: dict, dims: dict[str, dict]) -> Optional[float]:
    for cond in series.get("condition", []):
        if cond.get("composition"):
            continue
        dim = dims.get(cond.get("dimensionID"))
        quantity = _as_str((dim or {}).get("quantity") or cond.get("quantity"))
        if quantity != "temperature":
            continue
        unit = (cond.get("unit") or {}).get("ucumCode")
        if unit is None and dim:
            unit = (dim.get("unit") or {}).get("ucumCode")
        return _to_kelvin(cond.get("value"), unit)
    return None


def _point_temperature_k(dp: dict, dims: dict[str, dict]) -> Optional[float]:
    for dv in dp.get("inputValue", []):
        dim = dims.get(dv.get("dimensionID"))
        if dim and _as_str(dim.get("quantity")) == "temperature":
            unit = (dim.get("unit") or {}).get("ucumCode")
            return _to_kelvin(dv.get("value"), unit)
    return None


def _filter_document(
    doc: dict,
    *,
    compounds: Optional[Sequence[str]],
    property: Optional[str],
    T_range: Optional[tuple[float, float]],
    require_all: bool,
) -> Optional[dict]:
    """Return a (possibly trimmed) copy of *doc*, or None if nothing matches."""
    out = copy.deepcopy(doc)
    compound_idx = _index_compounds(out)
    systems = {s["systemID"]: s for s in out.get("system", []) if s.get("systemID")}

    kept_datasets = []
    for ds in out.get("dataset", []):
        system = systems.get(ds.get("systemID"))
        if compounds and system is not None:
            if not _system_has_compounds(
                system, compound_idx, compounds, require_all=require_all
            ):
                continue
        elif compounds and system is None:
            continue
        if property:
            wanted = property.strip().lower()
            if wanted not in {
                (q or "").lower() for q in _output_quantities(out, ds.get("stateSpaceID"))
            }:
                continue
        if T_range is None:
            kept_datasets.append(ds)
            continue
        dims = _dims_of(out, ds.get("stateSpaceID"))
        lo, hi = T_range
        kept_series = []
        for series in ds.get("series", []):
            series_t = _series_temperature_k(series, dims)
            if series_t is not None:
                if lo <= series_t <= hi:
                    kept_series.append(series)
                continue
            kept_points = []
            for dp in series.get("datapoint", []):
                t = _point_temperature_k(dp, dims)
                if t is None or lo <= t <= hi:
                    kept_points.append(dp)
            if kept_points:
                series = dict(series)
                series["datapoint"] = kept_points
                kept_series.append(series)
        if kept_series:
            ds = dict(ds)
            ds["series"] = kept_series
            kept_datasets.append(ds)

    if not kept_datasets:
        return None
    out["dataset"] = kept_datasets
    return out


def _count_points(doc: dict, system_id: Optional[str] = None) -> int:
    n = 0
    for ds in doc.get("dataset", []):
        if system_id is not None and ds.get("systemID") != system_id:
            continue
        for series in ds.get("series", []):
            n += len(series.get("datapoint", []))
    return n


class DocumentStore:
    """A folder (or list) of FAIRFluids documents, queryable as DataFrames."""

    def __init__(
        self,
        documents: Sequence[DocLike] = (),
        *,
        _loaded: Optional[list[dict]] = None,
    ):
        if _loaded is not None:
            self._docs = _loaded
        else:
            self._docs = [load(doc) for doc in documents]

    @classmethod
    def from_folder(cls, path: PathLike, pattern: str = "*.json") -> "DocumentStore":
        """Load every JSON document in *path* matching *pattern* (sorted)."""
        folder = Path(path)
        paths = sorted(p for p in folder.glob(pattern) if p.is_file())
        docs = []
        for p in paths:
            doc = json.loads(p.read_text(encoding="utf-8"))
            check_document_version(doc, source=str(p))
            docs.append(doc)
        return cls(_loaded=docs)

    @classmethod
    def from_paths(cls, paths: Iterable[PathLike]) -> "DocumentStore":
        return cls(list(paths))

    def extend(self, documents: Sequence[DocLike]) -> "DocumentStore":
        """Return a new store with *documents* appended."""
        extra = [load(doc) for doc in documents]
        return DocumentStore(_loaded=[*self._docs, *extra])

    def __len__(self) -> int:
        return len(self._docs)

    def __iter__(self):
        return iter(self._docs)

    # -- views -------------------------------------------------------------

    def filter(
        self,
        compounds: Optional[Sequence[str]] = None,
        property: Optional[str] = None,
        T_range: Optional[tuple[float, float]] = None,
        *,
        require_all: bool = True,
    ) -> "DocumentStore":
        """Return a sub-store restricted by compounds, output property, and/or T.

        ``T_range`` is inclusive and interpreted in kelvin. Chainable.
        """
        kept = []
        for doc in self._docs:
            filtered = _filter_document(
                doc,
                compounds=compounds,
                property=property,
                T_range=T_range,
                require_all=require_all,
            )
            if filtered is not None:
                kept.append(filtered)
        return DocumentStore(_loaded=kept)

    def dataframe(
        self,
        *,
        canonicalize: bool = True,
        **to_dataframe_kwargs: Any,
    ) -> pd.DataFrame:
        """Concatenate every document's tidy table.

        Units are canonicalised across documents via
        :func:`fairfluids.viz.units.canonicalize_units` unless
        ``canonicalize=False``. Extra kwargs go to :func:`viz.to_dataframe`.
        """
        frames = []
        for doc in self._docs:
            frame = to_dataframe(doc, **to_dataframe_kwargs)
            if not frame.empty:
                frames.append(frame)
        if not frames:
            return pd.DataFrame()
        out = pd.concat(frames, ignore_index=True)
        if canonicalize and to_dataframe_kwargs.get("format", "wide") == "wide":
            out = canonicalize_units(out)
        return out

    def systems(
        self,
        compounds: Optional[Sequence[str]] = None,
        *,
        require_all: bool = True,
    ) -> pd.DataFrame:
        """Overview of systems, optionally restricted to those covering *compounds*."""
        rows: list[dict[str, Any]] = []
        for doc in self._docs:
            compound_idx = _index_compounds(doc)
            for system in doc.get("system", []):
                if compounds and not _system_has_compounds(
                    system, compound_idx, compounds, require_all=require_all
                ):
                    continue
                names = [
                    (compound_idx.get(cid) or {}).get("commonName") or cid
                    for cid in _system_compound_ids(system)
                ]
                rows.append({
                    "systemKey": system.get("systemID"),
                    "name": system.get("name"),
                    "compounds": names,
                    "nPoints": _count_points(doc, system.get("systemID")),
                    "documentID": doc.get("documentID"),
                })
        return pd.DataFrame(rows)

    def find_systems(
        self,
        compounds: Sequence[str],
        *,
        require_all: bool = True,
    ) -> pd.DataFrame:
        """Systems whose membership covers *compounds* (names, InChIKeys or CAS)."""
        if not compounds:
            raise ValueError("compounds must not be empty")
        return self.systems(compounds, require_all=require_all)

    def properties(self) -> pd.DataFrame:
        """Overview of measured output quantities across the store."""
        rows: list[dict[str, Any]] = []
        for doc in self._docs:
            spaces = {
                ss.get("stateSpaceID"): ss for ss in doc.get("stateSpace", [])
            }
            for ds in doc.get("dataset", []):
                ss = spaces.get(ds.get("stateSpaceID")) or {}
                n_points = sum(len(s.get("datapoint", [])) for s in ds.get("series", []))
                for dim in ss.get("outputDimension", []):
                    quantity = _as_str(dim.get("quantity"))
                    if not quantity:
                        continue
                    unit = (dim.get("unit") or {}).get("ucumCode")
                    rows.append({
                        "quantity": quantity,
                        "unit": None if unit in (None, "", "1") else unit,
                        "appliesTo": dim.get("appliesTo"),
                        "nPoints": n_points,
                        "datasetID": ds.get("datasetID"),
                        "systemID": ds.get("systemID"),
                        "documentID": doc.get("documentID"),
                    })
        if not rows:
            return pd.DataFrame()
        frame = pd.DataFrame(rows)
        return (
            frame.groupby(["quantity", "unit", "appliesTo"], dropna=False, as_index=False)
            .agg(
                nPoints=("nPoints", "sum"),
                nDocuments=("documentID", "nunique"),
                nDatasets=("datasetID", "nunique"),
            )
            .sort_values(["quantity", "appliesTo"], ignore_index=True)
        )

    def property_table(
        self,
        property: str,
        *,
        system: Optional[str] = None,
        against: str = "temperature",
        units: Optional[dict[str, str]] = None,
    ) -> pd.DataFrame:
        """Tidy table of one property against one state axis, with provenance.

        Column labels follow :func:`viz.to_dataframe` so existing plotting works
        on the result. ``system`` matches ``systemID`` or ``system`` name.
        """
        scoped = self.filter(property=property) if property else self
        frame = scoped.dataframe(canonicalize=units is None)
        if frame.empty:
            return frame
        if system:
            name_col = frame["systemID"]
            extra = frame["system"] if "system" in frame.columns else None
            mask = name_col.eq(system)
            if extra is not None:
                mask = mask | extra.eq(system)
            frame = frame.loc[mask]
        ycol = match_column(frame, property)
        xcol = match_column(frame, against)
        if ycol is None or xcol is None:
            return pd.DataFrame()
        keep = [c for c in (xcol, ycol) if c in frame.columns]
        for col in (
            "documentID",
            "doi",
            "reviewStatus",
            "datasetID",
            "seriesID",
            "systemID",
            "datapointID",
            "method",
            "phase",
            "derived",
        ):
            if col in frame.columns:
                keep.append(col)
        out = frame.loc[:, keep].dropna(subset=[ycol])
        if units:
            out = convert_units(out, units)
        return out.reset_index(drop=True)

    def sources(self, system: Optional[str] = None) -> pd.DataFrame:
        """Citations covering a system (or the whole store)."""
        rows: list[dict[str, Any]] = []
        for doc in self._docs:
            citation = doc.get("citation") or {}
            curation = doc.get("curation") or {}
            for sys in doc.get("system", []):
                if system and system not in {
                    sys.get("systemID"),
                    sys.get("name"),
                }:
                    continue
                rows.append({
                    "documentID": doc.get("documentID"),
                    "doi": citation.get("doi"),
                    "title": citation.get("title"),
                    "publicationYear": citation.get("publicationYear"),
                    "reviewStatus": _as_str(curation.get("reviewStatus")),
                    "systemKey": sys.get("systemID"),
                    "system": sys.get("name"),
                    "nPoints": _count_points(doc, sys.get("systemID")),
                })
        return pd.DataFrame(rows)


__all__ = ["DocumentStore"]
