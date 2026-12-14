"""Single source of truth: what each ``QuantityKind`` is, one row per kind.

``core.lib.QuantityKind`` is generated from ``specifications/model3.3.md``, and
md-models enum members carry no attributes. Everything the code needs to know
*about* a quantity therefore lives in :data:`RULES` — one row for every member,
read by the ingest producers and by the validator alike, so they cannot drift:

* **appliesTo** (rule SS002) — whether ``Dimension.appliesTo`` /
  ``Condition.appliesTo`` must, may or must not name a compound. Since v3.3 it
  keys on the quantity alone, independent of the input/output side (D4).
* **group** (SS006/SS007) — the typical role: state variable, property, or
  measurement parameter. Advisory, except that measurement parameters are only
  valid as input dimensions or dimension-bound conditions.
* **molar** (SS008) — whether the value depends on what "one mole" is, so a
  ``Dimension.molarBasis`` (pseudo-component basis) is meaningful.
* **reference** (R3.6) — the reference state a writer may assume for a
  quantity that is undefined without one; ``None`` when none is required.

The table is complete by construction: ``tests/test_quantity_rules.py`` fails
for a QuantityKind without a row, so a new kind gets a decision, not a silent
default. A string that is *not* a QuantityKind (a foreign document's typo)
still gets the safe defaults: appliesTo FORBIDDEN, no group.

Decisions recorded in the table (model3.3.md § QuantityKind):

* REQUIRED appliesTo — the composition measures, partial pressure, and the
  output properties that are one component's (activity, activity and fugacity
  coefficient, self-diffusion, partial molar quantities: ThermoML names their
  component on the property itself).
* OPTIONAL — the diffusing species of a diffusion coefficient; the solute of
  a solution/dilution/mixing enthalpy, of a Henry or Ostwald coefficient and of
  a molar conductivity (sources leave it out often enough that REQUIRED would
  make honest documents invalid); the apparent molar quantities, for which
  ThermoML names the *solvent* and leaves the solute implied (22 invalid
  dimensions in one corpus file under REQUIRED).
* reference — excess quantities to the ideal mixture, apparent molar ones to
  the pure solvent. Not the process quantities: a transition or reaction
  enthalpy is referenced to the process, which v3.3 cannot state, so it
  requires none rather than being given a wrong one.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Union

from fairfluids.core.lib import QuantityKind


class AppliesTo(Enum):
    """The three ``appliesTo`` obligations a quantity can carry."""

    FORBIDDEN = "forbidden"
    REQUIRED = "required"
    OPTIONAL = "optional"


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


@dataclass(frozen=True)
class _Rule:
    applies_to: AppliesTo
    group: QuantityGroup
    molar: bool
    reference: Optional[str]


REQ, OPT, ___ = AppliesTo.REQUIRED, AppliesTo.OPTIONAL, AppliesTo.FORBIDDEN
STATE, PROP, PARAM = (
    QuantityGroup.STATE,
    QuantityGroup.PROPERTY,
    QuantityGroup.MEASUREMENT_PARAMETER,
)
Q = QuantityKind

#: One row per QuantityKind: appliesTo, group, molar basis, reference state.
RULES: dict[QuantityKind, _Rule] = {
    Q.ACTIVITY:                              _Rule(REQ, PROP,  molar=False, reference=None),
    Q.ACTIVITY_COEFFICIENT:                  _Rule(REQ, PROP,  molar=True,  reference=None),
    Q.AMOUNT_DENSITY:                        _Rule(___, PROP,  molar=True,  reference=None),
    Q.AMOUNT_RATIO_SOLUTE_SOLVENT:           _Rule(REQ, STATE, molar=True,  reference=None),
    Q.APPARENT_MOLAR_ENTHALPY:               _Rule(OPT, PROP,  molar=True,  reference="pure solvent"),
    Q.APPARENT_MOLAR_HEAT_CAPACITY:          _Rule(OPT, PROP,  molar=True,  reference="pure solvent"),
    Q.APPARENT_MOLAR_VOLUME:                 _Rule(OPT, PROP,  molar=True,  reference="pure solvent"),
    Q.BOILING_POINT:                         _Rule(___, PROP,  molar=False, reference=None),
    Q.COMPRESSIBILITY_FACTOR:                _Rule(___, PROP,  molar=False, reference=None),
    Q.DENSITY:                               _Rule(___, PROP,  molar=False, reference=None),
    Q.DIFFUSION_COEFFICIENT:                 _Rule(OPT, PROP,  molar=False, reference=None),
    Q.ELECTRICAL_CONDUCTIVITY:               _Rule(___, PROP,  molar=False, reference=None),
    Q.EQUILIBRIUM_CONSTANT_MOLE_FRACTION:    _Rule(___, PROP,  molar=False, reference=None),
    Q.EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE: _Rule(___, PROP,  molar=False, reference=None),
    Q.ET30:                                  _Rule(___, PROP,  molar=False, reference=None),
    Q.EUTECTIC_TEMPERATURE:                  _Rule(___, PROP,  molar=False, reference=None),
    Q.EXCESS_MOLAR_ENTHALPY:                 _Rule(___, PROP,  molar=True,  reference="ideal mixture"),
    Q.EXCESS_MOLAR_GIBBS_ENERGY:             _Rule(___, PROP,  molar=True,  reference="ideal mixture"),
    Q.EXCESS_MOLAR_HEAT_CAPACITY:            _Rule(___, PROP,  molar=True,  reference="ideal mixture"),
    Q.EXCESS_MOLAR_VOLUME:                   _Rule(___, PROP,  molar=True,  reference="ideal mixture"),
    Q.FREQUENCY:                             _Rule(___, PARAM, molar=False, reference=None),
    Q.FUGACITY_COEFFICIENT:                  _Rule(REQ, PROP,  molar=False, reference=None),
    Q.GLASS_TRANSITION_TEMPERATURE:          _Rule(___, PROP,  molar=False, reference=None),
    Q.HENRY_CONSTANT_CONCENTRATION:          _Rule(OPT, PROP,  molar=True,  reference=None),
    Q.HENRY_CONSTANT_MOLALITY:               _Rule(OPT, PROP,  molar=True,  reference=None),
    Q.HENRY_CONSTANT_MOLE_FRACTION:          _Rule(OPT, PROP,  molar=False, reference=None),
    Q.INTERFACIAL_TENSION:                   _Rule(___, PROP,  molar=False, reference=None),
    Q.ISOBARIC_EXPANSION_COEFFICIENT:        _Rule(___, PROP,  molar=False, reference=None),
    Q.ISOTHERMAL_COMPRESSIBILITY:            _Rule(___, PROP,  molar=False, reference=None),
    Q.JOULE_THOMSON_COEFFICIENT:             _Rule(___, PROP,  molar=False, reference=None),
    Q.KAMLET_TAFT_ALPHA:                     _Rule(___, PROP,  molar=False, reference=None),
    Q.KAMLET_TAFT_BETA:                      _Rule(___, PROP,  molar=False, reference=None),
    Q.KAMLET_TAFT_PI_STAR:                   _Rule(___, PROP,  molar=False, reference=None),
    Q.KINEMATIC_VISCOSITY:                   _Rule(___, PROP,  molar=False, reference=None),
    Q.MASS_CONCENTRATION:                    _Rule(REQ, STATE, molar=False, reference=None),
    Q.MASS_FRACTION:                         _Rule(REQ, STATE, molar=False, reference=None),
    Q.MASS_RATIO_SOLUTE_SOLVENT:             _Rule(REQ, STATE, molar=False, reference=None),
    Q.MELTING_POINT:                         _Rule(___, PROP,  molar=False, reference=None),
    Q.MOLALITY:                              _Rule(REQ, STATE, molar=True,  reference=None),
    Q.MOLAR_CONCENTRATION:                   _Rule(REQ, STATE, molar=True,  reference=None),
    Q.MOLAR_CONDUCTIVITY:                    _Rule(OPT, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY:                        _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY_FUNCTION:               _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY_OF_DILUTION:            _Rule(OPT, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY_OF_MIXING:              _Rule(OPT, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY_OF_REACTION:            _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY_OF_SOLUTION:            _Rule(OPT, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY_OF_TRANSITION:          _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTHALPY_OF_VAPORIZATION:        _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTROPY:                         _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_ENTROPY_OF_REACTION:             _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_GIBBS_ENERGY:                    _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_GIBBS_ENERGY_OF_REACTION:        _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_HEAT_CAPACITY:                   _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_INTERNAL_ENERGY_OF_REACTION:     _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLAR_VOLUME:                          _Rule(___, PROP,  molar=True,  reference=None),
    Q.MOLARITY:                              _Rule(REQ, STATE, molar=True,  reference=None),
    Q.MOLE_FRACTION:                         _Rule(REQ, STATE, molar=True,  reference=None),
    Q.NILE_RED_POLARITY:                     _Rule(___, PROP,  molar=False, reference=None),
    Q.OSMOTIC_COEFFICIENT:                   _Rule(___, PROP,  molar=True,  reference=None),
    Q.OSTWALD_COEFFICIENT:                   _Rule(OPT, PROP,  molar=False, reference=None),
    Q.PARTIAL_MOLAR_ENTHALPY:                _Rule(REQ, PROP,  molar=True,  reference=None),
    Q.PARTIAL_MOLAR_VOLUME:                  _Rule(REQ, PROP,  molar=True,  reference=None),
    Q.PARTIAL_PRESSURE:                      _Rule(REQ, STATE, molar=False, reference=None),
    Q.PH:                                    _Rule(___, PROP,  molar=False, reference=None),
    Q.PRESSURE:                              _Rule(___, STATE, molar=False, reference=None),
    Q.REFRACTIVE_INDEX:                      _Rule(___, PROP,  molar=False, reference=None),
    Q.RELATIVE_PERMITTIVITY:                 _Rule(___, PROP,  molar=False, reference=None),
    Q.SECOND_VIRIAL_COEFFICIENT:             _Rule(___, PROP,  molar=True,  reference=None),
    Q.SELF_DIFFUSION_COEFFICIENT:            _Rule(REQ, PROP,  molar=False, reference=None),
    Q.SHEAR_RATE:                            _Rule(___, PARAM, molar=False, reference=None),
    Q.SOLUTE_AMOUNT_PER_SOLUTION_MASS:       _Rule(REQ, STATE, molar=True,  reference=None),
    Q.SPECIFIC_HEAT_CAPACITY:                _Rule(___, PROP,  molar=False, reference=None),
    Q.SPECIFIC_INTERNAL_ENERGY_OF_REACTION:  _Rule(___, PROP,  molar=False, reference=None),
    Q.SPECIFIC_VOLUME:                       _Rule(___, PROP,  molar=False, reference=None),
    Q.SPEED_OF_SOUND:                        _Rule(___, PROP,  molar=False, reference=None),
    Q.SURFACE_TENSION:                       _Rule(___, PROP,  molar=False, reference=None),
    Q.TEMPERATURE:                           _Rule(___, STATE, molar=False, reference=None),
    Q.THERMAL_CONDUCTIVITY:                  _Rule(___, PROP,  molar=False, reference=None),
    Q.THERMAL_DIFFUSIVITY:                   _Rule(___, PROP,  molar=False, reference=None),
    Q.THERMAL_PRESSURE_COEFFICIENT:          _Rule(___, PROP,  molar=False, reference=None),
    Q.THERMODYNAMIC_EQUILIBRIUM_CONSTANT:    _Rule(___, PROP,  molar=False, reference=None),
    Q.THIRD_VIRIAL_COEFFICIENT:              _Rule(___, PROP,  molar=True,  reference=None),
    Q.VAPOR_PRESSURE:                        _Rule(___, PROP,  molar=False, reference=None),
    Q.VISCOSITY:                             _Rule(___, PROP,  molar=False, reference=None),
    Q.VOLUME_FRACTION:                       _Rule(REQ, STATE, molar=False, reference=None),
    Q.VOLUMETRIC_HEAT_CAPACITY:              _Rule(___, PROP,  molar=False, reference=None),
    Q.WATER_ACTIVITY:                        _Rule(___, STATE, molar=False, reference=None),
    Q.WATER_CONTENT_MASS:                    _Rule(___, STATE, molar=False, reference=None),
    Q.WATER_CONTENT_MOLE:                    _Rule(___, STATE, molar=True,  reference=None),
    Q.WAVELENGTH:                            _Rule(___, PARAM, molar=False, reference=None),
}

del REQ, OPT, ___, STATE, PROP, PARAM, Q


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


def _rule(quantity: Union[QuantityKind, str, None]) -> Optional[_Rule]:
    q = _coerce(quantity)
    if q is None:
        return None
    try:
        return RULES[q]
    except KeyError:
        raise LookupError(
            f"QuantityKind {q.value!r} has no row in core.quantity_rules.RULES; "
            "add one (appliesTo, group, molar, reference) rather than letting it default"
        ) from None


def applies_to_rule(quantity: Union[QuantityKind, str, None]) -> AppliesTo:
    """Classify the ``appliesTo`` obligation of *quantity*.

    Accepts an enum member, its string value (as it appears in a serialized
    document), or ``None``. A string that is no QuantityKind is FORBIDDEN.
    """
    rule = _rule(quantity)
    return rule.applies_to if rule else AppliesTo.FORBIDDEN


def requires_applies_to(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* REQUIRES an ``appliesTo`` reference."""
    return applies_to_rule(quantity) is AppliesTo.REQUIRED


def forbids_applies_to(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* FORBIDS an ``appliesTo`` reference."""
    return applies_to_rule(quantity) is AppliesTo.FORBIDDEN


def requires_reference_state(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* is undefined without a reference state (R3.6)."""
    rule = _rule(quantity)
    return bool(rule and rule.reference)


def default_reference_state(quantity: Union[QuantityKind, str, None]) -> Optional[str]:
    """The ``standardState`` a writer may assume for *quantity*, or ``None``."""
    rule = _rule(quantity)
    return rule.reference if rule else None


def quantity_group(quantity: Union[QuantityKind, str, None]) -> Optional[QuantityGroup]:
    """Classify *quantity* into its model3.3.md vocabulary group.

    A string that is no QuantityKind, or ``None``, returns ``None``.
    """
    rule = _rule(quantity)
    return rule.group if rule else None


def is_measurement_parameter(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff *quantity* is a measurement parameter (wavelength, …)."""
    return quantity_group(quantity) is QuantityGroup.MEASUREMENT_PARAMETER


def may_carry_molar_basis(quantity: Union[QuantityKind, str, None]) -> bool:
    """True iff a ``molarBasis`` declaration is meaningful on *quantity*."""
    rule = _rule(quantity)
    return bool(rule and rule.molar)
