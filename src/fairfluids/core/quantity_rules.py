"""Single source of truth: the ``appliesTo`` obligation per ``QuantityKind``.

``Dimension.appliesTo`` / ``Condition.appliesTo`` names the compound a
*component-specific* quantity refers to. Whether that reference is REQUIRED,
OPTIONAL or FORBIDDEN is a fixed property of the ``QuantityKind`` — documented
in ``specifications/model3.3.md`` (§ QuantityKind) but *not* machine-readable
there, because md-models enum members carry no comments. It lives here so that
both the ingest producer (:mod:`ingest.thermoml.vocab`) and the semantic
validator (rule ``SS002``) read one table and cannot drift.

Rules (model3.3.md § QuantityKind). The obligation keys on the quantity
alone — since v3.3 explicitly independent of the input/output side (D4):

* Quantities that name **one component** → REQUIRED:
  mole/mass/volume fraction, molality, molarity, molar/mass concentration,
  partial pressure, ``activity_coefficient``, ``self_diffusion_coefficient``.
* **Global** quantities → FORBIDDEN: temperature, pressure, water content
  (mass/mole), water activity, the measurement parameters (wavelength,
  frequency, shear rate), and every property not listed above.
* ``diffusion_coefficient`` optionally names the diffusing species (OPTIONAL).

v3.3 also centralises here: the advisory vocabulary groups
(:func:`quantity_group` — state / property / measurement parameter, consumed
by SS006/SS007) and the molar-basis allowlist (:func:`may_carry_molar_basis`,
consumed by SS008).

Everything not listed as REQUIRED or OPTIONAL is FORBIDDEN by default — an
unrecognised quantity is treated as global, so a stray ``appliesTo`` is flagged
rather than silently allowed.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional, Union

from fairfluids.core.lib import QuantityKind


class AppliesTo(Enum):
    """The three ``appliesTo`` obligations a quantity can carry."""

    FORBIDDEN = "forbidden"
    REQUIRED = "required"
    OPTIONAL = "optional"


# Component-specific quantities: an ``appliesTo`` compound is mandatory.
_REQUIRED: frozenset[QuantityKind] = frozenset(
    {
        # State / input axes that name one component.
        QuantityKind.MOLE_FRACTION,
        QuantityKind.MASS_FRACTION,
        QuantityKind.VOLUME_FRACTION,
        QuantityKind.MOLALITY,
        QuantityKind.MOLARITY,
        QuantityKind.MOLAR_CONCENTRATION,
        QuantityKind.MASS_CONCENTRATION,
        QuantityKind.PARTIAL_PRESSURE,
        # Component-specific composition measures that are not simplex
        # fractions (v3.3.2): the denominator is the solvent or the solution.
        QuantityKind.AMOUNT_RATIO_SOLUTE_SOLVENT,
        QuantityKind.MASS_RATIO_SOLUTE_SOLVENT,
        QuantityKind.SOLUTE_AMOUNT_PER_SOLUTION_MASS,
        # Output properties that name one component.
        QuantityKind.ACTIVITY_COEFFICIENT,
        QuantityKind.SELF_DIFFUSION_COEFFICIENT,
        QuantityKind.ACTIVITY,
        QuantityKind.FUGACITY_COEFFICIENT,
        # One component's contribution to a mixture property (v3.3.2).
        # Partial molar quantities only: in the reference corpus ThermoML names
        # their component on the property itself, while for the apparent molar
        # quantities it names the *solvent* instead (`Property/Solvent/RegNum`)
        # and leaves the solute implied — see _OPTIONAL.
        QuantityKind.PARTIAL_MOLAR_VOLUME,
        QuantityKind.PARTIAL_MOLAR_ENTHALPY,
    }
)

# Optional: the reference may name the relevant species but need not.
_OPTIONAL: frozenset[QuantityKind] = frozenset(
    {
        QuantityKind.DIFFUSION_COEFFICIENT,
        # The solute whose dissolution, dilution or mixing was measured.
        # ThermoML rarely tags it; a hand-authored document can.
        QuantityKind.MOLAR_ENTHALPY_OF_SOLUTION,
        QuantityKind.MOLAR_ENTHALPY_OF_DILUTION,
        QuantityKind.MOLAR_ENTHALPY_OF_MIXING,
        # The solute whose solubility or conductivity was measured. Sources
        # report these without naming it often enough that REQUIRED would
        # make honest documents invalid.
        QuantityKind.HENRY_CONSTANT_MOLE_FRACTION,
        QuantityKind.HENRY_CONSTANT_MOLALITY,
        QuantityKind.HENRY_CONSTANT_CONCENTRATION,
        QuantityKind.OSTWALD_COEFFICIENT,
        QuantityKind.MOLAR_CONDUCTIVITY,
        # An apparent molar quantity is the solute's, and the solute is what
        # the source leaves implied: of the 836 corpus files carrying these
        # quantities, one names only the solvent, and REQUIRED would make the
        # ingest emit 22 invalid dimensions for it. The composition axes still
        # name the solute, so the information is in the document either way.
        QuantityKind.APPARENT_MOLAR_VOLUME,
        QuantityKind.APPARENT_MOLAR_ENTHALPY,
        QuantityKind.APPARENT_MOLAR_HEAT_CAPACITY,
    }
)


# Quantities whose value is undefined without a declared reference state (R3.6):
# excess / relative / apparent quantities. Extend as such quantities are added.
_REQUIRES_REFERENCE_STATE: frozenset[QuantityKind] = frozenset(
    {
        QuantityKind.EXCESS_MOLAR_VOLUME,
        QuantityKind.EXCESS_MOLAR_ENTHALPY,
        QuantityKind.EXCESS_MOLAR_GIBBS_ENERGY,
        QuantityKind.EXCESS_MOLAR_HEAT_CAPACITY,
        # An apparent molar quantity assigns the mixture's whole departure
        # from the pure solvent to the solute; without that solvent stated,
        # the number means nothing. A *partial* molar quantity is a
        # derivative at composition and needs no reference.
        QuantityKind.APPARENT_MOLAR_VOLUME,
        QuantityKind.APPARENT_MOLAR_ENTHALPY,
        QuantityKind.APPARENT_MOLAR_HEAT_CAPACITY,
    }
)

# The reference each of them is stated against. Two conventions share one
# rule, so the writer cannot pick the wrong one: the excess quantities are
# referenced to the ideal mixture, the apparent molar quantities to the pure
# solvent. A writer with better knowledge may of course state its own.
_DEFAULT_REFERENCE_STATE: dict[QuantityKind, str] = {
    QuantityKind.EXCESS_MOLAR_VOLUME: "ideal mixture",
    QuantityKind.EXCESS_MOLAR_ENTHALPY: "ideal mixture",
    QuantityKind.EXCESS_MOLAR_GIBBS_ENERGY: "ideal mixture",
    QuantityKind.EXCESS_MOLAR_HEAT_CAPACITY: "ideal mixture",
    QuantityKind.APPARENT_MOLAR_VOLUME: "pure solvent",
    QuantityKind.APPARENT_MOLAR_ENTHALPY: "pure solvent",
    QuantityKind.APPARENT_MOLAR_HEAT_CAPACITY: "pure solvent",
}
# Not the process quantities: a transition, reaction or dissolution enthalpy
# is referenced to the process, not to the ideal mixture, and v3.3.1 cannot
# state which process it was (model3.3.md § QuantityKind). Stamping them with
# the excess quantities' "ideal mixture" default would assert the wrong one.


def _coerce(quantity: Union[QuantityKind, str, None]) -> Optional[QuantityKind]:
    """Accept a ``QuantityKind``, its serialized string value, or ``None``."""
    if isinstance(quantity, QuantityKind):
        return quantity
    if isinstance(quantity, str):
        try:
            return QuantityKind(quantity)
        except ValueError:
            return None
    return None


def applies_to_rule(quantity: Union[QuantityKind, str, None]) -> AppliesTo:
    """Classify the ``appliesTo`` obligation of *quantity*.

    Accepts an enum member, its string value (as it appears in a serialized
    document), or ``None``. Unknown or ``None`` inputs default to FORBIDDEN.
    """
    q = _coerce(quantity)
    if q in _REQUIRED:
        return AppliesTo.REQUIRED
    if q in _OPTIONAL:
        return AppliesTo.OPTIONAL
    return AppliesTo.FORBIDDEN


def requires_applies_to(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* REQUIRES an ``appliesTo`` reference."""
    return applies_to_rule(quantity) is AppliesTo.REQUIRED


def forbids_applies_to(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* FORBIDS an ``appliesTo`` reference."""
    return applies_to_rule(quantity) is AppliesTo.FORBIDDEN


def requires_reference_state(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* is undefined without a reference state (R3.6)."""
    return _coerce(quantity) in _REQUIRES_REFERENCE_STATE


# ---------------------------------------------------------------------------
# v3.3: quantity groups (advisory roles) and molar-basis eligibility
# ---------------------------------------------------------------------------


class QuantityGroup(Enum):
    """The three vocabulary groups of model3.3.md § QuantityKind.

    The grouping states the *typical* role of a quantity — what is independent
    is decided by the experiment, so an atypical side is advisory (INFO), never
    an error. Measurement parameters are the exception with teeth: they
    parametrize the observation, not the state, so they are valid as input
    dimensions (scanned) or dimension-bound conditions only.
    """

    STATE = "state"
    PROPERTY = "property"
    MEASUREMENT_PARAMETER = "measurement_parameter"


_STATE: frozenset[QuantityKind] = frozenset(
    {
        QuantityKind.TEMPERATURE,
        QuantityKind.PRESSURE,
        QuantityKind.MOLE_FRACTION,
        QuantityKind.MASS_FRACTION,
        QuantityKind.VOLUME_FRACTION,
        QuantityKind.MOLALITY,
        QuantityKind.MOLARITY,
        QuantityKind.MOLAR_CONCENTRATION,
        QuantityKind.MASS_CONCENTRATION,
        QuantityKind.WATER_CONTENT_MASS,
        QuantityKind.WATER_CONTENT_MOLE,
        QuantityKind.WATER_ACTIVITY,
        QuantityKind.PARTIAL_PRESSURE,
        QuantityKind.AMOUNT_RATIO_SOLUTE_SOLVENT,
        QuantityKind.MASS_RATIO_SOLUTE_SOLVENT,
        QuantityKind.SOLUTE_AMOUNT_PER_SOLUTION_MASS,
    }
)

_MEASUREMENT_PARAMETERS: frozenset[QuantityKind] = frozenset(
    {
        QuantityKind.WAVELENGTH,
        QuantityKind.FREQUENCY,
        QuantityKind.SHEAR_RATE,
    }
)

# Quantities whose numeric value depends on what "one mole" means, and which
# may therefore carry a ``Dimension.molarBasis`` (pseudo-component basis).
_MOLAR_QUANTITIES: frozenset[QuantityKind] = frozenset(
    {
        QuantityKind.MOLE_FRACTION,
        QuantityKind.MOLALITY,
        QuantityKind.MOLARITY,
        QuantityKind.MOLAR_CONCENTRATION,
        QuantityKind.WATER_CONTENT_MOLE,
        QuantityKind.MOLAR_VOLUME,
        QuantityKind.MOLAR_HEAT_CAPACITY,
        QuantityKind.MOLAR_ENTHALPY,
        QuantityKind.MOLAR_ENTROPY,
        QuantityKind.MOLAR_GIBBS_ENERGY,
        QuantityKind.EXCESS_MOLAR_VOLUME,
        QuantityKind.EXCESS_MOLAR_ENTHALPY,
        QuantityKind.EXCESS_MOLAR_GIBBS_ENERGY,
        QuantityKind.EXCESS_MOLAR_HEAT_CAPACITY,
        # Per-mole of what? A process quantity of a pseudo-component mixture
        # needs the basis as much as the state function does.
        QuantityKind.MOLAR_ENTHALPY_OF_TRANSITION,
        QuantityKind.MOLAR_ENTHALPY_OF_VAPORIZATION,
        QuantityKind.MOLAR_ENTHALPY_OF_SOLUTION,
        QuantityKind.MOLAR_ENTHALPY_OF_DILUTION,
        QuantityKind.MOLAR_ENTHALPY_OF_MIXING,
        QuantityKind.MOLAR_ENTHALPY_OF_REACTION,
        QuantityKind.MOLAR_ENTROPY_OF_REACTION,
        QuantityKind.MOLAR_GIBBS_ENERGY_OF_REACTION,
        QuantityKind.ACTIVITY_COEFFICIENT,
        QuantityKind.OSMOTIC_COEFFICIENT,
        # v3.3.2: everything else whose value is per mole.
        QuantityKind.MOLAR_INTERNAL_ENERGY_OF_REACTION,
        QuantityKind.AMOUNT_RATIO_SOLUTE_SOLVENT,
        QuantityKind.SOLUTE_AMOUNT_PER_SOLUTION_MASS,
        QuantityKind.AMOUNT_DENSITY,
        QuantityKind.MOLAR_CONDUCTIVITY,
        QuantityKind.MOLAR_ENTHALPY_FUNCTION,
        QuantityKind.SECOND_VIRIAL_COEFFICIENT,
        QuantityKind.THIRD_VIRIAL_COEFFICIENT,
        QuantityKind.HENRY_CONSTANT_MOLALITY,
        QuantityKind.HENRY_CONSTANT_CONCENTRATION,
        QuantityKind.APPARENT_MOLAR_VOLUME,
        QuantityKind.APPARENT_MOLAR_ENTHALPY,
        QuantityKind.APPARENT_MOLAR_HEAT_CAPACITY,
        QuantityKind.PARTIAL_MOLAR_VOLUME,
        QuantityKind.PARTIAL_MOLAR_ENTHALPY,
    }
)


def quantity_group(quantity: Union[QuantityKind, str, None]) -> Optional[QuantityGroup]:
    """Classify *quantity* into its model3.3.md vocabulary group.

    Unknown or ``None`` inputs return ``None`` (no judgement possible).
    """
    q = _coerce(quantity)
    if q is None:
        return None
    if q in _STATE:
        return QuantityGroup.STATE
    if q in _MEASUREMENT_PARAMETERS:
        return QuantityGroup.MEASUREMENT_PARAMETER
    return QuantityGroup.PROPERTY


def is_measurement_parameter(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* is a measurement parameter (wavelength, …)."""
    return _coerce(quantity) in _MEASUREMENT_PARAMETERS


def may_carry_molar_basis(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff a ``molarBasis`` declaration is meaningful on *quantity*."""
    return _coerce(quantity) in _MOLAR_QUANTITIES


def default_reference_state(quantity: Union[QuantityKind, str, None]) -> Optional[str]:
    """The ``standardState`` a writer may assume for *quantity*, or ``None``.

    Only defined for quantities in :func:`requires_reference_state`, and not
    for all of them: a process quantity (the enthalpy of a transition, a
    reaction) is referenced to the process, which v3.3.2 cannot state, so it
    requires no reference rather than being given a wrong one.
    """
    return _DEFAULT_REFERENCE_STATE.get(_coerce(quantity))
