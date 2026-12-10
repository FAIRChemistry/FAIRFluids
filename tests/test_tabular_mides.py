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
              "storage.container": "glass vial", "storage.atmosphere": "N2",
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
