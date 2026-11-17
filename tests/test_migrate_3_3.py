"""scripts/migrate_3_2_to_3_3.py — the mechanical part of the 3.2 -> 3.3 move.

Hand-built documents are migrated (ingest artifacts are re-ingested instead),
so the three breaking changes have to be applied without a source file to fall
back on: composition axes declared and bound, derivations hoisted, datapointIDs
re-identified with their references.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrate_3_2_to_3_3.py"
_spec = importlib.util.spec_from_file_location("migrate_3_3", _SCRIPT)
migrate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = migrate  # dataclasses needs the module registered
_spec.loader.exec_module(migrate)


def _u(code: str) -> dict:
    return {"ucumCode": code}


def v32_document() -> dict:
    """A 3.2 document with all three breaking patterns, and a seriesID that
    the Identifier pattern rejects (the old builder wrote '1_dp_0' from it)."""
    derivation = {
        "derivationID": "deriv_1",
        "operationType": "interpolation",
        "operationName": "spline between measured points",
        "sourceDatapoint": ["1_dp_0"],
    }
    return {
        "documentID": "handbuilt",
        "version": "3.2",
        "compound": [
            {"compoundID": "water", "commonName": "water"},
            {"compoundID": "ethanol", "commonName": "ethanol"},
        ],
        "system": [
            {
                "systemID": "etoh_water",
                "component": [{"compoundID": "water"}, {"compoundID": "ethanol"}],
            }
        ],
        "stateSpace": [
            {
                "stateSpaceID": "ss",
                "inputDimension": [
                    {"dimensionID": "t", "axisIndex": 0, "quantity": "temperature",
                     "unit": _u("K")},
                ],
                "outputDimension": [
                    {"dimensionID": "rho", "axisIndex": 0, "quantity": "density",
                     "unit": _u("kg/m3")},
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "d1",
                "systemID": "etoh_water",
                "stateSpaceID": "ss",
                "series": [
                    {
                        "seriesID": "1",
                        "phase": "liquid",
                        "condition": [
                            {
                                "conditionID": "c_x",
                                "composition": {
                                    "type": "mole_fraction",
                                    "closure": "complete",
                                    "entry": [
                                        {"compoundID": "water", "value": 0.6},
                                        {"compoundID": "ethanol", "value": 0.4},
                                    ],
                                },
                            }
                        ],
                        "datapoint": [
                            {
                                "datapointID": "1_dp_0",
                                "inputValue": [{"dimensionID": "t", "value": 293.15}],
                                "outputValue": [{"dimensionID": "rho", "value": 965.0}],
                            },
                            {
                                "datapointID": "1_dp_1",
                                "observedPhase": "liquid",
                                "observedPhaseOf": "1_dp_0",
                                "inputValue": [{"dimensionID": "t", "value": 303.15}],
                                "outputValue": [{"dimensionID": "rho", "value": 958.0}],
                                "derivation": dict(derivation),
                            },
                            {
                                "datapointID": "1_dp_2",
                                "inputValue": [{"dimensionID": "t", "value": 313.15}],
                                "outputValue": [{"dimensionID": "rho", "value": 950.0}],
                                # byte-identical to the one above: one node, two refs
                                "derivation": dict(derivation),
                            },
                        ],
                    },
                    {
                        "seriesID": "2",
                        "phase": "liquid",
                        "condition": [
                            {
                                "conditionID": "c_x2",
                                "composition": {
                                    "type": "mole_fraction",
                                    "closure": "complete",
                                    "entry": [
                                        {"compoundID": "water", "value": 0.8},
                                        {"compoundID": "ethanol", "value": 0.2},
                                    ],
                                },
                            }
                        ],
                        "datapoint": [
                            {
                                "datapointID": "2_dp_0",
                                "inputValue": [{"dimensionID": "t", "value": 293.15}],
                                "outputValue": [{"dimensionID": "rho", "value": 975.0}],
                            }
                        ],
                    },
                ],
            }
        ],
    }


@pytest.fixture
def migrated() -> dict:
    return migrate.migrate_document(v32_document()).document


# ---------------------------------------------------------------------------
# D1 — composition axes
# ---------------------------------------------------------------------------


def test_composition_axes_are_declared_once_and_bound_everywhere(migrated):
    inputs = migrated["stateSpace"][0]["inputDimension"]
    axes = {dim["dimensionID"]: dim for dim in inputs}
    assert set(axes) == {"t", "x_water", "x_ethanol"}
    assert axes["x_water"]["quantity"] == "mole_fraction"
    assert axes["x_water"]["appliesTo"] == "water"
    assert axes["x_water"]["unit"]["ucumCode"] == "1"
    # contiguous axisIndex (SS003), continuing after the existing axes
    assert sorted(dim["axisIndex"] for dim in inputs) == [0, 1, 2]

    # both series bind to the same two axes — one coordinate, not one per series
    for series in migrated["dataset"][0]["series"]:
        entries = series["condition"][0]["composition"]["entry"]
        assert {entry["compoundID"]: entry["dimensionID"] for entry in entries} == {
            "water": "x_water",
            "ethanol": "x_ethanol",
        }


def test_a_second_run_changes_nothing(migrated):
    again = migrate.migrate_document(migrated)
    assert again.skipped == "already version 3.3"
    assert again.document == migrated


def test_an_already_declared_axis_is_reused_not_duplicated():
    document = v32_document()
    document["stateSpace"][0]["inputDimension"].append(
        {"dimensionID": "x_w", "axisIndex": 1, "quantity": "mole_fraction",
         "unit": {"ucumCode": "1"}, "appliesTo": "water"}
    )
    result = migrate.migrate_document(document).document
    ids = [dim["dimensionID"] for dim in result["stateSpace"][0]["inputDimension"]]
    assert ids.count("x_w") == 1
    assert "x_water" not in ids  # the existing axis is the one that gets bound
    entry = result["dataset"][0]["series"][0]["condition"][0]["composition"]["entry"][0]
    assert entry["dimensionID"] == "x_w"


# ---------------------------------------------------------------------------
# D8 — hoisted derivations
# ---------------------------------------------------------------------------


def test_identical_inline_derivations_collapse_into_one_document_node(migrated):
    assert len(migrated["derivation"]) == 1
    node = migrated["derivation"][0]
    assert node["operationType"] == "interpolation"
    points = migrated["dataset"][0]["series"][0]["datapoint"]
    assert "derivation" not in points[1]
    assert points[1]["derivationID"] == node["derivationID"]
    assert points[2]["derivationID"] == node["derivationID"]
    assert "derivationID" not in points[0]


# ---------------------------------------------------------------------------
# D2 — document-unique datapointIDs
# ---------------------------------------------------------------------------


def test_datapoint_ids_follow_the_writer_scheme_and_pass_the_pattern(migrated):
    series = migrated["dataset"][0]["series"]
    assert [p["datapointID"] for p in series[0]["datapoint"]] == [
        "s1_p1", "s1_p2", "s1_p3"
    ]
    assert [p["datapointID"] for p in series[1]["datapoint"]] == ["s2_p1"]
    # '1_dp_0' started with a digit, which the Identifier pattern forbids
    for series_rows in series:
        for point in series_rows["datapoint"]:
            assert migrate._IDENTIFIER.match(point["datapointID"])


def test_references_to_the_old_ids_are_rewritten(migrated):
    assert migrated["derivation"][0]["sourceDatapoint"] == ["s1_p1"]
    second = migrated["dataset"][0]["series"][0]["datapoint"][1]
    assert second["observedPhaseOf"] == "s1_p1"


def test_an_ambiguous_cross_series_reference_is_reported_not_guessed():
    document = v32_document()
    # both series now call their first point 'dp_1'
    first, second = document["dataset"][0]["series"]
    first["datapoint"][0]["datapointID"] = "dp_1"
    first["datapoint"][1]["observedPhaseOf"] = "dp_1"
    first["datapoint"][1]["derivation"]["sourceDatapoint"] = ["dp_1"]
    first["datapoint"][2]["derivation"]["sourceDatapoint"] = ["dp_1"]
    second["datapoint"][0]["datapointID"] = "dp_1"

    report = migrate.migrate_document(document)
    # the one inside the series still resolves; the document-level one cannot
    assert report.document["dataset"][0]["series"][0]["datapoint"][1][
        "observedPhaseOf"
    ] == "s1_p1"
    assert report.document["derivation"][0]["sourceDatapoint"] == ["dp_1"]
    assert any("several series used" in warning for warning in report.warnings)


# ---------------------------------------------------------------------------
# The result is a valid v3.3 document
# ---------------------------------------------------------------------------


def test_the_result_validates_without_errors_and_loads(migrated):
    from fairfluids.core.lib import FAIRFluidsDocument
    from fairfluids.viz import to_dataframe

    errors, _, messages = migrate.validate_result(migrated)
    assert errors == 0, messages
    assert migrated["version"] == "3.3"

    FAIRFluidsDocument.model_validate(migrated)  # structurally a 3.3 document
    df = to_dataframe(migrated)                  # and the loader accepts it
    assert len(df) == 4
    assert df["mole_fraction(water)"].tolist() == [0.6, 0.6, 0.6, 0.8]
    assert df["derived"].tolist() == [False, True, True, False]


def test_cli_writes_only_when_asked(tmp_path, capsys):
    path = tmp_path / "doc.json"
    path.write_text(json.dumps(v32_document()), encoding="utf-8")
    before = path.read_text(encoding="utf-8")

    assert migrate.main([str(path)]) == 0
    assert path.read_text(encoding="utf-8") == before
    assert "dry run" in capsys.readouterr().out

    out_dir = tmp_path / "out"
    assert migrate.main([str(path), "-o", str(out_dir)]) == 0
    assert json.loads((out_dir / "doc.json").read_text())["version"] == "3.3"
    assert path.read_text(encoding="utf-8") == before

    assert migrate.main([str(path), "--in-place"]) == 0
    assert json.loads(path.read_text())["version"] == "3.3"
