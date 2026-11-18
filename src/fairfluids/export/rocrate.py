"""Export a FAIRFluids document to an ELN RO-Crate (``.eln``) for eLabFTW.

Phase-0 exporter. Produces a two-layer package:

* **Presentation layer** — one ``Dataset`` node per FAIRFluids ``DataSet`` (or a
  single node for the whole document), carrying a human HTML summary, tags and
  flat ``variableMeasured`` (schema.org ``PropertyValue``) fields that eLabFTW
  turns into native, searchable extra-fields.
* **Payload layer** — the complete FAIRFluids JSON-LD attached as
  ``fairfluids.json`` via ``hasPart``, so nothing is lost for FAIR consumers or a
  future round-trip importer.

The ``.eln`` is a ZIP with a single root folder containing
``ro-crate-metadata.json`` (RO-Crate 1.1), per the ELN File Format spec.

Usage:
    python -m fairfluids.export.rocrate ff2.json -o urea_water.eln --grain dataset \
        --source 10.1021_je049971a.xml

The input is a serialised FAIRFluids document (already JSON-LD, as emitted by
``core.lib.FAIRFluidsDocument``). We operate on the plain dict so the exporter
has no hard dependency on the generated model.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

try:  # reuse the project's QUDT crosswalk when importable
    from fairfluids.semantics.qudt import quantity_iri
except Exception:  # pragma: no cover - keep the exporter standalone
    def quantity_iri(_q: str, *, expanded: bool = False) -> Optional[str]:  # type: ignore
        return None


# Filename of the complete source document attached at the crate root. Shared
# with the reverse importer (export.roundtrip) which prefers it when present.
ROOT_DOCUMENT_NAME = "fairfluids.document.json"


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _slug(text: str, fallback: str = "item") -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", (text or "").strip()).strip("_")
    return s or fallback


def _sha256_and_size(data: bytes) -> tuple[str, str]:
    return hashlib.sha256(data).hexdigest(), str(len(data))


def _pretty(quantity: Optional[str]) -> str:
    return (quantity or "").replace("_", " ") if quantity else ""


# ---------------------------------------------------------------------------
# document indexing
# ---------------------------------------------------------------------------

class _DocIndex:
    """Resolve the document's define-once entities by their local IDs."""

    def __init__(self, doc: dict):
        self.doc = doc
        self.compounds = {c.get("compoundID"): c for c in doc.get("compound", [])}
        self.systems = {s.get("systemID"): s for s in doc.get("system", [])}
        self.state_spaces = {s.get("stateSpaceID"): s for s in doc.get("stateSpace", [])}
        self.methods = {m.get("methodID"): m for m in doc.get("method", [])}
        self.derivations = {d.get("derivationID"): d for d in doc.get("derivation", []) or []}


def _referenced_ids(node: Any, key: str) -> set[str]:
    """Every value of *key* anywhere below *node* (dicts and lists, any depth)."""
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


def _author_name(a: dict) -> str:
    return " ".join(p for p in (a.get("givenName"), a.get("familyName")) if p).strip()


# ---------------------------------------------------------------------------
# per-DataSet extraction
# ---------------------------------------------------------------------------

def _ranges(dataset: dict) -> dict[str, dict[str, float]]:
    """min/max per input & output dimensionID across all datapoints.

    Series-level ``Condition`` values (constants such as pressure held fixed for
    a whole series) are folded in under their ``dimensionID`` so they surface
    alongside the per-datapoint input dimensions.
    """
    acc: dict[str, list[float]] = {}
    for series in dataset.get("series", []):
        for cond in series.get("condition", []):
            v = cond.get("value")
            did = cond.get("dimensionID")
            if v is not None and did is not None:
                acc.setdefault(did, []).append(v)
        for dp in series.get("datapoint", []):
            for iv in dp.get("inputValue", []):
                v = iv.get("value")
                if v is not None:
                    acc.setdefault(iv["dimensionID"], []).append(v)
            for ov in dp.get("outputValue", []):
                v = ov.get("value")
                if v is not None:
                    acc.setdefault("out:" + ov.get("dimensionID", "?"), []).append(v)
    return {k: {"min": min(v), "max": max(v)} for k, v in acc.items() if v}


def _n_points(dataset: dict) -> int:
    return sum(len(s.get("datapoint", [])) for s in dataset.get("series", []))


# eLabFTW extra-field groups (native "Extra fields" UI sections)
_GROUPS = [
    {"id": 1, "name": "Measurement"},
    {"id": 2, "name": "System"},
    {"id": 3, "name": "Conditions"},
    {"id": 4, "name": "Provenance"},
    {"id": 5, "name": "Identity"},  # used by compound Resource entries
]


def _field_specs(doc: dict, idx: _DocIndex, dataset: dict) -> list[dict]:
    """Ordered eLabFTW extra-field specs for one DataSet.

    Each spec is a dict with keys: name, type, value, group_id, and optionally
    unit/units/description. ``type`` is an eLabFTW field type (text, number,
    url). These drive the native, searchable "Extra fields" section; numeric
    fields with units become filterable in the UI.
    """
    fields: list[dict] = []

    def add(name: str, ftype: str, value: Any, group: int, **kw: Any) -> None:
        fields.append({"name": name, "type": ftype, "value": "" if value is None else str(value),
                       "group_id": group, **kw})

    ss = idx.state_spaces.get(dataset.get("stateSpaceID"), {})
    ranges = _ranges(dataset)

    # --- Measurement (group 1): the measured output property/properties ---
    for od in ss.get("outputDimension", []):
        q = od.get("quantity")
        ucum = (od.get("unit") or {}).get("ucumCode")
        iri = quantity_iri(q, expanded=True) if q else None
        desc = f"QUDT: {iri}" if iri else "measured property"
        add("Measured property", "text", _pretty(q), 1, description=desc)
        if ucum:
            add("Property unit", "text", ucum, 1, description="unit of the measured property")

    # --- System (group 2) ---
    system = idx.systems.get(dataset.get("systemID"), {})
    if system.get("name"):
        add("Chemical system", "text", system["name"], 2)
    keys = []
    for comp in system.get("component", []):
        cpd = idx.compounds.get(comp.get("compoundID"), {})
        k = cpd.get("standardInChIKey")
        nm = cpd.get("commonName") or comp.get("compoundID")
        if k:
            keys.append(f"{k} ({nm})")
    if keys:
        add("Components (InChIKey)", "text", "; ".join(keys), 2)

    # --- Conditions (group 3): input-dimension ranges as numeric fields ---
    for din in ss.get("inputDimension", []):
        r = ranges.get(din.get("dimensionID"))
        if not r:
            continue
        label = _pretty(din.get("quantity")) or din.get("dimensionID")
        if din.get("appliesTo"):
            label += f" ({din['appliesTo']})"
        ucum = (din.get("unit") or {}).get("ucumCode")
        unit_kw = {"unit": ucum, "units": [ucum]} if ucum else {}
        if r["min"] == r["max"]:
            add(label, "number", r["min"], 3, **unit_kw)
        else:
            add(f"{label} (min)", "number", r["min"], 3, **unit_kw)
            add(f"{label} (max)", "number", r["max"], 3, **unit_kw)
    add("Number of data points", "number", _n_points(dataset), 3)

    # --- Provenance (group 4) ---
    method = idx.methods.get(dataset.get("methodID"), {})
    if method.get("type"):
        add("Method type", "text", method["type"], 4)
    cit = dataset.get("citation") or doc.get("citation") or {}
    if cit.get("doi"):
        add("Source DOI", "url", f"https://doi.org/{cit['doi']}", 4, description=cit["doi"])
    cur = dataset.get("curation") or doc.get("curation") or {}
    if cur.get("reviewStatus"):
        add("Review status", "text", cur["reviewStatus"], 4)
    if cur.get("extractionMethod"):
        add("Extraction method", "text", cur["extractionMethod"], 4)

    return fields


def _elabftw_metadata(fields: list[dict]) -> str:
    """Serialise field specs into eLabFTW's native metadata JSON string.

    This is the ``value`` of the ``elabftw_metadata`` PropertyValue that
    eLabFTW parses on import into native, searchable extra-fields.
    """
    extra: dict[str, Any] = {}
    used_groups = {f["group_id"] for f in fields}
    for f in fields:
        entry: dict[str, Any] = {
            "type": f["type"],
            "value": f["value"],
            "group_id": f["group_id"],
        }
        if f.get("unit") is not None:
            entry["unit"] = f["unit"]
            entry["units"] = f.get("units", [f["unit"]])
        if f.get("description"):
            entry["description"] = f["description"]
        extra[f["name"]] = entry
    meta = {
        "elabftw": {
            "display_main_text": True,
            "extra_fields_groups": [g for g in _GROUPS if g["id"] in used_groups],
        },
        "extra_fields": extra,
    }
    return json.dumps(meta, ensure_ascii=False)


def _html_summary(doc: dict, idx: _DocIndex, dataset: dict) -> str:
    ss = idx.state_spaces.get(dataset.get("stateSpaceID"), {})
    system = idx.systems.get(dataset.get("systemID"), {})
    ranges = _ranges(dataset)
    props = ", ".join(
        _pretty(od.get("quantity")) + (
            f" ({(od.get('unit') or {}).get('ucumCode')})"
            if (od.get("unit") or {}).get("ucumCode") else ""
        )
        for od in ss.get("outputDimension", [])
    ) or "—"

    inputs = []
    for din in ss.get("inputDimension", []):
        r = ranges.get(din.get("dimensionID"))
        label = _pretty(din.get("quantity"))
        ucum = (din.get("unit") or {}).get("ucumCode") or ""
        if r and r["min"] != r["max"]:
            inputs.append(f"{label} ({r['min']}–{r['max']} {ucum})".strip())
        elif r:
            inputs.append(f"{label} ({r['min']} {ucum})".strip())
        else:
            inputs.append(label)

    cit = dataset.get("citation") or doc.get("citation") or {}
    cur = dataset.get("curation") or doc.get("curation") or {}
    authors = ", ".join(_author_name(a) for a in cit.get("author", []))
    doi = cit.get("doi")
    src = ""
    if cit.get("title") or doi:
        src = f"<br><b>Source:</b> {authors} — <i>{cit.get('title', '')}</i>"
        if doi:
            src += f' <a href="https://doi.org/{doi}">{doi}</a>'

    return (
        f"<h1>{dataset.get('name', 'FAIRFluids dataset')}</h1>"
        f"<p><b>System:</b> {system.get('name', '—')}<br>"
        f"<b>Measured property:</b> {props}<br>"
        f"<b>Independent variables:</b> {'; '.join(inputs)}<br>"
        f"<b>Data points:</b> {_n_points(dataset)} "
        f"({len(dataset.get('series', []))} series)"
        f"{src}<br>"
        f"<b>Review status:</b> {cur.get('reviewStatus', 'unreviewed')} "
        f"({cur.get('extractionMethod', 'n/a')})</p>"
        f"<p>Full machine-readable FAIRFluids JSON-LD is attached as "
        f"<code>fairfluids.json</code>.</p>"
    )


def _sub_document(doc: dict, idx: _DocIndex, dataset: dict) -> dict:
    """A self-contained FAIRFluids document holding just this DataSet and the
    define-once entities it references (lossless payload for one entry)."""
    system = idx.systems.get(dataset.get("systemID"))
    compound_ids = {c.get("compoundID") for c in (system or {}).get("component", [])}
    state_space = idx.state_spaces.get(dataset.get("stateSpaceID"))
    # v3.3 hoists Derivations to the document; Dimensions, DataPoints and
    # values point at them by ID, so the payload must carry the ones it uses.
    derivation_ids = _referenced_ids([dataset, state_space], "derivationID")
    sub = {
        "documentID": doc.get("documentID"),
        "version": doc.get("version"),
        "citation": dataset.get("citation") or doc.get("citation"),
        "curation": dataset.get("curation") or doc.get("curation"),
        "compound": [idx.compounds[c] for c in compound_ids if c in idx.compounds],
        "system": [system] if system else [],
        "stateSpace": [state_space] if state_space else [],
        "method": [m for m in [idx.methods.get(dataset.get("methodID"))] if m],
        "derivation": [d for i, d in idx.derivations.items() if i in derivation_ids],
        "dataset": [dataset],
    }
    if doc.get("externalReference"):
        sub["externalReference"] = doc["externalReference"]
    return sub


# ---------------------------------------------------------------------------
# crate assembly
# ---------------------------------------------------------------------------

def _person_nodes(cit: dict) -> tuple[list[dict], list[dict]]:
    """Return (author-refs, person-nodes) with stable local @ids."""
    refs, nodes, seen = [], [], set()
    for a in cit.get("author", []):
        name = _author_name(a)
        pid = "#person-" + _slug(name.lower(), "anon")
        refs.append({"@id": pid})
        if pid not in seen:
            seen.add(pid)
            node = {"@id": pid, "@type": "Person"}
            if a.get("givenName"):
                node["givenName"] = a["givenName"]
            if a.get("familyName"):
                node["familyName"] = a["familyName"]
            if a.get("orcid"):
                node["identifier"] = a["orcid"]
            nodes.append(node)
    return refs, nodes


def _variable_measured(fields: list[dict]) -> list[dict]:
    """Build the ``variableMeasured`` list of inline PropertyValue objects.

    The eLabFTW ELN importer (``src/Import/Eln.php``) reads native extra-fields
    from a PropertyValue whose ``propertyID`` is ``elabftw_metadata``. When the
    root ``./`` node declares no ``version`` (internal ELN version defaults to
    -1, i.e. < 103), the importer expects these as *inline* objects and reads
    ``$propval['value']`` directly — so we emit them inline rather than as
    ``pv://`` references (which only the >= 103 branch resolves). Inline is
    understood by both old and current eLabFTW. The ``elabftw_metadata`` entry
    is first; the remaining typed entries mirror each field for FAIR interop.
    """
    pvs: list[dict] = [{
        "@type": "PropertyValue",
        "propertyID": "elabftw_metadata",
        "description": "eLabFTW metadata JSON as string",
        "value": _elabftw_metadata(fields),
    }]
    for f in fields:
        node: dict[str, Any] = {
            "@type": "PropertyValue",
            "propertyID": f["name"],
            "valueReference": f["type"],
            "value": f["value"],
        }
        if f.get("unit"):
            node["unitText"] = f["unit"]
        if f.get("description"):
            node["description"] = f["description"]
        pvs.append(node)
    return pvs


# ---------------------------------------------------------------------------
# Phase 3: compound resources, plots, provenance
# ---------------------------------------------------------------------------

def _compound_id(compound_id: str) -> str:
    """Crate @id folder for a compound resource entry."""
    return f"./compound-{_slug(compound_id)}/"


def _compound_entry(compound: dict, *, category_id: str, now: str) -> dict:
    """A Dataset node representing one Compound as an eLabFTW Resource item."""
    cid = compound.get("compoundID", "compound")
    name = compound.get("commonName") or compound.get("iupacName") or cid
    rows = [
        ("Common name", compound.get("commonName")),
        ("IUPAC name", compound.get("iupacName")),
        ("Molecular formula", compound.get("molecularFormula")),
        ("InChIKey", compound.get("standardInChIKey")),
        ("InChI", compound.get("standardInChI")),
        ("SMILES", compound.get("smiles")),
        ("CAS number", compound.get("casNumber")),
        ("PubChem CID", compound.get("pubChemID")),
    ]
    html = f"<h1>{name}</h1><ul>" + "".join(
        f"<li><b>{label}:</b> {val}</li>" for label, val in rows if val
    ) + "</ul>"

    fields: list[dict] = []
    for label, key, ftype in (
        ("InChIKey", "standardInChIKey", "text"),
        ("InChI", "standardInChI", "text"),
        ("SMILES", "smiles", "text"),
        ("Molecular formula", "molecularFormula", "text"),
        ("CAS number", "casNumber", "text"),
        ("Molecular weight", "molecularWeight", "number"),
    ):
        val = compound.get(key)
        if val is not None:
            fields.append({"name": label, "type": ftype, "value": str(val), "group_id": 5})
    if compound.get("pubChemID"):
        fields.append({"name": "PubChem CID", "type": "url", "group_id": 5,
                       "value": f"https://pubchem.ncbi.nlm.nih.gov/compound/{compound['pubChemID']}"})

    node = {
        "@id": _compound_id(cid),
        "@type": "Dataset",
        "name": name,
        "genre": "item",
        "dateCreated": now,
        "text": html,
        "variableMeasured": _variable_measured(fields),
    }
    if category_id:
        node["about"] = {"@id": category_id}
    key = compound.get("standardInChIKey")
    if key:
        node["keywords"] = ", ".join(k for k in (name, key) if k)
    return node


def _plot_png(sub_doc: dict, state_space: dict) -> Optional[bytes]:
    """Render property-vs-temperature (or first input) as a PNG. None on failure."""
    outs = state_space.get("outputDimension", [])
    ins = state_space.get("inputDimension", [])
    if not outs or not ins:
        return None
    y = outs[0].get("quantity")
    x = next((d.get("quantity") for d in ins if d.get("quantity") == "temperature"), None) \
        or ins[0].get("quantity")
    if not y or not x:
        return None
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        from fairfluids import viz
        ax = viz.plot_property(sub_doc, y=y, x=x)
        buf = io.BytesIO()
        ax.figure.savefig(buf, format="png", dpi=110, bbox_inches="tight")
        plt.close(ax.figure)
        return buf.getvalue()
    except Exception:  # plotting is best-effort enrichment, never fatal
        return None


def _prov_action(entry_folder: str, cit: dict, cur: dict) -> tuple[dict, list[dict]]:
    """A prov:Activity / schema.org CreateAction describing how the entry came to
    exist, plus any agent/instrument nodes it references. Inert for eLabFTW
    (unknown attribute → ignored), meaningful for FAIR consumers."""
    aid = f"#action-{_slug(entry_folder.strip('./'))}"
    extra: list[dict] = []
    action: dict[str, Any] = {
        "@id": aid,
        "@type": ["CreateAction", "prov:Activity"],
        "name": (cur.get("extractionMethod") or "curation").replace("_", " "),
        "result": {"@id": entry_folder},
    }
    if cur.get("date"):
        action["endTime"] = cur["date"]
    if cur.get("tool"):
        iid = f"#tool-{_slug(cur['tool'])}"
        tool = {"@id": iid, "@type": "SoftwareApplication", "name": cur["tool"]}
        if cur.get("toolVersion"):
            tool["softwareVersion"] = cur["toolVersion"]
        extra.append(tool)
        action["instrument"] = {"@id": iid}
    if cur.get("curator"):
        pid = "#curator-" + _slug(cur["curator"].lower(), "curator")
        person = {"@id": pid, "@type": "Person", "name": cur["curator"]}
        if cur.get("curatorOrcid"):
            person["identifier"] = cur["curatorOrcid"]
        extra.append(person)
        action["agent"] = {"@id": pid}
    if cit.get("doi"):
        action["object"] = {"@id": f"https://doi.org/{cit['doi']}"}
    return action, extra


def build_crate(
    doc: dict,
    *,
    grain: str = "dataset",
    source_files: Optional[list[Path]] = None,
    category: str = "FAIRFluids",
    genre: str = "experiment",
    link_compounds: bool = False,
    plots: bool = True,
    prov: bool = True,
) -> tuple[dict, dict[str, bytes]]:
    """Return (ro-crate-metadata dict, {arcname -> bytes}) for the payload files.

    Arcnames are relative to the crate root (no root-folder prefix yet).
    ``category`` becomes the eLabFTW experiment category / resource type (via an
    ``about`` link); ``genre`` is eLabFTW's entity kind ("experiment"|"item").
    """
    idx = _DocIndex(doc)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    files: dict[str, bytes] = {}
    graph: list[dict] = []
    root_parts: list[dict] = []
    person_nodes: dict[str, dict] = {}
    category_id = f"#category-{category}" if category else None
    compound_category_id = "#category-Compound" if link_compounds else None
    used_compound_ids: list[str] = []  # compounds to emit as Resource items, in order
    prov_nodes: list[dict] = []

    datasets = doc.get("dataset", [])
    if grain == "document":
        # one entry for everything; wrap the whole doc as a single pseudo-dataset
        entries = [("document", doc, doc, None)]
    else:
        entries = [
            (_slug(ds.get("datasetID") or f"dataset_{i+1}"), ds, _sub_document(doc, idx, ds), ds)
            for i, ds in enumerate(datasets)
        ]

    for entry_id, _summary_src, payload_doc, ds in entries:
        folder = f"./{entry_id}/"
        cit = (ds or {}).get("citation") or doc.get("citation") or {}
        cur = (ds or {}).get("curation") or doc.get("curation") or {}

        refs, nodes = _person_nodes(cit)
        for n in nodes:
            person_nodes.setdefault(n["@id"], n)

        # payload file
        payload_bytes = json.dumps(payload_doc, indent=2, ensure_ascii=False).encode("utf-8")
        payload_arc = f"{entry_id}/fairfluids.json"
        files[payload_arc] = payload_bytes
        sha, size = _sha256_and_size(payload_bytes)
        payload_file_id = f"./{payload_arc}"

        has_part = [{"@id": payload_file_id}]
        graph.append({
            "@id": payload_file_id,
            "@type": "File",
            "name": "fairfluids.json",
            "description": "Complete FAIRFluids document as JSON-LD (lossless payload).",
            "encodingFormat": "application/ld+json",
            "contentSize": size,
            "sha256": sha,
        })

        # optional external source files, attached to every entry
        for sf in source_files or []:
            data = sf.read_bytes()
            arc = f"{entry_id}/{sf.name}"
            files[arc] = data
            s_sha, s_size = _sha256_and_size(data)
            fid = f"./{arc}"
            has_part.append({"@id": fid})
            graph.append({
                "@id": fid,
                "@type": "File",
                "name": sf.name,
                "description": "Original source record.",
                "contentSize": s_size,
                "sha256": s_sha,
            })

        # Phase 3: property-vs-T plot attached as a PNG (best-effort).
        if plots:
            ss = idx.state_spaces.get((ds or {}).get("stateSpaceID"), {}) if ds else {}
            png = _plot_png(payload_doc, ss) if ss else None
            if png:
                arc = f"{entry_id}/plot.png"
                files[arc] = png
                p_sha, p_size = _sha256_and_size(png)
                fid = f"./{arc}"
                has_part.append({"@id": fid})
                graph.append({
                    "@id": fid,
                    "@type": ["File", "ImageObject"],
                    "name": "plot.png",
                    "description": "Property vs. temperature (auto-generated).",
                    "encodingFormat": "image/png",
                    "contentSize": p_size,
                    "sha256": p_sha,
                })

        mentions: list[dict] = []
        if ds is not None:
            name = ds.get("name") or f"FAIRFluids dataset {entry_id}"
            html = _html_summary(doc, idx, ds)
            pv_refs = _variable_measured(_field_specs(doc, idx, ds))
            system = idx.systems.get(ds.get("systemID"), {})
            kw = [system.get("name")] + [
                idx.compounds.get(c.get("compoundID"), {}).get("commonName")
                for c in system.get("component", [])
            ]
            # Phase 3: link each component compound as a mentioned Resource item.
            if link_compounds:
                for comp in system.get("component", []):
                    cid = comp.get("compoundID")
                    if cid and cid in idx.compounds:
                        if cid not in used_compound_ids:
                            used_compound_ids.append(cid)
                        mentions.append({"@id": _compound_id(cid)})
        else:  # document grain
            name = f"FAIRFluids document {doc.get('documentID', '')}".strip()
            html = f"<h1>{name}</h1><p>{len(datasets)} datasets. See attached " \
                   f"<code>fairfluids.json</code>.</p>"
            pv_refs = []
            kw = []

        entry_node = {
            "@id": folder,
            "@type": "Dataset",
            "name": name,
            "genre": genre,
            "dateCreated": cur.get("date") or now,
            "text": html,
            "hasPart": has_part,
        }
        if category_id:
            entry_node["about"] = {"@id": category_id}
        if refs:
            entry_node["author"] = refs if len(refs) > 1 else refs[0]
        kw = [k for k in kw if k]
        if kw:
            entry_node["keywords"] = ", ".join(dict.fromkeys(kw))
        if pv_refs:
            entry_node["variableMeasured"] = pv_refs
        if mentions:
            entry_node["mentions"] = mentions

        # Phase 3: provenance activity (inert for eLabFTW, meaningful for FAIR).
        if prov:
            action, extra = _prov_action(folder, cit, cur)
            entry_node["prov:wasGeneratedBy"] = {"@id": action["@id"]}
            prov_nodes.append(action)
            prov_nodes.extend(extra)

        graph.append(entry_node)
        root_parts.append({"@id": folder})
        root_parts.extend(has_part)

    # Complete source document attached once at crate root. This is the
    # authoritative payload the reverse importer (export.roundtrip) prefers,
    # guaranteeing a lossless round-trip even for entities not reachable from
    # any single dataset (orphan compounds/methods, document-level references).
    full_bytes = json.dumps(doc, indent=2, ensure_ascii=False).encode("utf-8")
    files[ROOT_DOCUMENT_NAME] = full_bytes
    full_sha, full_size = _sha256_and_size(full_bytes)
    full_id = f"./{ROOT_DOCUMENT_NAME}"
    graph.append({
        "@id": full_id,
        "@type": "File",
        "name": ROOT_DOCUMENT_NAME,
        "description": "Complete source FAIRFluids document as JSON-LD "
                       "(authoritative round-trip payload).",
        "encodingFormat": "application/ld+json",
        "contentSize": full_size,
        "sha256": full_sha,
    })
    root_parts.append({"@id": full_id})

    # Phase 3: emit compound Resource entries (referenced via mentions) + their
    # category. Placed after datasets so link targets exist in root hasPart.
    if link_compounds and used_compound_ids:
        for cid in used_compound_ids:
            node = _compound_entry(idx.compounds[cid],
                                   category_id=compound_category_id, now=now)
            graph.append(node)
            root_parts.append({"@id": node["@id"]})
        graph.append({
            "@id": compound_category_id,
            "@type": "Thing",
            "name": "Compound",
            "color": "6F42C1",
        })

    graph.extend(prov_nodes)

    if category_id:
        graph.append({
            "@id": category_id,
            "@type": "Thing",
            "name": category,
            "color": "29A6A3",
        })

    metadata_descriptor = {
        "@id": "ro-crate-metadata.json",
        "@type": "CreativeWork",
        "conformsTo": {"@id": "https://w3id.org/ro/crate/1.2"},
        "about": {"@id": "./"},
        "dateCreated": now,
        "sdPublisher": {
            "@type": "Organization",
            "name": "FF2 fairfluids RO-Crate exporter",
            "url": "https://github.com/FAIRChemistry/FAIRFluids",
        },
        "version": "1.0",
    }
    root_node = {
        "@id": "./",
        "@type": "Dataset",
        "name": f"FAIRFluids export — {doc.get('documentID', 'document')}",
        "description": "FAIRFluids document exported as an ELN RO-Crate.",
        "hasPart": root_parts,
    }

    # A prov: prefix is declared alongside the RO-Crate context only when
    # provenance activities are present, so prov:wasGeneratedBy resolves.
    ctx: Any = "https://w3id.org/ro/crate/1.2/context"
    if prov and prov_nodes:
        ctx = [ctx, {"prov": "http://www.w3.org/ns/prov#"}]

    crate = {
        "@context": ctx,
        "@graph": [metadata_descriptor, root_node, *graph, *person_nodes.values()],
    }
    return crate, files


def write_eln(
    doc: dict,
    out_path: Path,
    *,
    grain: str = "dataset",
    source_files: Optional[list[Path]] = None,
    root_name: Optional[str] = None,
    category: str = "FAIRFluids",
    genre: str = "experiment",
    link_compounds: bool = False,
    plots: bool = True,
    prov: bool = True,
) -> Path:
    crate, files = build_crate(doc, grain=grain, source_files=source_files,
                               category=category, genre=genre,
                               link_compounds=link_compounds, plots=plots, prov=prov)
    root = root_name or ("fairfluids-" + _slug(str(doc.get("documentID", "document"))))
    meta_bytes = json.dumps(crate, indent=2, ensure_ascii=False).encode("utf-8")

    out_path = out_path.with_suffix(".eln")
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{root}/ro-crate-metadata.json", meta_bytes)
        for arc, data in files.items():
            zf.writestr(f"{root}/{arc}", data)
    return out_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Export a FAIRFluids JSON document to an ELN RO-Crate.")
    p.add_argument("input", type=Path, help="FAIRFluids document JSON (e.g. ff2.json)")
    p.add_argument("-o", "--out", type=Path, required=True, help="output .eln path")
    p.add_argument("--grain", choices=["dataset", "document"], default="dataset")
    p.add_argument("--source", type=Path, action="append", default=[],
                   help="source file(s) to attach to every entry (repeatable)")
    p.add_argument("--category", default="FAIRFluids",
                   help="eLabFTW category / resource type (default: FAIRFluids)")
    p.add_argument("--genre", choices=["experiment", "item"], default="experiment",
                   help="eLabFTW entity kind (default: experiment)")
    p.add_argument("--compound-links", dest="link_compounds", action="store_true",
                   help="emit compounds as linked Resource items (note: eLabFTW's "
                        "Compounds inventory is not reachable via .eln — use "
                        "export.elabftw_api for that). Off by default.")
    p.add_argument("--no-plots", dest="plots", action="store_false",
                   help="do not attach auto-generated property plots")
    p.add_argument("--no-prov", dest="prov", action="store_false",
                   help="do not emit provenance activities")
    args = p.parse_args(argv)

    doc = json.loads(args.input.read_text(encoding="utf-8"))
    kw = dict(grain=args.grain, source_files=args.source,
              category=args.category, genre=args.genre,
              link_compounds=args.link_compounds, plots=args.plots, prov=args.prov)
    out = write_eln(doc, args.out, **kw)
    crate, files = build_crate(doc, **kw)
    n_entries = sum(1 for n in crate["@graph"]
                    if n.get("@type") == "Dataset" and n["@id"] != "./")
    print(f"wrote {out}  ({n_entries} entr{'y' if n_entries == 1 else 'ies'}, "
          f"{len(files)} payload file(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
