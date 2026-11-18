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
    # "…molar volume" is a substring of these, but they are distinct quantities.
    assert vocab.quantity_for("Apparent molar volume, m3/mol") is None
    assert vocab.quantity_for("Partial molar volume, m3/mol") is None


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


@pytest.mark.parametrize("name", [
    "Molar conductivity, S*m2/mol",
    "Amount density, mol/m3",
    "Heat capacity at constant pressure per volume, J/K/m3",
    "Thermal pressure coefficient, kPa/K",
    "Equilibrium constant in terms of mole fraction",
    "Equilibrium constant in terms of partial pressure, kPa^n",
    "Henry's Law constant (molality scale), kPa*kg/mol",
    "Henry's Law constant (mole fraction scale), kPa",
    "Molar enthalpy function {Hm(T)-Hm(0)}/T, J/K/mol",
])
def test_a_different_quantity_is_left_unmapped(name):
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
