"""Bind a model's equation symbols to the axes it was fitted on (v3.3 D12).

A ``FittedModel`` used to state its mathematics as prose — ``modelEquation``
plus parameter names — and leave the reader to work out that ``T`` meant the
temperature axis and ``eta`` the viscosity column. Evaluating such a fit
required the model registry that produced it: the document alone did not say
what the symbols were.

``FittedModel.variable[]`` closes that. Each entry names one symbol and binds
it, in order of strength:

* ``dimensionID`` — the axis of the dataset's own StateSpace, from which the
  quantity follows. This is what a resolved fit can give.
* ``quantity`` + ``unit`` — when no axis applies, which is the case for a fit
  whose inputs did not come through the resolver.

``unit`` is written for every bound symbol too, and it is the unit the
*equation* expects: the resolver canonicalises units by default, so a fit of a
viscosity column the document keeps in mPa.s runs — and its parameters are —
in Pa.s. A reader converts the axis values into ``unit`` before evaluating
(the ModelVariable.unit wording in the spec says the same).

Nothing is inferred here: a symbol with no binding to offer is still emitted
with its role, because knowing that ``T`` is the input and ``eta`` the output
is already more than the equation string says.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Optional

__all__ = ["VariableBinding", "bindings_for", "pinned_composition", "to_model_variables"]


def pinned_composition(
    compounds: tuple[str, ...] | list[str],
    fixed: Mapping[str, float],
    axes: Mapping[str, Any],
) -> tuple[tuple[str, ...], tuple[float, ...]]:
    """The composition a fit may pin in ``FittedModel.appliesTo``.

    ``fixed`` is a series' fixed coordinates keyed by axis; the mole fractions
    among them are read per compound, and exactly one missing compound is
    completed as ``1 − Σ``. If more than one compound is left unknown — a
    pooled fit, where composition *varies* and nothing is fixed — the
    composition is not determined, and the fractions come back empty: the
    writers then pin no composition rather than ``x = 0`` for every compound,
    which would claim the fit applies to a mixture of nothing.
    Both fit backends call this, so they cannot disagree on it.
    """
    reported: dict[str, float] = {}
    for key, value in fixed.items():
        axis = axes.get(key)
        if (
            axis is not None
            and getattr(axis, "quantity", None) == "mole_fraction"
            and getattr(axis, "compound", None)
        ):
            reported[axis.compound] = float(value)
    compounds = tuple(compounds)
    missing = [c for c in compounds if c not in reported]
    if len(missing) > 1:
        return compounds, ()
    out = dict(reported)
    if missing:
        out[missing[0]] = max(0.0, 1.0 - sum(reported.values()))
    return compounds, tuple(out[c] for c in compounds)


@dataclass(frozen=True)
class VariableBinding:
    """One equation symbol and what it refers to.

    Backend-agnostic on purpose: the fit backends build these without
    importing the schema, and :func:`to_model_variables` is the only place
    that turns them into ``core.lib.ModelVariable``.
    """

    symbol: str
    role: str  # "input" | "output"
    dimension_id: Optional[str] = None
    quantity: Optional[str] = None
    unit: Optional[str] = None


def bindings_for(
    model: Any,
    *,
    feature_columns: Mapping[str, Optional[str]],
    axes: Mapping[str, Any],
    output_column: Optional[str] = None,
) -> tuple[VariableBinding, ...]:
    """Bindings for ``model``'s symbols against the axes it was fitted on.

    ``feature_columns`` maps each feature symbol to a column key of ``axes``
    (what :func:`fairfluids.analysis.fit_resolved.feature_binding` returns);
    ``output_column`` is the column the observation came from. A column that is
    not in ``axes`` yields a binding with the role alone, which is what a fit
    outside the resolver can honestly say.
    """
    bindings: list[VariableBinding] = []
    for symbol in getattr(model, "features", ()) or ():
        bindings.append(
            _binding(symbol, "input", axes.get(feature_columns.get(symbol) or ""))
        )
    bindings.append(
        _binding(
            getattr(model, "observation_symbol", None) or str(getattr(model, "property", "y")),
            "output",
            axes.get(output_column or ""),
            fallback_quantity=getattr(model, "property", None),
        )
    )
    return tuple(bindings)


def _binding(
    symbol: str,
    role: str,
    axis: Any,
    *,
    fallback_quantity: Optional[str] = None,
) -> VariableBinding:
    if axis is None:
        return VariableBinding(symbol=symbol, role=role, quantity=fallback_quantity)
    return VariableBinding(
        symbol=symbol,
        role=role,
        dimension_id=getattr(axis, "dimension_id", None),
        quantity=getattr(axis, "quantity", None) or fallback_quantity,
        unit=getattr(axis, "unit", None),
    )


def to_model_variables(bindings: tuple[VariableBinding, ...]) -> list[Any]:
    """Map bindings onto ``core.lib.ModelVariable`` objects.

    An unrecognised quantity string is dropped rather than raising: a fit of a
    quantity the schema has no kind for should still write its symbols.
    """
    from fairfluids.core.lib import (
        ModelVariable,
        QuantityKind,
        UnitDefinition,
        VariableRole,
    )

    variables: list[Any] = []
    for b in bindings:
        quantity = None
        if b.quantity is not None:
            try:
                quantity = QuantityKind(b.quantity)
            except ValueError:
                quantity = None
        variables.append(
            ModelVariable(
                symbol=b.symbol,
                role=VariableRole(b.role),
                dimensionID=b.dimension_id,
                quantity=quantity,
                unit=UnitDefinition(ucumCode=b.unit, name=b.unit) if b.unit else None,
            )
        )
    return variables
