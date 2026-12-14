"""Phase 3 of Project 10: the ThermoML ingest writes v3.3 documents.

Each test pins one gap the audit found in the ingest, not just in the schema:
a dropped measurement-parameter axis, a composition coordinate missing from
the signature, series-local datapoint ids, and an expanded uncertainty
relabelled as a standard one.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest
from tests.fixtures_thermoml import Dataset, Term, write_thermoml

from fairfluids.core.version import (
    SCHEMA_VERSION,
    UnsupportedDocumentVersion,
    check_document_version,
)
from fairfluids.ingest.thermoml import from_thermoml
from fairfluids.ingest.thermoml.builder import _uncertainty
from fairfluids.ingest.thermoml.parser import _extract_prop_uncertainty, parse
from fairfluids.validation import validate
from fairfluids.viz import to_dataframe

IDENTIFIER = re.compile(r"^[a-z][a-z0-9_-]*$")

_WATER_UREA = [(1, "water", "H2O"), (2, "urea", "CH4N2O")]


def _binary_mixture(tmp_path):
    """A fixed-composition T-scan over two mole fractions, plus a wavelength
    constraint — the ThermoML shape that lost both its composition axes and
    its measurement parameter before v3.3."""
    ds = Dataset(
        components=[1, 2],
        variables=[Term("Temperature, K"), Term("Mole fraction", reg=2)],
        constraints=[("Wavelength, nm", None, 589.3)],
        rows=[([298.15, 0.2], 1050.0), ([308.15, 0.2], 1045.0), ([298.15, 0.4], 1080.0)],
    )
    return from_thermoml(write_thermoml(tmp_path / "t.xml", _WATER_UREA, [ds]))


def test_document_declares_v33(tmp_path):
    assert _binary_mixture(tmp_path).version == SCHEMA_VERSION


def test_measurement_parameter_keeps_its_axis(tmp_path):
    """A wavelength constraint used to hit the 'no QuantityKind mapping'
    fallback and was dropped with a warning (audit #1)."""
    doc = _binary_mixture(tmp_path)
    dims = {
        d.dimensionID: d for ss in doc.stateSpace for d in ss.inputParameter
    }
    wavelength = [d for d in dims.values() if d.quantity.value == "wavelength"]
    assert len(wavelength) == 1
    assert wavelength[0].unit.ucumCode == "nm"

    # fixed per series and bound to that axis, so SS007 is satisfied
    bound = [
        c
        for ds in doc.dataset
        for s in ds.series
        for c in s.condition
        if c.dimensionID == wavelength[0].dimensionID
    ]
    assert bound and bound[0].value == pytest.approx(589.3)


def test_composition_coordinates_are_declared_and_bound(tmp_path):
    """D1: every fixed composition entry names the axis it belongs to, so the
    input vector assembles by ID join instead of quantity matching."""
    doc = _binary_mixture(tmp_path)
    axes = {
        d.dimensionID: d
        for ss in doc.stateSpace
        for d in ss.inputParameter
        if d.quantity.value == "mole_fraction"
    }
    assert set(axes) == {"x_water", "x_urea"}
    assert {d.appliesTo for d in axes.values()} == {"water", "urea"}

    entries = [
        e
        for ds in doc.dataset
        for s in ds.series
        for c in s.condition
        if c.composition
        for e in c.composition.entry
    ]
    assert entries, "the fixture has fixed compositions"
    assert all(e.dimensionID in axes for e in entries)
    # the axis a compound is bound to is the axis declared for that compound
    assert all(axes[e.dimensionID].appliesTo == e.compoundID for e in entries)


def test_axis_indices_stay_contiguous(tmp_path):
    """Composition axes continue the input group's numbering (SS003)."""
    doc = _binary_mixture(tmp_path)
    for ss in doc.stateSpace:
        idx = sorted(d.axisIndex for d in ss.inputParameter)
        assert idx == list(range(len(idx)))


def test_datapoint_ids_are_document_unique_and_pattern_valid(tmp_path):
    """D2: ``<dataset_number>_dp_<i>`` was series-local *and* started with a
    digit, which the Identifier pattern forbids."""
    doc = _binary_mixture(tmp_path)
    ids = [dp.datapointID for ds in doc.dataset for s in ds.series for dp in s.datapoint]
    assert len(ids) == len(set(ids)) > 1
    assert all(IDENTIFIER.match(i) for i in ids)
    series_ids = {s.seriesID for ds in doc.dataset for s in ds.series}
    assert any(i.startswith(f"{sid}_p") for sid in series_ids for i in ids)


def test_ingested_document_validates_and_tabulates(tmp_path):
    doc = _binary_mixture(tmp_path)
    report = validate(doc)
    assert report.ok(), [i.to_dict() for i in report.errors()]
    # no migration warning: the composition coordinates are in the signature
    assert "CMP007" not in {i.code for i in report}
    assert len(to_dataframe(doc)) == 3


# ---------------------------------------------------------------------------
# D7 — uncertainty fidelity
# ---------------------------------------------------------------------------


def _prop_value(xml: str) -> ET.Element:
    return ET.fromstring(xml.replace("<PropertyValue>", '<PropertyValue xmlns="http://www.iupac.org/namespaces/ThermoML">', 1))


def test_parser_keeps_the_uncertainty_kind_and_prefers_the_standard_value():
    """The two magnitudes are not interchangeable: combined *standard* is
    k = 1, combined *expanded* is k·u_c."""
    expanded = _prop_value(
        "<PropertyValue><nPropNumber>1</nPropNumber><nPropValue>1.0</nPropValue>"
        "<CombinedUncertainty><nCombUncertAssessNum>1</nCombUncertAssessNum>"
        "<nCombExpandUncertValue>0.084</nCombExpandUncertValue></CombinedUncertainty>"
        "</PropertyValue>"
    )
    assert _extract_prop_uncertainty(expanded) == (0.084, "combined_expanded", 1)

    both = _prop_value(
        "<PropertyValue><nPropNumber>1</nPropNumber><nPropValue>1.0</nPropValue>"
        "<CombinedUncertainty><nCombUncertAssessNum>2</nCombUncertAssessNum>"
        "<nCombStdUncertValue>0.042</nCombStdUncertValue>"
        "<nCombExpandUncertValue>0.084</nCombExpandUncertValue></CombinedUncertainty>"
        "</PropertyValue>"
    )
    assert _extract_prop_uncertainty(both) == (0.042, "combined_standard", 2)


class _Decl:
    def __init__(self, level=None, method=None):
        self.level_of_confidence = level
        self.eval_method = method


def test_expanded_uncertainty_with_level_of_confidence_becomes_an_interval():
    """ThermoML states the coverage on the *Property* (nCombUncertLevOfConfid);
    reading only the per-value magnitude turned a 95 % expanded uncertainty
    into a k = 1 standard uncertainty (audit #4)."""
    u = _uncertainty(0.084, "combined_expanded", _Decl(95.0, "Propagation"))
    assert u.type.value == "confidence_interval"
    assert u.coverageProbability == pytest.approx(0.95)
    assert "95" in u.source and "Propagation" in u.source


def test_expanded_without_a_stated_coverage_is_not_relabelled():
    """Nothing is invented: with no k and no p the value stays typed as
    expanded and the gap is recorded."""
    u = _uncertainty(0.084, "combined_expanded", _Decl())
    assert u.type.value == "expanded_uncertainty"
    assert u.coverageFactor is None
    assert "no coverage factor" in u.source


def test_standard_uncertainties_keep_their_type():
    assert _uncertainty(0.01, "combined_standard").type.value == (
        "combined_standard_uncertainty"
    )
    assert _uncertainty(0.01, "standard").type.value == "standard_uncertainty"
    assert _uncertainty(None, "standard") is None


def test_property_level_declaration_reaches_every_value(tmp_path):
    """End-to-end: the declaration is parsed once per Property and matched to
    each value by assessment number."""
    xml = (
        '<?xml version="1.0"?>'
        '<DataReport xmlns="http://www.iupac.org/namespaces/ThermoML">'
        "<Citation><sTitle>T</sTitle><sDOI>10.0000/u</sDOI></Citation>"
        "<Compound><RegNum><nOrgNum>1</nOrgNum></RegNum>"
        "<sCommonName>water</sCommonName></Compound>"
        "<PureOrMixtureData><nPureOrMixtureDataNumber>1</nPureOrMixtureDataNumber>"
        "<Component><RegNum><nOrgNum>1</nOrgNum></RegNum></Component>"
        "<Property><nPropNumber>1</nPropNumber><Property-MethodID><PropertyGroup>"
        "<VolumetricProp><ePropName>Mass density, kg/m3</ePropName>"
        "<sMethodName>Test</sMethodName></VolumetricProp></PropertyGroup>"
        "</Property-MethodID>"
        "<CombinedUncertainty><nCombUncertAssessNum>1</nCombUncertAssessNum>"
        "<eCombUncertEvalMethod>Propagation of evaluated standard uncertainties"
        "</eCombUncertEvalMethod>"
        "<nCombUncertLevOfConfid>95</nCombUncertLevOfConfid></CombinedUncertainty>"
        "</Property>"
        "<Variable><nVarNumber>1</nVarNumber><VariableID><VariableType>"
        "<eTemperature>Temperature, K</eTemperature></VariableType></VariableID></Variable>"
        "<NumValues><VariableValue><nVarNumber>1</nVarNumber>"
        "<nVarValue>298.15</nVarValue></VariableValue>"
        "<PropertyValue><nPropNumber>1</nPropNumber><nPropValue>997.0</nPropValue>"
        "<CombinedUncertainty><nCombUncertAssessNum>1</nCombUncertAssessNum>"
        "<nCombExpandUncertValue>0.5</nCombExpandUncertValue></CombinedUncertainty>"
        "</PropertyValue></NumValues>"
        "</PureOrMixtureData></DataReport>"
    )
    path = tmp_path / "u.xml"
    path.write_text(xml, encoding="utf-8")

    raw = parse(path)
    decl = raw.datasets[0].properties[0].uncertainty_declaration
    assert len(decl) == 1 and decl[0].level_of_confidence == 95.0

    doc = from_thermoml(path)
    u = doc.dataset[0].series[0].datapoint[0].outputValue[0].uncertainty
    assert u.type.value == "confidence_interval"
    assert u.coverageProbability == pytest.approx(0.95)


# ---------------------------------------------------------------------------
# D13 — the loader cutover
# ---------------------------------------------------------------------------


def test_loaders_refuse_pre_v33_documents():
    with pytest.raises(UnsupportedDocumentVersion) as exc:
        check_document_version({"version": "3.2"})
    assert "3.3" in str(exc.value) and "re-ingest" in str(exc.value).lower()

    with pytest.raises(UnsupportedDocumentVersion):
        to_dataframe({"version": "3.2.1", "dataset": []})


def test_missing_version_is_accepted():
    """Document metadata stays optional so incrementally built documents
    (authoring UI, PDF extraction) remain serializable mid-construction."""
    check_document_version({})
    check_document_version({"version": None})
    check_document_version({"version": "1.0"})
    check_document_version({"version": "2.0"})


def test_the_released_schema_is_1_0():
    assert SCHEMA_VERSION == "1.0"


@pytest.mark.parametrize("draft", ["3.3", "3.4", "3.4.0"])
def test_the_drafts_3_3_and_3_4_read_as_1_0(draft):
    """Documents of the unreleased drafts exist locally (workspaces, graph)."""
    check_document_version({"version": draft})


@pytest.mark.parametrize(
    "doc",
    [
        {"version": {"versionMajor": 0, "versionMinor": 1}},
        {"version": "0.1"},
        {"fluid": [], "compound": []},
    ],
    ids=["version-object", "version-0.1", "no-version-but-fluid"],
)
def test_a_fairfluids_0x_document_is_refused(doc):
    with pytest.raises(UnsupportedDocumentVersion, match="FAIRFluids 0.x"):
        check_document_version(doc)
