"""ThermoML → FAIRFluids → ThermoML: the exact loss list of known files.

A regression in the ingest, the exporter or the comparator changes these
lists, so it shows up here as a failure — the budget numbers of the corpus
run are only as good as this. Each list is derived by hand in the comment
above it.
"""

from __future__ import annotations

import inspect
import logging
import re
from collections import Counter
from pathlib import Path

import pytest

import fixtures_thermoml_v4 as v4
from fairfluids.export.thermoml_roundtrip import (
    ELEMENT_TABLE,
    element_class,
    loss_list,
    roundtrip_file,
)
from fairfluids.ingest.thermoml import parser

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
P = "PureOrMixtureData"


@pytest.fixture(autouse=True)
def _quiet():
    logging.disable(logging.WARNING)
    yield
    logging.disable(logging.NOTSET)


def extras(rec) -> list[tuple]:
    out: Counter = Counter()
    for _level, kind, xpath, status, *_rest, n in rec["counts"]:
        if status == "extra":
            out[(kind, xpath)] += n
    return sorted(k + (n,) for k, n in out.items())


def test_base_fixture_loss_list(tmp_path):
    p = tmp_path / "base.xml"
    p.write_text(v4.BASE_XML, encoding="utf-8")
    rec = roundtrip_file(p)
    # - x = 0.1000 / 0.2000 (4 digits) come back as 0.1 / 0.2: four nVarDigits
    #   lost, and 965.40 as 965.4: one nPropDigits — the parser never reads
    #   digit counts although DimensionValue.reportedDigits exists (a);
    # - the composition variable's eVarPhase is read but only kept for
    #   phase-resolved compositions (b, the IngestReport does not say);
    # - eCombUncertEvalMethod has no place in the schema; the export writes an
    #   XSD-required placeholder, which is never credited (e).
    assert loss_list(rec) == [
        ("context", "digits", f"{P}/NumValues/PropertyValue/nPropDigits", "a", "not_read", 1),
        ("context", "digits", f"{P}/NumValues/VariableValue/nVarDigits", "a", "not_read", 4),
        ("context", "state_phase", f"{P}/Variable/VarPhaseID/eVarPhase", "b", "unreported", 1),
        ("context", "unc_decl", f"{P}/Property/CombinedUncertainty/eCombUncertEvalMethod",
         "e", "xsd_placeholder", 1),
    ]
    # The water complement the document holds: one variable, four values.
    assert extras(rec) == [
        ("state", f"{P}/Variable/VariableID/VariableType/eComponentComposition", 1),
        ("state_value", f"{P}/NumValues/VariableValue/nVarValue", 4),
    ]


def test_density_example_loss_list():
    rec = roundtrip_file(EX / "synthetic_water_urea_density.xml")
    # Nothing lost. Added: PhaseID and ePresentation, which the (pre-4.0
    # style) source omits and the XSD requires, one per dataset; and the water
    # complement of x(urea) in dataset 2 (27 rows).
    assert loss_list(rec) == []
    assert extras(rec) == [
        ("dataset_info", f"{P}/PhaseID/ePhase", 2),
        ("presentation", f"{P}/Property/ePresentation", 2),
        ("state", f"{P}/Variable/VariableID/VariableType/eComponentComposition", 1),
        ("state_value", f"{P}/NumValues/VariableValue/nVarValue", 27),
    ]


def test_sound_speed_example_loss_list():
    rec = roundtrip_file(EX / "synthetic_water_urea_sound_speed.xml")
    # The <Solvent> of datasets 2 and 3 is read (it steers the composition
    # resolver) but Component.role is never written: (b). The molalities come
    # back as molalities; the water complement is a constraint in each.
    assert loss_list(rec) == [
        ("context", "dataset_info", f"{P}/Solvent/RegNum/nOrgNum", "b", "solvent_role_not_stored", 2),
    ]
    assert extras(rec) == [
        ("dataset_info", f"{P}/PhaseID/ePhase", 3),
        ("presentation", f"{P}/Property/ePresentation", 3),
        ("state", f"{P}/Constraint/ConstraintID/ConstraintType/eComponentComposition", 2),
        ("state_value", f"{P}/Constraint/nConstraintValue", 2),
    ]


def test_dropped_dataset_is_class_b_with_the_report_reason(tmp_path):
    # A process-state composition ("Initial mole fraction of solute") is out of
    # scope: the ingest disregards the dataset and says so.
    xml = v4.BASE_XML.replace(
        "<eComponentComposition>Mole fraction</eComponentComposition>",
        "<eComponentComposition>Initial mole fraction of solute</eComponentComposition>",
    )
    p = tmp_path / "x.xml"
    p.write_text(xml, encoding="utf-8")
    rec = roundtrip_file(p)
    core = {(k, c, r) for lv, k, _x, c, r, _n in loss_list(rec) if lv == "core"}
    assert core == {
        ("dataset", "b", "out_of_scope_composition"),
        ("component", "b", "out_of_scope_composition"),
        ("property", "b", "out_of_scope_composition"),
        ("state", "b", "out_of_scope_composition"),
        ("state_value", "b", "out_of_scope_composition"),
        ("prop_value", "b", "out_of_scope_composition"),
    }


def test_unread_element_is_class_a(tmp_path):
    # Sample purity: the schema has ComponentPurity, the parser never looks.
    xml = v4.BASE_XML.replace(
        "<sFormulaMolec>H2O</sFormulaMolec></Compound>",
        "<sFormulaMolec>H2O</sFormulaMolec><Sample><nSampleNm>1</nSampleNm><purity><nStep>1</nStep>"
        "<nPurityMass>99.9</nPurityMass><nPurityMassDigits>3</nPurityMassDigits></purity>"
        "</Sample></Compound>",
    )
    p = tmp_path / "x.xml"
    p.write_text(xml, encoding="utf-8")
    sample = [x for x in loss_list(roundtrip_file(p)) if x[1] == "sample"]
    assert sample == [
        ("context", "sample", "Compound/Sample/nSampleNm", "e", "no_schema_slot", 1),
        ("context", "sample", "Compound/Sample/purity/nPurityMass", "a", "not_read", 1),
        ("context", "sample", "Compound/Sample/purity/nPurityMassDigits", "e", "no_schema_slot", 1),
        ("context", "sample", "Compound/Sample/purity/nStep", "e", "no_schema_slot", 1),
    ]


# --- the static table against the parser --------------------------------------------


def test_every_element_the_table_says_is_read_appears_in_the_parser():
    """A drift guard: an element marked "read" must be named in parser.py."""
    src = inspect.getsource(parser)
    for pattern, read_, _slot in ELEMENT_TABLE:
        if not read_:
            continue
        leaf = pattern.split("#", 1)[0].rsplit("/", 1)[-1]
        if leaf == "*" or leaf in ("Compound", P):
            continue
        assert re.search(rf'["\'/]{re.escape(leaf)}["\')/]', src) or f'_t("{leaf}")' in src, leaf


def test_parser_tags_outside_the_xsd_are_not_counted_as_read():
    # The parser asks for nPubChemCID and RegNum/sCASRegNum; ThermoML 4.0 names
    # them nPubChemID and RegNum/nCASRNum. Until that is fixed they are (a).
    assert element_class("Compound/nPubChemID") == (False, True)
    assert element_class("Compound/RegNum/nCASRNum") == (False, True)
    src = inspect.getsource(parser)
    assert "nPubChemCID" in src and "sCASRegNum" in src
