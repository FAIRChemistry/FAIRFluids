"""Vocabulary crosswalk tests — quantity classification edge cases.

Covers the substring-fallback guard (Bug 2) that stops qualified quantities
being silently mislabelled, the out-of-scope process-state composition helper,
and the molarity → molar-concentration canonicalisation (Bug 3).
"""

import pytest

from fairfluids.core.lib import QuantityKind
from fairfluids.ingest.thermoml import vocab

# --- Bug 2: qualified quantities must not fall through the substring fallback -


def test_apparent_and_partial_molar_volume_not_mislabelled():
    # "…molar volume" is a substring of these, but they are distinct
    # quantities. Since v3.3.2 they are distinct *kinds* too, so the guard's
    # job here is no longer to drop them but to keep them off MOLAR_VOLUME.
    assert (
        vocab.quantity_for("Apparent molar volume, m3/mol")
        is QuantityKind.APPARENT_MOLAR_VOLUME
    )
    assert (
        vocab.quantity_for("Partial molar volume, m3/mol")
        is QuantityKind.PARTIAL_MOLAR_VOLUME
    )


def test_partial_pressure_still_resolves_exactly():
    # The guard only blocks the *fallback*; exact matches are unaffected.
    assert vocab.quantity_for("Partial pressure, kPa") is QuantityKind.PARTIAL_PRESSURE


def test_initial_final_solute_fractions_not_read_as_plain_fractions():
    for name in (
        "Initial mole fraction of solute",
        "Final mole fraction of solute",
        "Initial mass fraction of solute",
        "Initial molality of solute, mol/kg",
    ):
        assert vocab.quantity_for(name) is None, name


# --- the fallback reads the words it discards --------------------------------
#
# Every name here is in the reference corpus. The first group is caught
# downstream by a unit that will not convert; the rest were silently
# mislabelled, and an equilibrium constant "in terms of mole fraction" is
# dimensionless, so it reached the graph as a composition coordinate.


@pytest.mark.parametrize("name,wrong", [
    ("Molar conductivity, S*m2/mol", QuantityKind.ELECTRICAL_CONDUCTIVITY),
    ("Amount density, mol/m3", QuantityKind.DENSITY),
    ("Heat capacity at constant pressure per volume, J/K/m3",
     QuantityKind.MOLAR_HEAT_CAPACITY),
    ("Thermal pressure coefficient, kPa/K", QuantityKind.PRESSURE),
    ("Equilibrium constant in terms of mole fraction", QuantityKind.MOLE_FRACTION),
    ("Equilibrium constant in terms of partial pressure, kPa^n",
     QuantityKind.PARTIAL_PRESSURE),
    ("Henry's Law constant (molality scale), kPa*kg/mol", QuantityKind.MOLALITY),
    ("Henry's Law constant (mole fraction scale), kPa", QuantityKind.MOLE_FRACTION),
    ("Molar enthalpy function {Hm(T)-Hm(0)}/T, J/K/mol", QuantityKind.MOLAR_ENTHALPY),
    ("Apparent molar heat capacity, J/K/mol", QuantityKind.MOLAR_HEAT_CAPACITY),
    ("(Relative) activity", QuantityKind.WATER_ACTIVITY),
])
def test_a_name_never_resolves_to_the_quantity_it_merely_contains(name, wrong):
    """``wrong`` is what the substring fallback produced before the guard. The
    two that are dimensionless -- an equilibrium constant and a Henry constant
    on the mole-fraction scale -- would have entered the graph as composition
    coordinates, since nothing downstream can tell a mole fraction from
    another pure number."""
    resolved = vocab.quantity_for(name)
    assert resolved is not wrong, name
    assert resolved is not None, name


@pytest.mark.parametrize("name", [
    "Molar enthalpy of combustion, kJ/mol",
    "Apparent molar conductivity, S*m2/mol",
    "Excess molar speed of sound, m/s",
    "Equilibrium constant in terms of molality",
])
def test_a_name_with_no_kind_of_its_own_is_left_unmapped(name):
    """None of these is in the reference corpus, which v3.3.2 maps completely;
    they are the shape of the next gap. A quantity we cannot name is dropped
    with a warning, never folded into the one whose name it contains."""
    assert vocab.quantity_for(name) is None, name


@pytest.mark.parametrize("name,expected", [
    ("Molar enthalpy of transition or fusion, kJ/mol",
     QuantityKind.MOLAR_ENTHALPY_OF_TRANSITION),
    ("Molar enthalpy of vaporization or sublimation, kJ/mol",
     QuantityKind.MOLAR_ENTHALPY_OF_VAPORIZATION),
    ("Molar enthalpy of solution, kJ/mol", QuantityKind.MOLAR_ENTHALPY_OF_SOLUTION),
    ("Molar enthalpy of dilution, kJ/mol", QuantityKind.MOLAR_ENTHALPY_OF_DILUTION),
    ("Molar enthalpy of mixing with solvent, kJ/mol",
     QuantityKind.MOLAR_ENTHALPY_OF_MIXING),
    ("Molar enthalpy of reaction, kJ/mol", QuantityKind.MOLAR_ENTHALPY_OF_REACTION),
    ("Molar entropy of reaction, J/K/mol", QuantityKind.MOLAR_ENTROPY_OF_REACTION),
    ("Molar Gibbs energy of reaction, kJ/mol",
     QuantityKind.MOLAR_GIBBS_ENERGY_OF_REACTION),
    ("Excess molar Gibbs energy, kJ/mol", QuantityKind.EXCESS_MOLAR_GIBBS_ENERGY),
    ("Excess molar heat capacity, J/K/mol", QuantityKind.EXCESS_MOLAR_HEAT_CAPACITY),
])
def test_a_process_quantity_resolves_to_its_own_kind(name, expected):
    """v3.3.1 gave these names a QuantityKind of their own. Before that the
    fallback read every one of them as the bare state function -- a 40 kJ/mol
    enthalpy of vaporization filed beside an absolute molar enthalpy."""
    assert vocab.quantity_for(name) is expected, name


def test_the_state_function_is_not_the_process_quantity():
    assert vocab.quantity_for("Molar enthalpy, kJ/mol") is QuantityKind.MOLAR_ENTHALPY
    assert (
        vocab.quantity_for("Molar Gibbs energy, kJ/mol")
        is QuantityKind.MOLAR_GIBBS_ENERGY
    )


@pytest.mark.parametrize("name,expected", [
    # The discarded words name the state, not another quantity.
    ("Critical temperature, K", QuantityKind.TEMPERATURE),
    ("Critical molar volume, m3/mol", QuantityKind.MOLAR_VOLUME),
    ("Azeotropic pressure, kPa", QuantityKind.PRESSURE),
    ("Eutectic composition: mole fraction", QuantityKind.MOLE_FRACTION),
    ("Upper consolute temperature, K", QuantityKind.TEMPERATURE),
    ("Mole fraction in LLG critical state", QuantityKind.MOLE_FRACTION),
    ("Boiling temperature at pressure P, K", QuantityKind.BOILING_POINT),
    ("Binary diffusion coefficient, m2/s", QuantityKind.DIFFUSION_COEFFICIENT),
    ("Refractive index (Na D-line)", QuantityKind.REFRACTIVE_INDEX),
    ("Relative permittivity at zero frequency", QuantityKind.RELATIVE_PERMITTIVITY),
    ("Mean ionic activity coefficient", QuantityKind.ACTIVITY_COEFFICIENT),
    # "at constant volume" is why the guard spells out "equilibrium constant"
    # and "law constant" instead of blocking a bare "constant".
    ("Molar heat capacity at constant volume, J/K/mol", QuantityKind.MOLAR_HEAT_CAPACITY),
    ("Molar heat capacity at saturation pressure, J/K/mol", QuantityKind.MOLAR_HEAT_CAPACITY),
])
def test_a_state_qualifier_still_resolves(name, expected):
    assert vocab.quantity_for(name) is expected, name


def test_the_enthalpy_of_mixing_keeps_its_exact_entry():
    """H^E *is* the enthalpy of mixing, so this one name has a home and must
    not be swallowed by the "of <process>" guard."""
    assert (
        vocab.quantity_for("Excess molar enthalpy (molar enthalpy of mixing), kJ/mol")
        is QuantityKind.EXCESS_MOLAR_ENTHALPY
    )


# --- out-of-scope process-state composition helper ---------------------------


def test_nonequilibrium_composition_quantity_maps_underlying_basis():
    assert (
        vocab.nonequilibrium_composition_quantity("Final mole fraction of solute")
        is QuantityKind.MOLE_FRACTION
    )
    assert (
        vocab.nonequilibrium_composition_quantity("Initial mass fraction of solute")
        is QuantityKind.MASS_FRACTION
    )
    assert (
        vocab.nonequilibrium_composition_quantity("Final molality of solute, mol/kg")
        is QuantityKind.MOLALITY
    )
    # An ordinary equilibrium composition term is not "non-equilibrium".
    assert vocab.nonequilibrium_composition_quantity("Mole fraction") is None


# --- Bug 3: molarity canonicalises to molar concentration --------------------


def test_molarity_canonicalises_to_molar_concentration():
    assert vocab.quantity_for("Molarity, mol/dm3") is QuantityKind.MOLAR_CONCENTRATION
    assert (
        vocab.quantity_for("Amount concentration (molarity), mol/dm3")
        is QuantityKind.MOLAR_CONCENTRATION
    )


def test_chained_thermoml_units_map_to_ucum():
    """ThermoML writes 'W/m/K' where the map had only 'W/(m*K)'. An unmapped
    unit leaves a UnitDefinition with a label and no ucumCode — a value with no
    scale, which the graph store then refused for the whole document."""
    from fairfluids.ingest.thermoml import vocab

    cases = {
        "Thermal conductivity, W/m/K": "W.m-1.K-1",
        "Molar conductivity, S*m2/mol": "S.m2.mol-1",
        "Volumetric heat capacity, J/K/m3": "J.K-1.m-3",
        "Joule-Thomson coefficient, kPa/K": "kPa/K",
    }
    for thermoml_name, ucum in cases.items():
        unit = vocab.unit_for(thermoml_name)
        assert unit.ucumCode == ucum, thermoml_name
        assert unit.name


# --- v3.3.2: one kind per scale, and the right reference state ---------------


@pytest.mark.parametrize("name,expected", [
    ("Henry's Law constant (mole fraction scale), kPa",
     QuantityKind.HENRY_CONSTANT_MOLE_FRACTION),
    ("Henry's Law constant (molality scale), kPa*kg/mol",
     QuantityKind.HENRY_CONSTANT_MOLALITY),
    ("Henry's Law constant (amount concentration scale), kPa*dm3/mol",
     QuantityKind.HENRY_CONSTANT_CONCENTRATION),
])
def test_each_henry_scale_is_its_own_quantity(name, expected):
    """The scale decides the dimension, and converting between them needs the
    solvent's molar mass and density — which the property itself does not
    carry."""
    assert vocab.quantity_for(name) is expected


def test_the_units_of_the_new_quantities_have_ucum_codes():
    for name, ucum in [
        ("X, m6/mol2", "m6.mol-2"),
        ("X, kPa*dm3/mol", "kPa.dm3/mol"),
        ("X, kPa*kg/mol", "kPa.kg/mol"),
        ("X, K/kPa", "K/kPa"),
        ("X, J/g", "J/g"),
    ]:
        assert vocab.unit_for(name).ucumCode == ucum, name


def test_the_reaction_equilibrium_constant_keeps_its_unstated_dimension():
    """ThermoML writes the unit as the literal "kPa^n": the exponent is the
    reaction's change in amount, so there is no code to give it. The label
    survives, the value has no scale, and the graph skips the column."""
    unit = vocab.unit_for("Equilibrium constant in terms of partial pressure, kPa^n")
    assert unit.ucumCode is None and unit.name == "kPa^n"


# -- units of dimensionless quantities (found by the 1000-file graph load) ----


@pytest.mark.parametrize("name,quantity", [
    ("(Relative) activity", "activity"),
    ("Mass ratio of solute to solvent", "mass_ratio_solute_solvent"),
    ("Amount ratio of solute to solvent", "amount_ratio_solute_solvent"),
    ("Compressibility factor", "compressibility_factor"),
    ("Ostwald coefficient", "ostwald_coefficient"),
    ("Mole fraction", "mole_fraction"),
])
def test_a_dimensionless_quantity_named_without_a_unit_gets_1(name, quantity):
    """ThermoML names these without a unit part; the unit used to become the
    quantity's name with no UCUM code, and the column was lost in the graph."""
    from fairfluids.core.lib import QuantityKind
    from fairfluids.ingest.thermoml.vocab import unit_for

    assert unit_for(name, QuantityKind(quantity)).ucumCode == "1"


def test_a_stated_but_unknown_unit_is_never_guessed_as_1():
    from fairfluids.core.lib import QuantityKind
    from fairfluids.ingest.thermoml.vocab import unit_for

    unit = unit_for("Mass fraction, %", QuantityKind.MASS_FRACTION)
    assert unit.ucumCode is None and unit.name == "%"  # a guess would be ×100


def test_a_dimensional_quantity_without_a_unit_is_not_made_dimensionless():
    from fairfluids.core.lib import QuantityKind
    from fairfluids.ingest.thermoml.vocab import unit_for

    assert unit_for("Density", QuantityKind.DENSITY).ucumCode is None
