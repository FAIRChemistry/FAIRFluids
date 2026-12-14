"""Deterministic implementation of the five FAIRFluids LPG projection rules."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field, fields
from typing import Any

from pydantic import BaseModel

from .canonicalize import (
    CONCENTRATION_ALIASES,
    StateContext,
    UnitConversionError,
    canonical_quantity,
    canonical_unit,
    canonicalize,
    canonicalize_with_metadata,
    ucum_scalar_factor,
)
from .identity import KEY_SCHEME, bin_fraction, composition_signature, fluid_identity_key
from .input_adapter import (
    CompositionEntryIR,
    CompositionIR,
    ConditionIR,
    DataPointIR,
    DimensionIR,
    DimensionValueIR,
    DocumentIR,
    SeriesIR,
    SystemIR,
    load_document,
)

LOGGER = logging.getLogger(__name__)
_TOLERANCE = 1e-9
_ZERO_TOLERANCE = 1e-12
# Reported mole fractions carry only a few decimals, so a complete composition
# routinely sums to e.g. 1.0001. Treat deviations within this budget as rounding
# (normalize them) rather than rejecting otherwise-valid compositions.
_ROUNDING_TOLERANCE = 1e-3
_COMPOSITION_QUANTITIES = {
    "mass_fraction",
    "molality",
    "molar_concentration",
    "molarity",
    "mole_fraction",
    "volume_fraction",
}


class ProjectionError(ValueError):
    """Raised when graph projection would require a heuristic."""


class CompositionNormalizationError(ProjectionError):
    """Raised when a composition cannot be normalized exactly."""


@dataclass
class GraphProjection:
    documents: list[dict[str, Any]] = field(default_factory=list)
    identified_compounds: list[dict[str, Any]] = field(default_factory=list)
    fallback_compounds: list[dict[str, Any]] = field(default_factory=list)
    systems: list[dict[str, Any]] = field(default_factory=list)
    system_components: list[dict[str, Any]] = field(default_factory=list)
    methods: list[dict[str, Any]] = field(default_factory=list)
    units: list[dict[str, Any]] = field(default_factory=list)
    state_spaces: list[dict[str, Any]] = field(default_factory=list)
    input_dimensions: list[dict[str, Any]] = field(default_factory=list)
    output_dimensions: list[dict[str, Any]] = field(default_factory=list)
    datasets: list[dict[str, Any]] = field(default_factory=list)
    series: list[dict[str, Any]] = field(default_factory=list)
    series_composition: list[dict[str, Any]] = field(default_factory=list)
    datapoints: list[dict[str, Any]] = field(default_factory=list)
    state_values: list[dict[str, Any]] = field(default_factory=list)
    composition_state_values: list[dict[str, Any]] = field(default_factory=list)
    prop_values: list[dict[str, Any]] = field(default_factory=list)
    series_methods: list[dict[str, Any]] = field(default_factory=list)
    prop_methods: list[dict[str, Any]] = field(default_factory=list)
    derivations: list[dict[str, Any]] = field(default_factory=list)
    dimension_derivations: list[dict[str, Any]] = field(default_factory=list)
    datapoint_derivations: list[dict[str, Any]] = field(default_factory=list)
    value_derivations: list[dict[str, Any]] = field(default_factory=list)
    composition_derivations: list[dict[str, Any]] = field(default_factory=list)
    state_derivations: list[dict[str, Any]] = field(default_factory=list)
    prop_derivations: list[dict[str, Any]] = field(default_factory=list)
    fluid_identities: list[dict[str, Any]] = field(default_factory=list)
    fluid_components: list[dict[str, Any]] = field(default_factory=list)
    series_fluids: list[dict[str, Any]] = field(default_factory=list)
    datapoint_fluids: list[dict[str, Any]] = field(default_factory=list)
    # What the projection could not store, with the reason: reported by the
    # loader, never written to the graph. A skip used to reach only the log,
    # so a batch report said "loaded" for a document that lost columns.
    skipped: list[dict[str, Any]] = field(default_factory=list)

    _NOT_BATCHES = frozenset({"skipped"})

    def batches(self) -> dict[str, list[dict[str, Any]]]:
        return {
            item.name: getattr(self, item.name)
            for item in fields(self)
            if item.name not in self._NOT_BATCHES
        }

    def counts(self) -> dict[str, int]:
        return {name: len(rows) for name, rows in self.batches().items()}


@dataclass(frozen=True)
class NormalizedComposition:
    fractions: dict[str, float]
    converted: bool
    operation_name: str
    source_representation: str
    # Set when the fractions do not close to one by design: the source states
    # some components and leaves the rest unknown (v3.3 CompositionClosure).
    # A missing component is then unknown, not absent.
    closure: str | None = None


class _UnderDetermined(CompositionNormalizationError):
    """The stated fractions are fine; the remainder cannot be attributed."""


@dataclass(frozen=True)
class _ValueSpec:
    kind: str
    dimension: DimensionIR
    dimension_index: int
    value: float
    ucum: str
    value_key: str
    is_fixed: bool = False
    limit_type: str | None = None
    reported_digits: int | None = None
    derivation_id: str | None = None  # v3.3 (D8): this single value is derived
    uncertainty: dict[str, Any] | None = None


def _uncertainty_props(
    unc: dict[str, Any] | None, value: float, source_ucum: str | None, target_ucum: str
) -> dict[str, Any]:
    """An Uncertainty as value-node properties, in the value's canonical unit.

    The magnitude is scaled like the value but without the offset (an
    uncertainty is a difference: ±0.1 °C is ±0.1 K). A relative uncertainty
    becomes u_r·|x| and keeps its reported figure. Where the conversion changes
    dimension (a molarity read as molality needs density), the magnitude is not
    converted and only the type and coverage are kept.
    """
    if not unc:
        return {}
    props: dict[str, Any] = {
        "uncertaintyType": _enum_value(unc.get("type")),
        "coverageProbability": unc.get("coverageProbability"),
        "coverageFactor": unc.get("coverageFactor"),
        "uncertaintyRelative": unc.get("relativeValue"),
    }
    try:
        factor = ucum_scalar_factor(source_ucum, target_ucum, is_difference=True)
    except UnitConversionError:
        factor = None
    if factor is None:
        return props
    scale = abs(factor.scale)

    def _scaled(key: str) -> float | None:
        raw = unc.get(key)
        return None if raw is None else abs(float(raw)) * scale

    symmetric = _scaled("value")
    if symmetric is None and unc.get("relativeValue") is not None:
        symmetric = abs(float(unc["relativeValue"]) * value) * scale
    props.update(
        uncertainty=symmetric,
        uncertaintyLower=_scaled("lowerValue"),
        uncertaintyUpper=_scaled("upperValue"),
    )
    return props


def _enum_value(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value))


def _compound_identity(doc_id: str, compound: Any) -> tuple[str, bool]:
    if compound.standardInChIKey:
        return f"inchi:{compound.standardInChIKey.strip().upper()}", False
    return f"fallback:{doc_id}:{compound.compoundID}", True


def _system_identity(
    doc_id: str,
    system: SystemIR,
    compounds: dict[str, Any],
) -> tuple[str, str]:
    if not system.component:
        raise ProjectionError(f"system {system.systemID!r} has no components")
    # Membership only. Roles (solvent, solute) are how one paper describes the
    # mixture, not what the mixture is: they used to be part of the key, so two
    # papers on the same mixture split its System and FluidIdentity. They now
    # travel per document on the DECLARES_SYSTEM edge.
    tokens = sorted(
        {_compound_identity(doc_id, compounds[c.compoundID])[0] for c in system.component}
    )
    signature = "||".join(tokens)
    digest = hashlib.sha256(signature.encode("utf-8")).hexdigest()
    return f"system:{KEY_SCHEME}:{digest}", signature


def make_system_key(
    document: DocumentIR | dict[str, Any] | BaseModel,
    system_id: str,
) -> str:
    doc = document if isinstance(document, DocumentIR) else load_document(document)
    compounds = {item.compoundID: item for item in doc.compound}
    systems = {item.systemID: item for item in doc.system}
    try:
        system = systems[system_id]
    except KeyError as exc:
        raise ProjectionError(f"unknown system {system_id!r}") from exc
    return _system_identity(doc.documentID, system, compounds)[0]


def _ordered_dimensions(
    dimensions: list[DimensionIR], scope: str
) -> list[tuple[DimensionIR, int]]:
    if not dimensions:
        return []
    explicit = [dimension.axisIndex is not None for dimension in dimensions]
    if any(explicit) and not all(explicit):
        raise ProjectionError(f"{scope} mixes explicit and implicit axisIndex values")
    if all(explicit):
        ordered = sorted(dimensions, key=lambda item: int(item.axisIndex or 0))
        indexes = [int(item.axisIndex or 0) for item in ordered]
        if indexes != list(range(len(ordered))):
            raise ProjectionError(
                f"{scope} axisIndex values must be unique and contiguous from zero"
            )
        return [(dimension, int(dimension.axisIndex or 0)) for dimension in ordered]
    return list(zip(dimensions, range(len(dimensions)), strict=True))


def _clean_entries(
    composition: CompositionIR,
) -> tuple[dict[str, tuple[float, CompositionEntryIR]], bool]:
    entries: dict[str, tuple[float, CompositionEntryIR]] = {}
    removed_zero = False
    for entry in composition.entry:
        if not math.isfinite(entry.value):
            raise CompositionNormalizationError(
                f"non-finite composition value for {entry.compoundID!r}"
            )
        if entry.value < -_ZERO_TOLERANCE:
            raise CompositionNormalizationError(
                f"negative composition value for {entry.compoundID!r}"
            )
        if entry.compoundID in entries:
            raise CompositionNormalizationError(
                f"duplicate composition entry {entry.compoundID!r}"
            )
        if entry.value <= _ZERO_TOLERANCE:
            removed_zero = True
            continue
        entries[entry.compoundID] = (float(entry.value), entry)
    return entries, removed_zero


def _complete_fraction(
    values: dict[str, float],
    component_ids: list[str],
    implied_component: str | None,
) -> tuple[dict[str, float], bool]:
    unknown = set(values) - set(component_ids)
    if unknown:
        raise CompositionNormalizationError(
            f"composition references non-system compounds: {sorted(unknown)}"
        )
    total = sum(values.values())
    if total > 1.0 + _ROUNDING_TOLERANCE:
        raise CompositionNormalizationError(
            f"composition fractions sum to {total}, greater than one"
        )

    converted = False
    missing = [component for component in component_ids if component not in values]
    if total < 1.0 - _ROUNDING_TOLERANCE:
        target = implied_component
        if target is not None:
            if target not in component_ids:
                raise CompositionNormalizationError(
                    f"implied component {target!r} is not in the system"
                )
            if target in values:
                raise CompositionNormalizationError(
                    f"implied component {target!r} is already explicit"
                )
        elif len(missing) == 1:
            target = missing[0]
        else:
            raise _UnderDetermined(
                "composition is under-determined; an explicit impliedComponent "
                "or exactly one missing system component is required"
            )
        complement = 1.0 - total
        if complement > _ZERO_TOLERANCE:
            values[target] = complement
        converted = True
    elif total <= _ZERO_TOLERANCE:
        raise CompositionNormalizationError("composition has no positive entries")

    total = sum(values.values())
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=_ROUNDING_TOLERANCE):
        raise CompositionNormalizationError(
            f"composition fractions do not close: sum={total}"
        )
    return (
        {
            component: value / total
            for component, value in values.items()
            if value > _ZERO_TOLERANCE
        },
        converted,
    )


def _mass_to_mole(
    mass_fractions: dict[str, float],
    compounds: dict[str, Any],
) -> dict[str, float]:
    missing_mw = [
        compound_id
        for compound_id in mass_fractions
        if not compounds[compound_id].molecularWeight
    ]
    if missing_mw:
        raise CompositionNormalizationError(
            f"mass-to-mole conversion needs molecularWeight for {missing_mw}"
        )
    amounts = {
        compound_id: fraction / compounds[compound_id].molecularWeight
        for compound_id, fraction in mass_fractions.items()
    }
    total = sum(amounts.values())
    if total <= 0:
        raise CompositionNormalizationError("mass fractions yield no moles")
    return {compound_id: amount / total for compound_id, amount in amounts.items()}


def _parse_ratio(
    composition: CompositionIR,
    component_ids: list[str],
) -> dict[str, float] | None:
    if composition.ratio is None:
        return None
    ratio = composition.ratio
    if isinstance(ratio, dict):
        amounts = {str(key): float(value) for key, value in ratio.items()}
    else:
        if isinstance(ratio, str):
            try:
                numbers = [float(value.strip()) for value in ratio.split(":")]
            except ValueError as exc:
                raise CompositionNormalizationError(f"invalid ratio {ratio!r}") from exc
        else:
            numbers = [float(value) for value in ratio]
        ratio_components = composition.ratioComponents or component_ids
        if len(numbers) != len(ratio_components):
            raise CompositionNormalizationError(
                "ratio needs one explicitly ordered component per value"
            )
        amounts = dict(zip(ratio_components, numbers, strict=True))

    if any(value < 0 or not math.isfinite(value) for value in amounts.values()):
        raise CompositionNormalizationError(
            "ratio values must be finite and non-negative"
        )
    if set(amounts) - set(component_ids):
        raise CompositionNormalizationError("ratio references a non-system compound")
    if sum(amounts.values()) <= 0:
        raise CompositionNormalizationError("ratio sum must be positive")
    return amounts


def _normalize_solvent_basis(
    composition: CompositionIR,
    entries: dict[str, tuple[float, CompositionEntryIR]],
    component_ids: list[str],
    compounds: dict[str, Any],
) -> dict[str, float] | None:
    scoped_solvents = [
        compound_id
        for compound_id, (_, entry) in entries.items()
        if (entry.scope or "").lower() == "solvent"
    ]
    solvent_ids = composition.solventComponents or scoped_solvents
    if not solvent_ids and (composition.basis or "").lower() != "solvent":
        return None
    if not solvent_ids:
        solvent_ids = list(entries)
    if set(solvent_ids) - set(component_ids):
        raise CompositionNormalizationError(
            "solvent basis references unknown compounds"
        )

    solvent_entries = {
        compound_id: pair
        for compound_id, pair in entries.items()
        if compound_id in solvent_ids
    }
    whole_entries = {
        compound_id: pair
        for compound_id, pair in entries.items()
        if compound_id not in solvent_ids
    }
    solvent_bases = {
        (entry.basis or composition.type).lower()
        for _, entry in solvent_entries.values()
    }
    if len(solvent_bases) != 1:
        raise CompositionNormalizationError(
            "mixed solvent-internal bases are ambiguous"
        )
    solvent_basis = next(iter(solvent_bases))
    solvent_values, _ = _complete_fraction(
        {key: pair[0] for key, pair in solvent_entries.items()},
        solvent_ids,
        composition.impliedComponent
        if composition.impliedComponent in solvent_ids
        else None,
    )
    if solvent_basis == "mass_fraction":
        solvent_values = _mass_to_mole(solvent_values, compounds)
    elif solvent_basis != "mole_fraction":
        raise CompositionNormalizationError(
            f"unsupported solvent basis {solvent_basis!r}"
        )

    whole_bases = {
        (entry.basis or "mole_fraction").lower() for _, entry in whole_entries.values()
    }
    if whole_bases - {"mole_fraction"}:
        raise CompositionNormalizationError(
            "non-solvent entries must be whole-sample mole fractions"
        )
    whole = {key: pair[0] for key, pair in whole_entries.items()}
    whole_total = sum(whole.values())
    if whole_total > 1.0 + _TOLERANCE:
        raise CompositionNormalizationError("whole-sample fractions exceed one")
    solvent_share = max(0.0, 1.0 - whole_total)
    output = dict(whole)
    output.update(
        {
            compound_id: fraction * solvent_share
            for compound_id, fraction in solvent_values.items()
        }
    )
    return output


def normalize_composition(
    composition: CompositionIR,
    system: SystemIR,
    compounds: dict[str, Any],
    *,
    implied_component: str | None = None,
    source_representation: dict[str, Any] | None = None,
) -> NormalizedComposition:
    """Normalize implied, ratio, solvent, mass, and molality forms to mole fraction."""

    component_ids = [component.compoundID for component in system.component]
    entries, removed_zero = _clean_entries(composition)
    implied = composition.impliedComponent or implied_component
    source = source_representation or composition.model_dump(
        mode="json", exclude_none=True
    )

    ratio = _parse_ratio(composition, component_ids)
    if ratio is not None:
        explicit = {key: pair[0] for key, pair in entries.items() if key not in ratio}
        explicit_total = sum(explicit.values())
        if explicit_total > 1.0 + _TOLERANCE:
            raise CompositionNormalizationError("explicit ratio diluent exceeds one")
        remaining = max(0.0, 1.0 - explicit_total)
        ratio_total = sum(ratio.values())
        fractions = dict(explicit)
        fractions.update(
            {
                compound_id: amount / ratio_total * remaining
                for compound_id, amount in ratio.items()
            }
        )
        operation = "ratio_to_whole_sample_mole_fraction"
        converted = True
    else:
        solvent = _normalize_solvent_basis(
            composition, entries, component_ids, compounds
        )
        if solvent is not None:
            fractions = solvent
            operation = "solvent_basis_to_whole_sample_mole_fraction"
            converted = True
        else:
            bases = {
                (entry.basis or composition.type).lower()
                for _, entry in entries.values()
            }
            if not bases:
                raise CompositionNormalizationError(
                    "composition has no positive entries"
                )
            if len(bases) != 1:
                raise CompositionNormalizationError(
                    f"mixed composition bases cannot be projected: {sorted(bases)}"
                )
            basis = next(iter(bases))
            values = {key: pair[0] for key, pair in entries.items()}
            if basis == "mole_fraction":
                declared = _enum_value(getattr(composition, "closure", None))
                if declared and declared != "complete":
                    # The document says it is partial (v3.3): project what it
                    # states, as stated. Completing or rescaling would invent.
                    return _partial(values, component_ids, declared, source)
                try:
                    fractions, completed = _complete_fraction(
                        dict(values), component_ids, implied
                    )
                except _UnderDetermined:
                    # Two or more components unreported and no marker: the
                    # ingest keeps such a composition as under-determined, and
                    # so does the graph — instead of dropping the coordinate.
                    return _partial(values, component_ids, "under_determined", source)
                operation = (
                    "expand_implied_component"
                    if completed
                    else "mole_fraction_identity"
                )
                converted = completed or removed_zero
            elif basis == "mass_fraction":
                mass, _ = _complete_fraction(values, component_ids, implied)
                fractions = _mass_to_mole(mass, compounds)
                operation = "mass_fraction_to_mole_fraction"
                converted = True
            elif basis == "molality":
                solvent_candidates = [
                    component for component in component_ids if component not in values
                ]
                solvent_id = implied
                if solvent_id is None and len(solvent_candidates) == 1:
                    solvent_id = solvent_candidates[0]
                if solvent_id is None or solvent_id not in solvent_candidates:
                    raise CompositionNormalizationError(
                        "molality normalization needs exactly one explicit solvent"
                    )
                if not compounds[solvent_id].molecularWeight:
                    raise CompositionNormalizationError(
                        f"molality normalization needs molecularWeight for {solvent_id!r}"
                    )
                amounts: dict[str, float] = {}
                for compound_id, (value, entry) in entries.items():
                    if entry.sourceUnit is None:
                        raise CompositionNormalizationError(
                            f"molality entry {compound_id!r} has no UCUM unit"
                        )
                    amounts[compound_id] = canonicalize(
                        value,
                        entry.sourceUnit.ucumCode,
                        "molality",
                    )
                amounts[solvent_id] = 1000.0 / compounds[solvent_id].molecularWeight
                total = sum(amounts.values())
                fractions = {
                    compound_id: amount / total
                    for compound_id, amount in amounts.items()
                }
                operation = "molality_to_whole_sample_mole_fraction"
                converted = True
            elif basis in {"volume_fraction", "molar_concentration", "molarity"}:
                raise CompositionNormalizationError(
                    f"{basis} composition requires density state; no state was supplied"
                )
            else:
                raise CompositionNormalizationError(
                    f"unsupported composition basis {basis!r}"
                )

    fractions = {
        key: value for key, value in fractions.items() if value > _ZERO_TOLERANCE
    }
    total = sum(fractions.values())
    if not math.isclose(total, 1.0, abs_tol=_ROUNDING_TOLERANCE, rel_tol=0.0):
        raise CompositionNormalizationError(
            f"normalized composition does not sum to one: {total}"
        )
    fractions = {key: value / total for key, value in fractions.items()}
    return NormalizedComposition(
        fractions=fractions,
        converted=converted,
        operation_name=operation,
        source_representation=json.dumps(
            source, sort_keys=True, separators=(",", ":"), default=str
        ),
    )


def _partial(
    values: dict[str, float],
    component_ids: list[str],
    closure: str,
    source: dict[str, Any],
) -> NormalizedComposition:
    """The stated mole fractions of a composition that does not close."""
    unknown = set(values) - set(component_ids)
    if unknown:
        raise CompositionNormalizationError(
            f"composition references non-system compounds: {sorted(unknown)}"
        )
    total = sum(values.values())
    if total > 1.0 + _ROUNDING_TOLERANCE:
        raise CompositionNormalizationError(
            f"composition fractions sum to {total}, greater than one"
        )
    return NormalizedComposition(
        fractions={k: v for k, v in values.items() if v > _ZERO_TOLERANCE},
        converted=False,
        operation_name="mole_fraction_partial",
        source_representation=json.dumps(
            source, sort_keys=True, separators=(",", ":"), default=str
        ),
        closure=closure,
    )


def _series_composition(
    series: SeriesIR,
    system: SystemIR,
    compounds: dict[str, Any],
) -> NormalizedComposition | None:
    explicit = [
        condition for condition in series.condition if condition.composition is not None
    ]
    scalar = [
        condition
        for condition in series.condition
        if condition.composition is None
        and not condition.dimensionID
        and (condition.quantity or "").lower() in _COMPOSITION_QUANTITIES
    ]
    if explicit and scalar:
        raise CompositionNormalizationError(
            f"series {series.seriesID!r} mixes composition object and scalar forms"
        )
    if len(explicit) > 1:
        raise CompositionNormalizationError(
            f"series {series.seriesID!r} has multiple composition objects"
        )
    if explicit:
        condition = explicit[0]
        assert condition.composition is not None
        return normalize_composition(
            condition.composition,
            system,
            compounds,
            implied_component=(condition.impliedComponent or series.impliedComponent),
        )
    if not scalar:
        return None
    if any(not condition.appliesTo for condition in scalar):
        raise CompositionNormalizationError(
            f"series {series.seriesID!r} has component-specific composition "
            "without appliesTo"
        )

    bases = {(condition.quantity or "").lower() for condition in scalar}
    composition_type = next(iter(bases)) if len(bases) == 1 else "mixed"
    entries = [
        CompositionEntryIR(
            compoundID=str(condition.appliesTo),
            value=float(condition.value),
            basis=(condition.quantity or "").lower(),
            scope=condition.basis,
            sourceUnit=condition.unit,
        )
        for condition in scalar
    ]
    composition = CompositionIR(
        type=composition_type,
        entry=entries,
        impliedComponent=series.impliedComponent,
        solventComponents=list(getattr(series, "solventComponents", []) or []),
    )
    source = {
        "scalarConditions": [
            condition.model_dump(mode="json", exclude_none=True) for condition in scalar
        ]
    }
    return normalize_composition(
        composition,
        system,
        compounds,
        source_representation=source,
    )


def _state_constraints(
    series: SeriesIR,
    input_map: dict[str, DimensionIR],
) -> list[str]:
    """``["pressure=saturation"]`` for the conditions that pin by constraint."""
    out: list[str] = []
    for condition in series.condition:
        constraint = _enum_value(getattr(condition, "constraint", None))
        if not constraint:
            continue
        dimension = input_map.get(condition.dimensionID or "")
        quantity = dimension.quantity if dimension else condition.quantity
        out.append(f"{quantity}={constraint}" if quantity else constraint)
    return out


def _dimension_row(
    doc_id: str,
    state_space_id: str,
    dimension: DimensionIR,
    index: int,
) -> dict[str, Any]:
    return {
        "docId": doc_id,
        "stateSpaceId": state_space_id,
        "stateSpaceKey": f"{doc_id}|{state_space_id}",
        "dimensionId": dimension.dimensionID,
        "dimensionKey": f"{doc_id}|{state_space_id}|{dimension.dimensionID}",
        "quantity": canonical_quantity(dimension.quantity),
        "ucum": canonical_unit(dimension.quantity),
        "appliesTo": dimension.appliesTo,
        # Which phase the column describes (ThermoML ePropPhase/eVarPhase).
        # Without it a vapour viscosity and a liquid one look alike.
        "phase": _enum_value(dimension.phase),
        "phaseOf": dimension.phaseOf,
        "referenceState": (
            json.dumps(
                dimension.referenceState,
                sort_keys=True,
                separators=(",", ":"),
            )
            if dimension.referenceState
            else None
        ),
        # v3.3 (D9): absent means "per mole of true compounds"; present means
        # the molar quantity counts this formula unit as one mole, so two
        # documents' molar volumes are only comparable when both agree.
        "molarBasis": (
            json.dumps(dimension.molarBasis, sort_keys=True, separators=(",", ":"))
            if dimension.molarBasis
            else None
        ),
        "index": index,
    }


def _state_context_for(
    target: _ValueSpec,
    all_specs: list[_ValueSpec],
    compounds: dict[str, Any],
    datapoint_id: str,
) -> StateContext | dict[str, Any] | None:
    if target.dimension.quantity.lower() == "temperature":
        if target.dimension.referenceState:
            return {"referenceState": target.dimension.referenceState}
        return None
    if target.dimension.quantity.lower() not in CONCENTRATION_ALIASES:
        return None

    density_specs = [
        spec
        for spec in all_specs
        if canonical_quantity(spec.dimension.quantity) == "density"
    ]
    if len(density_specs) != 1:
        # No same-state density: store as molar_concentration in mol/m3
        # (the document-side label). Deriving molality needs density.
        return None
    density_spec = density_specs[0]
    density = canonicalize(
        density_spec.value,
        density_spec.ucum,
        density_spec.dimension.quantity,
        (
            {"referenceState": density_spec.dimension.referenceState}
            if density_spec.dimension.referenceState
            else None
        ),
    )
    compound_id = target.dimension.appliesTo
    if not compound_id or compound_id not in compounds:
        raise ProjectionError(
            f"molarity dimension {target.dimension.dimensionID!r} needs appliesTo"
        )
    molar_mass = compounds[compound_id].molecularWeight
    if not molar_mass:
        raise ProjectionError(
            f"molarity conversion needs molecularWeight for {compound_id!r}"
        )
    return StateContext(
        density=density,
        density_ucum="kg/m3",
        molar_mass=float(molar_mass),
        molar_mass_ucum="g/mol",
        source_datapoint=datapoint_id,
        source_value_key=density_spec.value_key,
        reference_state=target.dimension.referenceState,
    )


def _point_composition(
    composition_dimensions: list[tuple[DimensionIR, int]],
    datapoint: DataPointIR,
    fixed_conditions: dict[str, ConditionIR],
    series: SeriesIR,
    system: SystemIR,
    compounds: dict[str, Any],
) -> NormalizedComposition | None:
    """Normalize a per-DataPoint composition given by varying/fixed dimensions.

    A composition scan reports one component's fraction per axis; the same Rule 2
    machinery that resolves a fixed composition object (implied-component
    expansion, mass/molality/solvent-basis conversion, closure) is applied to
    each point so the emitted mole-fraction :AT edges are symmetric with the
    fixed case.
    """
    point_inputs = {value.dimensionID: value for value in datapoint.inputValue}
    entries: list[CompositionEntryIR] = []
    bases: set[str] = set()
    for dimension, _ in composition_dimensions:
        compound_id = dimension.appliesTo
        if not compound_id:
            raise ProjectionError(
                f"composition dimension {dimension.dimensionID!r} needs appliesTo"
            )
        condition = fixed_conditions.get(dimension.dimensionID)
        varying = point_inputs.get(dimension.dimensionID)
        if condition is not None and varying is not None:
            raise ProjectionError(
                f"dimension {dimension.dimensionID!r} is fixed and varying in "
                f"series {series.seriesID!r}"
            )
        if condition is not None:
            value = float(condition.value)
            unit = condition.unit or dimension.unit
        elif varying is not None:
            value = float(varying.value)
            unit = dimension.unit
        else:
            # No coordinate for this component at this point: it is the implied
            # or closure component and is filled by normalization.
            continue
        basis = dimension.quantity.lower()
        bases.add(basis)
        entries.append(
            CompositionEntryIR(
                compoundID=compound_id,
                value=value,
                basis=basis,
                sourceUnit=unit,
            )
        )
    if not entries:
        return None
    composition = CompositionIR(
        type=next(iter(bases)) if len(bases) == 1 else "mixed",
        entry=entries,
        impliedComponent=series.impliedComponent,
        solventComponents=list(getattr(series, "solventComponents", []) or []),
    )
    source = {
        "compositionDimensions": [
            entry.model_dump(mode="json", exclude_none=True) for entry in entries
        ]
    }
    return normalize_composition(
        composition,
        system,
        compounds,
        implied_component=series.impliedComponent,
        source_representation=source,
    )


def _point_value_specs(
    doc_id: str,
    series_id: str,
    datapoint: DataPointIR,
    input_dimensions: list[tuple[DimensionIR, int]],
    output_dimensions: list[tuple[DimensionIR, int]],
    fixed_conditions: dict[str, ConditionIR],
    skip_dimension_ids: frozenset[str] = frozenset(),
    optional_dimension_ids: frozenset[str] = frozenset(),
) -> list[_ValueSpec]:
    point_inputs = {value.dimensionID: value for value in datapoint.inputValue}
    if len(point_inputs) != len(datapoint.inputValue):
        raise ProjectionError(
            f"datapoint {datapoint.datapointID!r} repeats an input dimension"
        )
    point_outputs = {value.dimensionID: value for value in datapoint.outputValue}
    if len(point_outputs) != len(datapoint.outputValue):
        raise ProjectionError(
            f"datapoint {datapoint.datapointID!r} repeats an output dimension"
        )

    input_ids = {dimension.dimensionID for dimension, _ in input_dimensions}
    output_ids = {dimension.dimensionID for dimension, _ in output_dimensions}
    if set(point_inputs) - input_ids:
        raise ProjectionError(
            f"datapoint {datapoint.datapointID!r} references unknown inputs "
            f"{sorted(set(point_inputs) - input_ids)}"
        )
    if set(point_outputs) - output_ids:
        raise ProjectionError(
            f"datapoint {datapoint.datapointID!r} references unknown outputs "
            f"{sorted(set(point_outputs) - output_ids)}"
        )

    specs: list[_ValueSpec] = []
    for dimension, index in input_dimensions:
        # Composition input dimensions are normalized to mole fraction and
        # emitted as composition :AT StateValues elsewhere, not as raw scalars.
        if dimension.dimensionID in skip_dimension_ids:
            continue
        condition = fixed_conditions.get(dimension.dimensionID)
        value = point_inputs.get(dimension.dimensionID)
        if condition is not None and value is not None:
            raise ProjectionError(
                f"dimension {dimension.dimensionID!r} is fixed and varying in "
                f"series {series_id!r}"
            )
        if condition is None and value is None:
            if dimension.dimensionID in optional_dimension_ids:
                # A composition axis kept raw after a failed normalization:
                # this point simply does not report that component.
                continue
            raise ProjectionError(
                f"datapoint {datapoint.datapointID!r} has no coordinate for "
                f"input dimension {dimension.dimensionID!r}"
            )
        if condition is not None:
            source_value = float(condition.value)
            source_unit = (
                condition.unit.ucumCode if condition.unit else dimension.unit.ucumCode
            )
            limit_type = None
            reported_digits = None
            is_fixed = True
            uncertainty = condition.uncertainty
        else:
            assert value is not None
            source_value = float(value.value)
            source_unit = dimension.unit.ucumCode
            limit_type = value.limitType
            reported_digits = value.reportedDigits
            is_fixed = False
            uncertainty = value.uncertainty
        specs.append(
            _ValueSpec(
                kind="state",
                dimension=dimension,
                dimension_index=index,
                value=source_value,
                ucum=source_unit,
                value_key=(
                    f"state:{doc_id}:{series_id}:{datapoint.datapointID}:"
                    f"{dimension.dimensionID}"
                ),
                is_fixed=is_fixed,
                limit_type=limit_type,
                reported_digits=reported_digits,
                derivation_id=(value.derivationID if value is not None else None),
                uncertainty=uncertainty,
            )
        )

    for dimension, index in output_dimensions:
        if dimension.dimensionID in skip_dimension_ids:
            continue
        value: DimensionValueIR | None = point_outputs.get(dimension.dimensionID)
        if value is None:
            continue
        specs.append(
            _ValueSpec(
                kind="prop",
                dimension=dimension,
                dimension_index=index,
                value=float(value.value),
                ucum=dimension.unit.ucumCode,
                value_key=(
                    f"prop:{doc_id}:{series_id}:{datapoint.datapointID}:"
                    f"{dimension.dimensionID}"
                ),
                limit_type=value.limitType,
                derivation_id=value.derivationID,
                reported_digits=value.reportedDigits,
                uncertainty=value.uncertainty,
            )
        )
    return specs


def project_document(
    document: DocumentIR | dict[str, Any] | BaseModel,
) -> GraphProjection:
    """Project one validated FAIRFluids document into batched Cypher rows."""

    doc = document if isinstance(document, DocumentIR) else load_document(document)
    projection = GraphProjection()
    doc_id = doc.documentID
    citation = doc.citation
    curation = doc.curation
    projection.documents.append(
        {
            "docId": doc_id,
            "version": doc.version,
            "doi": citation.doi if citation else None,
            "title": citation.title if citation else None,
            "publicationYear": (
                str(citation.publicationYear)
                if citation and citation.publicationYear is not None
                else None
            ),
            "reviewStatus": (
                (curation.reviewStatus or "unreviewed").lower()
                if curation
                else "unreviewed"
            ),
        }
    )

    compounds = {compound.compoundID: compound for compound in doc.compound}
    compound_identities: dict[str, str] = {}
    for compound in doc.compound:
        identity, fallback = _compound_identity(doc_id, compound)
        compound_identities[compound.compoundID] = identity
        common = {
            "identityKey": identity,
            "commonName": compound.commonName,
            "iupacName": compound.iupacName,
            "cas": compound.casNumber,
            "mw": compound.molecularWeight,
            "smiles": compound.smiles,
            "formula": compound.molecularFormula,
        }
        if fallback:
            LOGGER.warning(
                "Compound %s/%s has no InChIKey; keeping document-local identity",
                doc_id,
                compound.compoundID,
            )
            projection.fallback_compounds.append(
                {
                    **common,
                    "docId": doc_id,
                    "compoundId": compound.compoundID,
                    "fallbackKey": f"{doc_id}|{compound.compoundID}",
                }
            )
        else:
            projection.identified_compounds.append(
                {
                    **common,
                    "inchikey": compound.standardInChIKey.strip().upper(),
                }
            )

    systems = {system.systemID: system for system in doc.system}
    system_keys: dict[str, str] = {}
    for system in doc.system:
        system_key, signature = _system_identity(doc_id, system, compounds)
        system_keys[system.systemID] = system_key
        projection.systems.append(
            {
                "docId": doc_id,
                "systemId": system.systemID,
                "systemKey": system_key,
                "identitySignature": signature,
                "name": system.name,
                "description": system.description,
                # this paper's roles, as "compoundIdentity=role"
                "roles": sorted(
                    f"{compound_identities[c.compoundID]}={_enum_value(c.role)}"
                    for c in system.component
                    if _enum_value(c.role) and _enum_value(c.role) != "unspecified"
                ),
            }
        )
        for component in system.component:
            projection.system_components.append(
                {
                    "systemKey": system_key,
                    "compoundIdentityKey": compound_identities[component.compoundID],
                }
            )

    seen_fluids: set[str] = set()
    seen_series_fluids: set[tuple[str, str]] = set()

    def _record_fluid(
        *,
        system_key: str,
        fractions: dict[str, float],
        phase: str | None,
        series_key: str,
        datapoint: DataPointIR,
        series_id: str,
    ) -> None:
        keyed = {
            compound_identities[compound_id]: fraction
            for compound_id, fraction in fractions.items()
            if compound_id in compound_identities
        }
        fluid_key = fluid_identity_key(
            system_key=system_key, fractions=keyed, phase=phase
        )
        if fluid_key not in seen_fluids:
            seen_fluids.add(fluid_key)
            projection.fluid_identities.append(
                {
                    "fluidKey": fluid_key,
                    "systemKey": system_key,
                    "phase": phase,
                    "compositionSignature": composition_signature(keyed),
                }
            )
            for identity, fraction in keyed.items():
                projection.fluid_components.append(
                    {
                        "fluidKey": fluid_key,
                        "compoundIdentityKey": identity,
                        "fraction": bin_fraction(fraction),
                    }
                )
        pair = (series_key, fluid_key)
        if pair not in seen_series_fluids:
            seen_series_fluids.add(pair)
            projection.series_fluids.append(
                {"seriesKey": series_key, "fluidKey": fluid_key}
            )
        projection.datapoint_fluids.append(
            {
                "docId": doc_id,
                "seriesId": series_id,
                "datapointId": datapoint.datapointID,
                "fluidKey": fluid_key,
            }
        )

    methods = {method.methodID: method for method in doc.method}
    for method in doc.method:
        projection.methods.append(
            {
                "docId": doc_id,
                "methodId": method.methodID,
                "type": _enum_value(method.type),
                "name": method.name,
                "description": method.description,
                "software": method.software,
            }
        )

    dimensions_by_state_space: dict[
        str,
        tuple[
            list[tuple[DimensionIR, int]],
            list[tuple[DimensionIR, int]],
        ],
    ] = {}
    # Output dimensions whose unit carries no UCUM code: skipped, not stored.
    unitless_by_state_space: dict[str, frozenset[str]] = {}
    unit_codes: set[str] = {"1"}
    # v3.3 (D8): Derivation is defined once per document and referenced from a
    # Dimension (the whole column is computed), a DataPoint (the point is not
    # primary) or a single DimensionValue. The graph mirrors that: one node,
    # three kinds of DERIVED_BY edge.
    derivation_keys: dict[str, str] = {}
    for derivation in doc.derivation:
        if not derivation.derivationID:
            raise ProjectionError("a document-level derivation needs a derivationID")
        key = f"derivation:{doc_id}:{derivation.derivationID}"
        derivation_keys[derivation.derivationID] = key
        projection.derivations.append(
            {
                "docId": doc_id,
                "derivationId": derivation.derivationID,
                "derivationKey": key,
                "operationType": _enum_value(derivation.operationType),
                "operationName": derivation.operationName,
                "description": derivation.description,
                "sourceDimension": list(derivation.sourceDimension),
                "sourceDatapoint": list(derivation.sourceDatapoint),
                "sourceSeries": list(derivation.sourceSeries),
                "sourceFittedModel": list(derivation.sourceFittedModel),
            }
        )

    for state_space in doc.stateSpace:
        state_space_key = f"{doc_id}|{state_space.stateSpaceID}"
        projection.state_spaces.append(
            {
                "docId": doc_id,
                "stateSpaceId": state_space.stateSpaceID,
                "stateSpaceKey": state_space_key,
                "name": state_space.name,
            }
        )
        inputs = _ordered_dimensions(
            state_space.inputParameter,
            f"state space {state_space.stateSpaceID!r} inputs",
        )
        outputs = _ordered_dimensions(
            state_space.outputProperty,
            f"state space {state_space.stateSpaceID!r} outputs",
        )
        overlap = {item.dimensionID for item, _ in inputs} & {
            item.dimensionID for item, _ in outputs
        }
        if overlap:
            raise ProjectionError(
                f"state space {state_space.stateSpaceID!r} reuses dimension IDs "
                f"between inputs and outputs: {sorted(overlap)}"
            )
        dimensions_by_state_space[state_space.stateSpaceID] = (inputs, outputs)
        unitless: set[str] = set()
        for dimension, index in inputs:
            if dimension.methodID and dimension.methodID not in methods:
                raise ProjectionError(
                    f"dimension {dimension.dimensionID!r} references unknown "
                    f"method {dimension.methodID!r}"
                )
            if not (dimension.unit.ucumCode or "").strip():
                # A state coordinate whose unit we cannot express is not a
                # coordinate: every value on this axis would be a number
                # without a scale, so the document is refused rather than
                # stored half-known.
                raise ProjectionError(
                    f"input dimension {dimension.dimensionID!r} has no UCUM "
                    f"code (unit label {dimension.unit.name!r})"
                )
            row = _dimension_row(doc_id, state_space.stateSpaceID, dimension, index)
            unit_codes.add(row["ucum"])
            projection.input_dimensions.append(row)
            if dimension.derivationID:
                projection.dimension_derivations.append(
                    {
                        "dimensionKey": row["dimensionKey"],
                        "derivationKey": derivation_keys[dimension.derivationID],
                    }
                )
        for dimension, index in outputs:
            if dimension.methodID and dimension.methodID not in methods:
                raise ProjectionError(
                    f"dimension {dimension.dimensionID!r} references unknown "
                    f"method {dimension.methodID!r}"
                )
            if not (dimension.unit.ucumCode or "").strip():
                # FF2 keeps an unmappable unit's raw label rather than dropping
                # the value (ucumCode is optional by decision). The graph holds
                # canonical values only, so this property is skipped — one
                # column, not the whole paper.
                LOGGER.warning(
                    "document %s: property %s skipped, unit %r has no UCUM code",
                    doc_id,
                    dimension.dimensionID,
                    dimension.unit.name,
                )
                projection.skipped.append(
                    {"docId": doc_id, "dimensionId": dimension.dimensionID,
                     "what": "property", "reason": f"unit {dimension.unit.name!r} has no UCUM code"}
                )
                unitless.add(dimension.dimensionID)
                continue
            try:
                ucum_scalar_factor(
                    dimension.unit.ucumCode, canonical_unit(dimension.quantity)
                )
            except UnitConversionError as error:
                # The unit does not belong to the quantity the document claims:
                # a dimensional mismatch means the label is wrong, not the
                # number. ThermoML reaches this through its property names --
                # "Molar conductivity, S*m2/mol" read as electrical
                # conductivity -- which the ingest now refuses at the source,
                # but documents carrying the old label still have to load.
                # Skipping the column keeps the rest of the paper; storing it
                # would put a molar quantity on a per-length axis.
                LOGGER.warning(
                    "document %s: property %s skipped, %s",
                    doc_id,
                    dimension.dimensionID,
                    error,
                )
                projection.skipped.append(
                    {"docId": doc_id, "dimensionId": dimension.dimensionID,
                     "what": "property", "reason": str(error)}
                )
                unitless.add(dimension.dimensionID)
                continue
            row = _dimension_row(doc_id, state_space.stateSpaceID, dimension, index)
            unit_codes.add(row["ucum"])
            projection.output_dimensions.append(row)
            if dimension.derivationID:
                projection.dimension_derivations.append(
                    {
                        "dimensionKey": row["dimensionKey"],
                        "derivationKey": derivation_keys[dimension.derivationID],
                    }
                )
        unitless_by_state_space[state_space.stateSpaceID] = frozenset(unitless)

    for dataset in doc.dataset:
        dataset_key = f"{doc_id}|{dataset.datasetID}"
        state_space_key = f"{doc_id}|{dataset.stateSpaceID}"
        projection.datasets.append(
            {
                "docId": doc_id,
                "datasetId": dataset.datasetID,
                "datasetKey": dataset_key,
                "systemKey": system_keys[dataset.systemID],
                "stateSpaceKey": state_space_key,
                "name": dataset.name,
                "description": dataset.description,
            }
        )
        input_dimensions, output_dimensions = dimensions_by_state_space[
            dataset.stateSpaceID
        ]
        input_map = {
            dimension.dimensionID: dimension for dimension, _ in input_dimensions
        }
        unitless_outputs = unitless_by_state_space.get(
            dataset.stateSpaceID, frozenset()
        )
        system = systems[dataset.systemID]

        for series in dataset.series:
            series_key = f"{doc_id}|{series.seriesID}"
            projection.series.append(
                {
                    "docId": doc_id,
                    "datasetId": dataset.datasetID,
                    "datasetKey": dataset_key,
                    "seriesId": series.seriesID,
                    "seriesKey": series_key,
                    "description": series.description,
                    "replicateGroup": series.replicateGroup,
                    "phase": _enum_value(series.phase),
                    # v3.3 (D11): "p = p_sat at each point's T" — no pressure
                    # number exists, so the series says which quantity is pinned.
                    "stateConstraint": _state_constraints(series, input_map),
                }
            )

            series_method = series.methodOverrideID or dataset.methodID
            if series_method:
                projection.series_methods.append(
                    {
                        "docId": doc_id,
                        "seriesKey": series_key,
                        "methodId": series_method,
                    }
                )

            # A composition that cannot be normalized (under-determined,
            # density-dependent, non-closing) must not abort the whole document:
            # skip the composition axis for this series and keep its T/p/property
            # data. The FF2 ingest drops such compositions per series too.
            series_comp_failed = False
            try:
                composition = _series_composition(series, system, compounds)
            except CompositionNormalizationError as exc:
                LOGGER.warning(
                    "series %s/%s composition not normalized: %s",
                    doc_id,
                    series.seriesID,
                    exc,
                )
                projection.skipped.append(
                    {"docId": doc_id, "seriesId": series.seriesID,
                     "what": "composition", "reason": str(exc)}
                )
                composition = None
                series_comp_failed = True
            comp_condition = next(
                (
                    condition.composition
                    for condition in series.condition
                    if condition.composition is not None
                ),
                None,
            )
            if composition:
                for compound_id, fraction in sorted(composition.fractions.items()):
                    projection.series_composition.append(
                        {
                            "seriesKey": series_key,
                            "compoundIdentityKey": compound_identities[compound_id],
                            "fraction": fraction,
                            # v3.3 (D10/closure): nominal and water-corrected
                            # readings of one sample are different numbers, and
                            # under UNDER_DETERMINED a missing component is
                            # unknown rather than absent.
                            "closure": composition.closure
                            or _enum_value(getattr(comp_condition, "closure", None)),
                            "waterBasis": _enum_value(
                                getattr(comp_condition, "waterBasis", None)
                            ),
                        }
                    )
                if composition.converted:
                    projection.composition_derivations.append(
                        {
                            "docId": doc_id,
                            "seriesKey": series_key,
                            "derivationKey": (
                                f"derivation:{doc_id}:{series.seriesID}:composition"
                            ),
                            "operationName": composition.operation_name,
                            "sourceRepresentation": (composition.source_representation),
                        }
                    )

            fixed_conditions: dict[str, ConditionIR] = {}
            for condition in series.condition:
                if not condition.dimensionID:
                    continue
                try:
                    dimension = input_map[condition.dimensionID]
                except KeyError as exc:
                    raise ProjectionError(
                        f"condition {condition.conditionID!r} in series "
                        f"{series.seriesID!r} references unknown input dimension "
                        f"{condition.dimensionID!r}"
                    ) from exc
                if condition.composition is not None:
                    raise ProjectionError(
                        "a full composition condition cannot bind one dimension"
                    )
                if (
                    condition.quantity
                    and condition.quantity.lower() != dimension.quantity.lower()
                ):
                    raise ProjectionError(
                        f"condition {condition.conditionID!r} quantity does not "
                        f"match dimension {dimension.dimensionID!r}"
                    )
                if condition.dimensionID in fixed_conditions:
                    raise ProjectionError(
                        f"series {series.seriesID!r} repeats fixed dimension "
                        f"{condition.dimensionID!r}"
                    )
                fixed_conditions[condition.dimensionID] = condition

            # Composition given as input dimensions (a composition scan) is a
            # separate channel from a series-level composition condition; they
            # must not co-occur. Composition dimensions are normalized per point
            # (Rule 2) instead of being emitted as raw scalar StateValues.
            comp_input_dims = [
                (dimension, index)
                for dimension, index in input_dimensions
                if dimension.quantity.lower() in _COMPOSITION_QUANTITIES
            ]
            comp_input_ids = frozenset(
                dimension.dimensionID for dimension, _ in comp_input_dims
            )
            # v3.3 (D1): a fixed composition declares its axes too and binds
            # each coordinate through CompositionEntry.dimensionID. Declared and
            # bound is not a scan — the two channels then carry the same
            # information, so only an axis that nothing binds is scanned, and
            # only that case still conflicts with a composition condition.
            bound_comp_ids = comp_input_ids & (
                frozenset(
                    entry.dimensionID
                    for condition in series.condition
                    if condition.composition is not None
                    for entry in condition.composition.entry
                    if entry.dimensionID
                )
                | frozenset(fixed_conditions)
            )
            # Series of one dataset share a state space, so a composition axis
            # that this series neither binds nor values belongs to a sibling
            # series (a pure-water series in a water/urea dataset) — it is not
            # a scan, and it is not this series' coordinate either.
            point_comp_ids = comp_input_ids & frozenset(
                value.dimensionID
                for datapoint in series.datapoint
                for value in datapoint.inputValue
            )
            double_bound = bound_comp_ids & point_comp_ids
            if double_bound:
                raise ProjectionError(
                    f"series {series.seriesID!r} fixes and varies composition "
                    f"dimensions {sorted(double_bound)}"
                )
            scanned_comp_dims = [
                (dimension, index)
                for dimension, index in comp_input_dims
                if dimension.dimensionID in point_comp_ids
            ]
            if scanned_comp_dims and composition is not None:
                raise ProjectionError(
                    f"series {series.seriesID!r} mixes a composition condition "
                    "with scanned composition dimensions"
                )
            composition_is_fixed = not scanned_comp_dims
            comp_derivation_logged = False

            for datapoint in series.datapoint:
                projection.datapoints.append(
                    {
                        "docId": doc_id,
                        "seriesId": series.seriesID,
                        "seriesKey": series_key,
                        "datapointId": datapoint.datapointID,
                        "datapointKey": (
                            f"{doc_id}|{series.seriesID}|{datapoint.datapointID}"
                        ),
                        "phaseGroup": datapoint.phaseGroup,
                        "observedPhase": _enum_value(datapoint.observedPhase),
                        "observedPhaseOf": datapoint.observedPhaseOf,
                    }
                )
                point_ref = {
                    "docId": doc_id,
                    "seriesId": series.seriesID,
                    "datapointId": datapoint.datapointID,
                }
                if datapoint.derivationID:
                    projection.datapoint_derivations.append(
                        {
                            **point_ref,
                            "derivationKey": derivation_keys[datapoint.derivationID],
                        }
                    )
                elif datapoint.derivation is not None:
                    # <= v3.2 carried the derivation inline; give it the same
                    # node shape so a query form does not depend on the version.
                    inline = datapoint.derivation
                    inline_key = (
                        f"derivation:{doc_id}:{series.seriesID}:"
                        f"{datapoint.datapointID}:inline"
                    )
                    projection.derivations.append(
                        {
                            "docId": doc_id,
                            "derivationId": inline.derivationID or inline_key,
                            "derivationKey": inline_key,
                            "operationType": _enum_value(inline.operationType),
                            "operationName": inline.operationName,
                            "description": inline.description,
                            "sourceDimension": list(inline.sourceDimension),
                            "sourceDatapoint": list(inline.sourceDatapoint),
                            "sourceSeries": list(inline.sourceSeries),
                            "sourceFittedModel": list(inline.sourceFittedModel),
                        }
                    )
                    projection.datapoint_derivations.append(
                        {**point_ref, "derivationKey": inline_key}
                    )
                # Rule 1 applied to composition: whether the composition is a
                # fixed series condition or a per-point scan (composition input
                # dimensions), it is expanded to per-DataPoint mole-fraction :AT
                # StateValue edges — one per component — so a single query form
                # reaches T, p and x. Both channels run through the same Rule 2
                # normalization. Absence stays absence: zero fractions were dropped
                # during normalization, so they get no node.
                point_comp_failed = False
                try:
                    point_comp = (
                        _point_composition(
                            scanned_comp_dims,
                            datapoint,
                            fixed_conditions,
                            series,
                            system,
                            compounds,
                        )
                        if scanned_comp_dims
                        else composition
                    )
                except CompositionNormalizationError as exc:
                    LOGGER.warning(
                        "series %s/%s point %s composition not normalized: %s",
                        doc_id,
                        series.seriesID,
                        datapoint.datapointID,
                        exc,
                    )
                    point_comp = None
                    point_comp_failed = True
                    projection.skipped.append(
                        {"docId": doc_id, "seriesId": series.seriesID,
                         "datapointId": datapoint.datapointID,
                         "what": "composition", "reason": str(exc)}
                    )
                if point_comp is not None:
                    _record_fluid(
                        system_key=system_keys[dataset.systemID],
                        fractions=point_comp.fractions,
                        phase=_enum_value(datapoint.observedPhase)
                        or _enum_value(series.phase),
                        series_key=series_key,
                        datapoint=datapoint,
                        series_id=series.seriesID,
                    )
                    for compound_id, fraction in sorted(point_comp.fractions.items()):
                        value_key = (
                            f"state:{doc_id}:{series.seriesID}:"
                            f"{datapoint.datapointID}:composition:{compound_id}"
                        )
                        projection.composition_state_values.append(
                            {
                                "docId": doc_id,
                                "seriesId": series.seriesID,
                                "datapointId": datapoint.datapointID,
                                "valueKey": value_key,
                                "compoundIdentityKey": compound_identities[
                                    compound_id
                                ],
                                "isFixed": composition_is_fixed,
                                "props": {
                                    "docId": doc_id,
                                    "seriesId": series.seriesID,
                                    "datapointId": datapoint.datapointID,
                                    "dimensionId": f"composition:{compound_id}",
                                    "quantity": "mole_fraction",
                                    "sourceQuantity": "mole_fraction",
                                    "value": fraction,
                                    "ucum": "1",
                                    "originalValue": fraction,
                                    "originalUcum": "1",
                                    "appliesTo": compound_id,
                                    "limitType": None,
                                    "reportedDigits": None,
                                },
                            }
                        )
                    # A scanned composition varies per point, so it carries no
                    # series-level HAS_COMPOSITION edge; record one derivation for
                    # the series when normalization was non-trivial.
                    if (
                        scanned_comp_dims
                        and point_comp.converted
                        and not comp_derivation_logged
                    ):
                        projection.composition_derivations.append(
                            {
                                "docId": doc_id,
                                "seriesKey": series_key,
                                "derivationKey": (
                                    f"derivation:{doc_id}:{series.seriesID}"
                                    ":composition"
                                ),
                                "operationName": point_comp.operation_name,
                                "sourceRepresentation": (
                                    point_comp.source_representation
                                ),
                            }
                        )
                        comp_derivation_logged = True
                raw_composition = point_comp_failed or (
                    point_comp is None and series_comp_failed
                )
                specs = _point_value_specs(
                    doc_id,
                    series.seriesID,
                    datapoint,
                    input_dimensions,
                    output_dimensions,
                    fixed_conditions,
                    # A composition that could not become mole fractions (a
                    # molarity without density) keeps its coordinate as a raw
                    # StateValue in its own quantity, rather than vanishing.
                    skip_dimension_ids=(
                        frozenset() if raw_composition else comp_input_ids
                    )
                    | unitless_outputs,
                    # raw fallback: only the axes this point actually values
                    optional_dimension_ids=comp_input_ids if raw_composition else frozenset(),
                )
                for spec in specs:
                    if spec.derivation_id:
                        projection.value_derivations.append(
                            {
                                "valueKey": spec.value_key,
                                "derivationKey": derivation_keys[spec.derivation_id],
                            }
                        )
                    state_context = _state_context_for(
                        spec, specs, compounds, datapoint.datapointID
                    )
                    converted = canonicalize_with_metadata(
                        spec.value,
                        spec.ucum,
                        spec.dimension.quantity,
                        state_context,
                    )
                    unit_codes.add(converted.ucum)
                    props = {
                        "docId": doc_id,
                        "seriesId": series.seriesID,
                        "datapointId": datapoint.datapointID,
                        "dimensionId": spec.dimension.dimensionID,
                        "quantity": converted.quantity,
                        "sourceQuantity": converted.source_quantity,
                        "value": converted.value,
                        "ucum": converted.ucum,
                        "originalValue": converted.original_value,
                        "originalUcum": converted.original_ucum,
                        "appliesTo": spec.dimension.appliesTo,
                        "limitType": _enum_value(spec.limit_type),
                        "reportedDigits": spec.reported_digits,
                        **_uncertainty_props(
                            spec.uncertainty, spec.value, spec.ucum, converted.ucum
                        ),
                    }
                    row = {
                        "docId": doc_id,
                        "seriesId": series.seriesID,
                        "datapointId": datapoint.datapointID,
                        "valueKey": spec.value_key,
                        "props": props,
                    }
                    if spec.kind == "state":
                        projection.state_values.append(
                            {
                                **row,
                                "isFixed": spec.is_fixed,
                                "dimensionIndex": spec.dimension_index,
                            }
                        )
                    else:
                        projection.prop_values.append(row)
                        effective_method = (
                            spec.dimension.methodID
                            or series.methodOverrideID
                            or dataset.methodID
                        )
                        if effective_method:
                            projection.prop_methods.append(
                                {
                                    "docId": doc_id,
                                    "valueKey": spec.value_key,
                                    "methodId": effective_method,
                                }
                            )

                    if converted.is_derived:
                        if not (
                            converted.source_datapoint and converted.source_value_key
                        ):
                            raise ProjectionError(
                                f"derived value {spec.value_key!r} has no source"
                            )
                        derivation = {
                            "docId": doc_id,
                            "seriesId": series.seriesID,
                            "targetValueKey": spec.value_key,
                            "sourceDatapoint": converted.source_datapoint,
                            "sourceValueKey": converted.source_value_key,
                            "derivationKey": (
                                f"derivation:{spec.value_key}:unit_conversion"
                            ),
                            "operationName": "molarity_to_molality",
                        }
                        if spec.kind == "state":
                            projection.state_derivations.append(derivation)
                        else:
                            projection.prop_derivations.append(derivation)

    projection.units = [{"ucumCode": unit} for unit in sorted(unit_codes)]
    return projection


__all__ = [
    "CompositionNormalizationError",
    "GraphProjection",
    "NormalizedComposition",
    "ProjectionError",
    "make_system_key",
    "normalize_composition",
    "project_document",
]
