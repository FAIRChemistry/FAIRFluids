import copy
import json

import pytest
import yaml
from fairfluids_neo4j.input_adapter import (
    CompositionIR,
    DocumentIR,
    adapt_pydantic,
    load_document,
)
from fairfluids_neo4j.projection import (
    make_system_key,
    normalize_composition,
    project_document,
)
from pydantic import BaseModel


def example_document(document_id: str = "doc-a") -> dict:
    return {
        "documentID": document_id,
        "version": "3.1",
        "compound": [
            {
                "compoundID": "fluid",
                "standardInChIKey": "AAAAAAAAAAAAAA-BBBBBBBBBB-C",
                "commonName": "Fluid XY",
                "molecularWeight": 100.0,
            },
            {
                "compoundID": "water",
                "standardInChIKey": "XLYOFNOQVPJJNP-UHFFFAOYSA-N",
                "commonName": "Water",
                "molecularWeight": 18.015,
            },
        ],
        "system": [
            {
                "systemID": "xy",
                "name": "Fluid XY/water",
                "component": [
                    {"compoundID": "fluid", "role": "solute"},
                    {"compoundID": "water", "role": "solvent_major"},
                ],
            }
        ],
        "method": [
            {"methodID": "dataset-method", "name": "Dataset instrument"},
            {"methodID": "series-method", "name": "Series instrument"},
            {"methodID": "dimension-method", "name": "Viscometer"},
        ],
        "stateSpace": [
            {
                "stateSpaceID": "tp-eta",
                "inputParameter": [
                    {
                        "dimensionID": "P",
                        "axisIndex": 1,
                        "quantity": "pressure",
                        "unit": {"ucumCode": "bar"},
                    },
                    {
                        "dimensionID": "T",
                        "axisIndex": 0,
                        "quantity": "temperature",
                        "unit": {"ucumCode": "K"},
                    },
                ],
                "outputProperty": [
                    {
                        "dimensionID": "eta",
                        "axisIndex": 0,
                        "quantity": "viscosity",
                        "unit": {"ucumCode": "mPa.s"},
                        "methodID": "dimension-method",
                    }
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "ds",
                "systemID": "xy",
                "stateSpaceID": "tp-eta",
                "methodID": "dataset-method",
                "series": [
                    {
                        "seriesID": "isobar",
                        "methodOverrideID": "series-method",
                        "condition": [
                            {
                                "conditionID": "fixed-p",
                                "dimensionID": "P",
                                "quantity": "pressure",
                                "value": 1.0,
                                "unit": {"ucumCode": "bar"},
                            },
                            {
                                "conditionID": "composition",
                                "composition": {
                                    "compositionID": "c1",
                                    "type": "mole_fraction",
                                    "impliedComponent": "water",
                                    "entry": [{"compoundID": "fluid", "value": 0.4}],
                                },
                            },
                        ],
                        "datapoint": [
                            {
                                "datapointID": "p1",
                                "inputValue": [{"dimensionID": "T", "value": 280.0}],
                                "outputValue": [
                                    {"dimensionID": "eta", "value": 1000.0}
                                ],
                            }
                        ],
                    },
                    {
                        "seriesID": "isotherm",
                        "condition": [
                            {
                                "conditionID": "fixed-t",
                                "dimensionID": "T",
                                "quantity": "temperature",
                                "value": 290.0,
                                "unit": {"ucumCode": "K"},
                            },
                            {
                                "conditionID": "composition",
                                "composition": {
                                    "compositionID": "c2",
                                    "type": "mole_fraction",
                                    "entry": [
                                        {"compoundID": "fluid", "value": 0.4},
                                        {"compoundID": "water", "value": 0.6},
                                    ],
                                },
                            },
                        ],
                        "datapoint": [
                            {
                                "datapointID": "p2",
                                "inputValue": [{"dimensionID": "P", "value": 1.0}],
                                "outputValue": [
                                    {"dimensionID": "eta", "value": 2000.0}
                                ],
                            }
                        ],
                    },
                ],
            }
        ],
    }


def test_rule_1_expands_fixed_and_varying_conditions_uniformly():
    projection = project_document(example_document())
    by_point = {}
    for row in projection.state_values:
        by_point.setdefault(row["datapointId"], []).append(row)

    assert {row["props"]["quantity"] for row in by_point["p1"]} == {
        "temperature",
        "pressure",
    }
    assert {row["props"]["quantity"] for row in by_point["p2"]} == {
        "temperature",
        "pressure",
    }
    fixed_p = next(
        row for row in by_point["p1"] if row["props"]["quantity"] == "pressure"
    )
    varying_p = next(
        row for row in by_point["p2"] if row["props"]["quantity"] == "pressure"
    )
    assert fixed_p["isFixed"] is True
    assert varying_p["isFixed"] is False
    assert fixed_p["props"]["value"] == pytest.approx(100.0)
    assert varying_p["props"]["value"] == pytest.approx(100.0)


def test_composition_is_expanded_to_per_datapoint_at_edges():
    projection = project_document(example_document())
    by_point: dict[str, list[dict]] = {}
    for row in projection.composition_state_values:
        by_point.setdefault(row["datapointId"], []).append(row)

    # Both the isobar point (p1, implied water) and the isotherm point (p2,
    # explicit) carry mole-fraction :AT StateValues for fluid and water.
    assert set(by_point) == {"p1", "p2"}
    for point in ("p1", "p2"):
        rows = by_point[point]
        assert {row["props"]["quantity"] for row in rows} == {"mole_fraction"}
        assert all(row["isFixed"] is True for row in rows)
        assert all(row["props"]["ucum"] == "1" for row in rows)
        assert {row["props"]["appliesTo"] for row in rows} == {"fluid", "water"}
        values = {
            row["props"]["appliesTo"]: row["props"]["value"] for row in rows
        }
        assert values == pytest.approx({"fluid": 0.4, "water": 0.6})
        # Each composition StateValue links to a globally deduplicated Compound.
        assert all(row["compoundIdentityKey"].startswith("inchi:") for row in rows)


def composition_scan_document() -> dict:
    """A series where mole fraction varies per point (an input dimension)."""
    document = example_document("doc-scan")
    document["stateSpace"] = [
        {
            "stateSpaceID": "tx-eta",
            "inputParameter": [
                {
                    "dimensionID": "T",
                    "axisIndex": 0,
                    "quantity": "temperature",
                    "unit": {"ucumCode": "K"},
                },
                {
                    "dimensionID": "xf",
                    "axisIndex": 1,
                    "quantity": "mole_fraction",
                    "appliesTo": "fluid",
                    "unit": {"ucumCode": "1"},
                },
            ],
            "outputProperty": [
                {
                    "dimensionID": "eta",
                    "axisIndex": 0,
                    "quantity": "viscosity",
                    "unit": {"ucumCode": "mPa.s"},
                }
            ],
        }
    ]
    document["dataset"] = [
        {
            "datasetID": "ds",
            "systemID": "xy",
            "stateSpaceID": "tx-eta",
            "series": [
                {
                    "seriesID": "scan",
                    "impliedComponent": "water",
                    "condition": [
                        {
                            "conditionID": "fixed-t",
                            "dimensionID": "T",
                            "quantity": "temperature",
                            "value": 300.0,
                            "unit": {"ucumCode": "K"},
                        }
                    ],
                    "datapoint": [
                        {
                            "datapointID": "s1",
                            "inputValue": [{"dimensionID": "xf", "value": 0.3}],
                            "outputValue": [{"dimensionID": "eta", "value": 900.0}],
                        },
                        {
                            "datapointID": "s2",
                            "inputValue": [{"dimensionID": "xf", "value": 0.5}],
                            "outputValue": [{"dimensionID": "eta", "value": 950.0}],
                        },
                    ],
                }
            ],
        }
    ]
    return document


def test_varying_composition_dimension_is_normalized_per_point():
    projection = project_document(composition_scan_document())

    # The composition axis is NOT emitted as a raw scalar StateValue.
    assert all(
        row["props"]["quantity"] != "mole_fraction" for row in projection.state_values
    )
    assert {row["props"]["quantity"] for row in projection.state_values} == {
        "temperature"
    }

    by_point: dict[str, dict[str, float]] = {}
    is_fixed: set[bool] = set()
    for row in projection.composition_state_values:
        by_point.setdefault(row["datapointId"], {})[
            row["props"]["appliesTo"]
        ] = row["props"]["value"]
        is_fixed.add(row["isFixed"])

    # Implied water is expanded per point; a scanned composition is not fixed.
    assert by_point["s1"] == pytest.approx({"fluid": 0.3, "water": 0.7})
    assert by_point["s2"] == pytest.approx({"fluid": 0.5, "water": 0.5})
    assert is_fixed == {False}

    # No series-level constant composition edge, but one derivation for the scan.
    assert projection.series_composition == []
    assert len(projection.composition_derivations) == 1
    assert (
        projection.composition_derivations[0]["operationName"]
        == "expand_implied_component"
    )


def test_rounding_composition_is_normalized_not_rejected():
    document = DocumentIR.model_validate(example_document())
    system = document.system[0]
    compounds = {c.compoundID: c for c in document.compound}
    # Reported fractions round to 1.0001 — a valid complete composition.
    composition = CompositionIR(
        type="mole_fraction",
        entry=[{"compoundID": "fluid", "value": 0.4001},
               {"compoundID": "water", "value": 0.6}],
    )
    nc = normalize_composition(composition, system, compounds)
    assert sum(nc.fractions.values()) == pytest.approx(1.0)
    assert nc.fractions["fluid"] == pytest.approx(0.4001 / 1.0001)


def test_an_under_determined_composition_is_projected_partial():
    # Ternary system; the first series gives only one of three mole fractions
    # with no impliedComponent -> under-determined. It must not abort the load.
    doc = {
        "documentID": "doc-partial", "version": "3.1",
        "compound": [
            {"compoundID": "a", "standardInChIKey": "AAAAAAAAAAAAAA-BBBBBBBBBB-C", "molecularWeight": 100.0},
            {"compoundID": "b", "standardInChIKey": "DDDDDDDDDDDDDD-EEEEEEEEEE-F", "molecularWeight": 50.0},
            {"compoundID": "c", "standardInChIKey": "GGGGGGGGGGGGGG-HHHHHHHHHH-I", "molecularWeight": 60.0},
        ],
        "system": [{"systemID": "sys", "component": [
            {"compoundID": "a"}, {"compoundID": "b"}, {"compoundID": "c"}]}],
        "stateSpace": [{"stateSpaceID": "ss",
            "inputParameter": [{"dimensionID": "T", "axisIndex": 0, "quantity": "temperature", "unit": {"ucumCode": "K"}}],
            "outputProperty": [{"dimensionID": "eta", "axisIndex": 0, "quantity": "viscosity", "unit": {"ucumCode": "mPa.s"}}]}],
        "dataset": [{"datasetID": "ds", "systemID": "sys", "stateSpaceID": "ss", "series": [
            {"seriesID": "bad", "condition": [{"conditionID": "x", "composition": {
                "compositionID": "c1", "type": "mole_fraction",
                "entry": [{"compoundID": "a", "value": 0.4}]}}],
             "datapoint": [{"datapointID": "p1", "inputValue": [{"dimensionID": "T", "value": 300.0}],
                           "outputValue": [{"dimensionID": "eta", "value": 500.0}]}]},
            {"seriesID": "good", "condition": [{"conditionID": "x", "composition": {
                "compositionID": "c2", "type": "mole_fraction",
                "entry": [{"compoundID": "a", "value": 0.4}, {"compoundID": "b", "value": 0.35},
                          {"compoundID": "c", "value": 0.25}]}}],
             "datapoint": [{"datapointID": "p2", "inputValue": [{"dimensionID": "T", "value": 310.0}],
                           "outputValue": [{"dimensionID": "eta", "value": 400.0}]}]},
        ]}],
    }
    projection = project_document(doc)  # must not raise
    # The under-determined series keeps what it states — x_a = 0.4 — marked
    # under_determined, instead of losing its composition coordinate (the
    # FF2 ingest keeps such a composition the same way). It is not completed
    # or rescaled: b and c are unknown, not absent.
    assert {row["datapointId"] for row in projection.datapoints} == {"p1", "p2"}
    points = {row["datapointId"] for row in projection.composition_state_values}
    assert points == {"p1", "p2"}
    partial = [row for row in projection.series_composition if row["closure"] == "under_determined"]
    assert [(row["fraction"]) for row in partial] == [0.4]
    assert len(projection.prop_values) == 2


def test_rule_2_expands_implied_component_and_records_derivation():
    projection = project_document(example_document())
    isobar = [
        row
        for row in projection.series_composition
        if row["seriesKey"].endswith("|isobar")
    ]
    assert sorted(row["fraction"] for row in isobar) == pytest.approx([0.4, 0.6])
    assert len(projection.composition_derivations) == 1
    assert (
        projection.composition_derivations[0]["operationName"]
        == "expand_implied_component"
    )


def test_ratio_composition_is_normalized_and_zero_is_absent():
    document = DocumentIR.model_validate(example_document())
    system = document.system[0]
    compounds = {item.compoundID: item for item in document.compound}
    composition = CompositionIR(
        type="mole_fraction",
        ratio="1:2",
        ratioComponents=["fluid", "water"],
        entry=[{"compoundID": "fluid", "value": 0.0}],
    )
    normalized = normalize_composition(composition, system, compounds)
    assert normalized.fractions == pytest.approx({"fluid": 1 / 3, "water": 2 / 3})
    assert all(value > 0 for value in normalized.fractions.values())


def test_solvent_basis_is_scaled_to_whole_sample_fraction():
    source = example_document()
    source["compound"].append(
        {
            "compoundID": "diluent",
            "standardInChIKey": "CCCCCCCCCCCCCC-DDDDDDDDDD-E",
            "molecularWeight": 50.0,
        }
    )
    source["system"][0]["component"].append({"compoundID": "diluent"})
    document = DocumentIR.model_validate(source)
    composition = CompositionIR(
        type="mole_fraction",
        solventComponents=["fluid", "water"],
        entry=[
            {
                "compoundID": "fluid",
                "value": 1 / 3,
                "scope": "solvent",
            },
            {
                "compoundID": "water",
                "value": 2 / 3,
                "scope": "solvent",
            },
            {
                "compoundID": "diluent",
                "value": 0.1,
                "scope": "whole_sample",
            },
        ],
    )
    normalized = normalize_composition(
        composition,
        document.system[0],
        {item.compoundID: item for item in document.compound},
    )
    assert normalized.fractions == pytest.approx(
        {"fluid": 0.3, "water": 0.6, "diluent": 0.1}
    )
    assert normalized.operation_name == ("solvent_basis_to_whole_sample_mole_fraction")


def test_rule_3_materializes_method_precedence():
    projection = project_document(example_document())
    assert {
        row["seriesKey"].split("|")[-1]: row["methodId"]
        for row in projection.series_methods
    } == {
        "isobar": "series-method",
        "isotherm": "dataset-method",
    }
    assert {row["methodId"] for row in projection.prop_methods} == {"dimension-method"}


def test_rule_4_system_key_is_global_and_missing_inchikey_is_flagged():
    first = example_document("paper-one")
    second = example_document("paper-two")
    assert make_system_key(first, "xy") == make_system_key(second, "xy")

    fallback = copy.deepcopy(first)
    fallback["compound"][0].pop("standardInChIKey")
    projected = project_document(fallback)
    assert len(projected.fallback_compounds) == 1
    assert projected.fallback_compounds[0]["compoundId"] == "fluid"
    assert make_system_key(fallback, "xy") != make_system_key(second, "xy")


def test_rule_5_persists_dimension_indexes_not_source_array_order():
    projection = project_document(example_document())
    assert {
        row["dimensionId"]: row["index"] for row in projection.input_dimensions
    } == {"T": 0, "P": 1}
    assert {
        row["props"]["dimensionId"]: row["dimensionIndex"]
        for row in projection.state_values
        if row["datapointId"] == "p1"
    } == {"T": 0, "P": 1}


def test_values_keep_canonical_and_original_provenance():
    projection = project_document(example_document())
    viscosity = projection.prop_values[0]["props"]
    assert viscosity["value"] == pytest.approx(1.0)
    assert viscosity["ucum"] == "Pa.s"
    assert viscosity["originalValue"] == 1000.0
    assert viscosity["originalUcum"] == "mPa.s"
    # A non-relabeled quantity keeps sourceQuantity == quantity.
    assert viscosity["quantity"] == viscosity["sourceQuantity"] == "viscosity"


def test_generated_pydantic_object_uses_same_internal_representation():
    class ForeignGeneratedDocument(BaseModel):
        documentID: str
        version: str
        compound: list[dict]
        system: list[dict]
        stateSpace: list[dict]
        method: list[dict]
        dataset: list[dict]

    source = example_document()
    generated = ForeignGeneratedDocument.model_validate(source)
    adapted = adapt_pydantic(generated)
    assert adapted.documentID == source["documentID"]
    assert project_document(adapted).counts() == project_document(source).counts()


def test_raw_json_and_yaml_share_the_same_internal_representation(tmp_path):
    source = example_document()
    json_path = tmp_path / "document.json"
    yaml_path = tmp_path / "document.yaml"
    json_path.write_text(json.dumps(source), encoding="utf-8")
    yaml_path.write_text(yaml.safe_dump(source), encoding="utf-8")

    assert load_document(json_path) == load_document(yaml_path)


def test_non_scalar_projection_links_same_point_density_derivation():
    source = {
        "documentID": "non-scalar",
        "compound": [
            {
                "compoundID": "solute",
                "standardInChIKey": "EEEEEEEEEEEEEE-FFFFFFFFFF-G",
                "molecularWeight": 18.0,
            }
        ],
        "system": [
            {
                "systemID": "solution",
                "component": [{"compoundID": "solute"}],
            }
        ],
        "stateSpace": [
            {
                "stateSpaceID": "state",
                "inputParameter": [
                    {
                        "dimensionID": "T",
                        "quantity": "temperature",
                        "unit": {"ucumCode": "K"},
                    }
                ],
                "outputProperty": [
                    {
                        "dimensionID": "rho",
                        "quantity": "density",
                        "unit": {"ucumCode": "kg/m3"},
                    },
                    {
                        "dimensionID": "c",
                        "quantity": "molarity",
                        "unit": {"ucumCode": "mol/L"},
                        "appliesTo": "solute",
                    },
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "ds",
                "systemID": "solution",
                "stateSpaceID": "state",
                "series": [
                    {
                        "seriesID": "s",
                        "datapoint": [
                            {
                                "datapointID": "dp",
                                "inputValue": [{"dimensionID": "T", "value": 298.15}],
                                "outputValue": [
                                    {"dimensionID": "rho", "value": 1000.0},
                                    {"dimensionID": "c", "value": 1.0},
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    projection = project_document(source)
    molality = next(
        row["props"]
        for row in projection.prop_values
        if row["props"]["dimensionId"] == "c"
    )
    assert molality["quantity"] == "molality"
    # The reported quantity survives so a query for 'molarity' still finds it.
    assert molality["sourceQuantity"] == "molarity"
    assert molality["ucum"] == "mol/kg"
    assert molality["value"] == pytest.approx(1000.0 / 982.0)
    assert len(projection.prop_derivations) == 1
    assert projection.prop_derivations[0]["sourceValueKey"].endswith(":rho")


def _concentration_document(quantity: str) -> dict:
    return {
        "documentID": f"conc-{quantity}",
        "compound": [
            {
                "compoundID": "solute",
                "standardInChIKey": "EEEEEEEEEEEEEE-FFFFFFFFFF-G",
                "molecularWeight": 18.0,
            }
        ],
        "system": [
            {
                "systemID": "solution",
                "component": [{"compoundID": "solute"}],
            }
        ],
        "stateSpace": [
            {
                "stateSpaceID": "state",
                "inputParameter": [
                    {
                        "dimensionID": "T",
                        "quantity": "temperature",
                        "unit": {"ucumCode": "K"},
                    }
                ],
                "outputProperty": [
                    {
                        "dimensionID": "c",
                        "quantity": quantity,
                        "unit": {"ucumCode": "mol/L"},
                        "appliesTo": "solute",
                    }
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "ds",
                "systemID": "solution",
                "stateSpaceID": "state",
                "series": [
                    {
                        "seriesID": "s",
                        "datapoint": [
                            {
                                "datapointID": "dp",
                                "inputValue": [{"dimensionID": "T", "value": 298.15}],
                                "outputValue": [{"dimensionID": "c", "value": 1.0}],
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_molarity_and_molar_concentration_land_under_one_label():
    molarity = project_document(_concentration_document("molarity"))
    concentration = project_document(_concentration_document("molar_concentration"))
    left = next(row["props"] for row in molarity.prop_values)
    right = next(row["props"] for row in concentration.prop_values)
    assert left["quantity"] == right["quantity"] == "molar_concentration"
    assert left["ucum"] == right["ucum"] == "mol/m3"
    assert left["value"] == pytest.approx(right["value"]) == pytest.approx(1000.0)
    assert left["sourceQuantity"] == "molarity"
    assert right["sourceQuantity"] == "molar_concentration"


def test_molar_concentration_with_density_derives_molality_like_molarity():
    source = {
        "documentID": "conc-derived",
        "compound": [
            {
                "compoundID": "solute",
                "standardInChIKey": "EEEEEEEEEEEEEE-FFFFFFFFFF-G",
                "molecularWeight": 18.0,
            }
        ],
        "system": [
            {"systemID": "solution", "component": [{"compoundID": "solute"}]}
        ],
        "stateSpace": [
            {
                "stateSpaceID": "state",
                "inputParameter": [
                    {
                        "dimensionID": "T",
                        "quantity": "temperature",
                        "unit": {"ucumCode": "K"},
                    }
                ],
                "outputProperty": [
                    {
                        "dimensionID": "rho",
                        "quantity": "density",
                        "unit": {"ucumCode": "kg/m3"},
                    },
                    {
                        "dimensionID": "c",
                        "quantity": "molar_concentration",
                        "unit": {"ucumCode": "mol/L"},
                        "appliesTo": "solute",
                    },
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "ds",
                "systemID": "solution",
                "stateSpaceID": "state",
                "series": [
                    {
                        "seriesID": "s",
                        "datapoint": [
                            {
                                "datapointID": "dp",
                                "inputValue": [{"dimensionID": "T", "value": 298.15}],
                                "outputValue": [
                                    {"dimensionID": "rho", "value": 1000.0},
                                    {"dimensionID": "c", "value": 1.0},
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    projection = project_document(source)
    stored = next(
        row["props"]
        for row in projection.prop_values
        if row["props"]["dimensionId"] == "c"
    )
    assert stored["quantity"] == "molality"
    assert stored["sourceQuantity"] == "molar_concentration"
    assert stored["value"] == pytest.approx(1000.0 / 982.0)


def _composed_document(document_id: str, water_fraction: float = 0.3) -> dict:
    return {
        "documentID": document_id,
        "version": "3.2",
        "citation": {"doi": f"10.example/{document_id}", "title": document_id},
        "curation": {"reviewStatus": "auto_validated"},
        "compound": [
            {
                "compoundID": "gly",
                "standardInChIKey": "PEDCQBHIVMGVHV-UHFFFAOYSA-N",
                "commonName": "glycerol",
            },
            {
                "compoundID": "water",
                "standardInChIKey": "XLYOFNOQVPJJNP-UHFFFAOYSA-N",
                "commonName": "water",
            },
        ],
        "system": [
            {
                "systemID": "gw",
                "name": "glycerol/water",
                "component": [
                    {"compoundID": "gly"},
                    {"compoundID": "water"},
                ],
            }
        ],
        "method": [{"methodID": "visc", "name": "capillary viscometer"}],
        "stateSpace": [
            {
                "stateSpaceID": "t-eta",
                "inputParameter": [
                    {
                        "dimensionID": "T",
                        "quantity": "temperature",
                        "unit": {"ucumCode": "K"},
                    }
                ],
                "outputProperty": [
                    {
                        "dimensionID": "eta",
                        "quantity": "viscosity",
                        "unit": {"ucumCode": "mPa.s"},
                    }
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "visc",
                "systemID": "gw",
                "stateSpaceID": "t-eta",
                "methodID": "visc",
                "series": [
                    {
                        "seriesID": "s1",
                        "phase": "liquid",
                        "condition": [
                            {
                                "conditionID": "comp",
                                "composition": {
                                    "type": "mole_fraction",
                                    "entry": [
                                        {"compoundID": "water", "value": water_fraction},
                                        {
                                            "compoundID": "gly",
                                            "value": 1.0 - water_fraction,
                                        },
                                    ],
                                },
                            }
                        ],
                        "datapoint": [
                            {
                                "datapointID": "p1",
                                "inputValue": [{"dimensionID": "T", "value": 298.15}],
                                "outputValue": [{"dimensionID": "eta", "value": 1.5}],
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_two_documents_share_one_fluid_identity():
    first = project_document(_composed_document("paper-a", 0.3000))
    second = project_document(_composed_document("paper-b", 0.30004))
    assert len(first.fluid_identities) == 1
    assert first.fluid_identities[0]["fluidKey"] == second.fluid_identities[0]["fluidKey"]
    assert first.datapoint_fluids[0]["fluidKey"] == second.datapoint_fluids[0]["fluidKey"]


def test_different_composition_gets_a_different_fluid():
    dilute = project_document(_composed_document("paper-a", 0.30))
    rich = project_document(_composed_document("paper-b", 0.50))
    assert dilute.fluid_identities[0]["fluidKey"] != rich.fluid_identities[0]["fluidKey"]


def test_document_carries_review_status_and_doi():
    projection = project_document(_composed_document("paper-a"))
    doc = projection.documents[0]
    assert doc["reviewStatus"] == "auto_validated"
    assert doc["doi"] == "10.example/paper-a"


def test_roles_do_not_split_a_system_but_are_kept_per_document():
    """Two papers on the same mixture, one annotating roles and one not, used
    to get two Systems (and so two FluidIdentities) for one fluid. The key is
    membership only, versioned; each paper's roles ride on its own edge."""
    from fairfluids_neo4j.identity import KEY_SCHEME

    with_roles = example_document("paper-roles")
    without_roles = copy.deepcopy(with_roles)
    without_roles["documentID"] = "paper-plain"
    for component in without_roles["system"][0]["component"]:
        component.pop("role", None)

    key = make_system_key(with_roles, "xy")
    assert key == make_system_key(without_roles, "xy")
    assert key.startswith(f"system:{KEY_SCHEME}:")

    rows = project_document(with_roles).systems
    assert any(role.endswith("=solute") for role in rows[0]["roles"])
    assert project_document(without_roles).systems[0]["roles"] == []
    fluids = {row["fluidKey"] for row in project_document(with_roles).fluid_identities}
    assert all(f.startswith(f"fluid:{KEY_SCHEME}:") for f in fluids)


def test_dimension_rows_carry_the_phase():
    """A vapour and a liquid viscosity must not look alike in the graph."""

    document = _composed_document("paper-a")
    space = document["stateSpace"][0]
    space["outputProperty"][0]["phase"] = "gas"
    space["inputParameter"][0]["phase"] = "gas"
    projection = project_document(document)
    assert projection.output_dimensions[0]["phase"] == "gas"
    assert projection.input_dimensions[0]["phase"] == "gas"

    plain = project_document(_composed_document("paper-b"))
    assert plain.output_dimensions[0]["phase"] is None
