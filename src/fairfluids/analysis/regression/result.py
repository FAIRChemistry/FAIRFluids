"""Universal, model-agnostic result objects for regression fits.

A :class:`ParameterStack` collects one :class:`FitResult` per fitted group and
serialises back into a ``core.lib`` (v3.3) document as first-class
:class:`~core.lib.FittedModel` objects — one per fit — expressing uncertainties
according to the GUM (Guide to the Expression of Uncertainty in Measurement).

The v3.2 schema models fits natively: ``FittedModel`` carries typed
``parameter`` (with a GUM ``Uncertainty`` each), an ``operationType``, the fitted
``fittedQuantity``, a validity ``domain``, ``qualityMetric`` key/values, and
``appliesTo`` conditions pinning the fitted composition. Fits live on
``DataSet.fittedModel`` (per the schema's Analysis layer).
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional, Sequence

import pandas as pd

from ..bindings import VariableBinding, bindings_for, to_model_variables

if TYPE_CHECKING:
    from .spec import RegressionModelSpec


@dataclass(frozen=True)
class FittedParameter:
    """A single fitted (or derived) quantity with optional uncertainty and unit."""

    name: str
    value: float
    std: Optional[float] = None
    unit: Optional[str] = None


@dataclass(frozen=True)
class GroupKey:
    """Grouping key for a fitted group (``fluid_compounds`` / ``mole_fractions``
    are parallel-indexed)."""

    source_doi: Optional[str]
    fluid_compounds: tuple[str, ...] = ()
    mole_fractions: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if self.fluid_compounds and self.mole_fractions:
            if len(self.fluid_compounds) != len(self.mole_fractions):
                raise ValueError(
                    "fluid_compounds and mole_fractions must have equal length: "
                    f"{len(self.fluid_compounds)} vs. {len(self.mole_fractions)}"
                )

    def mole_fraction(self, *name_substrings: str) -> Optional[float]:
        """Mole fraction of the first compound whose normalised name contains all
        ``name_substrings`` (case-insensitive, whitespace-insensitive)."""
        # strict=False: __post_init__ only enforces equal length when *both* are
        # populated, so "compounds known, fractions unknown" (and vice versa) is a
        # legal GroupKey that must answer None rather than raise.
        for comp, x in zip(self.fluid_compounds, self.mole_fractions, strict=False):
            cn = str(comp).strip().lower().replace(" ", "")
            if all(sub.lower().replace(" ", "") in cn for sub in name_substrings):
                return float(x)
        return None


@dataclass(frozen=True)
class FitResult:
    """Result of fitting one model to one group."""

    model_name: str
    group_key: GroupKey
    parameters: dict[str, FittedParameter]
    n_points: int
    r_squared: Optional[float] = None
    t_min: Optional[float] = None
    t_max: Optional[float] = None
    measurement_ids: tuple[str, ...] = field(default_factory=tuple)
    meta: dict[str, Any] = field(default_factory=dict)
    spec: Optional["RegressionModelSpec"] = None
    # Full covariance of the fitted parameters (rows/cols in ``covariance_params``
    # order) — enables correlation-aware uncertainty bands. ``None`` if unavailable.
    covariance: Optional[tuple[tuple[float, ...], ...]] = None
    covariance_params: tuple[str, ...] = ()
    # The equation's symbols and the axes they were fitted on (v3.3 D12).
    # Empty when the fit did not come through the resolver, in which case the
    # writer emits what the model itself knows and no axis binding.
    variable_bindings: tuple["VariableBinding", ...] = field(default_factory=tuple)
    # The series this fit belongs to; a pooled fit lists all of them.
    source_series: tuple[str, ...] = field(default_factory=tuple)

    def value(self, name: str) -> Optional[float]:
        param = self.parameters.get(name)
        return None if param is None else param.value

    def std(self, name: str) -> Optional[float]:
        param = self.parameters.get(name)
        return None if param is None else param.std


@dataclass
class ParameterStack:
    """A collection of :class:`FitResult` objects across groups and/or models."""

    results: list[FitResult] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.results)

    def __iter__(self):
        return iter(self.results)

    def model_names(self) -> list[str]:
        return sorted({r.model_name for r in self.results})

    def filter(
        self,
        *,
        model_name: Optional[str] = None,
        source_doi: Optional[str] = None,
    ) -> "ParameterStack":
        kept = [
            r
            for r in self.results
            if (model_name is None or r.model_name == model_name)
            and (source_doi is None or r.group_key.source_doi == source_doi)
        ]
        return ParameterStack(results=kept)

    def to_dataframe(self) -> pd.DataFrame:
        """Flatten the stack to one row per :class:`FitResult`.

        Each parameter ``p`` contributes a ``p`` (value) and ``p_std`` column.
        """
        rows: list[dict[str, Any]] = []
        for res in self.results:
            row: dict[str, Any] = {
                "model_name": res.model_name,
                "source_doi": res.group_key.source_doi,
                "fluid_compounds": res.group_key.fluid_compounds,
                "mole_fractions": res.group_key.mole_fractions,
                "n_points": res.n_points,
                "R_squared": res.r_squared,
                "T_min": res.t_min,
                "T_max": res.t_max,
            }
            for name, param in res.parameters.items():
                row[name] = param.value
                row[f"{name}_std"] = param.std
            row.update(res.meta)
            rows.append(row)
        return pd.DataFrame(rows)

    # -- schema writeback (v3.3) ------------------------------------------

    def to_fitted_models(
        self,
        *,
        coverage_probability: Optional[float] = None,
    ) -> list[Any]:
        """Map every :class:`FitResult` onto a ``core.lib.FittedModel``.

        Each fitted parameter becomes a :class:`~core.lib.FittedParameter` with a
        GUM :class:`~core.lib.Uncertainty`. When ``coverage_probability`` is
        given (e.g. ``0.95``) an expanded uncertainty is reported using a
        Student-t coverage factor over the residual degrees of freedom.
        """
        return [
            _result_to_fitted_model(res, coverage_probability=coverage_probability)
            for res in self.results
        ]

    def to_document(
        self,
        document: Any,
        *,
        dataset_index: int = 0,
        coverage_probability: Optional[float] = None,
    ) -> Any:
        """Append the fits to ``document.dataset[dataset_index].fittedModel``.

        The fitted group's composition is stored on each ``FittedModel`` via
        ``appliesTo``, so all fits of a stack can safely live on one dataset. The
        (mutated) ``document`` is returned for chaining.
        """
        if not document.dataset:
            raise ValueError("Cannot write fitted models back: the document has no datasets.")
        if not -len(document.dataset) <= dataset_index < len(document.dataset):
            raise IndexError(
                f"dataset_index {dataset_index} out of range for document with "
                f"{len(document.dataset)} dataset(s)."
            )
        from fairfluids.core.identity import assign_ids

        models = self.to_fitted_models(coverage_probability=coverage_probability)
        document.dataset[dataset_index].fittedModel.extend(models)
        assign_model_ids(document)
        assign_ids(document)  # the fits arrived with random @ids; address them
        return document

    def to_datasets(
        self,
        documents: Any,
        *,
        coverage_probability: Optional[float] = None,
        strict: bool = False,
        replace: bool = False,
    ) -> "WritebackReport":
        """Append each fit to the **dataset it was fitted from**, across documents.

        Unlike :meth:`to_document` (which puts every fit on one dataset), this
        routes each :class:`~core.lib.FittedModel` to its origin dataset using
        ``FittedModel.sourceDatapoint`` provenance. ``datapointID`` values are
        only unique *within* a document, so a fit's ``source_doi`` selects the
        document first, then the datapoint selects the dataset.

        Args:
            documents: one ``FAIRFluidsDocument`` or an iterable of them (the same
                documents the fits were resolved from).
            coverage_probability: optional GUM expansion (e.g. ``0.95``).
            strict: raise if any fit cannot be routed; otherwise collect the
                orphans in the returned report.
            replace: make the writeback idempotent. Before the first fit lands on
                a dataset, drop that dataset's existing fitted models **of the
                same model name(s)** as this stack, so re-running a pipeline
                supersedes its previous fits while leaving other models (e.g. a
                Bayesian fit) untouched. Default ``False`` appends.

        Returns:
            A :class:`WritebackReport` with the per-dataset counts and any
            unrouted results.
        """
        models = self.to_fitted_models(coverage_probability=coverage_probability)
        pairs = [(m, r.group_key.source_doi) for r, m in zip(self.results, models, strict=True)]
        replace_names = {r.model_name for r in self.results} if replace else None
        report = distribute_fitted_models(pairs, documents, replace_names=replace_names)
        if report.unrouted:
            message = (
                f"to_datasets: {len(report.unrouted)} of {len(models)} fit(s) could not "
                "be routed to a dataset (no matching sourceDatapoint) and were not written."
            )
            if strict:
                raise ValueError(message + " Pass strict=False to skip them.")
            warnings.warn(message + " See WritebackReport.unrouted.", stacklevel=2)
        return report


@dataclass
class WritebackReport:
    """Outcome of :meth:`ParameterStack.to_datasets`."""

    # (source_doi, datasetID) -> number of FittedModels appended
    placed: dict[tuple[Optional[str], Optional[str]], int] = field(default_factory=dict)
    unrouted: list[Any] = field(default_factory=list)

    @property
    def n_written(self) -> int:
        return sum(self.placed.values())

    def __repr__(self) -> str:
        return (
            f"WritebackReport(n_written={self.n_written}, "
            f"datasets={len(self.placed)}, unrouted={len(self.unrouted)})"
        )


def clear_fitted_models(documents: Any, *, model_name: Optional[str] = None) -> int:
    """Remove fitted models from every dataset across one or more documents.

    Useful before a fresh writeback, or to shrink a document for storage. With
    ``model_name`` only that model's fits are dropped (e.g. clear stale ``"vft"``
    fits but keep a Bayesian one). Returns the number of fitted models removed.
    """
    removed = 0
    for document in _as_document_list(documents):
        for dataset in document.dataset or []:
            existing = dataset.fittedModel or []
            if model_name is None:
                removed += len(existing)
                dataset.fittedModel = []
            else:
                kept = [fm for fm in existing if fm.name != model_name]
                removed += len(existing) - len(kept)
                dataset.fittedModel = kept
    return removed


def _as_document_list(documents: Any) -> list[Any]:
    """Accept a single ``FAIRFluidsDocument`` or an iterable of them."""
    if hasattr(documents, "dataset"):
        return [documents]
    return list(documents)


def _document_keys(document: Any) -> set[str]:
    """Identifiers a fit's ``source_doi`` may match a document by."""
    keys: set[str] = set()
    citation = getattr(document, "citation", None)
    if citation is not None and getattr(citation, "doi", None):
        keys.add(citation.doi)
    if getattr(document, "documentID", None):
        keys.add(document.documentID)
    return keys


def _dataset_by_datapoint(document: Any) -> dict[str, Any]:
    """Map every ``datapointID`` in *document* to its owning ``DataSet``."""
    index: dict[str, Any] = {}
    for dataset in document.dataset or []:
        for series in dataset.series or []:
            for datapoint in series.datapoint or []:
                if datapoint.datapointID is not None:
                    index[datapoint.datapointID] = dataset
    return index


def _route_by_datapoint(datapoints: Any, source_doi: Any, indices: list) -> Optional[Any]:
    """Find the dataset owning a fit, preferring its ``source_doi`` document."""
    if not datapoints:
        return None
    # Prefer the document whose keys include this fit's source_doi; fall back to
    # any document (datapoint IDs are unique within one document).
    ordered = sorted(indices, key=lambda ix: 0 if source_doi in ix[0] else 1)
    for _keys, dp_index in ordered:
        for dp in datapoints:
            if dp in dp_index:
                return dp_index[dp]
    return None


def _slug(text: Any, fallback: str = "fit") -> str:
    """Lowercase, Identifier-safe slug (``^[a-z][a-z0-9_-]*$``)."""
    slug = re.sub(r"[^a-z0-9_-]+", "_", str(text or "").lower()).strip("_")
    return slug if slug and slug[0].isalpha() else f"{fallback}_{slug}" if slug else fallback


def assign_model_ids(document: Any) -> int:
    """Make every ``FittedModel.modelID`` in *document* document-unique.

    ``modelID`` is what ``Derivation.sourceFittedModel`` resolves against, so
    duplicates make a fit unreferenceable. Each fit is built with its model name
    as a provisional id (uniqueness needs document context, which the fitting
    stack does not have), so a stack of n fits of the same model arrives with n
    identical ids. The first keeps it; later ones get a ``_2``, ``_3``, … suffix.

    Returns the number of ids changed.
    """
    models = [fm for ds in (document.dataset or []) for fm in (ds.fittedModel or [])]
    taken: set[str] = set()
    renamed = 0
    for fm in models:
        stem = _slug(fm.modelID or fm.name, fallback="fit")
        candidate = stem
        n = 1
        while candidate in taken:
            n += 1
            candidate = f"{stem}_{n}"
        if candidate != fm.modelID:
            fm.modelID = candidate
            renamed += 1
        taken.add(candidate)
    return renamed


def distribute_fitted_models(
    pairs: Any,
    documents: Any,
    *,
    replace_names: Optional[set] = None,
) -> "WritebackReport":
    """Route ``(fitted_model, source_doi)`` pairs into their origin datasets.

    Shared by the frequentist (:meth:`ParameterStack.to_datasets`) and Bayesian
    writeback paths. Each model is placed on the dataset whose series contain its
    ``sourceDatapoint``s (``source_doi`` disambiguates across documents). When
    ``replace_names`` is given, a dataset's existing fitted models of those names
    are dropped before the first new one lands (idempotent per model).
    """
    from fairfluids.core.identity import assign_ids

    docs = _as_document_list(documents)
    if not docs:
        raise ValueError("distribute_fitted_models: no documents given.")
    indices = [(_document_keys(d), _dataset_by_datapoint(d)) for d in docs]

    placed: dict[tuple[Optional[str], Optional[str]], int] = {}
    unrouted: list[Any] = []
    cleared: set[int] = set()
    for model, source_doi in pairs:
        dataset = _route_by_datapoint(
            getattr(model, "sourceDatapoint", None), source_doi, indices
        )
        if dataset is None:
            unrouted.append(model)
            continue
        if replace_names and id(dataset) not in cleared:
            dataset.fittedModel = [
                fm for fm in dataset.fittedModel if fm.name not in replace_names
            ]
            cleared.add(id(dataset))
        dataset.fittedModel.append(model)
        key = (source_doi, getattr(dataset, "datasetID", None))
        placed[key] = placed.get(key, 0) + 1
    for doc in docs:
        assign_model_ids(doc)
        assign_ids(doc)  # the fits arrived with random @ids; address them
    return WritebackReport(placed=placed, unrouted=unrouted)


# ---------------------------------------------------------------------------
# FitResult -> core.lib.FittedModel
# ---------------------------------------------------------------------------


def _quantity_kind(observation: Optional[str]):
    from fairfluids.core.lib import QuantityKind

    if not observation:
        return None
    try:
        return QuantityKind(observation)
    except ValueError:
        return None


def _result_to_fitted_model(
    result: "FitResult",
    *,
    coverage_probability: Optional[float] = None,
) -> Any:
    """Convert a single :class:`FitResult` into a v3.3 ``FittedModel``."""
    from fairfluids.core.lib import (
        Condition,
        Domain,
        EvaluationType,
        FittedModel,
        KeyValue,
        OperationType,
        QuantityKind,
        Uncertainty,
        UncertaintyType,
        UnitDefinition,
    )
    from fairfluids.core.lib import (
        FittedParameter as LibFittedParameter,
    )

    spec = result.spec
    if spec is None:
        from .spec import get_spec

        try:
            spec = get_spec(result.model_name)
        except Exception:
            spec = None

    kind = spec.kind if spec is not None else None
    n_fitted = spec.n_fitted if spec is not None else 0
    observation = spec.observation if spec is not None else None

    # ``modelEquation`` is the equation, not prose about it: with variable[]
    # binding its symbols and parameter[] holding their values, a reader
    # evaluates the fit from the document alone (D12). The spec's prose moves
    # to ``description``, where it was always meant to sit.
    equation, equation_prose = _model_equation(result.model_name, spec)

    operation_type = (
        OperationType.NONLINEAR_REGRESSION
        if kind == "nonlinear"
        else OperationType.LEAST_SQUARES_FIT
    )

    dof: Optional[float] = None
    if result.n_points and n_fitted and result.n_points > n_fitted:
        dof = float(result.n_points - n_fitted)
    coverage_factor = _student_t_coverage_factor(coverage_probability, dof)

    # Order parameters so the covariance basis comes first (the FittedModel's
    # ``covariance`` is a row-major k×k matrix over the first k parameters).
    cov_names = [n for n in result.covariance_params if n in result.parameters]
    ordered_names = cov_names + [n for n in result.parameters if n not in cov_names]

    parameters: list[Any] = []
    for name in ordered_names:
        param = result.parameters[name]
        unit = UnitDefinition(name=param.unit) if param.unit else None
        uncertainty = None
        distribution = "normal"
        if param.std is not None:
            if coverage_factor is not None:
                distribution = "student_t"
                uncertainty = Uncertainty(
                    value=coverage_factor * param.std,
                    type=UncertaintyType.EXPANDED_UNCERTAINTY,
                    coverageFactor=coverage_factor,
                    coverageProbability=coverage_probability,
                    evaluationType=EvaluationType.TYPE_A,
                    degreesOfFreedom=dof,
                    source="regression covariance",
                )
            else:
                uncertainty = Uncertainty(
                    value=param.std,
                    type=UncertaintyType.STANDARD_UNCERTAINTY,
                    evaluationType=EvaluationType.TYPE_A,
                    degreesOfFreedom=dof,
                    source="regression covariance",
                )
        parameters.append(
            LibFittedParameter(
                name=name,
                value=param.value,
                unit=unit,
                uncertainty=uncertainty,
                distribution=distribution,
            )
        )

    # Pin the fitted composition via appliesTo conditions (one per compound).
    applies_to = [
        Condition(
            conditionID=f"x_{compound}",
            quantity=QuantityKind.MOLE_FRACTION,
            appliesTo=compound,
            value=float(fraction),
            unit=UnitDefinition(ucumCode="1", name="dimensionless"),
        )
        # strict=False for the same reason as GroupKey.mole_fraction: one side may
        # legally be empty, which then pins no composition at all.
        for compound, fraction in zip(
            result.group_key.fluid_compounds, result.group_key.mole_fractions, strict=False
        )
        if fraction is not None
    ]

    quality: list[Any] = []
    if result.r_squared is not None:
        quality.append(
            KeyValue(name="r_squared", value=str(result.r_squared), numericValue=result.r_squared)
        )

    domain = None
    if result.t_min is not None or result.t_max is not None:
        domain = Domain(min=result.t_min, max=result.t_max)

    description = f"fairfluids.analysis.regression; {kind or 'unknown'} fit"
    if result.group_key.source_doi:
        description += f"; source_doi={result.group_key.source_doi}"
    if equation_prose:
        description += f"; {equation_prose}"

    # Flatten the covariance (row-major) over ``cov_names`` — the leading k
    # entries of ``parameter`` — so a reader can rebuild the k×k matrix.
    covariance: list[float] = []
    if result.covariance is not None and cov_names:
        pos = {n: i for i, n in enumerate(result.covariance_params)}
        for a in cov_names:
            for b in cov_names:
                covariance.append(float(result.covariance[pos[a]][pos[b]]))

    # D12: bind the equation's symbols, so the fit evaluates from the document
    # alone. A fit that did not come through the resolver has no axes to bind
    # to; fall back to what the model declares about its own symbols.
    bindings = result.variable_bindings
    if not bindings and spec is not None:
        bindings = _bindings_from_spec(result, spec)
    variables = to_model_variables(bindings) if bindings else []

    return FittedModel(
        # Provisional: document-unique ids are settled by assign_model_ids once
        # the fit has been routed to a document.
        modelID=_slug(result.model_name, fallback="fit"),
        name=result.model_name,
        modelEquation=equation,
        fittedQuantity=_quantity_kind(observation),
        variable=variables,
        operationType=operation_type,
        parameter=parameters,
        covariance=covariance,
        appliesTo=applies_to,
        domain=domain,
        qualityMetric=quality,
        nPoints=result.n_points,
        sourceDatapoint=list(result.measurement_ids),
        sourceSeries=list(result.source_series),
        software="fairfluids.analysis",
        description=description,
    )


def _model_equation(model_name: str, spec: Any) -> tuple[Optional[str], Optional[str]]:
    """``(equation, prose)`` for a fitted model.

    The equation is the symbolic model's own expression, written as
    ``<observation> = <expr>`` so it parses; the prose is the spec's
    description, which explains what the parameters mean. When no symbolic
    model is registered the prose has to serve as the equation, which is what
    every fit written before v3.3 did.
    """
    prose = (spec.description or None) if spec is not None else None
    try:
        from ..models.registry import get_model

        model = get_model(model_name)
    except Exception:
        return prose, None
    return f"{model.observation_symbol} = {model.expr}", prose


def _bindings_from_spec(result: "FitResult", spec: Any) -> tuple[VariableBinding, ...]:
    """Symbol bindings for a fit that never saw a resolved axis.

    The regression models are single-feature in temperature, which the spec
    states as ``observation``/``property`` but not as symbols. Reading them off
    the symbolic model keeps the one declaration (``metadata.feature_aliases``,
    ``metadata.observation_symbol``) as the source for both paths.
    """
    try:
        from ..models.registry import get_model

        model = get_model(result.model_name)
    except Exception:
        return ()
    return bindings_for(model, feature_columns={}, axes={})


def _student_t_coverage_factor(
    coverage_probability: Optional[float],
    dof: Optional[float],
) -> Optional[float]:
    """Student-t coverage factor ``k`` for a two-sided coverage interval."""
    if coverage_probability is None or dof is None or dof <= 0:
        return None
    try:
        from scipy.stats import t as _student_t
    except Exception:
        return None
    return float(_student_t.ppf(0.5 * (1.0 + coverage_probability), dof))


def stack_from_results(results: Sequence[FitResult]) -> ParameterStack:
    """Build a :class:`ParameterStack` from any sequence of :class:`FitResult`."""
    return ParameterStack(results=list(results))


__all__ = [
    "FittedParameter",
    "GroupKey",
    "FitResult",
    "ParameterStack",
    "WritebackReport",
    "clear_fitted_models",
    "distribute_fitted_models",
    "stack_from_results",
]
