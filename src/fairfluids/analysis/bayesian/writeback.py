"""Write Bayesian fit results back into a v3.2 ``FAIRFluidsDocument``.

Mirrors :meth:`analysis.regression.result.ParameterStack.to_document`, but the
uncertainty comes from the posterior rather than a frequentist covariance: every
parameter carries a posterior point estimate (mean or median), its posterior
standard deviation, and an equal-tailed credible interval at the requested
coverage probability, expressed as a GUM :class:`~core.lib.Uncertainty` of type
``CREDIBLE_INTERVAL``.

Each ``(model, group)`` fit becomes one :class:`~core.lib.FittedModel` with
``operationType = BAYESIAN_INFERENCE``, the fitted composition pinned via
``appliesTo`` conditions, and diagnostics (divergences, max R-hat) in
``qualityMetric``. Fits are appended to ``DataSet.fittedModel``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, Optional

import numpy as np

if TYPE_CHECKING:
    from .inference import BayesianFit, GroupFit

PointEstimate = Literal["mean", "median"]


def _model_equation(model: Any) -> Optional[str]:
    """First non-empty line of the model class docstring, used as ``modelEquation``."""
    doc = type(model).__doc__
    if not doc:
        return None
    for line in doc.splitlines():
        if line.strip():
            return line.strip()
    return None


def _temperature_bounds(group: Any) -> tuple[Optional[float], Optional[float]]:
    arr = (group.features or {}).get("temperature")
    if arr is None:
        return None, None
    values = np.asarray(arr, dtype=float)
    if values.size == 0:
        return None, None
    return float(np.min(values)), float(np.max(values))


def _composition_conditions(group: Any) -> list[Any]:
    """Build mole-fraction ``Condition`` entries pinning the group's composition."""
    from fairfluids.core.lib import Condition, QuantityKind, UnitDefinition

    metadata = group.metadata or {}
    compounds = metadata.get("fluid_compounds")
    fractions = metadata.get("mole_fractions")
    if not isinstance(compounds, (list, tuple, np.ndarray)) or not isinstance(
        fractions, (list, tuple, np.ndarray)
    ):
        return []

    conditions: list[Any] = []
    # strict=False: metadata is a free-form dict — in the from_documents path these
    # two keys can come straight from user DataFrame columns, so their lengths are
    # not guaranteed to agree. Pin what pairs up, skip the rest, like the float()
    # guard below; a writeback helper should not abort a document over it.
    for compound, fraction in zip(compounds, fractions, strict=False):
        try:
            value = float(fraction)
        except (TypeError, ValueError):
            continue
        conditions.append(
            Condition(
                conditionID=f"x_{compound}",
                quantity=QuantityKind.MOLE_FRACTION,
                appliesTo=str(compound),
                value=value,
                unit=UnitDefinition(ucumCode="1", name="dimensionless"),
            )
        )
    return conditions


def _source_datapoints(group: Any) -> list[str]:
    df = getattr(group, "dataframe", None)
    if df is None:
        return []
    for col in ("measurement_id", "measurementID", "measurement_ids", "datapoint_id", "datapointID"):
        if col in df.columns:
            return [str(m) for m in df[col].tolist() if m is not None]
    return []


def _fitted_quantity(model: Any):
    from fairfluids.core.lib import QuantityKind

    name = getattr(model, "property_name", "") or ""
    if not name:
        return None
    try:
        return QuantityKind(name)
    except ValueError:
        return None


def _group_fit_to_fitted_model(
    gfit: "GroupFit",
    *,
    coverage_probability: float,
    point_estimate: PointEstimate,
    include_model_sigma: bool,
) -> Any:
    """Convert a single :class:`GroupFit` into a v3.2 ``FittedModel``."""
    from fairfluids.core.lib import (
        Domain,
        EvaluationType,
        FittedModel,
        KeyValue,
        OperationType,
        Uncertainty,
        UncertaintyType,
    )
    from fairfluids.core.lib import (
        FittedParameter as LibFittedParameter,
    )

    from ..regression.result import _slug

    model = gfit.model
    samples = gfit.samples()

    param_sites = [p for p in model.param_names if p in samples]
    if include_model_sigma and "model_sigma" in samples:
        param_sites.append("model_sigma")

    lower_q = 0.5 * (1.0 - coverage_probability)
    upper_q = 1.0 - lower_q

    parameters: list[Any] = []
    for name in param_sites:
        arr = np.asarray(samples[name], dtype=float).reshape(-1)
        if arr.size == 0:
            continue
        value = float(np.median(arr) if point_estimate == "median" else np.mean(arr))
        std = float(np.std(arr, ddof=1)) if arr.size > 1 else None
        low = float(np.quantile(arr, lower_q))
        high = float(np.quantile(arr, upper_q))
        uncertainty = Uncertainty(
            value=std,
            lowerValue=max(0.0, value - low),
            upperValue=max(0.0, high - value),
            type=UncertaintyType.CREDIBLE_INTERVAL,
            coverageProbability=coverage_probability,
            evaluationType=EvaluationType.TYPE_B,
            source=f"posterior ({point_estimate})",
        )
        parameters.append(
            LibFittedParameter(
                name=name,
                value=value,
                uncertainty=uncertainty,
                distribution="empirical_posterior",
            )
        )

    # Posterior covariance over the *curve* parameters (model params, excluding
    # model_sigma) — a Gaussian summary that captures their correlations, so a
    # reader (e.g. viz) can draw a correlation-aware band. Row/col order matches
    # the leading entries of ``parameter`` (curve params come first below).
    curve_params = [p for p in model.param_names if p in samples]
    covariance: list[float] = []
    columns = [
        np.asarray(samples[p], dtype=float).reshape(-1)
        for p in curve_params
        if np.asarray(samples[p]).size
    ]
    if len(columns) == len(curve_params) and columns:
        n = min(c.size for c in columns)
        stacked = np.vstack([c[:n] for c in columns])
        matrix = (
            np.atleast_2d(np.cov(stacked))
            if len(columns) > 1
            else np.array([[float(np.var(columns[0], ddof=1))]])
        )
        covariance = [float(v) for v in matrix.reshape(-1)]

    t_lower, t_upper = _temperature_bounds(gfit.group)
    domain = Domain(min=t_lower, max=t_upper) if (t_lower is not None or t_upper is not None) else None

    priors = gfit.priors
    quality = [
        KeyValue(name="num_divergences", value=str(gfit.num_divergences), numericValue=float(gfit.num_divergences)),
    ]
    if gfit.rhat:
        max_rhat = max(gfit.rhat.values())
        quality.append(KeyValue(name="max_rhat", value=str(max_rhat), numericValue=float(max_rhat)))

    desc_bits = [
        "fairfluids.analysis.bayesian; NUTS",
        f"point_estimate={point_estimate}",
        f"likelihood={priors.likelihood}",
    ]
    source_doi = (gfit.group.metadata or {}).get("source_doi")
    if source_doi:
        desc_bits.append(f"source_doi={source_doi}")

    return FittedModel(
        # Provisional: made document-unique by assign_model_ids after routing.
        modelID=_slug(gfit.model_name, fallback="fit"),
        name=gfit.model_name,
        modelEquation=_model_equation(model),
        fittedQuantity=_fitted_quantity(model),
        operationType=OperationType.BAYESIAN_INFERENCE,
        parameter=parameters,
        covariance=covariance,
        appliesTo=_composition_conditions(gfit.group),
        domain=domain,
        qualityMetric=quality,
        nPoints=gfit.group.n_points,
        sourceDatapoint=_source_datapoints(gfit.group),
        software="fairfluids.analysis.bayesian (NumPyro)",
        description="; ".join(desc_bits),
    )


def fit_to_fitted_models(
    fit: "BayesianFit",
    *,
    coverage_probability: float = 0.95,
    point_estimate: PointEstimate = "median",
    include_model_sigma: bool = True,
) -> list[Any]:
    """Map every ``(model, group)`` fit onto a ``core.lib.FittedModel``."""
    return [
        _group_fit_to_fitted_model(
            gfit,
            coverage_probability=coverage_probability,
            point_estimate=point_estimate,
            include_model_sigma=include_model_sigma,
        )
        for gfit in fit.fits.values()
    ]


def fit_to_document(
    fit: "BayesianFit",
    document: Any,
    *,
    dataset_index: int = 0,
    coverage_probability: float = 0.95,
    point_estimate: PointEstimate = "median",
    include_model_sigma: bool = True,
) -> Any:
    """Append the posterior summaries to ``document.dataset[dataset_index].fittedModel``.

    Returns the (mutated) ``document`` for chaining.
    """
    if not document.dataset:
        raise ValueError("Cannot write fitted models back: the document has no datasets.")
    if not -len(document.dataset) <= dataset_index < len(document.dataset):
        raise IndexError(
            f"dataset_index {dataset_index} out of range for document with "
            f"{len(document.dataset)} dataset(s)."
        )
    models = fit_to_fitted_models(
        fit,
        coverage_probability=coverage_probability,
        point_estimate=point_estimate,
        include_model_sigma=include_model_sigma,
    )
    document.dataset[dataset_index].fittedModel.extend(models)
    return document


def fit_to_datasets(
    fit: "BayesianFit",
    documents: Any,
    *,
    coverage_probability: float = 0.95,
    point_estimate: PointEstimate = "median",
    include_model_sigma: bool = True,
    strict: bool = False,
    replace: bool = False,
):
    """Route each posterior fit into its **respective** dataset across documents.

    The Bayesian counterpart to :meth:`ParameterStack.to_datasets`: it reuses the
    shared provenance router, matching each ``FittedModel`` to the dataset whose
    series carry its ``sourceDatapoint``s (``source_doi`` disambiguates across
    documents). ``replace=True`` supersedes prior fits of the same model name.
    Returns a ``WritebackReport``.
    """
    from ..regression.result import distribute_fitted_models

    models = fit_to_fitted_models(
        fit,
        coverage_probability=coverage_probability,
        point_estimate=point_estimate,
        include_model_sigma=include_model_sigma,
    )
    pairs = [
        (model, (gfit.group.metadata or {}).get("source_doi"))
        for gfit, model in zip(fit.fits.values(), models, strict=True)
    ]
    replace_names = {m.name for m in models} if replace else None
    report = distribute_fitted_models(pairs, documents, replace_names=replace_names)
    if strict and report.unrouted:
        raise ValueError(
            f"fit_to_datasets: {len(report.unrouted)} fit(s) could not be routed "
            "to a dataset (no matching sourceDatapoint). Pass strict=False to skip."
        )
    return report


__all__ = ["fit_to_fitted_models", "fit_to_document", "fit_to_datasets"]
