"""ThermoML export (Project 14): valid, deterministic, from document fields only."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

import fixtures_thermoml_v4 as v4
from fairfluids.export import thermoml_names
from fairfluids.export.thermoml import format_number, significant_digits, to_thermoml, validate
from fairfluids.export.thermoml_diff import read
from fairfluids.ingest.thermoml import ingest_thermoml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").glob("synthetic_*.xml"))
#: The ThermoML XSD is not shipped; point $FAIRFLUIDS_THERMOML_XSD at a copy.
_XSD = Path(os.environ.get("FAIRFLUIDS_THERMOML_XSD") or "ThermoML.xsd")


def _can_validate() -> bool:
    if not _XSD.is_file():
        return False
    try:
        import lxml  # noqa: F401
    except ImportError:
        return shutil.which("xmllint") is not None
    return True


needs_xsd = pytest.mark.skipif(
    not _can_validate(), reason="ThermoML XSD ($FAIRFLUIDS_THERMOML_XSD) or lxml/xmllint missing"
)


def _doc(path):
    logging.disable(logging.WARNING)
    try:
        doc, _ = ingest_thermoml(path, validate=False)
    finally:
        logging.disable(logging.NOTSET)
    return doc


@pytest.fixture
def base(tmp_path):
    p = tmp_path / "base.xml"
    p.write_text(v4.BASE_XML, encoding="utf-8")
    return p


# --- numbers -------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, digits, text, n",
    [
        (2.28, 4, "2.280", 4),  # reported digits keep the trailing zero
        (2.28, None, "2.28", 3),  # without, the float's own shortest form
        (1900.0, None, "1900", 4),  # integer zeros count as printed
        (0.023, None, "0.023", 2),
        (1e-05, None, "1e-05", 1),
        (101.325, None, "101.325", 6),
        (123456.0, 3, "1.23e+05", 3),
    ],
)
def test_format_number(value, digits, text, n):
    assert format_number(value, digits) == (text, n)


@pytest.mark.parametrize("text, n", [("0.1000", 4), ("965.40", 5), ("2373", 4), ("1.5e-3", 2)])
def test_significant_digits(text, n):
    assert significant_digits(text) == n


# --- validity and determinism --------------------------------------------------


@needs_xsd
def test_base_fixture_is_valid_thermoml():
    assert validate(v4.BASE_XML, _XSD) == []


@needs_xsd
@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_synthetic_examples_export_valid(path):
    xml, _ = to_thermoml(_doc(path))
    assert validate(xml, _XSD) == []


@needs_xsd
def test_base_export_valid(base):
    xml, _ = to_thermoml(_doc(base))
    assert validate(xml, _XSD) == []


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_export_is_deterministic(path, tmp_path):
    doc = _doc(path)
    a, _ = to_thermoml(doc)
    b, _ = to_thermoml(doc)
    # … and the same from the JSON file of the document
    j = tmp_path / "doc.json"
    j.write_text(doc.model_dump_json(by_alias=True, exclude_none=True), encoding="utf-8")
    c, _ = to_thermoml(j)
    assert a == b == c


def test_names_are_the_xsd_enumerations():
    # The generated table and the exporter's choices agree with each other.
    xml, _ = to_thermoml(_doc(EXAMPLES[1]))
    r = read(xml)
    names = {n for g in thermoml_names.PROPERTY_GROUPS.values() for n in g}
    vnames = {n for g in thermoml_names.VARIABLE_CATEGORIES.values() for n in g}
    assert all(p["name"] in names for d in r["datasets"] for p in d["props"])
    assert all(s["name"] in vnames for d in r["datasets"] for s in d["states"])


@needs_xsd
def test_name_table_is_current():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts/gen_thermoml_names.py"), "--xsd", str(_XSD), "--check"],
        capture_output=True, text=True,
    )
    assert out.returncode == 0, out.stderr


# --- what is written -------------------------------------------------------------


def test_base_export_content(base):
    xml, report = to_thermoml(_doc(base))
    r = read(xml)
    (ds,) = r["datasets"]
    assert [(p["name"], p["method"], p["method_tag"], p["phases"]) for p in ds["props"]] == [
        ("Mass density, kg/m3", "Vibrating tube method", "eMethodName", ["Liquid"])
    ]
    states = {(s["kind"], s["name"], s["compound"], s["value"]) for s in ds["states"]}
    assert states == {
        ("con", "Pressure, kPa", None, "101.325"),
        ("var", "Temperature, K", None, None),
        # composition, one entry per compound: ethanol as stated, water the
        # complement the document holds
        ("var", "Mole fraction", 2, None),
        ("var", "Mole fraction", 1, None),
    }
    rho = [row["props"][1] for row in ds["rows"]]
    assert sorted(p["v"] for p in rho) == ["939.87", "945.33", "965.4", "970.12"]
    assert all(p["unc"] == [
        ("PureOrMixtureData/NumValues/PropertyValue/CombinedUncertainty/nCombExpandUncertValue", "0.05")
    ] for p in rho)
    # the declaration: 95 % kept; the evaluation method is an XSD placeholder
    assert ("PureOrMixtureData/Property/CombinedUncertainty/nCombUncertLevOfConfid", "95") in ds["props"][0]["decls"]
    assert dict(report.placeholders) == {
        "PureOrMixtureData/Property/CombinedUncertainty/eCombUncertEvalMethod": 1
    }


def test_composition_uses_the_source_basis():
    # Sound-speed example: urea fixed by molality 1.0 / 2.0 mol/kg. The
    # document holds mole fractions plus the molality as provenance; the
    # export writes the molality back, not a mole fraction.
    xml, _ = to_thermoml(_doc(EXAMPLES[1]))
    r = read(xml)
    cons = sorted(
        (s["name"], s["compound"], s["value"])
        for d in r["datasets"] for s in d["states"] if s["kind"] == "con" and s["compound"]
    )
    urea = next(c["org"] for c in r["compounds"] if c["name"] == "urea")
    assert ("Molality, mol/kg", urea, "1") in cons
    assert ("Molality, mol/kg", urea, "2") in cons


def test_not_representable_is_counted(base):
    _, report = to_thermoml(_doc(base))
    nr = report.not_representable
    assert nr["compound.molecularWeight"] == 2
    assert nr["curation.extractionMethod"] == 1
    assert not any(k.startswith("@") or ".@" in k for k in nr)


def test_cli_export_thermoml(base, tmp_path):
    doc = tmp_path / "doc.json"
    doc.write_text(_doc(base).model_dump_json(by_alias=True, exclude_none=True), encoding="utf-8")
    out = tmp_path / "out.xml"
    from fairfluids.cli import main

    args = ["export", "thermoml", str(doc), "-o", str(out)]
    if _can_validate():
        args += ["--validate", "--xsd", str(_XSD)]
    assert main(args) == 0
    assert out.read_bytes() == to_thermoml(json.loads(doc.read_text()))[0]


# --- water activity --------------------------------------------------------------


def _with_water_activity(path) -> dict:
    doc = _doc(path).model_dump(mode="json", by_alias=True, exclude_none=True)
    space = doc["stateSpace"][0]
    space["outputProperty"] = space["outputProperty"][:1]
    dim = space["outputProperty"][0]
    dim.update(quantity="water_activity", unit={"ucumCode": "1"})
    dim.pop("appliesTo", None)
    for series in doc["dataset"][0]["series"]:
        for point in series["datapoint"]:
            point["outputValue"] = [
                {"dimensionID": dim["dimensionID"], "value": 0.42} for v in point["outputValue"][:1]
            ]
    doc["dataset"] = doc["dataset"][:1]
    return doc


def test_water_activity_is_the_activity_of_water(base, tmp_path):
    doc = _with_water_activity(base)
    xml, report = to_thermoml(doc)
    ns = {"t": v4.NS}
    root = ET.fromstring(xml)
    prop = root.find("t:PureOrMixtureData/t:Property", ns)
    assert prop.findtext(".//t:ePropName", namespaces=ns) == "(Relative) activity"
    assert prop.findtext("t:eStandardState", namespaces=ns) == "Pure compound"
    water = next(c for c in root.findall("t:Compound", ns)
                 if c.findtext("t:sCommonName", namespaces=ns) == "water")
    org = "t:RegNum/t:nOrgNum"
    assert prop.findtext(f"t:Property-MethodID/{org}", namespaces=ns) == water.findtext(
        org, namespaces=ns)
    assert {v.text for v in root.iter(f"{{{v4.NS}}}nPropValue")} == {"0.42"}
    assert not [k for k in report.skipped if "water_activity" in k[1]]

    path = tmp_path / "aw.xml"
    path.write_bytes(xml)
    back = _doc(path).model_dump(mode="json", by_alias=True, exclude_none=True)
    (dim,) = back["stateSpace"][0]["outputProperty"]
    assert (dim["quantity"], dim["appliesTo"]) == ("activity", "water")


@needs_xsd
def test_water_activity_exports_valid(base):
    doc = _with_water_activity(base)
    for series in doc["dataset"][0]["series"]:  # with the uncertainty elements after it
        for point in series["datapoint"]:
            point["outputValue"][0]["uncertainty"] = {
                "value": 0.003, "type": "combined_standard_uncertainty"}
    xml, _ = to_thermoml(doc)
    assert b"eStandardState" in xml and b"CombinedUncertainty" in xml
    assert validate(xml, _XSD) == []


def test_water_activity_needs_water_in_the_mixture(base):
    doc = _with_water_activity(base)
    for c in doc["compound"]:
        if c["compoundID"] == "water":  # the same fluid, but nothing says it is water
            for k in ("standardInChIKey", "standardInChI", "casNumber", "molecularFormula"):
                c.pop(k, None)
    _, report = to_thermoml(doc)
    assert report.skipped[("outputDimension", "water_not_a_component")] == 1
