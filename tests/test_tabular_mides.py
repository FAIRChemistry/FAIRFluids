"""MIDES context through the import paths: mapping spec, lab template, PDF.

The reference document (scripts/make_mides_example.py) is built by the
mapping spec alone and passes the MIDES profile; these tests pin the rules
that build sits on, and the template and PDF paths that feed the same fields.
"""

from __future__ import annotations

import copy
import json

import pandas as pd
import pytest

from fairfluids.ingest.tabular import TabularIngestError, build_document
from fairfluids.validation import validate
from fairfluids.validation.mides import check_mides

#: Two batches of one composition, each measured at two temperatures; batch b2
#: was recovered from b1. The age column splits rows of one batch measured at
#: different ages into separate series.
ROWS = pd.DataFrame({
    "batch": ["b1", "b1", "b1", "b1", "b2", "b2"],
    "age / d": [1, 1, 8, 8, 1, 1],
    "water / %": [0.3, 0.3, 0.9, 0.9, 2.1, 2.1],
    "T / K": [293.15, 303.15, 293.15, 303.15, 293.15, 303.15],
    "x(chcl)": [0.33, 0.33, 0.33, 0.33, 0.33, 0.33],
    "x(gly)": [0.67, 0.67, 0.67, 0.67, 0.67, 0.67],
    "rho": [1195.6, 1190.1, 1195.0, 1189.5, 1192.0, 1186.5],
    "eta": [381.0, 191.0, 350.0, 180.0, 214.0, 113.0],
})

LOT = {
    "source": "commercial", "supplier": "Example Chemicals", "productNumber": "EX-1",
    "lotNumber": "L1",
    "step": [{"purity": 99.0, "purityBasis": "mass_fraction",
              "analysisMethod": ["Stated by supplier"]}],
}

SPEC = {
    "method": {"name": "Densimeter"},
    "methods": {
        "rheo": {"name": "Rheometer", "parameter": [{"name": "shearRate", "numericValue": 100,
                                                     "unit": "/s"}]},
        "kf": {"name": "Coulometric Karl Fischer titration"},
    },
    "compounds": {
        "chcl": {"commonName": "Choline chloride", "role": "hba", "lot": [LOT]},
        "gly": {"commonName": "Glycerol", "role": "hbd", "lot": [{**LOT, "lotNumber": "L2"}]},
    },
    "samples": {
        "b1": {"preparedAt": "2026-03-02", "reuseCycle": 0,
               "preparation": {"method": "heating and stirring",
                               "weighing": {"chcl": {"mass": 13.962, "balanceResolution": 1e-4},
                                            "gly": {"mass": 18.419, "balanceResolution": 1e-4}}}},
        "b2": {"preparedAt": "2026-03-09", "derivedFrom": "b1", "reuseCycle": 1,
               "recoveryMethod": "vacuum-dried", "recoveredFraction": 0.9},
    },
    "storage": {"container": "glass vial", "atmosphere": "N2", "waterContentMethod": "kf"},
    "water_basis": "water_included",
    "series": {"key": ["age / d"], "phase": "liquid"},
    "columns": {
        "batch": {"role": "sample"},
        "age / d": {"role": "storage", "field": "duration", "unit": "d"},
        "water / %": {"role": "storage", "field": "waterContent", "unit": "%"},
        "T / K": {"role": "input", "quantity": "temperature", "unit": "K"},
        "x(chcl)": {"role": "composition", "quantity": "mole_fraction", "compound": "chcl"},
        "x(gly)": {"role": "composition", "quantity": "mole_fraction", "compound": "gly"},
        "rho": {"role": "output", "quantity": "density", "unit": "kg/m3"},
        "eta": {"role": "output", "quantity": "viscosity", "unit": "mPa.s", "method": "rheo"},
    },
}


def _doc(spec: dict = SPEC, rows: pd.DataFrame = ROWS) -> dict:
    doc = build_document(rows, copy.deepcopy(spec))
    return json.loads(doc.model_dump_json(by_alias=True, exclude_none=True))


def _spec(**changes) -> dict:
    spec = copy.deepcopy(SPEC)
    for path, value in changes.items():
        *head, last = path.split("__")
        target = spec
        for key in head:
            target = target[key]
        if value is None:
            target.pop(last)
        else:
            target[last] = value
    return spec


# --- the mapping spec -------------------------------------------------------------


def test_the_document_is_valid():
    assert validate(_doc()).ok()


def test_series_of_one_batch_share_its_sample():
    doc = _doc()
    series = doc["dataset"][0]["series"]
    assert [s["sampleID"] for s in series] == ["b1", "b1", "b2"]
    assert [s["sampleID"] for s in doc["sample"]] == ["b1", "b2"]


def test_storage_combines_defaults_and_columns_per_series():
    first, aged, _ = _doc()["dataset"][0]["series"]
    assert first["sampleStorage"]["container"] == "glass vial"
    assert (first["sampleStorage"]["duration"], aged["sampleStorage"]["duration"]) == (1.0, 8.0)
    assert aged["sampleStorage"]["waterContent"] == 0.9
    assert aged["sampleStorage"]["waterContentUnit"]["ucumCode"] == "%"
    assert aged["sampleStorage"]["waterContentMethodID"] == "kf"


def test_lots_roles_methods_phase_and_water_basis_reach_the_document():
    doc = _doc()
    chcl = next(c for c in doc["compound"] if c["compoundID"] == "chcl")
    assert chcl["lot"][0]["lotID"] == "chcl_lot_1" and chcl["lot"][0]["lotNumber"] == "L1"
    assert {c["compoundID"]: c["role"] for c in doc["system"][0]["component"]} == {
        "chcl": "hba", "gly": "hbd"}
    eta = next(d for d in doc["stateSpace"][0]["outputProperty"] if d["quantity"] == "viscosity")
    assert eta["methodID"] == "rheo"
    assert {m["methodID"] for m in doc["method"]} == {"method", "rheo", "kf"}
    series = doc["dataset"][0]["series"][0]
    assert series["phase"] == "liquid"
    comp = next(c for c in series["condition"] if c.get("composition"))["composition"]
    assert comp["waterBasis"] == "water_included"


def test_a_sample_defaults_to_the_lots_of_its_composition_and_weighs_them():
    b1 = _doc()["sample"][0]
    prep = b1["preparation"]
    assert prep["sourceLot"] == ["chcl_lot_1", "gly_lot_1"]
    assert {w["lotID"]: w["mass"] for w in prep["weighing"]} == {
        "chcl_lot_1": 13.962, "gly_lot_1": 18.419}
    assert prep["weighing"][0]["massUnit"]["ucumCode"] == "g"


def test_a_compound_with_two_lots_must_be_named():
    spec = _spec()
    spec["compounds"]["chcl"]["lot"].append({**LOT, "lotNumber": "L9"})
    with pytest.raises(TabularIngestError, match="several lots"):
        _doc(spec)
    spec["samples"]["b1"]["preparation"]["sourceLot"] = ["chcl_lot_2", "gly_lot_1"]
    spec["samples"]["b2"]["preparation"] = {"sourceLot": ["chcl_lot_2", "gly_lot_1"]}
    assert _doc(spec)["sample"][0]["preparation"]["weighing"][0]["lotID"] == "chcl_lot_2"


def test_rows_of_one_series_must_agree_on_their_sample_and_storage():
    rows = ROWS.copy()
    rows.loc[1, "batch"] = "b2"
    with pytest.raises(TabularIngestError, match="disagree within one series"):
        _doc(rows=rows)
    rows = ROWS.copy()
    rows.loc[1, "water / %"] = 0.5
    with pytest.raises(TabularIngestError, match="disagree within one series"):
        _doc(rows=rows)


def test_described_samples_need_a_column_saying_which_row_is_which():
    spec = _spec(columns__batch=None)
    rows = ROWS[ROWS["batch"] == "b1"].drop(columns=["batch"])  # two series (by age)
    with pytest.raises(TabularIngestError, match="role='sample'"):
        _doc(spec, rows)


def test_a_sample_id_must_be_an_identifier():
    rows = ROWS.copy()
    rows["batch"] = rows["batch"].replace("b1", "Batch 1")
    with pytest.raises(TabularIngestError, match="not a valid sampleID"):
        _doc(rows=rows)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"columns__eta__method": "nope"}, "not in `methods`"),
        ({"storage__waterContentMethod": "nope"}, "not in `methods`"),
        ({"samples__b2__derivedFrom": "b9"}, "not in `samples`"),
    ],
)
def test_the_spec_checks_its_references(change, message):
    with pytest.raises(ValueError, match=message):
        _doc(_spec(**change))


def test_a_sample_only_named_as_parent_is_still_in_the_document():
    rows = ROWS[ROWS["batch"] == "b2"]
    doc = _doc(rows=rows)
    assert {s["sampleID"] for s in doc["sample"]} == {"b1", "b2"}
    assert validate(doc).ok()


# --- storage states and failed samples ------------------------------------------------

#: One batch, fresh and after 45 days open, closed and in the fridge. In the
#: fridge it crystallized: there is no value to report, and that is the result.
STUDY = pd.DataFrame({
    "batch": ["b1"] * 8,
    "days": [1, 1, 45, 45, 45, 45, 45, 45],
    "vessel": [None, None, "open", "open", "closed", "closed", "fridge", "fridge"],
    "aw": [0.009, 0.008, 0.042, 0.046, 0.009, 0.007, None, None],
    "phase": ["liquid"] * 6 + ["crystallized"] * 2,
})
STUDY_SPEC = {
    "compounds": {"chcl": {}, "gly": {}},
    "composition": {"type": "mole_fraction", "entry": {"chcl": 0.33, "gly": 0.67}},
    "constants": [{"quantity": "temperature", "value": 298.15, "unit": "K"}],
    "columns": {
        "batch": {"role": "sample"},
        "days": {"role": "storage", "field": "duration", "unit": "d"},
        "vessel": {"role": "storage", "field": "container"},
        "aw": {"role": "output", "quantity": "water_activity", "unit": "1"},
        "phase": {"role": "phase"},
    },
}


def _study(rows=STUDY, **columns):
    spec = copy.deepcopy(STUDY_SPEC)
    spec["columns"].update(columns)
    doc = _doc(spec, rows)
    return doc, [s for d in doc["dataset"] for s in d["series"]]


def test_one_batch_stored_differently_is_one_sample_in_several_series():
    doc, series = _study()
    assert validate(doc).ok()
    assert [s["sampleID"] for s in doc["sample"]] == ["b1"]
    assert [(s["sampleStorage"]["duration"], s["sampleStorage"].get("container"))
            for s in series] == [(1.0, None), (45.0, "open"), (45.0, "closed"), (45.0, "fridge")]
    assert {s["sampleID"] for s in series} == {"b1"}


def test_storage_states_need_no_series_key():
    with_key, without = _doc(), _doc(_spec(series__key=None))
    a, b = ([(s["sampleID"], s["sampleStorage"]["duration"], len(s["datapoint"]))
             for s in d["dataset"][0]["series"]] for d in (with_key, without))
    assert a == b and len(b) == 3


def test_a_blank_beside_several_storage_states_is_refused():
    rows = STUDY.copy()
    rows.loc[3, "vessel"] = None
    with pytest.raises(TabularIngestError, match=r"blank in row\(s\) \[5\]"):
        _study(rows)


def test_a_blank_takes_the_only_storage_state_there_is():
    rows = STUDY.copy()
    rows.loc[1, "days"] = None  # only meant once; the rest of the batch is blank-free
    rows = rows[rows["days"].isna() | (rows["days"] == 1)]
    _, series = _study(rows)
    assert len(series) == 1 and len(series[0]["datapoint"]) == 2


def test_a_failed_sample_is_kept_as_an_attempted_measurement():
    doc, series = _study()
    fresh, *_, fridge = series
    assert fridge["phase"] == "crystallized"
    assert [(p.get("outputValue", []), p["observedPhase"]) for p in fridge["datapoint"]] == [
        ([], "crystallized")] * 2
    assert fresh["phase"] == "liquid"
    assert all("observedPhase" not in p for p in fresh["datapoint"])


def test_a_point_keeps_its_phase_where_the_series_has_several():
    rows = STUDY.copy()
    rows.loc[1, ["aw", "phase"]] = [None, "precipitated"]
    _, series = _study(rows)
    assert "phase" not in series[0]
    assert [p["observedPhase"] for p in series[0]["datapoint"]] == ["liquid", "precipitated"]


def test_a_phase_must_be_one_the_schema_knows():
    rows = STUDY.copy()
    rows.loc[7, "phase"] = "dead"
    with pytest.raises(TabularIngestError, match="row 9: 'dead' is not a phase.*stabilityObs"):
        _study(rows)


def test_an_observation_alone_keeps_a_series_without_values():
    rows = STUDY.rename(columns={"phase": "seen"})
    rows["seen"] = [None] * 6 + ["dead", "dead"]
    spec = copy.deepcopy(STUDY_SPEC)
    spec["columns"].pop("phase")
    spec["columns"]["seen"] = {"role": "storage", "field": "stabilityObservation"}
    doc = _doc(spec, rows)
    last = doc["dataset"][0]["series"][-1]
    assert last["sampleStorage"]["stabilityObservation"] == "dead"
    assert len(last["datapoint"]) == 2 and validate(doc).ok()


def test_a_table_wide_observation_does_not_keep_rows_without_values(monkeypatch):
    from fairfluids.ingest.tabular import engine

    said = []  # not caplog: other tests switch logging off for the process
    monkeypatch.setattr(engine.logger, "warning", lambda msg, *args: said.append(msg % args))
    rows = STUDY.drop(columns="phase")
    spec = copy.deepcopy(STUDY_SPEC)
    spec["columns"].pop("phase")
    spec["storage"] = {"stabilityObservation": "clear"}
    doc = _doc(spec, rows)
    assert len(doc["dataset"][0]["series"]) == 3
    assert "row(s) [8, 9] hold no value and were left out" in said


def test_failed_samples_survive_the_thermoml_export():
    from fairfluids.export.thermoml import to_thermoml

    doc, _ = _study(aw={"role": "output", "quantity": "density", "unit": "kg/m3"})
    xml, _report = to_thermoml(doc)
    assert xml.count(b"<nPropValue>") == 6  # the two failed points add none


def test_an_unquoted_on_in_a_yaml_lookup_is_understood():
    from fairfluids.ingest.tabular import load_spec

    spec = load_spec("lookup:\n  table: t\n  on: sampleID\n")
    assert spec.lookup.on == "sampleID"


# --- the lab template ----------------------------------------------------------------


def _fill(ws, rows: list[dict]) -> None:
    head = [c.value for c in ws[1]]
    for r, row in enumerate(rows, start=2):
        for k, v in row.items():
            ws.cell(row=r, column=head.index(k) + 1, value=v)


def test_a_filled_mides_template_imports_without_a_missing_required_item(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from fairfluids.ingest.tabular import build_template_spec, write_template
    from fairfluids.ingest.tabular.template import read_filled

    path = tmp_path / "lab.xlsx"
    write_template(build_template_spec(properties=["density"], compounds=["chcl", "gly", "water"],
                                       document_id="lab", mides=True), path)
    wb = openpyxl.load_workbook(path)
    _fill(wb["data"], [
        {"sampleID": "b1", "storage.duration [d]": 2, "storage.waterContent [%]": 0.36,
         "mole_fraction(chcl)": 0.32647, "mole_fraction(gly)": 0.65292,
         "mole_fraction(water)": 0.02061, "temperature [K]": t, "density [kg/m3]": rho,
         "u(density [kg/m3])": 0.5}
        for t, rho in ((293.15, 1195.6), (303.15, 1190.1))
    ])
    ident = {
        "chcl": ("Choline chloride", "SGMZJAMFUVOLNK-UHFFFAOYSA-M", "C[N+](C)(C)CCO.[Cl-]", 6209, "hba"),
        "gly": ("Glycerol", "PEDCQBHIVMGVHV-UHFFFAOYSA-N", "C(C(CO)O)O", 753, "hbd"),
        "water": ("Water", "XLYOFNOQVPJJNP-UHFFFAOYSA-N", "O", 962, "solvent_minor"),
    }
    _fill(wb["compounds"], [
        {"compoundID": cid, "commonName": n, "casNumber": "0-00-0", "standardInChIKey": k,
         "smiles": s, "pubChemID": pc, "role": role}
        for cid, (n, k, s, pc, role) in ident.items()
    ])
    lot = {"source": "commercial", "supplier": "Example Chemicals", "productNumber": "EX",
           "purity [%]": 99, "purityBasis": "mass_fraction", "purityStatedBy": "Stated by supplier",
           "pretreatment": "Dried by vacuum heating", "water [mass %]": 0.05,
           "waterMethod": "Karl Fischer titration"}
    # The sheet comes pre-filled with every compound; water stays unweighed.
    _fill(wb["lots"], [{**lot, "compoundID": "chcl", "lotNumber": "L1"},
                       {**lot, "compoundID": "gly", "lotNumber": "L2"}])
    _fill(wb["samples"], [{
        "sampleID": "b1", "preparedAt": "2026-03-02", "method": "heating and stirring",
        "temperature [Cel]": 80, "atmosphere": "N2", "purityControl": "1H NMR: no esters",
        "waterContent [%]": 0.35, "balanceResolution [g]": 0.0001,
        "mass(chcl) [g]": 13.962, "mass(gly) [g]": 18.4188,
    }])
    values = {"method.name": "Densimeter", "waterMethod.name": "Coulometric Karl Fischer",
              "practice.calibration": "water, 2026-03-02", "practice.controlSample": "water",
              "practice.replicates": 1, "practice.replicateKind": "repeated readings",
              "storage.container": "glass vial, capped", "storage.atmosphere": "N2",
              "storage.temperature [Cel]": 25, "storage.lightExposure": "dark",
              "storage.stabilityObservation": "clear liquid", "composition.uncertainty": 0.0005,
              "pressure [kPa]": 101.3}
    for row in wb["metadata"].iter_rows(min_row=2):
        if row[0].value in values:
            row[1].value = values[row[0].value]
    wb.save(path)

    data, spec = read_filled(path)
    doc = json.loads(build_document(data, spec).model_dump_json(by_alias=True, exclude_none=True))
    assert validate(doc).ok()
    report = check_mides(doc)
    assert report.ok(), [str(i) for i in report.errors()]
    assert {s["sampleID"] for s in doc["sample"]} == {"b1"}
    given = {p["name"]: p.get("value") for p in doc["method"][0]["parameter"]}
    assert given == {"calibration": "water, 2026-03-02", "controlSample": "water", "replicates": "repeated readings"}
    water = next(c for c in doc["compound"] if c["compoundID"] == "water")
    assert water.get("lot", []) == []  # the pre-filled id alone is not a lot


def test_the_mides_template_has_its_sheets(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from fairfluids.ingest.tabular import build_template_spec, write_template

    path = write_template(build_template_spec(properties=["density"], compounds=["a"],
                                              mides=True), tmp_path / "t.xlsx")
    wb = openpyxl.load_workbook(path)
    assert {"lots", "samples"} <= set(wb.sheetnames)
    assert [c.value for c in wb["data"][1]][:3] == [
        "sampleID", "storage.duration [d]", "storage.waterContent [%]"]
    assert "mass(a) [g]" in [c.value for c in wb["samples"][1]]
    plain = write_template(build_template_spec(properties=["density"], compounds=["a"]),
                           tmp_path / "plain.xlsx")
    assert not {"lots", "samples"} & set(openpyxl.load_workbook(plain).sheetnames)


def test_an_untouched_mides_template_reads_back(tmp_path):
    """Nothing the writer puts on a sheet may be read as an answer: the hint
    beside the compounds once sat in the pubChemID column."""
    pytest.importorskip("openpyxl")
    from fairfluids.ingest.tabular import build_template_spec, write_template
    from fairfluids.ingest.tabular.template import read_filled

    path = write_template(build_template_spec(properties=["density"], compounds=["a", "b"],
                                              mides=True), tmp_path / "t.xlsx")
    _, spec = read_filled(path)
    assert list(spec.compounds) == ["a", "b"]
    assert all(not c.model_dump(exclude_defaults=True) for c in spec.compounds.values())
    assert spec.samples == {}


def test_a_template_with_the_hint_in_the_pubchem_column_still_reads(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from fairfluids.ingest.tabular import build_template_spec, write_template
    from fairfluids.ingest.tabular.template import COMPOUND_HINT, read_filled

    path = write_template(build_template_spec(properties=["density"], compounds=["a"],
                                              mides=True), tmp_path / "old.xlsx")
    wb = openpyxl.load_workbook(path)
    head = [c.value for c in wb["compounds"][1]]
    wb["compounds"].cell(row=2, column=head.index("pubChemID") + 1, value=COMPOUND_HINT)
    wb.save(path)
    _, spec = read_filled(path)
    assert spec.compounds["a"].pubChemID is None


def test_a_template_holds_a_storage_study(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from fairfluids.ingest.tabular import build_template_spec, write_template
    from fairfluids.ingest.tabular.template import read_filled

    path = write_template(build_template_spec(properties=["water_activity"],
                                              compounds=["chcl", "gly"], mides=True),
                          tmp_path / "study.xlsx")
    wb = openpyxl.load_workbook(path)
    aw = next(c.value for c in wb["data"][1] if str(c.value).startswith("water_activity"))
    base = {"sampleID": "b1", "mole_fraction(chcl)": 0.33, "mole_fraction(gly)": 0.67,
            "temperature [K]": 298.15}
    _fill(wb["data"], [
        {**base, "storage.duration [d]": 1, aw: 0.009},
        {**base, "storage.duration [d]": 45, "storage.container": "open", aw: 0.042},
        {**base, "storage.duration [d]": 45, "storage.container": "closed", aw: 0.009},
        {**base, "storage.duration [d]": 45, "storage.container": "fridge",
         "storage.temperature [Cel]": 4, "phase": "crystallized",
         "storage.stabilityObservation": "needles"},
    ])
    wb.save(path)
    data, spec = read_filled(path)
    doc = json.loads(build_document(data, spec).model_dump_json(by_alias=True, exclude_none=True))
    assert validate(doc).ok()
    series = doc["dataset"][0]["series"]
    assert [s["sampleStorage"].get("container") for s in series] == [None, "open", "closed", "fridge"]
    assert [s["phase"] for s in series] == ["liquid"] * 3 + ["crystallized"]
    assert series[-1]["sampleStorage"]["temperature"] == 4
    assert series[-1]["sampleStorage"]["stabilityObservation"] == "needles"


def test_a_template_without_the_newer_columns_still_reads(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from fairfluids.ingest.tabular import build_template_spec, write_template
    from fairfluids.ingest.tabular.template import read_filled

    path = write_template(build_template_spec(properties=["density"], compounds=["a"],
                                              mides=True), tmp_path / "old.xlsx")
    wb = openpyxl.load_workbook(path)
    ws = wb["data"]
    for head in ("storage.container", "storage.temperature [Cel]",
                 "storage.stabilityObservation", "phase"):
        ws.delete_cols([c.value for c in ws[1]].index(head) + 1)
    wb.save(path)
    _, spec = read_filled(path)
    assert spec.columns["sampleID"].role == "sample" and not spec.by_role("phase")


# --- the PDF pipeline ------------------------------------------------------------------


def test_a_purity_statement_carries_its_lot_and_product_numbers():
    from fairfluids.mcp.assemble import _attach_lots

    doc = {"compound": [{"compoundID": "chcl"}]}
    lot_of = _attach_lots(doc, [{"compoundID": "chcl", "value": 99.0, "basis": "mass_fraction",
                                 "supplier": "Sigma-Aldrich", "source": "commercial",
                                 "productNumber": "C7017", "lotNumber": "BCBX1234"}])
    (lot,) = doc["compound"][0]["lot"]
    assert lot_of == {"chcl": lot["lotID"]}
    assert (lot["source"], lot["productNumber"], lot["lotNumber"]) == (
        "commercial", "C7017", "BCBX1234")


def test_fragment_units_become_unit_definitions():
    from fairfluids.mcp.assemble import _with_units

    assert _with_units({"duration": 2.0, "durationUnit": "d", "container": "vial"}) == {
        "duration": 2.0, "durationUnit": {"ucumCode": "d"}, "container": "vial"}


# -- measured water in a eutectic solvent --------------------------------------

WET = pd.DataFrame({
    "ratio": ["1:2", "1:2"], "w": [0.2, 0.4], "u": [0.002, 0.004], "T": [298.15, 298.15],
    "rho": [1.15, 1.10],
})
WET_SPEC = {
    "compounds": {
        "chcl": {"molecularFormula": "C5H14ClNO"}, "gly": {"molecularFormula": "C3H8O3"},
        "water": {"molecularFormula": "H2O"},
    },
    "water_basis": "water_included",
    "columns": {
        "ratio": {"role": "composition_ratio", "components": ["chcl", "gly"]},
        "w": {"role": "composition", "quantity": "mass_fraction", "compound": "water",
              "uncertainty": "u", "uncertainty_type": "standard"},
        "u": {"role": "uncertainty"},
        "T": {"role": "input", "quantity": "temperature", "unit": "K"},
        "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
    },
}


def test_the_uncertainty_of_the_water_reaches_every_mole_fraction():
    doc = _doc(WET_SPEC, WET)
    assert validate(doc).ok()
    m_des = (139.62 + 2 * 92.09) / 3  # g per mol of solvent molecules, 1:2
    for s, w, u in zip(doc["dataset"][0]["series"], WET["w"], WET["u"], strict=True):
        entry = {e["compoundID"]: e for c in s["condition"] if "composition" in c
                 for e in c["composition"]["entry"]}
        nw, nd = w / 18.015, (1 - w) / m_des
        assert entry["water"]["value"] == pytest.approx(nw / (nw + nd), rel=1e-3)
        dx = 1 / (18.015 * m_des) / (nw + nd) ** 2  # dx(water)/dw
        for compound, share in (("water", 1), ("chcl", 1 / 3), ("gly", 2 / 3)):
            got = entry[compound]["uncertainty"]
            assert got["value"] == pytest.approx(dx * u * share, rel=1e-3)
            assert got["source"] == "propagated from the mass_fraction of water"


def test_a_blank_water_content_is_refused_where_the_water_is_said_to_be_counted():
    rows = WET.assign(w=[0.2, None])
    with pytest.raises(TabularIngestError, match=r"'w' is blank in row\(s\) \[3\]"):
        _doc(WET_SPEC, rows)
    assert len(_doc(WET_SPEC, rows.fillna({"w": 0.0}))["dataset"]) >= 1


def test_a_blank_storage_state_is_left_out_of_the_series_description():
    _, (fresh, opened, *_rest) = _study()
    assert "vessel" not in fresh["description"] and "vessel=open" in opened["description"]


# -- the composition as mixed, next to the composition as measured ------------


def _mixed(**nominal):
    spec = copy.deepcopy(WET_SPEC)
    spec["columns"]["batch"] = {"role": "sample"}
    spec["samples"] = {"b1": {"preparation": {"nominalComposition": nominal}}}
    return _doc(spec, WET.iloc[:1].assign(batch="b1", w=0.21))


def test_a_sample_keeps_what_it_was_made_to_be_beside_what_it_was():
    doc = _mixed(ratio={"chcl": 1, "gly": 2}, type="mass_fraction", entry={"water": 0.2})
    assert validate(doc).ok()
    nominal = doc["sample"][0]["preparation"]["nominalComposition"]
    assert nominal["waterBasis"] == "nominal"
    stated = {e["compoundID"]: (e["sourceBasis"], e["sourceValue"]) for e in nominal["entry"]}
    assert stated == {"chcl": ("amount_ratio", 1), "gly": ("amount_ratio", 2), "water": ("mass_fraction", 0.2)}
    assert sum(e["value"] for e in nominal["entry"]) == pytest.approx(1)
    actual = next(c["composition"] for s in doc["dataset"][0]["series"] for c in s["condition"] if "composition" in c)
    assert actual["waterBasis"] == "water_included"
    assert next(e["sourceValue"] for e in actual["entry"] if e["compoundID"] == "water") == 0.21


def test_a_neat_solvent_has_no_water_in_its_nominal_composition():
    doc = _mixed(ratio={"chcl": 1, "gly": 2}, type="mass_fraction", entry={"water": 0})
    assert validate(doc).ok()
    entry = doc["sample"][0]["preparation"]["nominalComposition"]["entry"]
    assert {e["compoundID"]: round(e["value"], 4) for e in entry} == {"chcl": 0.3333, "gly": 0.6667}


@pytest.mark.parametrize("nominal, message", [
    ({}, "needs a `ratio`"),
    ({"ratio": {"chcl": 1, "urea": 2}}, "undeclared"),
    ({"ratio": {"chcl": 1, "gly": -2}}, "zero or positive"),
    ({"entry": {"chcl": 0.3, "gly": 0.6}}, "sum to 0.9"),
    ({"ratio": {"chcl": 1, "water": 2}, "type": "mass_fraction", "entry": {"water": 0.2}}, "also given as a fraction"),
])
def test_a_nominal_composition_must_make_sense(nominal, message):
    with pytest.raises((ValueError, TabularIngestError), match=message):
        _mixed(**nominal)


def test_the_validator_checks_the_nominal_composition():
    doc = _mixed(ratio={"chcl": 1, "gly": 2})
    nominal = doc["sample"][0]["preparation"]["nominalComposition"]
    nominal["waterBasis"] = "water_included"
    nominal["entry"][0]["compoundID"] = "elsewhere"
    codes = {i.code for i in validate(doc).errors()}
    assert {"CMP009", "CMP004"} <= codes


def test_the_settings_of_the_table_wide_method_reach_the_document():
    doc = _doc(_spec(method={"name": "Densimeter", "parameter": [{"name": "replicates", "value": "repeated readings", "numericValue": 3}]}))
    assert doc["method"][0]["parameter"][0]["numericValue"] == 3
