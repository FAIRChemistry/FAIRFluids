"""
Semantic crosswalk: ThermoML text → new-schema controlled vocabulary.

The new FAIRFluids schema (``core/lib.py``) encodes semantics as enum members
(:class:`QuantityKind`, :class:`MethodType`, :class:`Phase`, :class:`LitType`)
and units as UCUM codes on :class:`UnitDefinition`. ThermoML instead carries
free-text ``ePropName`` / ``VariableType`` / ``ConstraintType`` strings of the
form ``"Quantity, unit"`` (e.g. ``"Mass density, kg/m3"``). This module resolves
those strings to the new vocabulary.

Design: quantities are matched on the *base name* (the part before the first
comma), lower-cased, so a single table covers every unit spelling. Units are
matched on the substring after the comma.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fairfluids.core.lib import (
    LitType,
    LotSource,
    LotStatus,
    MethodType,
    Phase,
    QuantityKind,
    UnitDefinition,
)
from fairfluids.core.quantity_rules import requires_applies_to as _requires_applies_to
from fairfluids.core.units import si_unit

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# QuantityKind
# ---------------------------------------------------------------------------

# Keyed by the ThermoML base name (text before the first comma), lower-cased.
_QUANTITY_MAP: dict[str, QuantityKind] = {
    # Measurement parameters: they parametrize the observation, not the
    # thermodynamic state (v3.3 D6). ThermoML carries them as <eMiscellaneous>
    # constraints ("Wavelength, nm" for refractive index, "Frequency, MHz" for
    # NMR self-diffusion / speed of sound); before v3.3 they had no
    # QuantityKind and were dropped with a warning, losing the axis.
    "wavelength": QuantityKind.WAVELENGTH,
    "frequency": QuantityKind.FREQUENCY,
    "shear rate": QuantityKind.SHEAR_RATE,
    # State variables
    "temperature": QuantityKind.TEMPERATURE,
    "pressure": QuantityKind.PRESSURE,
    "partial pressure": QuantityKind.PARTIAL_PRESSURE,
    "vapor pressure": QuantityKind.VAPOR_PRESSURE,
    "vapor or sublimation pressure": QuantityKind.VAPOR_PRESSURE,
    # Composition
    "mole fraction": QuantityKind.MOLE_FRACTION,
    "mass fraction": QuantityKind.MASS_FRACTION,
    "volume fraction": QuantityKind.VOLUME_FRACTION,
    "molality": QuantityKind.MOLALITY,
    "amount concentration (molarity)": QuantityKind.MOLAR_CONCENTRATION,
    # "Molarity" is the same physical quantity as amount concentration; map both
    # to MOLAR_CONCENTRATION so the composition pipeline treats them identically
    # (the standalone MOLARITY enum was otherwise orphaned — never in the
    # builder's composition set nor convertible — see docs/data-model-comparison).
    "molarity": QuantityKind.MOLAR_CONCENTRATION,
    "mass concentration": QuantityKind.MASS_CONCENTRATION,
    "water activity": QuantityKind.WATER_ACTIVITY,
    # Volumetric
    "mass density": QuantityKind.DENSITY,
    "density": QuantityKind.DENSITY,
    "molar volume": QuantityKind.MOLAR_VOLUME,
    "specific volume": QuantityKind.SPECIFIC_VOLUME,
    "excess molar volume": QuantityKind.EXCESS_MOLAR_VOLUME,
    "isothermal compressibility": QuantityKind.ISOTHERMAL_COMPRESSIBILITY,
    "isobaric expansion coefficient": QuantityKind.ISOBARIC_EXPANSION_COEFFICIENT,
    "isobaric coefficient of expansion": QuantityKind.ISOBARIC_EXPANSION_COEFFICIENT,
    # Transport
    "dynamic viscosity": QuantityKind.VISCOSITY,
    "shear viscosity": QuantityKind.VISCOSITY,
    "viscosity": QuantityKind.VISCOSITY,
    "kinematic viscosity": QuantityKind.KINEMATIC_VISCOSITY,
    "thermal conductivity": QuantityKind.THERMAL_CONDUCTIVITY,
    "electrical conductivity": QuantityKind.ELECTRICAL_CONDUCTIVITY,
    "conductivity": QuantityKind.ELECTRICAL_CONDUCTIVITY,
    "diffusion coefficient": QuantityKind.DIFFUSION_COEFFICIENT,
    "self diffusion coefficient": QuantityKind.SELF_DIFFUSION_COEFFICIENT,
    "self-diffusion coefficient": QuantityKind.SELF_DIFFUSION_COEFFICIENT,
    # Thermodynamic
    "molar enthalpy": QuantityKind.MOLAR_ENTHALPY,
    "excess molar enthalpy": QuantityKind.EXCESS_MOLAR_ENTHALPY,
    "excess molar enthalpy (molar enthalpy of mixing)": QuantityKind.EXCESS_MOLAR_ENTHALPY,
    "excess molar gibbs energy": QuantityKind.EXCESS_MOLAR_GIBBS_ENERGY,
    "excess molar heat capacity": QuantityKind.EXCESS_MOLAR_HEAT_CAPACITY,
    # Process quantities (v3.3.1). Exact entries, because the substring
    # fallback would read every one of them as the bare state function — which
    # is what it did until the discarded-word guard below went in.
    "molar enthalpy of transition or fusion": QuantityKind.MOLAR_ENTHALPY_OF_TRANSITION,
    "molar enthalpy of transition": QuantityKind.MOLAR_ENTHALPY_OF_TRANSITION,
    "molar enthalpy of fusion": QuantityKind.MOLAR_ENTHALPY_OF_TRANSITION,
    "molar enthalpy of vaporization or sublimation": (
        QuantityKind.MOLAR_ENTHALPY_OF_VAPORIZATION
    ),
    "molar enthalpy of vaporization": QuantityKind.MOLAR_ENTHALPY_OF_VAPORIZATION,
    "molar enthalpy of sublimation": QuantityKind.MOLAR_ENTHALPY_OF_VAPORIZATION,
    "molar enthalpy of solution": QuantityKind.MOLAR_ENTHALPY_OF_SOLUTION,
    "molar enthalpy of dilution": QuantityKind.MOLAR_ENTHALPY_OF_DILUTION,
    "molar enthalpy of mixing with solvent": QuantityKind.MOLAR_ENTHALPY_OF_MIXING,
    "molar enthalpy of mixing": QuantityKind.MOLAR_ENTHALPY_OF_MIXING,
    "molar enthalpy of reaction": QuantityKind.MOLAR_ENTHALPY_OF_REACTION,
    "molar entropy of reaction": QuantityKind.MOLAR_ENTROPY_OF_REACTION,
    "molar gibbs energy of reaction": QuantityKind.MOLAR_GIBBS_ENERGY_OF_REACTION,
    "molar internal energy of reaction at constant volume": (
        QuantityKind.MOLAR_INTERNAL_ENERGY_OF_REACTION
    ),
    "specific internal energy of reaction at constant volume": (
        QuantityKind.SPECIFIC_INTERNAL_ENERGY_OF_REACTION
    ),
    # Relative molar quantities (v3.3.2). Until these kinds existed the
    # fallback guard refused the names outright — "Apparent molar volume" is
    # not a molar volume, and saying so was all the vocabulary could do.
    "apparent molar volume": QuantityKind.APPARENT_MOLAR_VOLUME,
    "apparent molar enthalpy": QuantityKind.APPARENT_MOLAR_ENTHALPY,
    "apparent molar heat capacity": QuantityKind.APPARENT_MOLAR_HEAT_CAPACITY,
    "partial molar volume": QuantityKind.PARTIAL_MOLAR_VOLUME,
    "partial molar enthalpy": QuantityKind.PARTIAL_MOLAR_ENTHALPY,
    # Bulk properties that share a name stem with another quantity, and so
    # could only ever have arrived here as an exact entry (v3.3.2).
    "amount density": QuantityKind.AMOUNT_DENSITY,
    "heat capacity at constant pressure per volume": (
        QuantityKind.VOLUMETRIC_HEAT_CAPACITY
    ),
    "molar conductivity": QuantityKind.MOLAR_CONDUCTIVITY,
    "thermal diffusivity": QuantityKind.THERMAL_DIFFUSIVITY,
    "thermal pressure coefficient": QuantityKind.THERMAL_PRESSURE_COEFFICIENT,
    "joule-thomson coefficient": QuantityKind.JOULE_THOMSON_COEFFICIENT,
    "compressibility factor": QuantityKind.COMPRESSIBILITY_FACTOR,
    "2nd virial coefficient": QuantityKind.SECOND_VIRIAL_COEFFICIENT,
    "3rd virial coefficient": QuantityKind.THIRD_VIRIAL_COEFFICIENT,
    "molar enthalpy function {hm(t)-hm(0)}/t": QuantityKind.MOLAR_ENTHALPY_FUNCTION,
    "(relative) activity": QuantityKind.ACTIVITY,
    "relative activity": QuantityKind.ACTIVITY,
    "activity": QuantityKind.ACTIVITY,
    "fugacity coefficient": QuantityKind.FUGACITY_COEFFICIENT,
    "ostwald coefficient": QuantityKind.OSTWALD_COEFFICIENT,
    # One quantity per scale: the scale decides the dimension, and no
    # conversion between them exists without the solvent's molar mass and
    # density.
    "henry's law constant (mole fraction scale)": (
        QuantityKind.HENRY_CONSTANT_MOLE_FRACTION
    ),
    "henry's law constant (molality scale)": QuantityKind.HENRY_CONSTANT_MOLALITY,
    "henry's law constant (amount concentration scale)": (
        QuantityKind.HENRY_CONSTANT_CONCENTRATION
    ),
    "equilibrium constant in terms of mole fraction": (
        QuantityKind.EQUILIBRIUM_CONSTANT_MOLE_FRACTION
    ),
    "equilibrium constant in terms of partial pressure": (
        QuantityKind.EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE
    ),
    "thermodynamic equilibrium constant": (
        QuantityKind.THERMODYNAMIC_EQUILIBRIUM_CONSTANT
    ),
    # Component-specific composition measures that are not simplex fractions.
    "amount ratio of solute to solvent": QuantityKind.AMOUNT_RATIO_SOLUTE_SOLVENT,
    "mass ratio of solute to solvent": QuantityKind.MASS_RATIO_SOLUTE_SOLVENT,
    "ratio of amount of solute to mass of solution": (
        QuantityKind.SOLUTE_AMOUNT_PER_SOLUTION_MASS
    ),
    "molar entropy": QuantityKind.MOLAR_ENTROPY,
    "molar heat capacity": QuantityKind.MOLAR_HEAT_CAPACITY,
    "molar heat capacity at constant pressure": QuantityKind.MOLAR_HEAT_CAPACITY,
    "heat capacity": QuantityKind.MOLAR_HEAT_CAPACITY,
    "heat capacity at constant pressure": QuantityKind.MOLAR_HEAT_CAPACITY,
    "specific heat capacity": QuantityKind.SPECIFIC_HEAT_CAPACITY,
    "specific heat capacity at constant pressure": QuantityKind.SPECIFIC_HEAT_CAPACITY,
    "molar gibbs energy": QuantityKind.MOLAR_GIBBS_ENERGY,
    "molar gibbs free energy": QuantityKind.MOLAR_GIBBS_ENERGY,
    # Interfacial / optical / acoustic / electric
    "surface tension": QuantityKind.SURFACE_TENSION,
    "surface tension liquid-gas": QuantityKind.SURFACE_TENSION,
    "interfacial tension": QuantityKind.INTERFACIAL_TENSION,
    "refractive index": QuantityKind.REFRACTIVE_INDEX,
    "relative permittivity": QuantityKind.RELATIVE_PERMITTIVITY,
    "relative permittivity (dielectric constant)": QuantityKind.RELATIVE_PERMITTIVITY,
    "speed of sound": QuantityKind.SPEED_OF_SOUND,
    # Solution chemistry
    "activity coefficient": QuantityKind.ACTIVITY_COEFFICIENT,
    "osmotic coefficient": QuantityKind.OSMOTIC_COEFFICIENT,
    "ph": QuantityKind.PH,
    # Phase-transition temperatures
    "boiling point": QuantityKind.BOILING_POINT,
    "boiling temperature": QuantityKind.BOILING_POINT,
    "normal boiling temperature": QuantityKind.BOILING_POINT,
    "melting point": QuantityKind.MELTING_POINT,
    "melting temperature": QuantityKind.MELTING_POINT,
    "normal melting temperature": QuantityKind.MELTING_POINT,
    "eutectic temperature": QuantityKind.EUTECTIC_TEMPERATURE,
    "glass transition temperature": QuantityKind.GLASS_TRANSITION_TEMPERATURE,
}

def base_name(thermoml_name: str) -> str:
    """Return the lower-cased quantity base name (text before the first comma).

    A leading ``"Solvent: "`` qualifier is stripped — a solvent mole fraction
    is still a mole fraction as far as the quantity vocabulary is concerned.
    """
    name = thermoml_name.split(",", 1)[0].strip()
    if name.lower().startswith("solvent:"):
        name = name.split(":", 1)[1].strip()
    return name.lower()


# The substring fallback keeps a name like "Critical temperature" usable: the
# words it discards name the *state* a temperature was measured in, not another
# quantity. It is only safe while that holds, so the guard reads the discarded
# words.
#
# An earlier version blocked four leading qualifiers (initial/final/apparent/
# partial) and so let every other position through: "Molar conductivity,
# S*m2/mol" became ELECTRICAL_CONDUCTIVITY (310 declarations in the reference
# corpus) and "Excess molar Gibbs energy" became MOLAR_GIBBS_ENERGY. Four of
# these are caught downstream, by a unit that will not convert to the
# quantity's canonical one — S.m2.mol-1 is not S/m. The rest are not caught
# anywhere: an equilibrium constant "in terms of mole fraction" is
# dimensionless, so it enters the graph as a composition.
#
# A blocked name is skipped with a warning, which costs the property. That is
# the lesser loss: the quantities these names denote (molar conductivity,
# volumetric heat capacity, amount density, the enthalpies/entropies of a
# process, the excess functions beyond enthalpy and volume) have no
# QuantityKind in v3.3, and minting them is a spec decision. Until then the
# number is better absent than labelled as a quantity it is not.
#
# Matched against the discarded words padded with spaces, so these are whole
# words. "equilibrium constant" and "law constant" are spelled out because a
# bare "constant" would also block "Molar heat capacity at constant volume",
# where "at constant volume" does name a state.
_QUANTITY_CHANGING_TERMS = (
    "amount",  # "Amount density, mol/m3" is not a mass density
    "molar",  # "Molar conductivity" is not a conductivity
    "excess",  # an excess function is not the absolute quantity
    "apparent",
    "partial",
    "initial",  # non-equilibrium process states
    "final",
    "per volume",  # "… per volume" rebases a molar quantity
    "per mass",
    "equilibrium constant",
    "law constant",
    "function",  # "Molar enthalpy function {Hm(T)-Hm(0)}/T" is an entropy
    "coefficient",  # "Thermal pressure coefficient, kPa/K" is not a pressure
    # "<quantity> of <process>": the change across a process, not the state
    # function. ThermoML's enthalpy of fusion, solution, vaporization, reaction
    # and dilution come through here (6394 declarations in the reference
    # corpus) and have no QuantityKind of their own; the enthalpy of *mixing*
    # does, as the exact entry "excess molar enthalpy (molar enthalpy of
    # mixing)", and resolves before the fallback.
    "of",
)


def _discarded_terms(key: str, keyword: str) -> list[str]:
    """Quantity-changing words the substring fallback would throw away."""
    padded = f" {key.replace(keyword, ' ')} "
    return [t for t in _QUANTITY_CHANGING_TERMS if f" {t} " in padded]


def quantity_for(thermoml_name: str) -> Optional[QuantityKind]:
    """Resolve a ThermoML property/variable/constraint name to a QuantityKind."""
    key = base_name(thermoml_name)
    q = _QUANTITY_MAP.get(key)
    if q is not None:
        return q

    # Fallback: longest keyword contained in the base name wins.
    matches = [(k, v) for k, v in _QUANTITY_MAP.items() if k in key]
    if matches:
        keyword, quantity = max(matches, key=lambda kv: len(kv[0]))
        discarded = _discarded_terms(key, keyword)
        if discarded:
            logger.warning(
                "Qualified quantity not mapped (fallback blocked by %s): %r",
                ", ".join(repr(t) for t in discarded),
                thermoml_name,
            )
            return None
        return quantity

    logger.warning("No QuantityKind mapping for ThermoML name: %r", thermoml_name)
    return None


# ---------------------------------------------------------------------------
# Non-equilibrium (process-state) composition terms — out of scope
# ---------------------------------------------------------------------------
#
# ThermoML's eComponentComposition includes *process-state* compositions —
# "Initial/Final mole/mass fraction (or molality) of solute" — that describe a
# reaction/mixing endpoint rather than the equilibrium composition this model
# targets. The substring fallback would silently read them as ordinary
# fractions/molality and pin them as the series composition (and two terms for
# one solute would overwrite). The builder instead warns and disregards them by
# default; ``nonequilibrium_composition_quantity`` names the underlying basis so
# an opt-in caller can resolve them anyway (best effort).
_NONEQUILIBRIUM_COMPOSITION: dict[str, QuantityKind] = {
    "initial mole fraction of solute": QuantityKind.MOLE_FRACTION,
    "final mole fraction of solute": QuantityKind.MOLE_FRACTION,
    "initial mass fraction of solute": QuantityKind.MASS_FRACTION,
    "final mass fraction of solute": QuantityKind.MASS_FRACTION,
    "initial molality of solute": QuantityKind.MOLALITY,
    "final molality of solute": QuantityKind.MOLALITY,
}


def nonequilibrium_composition_quantity(thermoml_name: str) -> Optional[QuantityKind]:
    """QuantityKind for an out-of-scope *process-state* composition term.

    Returns the underlying composition basis (mole/mass fraction, molality) for
    an ``Initial/Final … of solute`` term, else ``None``. The builder uses a
    non-``None`` result to detect and (by default) disregard these terms; with
    the opt-in flag it resolves them via the returned basis.
    """
    return _NONEQUILIBRIUM_COMPOSITION.get(base_name(thermoml_name))


# Re-exported from the schema-level single source of truth so the producer and
# the validator (rule ``SS002``) share one ``appliesTo`` classification.
requires_applies_to = _requires_applies_to


# ---------------------------------------------------------------------------
# Composition-defining *ratio* terms
# ---------------------------------------------------------------------------
#
# ThermoML pins DES/LTTM compositions with amount/mass ratios rather than mole
# fractions. These are not ``QuantityKind`` fractions, so ``quantity_for`` maps
# them to ``None`` — and the builder would drop them, leaving the composition
# incomplete. They are instead classified here and routed into the composition
# reconstruction (see ``core.composition`` and the builder). The tag names
# match the canonical FAIRFluids converter for cross-referenceability.
_COMPOSITION_RATIO_KINDS: dict[str, str] = {
    "solvent: amount ratio of component to other component of binary solvent":
        "binary_solvent_amount_ratio",
    "solvent: mass ratio of component to other component of binary solvent":
        "binary_solvent_mass_ratio",
    "amount ratio of solute to solvent": "solute_solvent_amount_ratio",
    "mass ratio of solute to solvent": "solute_solvent_mass_ratio",
}


def composition_ratio_kind(thermoml_name: str) -> Optional[str]:
    """Classify a composition-defining ratio term, or ``None`` if not one.

    Returns a canonical tag (``"binary_solvent_amount_ratio"``,
    ``"solute_solvent_amount_ratio"`` …) used by the composition reconstruction.
    The unit suffix after the first comma (rare for ratios) is ignored.
    """
    key = thermoml_name.split(",", 1)[0].strip().lower()
    return _COMPOSITION_RATIO_KINDS.get(key)


# ---------------------------------------------------------------------------
# Amount-per-mass composition terms (mol/kg, but not molality)
# ---------------------------------------------------------------------------
#
# Two ThermoML measures are amount-per-mass yet distinct from molality (which is
# per kg of *solvent*). Both close to mole fraction with molar masses only — no
# density — so they are classified here and reconstructed by the builder rather
# than dropped: solute per kg of *solution*, and a solvent component per kg of
# the (total) *solvent*.
_COMPOSITION_MASSBASIS_KINDS: dict[str, str] = {
    "ratio of amount of solute to mass of solution": "solute_per_solution_mass",
    "solvent: ratio of amount of component to mass of solvent":
        "solvent_amount_per_solvent_mass",
}


def composition_massbasis_kind(thermoml_name: str) -> Optional[str]:
    """Classify an amount-per-mass composition term (mol/kg, not molality).

    Returns ``"solute_per_solution_mass"`` (mol solute per kg solution) or
    ``"solvent_amount_per_solvent_mass"`` (mol solvent component per kg solvent),
    else ``None``. The unit suffix after the first comma is ignored.
    """
    key = thermoml_name.split(",", 1)[0].strip().lower()
    return _COMPOSITION_MASSBASIS_KINDS.get(key)


# ---------------------------------------------------------------------------
# Units (UCUM)
# ---------------------------------------------------------------------------

# Canonical unit substring → (UCUM code, human-readable name).
_UNIT_MAP: dict[str, tuple[str, str]] = {
    "K": ("K", "kelvin"),
    "Pa": ("Pa", "pascal"),
    "kPa": ("kPa", "kilopascal"),
    "MPa": ("MPa", "megapascal"),
    "bar": ("bar", "bar"),
    "Pa*s": ("Pa.s", "pascal second"),
    "mPa*s": ("mPa.s", "millipascal second"),
    "m2/s": ("m2/s", "square metre per second"),
    "mm2/s": ("mm2/s", "square millimetre per second"),
    "kg/m3": ("kg/m3", "kilogram per cubic metre"),
    "g/cm3": ("g/cm3", "gram per cubic centimetre"),
    "mol/kg": ("mol/kg", "mole per kilogram"),
    "mol/dm3": ("mol/L", "mole per litre"),
    "mol/m3": ("mol/m3", "mole per cubic metre"),
    "m3/mol": ("m3/mol", "cubic metre per mole"),
    "cm3/mol": ("cm3/mol", "cubic centimetre per mole"),
    "m3/kg": ("m3/kg", "cubic metre per kilogram"),
    "J/mol": ("J/mol", "joule per mole"),
    "kJ/mol": ("kJ/mol", "kilojoule per mole"),
    "J/(mol*K)": ("J.mol-1.K-1", "joule per mole per kelvin"),
    "J/K/mol": ("J.mol-1.K-1", "joule per mole per kelvin"),
    "J/(kg*K)": ("J.kg-1.K-1", "joule per kilogram per kelvin"),
    "J/K/kg": ("J.kg-1.K-1", "joule per kilogram per kelvin"),
    "S/m": ("S/m", "siemens per metre"),
    "mS/cm": ("mS/cm", "millisiemens per centimetre"),
    "W/(m*K)": ("W.m-1.K-1", "watt per metre per kelvin"),
    # ThermoML writes the chained form for these; a missing mapping used to
    # leave a UnitDefinition with a label and no ucumCode, which the graph
    # store then rejected for the whole document.
    "S*m2/mol": ("S.m2.mol-1", "siemens square metre per mole"),
    "J/K/m3": ("J.K-1.m-3", "joule per kelvin per cubic metre"),
    "kPa/K": ("kPa/K", "kilopascal per kelvin"),
    "m6/mol2": ("m6.mol-2", "sixth power metre per square mole"),
    "kPa*dm3/mol": ("kPa.dm3/mol", "kilopascal cubic decimetre per mole"),
    "kPa*kg/mol": ("kPa.kg/mol", "kilopascal kilogram per mole"),
    "K/kPa": ("K/kPa", "kelvin per kilopascal"),
    "J/g": ("J/g", "joule per gram"),
    "N/m": ("N/m", "newton per metre"),
    "mN/m": ("mN/m", "millinewton per metre"),
    "m/s": ("m/s", "metre per second"),
    "1/Pa": ("/Pa", "inverse pascal"),
    "1/kPa": ("/kPa", "inverse kilopascal"),
    "1/K": ("/K", "inverse kelvin"),
    "nm": ("nm", "nanometre"),
    "1/s": ("/s", "reciprocal second"),
    "s-1": ("/s", "reciprocal second"),
    "MHz": ("MHz", "megahertz"),
    "mol": ("mol", "mole"),
    "kg": ("kg", "kilogram"),
}

# Spelling variants → canonical key above.
_UNIT_ALIASES: dict[str, str] = {
    "Pa·s": "Pa*s",
    "Pas": "Pa*s",
    "Pa.s": "Pa*s",
    "Pa s": "Pa*s",
    "mPa·s": "mPa*s",
    "mPa.s": "mPa*s",
    "m^2/s": "m2/s",
    "m²/s": "m2/s",
    "kg/m^3": "kg/m3",
    "kg/m³": "kg/m3",
    "kg m^-3": "kg/m3",
    "g/cm^3": "g/cm3",
    "g/cm³": "g/cm3",
    "cm^3/mol": "cm3/mol",
    "m^3/mol": "m3/mol",
    "m^3/kg": "m3/kg",
    "J/(mol·K)": "J/(mol*K)",
    "J/(mol K)": "J/(mol*K)",
    "J mol^-1": "J/mol",
    "kJ mol^-1": "kJ/mol",
    "W/(m·K)": "W/(m*K)",
    "W/m/K": "W/(m*K)",
    "W m^-1 K^-1": "W/(m*K)",
    "S*m^2/mol": "S*m2/mol",
    "S·m2/mol": "S*m2/mol",
}


def _canonical_unit(unit_str: str) -> Optional[str]:
    if unit_str in _UNIT_MAP:
        return unit_str
    alias = _UNIT_ALIASES.get(unit_str)
    if alias:
        return alias
    stripped = unit_str.replace(" ", "")
    if stripped in _UNIT_MAP:
        return stripped
    if stripped in _UNIT_ALIASES:
        return _UNIT_ALIASES[stripped]
    return None


def dimensionless() -> UnitDefinition:
    """The UCUM ``"1"`` unit used for fractions and other pure numbers."""
    return UnitDefinition(ucumCode="1", name="dimensionless")


def unit_for(thermoml_name: str, quantity: Any = None) -> UnitDefinition:
    """Build a :class:`UnitDefinition` from a ThermoML ``"Quantity, unit"`` string.

    ThermoML names a dimensionless quantity without a unit part ("Mole
    fraction", "(Relative) activity", "Compressibility factor"). With the
    *quantity* given, that is read off the unit registry: a quantity whose SI
    unit is ``1`` and whose name states no unit gets ``1``. Before, three hand
    lists in the builder decided this, and every dimensionless kind they missed
    got its *name* as a unit label with no UCUM code — and lost its column in
    the graph. A unit that *is* stated but unknown stays a warning with the raw
    label: guessing ``1`` for a "%" would be a silent factor of 100.
    """
    stated = thermoml_name.split(",", 1)[1].strip() if "," in thermoml_name else ""
    if not stated:
        if quantity is None or si_unit(quantity) == "1":
            return dimensionless()
        logger.warning("No unit stated for dimensional %r (%r)", quantity, thermoml_name)
        return UnitDefinition(name=thermoml_name.strip())

    canonical = _canonical_unit(stated)
    if canonical:
        ucum, name = _UNIT_MAP[canonical]
        return UnitDefinition(ucumCode=ucum, name=name)

    logger.warning("No UCUM mapping for unit %r (from %r)", stated, thermoml_name)
    return UnitDefinition(name=stated)


# ---------------------------------------------------------------------------
# MethodType
# ---------------------------------------------------------------------------

_METHOD_MAP: dict[str, MethodType] = {
    "measured": MethodType.EXPERIMENTAL,
    "experimental": MethodType.EXPERIMENTAL,
    "correlation": MethodType.CORRELATION,
    "group contribution": MethodType.CORRELATION,
    "corresponding states": MethodType.CORRELATION,
    "molecular dynamics": MethodType.SIMULATION,
    "monte carlo": MethodType.SIMULATION,
    "simulated": MethodType.SIMULATION,
    "ab initio": MethodType.PREDICTION,
    "dft": MethodType.PREDICTION,
    "quantum chemistry": MethodType.PREDICTION,
    "semiempirical quantum methods": MethodType.PREDICTION,
    "calculated": MethodType.PREDICTION,
    "literature": MethodType.LITERATURE,
}


def method_type_for(raw: Optional[str]) -> Optional[MethodType]:
    """Resolve a ThermoML method hint to a :class:`MethodType`."""
    if not raw:
        return None
    lower = raw.lower()
    if lower in _METHOD_MAP:
        return _METHOD_MAP[lower]
    for key, val in _METHOD_MAP.items():
        if key in lower:
            return val
    return None


# ---------------------------------------------------------------------------
# Phase
# ---------------------------------------------------------------------------

_PHASE_MAP: dict[str, Phase] = {
    "liquid": Phase.LIQUID,
    "liquid mixture": Phase.LIQUID,
    "solution": Phase.LIQUID,
    "gas": Phase.GAS,
    "ideal gas": Phase.GAS,
    "vapor": Phase.GAS,
    "crystal": Phase.CRYSTALLIZED,
    "crystalline solid": Phase.CRYSTALLIZED,
    "solid": Phase.SOLID,
    "supercritical": Phase.SUPERCRITICAL,
    "supercritical fluid": Phase.SUPERCRITICAL,
    "glass": Phase.GLASSY,
}


def phase_for(raw: Optional[str]) -> Optional[Phase]:
    """Resolve a ThermoML phase string to a :class:`Phase`."""
    if not raw:
        return None
    lower = raw.strip().lower()
    if lower in _PHASE_MAP:
        return _PHASE_MAP[lower]
    for key, val in _PHASE_MAP.items():
        if key in lower:
            return val
    return None


# ---------------------------------------------------------------------------
# LitType
# ---------------------------------------------------------------------------

_LIT_TYPE_MAP: dict[str, LitType] = {
    "journal": LitType.JOURNAL,
    "book": LitType.BOOK,
    "report": LitType.REPORT,
    "patent": LitType.PATENT,
    "thesis": LitType.THESIS,
    "conferenceproceedings": LitType.CONFERENCE_PROCEEDINGS,
    "conference proceedings": LitType.CONFERENCE_PROCEEDINGS,
    "personalcorrespondence": LitType.PERSONAL_CORRESPONDENCE,
    "personal correspondence": LitType.PERSONAL_CORRESPONDENCE,
    "unspecified": LitType.UNSPECIFIED,
}


def lit_type_for(raw: Optional[str]) -> Optional[LitType]:
    """Resolve a ThermoML ``eType`` string to a :class:`LitType`."""
    if not raw:
        return None
    return _LIT_TYPE_MAP.get(raw.strip().lower())


# ---------------------------------------------------------------------------
# Chemical lots (Compound/Sample): eSource and eStatus
# ---------------------------------------------------------------------------

#: ThermoML eSampleSource -> LotSource. Bijective, so the exporter inverts it.
SAMPLE_SOURCE: dict[str, LotSource] = {
    "Commercial source": LotSource.COMMERCIAL,
    "Synthesized by the authors": LotSource.SYNTHESIZED_BY_AUTHORS,
    "Synthesized by others": LotSource.SYNTHESIZED_BY_OTHERS,
    "Standard Reference Material (SRM)": LotSource.REFERENCE_MATERIAL,
    "Isolated from a natural product": LotSource.NATURAL_PRODUCT,
    "Not stated in the document": LotSource.NOT_STATED,
    "No sample used": LotSource.NO_SAMPLE,
}

#: ThermoML eSampleStatus -> LotStatus. Bijective.
SAMPLE_STATUS: dict[str, LotStatus] = {
    "notDescribed": LotStatus.NOT_DESCRIBED,
    "noSample": LotStatus.NO_SAMPLE,
    "previousPaper": LotStatus.PREVIOUS_PAPER,
    "unknown": LotStatus.UNKNOWN,
}
