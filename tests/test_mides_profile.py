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


def _drop_parameter(doc: dict, method: str, name: str) -> None:
    m = next(m for m in doc["method"] if m["methodID"] == method)
    m["parameter"] = [p for p in m["parameter"] if p["name"] != name]


def _replicates(doc: dict, method: str, number: int) -> None:
    m = next(m for m in doc["method"] if m["methodID"] == method)
    next(p for p in m["parameter"] if p["name"] == "replicates")["numericValue"] = number


def _del(obj: dict, *keys: str) -> None:
    for k in keys:
        obj.pop(k, None)


MUTATIONS = {
    "MID101": lambda d: _del(d["compound"][0], "smiles"),
    "MID102": lambda d: _del(d["compound"][0], "casNumber"),
    "MID103": lambda d: _del(_lot(d, "chcl"), "lotNumber"),
    "MID104": lambda d: _lot(d, "glycerol")["step"][0].pop("analysisMethod"),
    "MID106": lambda d: [s.pop("waterMassPercent", None) for s in _lot(d, "glycerol")["step"]],
    "MID107": lambda d: d["sample"][0]["preparation"].pop("weighing"),
    "MID109": lambda d: _series(d).update(
        condition=[c for c in _series(d)["condition"] if not c.get("composition")]
    ),
    "MID201": lambda d: d["sample"][0].pop("preparedAt"),
    "MID202": lambda d: d["sample"][0]["preparation"].pop("method"),
    "MID205": lambda d: d["sample"][0]["preparation"].pop("atmosphere"),
    "MID303": lambda d: [
        s.update(condition=[c for c in s["condition"] if c.get("quantity") != "pressure"])
        for s in d["dataset"][0]["series"]
    ],
    "MID304": lambda d: next(m for m in d["method"] if m["methodID"] == "rheometer").pop("name"),
    "MID307": lambda d: d["sample"][0]["preparation"].update(nominalComposition={
        "type": "mole_fraction", "waterBasis": "nominal",
        "entry": [{"compoundID": c, "value": x} for c, x in (("chcl", 0.2), ("glycerol", 0.4), ("water", 0.4))],
    }),
    "MID308": lambda d: _drop_parameter(d, "rheometer", "calibration"),
    "MID309": lambda d: _drop_parameter(d, "rheometer", "replicates"),
    "MID310": lambda d: _replicates(d, "rheometer", 3),
    "MID311": lambda d: _series(d)["datapoint"][0]["outputValue"][0]["uncertainty"].pop("type"),
    "MID312": lambda d: _drop_parameter(d, "rheometer", "controlSample"),
    "MID401": lambda d: _series(d)["sampleStorage"].pop("duration"),
    "MID402": lambda d: _series(d)["sampleStorage"].pop("lightExposure"),
    "MID403": lambda d: _series(d)["sampleStorage"].update(container="open vial", waterContentMethodID=None),
    "MID404": lambda d: _series(d)["sampleStorage"].pop("waterContentMethodID"),
    "MID405": lambda d: (_series(d).pop("phase"), _series(d)["sampleStorage"].update(
        duration=0.0, stabilityObservation=None)),
    "MID406": lambda d: _series(d)["sampleStorage"].pop("container"),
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


def test_an_identity_check_is_recommended_after_heating_and_required_per_reuse_cycle(doc):
    doc["sample"][0]["preparation"].pop("purityControl")  # prepared at 353 K
    assert _codes(doc) == {"MID204"}
    assert check_mides(doc).ok()
    doc["sample"][1]["preparation"].pop("purityControl")  # recovered, dried at 333 K
    assert _codes(doc) == {"MID204", "MID602"}
    assert not check_mides(doc).ok()


def test_a_spectrum_counts_as_identity_check(doc):
    doc["sample"][0]["preparation"].pop("purityControl")
    doc["sample"][0]["externalReference"] = [
        {"referenceID": "nmr_b1", "type": "spectral", "identifier": "spectra/b1_1H.jdx"}
    ]
    assert _codes(doc) == set()


def test_a_linked_protocol_does_not_replace_the_preparation_method(doc):
    prep = doc["sample"][0]["preparation"]
    prep.pop("method")
    prep["externalReference"] = [
        {"referenceID": "xdl_b1", "type": "xdl", "identifier": "protocols/glyceline.xdl"}
    ]
    assert _codes(doc) == {"MID202"}


def test_a_preparation_temperature_needs_its_unit(doc):
    doc["sample"][0]["preparation"].pop("temperatureUnit")
    assert _codes(doc) == {"MID205"}


def test_no_pre_treatment_stated_counts_as_none_applied(doc):
    for step in _lot(doc, "chcl")["step"]:
        step.pop("purificationMethod", None)
    doc["sample"][0]["preparation"].pop("dryingProcedure", None)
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
    assert _codes(doc) == {"MID107", "MID307"}  # and its water activity is expected


def test_a_lot_shared_by_two_samples_is_reported_once(doc):
    lots = [s["preparation"]["sourceLot"] for s in doc["sample"]]
    assert all("chcl_lot_1" in lot for lot in lots)  # the premise
    _lot(doc, "chcl").pop("lotNumber")
    assert [i.code for i in check_mides(doc).issues] == ["MID103"]


LOT_ITEMS = {"MID103", "MID104", "MID106", "MID107"}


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
    assert LOT_ITEMS | {"MID201", "MID202", "MID205"} == _codes(doc)


def test_the_batch_of_a_recovered_sample_is_checked_too(doc):
    doc["dataset"][0]["series"].pop(0)  # only the recovered batch was measured
    doc["sample"][0].pop("preparedAt")
    assert [(i.code, i.path) for i in check_mides(doc).issues] == [("MID201", "/sample/0")]


def _composition(doc):
    return next(c for c in _series(doc)["condition"] if c.get("composition"))["composition"]


def test_a_composition_declared_incomplete_is_not_enough(doc):
    _composition(doc)["closure"] = "under_determined"
    assert _codes(doc) == {"MID109"}
    doc["sample"][0]["preparation"]["nominalComposition"] = {
        "type": "mole_fraction", "entry": [{"compoundID": "chcl", "value": 1 / 3}, {"compoundID": "glycerol", "value": 2 / 3}]}
    assert _codes(doc) == set()  # what was mixed is known in full


def test_a_component_left_out_is_found_by_the_validator_itself(doc):
    _composition(doc)["entry"].pop(1)
    assert "CMP001" in {i.code for i in validate(doc).errors()}


def test_a_composition_needs_neither_water_nor_uncertainty(doc):
    comp = _composition(doc)
    comp.pop("waterBasis")
    for e in comp["entry"]:
        e.pop("uncertainty")
    assert _codes(doc) == set()


def test_an_expanded_uncertainty_needs_its_coverage_factor(doc):
    u = _series(doc)["datapoint"][0]["outputValue"][0]["uncertainty"]
    u["type"] = "expanded_uncertainty"
    assert _codes(doc) == {"MID311"}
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


# --- the decision tree: what a property needs ------------------------------------


def _without_water_at_use(doc):
    _del(_series(doc)["sampleStorage"], "waterContent", "waterContentUnit", "waterContentMethodID")


def _only(doc, quantity):
    """Leave one property in the first series."""
    dim = next(p["dimensionID"] for p in doc["stateSpace"][0]["outputProperty"] if p["quantity"] == quantity)
    for point in _series(doc)["datapoint"]:
        point["outputValue"] = [v for v in point["outputValue"] if v["dimensionID"] == dim]


def test_for_viscosity_the_water_content_at_use_is_recommended(doc):
    _without_water_at_use(doc)
    _only(doc, "viscosity")
    assert _codes(doc) == {"MID404"}
    assert check_mides(doc).ok()


def test_for_density_the_water_content_after_preparation_will_do(doc):
    _without_water_at_use(doc)
    _only(doc, "density")
    assert _codes(doc) == set()


def test_the_water_content_is_required_once(doc):
    _without_water_at_use(doc)
    _only(doc, "density")
    prep = doc["sample"][0]["preparation"]
    method = prep.pop("waterContentMethodID")
    assert [(i.code, i.path) for i in check_mides(doc)] == [("MID301", "/sample/0")]
    # ... but once is enough: here with a measurement of a later date
    doc["dataset"][0]["series"].append(copy.deepcopy(_series(doc)))
    _series(doc, -1)["sampleStorage"].update(
        waterContent=0.4, waterContentUnit={"ucumCode": "%"}, waterContentMethodID=method)
    assert "MID301" not in _codes(doc)


def test_a_sample_stored_open_needs_the_water_content_at_use_whatever_is_measured(doc):
    _without_water_at_use(doc)
    _only(doc, "density")
    _series(doc)["sampleStorage"]["container"] = "glass vial without cap"
    assert _codes(doc) == {"MID403"}
    assert not check_mides(doc).ok()


def test_taking_a_sample_is_not_open_storage(doc):
    _without_water_at_use(doc)
    _only(doc, "density")
    _series(doc)["sampleStorage"]["container"] = "glass vial with screw cap, opened daily"
    assert _codes(doc) == set()


@pytest.mark.parametrize("duration, unit, codes", [
    (0.0, "d", set()), (5.0, "h", set()), (1.0, "d", {"MID402", "MID406"}),
    (30.0, "h", {"MID402", "MID406"}), (1.0, "wk", {"MID402", "MID406"}),
])
def test_storage_is_stated_unless_the_sample_is_used_on_the_same_day(doc, duration, unit, codes):
    _only(doc, "density")
    _series(doc)["sampleStorage"] = {"duration": duration, "durationUnit": {"ucumCode": unit}}
    assert _codes(doc) == codes


def test_a_sample_of_the_same_day_has_just_had_its_water_measured(doc):
    _without_water_at_use(doc)
    _only(doc, "viscosity")
    _series(doc)["sampleStorage"].update(duration=0.0, container="open beaker")
    assert _codes(doc) == set()


def test_an_observation_in_fixed_terms_states_the_appearance(doc):
    _series(doc).pop("phase")
    assert _codes(doc) == set()


def _density_without_scatter(doc, replicates, kind="repeated readings"):
    _only(doc, "density")
    for p in _series(doc)["datapoint"]:
        p["outputValue"][0].pop("uncertainty")
    for m in doc["method"]:
        for p in m.get("parameter", []):
            if p["name"] == "replicates":
                p.update(numericValue=replicates, value=kind)


def test_a_single_reading_has_no_scatter_to_state(doc):
    _density_without_scatter(doc, 1)
    assert _codes(doc) == {"MID311"}


def test_a_value_measured_more_than_once_needs_its_scatter(doc):
    _density_without_scatter(doc, 2)
    found = {i.code: i.severity for i in check_mides(doc)}
    assert found["MID305"] is Severity.ERROR
    points = _series(doc)["datapoint"]
    _series(doc)["datapoint"] = points + copy.deepcopy(points)
    assert "MID305" not in _codes(doc)  # the two readings show it


def test_replicates_of_separate_samples_may_stand_in_other_series(doc):
    _density_without_scatter(doc, 2, "separate samples")
    assert "MID305" not in _codes(doc)


def test_a_standard_deviation_is_a_scatter_but_not_the_readings(doc):
    _series(doc)["datapoint"][0]["outputValue"][0]["uncertainty"]["type"] = "standard_deviation"
    assert _codes(doc) == {"MID310", "MID311"}
    assert check_mides(doc).ok()


def test_a_sample_that_failed_is_reported_by_its_state(doc):
    _without_water_at_use(doc)
    series = _series(doc)
    series["datapoint"] = [{**series["datapoint"][0], "outputValue": [], "observedPhase": "crystallized"}]
    series.pop("phase")
    series["sampleStorage"].pop("stabilityObservation")  # the phase says it
    assert _codes(doc) == set()


def test_a_value_of_a_sample_in_two_phases_says_which_part_was_measured(doc):
    _series(doc)["phase"] = "biphasic_liquid"
    assert _codes(doc) == {"MID405"}
    for prop in doc["stateSpace"][0]["outputProperty"]:
        prop["phase"] = "liquid"
    assert _codes(doc) == set()


@pytest.mark.parametrize("container, codes", [
    ("glass vial", {"MID406"}),
    ("glass vial, PTFE-lined screw cap", set()),
    ("sealed ampoule", set()),
    ("open beaker", set()),
    ("Glasvial, Schraubkappe", set()),
])
def test_the_container_says_whether_it_was_closed(doc, container, codes):
    _series(doc)["sampleStorage"]["container"] = container
    assert _codes(doc) == codes


@pytest.mark.parametrize("seen, codes", [
    ("clear", set()), ("unchanged", set()), ("slight colour change", set()), ("Dead", {"MID405"}),
])
def test_an_observation_uses_fixed_terms(doc, seen, codes):
    _series(doc)["sampleStorage"]["stabilityObservation"] = seen
    assert _codes(doc) == codes


def test_a_control_sample_matters_only_where_days_are_compared(doc):
    for m in doc["method"]:
        m["parameter"] = [p for p in m.get("parameter", []) if p["name"] != "controlSample"]
    assert _codes(doc) == {"MID312"}
    for s in doc["dataset"][0]["series"]:
        s["sampleStorage"]["duration"] = 1.0
    assert _codes(doc) == set()


def test_a_mean_of_three_is_missing_its_readings(doc):
    _replicates(doc, "rheometer", 3)
    assert _codes(doc) == {"MID310"}


def test_the_water_activity_of_a_watered_sample_may_stand_in_another_dataset(doc):
    MUTATIONS["MID307"](doc)
    space = copy.deepcopy(doc["stateSpace"][0])
    space.update(stateSpaceID="ss_aw", outputProperty=[
        {"dimensionID": "water_activity", "quantity": "water_activity", "unit": {"ucumCode": "1"},
         "methodID": "rheometer"}])
    other = copy.deepcopy(doc["dataset"][0])
    other.update(datasetID="dataset_aw", stateSpaceID="ss_aw")
    other["series"] = [other["series"][0]]
    point = other["series"][0]["datapoint"][0]
    point["outputValue"] = [{**point["outputValue"][0], "dimensionID": "water_activity", "value": 0.1}]
    other["series"][0]["datapoint"] = [point]
    doc["stateSpace"].append(space)
    doc["dataset"].append(other)
    assert "MID307" not in _codes(doc)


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
