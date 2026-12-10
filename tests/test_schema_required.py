"""Mandatory fields: Pydantic (construction) and STR001 (dict) must agree.

The schema marks a small set of structurally-required fields in
``specifications/model3.3.md`` (md-models' ``__bold__`` syntax). Pydantic
enforces them for documents built through the model; STR001 enforces the same
set for foreign JSON, reading it off the generated model so the two cannot
drift apart.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from fairfluids.core.lib import (
    Composition,
    CompositionEntry,
    Compound,
    Condition,
    DataPoint,
    DataSet,
    Derivation,
    Dimension,
    DimensionValue,
    FAIRFluidsDocument,
    FittedModel,
    FittedParameter,
    Method,
    ModelVariable,
    MolarBasisConstituent,
    StateSpace,
    System,
    UncertaintyComponent,
    UnitDefinition,
)
from fairfluids.validation import validate
from fairfluids.validation.rules.structure import required_fields

# The intended contract, stated independently of the generated model so a
# careless spec edit shows up here.
EXPECTED = {
    "Compound": {"compoundID"},
    "System": {"systemID"},
    "Component": {"compoundID"},
    "StateSpace": {"stateSpaceID"},
    "Dimension": {"dimensionID", "quantity", "unit"},
    "DataSet": {"datasetID", "systemID", "stateSpaceID"},
    "Series": {"seriesID"},
    "Condition": {"conditionID"},
    "Composition": {"type"},
    "CompositionEntry": {"compoundID", "value"},
    "DataPoint": {"datapointID"},
    "DimensionValue": {"dimensionID", "value"},
    "Method": {"methodID"},
    "Derivation": {"derivationID", "operationType"},
    "FittedModel": {"modelID"},
    "FittedParameter": {"name", "value"},
    # v3.3 additions
    "ModelVariable": {"symbol"},
    "MolarBasisConstituent": {"compoundID", "stoichiometricCoefficient"},
    "UncertaintyComponent": {"name", "correlationScope"},
    # v3.4 additions
    "Sample": {"sampleID"},
    "ChemicalLot": {"lotID"},
    "PurificationStep": {"step"},
    "Weighing": {"lotID", "mass", "massUnit"},
}


def test_required_set_matches_the_intended_contract():
    assert {k: set(v) for k, v in required_fields().items()} == EXPECTED


@pytest.mark.parametrize("cls", [
    Compound, System, StateSpace, Dimension, DataSet, DataPoint,
    DimensionValue, Composition, CompositionEntry, Condition, Method,
    Derivation, FittedModel, FittedParameter, ModelVariable,
    MolarBasisConstituent, UncertaintyComponent,
])
def test_pydantic_rejects_incomplete_objects(cls):
    with pytest.raises(ValidationError):
        cls()


def test_document_with_empty_dataset_is_rejected():
    with pytest.raises(ValidationError) as exc:
        FAIRFluidsDocument(dataset=[DataSet()])
    missing = {e["loc"][-1] for e in exc.value.errors()}
    assert missing == {"datasetID", "systemID", "stateSpaceID"}


# --- deliberately NOT required ------------------------------------------


def test_unit_definition_may_carry_only_a_label():
    """The ThermoML ingest keeps an unmappable unit's raw label rather than
    dropping it, so ``ucumCode`` cannot be required."""
    assert UnitDefinition(name="some exotic unit").ucumCode is None


def test_document_level_metadata_stays_optional():
    """Documents are built incrementally (marimo authoring, PDF extraction),
    so a document under construction must still be constructible."""
    doc = FAIRFluidsDocument()
    assert doc.documentID is None and doc.citation is None


# --- Pydantic and the validator agree -----------------------------------


def _skeleton() -> dict:
    """A document whose every typed object omits its required fields."""
    return {
        "compound": [{"lot": [{"step": [{}]}]}],
        "sample": [{"preparation": {"weighing": [{}]}}],
        "system": [{"component": [{}]}],
        "stateSpace": [
            {
                "inputParameter": [{}],
                "outputProperty": [
                    {
                        "molarBasis": {"constituent": [{}]},
                        "uncertaintyComponent": [{}],
                    }
                ],
            }
        ],
        "method": [{}],
        "derivation": [{}],
        "dataset": [
            {
                "fittedModel": [{"parameter": [{}], "variable": [{}]}],
                "series": [
                    {
                        "condition": [{"composition": {"entry": [{}]}}],
                        "datapoint": [
                            {
                                "inputValue": [{}],
                                "outputValue": [{}],
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_str001_reports_every_required_field_of_every_object():
    report = validate(_skeleton())
    reported = {
        (i.context["class"], i.context["field"])
        for i in report
        if i.code == "STR001"
    }
    expected = {(cls, f) for cls, fields in EXPECTED.items() for f in fields}
    assert reported == expected


def test_str001_accepts_zero_as_a_value():
    """0.0 is a legitimate value — the check is `is None`, not truthiness."""
    doc = _skeleton()
    dv = doc["dataset"][0]["series"][0]["datapoint"][0]["outputValue"][0]
    dv.update({"dimensionID": "rho", "value": 0.0})
    offenders = {
        i.path for i in validate(doc) if i.code == "STR001" and i.path.endswith("/value")
    }
    assert not any("outputValue/0" in p for p in offenders)


# --- known limitation ----------------------------------------------------


def test_required_lists_are_not_enforced_by_pydantic():
    """md-models emits `default_factory=list` even for a required list, so
    "at least one entry" is not a construction-time guarantee — the state-space
    and composition rules own it."""
    ss = StateSpace(stateSpaceID="ss1")
    assert ss.inputParameter == [] and ss.outputProperty == []
    assert "inputParameter" not in required_fields()["StateSpace"]


# --- v3.3.2: the reference state a relative quantity is stated against ------


def test_each_convention_has_its_own_default_reference_state():
    """``requires_reference_state`` says a number is meaningless without a
    reference; it does not say which one. An excess property is referenced to
    the ideal mixture, an apparent molar property to the pure solvent, and a
    process quantity to the process — which the model cannot state, so it
    requires no reference rather than being given the wrong one."""
    from fairfluids.core.lib import QuantityKind
    from fairfluids.core.quantity_rules import (
        default_reference_state,
        requires_reference_state,
    )

    assert default_reference_state(QuantityKind.EXCESS_MOLAR_GIBBS_ENERGY) == (
        "ideal mixture"
    )
    assert default_reference_state(QuantityKind.APPARENT_MOLAR_VOLUME) == "pure solvent"
    assert default_reference_state(QuantityKind.PARTIAL_MOLAR_VOLUME) is None
    assert not requires_reference_state(QuantityKind.PARTIAL_MOLAR_VOLUME)
    assert not requires_reference_state(QuantityKind.MOLAR_ENTHALPY_OF_VAPORIZATION)

    # Every quantity that requires one has a default, or a writer could not
    # produce an ERROR-free document from a source that states no reference.
    needing = {q for q in QuantityKind if requires_reference_state(q)}
    assert needing and all(default_reference_state(q) for q in needing)
