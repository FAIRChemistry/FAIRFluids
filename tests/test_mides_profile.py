"""The MIDES profile against its reference document.

``examples/mides_reference_glyceline.json`` (scripts/make_mides_example.py)
reports every FAIRFluids item of MIDES. Each test takes one item away and
checks that exactly that item is reported, at its tier: a missing R or R*
item is an ERROR, a missing Rec item an INFO that leaves the report ok.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from fairfluids.validation import validate
from fairfluids.validation.mides import ITEMS, check_mides
from fairfluids.validation.model import Severity

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "examples" / "mides_reference_glyceline.json"


@pytest.fixture(scope="module")
def reference() -> dict:
    return json.loads(REFERENCE.read_text(encoding="utf-8"))


@pytest.fixture
def doc(reference) -> dict:
    return copy.deepcopy(reference)


def _codes(doc: dict) -> set[str]:
    return {i.code for i in check_mides(doc)}


def _lot(doc: dict, cid: str) -> dict:
    return next(c for c in doc["compound"] if c["compoundID"] == cid)["lot"][0]


def _series(doc: dict, i: int = 0) -> dict:
    return doc["dataset"][0]["series"][i]


# --- the reference itself -----------------------------------------------------


def test_the_reference_passes_the_validator_without_any_issue(reference):
    assert validate(reference).issues == []


def test_the_reference_reports_every_mides_item(reference):
    assert check_mides(reference).issues == []


def test_the_reference_is_current():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "make_mides_example.py"), "--check"],
        capture_output=True, text=True,
    )
    assert out.returncode == 0, out.stderr


def test_every_item_has_a_tier_and_a_severity():
    for item in ITEMS.values():
        assert item.tier in ("R", "R*", "Rec")


# --- one item missing at a time -------------------------------------------------


def _del(obj: dict, *keys: str) -> None:
    for k in keys:
        obj.pop(k, None)


MUTATIONS = {
    "MID101": lambda d: _del(d["compound"][0], "smiles"),
    "MID102": lambda d: _del(d["compound"][0], "casNumber"),
    "MID103": lambda d: _del(_lot(d, "chcl"), "lotNumber"),
    "MID104": lambda d: _lot(d, "glycerol")["step"][0].pop("analysisMethod"),
    "MID105": lambda d: [s.pop("purificationMethod", None) for s in _lot(d, "chcl")["step"]],
    "MID106": lambda d: [s.pop("waterMassPercent", None) for s in _lot(d, "glycerol")["step"]],
    "MID107": lambda d: d["sample"][0]["preparation"].pop("weighing"),
    "MID108": lambda d: next(
        c for c in _series(d)["condition"] if c.get("composition")
    )["composition"].pop("waterBasis"),
    "MID201": lambda d: d["sample"][0].pop("preparedAt"),
    "MID202": lambda d: d["sample"][0]["preparation"].pop("method"),
    "MID203": lambda d: _series(d).pop("phase"),
    "MID301": lambda d: _series(d)["sampleStorage"].pop("waterContentMethodID"),
    "MID303": lambda d: [
        s.update(condition=[c for c in s["condition"] if c.get("quantity") != "pressure"])
        for s in d["dataset"][0]["series"]
    ],
    "MID304": lambda d: next(m for m in d["method"] if m["methodID"] == "rheometer").pop("name"),
    "MID305": lambda d: _series(d)["datapoint"][0]["outputValue"][0]["uncertainty"].pop("type"),
    "MID306": lambda d: next(m for m in d["method"] if m["methodID"] == "rheometer").pop("parameter"),
    "MID401": lambda d: _series(d)["sampleStorage"].pop("container"),
    "MID402": lambda d: _series(d)["sampleStorage"].pop("lightExposure"),
    "MID601": lambda d: d["sample"][1].pop("recoveryMethod"),
}


@pytest.mark.parametrize("code", sorted(MUTATIONS))
def test_a_missing_item_is_reported_at_its_tier(doc, code):
    MUTATIONS[code](doc)
    report = check_mides(doc)
    assert {i.code for i in report} == {code}
    severity = Severity.INFO if ITEMS[code].tier == "Rec" else Severity.ERROR
    assert {i.severity for i in report} == {severity}
    assert report.ok() is (severity is Severity.INFO)


def test_an_identity_check_is_required_after_heating_and_per_reuse_cycle(doc):
    doc["sample"][0]["preparation"].pop("purityControl")  # prepared at 353 K
    assert _codes(doc) == {"MID204"}
    doc["sample"][1]["preparation"].pop("purityControl")  # recovered, dried at 333 K
    assert _codes(doc) == {"MID204", "MID602"}


def test_a_spectrum_counts_as_identity_check(doc):
    doc["sample"][0]["preparation"].pop("purityControl")
    doc["sample"][0]["externalReference"] = [
        {"referenceID": "nmr_b1", "type": "spectral", "identifier": "spectra/b1_1H.jdx"}
    ]
    assert _codes(doc) == set()


def test_an_xdl_protocol_stands_in_for_the_preparation_method(doc):
    prep = doc["sample"][0]["preparation"]
    prep.pop("method")
    prep["externalReference"] = [
        {"referenceID": "xdl_b1", "type": "xdl", "identifier": "protocols/glyceline.xdl"}
    ]
    assert _codes(doc) == set()


def test_a_lot_synthesized_in_house_has_no_supplier_to_state(doc):
    lot = _lot(doc, "chcl")
    lot["source"] = "synthesized_by_authors"
    _del(lot, "supplier", "productNumber", "lotNumber")
    assert _codes(doc) == set()


def test_water_added_on_purpose_must_be_weighed(doc):
    water = next(c for c in doc["compound"] if c["compoundID"] == "water")
    water["lot"] = [{"lotID": "water_lot_1", "source": "commercial", "supplier": "in-house",
                     "productNumber": "Milli-Q", "lotNumber": "2026-03-02",
                     "step": [{"step": 1, "purity": 100.0, "purificationMethod": ["Other"],
                               "analysisMethod": ["Other"], "waterMassPercent": 100.0}]}]
    doc["sample"][0]["preparation"]["sourceLot"].append("water_lot_1")
    assert _codes(doc) == {"MID107"}


def test_a_lot_shared_by_two_samples_is_reported_once(doc):
    lots = [s["preparation"]["sourceLot"] for s in doc["sample"]]
    assert all("chcl_lot_1" in lot for lot in lots)  # the premise
    _lot(doc, "chcl").pop("lotNumber")
    assert [i.code for i in check_mides(doc).issues] == ["MID103"]


LOT_ITEMS = {"MID103", "MID104", "MID105", "MID106", "MID107"}


def test_a_sample_without_lots_leaves_every_lot_item_open(doc):
    doc["sample"][0]["preparation"].pop("sourceLot")
    doc["sample"][0]["preparation"].pop("weighing")
    doc["sample"][1]["preparation"].pop("sourceLot")  # recovered: its batch answers for it
    issues = check_mides(doc).issues
    assert {i.code for i in issues} == LOT_ITEMS
    assert {i.context["compoundID"] for i in issues} == {"chcl", "glycerol"}  # water is residual
    assert all(i.path.startswith("/sample/0") for i in issues)


def test_a_series_without_a_sample_leaves_open_what_a_sample_would_say(doc):
    for c in doc["compound"]:
        c.pop("lot", None)
    doc["sample"] = []
    for s in doc["dataset"][0]["series"]:
        s.pop("sampleID")
    assert LOT_ITEMS | {"MID201", "MID202"} == _codes(doc)


def test_the_batch_of_a_recovered_sample_is_checked_too(doc):
    doc["dataset"][0]["series"].pop(0)  # only the recovered batch was measured
    doc["sample"][0].pop("preparedAt")
    assert [(i.code, i.path) for i in check_mides(doc).issues] == [("MID201", "/sample/0")]


def test_composition_entries_need_their_uncertainty(doc):
    comp = next(c for c in _series(doc)["condition"] if c.get("composition"))["composition"]
    comp["entry"][0].pop("uncertainty")
    assert _codes(doc) == {"MID108"}


def test_an_expanded_uncertainty_needs_its_coverage_factor(doc):
    u = _series(doc)["datapoint"][0]["outputValue"][0]["uncertainty"]
    u["type"] = "expanded_uncertainty"
    assert _codes(doc) == {"MID305"}
    u["coverageFactor"] = 2.0
    assert _codes(doc) == set()


def test_a_ph_needs_the_apparent_scale_and_its_method(doc):
    space = doc["stateSpace"][0]
    space["outputProperty"].append(
        {"dimensionID": "ph", "quantity": "ph", "unit": {"ucumCode": "[pH]"}, "methodID": "ph_meter"}
    )
    doc["method"].append({"methodID": "ph_meter", "type": "experimental",
                          "name": "Glass electrode (Example PH 1)"})
    assert _codes(doc) == {"MID302"}
    meter = doc["method"][-1]
    meter["parameter"] = [{"name": "pHScale", "value": "apparent"}]
    meter["description"] = "Glass electrode for viscous media; buffers pH 4/7/10; undiluted."
    assert _codes(doc) == set()


def test_a_thermoml_document_is_valid_but_not_mides_complete():
    from fairfluids.ingest.thermoml import ingest_thermoml

    doc, _ = ingest_thermoml(ROOT / "examples" / "synthetic_water_urea_density.xml")
    data = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    assert validate(data).ok()
    report = check_mides(data)
    assert not report.ok()
    assert {"MID201", "MID301", "MID401"} <= {i.code for i in report}


# --- command line ---------------------------------------------------------------


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "fairfluids.cli", *args],
                          capture_output=True, text=True, cwd=ROOT)


def test_cli_profile_mides_passes_the_reference():
    out = _cli("validate", str(REFERENCE), "--profile", "mides")
    assert out.returncode == 0, out.stdout + out.stderr


def test_cli_profile_mides_fails_an_incomplete_document(tmp_path, doc):
    doc["sample"][0].pop("preparedAt")
    path = tmp_path / "incomplete.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    out = _cli("validate", str(path), "--profile", "mides")
    assert out.returncode == 1 and "MID201" in out.stdout
    assert _cli("validate", str(path)).returncode == 0  # without the profile: valid
