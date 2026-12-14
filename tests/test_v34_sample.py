"""v3.4: the sample as its own entity, purity on the chemical lot.

Covers what the ThermoML round trip does not: the validator rules for the new
references (REF007) and percentages (SMP001), the duplicate check for lots,
the refusal of documents that still carry ``Series.preparation``, and the
exporter's account of series that used different lots of one compound.
"""

from __future__ import annotations

import copy
from xml.etree import ElementTree as ET

import pytest

import fixtures_thermoml_v4 as v4
from fairfluids.core.version import UnsupportedDocumentVersion, check_document_version
from fairfluids.export.thermoml import to_thermoml
from fairfluids.ingest.thermoml import ingest_thermoml
from fairfluids.validation import validate
from test_thermoml_roundtrip import _with_lots


@pytest.fixture
def doc(tmp_path) -> dict:
    d, _ = ingest_thermoml(_with_lots(tmp_path))
    out = d.model_dump(mode="json", by_alias=True, exclude_none=True)
    assert validate(out).ok()
    return out


def _codes(doc: dict, code: str) -> list[str]:
    return [i.path for i in validate(doc) if i.code == code]


def _water(doc: dict) -> dict:
    return next(c for c in doc["compound"] if c["compoundID"] == "water")


# --- REF007 / REF001 ---------------------------------------------------------


def test_a_series_must_name_an_existing_sample(doc):
    doc["dataset"][0]["series"][0]["sampleID"] = "nowhere"
    assert _codes(doc, "REF007") == ["/dataset/0/series/0/sampleID"]


def test_a_preparation_must_name_existing_lots(doc):
    doc["sample"][0]["preparation"]["sourceLot"] = ["no_such_lot"]
    assert _codes(doc, "REF007") == ["/sample/0/preparation/sourceLot/0"]


def test_a_preparation_names_at_most_one_lot_per_compound(doc):
    lots = [lot["lotID"] for lot in _water(doc)["lot"]]
    doc["sample"][0]["preparation"]["sourceLot"] = lots
    assert _codes(doc, "REF007") == ["/sample/0/preparation/sourceLot/1"]


def test_lot_ids_are_unique_across_compounds(doc):
    ethanol = next(c for c in doc["compound"] if c["compoundID"] == "ethanol")
    ethanol["lot"] = [copy.deepcopy(_water(doc)["lot"][0])]
    dupes = [i for i in validate(doc) if i.code == "REF001"]
    assert len(dupes) == 1 and dupes[0].context["scope"] == "lot"


def test_sample_ids_are_unique(doc):
    doc["sample"].append(copy.deepcopy(doc["sample"][0]))
    dupes = [i for i in validate(doc) if i.code == "REF001"]
    assert len(dupes) == 1 and dupes[0].context["scope"] == "sample"


# --- SMP001 -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "flagged"),
    [
        ("purity", 0.0, True),      # purity is in (0, 100]
        ("purity", 100.0, False),
        ("purity", 100.5, True),
        ("waterMassPercent", 0.0, False),  # contents are in [0, 100]
        ("waterMassPercent", -0.1, True),
        ("halideMolePercent", 101.0, True),
    ],
)
def test_purification_values_are_percentages(doc, field, value, flagged):
    _water(doc)["lot"][0]["step"][0][field] = value
    paths = _codes(doc, "SMP001")
    assert paths == ([f"/compound/{doc['compound'].index(_water(doc))}/lot/0/step/0/{field}"]
                     if flagged else [])


# --- reading old documents ----------------------------------------------------


def test_a_document_with_an_inline_preparation_is_refused():
    old = {"version": "3.3", "dataset": [{"series": [{"preparation": {"method": "x"}}]}]}
    with pytest.raises(UnsupportedDocumentVersion, match="Series.preparation"):
        check_document_version(old)


@pytest.mark.parametrize("old_name", ["inputDimension", "outputDimension"])
def test_a_state_space_with_pre_v34_axis_names_is_refused(old_name):
    old = {"version": "3.4", "stateSpace": [{"stateSpaceID": "ss", old_name: []}]}
    with pytest.raises(UnsupportedDocumentVersion, match="inputParameter/outputProperty"):
        check_document_version(old)


def test_a_v33_document_without_inline_preparation_still_reads():
    check_document_version({"version": "3.3", "dataset": [{"series": [{"seriesID": "s"}]}]})


def test_the_refusal_of_an_old_draft_names_what_is_read():
    with pytest.raises(UnsupportedDocumentVersion, match=r"FAIRFluids 1\.0 and the drafts 3\.3 and 3\.4"):
        check_document_version({"version": "3.2"})


# --- export -------------------------------------------------------------------


def test_series_on_different_lots_of_one_compound_are_reported(doc):
    first, second = (lot["lotID"] for lot in _water(doc)["lot"])
    samples = {s["sampleID"]: s for s in doc["sample"]}
    series = doc["dataset"][0]["series"]
    assert len(series) >= 2
    samples[series[0]["sampleID"]]["preparation"]["sourceLot"] = [first]
    samples[series[1]["sampleID"]]["preparation"]["sourceLot"] = [second]

    xml, report = to_thermoml(doc)
    assert report.skipped[("dataset.component", "series_use_different_lots")] == 1
    # ThermoML holds one lot per component and dataset: the first one used.
    ns = {"t": v4.NS}
    root = ET.fromstring(xml)
    water_component = root.find("t:PureOrMixtureData/t:Component", ns)
    assert water_component.findtext("t:nSampleNm", namespaces=ns) == "1"


def test_the_lot_source_vocabulary_covers_the_xsd():
    from fairfluids.export import thermoml_names as names
    from fairfluids.ingest.thermoml import vocab

    assert set(vocab.SAMPLE_SOURCE) == set(names.SAMPLE_SOURCES)
    assert set(vocab.SAMPLE_STATUS) == set(names.SAMPLE_STATUSES)


def test_the_fixture_has_two_series_on_one_lot():
    # Guard for the tests above: the fixture's dataset spans two compositions.
    assert v4.BASE_XML.count("<NumValues>") >= 2


def test_a_lost_digit_count_is_not_counted_again_as_a_changed_lot_reference(tmp_path):
    """Two lots alike but for nothing; the digit count of the purity (4 for
    99.9) has no slot, so it is lost once (e), not once more as a changed
    reference (c). Found in j.fluid.2016.02.037."""
    from fairfluids.export.thermoml_roundtrip import loss_list, roundtrip_file

    lot = (
        "<Sample><nSampleNm>{n}</nSampleNm><eSource>Commercial source</eSource>"
        "<purity><nStep>1</nStep><nPurityMass>99.9</nPurityMass>"
        "<nPurityMassDigits>4</nPurityMassDigits></purity></Sample>"
    )
    xml = v4.BASE_XML.replace(
        "<sFormulaMolec>H2O</sFormulaMolec></Compound>",
        f"<sFormulaMolec>H2O</sFormulaMolec>{lot.format(n=1)}{lot.format(n=2)}</Compound>",
    ).replace(
        "<Component><RegNum><nOrgNum>1</nOrgNum></RegNum></Component>",
        "<Component><RegNum><nOrgNum>1</nOrgNum></RegNum><nSampleNm>2</nSampleNm></Component>",
    )
    p = tmp_path / "alike.xml"
    p.write_text(xml, encoding="utf-8")
    lost = {(x[2], x[3], x[4]) for x in loss_list(roundtrip_file(p)) if x[1] in ("sample", "sample_link")}
    assert lost == {("Compound/Sample/purity/nPurityMassDigits", "e", "no_schema_slot")}


# --- MIDES fields (REF008 / SMP002) --------------------------------------------


def _mides(doc: dict) -> dict:
    """The fixture with a fresh batch, its weighing, and one recovered cycle."""
    lot = _water(doc)["lot"][1]["lotID"]
    method = doc["method"][0]["methodID"]
    fresh, reused = doc["sample"][0], doc["sample"][1]
    fresh.update(preparedAt="2026-03-14T10:30", reuseCycle=0)
    fresh["preparation"].update(
        weighing=[{"lotID": lot, "mass": 1.2345, "massUnit": {"ucumCode": "g"},
                   "balanceResolution": 0.0001}],
        waterContentMethodID=method,
    )
    reused.update(preparedAt="2026-03-20", derivedFrom=fresh["sampleID"], reuseCycle=1,
                  recoveryMethod="product extracted with ethyl acetate; vacuum-dried 2 h at 333 K",
                  recoveredFraction=0.92)
    doc["dataset"][0]["series"][0]["sampleStorage"] = {"waterContentMethodID": method}
    _water(doc)["lot"][1].update(productNumber="W4502", lotNumber="SHBK1234")
    return doc


def test_a_complete_mides_sample_validates(doc):
    report = validate(_mides(doc))
    assert report.ok(), [(i.code, i.path, i.message) for i in report if i.severity.name == "ERROR"]


def test_derived_from_must_resolve_and_must_not_loop(doc):
    doc = _mides(doc)
    doc["sample"][1]["derivedFrom"] = "nowhere"
    assert _codes(doc, "REF008") == ["/sample/1/derivedFrom"]
    doc["sample"][1]["derivedFrom"] = doc["sample"][0]["sampleID"]
    doc["sample"][0]["derivedFrom"] = doc["sample"][1]["sampleID"]
    assert sorted(_codes(doc, "REF008")) == ["/sample/0/derivedFrom", "/sample/1/derivedFrom"]


def test_a_weighed_lot_must_be_a_source_lot_and_weighed_once(doc):
    doc = _mides(doc)
    weighing = doc["sample"][0]["preparation"]["weighing"]
    weighing.append(dict(weighing[0]))
    assert _codes(doc, "REF008") == ["/sample/0/preparation/weighing/1/lotID"]
    weighing[1]["lotID"] = _water(doc)["lot"][0]["lotID"]  # a lot not mixed in
    assert _codes(doc, "REF008") == ["/sample/0/preparation/weighing/1/lotID"]


def test_water_content_methods_must_resolve(doc):
    doc = _mides(doc)
    doc["sample"][0]["preparation"]["waterContentMethodID"] = "kf"
    doc["dataset"][0]["series"][0]["sampleStorage"]["waterContentMethodID"] = "kf"
    assert sorted(_codes(doc, "REF008")) == [
        "/dataset/0/series/0/sampleStorage/waterContentMethodID",
        "/sample/0/preparation/waterContentMethodID",
    ]


@pytest.mark.parametrize(
    ("where", "field", "value"),
    [
        ("sample", "preparedAt", "14.03.2026"),
        ("sample", "reuseCycle", -1),
        ("sample", "recoveredFraction", 0.0),
        ("sample", "recoveredFraction", 1.2),
        ("weighing", "mass", 0.0),
        ("weighing", "balanceResolution", -0.001),
    ],
)
def test_sample_values_are_in_range(doc, where, field, value):
    doc = _mides(doc)
    target = doc["sample"][0] if where == "sample" else doc["sample"][0]["preparation"]["weighing"][0]
    target[field] = value
    path = "/sample/0/" + ("" if where == "sample" else "preparation/weighing/0/") + field
    assert _codes(doc, "SMP002") == [path]


def test_mides_fields_do_not_reach_thermoml_and_say_so(doc):
    """ThermoML has no place for them: the export leaves them out and lists
    them as not representable instead of dropping them silently."""
    _, report = to_thermoml(_mides(doc))
    lost = set(report.not_representable)
    assert {"sample.preparedAt", "sample.derivedFrom", "sample.reuseCycle",
            "sample.preparation.weighing.mass", "compound.lot.lotNumber"} <= lost
