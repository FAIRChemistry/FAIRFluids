"""The three document readers answer the same questions the same way.

``viz.to_dataframe``, ``analysis.resolve`` and ``analysis.extract`` each read a
document into rows. Each used to make its own decisions, and on the same
document they disagreed: a censored value was fitted as exact by one of them, a
relative or asymmetric uncertainty reached only one, the liquid and vapour
mole fraction of a VLE point collapsed in one, and a composition reported on
the DataPoint was replaced by 0.0 in one. The decisions now live in
``core.reading``; this file puts one document through all three readers.
"""

from __future__ import annotations

import math

import pytest

pytest.importorskip("scipy")
pytest.importorskip("sympy")

from fairfluids.analysis import resolve
from fairfluids.analysis.extract import extract_property_dataframe
from fairfluids.viz import to_dataframe


def _dim(dim_id, quantity, unit, **kw):
    return {"dimensionID": dim_id, "quantity": quantity, "unit": {"ucumCode": unit}, **kw}


def _value(dim_id, value, **kw):
    return {"dimensionID": dim_id, "value": value, **kw}


DOC = {
    "documentID": "conformance",
    "version": "3.3",
    "citation": {"doi": "10.0000/conformance"},
    "compound": [{"compoundID": "water"}, {"compoundID": "ethanol"}],
    "system": [{"systemID": "s1", "component": [{"compoundID": "water"}, {"compoundID": "ethanol"}]}],
    "stateSpace": [{
        "stateSpaceID": "ss1",
        "inputDimension": [
            _dim("T", "temperature", "K"),
            _dim("x", "mole_fraction", "1", appliesTo="ethanol"),
        ],
        "outputDimension": [_dim("eta", "viscosity", "Pa.s")],
    }],
    "method": [{"methodID": "m1", "type": "experimental"}],
    "dataset": [{
        "datasetID": "d1", "systemID": "s1", "stateSpaceID": "ss1", "methodID": "m1",
        "series": [{
            "seriesID": "se1",
            "condition": [],
            "datapoint": [
                # relative uncertainty: 2 % of 1.0e-3
                {"datapointID": "rel", "inputValue": [_value("T", 300.0), _value("x", 0.2)],
                 "outputValue": [_value("eta", 1.0e-3, uncertainty={
                     "type": "standard_uncertainty", "relativeValue": 0.02})]},
                # asymmetric interval: no single standard uncertainty
                {"datapointID": "asym", "inputValue": [_value("T", 310.0), _value("x", 0.4)],
                 "outputValue": [_value("eta", 0.9e-3, uncertainty={
                     "type": "confidence_interval", "lowerValue": 1e-5, "upperValue": 2e-5,
                     "coverageProbability": 0.95})]},
                # an upper bound is not a measurement
                {"datapointID": "bound", "inputValue": [_value("T", 320.0), _value("x", 0.6)],
                 "outputValue": [_value("eta", 0.8e-3, limitType="upper_bound")]},
            ],
        }],
    }],
}


@pytest.fixture(scope="module")
def frames():
    wide = to_dataframe(DOC)
    resolved = resolve(DOC, normalize_composition=False).series[0].points
    extracted = extract_property_dataframe(DOC, property_type="viscosity")
    return (
        wide.set_index("datapointID"),
        resolved.set_index("datapoint_id"),
        extracted.set_index("measurement_id"),
    )


def test_a_censored_value_is_read_by_none_of_them(frames):
    wide, resolved, extracted = frames
    assert "bound" not in wide.index or math.isnan(wide.loc["bound", "viscosity [Pa.s]"])
    assert "bound" not in resolved.index or math.isnan(resolved.loc["bound", "viscosity"])
    assert "bound" not in extracted.index  # was fitted as exact


def test_a_relative_uncertainty_is_absolute_in_all_three(frames):
    wide, resolved, extracted = frames
    expected = 0.02 * 1.0e-3
    assert wide.loc["rel", "viscosity [Pa.s] ±"] == pytest.approx(expected)
    assert resolved.loc["rel", "viscosity ±"] == pytest.approx(expected)
    assert extracted.loc["rel", "viscosity_uncertainty"] == pytest.approx(expected)


def test_an_asymmetric_interval_keeps_both_sides_or_claims_no_standard_u(frames):
    wide, resolved, extracted = frames
    for frame, col in ((wide, "viscosity [Pa.s]"), (resolved, "viscosity")):
        assert frame.loc["asym", f"{col} -"] == pytest.approx(1e-5)
        assert frame.loc["asym", f"{col} +"] == pytest.approx(2e-5)
    # one number for a weighted fit does not exist; it must not be invented
    assert math.isnan(extracted.loc["asym", "viscosity_uncertainty"])


def test_the_composition_is_the_one_at_the_point(frames):
    wide, resolved, extracted = frames
    for point, x in (("rel", 0.2), ("asym", 0.4)):
        assert wide.loc[point, "mole_fraction(ethanol)"] == pytest.approx(x)
        assert resolved.loc[point, "mole_fraction[ethanol]"] == pytest.approx(x)
        assert extracted.loc[point, "mole_fraction_ethanol"] == pytest.approx(x)  # was 0.0
        assert extracted.loc[point, "mole_fraction_water"] == pytest.approx(1 - x)


VLE = {
    "documentID": "vle",
    "version": "3.3",
    "compound": [{"compoundID": "water"}, {"compoundID": "ethanol"}],
    "system": [{"systemID": "s1", "component": [{"compoundID": "water"}, {"compoundID": "ethanol"}]}],
    "stateSpace": [{
        "stateSpaceID": "ss1",
        "inputDimension": [
            _dim("T", "temperature", "K"),
            _dim("x", "mole_fraction", "1", appliesTo="ethanol", phase="liquid"),
        ],
        "outputDimension": [
            _dim("y", "mole_fraction", "1", appliesTo="ethanol", phase="gas"),
            _dim("p", "pressure", "kPa"),
        ],
    }],
    "dataset": [{
        "datasetID": "d1", "systemID": "s1", "stateSpaceID": "ss1",
        "series": [{"seriesID": "se1", "datapoint": [
            {"datapointID": "p1",
             "inputValue": [_value("T", 351.0), _value("x", 0.300)],
             "outputValue": [_value("y", 0.583), _value("p", 101.3)]},
        ]}],
    }],
}


def test_liquid_and_vapour_mole_fraction_stay_apart():
    """resolve keyed both by quantity[compound]; y overwrote x in the row."""
    wide = to_dataframe(VLE).set_index("datapointID")
    resolved = resolve(VLE, normalize_composition=False).series[0].points.set_index("datapoint_id")
    assert wide.loc["p1", "mole_fraction(ethanol)@liquid"] == pytest.approx(0.300)
    assert wide.loc["p1", "mole_fraction(ethanol)@gas"] == pytest.approx(0.583)
    assert resolved.loc["p1", "mole_fraction[ethanol]@liquid"] == pytest.approx(0.300)
    assert resolved.loc["p1", "mole_fraction[ethanol]@gas"] == pytest.approx(0.583)
