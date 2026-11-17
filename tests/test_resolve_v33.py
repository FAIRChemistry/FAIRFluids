"""analysis.resolve against the v3.3 scenarios: one ID join, and the context
a fit needs (water basis, state constraints, molar basis, error budget)."""

from __future__ import annotations

import pytest

from fairfluids.analysis import resolve
from test_v33_scenarios import (
    scenario_3,
    scenario_4,
    scenario_5,
    scenario_7,
    scenario_8,
)


def _resolve(builder):
    return resolve(builder().model_dump(mode="json", exclude_none=True))


def test_fixed_composition_uses_the_declared_axis():
    rd = _resolve(scenario_8)
    series = rd.series[0]
    assert series.fixed == {"mole_fraction[chcl]": 0.3333,
                            "mole_fraction[glycerol]": 0.6667}
    # the axis is the declared one, not a synthesized stand-in
    assert series.axes["mole_fraction[chcl]"].dimension_id == "x_chcl"
    assert series.axes["mole_fraction[glycerol]"].dimension_id == "x_gly"
    assert series.composition_varies is False
    assert series.n_points == 3


def test_underdetermined_entry_without_an_axis_still_resolves():
    from test_v33_scenarios import scenario_8_underdetermined

    series = _resolve(scenario_8_underdetermined).series[0]
    assert series.fixed == {"mole_fraction[chcl]": 0.3333}


def test_water_basis_separates_the_two_readings_of_one_sample():
    rd = _resolve(scenario_4)
    assert [s.water_basis for s in rd.series] == ["nominal", "water_included"]
    assert set(rd.to_dataframe()["water_basis"]) == {"nominal", "water_included"}


def test_saturation_is_a_regime_not_a_fixed_pressure():
    rd = _resolve(scenario_7)
    sat = [s for s in rd.series if s.constraints]
    assert len(sat) == 1
    assert sat[0].constraints == {"pressure": "saturation"}
    assert "pressure=saturation" in sat[0].regime
    assert sat[0].is_isobaric is False          # nothing pins a pressure value
    assert sat[0].fixed_value("pressure") is None
    # the T-x-y series at fixed p is a different regime
    isobaric = [s for s in rd.series if s.is_isobaric]
    assert isobaric and isobaric[0].regime != sat[0].regime


def test_molar_basis_reaches_the_axis():
    rd = _resolve(scenario_3)
    axis = rd.series[0].axes["excess_molar_volume"]
    assert axis.molar_basis == "chcl + 2 glycerol"


def test_error_budget_reaches_the_axes_with_its_correlation_key():
    rd = _resolve(scenario_5)
    axes = rd.series[0].axes
    rho = axes["density"]
    eta = axes["viscosity"]
    assert {(c.name, c.scope) for c in rho.error_budget} == {
        ("calibration", "dataset"), ("composition", "series"), ("repeatability", "point")
    }
    # one error source shared by two axes = correlated across them
    assert ("composition", "series") in {(c.name, c.scope) for c in eta.error_budget}
    # a relative component becomes absolute only against a measured value
    rep = next(c for c in eta.error_budget if c.name == "repeatability")
    assert rep.absolute(281.0) == pytest.approx(1.405)
    assert rep.absolute(None) is None
    calib = next(c for c in rho.error_budget if c.name == "calibration")
    assert calib.absolute(None) == 0.05
