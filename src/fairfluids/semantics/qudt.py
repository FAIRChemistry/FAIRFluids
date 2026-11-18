"""
QUDT crosswalk for FAIRFluids (v3.2) documents.

Turns the schema's ``QuantityKind`` enum values and ``UnitDefinition.ucumCode``
strings into resolvable QUDT IRIs, packaged as a JSON-LD ``@context`` you can
hoist to a document's root. After applying it, a plain value like ``"density"``
expands (via ``@type: @vocab``) to ``http://qudt.org/vocab/quantitykind/Density``
and ``ucumCode`` is typed as the QUDT ``ucumCode`` property.

Two ways to use it, mirroring the two binding points:

* **At runtime** (no schema regeneration): :func:`apply` merges the QUDT context
  into a document's root ``@context`` and optionally stamps QUDT unit / PubChem
  compound ``@id``s onto the nodes.
* **At the source** (md-models): the same prefixes + attribute ``Term:``
  annotations live in ``specifications/model3.3.md`` so md-models bakes them into
  the generated ``@context``. The *per-value* crosswalk below (``density`` ->
  QUDT ``Density``) is value-level and stays here, because md-models term
  annotations bind *properties*, not individual enum values.

⚠️ The QUDT local names are curated by hand and marked ``# approx`` where the
closest QUDT concept is broader/uncertain. Validate against the QUDT release you
target before publishing; entries you don't trust can simply be deleted.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Optional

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
    "VAPOR_PRESSURE": "VaporPressure",
    # Composition
    "MOLE_FRACTION": "AmountOfSubstanceFraction",
    "MASS_FRACTION": "MassFraction",
    "VOLUME_FRACTION": "VolumeFraction",
    "MOLALITY": "MolalityOfSolute",
    "MOLAR_CONCENTRATION": "AmountOfSubstanceConcentration",
    "MOLARITY": "AmountOfSubstanceConcentration",
    "MASS_CONCENTRATION": "MassConcentration",
    # Volumetric
    "DENSITY": "Density",
    "MOLAR_VOLUME": "MolarVolume",
    "SPECIFIC_VOLUME": "SpecificVolume",
    "ISOTHERMAL_COMPRESSIBILITY": "IsothermalCompressibility",
    # Transport
    "VISCOSITY": "DynamicViscosity",
    "KINEMATIC_VISCOSITY": "KinematicViscosity",
    "THERMAL_CONDUCTIVITY": "ThermalConductivity",
    "ELECTRICAL_CONDUCTIVITY": "Conductivity",       # approx
    "DIFFUSION_COEFFICIENT": "DiffusionCoefficient",
    "SELF_DIFFUSION_COEFFICIENT": "DiffusionCoefficient",  # approx
    # Thermodynamic
    "MOLAR_ENTROPY": "MolarEntropy",
    "MOLAR_HEAT_CAPACITY": "MolarHeatCapacity",
    "SPECIFIC_HEAT_CAPACITY": "SpecificHeatCapacity",
    "MOLAR_ENTHALPY": "MolarEnergy",                 # approx (molar enthalpy = J/mol)
    "ACTIVITY_COEFFICIENT": "ActivityCoefficient",
    # Phase-transition temperatures  (eutectic_temperature has no QUDT term)
    "BOILING_POINT": "BoilingPoint",
    "MELTING_POINT": "MeltingPoint",
    # Interfacial / optical / acoustic
    "SURFACE_TENSION": "SurfaceTension",
    "INTERFACIAL_TENSION": "SurfaceTension",         # approx
    "REFRACTIVE_INDEX": "RefractiveIndex",
    "RELATIVE_PERMITTIVITY": "PermittivityRatio",
    "SPEED_OF_SOUND": "SpeedOfSound",
}

# QuantityKinds whose QUDT target is broader/uncertain — surfaced for review.
APPROXIMATE: frozenset[str] = frozenset(
    {
        "ELECTRICAL_CONDUCTIVITY",       # QUDT Conductivity (electric)
        "SELF_DIFFUSION_COEFFICIENT",    # QUDT DiffusionCoefficient (generic)
        "INTERFACIAL_TENSION",           # QUDT SurfaceTension
    }
)

# ---------------------------------------------------------------------------
# UCUM code -> QUDT unit local name
# ---------------------------------------------------------------------------

_UNIT_LOCAL: dict[str, str] = {
    # Units the ThermoML corpus needs that this hand list lacked. Each
    # local name is read off the generated semantics/qudt_units.json, which
    # verify_qudt checks against the QUDT vocabulary itself -- never
    # guessed. QUDT spells two of them with negative exponents; both
    # spellings are the same UCUM unit, and this table is keyed by the
    # spelling the ingest emits.
    "S.m2.mol-1": "S-M2-PER-MOL",
    "kPa/K": "KiloPA-PER-K",
    "J/g": "J-PER-GM",
    "K": "K",
    "Pa": "PA",
    "kPa": "KiloPA",
    "MPa": "MegaPA",
    "bar": "BAR",
    "Pa.s": "PA-SEC",
    "mPa.s": "MilliPA-SEC",
    "m2/s": "M2-PER-SEC",
    "kg/m3": "KiloGM-PER-M3",
    "g/cm3": "GM-PER-CentiM3",
    "mol/kg": "MOL-PER-KiloGM",
    "mol/L": "MOL-PER-L",
    "mol/m3": "MOL-PER-M3",
    "m3/mol": "M3-PER-MOL",
    "cm3/mol": "CentiM3-PER-MOL",
    "J/mol": "J-PER-MOL",
    "kJ/mol": "KiloJ-PER-MOL",
    "J.mol-1.K-1": "J-PER-MOL-K",
    "J.kg-1.K-1": "J-PER-KiloGM-K",
    "S/m": "S-PER-M",
    "mS/cm": "MilliS-PER-CentiM",
    "W.m-1.K-1": "W-PER-M-K",
    "N/m": "N-PER-M",
    "mN/m": "MilliN-PER-M",
    "m/s": "M-PER-SEC",
    "/K": "PER-K",
    "/Pa": "PER-PA",
    # note: 1/kPa (isothermal compressibility) has no QUDT unit individual, so
    # the ingest still emits the valid UCUM code "/kPa" but it gets no QUDT @id.
    "1": "UNITLESS",
    "nm": "NanoM",
    "MHz": "MegaHZ",
}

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
    local = _UNIT_LOCAL.get(ucum_code)
    if local is None:
        return None
    return (PREFIXES["unit"] + local) if expanded else f"unit:{local}"


# ---------------------------------------------------------------------------
# @context construction
# ---------------------------------------------------------------------------


def context() -> dict[str, Any]:
    """Return the QUDT ``@context`` fragment (prefixes + property + value terms).

    Merge this into a document's root ``@context``. ``quantity`` is declared as
    ``@type: @vocab`` so its enum-value strings resolve through the value terms
    below; ``ucumCode`` is typed as the QUDT ``ucumCode`` property.
    """
    ctx: dict[str, Any] = dict(PREFIXES)
    ctx["quantity"] = {"@id": "qudt:hasQuantityKind", "@type": "@vocab"}
    ctx["ucumCode"] = {"@id": "qudt:ucumCode"}
    ctx.update(QUANTITY_TERMS)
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


def annotate_units(doc: dict) -> dict:
    """Stamp ``@id`` = QUDT unit IRI onto every UnitDefinition with a known UCUM code."""

    def _walk(o: Any) -> None:
        if isinstance(o, dict):
            code = o.get("ucumCode")
            if isinstance(code, str) and unit_iri(code):
                o["@id"] = unit_iri(code, expanded=True)
            for k, v in o.items():
                if k != "@context":  # don't descend into the context block
                    _walk(v)
        elif isinstance(o, list):
            for v in o:
                _walk(v)

    _walk(doc)
    return doc


def annotate_compounds(doc: dict) -> dict:
    """Stamp ``@id`` = PubChem compound IRI onto Compounds carrying a ``pubChemID``."""
    for comp in doc.get("compound", []):
        cid = comp.get("pubChemID")
        if cid:
            comp["@id"] = f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"
    return doc


def apply(
    doc: dict,
    *,
    hoist: bool = True,
    annotate_unit_ids: bool = True,
    annotate_compound_ids: bool = True,
) -> dict:
    """Return a copy of *doc* bound to QUDT.

    Args:
        hoist: collapse the repeated per-node ``@context`` into one root context
            first (recommended — also removes the JSON-LD size overhead).
        annotate_unit_ids: give each UnitDefinition a QUDT unit ``@id``.
        annotate_compound_ids: give each Compound a PubChem ``@id``.
    """
    out = _hoist_context(doc) if hoist else deepcopy(doc)
    root_ctx = out.get("@context")
    root_ctx = dict(root_ctx) if isinstance(root_ctx, dict) else {}
    root_ctx.update(context())
    out["@context"] = root_ctx

    if annotate_unit_ids:
        annotate_units(out)
    if annotate_compound_ids:
        annotate_compounds(out)
    return out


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
        "units_mapped": sorted(u for u in units if u in _UNIT_LOCAL),
        "units_unmapped": sorted(u for u in units if u not in _UNIT_LOCAL),
    }


__all__ = [
    "PREFIXES",
    "QUANTITY_TERMS",
    "APPROXIMATE",
    "quantity_iri",
    "unit_iri",
    "context",
    "apply",
    "annotate_units",
    "annotate_compounds",
    "coverage",
]
