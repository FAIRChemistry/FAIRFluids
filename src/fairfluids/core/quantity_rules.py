"""Single source of truth: the ``appliesTo`` obligation per ``QuantityKind``.

``Dimension.appliesTo`` / ``Condition.appliesTo`` names the compound a
*component-specific* quantity refers to. Whether that reference is REQUIRED,
OPTIONAL or FORBIDDEN is a fixed property of the ``QuantityKind`` — documented
in ``specifications/model3.2.md`` (§ QuantityKind) but *not* machine-readable
there, because md-models enum members carry no comments. It lives here so that
both the ingest producer (:mod:`ingest.thermoml.vocab`) and the semantic
validator (rule ``SS002``) read one table and cannot drift.

Rules (model3.2.md § QuantityKind):

* State/input quantities that name **one component** → REQUIRED:
  mole/mass/volume fraction, molality, molarity, molar/mass concentration,
  partial pressure.
* State/input quantities that are **global** → FORBIDDEN:
  temperature, pressure, water content (mass/mole), water activity.
* Output/property quantities → FORBIDDEN, with three exceptions:
  ``activity_coefficient`` and ``self_diffusion_coefficient`` name a component
  (REQUIRED); ``diffusion_coefficient`` optionally names the diffusing species
  (OPTIONAL).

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
        # Output properties that name one component.
        QuantityKind.ACTIVITY_COEFFICIENT,
        QuantityKind.SELF_DIFFUSION_COEFFICIENT,
    }
)

# Optional: the reference may name the relevant species but need not.
_OPTIONAL: frozenset[QuantityKind] = frozenset(
    {
        QuantityKind.DIFFUSION_COEFFICIENT,
    }
)


# Quantities whose value is undefined without a declared reference state (R3.6):
# excess / relative / apparent quantities. Extend as such quantities are added.
_REQUIRES_REFERENCE_STATE: frozenset[QuantityKind] = frozenset(
    {
        QuantityKind.EXCESS_MOLAR_VOLUME,
        QuantityKind.EXCESS_MOLAR_ENTHALPY,
    }
)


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
