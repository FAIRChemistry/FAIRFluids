"""Declare composition coordinates as state-space axes (schema v3.3, D1).

Before v3.3 a fixed composition lived in ``Series.condition`` with nothing to
join on: the state space declared T and p, while the composition — the most
important coordinate of a mixture measurement — appeared nowhere in the
signature. Consumers had to re-discover it by matching quantities, which is
exactly the heuristic the ``StateSpace`` exists to abolish.

Every writer therefore ends with the same step: give each composition
coordinate an input ``Dimension`` and bind the fixed entries to it, so that
assembling an input vector is one uniform ID join over scalar conditions,
composition entries and per-point values. The step runs *after* the series are
built, because only then is it known which compounds actually carry a fraction
(a resolver may reconstruct, convert or drop them).
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any, Iterable

from fairfluids.core.lib import Dimension, QuantityKind, UnitDefinition

_DIMENSIONLESS = "1"


def declare_composition_axes(
    series: Iterable[Any], start_axis: int = 0, *, prefix: str = "x"
) -> list[Dimension]:
    """Bind every fixed composition entry in *series* to a declared axis.

    Returns the new input ``Dimension`` objects, in first-seen order, with
    ``axisIndex`` continuing from *start_axis* so the group stays contiguous
    (SS003). Entries are mutated in place: each gets its ``dimensionID``.
    One axis per (composition type, compound, phase); series that list only
    some compounds (an under-determined composition) simply leave axes
    unbound. A phase-resolved composition (``Composition.phase``, the liquid x
    and vapour y of a VLE set) binds to an axis carrying that phase, so the
    two never share a coordinate.
    """
    axes: "OrderedDict[str, Dimension]" = OrderedDict()
    axis = start_axis
    for s in series:
        for cond in getattr(s, "condition", None) or []:
            comp = getattr(cond, "composition", None)
            if comp is None:
                continue
            ctype = getattr(comp, "type", None)
            quantity = _quantity_for(ctype)
            if quantity is None:
                continue
            phase = getattr(comp, "phase", None)
            suffix = f"_{getattr(phase, 'value', phase)}" if phase is not None else ""
            for entry in getattr(comp, "entry", None) or []:
                cid = getattr(entry, "compoundID", None)
                if cid is None:
                    continue
                dim_id = f"{prefix}_{cid}{suffix}"
                if dim_id not in axes:
                    axes[dim_id] = Dimension(
                        dimensionID=dim_id,
                        axisIndex=axis,
                        quantity=quantity,
                        unit=UnitDefinition(ucumCode=_DIMENSIONLESS),
                        appliesTo=cid,
                        phase=phase,
                    )
                    axis += 1
                entry.dimensionID = dim_id
    return list(axes.values())


def _quantity_for(ctype: Any) -> "QuantityKind | None":
    """``CompositionType`` → the matching fraction ``QuantityKind``."""
    value = getattr(ctype, "value", ctype)
    try:
        return QuantityKind(value)
    except ValueError:
        return None
