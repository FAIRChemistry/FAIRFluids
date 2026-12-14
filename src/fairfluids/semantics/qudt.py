"""
QUDT crosswalk for FAIRFluids (v3.3) documents.

Turns the schema's ``QuantityKind`` enum values and ``UnitDefinition.ucumCode``
strings into resolvable QUDT IRIs (QUDT release pinned in
``verify_qudt.QUDT_VERSION``). The FAIRFluids value is never *replaced* by the
QUDT IRI — ``"excess_molar_enthalpy"`` and ``"molar_enthalpy_of_solution"``
share the QUDT kind ``MolarEnergy`` — so RDF carries both:
``fairfluids:quantity "density"`` and ``qudt:hasQuantityKind quantitykind:Density``.

Two ways to use it, mirroring the two binding points:

* **At runtime** (no schema regeneration): :func:`apply` returns the document
  as lossless JSON-LD (:mod:`fairfluids.export.rdf`).
* **At the source** (md-models): the same prefixes + attribute ``Term:``
  annotations live in ``specifications/model3.3.md`` so md-models bakes them into
  the generated ``@context``. The *per-value* crosswalk below (``density`` ->
  QUDT ``Density``) is value-level and stays here, because md-models term
  annotations bind *properties*, not individual enum values.

The QUDT local names are curated by hand; :data:`APPROXIMATE` lists the kinds
mapped to a broader QUDT concept and what that loses, :data:`UNMAPPED` the ones
QUDT has nothing for and why. ``verify_qudt`` checks every mapping against the
pinned release (live, same dimension as ``core.units.SI_UNIT``).
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Optional

from fairfluids.core import units as _units
from fairfluids.core.lib import QuantityKind

# ---------------------------------------------------------------------------
# Namespaces
# ---------------------------------------------------------------------------

PREFIXES: dict[str, str] = {
    "qudt": "http://qudt.org/schema/qudt/",
    "quantitykind": "http://qudt.org/vocab/quantitykind/",
    "unit": "http://qudt.org/vocab/unit/",
    "schema": "https://schema.org/",
    "prov": "http://www.w3.org/ns/prov#",
}

# ---------------------------------------------------------------------------
# QuantityKind -> QUDT quantitykind local name (keyed by enum member name)
# ---------------------------------------------------------------------------

_QUANTITYKIND_LOCAL: dict[str, str] = {
    # State variables
    "TEMPERATURE": "ThermodynamicTemperature",
    "PRESSURE": "Pressure",
    "PARTIAL_PRESSURE": "PartialPressure",
    "VAPOR_PRESSURE": "VapourPressure",  # 3.2.0 renamed VaporPressure (deprecated)
    # Composition
    "MOLE_FRACTION": "AmountOfSubstanceFraction",
    "MASS_FRACTION": "MassFraction",
    "VOLUME_FRACTION": "VolumeFraction",
    "MOLALITY": "MolalityOfSolute",
    "MOLAR_CONCENTRATION": "AmountOfSubstanceConcentration",
    "MOLARITY": "AmountOfSubstanceConcentration",
    "MASS_CONCENTRATION": "MassConcentration",
    "WATER_CONTENT_MASS": "MassFractionOfWater",  # ISO 80000-9 w(H2O)
    # Volumetric
    "DENSITY": "Density",
    "AMOUNT_DENSITY": "AmountOfSubstancePerVolume",  # "molar density" of the fluid
    "MOLAR_VOLUME": "MolarVolume",
    "SPECIFIC_VOLUME": "SpecificVolume",
    "ISOTHERMAL_COMPRESSIBILITY": "IsothermalCompressibility",
    "ISOBARIC_EXPANSION_COEFFICIENT": "CubicExpansionCoefficient",  # alpha_V = (1/V) dV/dT
    "THERMAL_PRESSURE_COEFFICIENT": "PressureCoefficient",  # beta = (dp/dT)_V
    "COMPRESSIBILITY_FACTOR": "CompressibilityFactor",  # Z
    # Transport
    "VISCOSITY": "DynamicViscosity",
    "KINEMATIC_VISCOSITY": "KinematicViscosity",
    "THERMAL_CONDUCTIVITY": "ThermalConductivity",
    "THERMAL_DIFFUSIVITY": "ThermalDiffusivity",
    # kappa of an electrolyte solution (IUPAC): what ILs, DES and salt
    # solutions report. Conductivity was deprecated in 3.1.11; its successor
    # ElectricConductivity is the general (solid-state) kind.
    "ELECTRICAL_CONDUCTIVITY": "ElectrolyticConductivity",
    "MOLAR_CONDUCTIVITY": "MolarConductivity",
    "DIFFUSION_COEFFICIENT": "DiffusionCoefficient",
    "SELF_DIFFUSION_COEFFICIENT": "DiffusionCoefficient",  # approx
    # Thermodynamic
    "MOLAR_ENTROPY": "MolarEntropy",
    "MOLAR_HEAT_CAPACITY": "MolarHeatCapacity",
    "SPECIFIC_HEAT_CAPACITY": "SpecificHeatCapacity",
    "VOLUMETRIC_HEAT_CAPACITY": "VolumetricHeatCapacity",
    "ACTIVITY_COEFFICIENT": "ActivityCoefficient",
    "OSMOTIC_COEFFICIENT": "OsmoticCoefficient",  # ISO 80000-9 phi
    # Henry and equilibrium constants (one QuantityKind per scale)
    "HENRY_CONSTANT_CONCENTRATION": "HenrysLawVolatilityConstant",  # p/c, Pa.m3/mol
    "EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE": "EquilibriumConstantBasedOnPressure",  # Kp = prod p_B^nu_B
    "THERMODYNAMIC_EQUILIBRIUM_CONSTANT": "EquilibriumConstant",
    # Phase-transition temperatures
    "BOILING_POINT": "BoilingPoint",
    "MELTING_POINT": "MeltingPoint",
    # Interfacial / optical / acoustic / spectroscopic
    "SURFACE_TENSION": "SurfaceTension",
    "INTERFACIAL_TENSION": "SurfaceTension",         # approx
    "REFRACTIVE_INDEX": "RefractiveIndex",
    "RELATIVE_PERMITTIVITY": "PermittivityRatio",
    "SPEED_OF_SOUND": "SpeedOfSound",
    "FREQUENCY": "Frequency",
    "WAVELENGTH": "Wavelength",
    # Superclass only (see APPROXIMATE for what each loses). QUDT has no
    # molar-enthalpy kind; MolarEnergy is its J/mol class (defined as U/n, but
    # ChemicalPotential sits under it too). Decided by the user 2026-11-20:
    # a superclass at the level of the unit dimension is acceptable.
    "MOLAR_ENTHALPY": "MolarEnergy",
    "MOLAR_ENTHALPY_OF_TRANSITION": "MolarEnergy",
    "MOLAR_ENTHALPY_OF_SOLUTION": "MolarEnergy",
    "MOLAR_ENTHALPY_OF_VAPORIZATION": "MolarEnergy",
    "MOLAR_ENTHALPY_OF_MIXING": "MolarEnergy",
    "MOLAR_ENTHALPY_OF_DILUTION": "MolarEnergy",
    "MOLAR_ENTHALPY_OF_REACTION": "MolarEnergy",
    "EXCESS_MOLAR_ENTHALPY": "MolarEnergy",
    "PARTIAL_MOLAR_ENTHALPY": "MolarEnergy",
    "APPARENT_MOLAR_ENTHALPY": "MolarEnergy",
    "MOLAR_GIBBS_ENERGY": "MolarEnergy",
    "EXCESS_MOLAR_GIBBS_ENERGY": "MolarEnergy",
    "MOLAR_GIBBS_ENERGY_OF_REACTION": "MolarEnergy",
    "ET30": "MolarEnergy",
    "NILE_RED_POLARITY": "MolarEnergy",
    "MOLAR_INTERNAL_ENERGY_OF_REACTION": "MolarInternalEnergy",
    "SPECIFIC_INTERNAL_ENERGY_OF_REACTION": "SpecificInternalEnergy",
    "EXCESS_MOLAR_VOLUME": "MolarVolume",
    "PARTIAL_MOLAR_VOLUME": "MolarVolume",
    "APPARENT_MOLAR_VOLUME": "MolarVolume",
    "EXCESS_MOLAR_HEAT_CAPACITY": "MolarHeatCapacity",
    "APPARENT_MOLAR_HEAT_CAPACITY": "MolarHeatCapacity",
    "MOLAR_ENTROPY_OF_REACTION": "MolarEntropy",
    "EUTECTIC_TEMPERATURE": "Temperature",
    "GLASS_TRANSITION_TEMPERATURE": "Temperature",
    "EQUILIBRIUM_CONSTANT_MOLE_FRACTION": "EquilibriumConstant",
    "WATER_CONTENT_MOLE": "AmountOfSubstanceFraction",
    "SOLUTE_AMOUNT_PER_SOLUTION_MASS": "AmountOfSubstancePerMass",
}

# QuantityKinds mapped to a broader QUDT kind -> what the QUDT IRI loses.
# The JSON document keeps the FAIRFluids name; the QUDT IRI alone does not
# say which narrower quantity was meant.
APPROXIMATE: dict[str, str] = {
    "SELF_DIFFUSION_COEFFICIENT": "self- vs. mutual diffusion",
    "INTERFACIAL_TENSION": "liquid-liquid vs. liquid-vapour interface",
    "MOLAR_ENTHALPY": "enthalpy (QUDT MolarEnergy is defined as U/n)",
    "MOLAR_ENTHALPY_OF_TRANSITION": "enthalpy change of a phase transition",
    "MOLAR_ENTHALPY_OF_SOLUTION": "enthalpy change on dissolution",
    "MOLAR_ENTHALPY_OF_VAPORIZATION": "enthalpy change on vaporization",
    "MOLAR_ENTHALPY_OF_MIXING": "enthalpy change on mixing",
    "MOLAR_ENTHALPY_OF_DILUTION": "enthalpy change on dilution",
    "MOLAR_ENTHALPY_OF_REACTION": "enthalpy change of a reaction",
    "EXCESS_MOLAR_ENTHALPY": "excess over the ideal mixture; enthalpy",
    "PARTIAL_MOLAR_ENTHALPY": "partial molar (per component); enthalpy",
    "APPARENT_MOLAR_ENTHALPY": "apparent molar (per solute); enthalpy",
    "MOLAR_GIBBS_ENERGY": "Gibbs energy (ChemicalPotential = G_m only for a pure substance)",
    "EXCESS_MOLAR_GIBBS_ENERGY": "excess over the ideal mixture; Gibbs energy",
    "MOLAR_GIBBS_ENERGY_OF_REACTION": "Gibbs energy change of a reaction",
    "ET30": "empirical solvent-polarity scale (Reichardt ET(30))",
    "NILE_RED_POLARITY": "empirical solvent-polarity scale (Nile red, E_NR)",
    "MOLAR_INTERNAL_ENERGY_OF_REACTION": "change on reaction",
    "SPECIFIC_INTERNAL_ENERGY_OF_REACTION": "change on reaction",
    "EXCESS_MOLAR_VOLUME": "excess over the ideal mixture",
    "PARTIAL_MOLAR_VOLUME": "partial molar (per component)",
    "APPARENT_MOLAR_VOLUME": "apparent molar (per solute)",
    "EXCESS_MOLAR_HEAT_CAPACITY": "excess over the ideal mixture",
    "APPARENT_MOLAR_HEAT_CAPACITY": "apparent molar (per solute)",
    "MOLAR_ENTROPY_OF_REACTION": "change on reaction",
    "EUTECTIC_TEMPERATURE": "which temperature (eutectic point)",
    "GLASS_TRANSITION_TEMPERATURE": "which temperature (glass transition)",
    "EQUILIBRIUM_CONSTANT_MOLE_FRACTION": "the mole-fraction basis (Kx)",
    "WATER_CONTENT_MOLE": "that the component is water",
    "SOLUTE_AMOUNT_PER_SOLUTION_MASS": "per kg of solution (not of solvent)",
}

# QuantityKinds with no QUDT kind (3.5.3), each with the reason. No IRI is
# invented for them; EXT002 reports them with this reason.
UNMAPPED: dict[str, str] = {
    "ACTIVITY": "QUDT Activity is radioactivity; AbsoluteActivity (lambda) is another quantity",
    "WATER_ACTIVITY": "no relative-activity kind in QUDT (see ACTIVITY)",
    "FUGACITY_COEFFICIENT": "QUDT has Fugacity (a pressure), no fugacity coefficient",
    "HENRY_CONSTANT_MOLE_FRACTION": "pressure-dimensioned but not a pressure; only the p/c scale exists",
    "HENRY_CONSTANT_MOLALITY": "only the p/c scale exists (HenrysLawVolatilityConstant)",
    "OSTWALD_COEFFICIENT": "no gas-solubility coefficient kind",
    "AMOUNT_RATIO_SOLUTE_SOLVENT": "no amount-ratio kind",
    "MASS_RATIO_SOLUTE_SOLVENT": "QUDT MassRatio is the rocket mass ratio",
    "MOLAR_ENTHALPY_FUNCTION": "{Hm(T)-Hm(0)}/T: J/(mol K) but neither entropy nor heat capacity",
    "SECOND_VIRIAL_COEFFICIENT": "no virial-coefficient kind",
    "THIRD_VIRIAL_COEFFICIENT": "no virial-coefficient kind",
    "JOULE_THOMSON_COEFFICIENT": "QUDT ThomsonCoefficient is thermoelectric",
    "PH": "unit:PH serves Acidity and Basicity; no pH kind (user decision 2026-11-20)",
    "KAMLET_TAFT_ALPHA": "solvatochromic scale, not in QUDT",
    "KAMLET_TAFT_BETA": "solvatochromic scale, not in QUDT",
    "KAMLET_TAFT_PI_STAR": "solvatochromic scale, not in QUDT",
    "SHEAR_RATE": "no shear-rate / velocity-gradient kind",
}


def unmapped_reason(quantity: str) -> Optional[str]:
    """Why a QuantityKind value has no QUDT kind, or ``None``."""
    for m in QuantityKind:
        if m.value == quantity:
            return UNMAPPED.get(m.name)
    return None


# ---------------------------------------------------------------------------
# UCUM code -> QUDT unit: read from the one registry
# ---------------------------------------------------------------------------
#
# This module kept its own hand-written UCUM -> QUDT table, next to the
# generated and verified semantics/qudt_units.json that nothing here read; the
# two drifted (S.m2.mol-1 was verified in the generated table and still counted
# as unmapped 154 times). The unit side now comes from core.units only.

# ---------------------------------------------------------------------------
# Value -> IRI resolvers (built once from the enum, so keys track lib.py)
# ---------------------------------------------------------------------------

# {cleaned QuantityKind value string -> "quantitykind:Local"}
QUANTITY_TERMS: dict[str, str] = {
    m.value: f"quantitykind:{_QUANTITYKIND_LOCAL[m.name]}"
    for m in QuantityKind
    if m.name in _QUANTITYKIND_LOCAL
}


def quantity_iri(quantity: str, *, expanded: bool = False) -> Optional[str]:
    """QUDT IRI for a QuantityKind value (e.g. ``"density"``). ``None`` if unmapped."""
    curie = QUANTITY_TERMS.get(quantity)
    if curie is None:
        return None
    return curie.replace("quantitykind:", PREFIXES["quantitykind"]) if expanded else curie


def unit_iri(ucum_code: str, *, expanded: bool = False) -> Optional[str]:
    """QUDT IRI for a UCUM code (e.g. ``"Pa.s"``). ``None`` if unmapped."""
    curie = _units.qudt_iri(ucum_code)
    if curie is None:
        return None
    return curie.replace("unit:", PREFIXES["unit"], 1) if expanded else curie


# ---------------------------------------------------------------------------
# @context construction
# ---------------------------------------------------------------------------


def context() -> dict[str, Any]:
    """The ``@context`` entries that bind a document to QUDT without losing
    its own terms: prefixes, ``quantity`` as the FAIRFluids value (a literal),
    and ``qudtQuantityKind`` -> ``qudt:hasQuantityKind`` for the QUDT kind.

    Until 2026-11 ``quantity`` was declared ``@type: @vocab``, which *replaced*
    the FAIRFluids value by its QUDT IRI on expansion: 26 kinds collapsed into
    broader QUDT kinds and unmapped ones became relative IRIs. Use
    :func:`apply` (or :mod:`fairfluids.export.rdf`) to get the full document.
    """
    from fairfluids.export.rdf import _CONTEXT, NAMESPACE

    ctx: dict[str, Any] = {"fairfluids": NAMESPACE, **PREFIXES}
    ctx.update(_CONTEXT)
    ctx["ucumCode"] = {"@id": "qudt:ucumCode"}
    return ctx


# ---------------------------------------------------------------------------
# Applying to a document (runtime binding)
# ---------------------------------------------------------------------------


def _hoist_context(doc: dict) -> dict:
    """Merge all nested ``@context`` into one root context; drop the rest."""
    merged: dict[str, Any] = {}

    def _collect(o: Any) -> None:
        if isinstance(o, dict):
            c = o.get("@context")
            if isinstance(c, dict):
                merged.update(c)
            for v in o.values():
                _collect(v)
        elif isinstance(o, list):
            for v in o:
                _collect(v)

    def _strip(o: Any, root: bool) -> Any:
        if isinstance(o, dict):
            return {
                k: _strip(v, False)
                for k, v in o.items()
                if not (k == "@context" and not root)
            }
        if isinstance(o, list):
            return [_strip(v, False) for v in o]
        return o

    _collect(doc)
    out = _strip(deepcopy(doc), root=True)
    out["@context"] = merged
    return out


def apply(doc: Any, *, base: Optional[str] = None) -> dict:
    """Return *doc* as self-contained, lossless JSON-LD bound to QUDT.

    One root ``@context``; every attribute has an IRI; the FAIRFluids
    QuantityKind is kept next to its QUDT kind; units and compounds link to
    QUDT and PubChem without giving up their own IRIs. See
    :func:`fairfluids.export.rdf.to_jsonld`, which this calls.
    """
    from fairfluids.export.rdf import to_jsonld

    return to_jsonld(doc, base=base)


def coverage(doc: dict) -> dict[str, Any]:
    """Report which quantities / units in *doc* have (no) QUDT mapping."""
    quantities: set[str] = set()
    units: set[str] = set()

    def _walk(o: Any) -> None:
        if isinstance(o, dict):
            if isinstance(o.get("quantity"), str):
                quantities.add(o["quantity"])
            if isinstance(o.get("ucumCode"), str):
                units.add(o["ucumCode"])
            for k, v in o.items():
                if k != "@context":  # context terms are not data values
                    _walk(v)
        elif isinstance(o, list):
            for v in o:
                _walk(v)

    _walk(doc)
    return {
        "quantities_mapped": sorted(q for q in quantities if q in QUANTITY_TERMS),
        "quantities_unmapped": sorted(q for q in quantities if q not in QUANTITY_TERMS),
        "units_mapped": sorted(u for u in units if unit_iri(u) is not None),
        "units_unmapped": sorted(u for u in units if unit_iri(u) is None),
    }


__all__ = [
    "PREFIXES",
    "QUANTITY_TERMS",
    "APPROXIMATE",
    "UNMAPPED",
    "unmapped_reason",
    "quantity_iri",
    "unit_iri",
    "context",
    "apply",
    "coverage",
]
