"""Vocabulary crosswalk tests — quantity classification edge cases.

Covers the substring-fallback guard (Bug 2) that stops qualified quantities
being silently mislabelled, the out-of-scope process-state composition helper,
and the molarity → molar-concentration canonicalisation (Bug 3).
"""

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
