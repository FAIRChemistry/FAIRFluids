"""Dual FAIRFluids input path and version-tolerant internal representation."""

from __future__ import annotations

import importlib
import json
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)


class InputAdapterError(ValueError):
    """Raised when an input cannot be represented without guessing."""


class _IRModel(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class UnitIR(_IRModel):
    # The FAIRFluids spec keeps `ucumCode` optional on purpose: the ThermoML
    # ingest preserves an unmappable unit's raw label instead of dropping the
    # value. The graph stores canonical values only, so such a *property* is
    # skipped at projection time (and a state axis without a code is refused) —
    # rejecting the whole document over one exotic unit costs far more.
    ucumCode: str | None = None
    name: str | None = None


class CompoundIR(_IRModel):
    compoundID: str
    standardInChIKey: str | None = None
    standardInChI: str | None = None
    smiles: str | None = None
    iupacName: str | None = None
    commonName: str | None = None
    pubChemID: int | None = None
    casNumber: str | None = None
    molecularFormula: str | None = None
    molecularWeight: float | None = None
    charge: int | None = None
    tag: list[str] = Field(default_factory=list)


class ComponentIR(_IRModel):
    compoundID: str
    role: str | None = None


class SystemIR(_IRModel):
    systemID: str
    name: str | None = None
    description: str | None = None
    component: list[ComponentIR] = Field(default_factory=list)


class DimensionIR(_IRModel):
    dimensionID: str
    axisIndex: int | None = None
    quantity: str
    unit: UnitIR
    appliesTo: str | None = None
    phase: str | None = None
    phaseOf: str | None = None
    referenceState: dict[str, Any] | None = None
    methodID: str | None = None
    # v3.3: the formula unit a molar quantity counts as one mole (D9), the
    # declared error budget (D7), and a derivation covering the whole column (D8).
    molarBasis: dict[str, Any] | None = None
    uncertaintyComponent: list[dict[str, Any]] = Field(default_factory=list)
    derivationID: str | None = None


class StateSpaceIR(_IRModel):
    stateSpaceID: str
    name: str | None = None
    inputParameter: list[DimensionIR] = Field(default_factory=list)
    outputProperty: list[DimensionIR] = Field(default_factory=list)

    @model_validator(mode="after")
    def _refuse_pre_v34_axis_names(self) -> "StateSpaceIR":
        # extra="allow" would keep a pre-v3.4 document's axes under their old
        # names and project a state space without any: refuse it instead.
        old = {"inputDimension", "outputDimension"} & set(self.model_extra or {})
        if old:
            raise ValueError(
                f"state space {self.stateSpaceID!r} uses {sorted(old)}, renamed "
                "inputParameter/outputProperty in schema v3.4; re-ingest the source"
            )
        return self


class MethodIR(_IRModel):
    methodID: str
    type: str | None = None
    name: str | None = None
    description: str | None = None
    software: str | None = None


class CompositionEntryIR(_IRModel):
    compoundID: str
    value: float
    dimensionID: str | None = None  # v3.3 (D1): the axis this coordinate binds
    sourceBasis: str | None = None
    sourceValue: float | None = None
    sourceUnit: UnitIR | None = None
    basis: str | None = None
    scope: str | None = None


class CompositionIR(_IRModel):
    compositionID: str | None = None
    type: str = "mole_fraction"
    entry: list[CompositionEntryIR] = Field(default_factory=list)
    impliedComponent: str | None = None
    basis: str | None = None
    solventComponents: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("solventComponents", "solventComponent"),
    )
    ratio: dict[str, float] | list[float] | str | None = None
    ratioComponents: list[str] = Field(default_factory=list)
    closure: str | None = None
    waterBasis: str | None = None   # v3.3 (D10): NOMINAL | WATER_INCLUDED
    phase: str | None = None        # v3.3 (D11): which phase it describes


class ConditionIR(_IRModel):
    conditionID: str | None = None
    dimensionID: str | None = None
    quantity: str | None = None
    value: float | None = None
    unit: UnitIR | None = None
    appliesTo: str | None = None
    composition: CompositionIR | None = None
    impliedComponent: str | None = None
    basis: str | None = None
    # v3.3 (D11): a third form — the quantity is pinned by a state constraint
    # (p = p_sat at each point's T) instead of by a number.
    constraint: str | None = None
    phase: str | None = None
    uncertainty: dict[str, Any] | None = None  # of a fixed scalar value

    @model_validator(mode="after")
    def _validate_shape(self) -> "ConditionIR":
        forms = [
            name
            for name, present in (
                ("value", self.value is not None),
                ("composition", self.composition is not None),
                ("constraint", self.constraint is not None),
            )
            if present
        ]
        if len(forms) > 1:
            raise ValueError(
                f"condition gives several forms at once ({', '.join(forms)}); "
                "exactly one of value | composition | constraint"
            )
        if not forms:
            raise ValueError(
                "condition requires one of value | composition | constraint"
            )
        if self.composition is None and self.quantity is None and not self.dimensionID:
            raise ValueError("a scalar condition requires quantity or dimensionID")
        return self


class DimensionValueIR(_IRModel):
    dimensionID: str
    value: float
    limitType: str | None = None
    reportedDigits: int | None = None
    derivationID: str | None = None  # v3.3 (D8): this one value is derived
    uncertainty: dict[str, Any] | None = None  # projected onto the value node


class DerivationIR(_IRModel):
    derivationID: str | None = None
    operationType: str | None = None
    operationName: str | None = None
    description: str | None = None
    sourceDatapoint: list[str] = Field(default_factory=list)
    sourceSeries: list[str] = Field(default_factory=list)
    sourceFittedModel: list[str] = Field(default_factory=list)
    # v3.3 (D8): "consumed the values of these axes of the same DataPoint" —
    # row-wise rho -> V^E without per-row datapoint references.
    sourceDimension: list[str] = Field(default_factory=list)


class DataPointIR(_IRModel):
    datapointID: str
    inputValue: list[DimensionValueIR] = Field(default_factory=list)
    outputValue: list[DimensionValueIR] = Field(default_factory=list)
    phaseGroup: str | None = None
    observedPhase: str | None = None
    observedPhaseOf: str | None = None
    derivation: DerivationIR | None = None  # <= v3.2: inline, hoisted in v3.3
    derivationID: str | None = None         # v3.3 (D8): document-level reference


class SeriesIR(_IRModel):
    seriesID: str
    description: str | None = None
    condition: list[ConditionIR] = Field(default_factory=list)
    methodOverrideID: str | None = None
    impliedComponent: str | None = None
    replicateGroup: str | None = None
    phase: str | None = None
    datapoint: list[DataPointIR] = Field(default_factory=list)


class DataSetIR(_IRModel):
    datasetID: str
    name: str | None = None
    description: str | None = None
    systemID: str
    stateSpaceID: str
    methodID: str | None = None
    series: list[SeriesIR] = Field(default_factory=list)


class CitationIR(_IRModel):
    doi: str | None = None
    title: str | None = None
    publicationYear: int | str | None = None
    pubName: str | None = None


class CurationIR(_IRModel):
    reviewStatus: str | None = None
    extractionMethod: str | None = None
    tool: str | None = None


def _unique(items: list[Any], attribute: str, scope: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for item in items:
        key = getattr(item, attribute)
        if key in result:
            raise ValueError(f"duplicate {attribute} {key!r} in {scope}")
        result[key] = item
    return result


class DocumentIR(_IRModel):
    """Common internal representation for FAIRFluids 3.1 and 3.2."""

    documentID: str
    version: str | None = None
    citation: CitationIR | None = None
    curation: CurationIR | None = None
    compound: list[CompoundIR] = Field(default_factory=list)
    system: list[SystemIR] = Field(default_factory=list)
    stateSpace: list[StateSpaceIR] = Field(default_factory=list)
    method: list[MethodIR] = Field(default_factory=list)
    derivation: list[DerivationIR] = Field(default_factory=list)
    dataset: list[DataSetIR] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_references(self) -> "DocumentIR":
        compounds = _unique(self.compound, "compoundID", "document")
        systems = _unique(self.system, "systemID", "document")
        state_spaces = _unique(self.stateSpace, "stateSpaceID", "document")
        methods = _unique(self.method, "methodID", "document")
        derivations = _unique(
            [item for item in self.derivation if item.derivationID],
            "derivationID",
            "document",
        )
        _unique(self.dataset, "datasetID", "document")

        def _check_derivation(reference: str | None, scope: str) -> None:
            # A dangling reference would silently drop the provenance of a
            # derived value, which is the one thing the graph must not lose.
            if reference and reference not in derivations:
                raise ValueError(
                    f"{scope} references unknown derivation {reference!r}"
                )

        for system in self.system:
            components = _unique(
                system.component, "compoundID", f"system {system.systemID!r}"
            )
            unknown = set(components) - set(compounds)
            if unknown:
                raise ValueError(
                    f"system {system.systemID!r} references unknown compounds: "
                    f"{sorted(unknown)}"
                )

        all_series: dict[str, SeriesIR] = {}
        for state_space in self.stateSpace:
            for dimension in (
                state_space.inputParameter + state_space.outputProperty
            ):
                _check_derivation(
                    dimension.derivationID,
                    f"dimension {dimension.dimensionID!r}",
                )
            _unique(
                state_space.inputParameter,
                "dimensionID",
                f"state space {state_space.stateSpaceID!r} inputs",
            )
            _unique(
                state_space.outputProperty,
                "dimensionID",
                f"state space {state_space.stateSpaceID!r} outputs",
            )

        for dataset in self.dataset:
            if dataset.systemID not in systems:
                raise ValueError(
                    f"dataset {dataset.datasetID!r} references unknown system "
                    f"{dataset.systemID!r}"
                )
            if dataset.stateSpaceID not in state_spaces:
                raise ValueError(
                    f"dataset {dataset.datasetID!r} references unknown state space "
                    f"{dataset.stateSpaceID!r}"
                )
            if dataset.methodID and dataset.methodID not in methods:
                raise ValueError(
                    f"dataset {dataset.datasetID!r} references unknown method "
                    f"{dataset.methodID!r}"
                )
            for series in dataset.series:
                if series.seriesID in all_series:
                    raise ValueError(
                        f"duplicate seriesID {series.seriesID!r} in document"
                    )
                all_series[series.seriesID] = series
                if series.methodOverrideID and series.methodOverrideID not in methods:
                    raise ValueError(
                        f"series {series.seriesID!r} references unknown method "
                        f"{series.methodOverrideID!r}"
                    )
                _unique(
                    series.datapoint,
                    "datapointID",
                    f"series {series.seriesID!r}",
                )
                for datapoint in series.datapoint:
                    scope = f"datapoint {datapoint.datapointID!r}"
                    _check_derivation(datapoint.derivationID, scope)
                    for value in datapoint.inputValue + datapoint.outputValue:
                        _check_derivation(
                            value.derivationID,
                            f"{scope} value {value.dimensionID!r}",
                        )
        return self


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _plain(value.model_dump(mode="json", by_alias=True, exclude_none=True))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {
            str(key): _plain(item)
            for key, item in value.items()
            if not str(key).startswith("@")
            and str(key) not in {"ld_id", "ld_type", "ld_context"}
        }
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def generated_document_types() -> tuple[type[BaseModel], ...]:
    """Return importable FAIRFluids ``lib.py`` document classes, if installed."""

    classes: list[type[BaseModel]] = []
    for module_name in ("core.lib", "lib", "fairfluids.core.lib"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        candidate = getattr(module, "FAIRFluidsDocument", None)
        if isinstance(candidate, type) and issubclass(candidate, BaseModel):
            classes.append(candidate)
    return tuple(dict.fromkeys(classes))


def adapt_pydantic(document: BaseModel) -> DocumentIR:
    """Adapt a generated FAIRFluids Pydantic object to :class:`DocumentIR`."""

    if not isinstance(document, BaseModel):
        raise TypeError(f"expected a Pydantic model, got {type(document)!r}")
    return DocumentIR.model_validate(_plain(document))


def _parse_text(text: str, suffix: str) -> Mapping[str, Any]:
    try:
        if suffix == ".json":
            value = json.loads(text)
        elif suffix in {".yaml", ".yml"}:
            value = yaml.safe_load(text)
        else:
            raise InputAdapterError(
                f"unsupported input extension {suffix!r}; use .json, .yaml, or .yml"
            )
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise InputAdapterError(f"cannot parse FAIRFluids input: {exc}") from exc
    if not isinstance(value, Mapping):
        raise InputAdapterError("FAIRFluids input must contain a top-level object")
    return value


def load_document(
    source: str | Path | Mapping[str, Any] | BaseModel,
) -> DocumentIR:
    """Load a raw JSON/YAML document, mapping, or generated Pydantic object."""

    if isinstance(source, BaseModel):
        return adapt_pydantic(source)
    if isinstance(source, Mapping):
        return DocumentIR.model_validate(_plain(source))

    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"FAIRFluids document not found: {path}")
    data = _parse_text(path.read_text(encoding="utf-8"), path.suffix.lower())
    try:
        return DocumentIR.model_validate(_plain(data))
    except ValidationError as exc:
        raise InputAdapterError(f"invalid FAIRFluids document {path}: {exc}") from exc


__all__ = [
    "CitationIR",
    "CompoundIR",
    "CompositionIR",
    "ConditionIR",
    "CurationIR",
    "DataPointIR",
    "DataSetIR",
    "DimensionIR",
    "DimensionValueIR",
    "DocumentIR",
    "InputAdapterError",
    "MethodIR",
    "SeriesIR",
    "StateSpaceIR",
    "SystemIR",
    "UnitIR",
    "adapt_pydantic",
    "generated_document_types",
    "load_document",
]
