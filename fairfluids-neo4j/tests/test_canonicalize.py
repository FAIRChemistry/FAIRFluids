import pytest

from fairfluids_neo4j.canonicalize import (
    MissingUnitError,
    NonScalarConversionError,
    StateContext,
    UnknownQuantityError,
    canonicalize,
)


def test_scalar_scale_conversions():
    assert canonicalize(1500.0, "mPa.s", "viscosity") == pytest.approx(1.5)
    assert canonicalize(1.2, "g/cm³", "density") == pytest.approx(1200.0)
    assert canonicalize(1.0, "bar", "pressure") == pytest.approx(100.0)


def test_absolute_temperature_applies_offset():
    assert canonicalize(25.0, "°C", "temperature") == pytest.approx(298.15)


def test_temperature_difference_does_not_apply_offset():
    context = {"referenceState": {"temperature": 298.15}}
    assert canonicalize(10.0, "°C", "temperature", context) == pytest.approx(10.0)


def test_non_scalar_conversion_fails_without_same_state_context():
    with pytest.raises(NonScalarConversionError):
        canonicalize(1.0, "mol/L", "molarity")


def test_molarity_to_molality_uses_density_and_molar_mass():
    context = StateContext(
        density=1000.0,
        density_ucum="kg/m3",
        molar_mass=18.0,
        molar_mass_ucum="g/mol",
        source_datapoint="dp-1",
        source_value_key="prop:density",
    )
    assert canonicalize(1.0, "mol/L", "molarity", context) == pytest.approx(
        1000.0 / (1000.0 - 1000.0 * 0.018)
    )


def test_non_scalar_context_accepts_mapping():
    context = {
        "density": 1000.0,
        "molar_mass": 18.0,
        "sourceDatapoint": "dp-1",
        "sourceValueKey": "prop:density",
    }
    assert canonicalize(1.0, "mol/L", "molarity", context) == pytest.approx(
        1000.0 / 982.0
    )


def test_missing_unit_and_unknown_quantity_fail_loudly():
    with pytest.raises(MissingUnitError):
        canonicalize(1.0, None, "density")
    with pytest.raises(UnknownQuantityError):
        canonicalize(1.0, "1", "not_a_quantity")
