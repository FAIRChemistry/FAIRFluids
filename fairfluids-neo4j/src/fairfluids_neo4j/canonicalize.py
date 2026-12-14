"""Ingest-time UCUM canonicalization with explicit non-scalar derivations."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

try:
    from ucumvert import PintUcumRegistry
except ImportError:  # pragma: no cover - the maintained table remains usable
    PintUcumRegistry = None  # type: ignore[assignment,misc]


class CanonicalizationError(ValueError):
    """Base class for deterministic conversion failures."""


class MissingUnitError(CanonicalizationError):
    """Raised when a value has no source UCUM code."""


class UnknownQuantityError(CanonicalizationError):
    """Raised when no canonical unit is defined for a quantity."""


class UnitConversionError(CanonicalizationError):
    """Raised for unknown or dimensionally incompatible scalar units."""


class NonScalarConversionError(CanonicalizationError):
    """Raised when conversion requires state that was not supplied."""

    def __init__(self, quantity: str, ucum_from: str, reason: str | None = None):
        message = (
            f"non-scalar conversion of {quantity!r} from {ucum_from!r} "
            "requires same-state density and component molar mass"
        )
        if reason:
            message = f"{message}: {reason}"
        super().__init__(message)
        self.quantity = quantity
        self.ucum_from = ucum_from
        self.reason = reason


@dataclass(frozen=True)
class ScalarFactor:
    scale: float
    offset: float = 0.0


@dataclass(frozen=True)
class StateContext:
    density: float
    molar_mass: float
    density_ucum: str = "kg/m3"
    molar_mass_ucum: str = "g/mol"
    source_datapoint: str | None = None
    source_value_key: str | None = None
    reference_state: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class CanonicalValue:
    value: float
    ucum: str
    original_value: float
    original_ucum: str
    quantity: str
    source_quantity: str
    is_derived: bool = False
    source_datapoint: str | None = None
    source_value_key: str | None = None


# Pressure intentionally uses kPa: it is an SI-prefixed UCUM unit and preserves
# the public retrieval contract where one bar is queried as approximately 100.
CANONICAL_UNITS: dict[str, str] = {
    "activity": "1",
    "activity_coefficient": "1",
    "amount_density": "mol/m3",
    "amount_ratio_solute_solvent": "1",
    "apparent_molar_enthalpy": "J/mol",
    "apparent_molar_heat_capacity": "J.mol-1.K-1",
    "apparent_molar_volume": "m3/mol",
    "boiling_point": "K",
    "compressibility_factor": "1",
    "density": "kg/m3",
    "diffusion_coefficient": "m2/s",
    "electrical_conductivity": "S/m",
    "equilibrium_constant_mole_fraction": "1",
    # kPa^d(nu): only d(nu) = 1 has a UCUM code, and that is this one. A
    # reaction with any other change in amount states its unit as the
    # literal string "kPa^n", which never maps to a code, so the value
    # keeps its raw label and the property is skipped rather than
    # converted (model3.3.md, QuantityKind).
    "equilibrium_constant_partial_pressure": "kPa",
    "et30": "kJ/mol",
    "eutectic_temperature": "K",
    "excess_molar_enthalpy": "J/mol",
    "excess_molar_gibbs_energy": "J/mol",
    "excess_molar_heat_capacity": "J.mol-1.K-1",
    "excess_molar_volume": "m3/mol",
    # Measurement parameters (v3.3 D6). They parametrise the observation, so
    # the canonical unit is the one the measurement is quoted in rather than
    # the SI base: ThermoML writes "Frequency, MHz" (1970x) and "Wavelength,
    # nm" (287x) in this corpus and nothing else, and a refractive index at
    # 589.3 or a speed of sound at 2 is what a query asks for -- the same
    # reasoning that keeps pressure in kPa above. Shear rate has no ThermoML
    # name at all and arrives only from hand-authored or PDF-extracted data.
    "frequency": "MHz",
    "fugacity_coefficient": "1",
    "glass_transition_temperature": "K",
    "henry_constant_concentration": "kPa.m3/mol",
    "henry_constant_molality": "kPa.kg/mol",
    "henry_constant_mole_fraction": "kPa",
    "interfacial_tension": "N/m",
    "isobaric_expansion_coefficient": "/K",
    "isothermal_compressibility": "/Pa",
    "joule_thomson_coefficient": "K/kPa",
    "kamlet_taft_alpha": "1",
    "kamlet_taft_beta": "1",
    "kamlet_taft_pi_star": "1",
    "kinematic_viscosity": "m2/s",
    "mass_concentration": "kg/m3",
    "mass_fraction": "1",
    "mass_ratio_solute_solvent": "1",
    "melting_point": "K",
    "molality": "mol/kg",
    "molar_concentration": "mol/m3",
    "molar_conductivity": "S.m2.mol-1",
    "molar_enthalpy": "J/mol",
    # Process quantities (v3.3.1): the change of a molar quantity across a
    # process, stored in the same unit as the state function it is not.
    "molar_enthalpy_function": "J.mol-1.K-1",
    "molar_enthalpy_of_dilution": "J/mol",
    "molar_enthalpy_of_mixing": "J/mol",
    "molar_enthalpy_of_reaction": "J/mol",
    "molar_enthalpy_of_solution": "J/mol",
    "molar_enthalpy_of_transition": "J/mol",
    "molar_enthalpy_of_vaporization": "J/mol",
    "molar_entropy": "J.mol-1.K-1",
    "molar_entropy_of_reaction": "J.mol-1.K-1",
    "molar_gibbs_energy": "J/mol",
    "molar_gibbs_energy_of_reaction": "J/mol",
    "molar_heat_capacity": "J.mol-1.K-1",
    "molar_internal_energy_of_reaction": "J/mol",
    "molar_volume": "m3/mol",
    # Same physical quantity as molar_concentration (document-side ThermoML
    # canonicalisation). Stored as mol/m3 unless same-state density lets us
    # derive molality below.
    "molarity": "mol/m3",
    "mole_fraction": "1",
    "nile_red_polarity": "kJ/mol",
    "osmotic_coefficient": "1",
    "ostwald_coefficient": "1",
    "partial_molar_enthalpy": "J/mol",
    "partial_molar_volume": "m3/mol",
    "partial_pressure": "kPa",
    "ph": "1",
    "pressure": "kPa",
    "refractive_index": "1",
    "relative_permittivity": "1",
    "second_virial_coefficient": "m3/mol",
    "self_diffusion_coefficient": "m2/s",
    "shear_rate": "/s",
    "solute_amount_per_solution_mass": "mol/kg",
    "specific_heat_capacity": "J.kg-1.K-1",
    "specific_internal_energy_of_reaction": "J/kg",
    "specific_volume": "m3/kg",
    "speed_of_sound": "m/s",
    "surface_tension": "N/m",
    "temperature": "K",
    "thermal_conductivity": "W.m-1.K-1",
    "thermal_diffusivity": "m2/s",
    "thermal_pressure_coefficient": "kPa/K",
    "thermodynamic_equilibrium_constant": "1",
    "third_virial_coefficient": "m6.mol-2",
    "vapor_pressure": "kPa",
    "viscosity": "Pa.s",
    "dynamic_viscosity": "Pa.s",
    "volume_fraction": "1",
    "volumetric_heat_capacity": "J.K-1.m-3",
    "water_activity": "1",
    "water_content_mass": "1",
    "water_content_mole": "1",
    "wavelength": "nm",
}

# Document-side: ThermoML "molarity" and "amount concentration (molarity)"
# both become QuantityKind.MOLAR_CONCENTRATION. The graph follows that
# relabel. Molality is a *derived* store form, used only when density and
# molar mass are present on the same point.
CANONICAL_QUANTITIES: dict[str, str] = {
    "molarity": "molar_concentration",
}

CONCENTRATION_ALIASES = frozenset({"molarity", "molar_concentration"})

_ALIASES: dict[str, str] = {
    "": "1",
    "dimensionless": "1",
    "°C": "Cel",
    "degC": "Cel",
    "celsius": "Cel",
    "mPa·s": "mPa.s",
    "mPa*s": "mPa.s",
    "mPas": "mPa.s",
    "cP": "mPa.s",
    "Pa·s": "Pa.s",
    "Pa*s": "Pa.s",
    "Pas": "Pa.s",
    "g/cm³": "g/cm3",
    "kg/m³": "kg/m3",
    "mol/m³": "mol/m3",
    "m²/s": "m2/s",
}

_FALLBACK_FACTORS: dict[tuple[str, str], ScalarFactor] = {
    ("1", "1"): ScalarFactor(1.0),
    ("Cel", "K"): ScalarFactor(1.0, 273.15),
    ("K", "K"): ScalarFactor(1.0),
    ("mPa.s", "Pa.s"): ScalarFactor(0.001),
    ("Pa.s", "Pa.s"): ScalarFactor(1.0),
    ("g/cm3", "kg/m3"): ScalarFactor(1000.0),
    ("kg/m3", "kg/m3"): ScalarFactor(1.0),
    ("Pa", "kPa"): ScalarFactor(0.001),
    ("hPa", "kPa"): ScalarFactor(0.1),
    ("kPa", "kPa"): ScalarFactor(1.0),
    ("MPa", "kPa"): ScalarFactor(1000.0),
    ("bar", "kPa"): ScalarFactor(100.0),
    ("mbar", "kPa"): ScalarFactor(0.1),
    ("mol/L", "mol/m3"): ScalarFactor(1000.0),
    ("mmol/L", "mol/m3"): ScalarFactor(1.0),
    ("mol/m3", "mol/m3"): ScalarFactor(1.0),
    ("mol/kg", "mol/kg"): ScalarFactor(1.0),
    ("g/mol", "kg/mol"): ScalarFactor(0.001),
    ("kg/mol", "kg/mol"): ScalarFactor(1.0),
}


def _quantity_name(quantity: Any) -> str:
    value = getattr(quantity, "value", quantity)
    return str(value).strip().lower()


def normalize_ucum(code: str) -> str:
    return _ALIASES.get(code.strip(), code.strip())


def canonical_unit(quantity: Any) -> str:
    name = _quantity_name(quantity)
    try:
        return CANONICAL_UNITS[name]
    except KeyError as exc:
        raise UnknownQuantityError(
            f"no canonical UCUM unit configured for quantity {name!r}"
        ) from exc


def canonical_quantity(quantity: Any) -> str:
    name = _quantity_name(quantity)
    return CANONICAL_QUANTITIES.get(name, name)


@lru_cache(maxsize=1)
def _registry() -> Any:
    if PintUcumRegistry is None:
        return None
    return PintUcumRegistry()


def _ucumvert_factor(ucum_from: str, ucum_to: str) -> ScalarFactor:
    registry = _registry()
    if registry is None:
        raise LookupError("ucumvert is not installed")

    source = registry.from_ucum(ucum_from)
    target = registry.from_ucum(ucum_to)
    zero = registry.Quantity(0.0, source.units).to(target.units).magnitude
    one = registry.Quantity(1.0, source.units).to(target.units).magnitude
    return ScalarFactor(float(one - zero), float(zero))


def _has_reference_state(
    state_context: StateContext | Mapping[str, Any] | None,
) -> bool:
    if state_context is None:
        return False
    if isinstance(state_context, StateContext):
        return bool(state_context.reference_state)
    return bool(
        state_context.get("referenceState")
        or state_context.get("reference_state")
        or state_context.get("is_temperature_difference")
    )


def ucum_scalar_factor(
    ucum_from: str | None,
    ucum_to: str,
    *,
    is_difference: bool = False,
) -> ScalarFactor | None:
    """Return an affine UCUM factor, or ``None`` for dimension-changing paths."""

    if not ucum_from:
        raise MissingUnitError("source UCUM unit is required")
    source = normalize_ucum(ucum_from)
    target = normalize_ucum(ucum_to)
    if source == target:
        return ScalarFactor(1.0)

    try:
        factor = _ucumvert_factor(source, target)
    except Exception as ucum_error:
        factor = _FALLBACK_FACTORS.get((source, target))
        if factor is None:
            # A recognized concentration-to-molality path is deliberately
            # non-scalar. Other failures must remain loud.
            if target == "mol/kg":
                try:
                    _ucumvert_factor(source, "mol/m3")
                    return None
                except Exception:
                    if (source, "mol/m3") in _FALLBACK_FACTORS:
                        return None
            raise UnitConversionError(
                f"cannot convert UCUM unit {ucum_from!r} to {ucum_to!r}: {ucum_error}"
            ) from ucum_error

    if is_difference:
        return ScalarFactor(factor.scale, 0.0)
    return factor


def _coerce_state_context(
    state_context: StateContext | Mapping[str, Any],
) -> StateContext:
    if isinstance(state_context, StateContext):
        return state_context
    try:
        molar_mass = state_context.get("molar_mass")
        if molar_mass is None:
            molar_mass = state_context["molarMass"]
        return StateContext(
            density=float(state_context["density"]),
            molar_mass=float(molar_mass),
            density_ucum=str(
                state_context.get(
                    "density_ucum", state_context.get("densityUcum", "kg/m3")
                )
            ),
            molar_mass_ucum=str(
                state_context.get(
                    "molar_mass_ucum", state_context.get("molarMassUcum", "g/mol")
                )
            ),
            source_datapoint=state_context.get(
                "source_datapoint", state_context.get("sourceDatapoint")
            ),
            source_value_key=state_context.get(
                "source_value_key", state_context.get("sourceValueKey")
            ),
            reference_state=state_context.get(
                "reference_state", state_context.get("referenceState")
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise NonScalarConversionError(
            "molarity", "unknown", "invalid state context"
        ) from exc


def derive_with_state(
    value: float,
    ucum_from: str,
    quantity: Any,
    state_context: StateContext | Mapping[str, Any],
) -> float:
    """Convert molarity to molality using same-state density and molar mass."""

    name = _quantity_name(quantity)
    if name not in CONCENTRATION_ALIASES:
        raise NonScalarConversionError(name, ucum_from, "unsupported derivation")

    context = _coerce_state_context(state_context)
    concentration_factor = ucum_scalar_factor(ucum_from, "mol/m3")
    density_factor = ucum_scalar_factor(context.density_ucum, "kg/m3")
    molar_mass_factor = ucum_scalar_factor(context.molar_mass_ucum, "kg/mol")
    if (
        concentration_factor is None
        or density_factor is None
        or molar_mass_factor is None
    ):
        raise NonScalarConversionError(name, ucum_from, "invalid context dimensions")

    concentration = (
        float(value) * concentration_factor.scale + concentration_factor.offset
    )
    density = context.density * density_factor.scale + density_factor.offset
    molar_mass = context.molar_mass * molar_mass_factor.scale + molar_mass_factor.offset
    denominator = density - concentration * molar_mass
    if denominator <= 0.0:
        raise NonScalarConversionError(
            name,
            ucum_from,
            "density - concentration * molar_mass must be positive",
        )
    return concentration / denominator


def canonicalize(
    value: float,
    ucum_from: str | None,
    quantity: Any,
    state_context: StateContext | Mapping[str, Any] | None = None,
) -> float:
    """Return the canonical numeric value; never infer missing state."""

    if not math.isfinite(float(value)):
        raise CanonicalizationError(f"value must be finite, got {value!r}")
    name = _quantity_name(quantity)
    if name in CONCENTRATION_ALIASES and state_context is not None:
        result = derive_with_state(float(value), str(ucum_from), quantity, state_context)
    else:
        target = canonical_unit(quantity)
        is_difference = name == "temperature" and _has_reference_state(state_context)
        factor = ucum_scalar_factor(
            ucum_from,
            target,
            is_difference=is_difference,
        )
        if factor is not None:
            result = float(value) * factor.scale + factor.offset
        else:
            if state_context is None:
                raise NonScalarConversionError(name, str(ucum_from))
            result = derive_with_state(
                float(value), str(ucum_from), quantity, state_context
            )
    if not math.isfinite(result):
        raise CanonicalizationError("conversion produced a non-finite value")
    return result


def canonicalize_with_metadata(
    value: float,
    ucum_from: str | None,
    quantity: Any,
    state_context: StateContext | Mapping[str, Any] | None = None,
) -> CanonicalValue:
    name = _quantity_name(quantity)
    derived = name in CONCENTRATION_ALIASES and state_context is not None
    if derived:
        target = "mol/kg"
        stored_quantity = "molality"
    else:
        target = canonical_unit(quantity)
        stored_quantity = canonical_quantity(quantity)
    result = canonicalize(value, ucum_from, quantity, state_context)
    context = _coerce_state_context(state_context) if derived else None
    return CanonicalValue(
        value=result,
        ucum=target,
        original_value=float(value),
        original_ucum=str(ucum_from),
        quantity=stored_quantity,
        source_quantity=name,
        is_derived=derived,
        source_datapoint=context.source_datapoint if context else None,
        source_value_key=context.source_value_key if context else None,
    )


__all__ = [
    "CANONICAL_UNITS",
    "CONCENTRATION_ALIASES",
    "CanonicalValue",
    "CanonicalizationError",
    "MissingUnitError",
    "NonScalarConversionError",
    "ScalarFactor",
    "StateContext",
    "UnitConversionError",
    "UnknownQuantityError",
    "canonical_quantity",
    "canonical_unit",
    "canonicalize",
    "canonicalize_with_metadata",
    "derive_with_state",
    "normalize_ucum",
    "ucum_scalar_factor",
]
