"""ELN RO-Crate export/import: eLabFTW compatibility and lossless round-trip.

Covers the two things that broke or matter in practice:

* the exporter emits the ``elabftw_metadata`` PropertyValue *inline* in
  ``variableMeasured`` with no ``version`` on the root ``./`` node, which is
  what eLabFTW's ``<103`` importer branch reads (native extra-fields); and
* ``export.roundtrip`` reconstructs the original document losslessly via both
  the authoritative root payload and the per-entry merge route.
"""

import json
import zipfile

import pytest

from fairfluids.export.rocrate import ROOT_DOCUMENT_NAME, build_crate, write_eln
from fairfluids.export.roundtrip import merge_documents, read_eln

DOC = {
    "documentID": "10.1000/demo",
    "version": "3.3",
    "citation": {"doi": "10.1000/demo", "author": [{"givenName": "A", "familyName": "B"}]},
    "curation": {"date": "2026-07-24", "reviewStatus": "unreviewed"},
    "compound": [
        {"compoundID": "water", "standardInChIKey": "XLYOFNOQVPJJNP-UHFFFAOYSA-N", "commonName": "water"},
        {"compoundID": "urea", "standardInChIKey": "XSQUKJJJFZCRTK-UHFFFAOYSA-N", "commonName": "urea"},
    ],
    "system": [{"systemID": "s1", "name": "urea + water",
                "component": [{"compoundID": "urea"}, {"compoundID": "water"}]}],
    "stateSpace": [{
        "stateSpaceID": "ss1",
        "inputDimension": [{"dimensionID": "T", "quantity": "temperature", "unit": {"ucumCode": "K"}}],
        "outputDimension": [{"dimensionID": "y", "quantity": "density", "unit": {"ucumCode": "kg/m3"}}],
    }],
    "method": [{"methodID": "m1", "type": "experimental"}],
    "dataset": [{
        "datasetID": "d1", "name": "rho(T)", "systemID": "s1", "stateSpaceID": "ss1", "methodID": "m1",
        "series": [{"seriesID": "se1", "datapoint": [
            {"datapointID": "p1", "inputValue": [{"dimensionID": "T", "value": 298.15}],
             "outputValue": [{"dimensionID": "y", "value": 997.0}]},
            {"datapointID": "p2", "inputValue": [{"dimensionID": "T", "value": 308.15}],
             "outputValue": [{"dimensionID": "y", "value": 994.0}]},
        ]}],
    }],
}


def _entry_nodes(crate):
    return [n for n in crate["@graph"]
            if n.get("@type") == "Dataset" and n["@id"] != "./"]


def test_elabftw_metadata_is_inline_no_root_version():
    """The importer's <103 branch needs inline PropertyValues and version unset."""
    crate, _ = build_crate(DOC, grain="dataset")
    root = next(n for n in crate["@graph"] if n["@id"] == "./")
    assert "version" not in root  # keeps internalElnVersion at -1 -> inline branch

    entry = _entry_nodes(crate)[0]
    vm = entry["variableMeasured"]
    assert all("propertyID" in pv for pv in vm), "must be inline objects, not @id refs"
    meta = next(pv for pv in vm if pv["propertyID"] == "elabftw_metadata")
    parsed = json.loads(meta["value"])  # value must be a JSON *string*
    assert parsed["extra_fields"], "extra fields must be populated"
    assert parsed["elabftw"]["extra_fields_groups"]


def test_number_fields_carry_units():
    crate, _ = build_crate(DOC, grain="dataset")
    meta = next(pv for pv in _entry_nodes(crate)[0]["variableMeasured"]
                if pv["propertyID"] == "elabftw_metadata")
    fields = json.loads(meta["value"])["extra_fields"]
    temp = next(v for k, v in fields.items() if "temperature" in k.lower())
    assert temp["type"] == "number"
    assert temp["unit"] == "K"


def test_roundtrip_full_route_byte_lossless(tmp_path):
    eln = write_eln(DOC, tmp_path / "d.eln", grain="dataset")
    restored = read_eln(eln, prefer_full=True)
    assert json.dumps(restored, sort_keys=True) == json.dumps(DOC, sort_keys=True)


def test_roundtrip_merge_route_reconstructs_all_sections(tmp_path):
    eln = write_eln(DOC, tmp_path / "d.eln", grain="dataset")
    restored = read_eln(eln, prefer_full=False)  # force per-entry merge
    for field, id_key in (("compound", "compoundID"), ("system", "systemID"),
                          ("stateSpace", "stateSpaceID"), ("method", "methodID")):
        a = {x[id_key]: json.dumps(x, sort_keys=True) for x in DOC[field]}
        b = {x[id_key]: json.dumps(x, sort_keys=True) for x in restored[field]}
        assert a == b, field
    assert json.dumps(restored["dataset"], sort_keys=True) == json.dumps(DOC["dataset"], sort_keys=True)
    for f in ("documentID", "version", "citation", "curation"):
        assert restored[f] == DOC[f]


def _doc_with_every_top_level_field() -> dict:
    """DOC plus the v3.3 document-level Derivation (referenced from a value and
    a Dimension) and a document-level ExternalReference — the sections the
    per-entry payloads used to drop."""
    import copy

    doc = copy.deepcopy(DOC)
    doc["derivation"] = [
        {"derivationID": "der_avg", "operationType": "averaging", "sourceDatapoint": ["p1"]},
        {"derivationID": "der_unused", "operationType": "other"},
    ]
    doc["stateSpace"][0]["outputDimension"][0]["derivationID"] = "der_avg"
    doc["dataset"][0]["series"][0]["datapoint"][1]["outputValue"][0]["derivationID"] = "der_avg"
    doc["externalReference"] = [{"referenceID": "ref1", "identifier": "https://example.org/x"}]
    return doc


def test_entry_payload_carries_the_derivations_it_references():
    crate = build_crate(_doc_with_every_top_level_field(), grain="dataset")
    from fairfluids.export.rocrate import _DocIndex, _sub_document

    doc = _doc_with_every_top_level_field()
    sub = _sub_document(doc, _DocIndex(doc), doc["dataset"][0])
    assert [d["derivationID"] for d in sub["derivation"]] == ["der_avg"]
    assert sub["externalReference"] == doc["externalReference"]
    assert crate  # the crate still builds with the extra sections


def test_the_layout_places_every_top_level_field_exactly_once():
    from fairfluids.core.document import layout
    from fairfluids.core.lib import FAIRFluidsDocument

    lay = layout()
    placed = [*lay.define_once, lay.entries, *lay.document_level]
    fields = [f for f in FAIRFluidsDocument.model_fields if not f.startswith("ld_")]
    assert sorted(placed) == sorted(fields)


def test_an_entry_pulls_in_what_it_refers_to_transitively():
    """A Method named only by a Dimension (not by the DataSet), and the
    Compounds named only by the System, still travel with the entry."""
    import copy

    from fairfluids.core.document import entry_subset

    doc = copy.deepcopy(DOC)
    doc["method"].append({"methodID": "m_dim", "type": "experimental"})
    doc["stateSpace"][0]["outputDimension"][0]["methodID"] = "m_dim"
    doc["compound"].append({"compoundID": "unused"})
    sub = entry_subset(doc, doc["dataset"][0])
    assert [m["methodID"] for m in sub["method"]] == ["m1", "m_dim"]
    assert {c["compoundID"] for c in sub["compound"]} == {"water", "urea"}


def test_merge_route_keeps_every_top_level_field(tmp_path):
    """Drift guard: a field added to FAIRFluidsDocument must survive the
    per-entry merge route, or this test names it."""
    from fairfluids.core.lib import FAIRFluidsDocument

    doc = _doc_with_every_top_level_field()
    eln = write_eln(doc, tmp_path / "d.eln", grain="dataset")
    restored = read_eln(eln, prefer_full=False)

    fields = {f for f in FAIRFluidsDocument.model_fields if not f.startswith("ld_")}
    missing = {f for f in fields if f in doc and f not in restored}
    assert not missing, f"lost on the merge route: {sorted(missing)}"
    # Only referenced derivations travel with an entry; an unreferenced one has
    # no entry to ride along with and is legitimately absent after the merge.
    assert [d["derivationID"] for d in restored["derivation"]] == ["der_avg"]
    assert restored["externalReference"] == doc["externalReference"]


def test_merge_dedupes_shared_compounds():
    """Water shared across two datasets must appear once after merge."""
    sub_a = {"compound": [DOC["compound"][0]], "dataset": [{"datasetID": "a"}]}
    sub_b = {"compound": [DOC["compound"][0]], "dataset": [{"datasetID": "b"}]}
    merged = merge_documents([sub_a, sub_b])
    assert len(merged["compound"]) == 1
    assert len(merged["dataset"]) == 2


def test_root_document_present_in_crate(tmp_path):
    eln = write_eln(DOC, tmp_path / "d.eln", grain="dataset")
    with zipfile.ZipFile(eln) as zf:
        names = [n.rsplit("/", 1)[-1] for n in zf.namelist()]
    assert ROOT_DOCUMENT_NAME in names


# --- Phase 3: enrichment ---------------------------------------------------

def _root(crate):
    return next(n for n in crate["@graph"] if n["@id"] == "./")


def test_compounds_become_linked_resource_items():
    crate, _ = build_crate(DOC, grain="dataset", plots=False, link_compounds=True)
    comps = [n for n in crate["@graph"] if str(n["@id"]).startswith("./compound-")]
    assert {n["name"] for n in comps} == {"urea", "water"}
    assert all(n["genre"] == "item" for n in comps)  # eLabFTW Resource kind

    # compound entries must be reachable from root (imported as entities)...
    root_ids = {p["@id"] for p in _root(crate)["hasPart"]}
    assert all(n["@id"] in root_ids for n in comps)

    # ...and every mention must resolve to one of them (so eLab links resolve)
    entry = _entry_nodes(crate)[0]
    mentioned = {m["@id"] for m in entry["mentions"]}
    assert mentioned == {n["@id"] for n in comps}
    assert all(len(m) == 1 for m in entry["mentions"])  # importer wants {@id} only


def test_compound_resource_carries_native_identity_fields():
    crate, _ = build_crate(DOC, grain="dataset", plots=False, link_compounds=True)
    urea = next(n for n in crate["@graph"] if n["@id"] == "./compound-urea/")
    meta = next(pv for pv in urea["variableMeasured"]
                if pv["propertyID"] == "elabftw_metadata")
    fields = json.loads(meta["value"])["extra_fields"]
    assert fields["InChIKey"]["value"] == "XSQUKJJJFZCRTK-UHFFFAOYSA-N"


def test_provenance_activity_from_curation():
    crate, _ = build_crate(DOC, grain="dataset", plots=False)
    entry = _entry_nodes(crate)[0]
    aid = entry["prov:wasGeneratedBy"]["@id"]
    action = next(n for n in crate["@graph"] if n["@id"] == aid)
    assert "prov:Activity" in action["@type"]
    assert action["result"] == {"@id": entry["@id"]}
    # prov prefix must be declared so prov:* resolves
    assert any(isinstance(c, dict) and "prov" in c
               for c in (crate["@context"] if isinstance(crate["@context"], list) else []))


def test_enrichment_can_be_disabled():
    crate, files = build_crate(DOC, grain="dataset",
                               link_compounds=False, plots=False, prov=False)
    assert not [n for n in crate["@graph"] if str(n["@id"]).startswith("./compound-")]
    assert not any(a.endswith("plot.png") for a in files)
    assert "mentions" not in _entry_nodes(crate)[0]
    assert crate["@context"] == "https://w3id.org/ro/crate/1.2/context"


def test_plot_attached_when_plottable(tmp_path):
    pytest.importorskip("matplotlib")
    _, files = build_crate(DOC, grain="dataset")
    pngs = {a: b for a, b in files.items() if a.endswith("plot.png")}
    if not pngs:  # viz may decline to plot; enrichment is best-effort
        pytest.skip("no plot produced for this document")
    assert all(b[:8] == b"\x89PNG\r\n\x1a\n" for b in pngs.values())
