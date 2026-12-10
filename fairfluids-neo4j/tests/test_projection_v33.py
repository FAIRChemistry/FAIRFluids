"""Projection of FAIRFluids v3.3 documents.

v3.3 declares composition axes even when the composition is fixed (D1), hoists
Derivation to the document (D8), and adds the molar basis (D9), the water basis
(D10) and the saturation constraint (D11). The projection has to read all of
that: a fixed composition is still fixed, and provenance keeps its node.
"""

import json

import pytest
from fairfluids_neo4j.input_adapter import DocumentIR
from fairfluids_neo4j.projection import ProjectionError, project_document
from pydantic import ValidationError
from test_projection import example_document


def v33_document(document_id: str = "doc-33") -> dict:
    """The example document, migrated to v3.3: composition axes declared and
    bound, a hoisted derivation referenced from all three levels."""
    document = example_document(document_id)
    document["version"] = "3.3"
    document["derivation"] = [
        {
            "derivationID": "der-excess",
            "operationType": "calculation",
            "operationName": "excess_from_density",
            "description": "V^E computed from rho via eq. 2",
            "sourceDimension": ["eta"],
        }
    ]
    space = document["stateSpace"][0]
    space["inputParameter"] += [
        {
            "dimensionID": "x_fluid",
            "axisIndex": 2,
            "quantity": "mole_fraction",
            "appliesTo": "fluid",
            "unit": {"ucumCode": "1"},
        },
        {
            "dimensionID": "x_water",
            "axisIndex": 3,
            "quantity": "mole_fraction",
            "appliesTo": "water",
            "unit": {"ucumCode": "1"},
        },
    ]
    space["outputProperty"][0]["derivationID"] = "der-excess"
    space["outputProperty"][0]["molarBasis"] = {
        "description": "one mole of the pseudo-component",
        "constituent": [
            {"compoundID": "fluid", "stoichiometricCoefficient": 1.0},
            {"compoundID": "water", "stoichiometricCoefficient": 2.0},
        ],
    }

    series = document["dataset"][0]["series"]
    # the isobar binds only its own component's axis (implied water)
    series[0]["condition"][1]["composition"]["entry"][0]["dimensionID"] = "x_fluid"
    series[0]["condition"][1]["composition"]["closure"] = "complete"
    series[0]["condition"][1]["composition"]["waterBasis"] = "water_included"
    series[0]["datapoint"][0]["derivationID"] = "der-excess"
    # the isotherm binds both, and marks one value derived
    isotherm_entries = series[1]["condition"][1]["composition"]["entry"]
    isotherm_entries[0]["dimensionID"] = "x_fluid"
    isotherm_entries[1]["dimensionID"] = "x_water"
    series[1]["datapoint"][0]["outputValue"][0]["derivationID"] = "der-excess"
    return document


def test_declared_and_bound_composition_axes_are_not_a_scan():
    projection = project_document(v33_document())
    # the fixed composition still reaches every DataPoint as :AT edges
    by_point: dict[str, dict] = {}
    for row in projection.composition_state_values:
        by_point.setdefault(row["datapointId"], {})[row["props"]["appliesTo"]] = row
    assert set(by_point) == {"p1", "p2"}
    for point in ("p1", "p2"):
        assert set(by_point[point]) == {"fluid", "water"}
        assert all(row["isFixed"] is True for row in by_point[point].values())
    # ... and as a series-level HAS_COMPOSITION edge, which a scan would not get
    assert len(projection.series_composition) == 4


def test_composition_axes_never_become_raw_state_values():
    projection = project_document(v33_document())
    assert all(
        row["props"]["quantity"] != "mole_fraction" for row in projection.state_values
    )


def test_closure_and_water_basis_travel_with_the_composition_edge():
    projection = project_document(v33_document())
    by_series: dict[str, dict] = {
        row["seriesKey"]: row for row in projection.series_composition
    }
    isobar = next(row for key, row in by_series.items() if key.endswith("isobar"))
    assert isobar["closure"] == "complete"
    assert isobar["waterBasis"] == "water_included"
    isotherm = next(row for key, row in by_series.items() if key.endswith("isotherm"))
    assert isotherm["waterBasis"] is None  # nominal is the default, not a claim


def test_a_scanned_axis_beside_an_unbound_condition_is_still_a_conflict():
    document = v33_document()
    series = document["dataset"][0]["series"][0]
    # take the binding away and scan the axis per point instead
    del series["condition"][1]["composition"]["entry"][0]["dimensionID"]
    series["datapoint"][0]["inputValue"].append(
        {"dimensionID": "x_fluid", "value": 0.4}
    )
    with pytest.raises(ProjectionError, match="scanned composition dimensions"):
        project_document(document)


def test_an_axis_that_is_bound_and_valued_is_rejected():
    document = v33_document()
    series = document["dataset"][0]["series"][0]
    series["datapoint"][0]["inputValue"].append(
        {"dimensionID": "x_fluid", "value": 0.4}
    )
    with pytest.raises(ProjectionError, match="fixes and varies"):
        project_document(document)


def test_a_sibling_series_may_leave_a_composition_axis_unused():
    """Series of one dataset share a state space: a pure-component series binds
    no axis for the other component and must still project."""
    document = v33_document()
    series = document["dataset"][0]["series"][1]
    series["condition"][1]["composition"] = {
        "compositionID": "c-pure",
        "type": "mole_fraction",
        "entry": [{"compoundID": "water", "value": 1.0, "dimensionID": "x_water"}],
    }
    projection = project_document(document)
    assert projection.counts()["composition_state_values"] == 3


def test_the_hoisted_derivation_is_one_node_with_three_kinds_of_edge():
    projection = project_document(v33_document())
    assert len(projection.derivations) == 1
    node = projection.derivations[0]
    assert node["derivationKey"] == "derivation:doc-33:der-excess"
    assert node["operationName"] == "excess_from_density"
    assert node["sourceDimension"] == ["eta"]

    assert [row["derivationKey"] for row in projection.dimension_derivations] == [
        node["derivationKey"]
    ]
    assert projection.dimension_derivations[0]["dimensionKey"].endswith("|eta")
    assert projection.datapoint_derivations == [
        {
            "docId": "doc-33",
            "seriesId": "isobar",
            "datapointId": "p1",
            "derivationKey": node["derivationKey"],
        }
    ]
    assert projection.value_derivations == [
        {
            "valueKey": "prop:doc-33:isotherm:p2:eta",
            "derivationKey": node["derivationKey"],
        }
    ]


def test_molar_basis_is_kept_verbatim_on_the_dimension():
    projection = project_document(v33_document())
    row = next(
        row for row in projection.output_dimensions if row["dimensionId"] == "eta"
    )
    basis = json.loads(row["molarBasis"])
    assert [c["compoundID"] for c in basis["constituent"]] == ["fluid", "water"]
    assert basis["constituent"][1]["stoichiometricCoefficient"] == 2.0
    # an axis without one claims nothing
    temperature = next(
        row for row in projection.input_dimensions if row["dimensionId"] == "T"
    )
    assert temperature["molarBasis"] is None


def test_a_saturation_condition_pins_a_quantity_without_a_number():
    document = v33_document()
    series = document["dataset"][0]["series"][1]
    series["condition"].append(
        {"conditionID": "sat", "quantity": "pressure", "constraint": "saturation"}
    )
    projection = project_document(document)
    rows = {row["seriesId"]: row for row in projection.series}
    assert rows["isotherm"]["stateConstraint"] == ["pressure=saturation"]
    assert rows["isobar"]["stateConstraint"] == []
    # no pressure StateValue was invented for the constrained series
    pressures = [
        row
        for row in projection.state_values
        if row["props"]["quantity"] == "pressure" and row["seriesId"] == "isotherm"
    ]
    assert len(pressures) == 1  # the one the series actually reports per point


def test_a_condition_with_two_forms_is_rejected():
    document = v33_document()
    document["dataset"][0]["series"][1]["condition"].append(
        {
            "conditionID": "both",
            "quantity": "pressure",
            "value": 1.0,
            "constraint": "saturation",
        }
    )
    with pytest.raises(ValidationError, match="several forms at once"):
        DocumentIR.model_validate(document)


def test_a_dangling_derivation_reference_is_rejected():
    document = v33_document()
    document["dataset"][0]["series"][0]["datapoint"][0]["derivationID"] = "nope"
    with pytest.raises(ValidationError, match="unknown derivation"):
        DocumentIR.model_validate(document)


# ---------------------------------------------------------------------------
# A unit the ingest could not map to UCUM
# ---------------------------------------------------------------------------


def test_a_property_without_a_ucum_code_costs_its_column_not_the_document():
    """FAIRFluids keeps an unmappable unit's raw label instead of dropping the
    value (`ucumCode` is optional by decision). The graph stores canonical
    values only, so the property is skipped — before this, the whole document
    was rejected, which lost every other property in the paper with it."""
    document = v33_document()
    space = document["stateSpace"][0]
    space["outputProperty"].append(
        {
            "dimensionID": "lambda",
            "axisIndex": 1,
            "quantity": "thermal_conductivity",
            "unit": {"name": "W/m/K"},
        }
    )
    for series in document["dataset"][0]["series"]:
        for point in series["datapoint"]:
            point["outputValue"].append({"dimensionID": "lambda", "value": 0.6})

    projection = project_document(document)
    assert [row["dimensionId"] for row in projection.output_dimensions] == ["eta"]
    assert all(
        row["props"]["dimensionId"] != "lambda" for row in projection.prop_values
    )
    # the viscosity the paper also reports is still there
    assert len(projection.prop_values) == 2


def test_a_state_axis_without_a_ucum_code_is_refused():
    document = v33_document()
    document["stateSpace"][0]["inputParameter"][0]["unit"] = {"name": "furlongs"}
    with pytest.raises(ProjectionError, match="no UCUM"):
        project_document(document)


def test_a_unit_that_does_not_fit_the_quantity_costs_its_column():
    """The reference corpus holds properties whose ThermoML name resolved to
    the wrong quantity -- "Molar conductivity, S*m2/mol" as electrical
    conductivity. The ingest now refuses those names, but documents written
    before that still have to load: a unit that will not convert to the
    quantity's canonical one means the label is wrong, so the column goes and
    the paper stays."""
    document = v33_document()
    space = document["stateSpace"][0]
    space["outputProperty"].append(
        {
            "dimensionID": "kappa",
            "axisIndex": 1,
            "quantity": "electrical_conductivity",  # canonical S/m
            "unit": {"ucumCode": "S.m2.mol-1", "name": "S*m2/mol"},
        }
    )
    for series in document["dataset"][0]["series"]:
        for point in series["datapoint"]:
            point["outputValue"].append({"dimensionID": "kappa", "value": 0.012})

    projection = project_document(document)
    assert [row["dimensionId"] for row in projection.output_dimensions] == ["eta"]
    assert all(
        row["props"]["dimensionId"] != "kappa" for row in projection.prop_values
    )
    assert len(projection.prop_values) == 2


def test_a_convertible_unit_is_not_mistaken_for_a_mismatch():
    """mPa.s is a viscosity; only a dimensional mismatch costs the column."""
    document = v33_document()
    document["stateSpace"][0]["outputProperty"][0]["unit"] = {
        "ucumCode": "mPa.s",
        "name": "mPa*s",
    }
    projection = project_document(document)
    assert [row["dimensionId"] for row in projection.output_dimensions] == ["eta"]


def test_the_measurement_parameters_are_loadable_axes():
    """v3.3 D6 gave wavelength and frequency a QuantityKind so they stop being
    dropped; the graph needed a canonical unit for each or the document was
    refused on the axis."""
    document = v33_document()
    space = document["stateSpace"][0]
    space["inputParameter"].append(
        {
            "dimensionID": "lam",
            "axisIndex": 4,
            "quantity": "wavelength",
            "unit": {"ucumCode": "nm", "name": "nm"},
        }
    )
    for series in document["dataset"][0]["series"]:
        for point in series["datapoint"]:
            point["inputValue"].append({"dimensionID": "lam", "value": 589.3})

    projection = project_document(document)
    row = next(r for r in projection.input_dimensions if r["dimensionId"] == "lam")
    assert row["ucum"] == "nm"


def test_a_quantity_added_after_the_graph_was_written_still_loads():
    """v3.3.2 added 29 kinds at once. The loader needs nothing per quantity
    except a canonical unit, and tests/test_graph_quantity_sync.py (in the
    fairfluids package) is what keeps that table from falling behind — this
    asserts the loading half of the same contract."""
    document = v33_document()
    space = document["stateSpace"][0]
    space["outputProperty"].append(
        {
            "dimensionID": "lambda_m",
            "axisIndex": 1,
            "quantity": "molar_conductivity",
            "unit": {"ucumCode": "S.m2.mol-1", "name": "S*m2/mol"},
        }
    )
    for series in document["dataset"][0]["series"]:
        for point in series["datapoint"]:
            point["outputValue"].append({"dimensionID": "lambda_m", "value": 0.012})

    projection = project_document(document)
    row = next(r for r in projection.output_dimensions if r["dimensionId"] == "lambda_m")
    assert row["ucum"] == "S.m2.mol-1"
    assert len(projection.prop_values) == 4


def test_a_henry_constant_keeps_the_scale_it_was_measured_on():
    """The three scales are three quantities with three dimensions, so the
    canonical unit has to come from the quantity, not from the property."""
    document = v33_document()
    space = document["stateSpace"][0]
    for index, (dim, quantity, ucum) in enumerate(
        [
            ("kh_x", "henry_constant_mole_fraction", "kPa"),
            ("kh_m", "henry_constant_molality", "kPa.kg/mol"),
        ],
        start=1,
    ):
        space["outputProperty"].append(
            {
                "dimensionID": dim,
                "axisIndex": index,
                "quantity": quantity,
                "unit": {"ucumCode": ucum, "name": ucum},
            }
        )
        for series in document["dataset"][0]["series"]:
            for point in series["datapoint"]:
                point["outputValue"].append({"dimensionID": dim, "value": 3.4})

    projection = project_document(document)
    units = {
        r["dimensionId"]: r["ucum"]
        for r in projection.output_dimensions
        if r["dimensionId"].startswith("kh_")
    }
    assert units == {"kh_x": "kPa", "kh_m": "kPa.kg/mol"}


def test_a_skipped_property_is_reported_not_only_logged():
    document = v33_document()
    document["stateSpace"][0]["outputProperty"].append(
        {"dimensionID": "lambda", "axisIndex": 1, "quantity": "thermal_conductivity",
         "unit": {"name": "W/m/K"}}
    )
    projection = project_document(document)
    assert {(row["what"], row["dimensionId"]) for row in projection.skipped} == {
        ("property", "lambda")
    }
    assert "skipped" not in projection.batches()  # reported, never written


def test_a_molarity_without_density_keeps_its_coordinate():
    """A molar concentration cannot become a mole fraction without the
    solution density. It used to vanish — neither x nor c reached the graph.
    It now stays a StateValue in its own quantity, and the loss of the mole
    fraction is reported."""
    document = v33_document()
    space = document["stateSpace"][0]
    space["inputParameter"] = [
        d for d in space["inputParameter"] if d["dimensionID"] not in ("x_fluid", "x_water")
    ] + [{"dimensionID": "c_fluid", "axisIndex": 2, "quantity": "molar_concentration",
          "appliesTo": "fluid", "unit": {"ucumCode": "mol/L"}}]
    series = document["dataset"][0]["series"]
    for s in series:
        s["condition"] = [c for c in s["condition"] if c.get("composition") is None]
        for point in s["datapoint"]:
            point["inputValue"].append({"dimensionID": "c_fluid", "value": 0.5})

    projection = project_document(document)
    c_values = [
        row for row in projection.state_values
        if row["props"].get("dimensionId") == "c_fluid"
    ]
    assert c_values, "the molarity coordinate was dropped"
    assert any(row["what"] == "composition" for row in projection.skipped)


def test_uncertainties_reach_the_value_nodes_in_the_canonical_unit():
    """No uncertainty was projected at all. It now rides on the value node,
    scaled like the value — without the offset, being a difference — and a
    relative one becomes u_r·|x|."""
    document = v33_document()
    eta_unit = document["stateSpace"][0]["outputProperty"][0]["unit"]["ucumCode"]
    assert eta_unit == "mPa.s"
    points = [p for s in document["dataset"][0]["series"] for p in s["datapoint"]]
    points[0]["outputValue"][0]["uncertainty"] = {
        "type": "standard_uncertainty", "value": 2.0}            # mPa.s
    points[1]["outputValue"][0]["uncertainty"] = {
        "type": "expanded_uncertainty", "relativeValue": 0.02, "coverageFactor": 2.0}

    projection = project_document(document)
    by_point = {row["datapointId"]: row["props"] for row in projection.prop_values}
    first = by_point[points[0]["datapointID"]]
    assert first["ucum"] == "Pa.s"
    assert first["uncertainty"] == pytest.approx(2.0e-3)
    assert first["uncertaintyType"] == "standard_uncertainty"
    second = by_point[points[1]["datapointID"]]
    assert second["uncertainty"] == pytest.approx(0.02 * second["value"])
    assert second["uncertaintyRelative"] == 0.02 and second["coverageFactor"] == 2.0


def test_the_raw_fallback_skips_an_axis_the_point_does_not_value():
    """Found by the 1000-file test load (je034183r): when normalization fails
    and the composition axes are kept raw, an axis this point does not report
    must be skipped, not treated as a missing coordinate."""
    document = v33_document()
    space = document["stateSpace"][0]
    space["inputParameter"] = [
        d for d in space["inputParameter"] if d["dimensionID"] not in ("x_fluid", "x_water")
    ] + [
        {"dimensionID": "c_fluid", "axisIndex": 2, "quantity": "molar_concentration",
         "appliesTo": "fluid", "unit": {"ucumCode": "mol/L"}},
        {"dimensionID": "c_water", "axisIndex": 3, "quantity": "molar_concentration",
         "appliesTo": "water", "unit": {"ucumCode": "mol/L"}},
    ]
    for s in document["dataset"][0]["series"]:
        s["condition"] = [c for c in s["condition"] if c.get("composition") is None]
        for point in s["datapoint"]:
            point["inputValue"].append({"dimensionID": "c_fluid", "value": 0.5})

    projection = project_document(document)  # must not raise
    dims = {row["props"]["dimensionId"] for row in projection.state_values}
    assert "c_fluid" in dims and "c_water" not in dims


@pytest.mark.parametrize("old", ["inputDimension", "outputDimension"])
def test_a_state_space_with_pre_v34_axis_names_is_refused(old):
    """extra="allow" would keep the old list aside and project a state space
    without axes; the adapter refuses the document instead (schema v3.4)."""
    document = v33_document()
    space = document["stateSpace"][0]
    space[old] = space.pop("inputParameter" if old == "inputDimension" else "outputProperty")
    with pytest.raises(ValidationError, match="renamed inputParameter/outputProperty"):
        DocumentIR.model_validate(document)
