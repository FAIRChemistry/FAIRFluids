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

Since v3.3 (D12) a written fit also says what its symbols mean and where its
draws are. ``variable[]`` binds each equation symbol to the axis it was fitted
on; ``FittedParameter.appliesToSeries`` names the series a per-series fit
belongs to, so a reader no longer has to parse a group label; and
:func:`save_posterior_samples` writes the draws to netCDF and returns the
mapping that :func:`fit_to_fitted_models` turns into a ``POSTERIOR_SAMPLES``
``externalReference`` — a point estimate with a credible interval is a Gaussian
summary of a posterior, and nothing short of the draws reproduces it.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Optional

import numpy as np

if TYPE_CHECKING:
    from .inference import BayesianFit, GroupFit

PointEstimate = Literal["mean", "median"]


def _model_equation(model: Any) -> Optional[str]:
    """The equation itself, written so it parses (D12).

    The bridge carries the ``SymbolicModel``, whose ``expr`` *is* the property:
    writing it as ``<observation> = <expr>`` gives a reader with variable[] and
    parameter[] everything needed to evaluate the fit from the document. The
    class docstring's first line is the fallback for a hand-written model that
    has no symbolic form.
    """
    symbolic = getattr(type(model), "symbolic_model", None)
    if symbolic is not None:
        return f"{symbolic.observation_symbol} = {symbolic.expr}"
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


def _series_id(group: Any) -> Optional[str]:
    """The series a per-series group came from, or ``None`` when pooled.

    ``group_by`` is written by the group builder; a pooled group has no single
    series and must not claim one.
    """
    meta = getattr(group, "metadata", None) or {}
    group_by = meta.get("group_by") or {}
    series = group_by.get("series")
    return None if series in (None, "pooled") else str(series)


def _source_series(group: Any) -> list[str]:
    """Every series the fit consumed: one for a per-series group, all for a
    pooled one, where the series ids are the axes' own keys in the dataframe."""
    single = _series_id(group)
    if single is not None:
        return [single]
    df = getattr(group, "dataframe", None)
    if df is None or "series_id" not in getattr(df, "columns", []):
        return []
    return [str(v) for v in dict.fromkeys(df["series_id"].tolist()) if v is not None]


def _variable_bindings(gfit: Any) -> tuple[Any, ...]:
    """Equation symbols bound to the axes of the group they were fitted on.

    The bridge keeps the ``SymbolicModel`` on the model class, so the feature
    aliases and the observation symbol come from the same declaration the
    least-squares path reads — there is no second convention here.
    """
    from ...analysis.bindings import bindings_for
    from ...analysis.fit_resolved import feature_binding, output_key

    symbolic = getattr(type(gfit.model), "symbolic_model", None)
    if symbolic is None:
        return ()
    axes = dict(getattr(gfit.group, "axes", {}) or {})
    try:
        columns = feature_binding(symbolic, axes)
    except Exception:
        columns = {}
    return bindings_for(
        symbolic,
        feature_columns=columns,
        axes=axes,
        output_column=output_key(symbolic, axes) if axes else None,
    )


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
    posterior_identifier: Optional[str] = None,
) -> Any:
    """Convert a single :class:`GroupFit` into a v3.3 ``FittedModel``."""
    from fairfluids.core.lib import (
        Domain,
        EvaluationType,
        ExternalReference,
        FittedModel,
        KeyValue,
        OperationType,
        ReferenceType,
        Uncertainty,
        UncertaintyType,
    )
    from fairfluids.core.lib import (
        FittedParameter as LibFittedParameter,
    )

    from ..bindings import to_model_variables
    from ..regression.result import _slug

    model = gfit.model
    samples = gfit.samples()

    param_sites = [p for p in model.param_names if p in samples]
    if include_model_sigma and "model_sigma" in samples:
        param_sites.append("model_sigma")

    lower_q = 0.5 * (1.0 - coverage_probability)
    upper_q = 1.0 - lower_q
    series_id = _series_id(gfit.group)

    parameters: list[Any] = []
    for name in param_sites:
        arr = np.asarray(samples[name], dtype=float).reshape(-1)
        if arr.size == 0:
            continue
        value = float(np.median(arr) if point_estimate == "median" else np.mean(arr))
        low = float(np.quantile(arr, lower_q))
        high = float(np.quantile(arr, upper_q))
        # UNC002: an Uncertainty carries exactly one magnitude form. For a
        # credible interval the asymmetric bounds are the informative form, so
        # they are written and `value` stays unset; the posterior spread remains
        # available through `posterior_summary()` and the netCDF draws.
        uncertainty = Uncertainty(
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
                # D12: a per-series fit's parameters belong to that series.
                # Stating it here is what lets a reader group parameters
                # without decoding ``group_label``; a pooled fit leaves it
                # unset and lists its series on the model instead.
                appliesToSeries=series_id,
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

    external: list[Any] = []
    if posterior_identifier:
        external.append(
            ExternalReference(
                referenceID="posterior",
                type=ReferenceType.POSTERIOR_SAMPLES,
                identifier=posterior_identifier,
                description=(
                    "ArviZ InferenceData (netCDF) holding the posterior draws "
                    "this fit summarises"
                ),
            )
        )

    return FittedModel(
        # Provisional: made document-unique by assign_model_ids after routing.
        modelID=_slug(gfit.model_name, fallback="fit"),
        name=gfit.model_name,
        modelEquation=_model_equation(model),
        fittedQuantity=_fitted_quantity(model),
        variable=to_model_variables(_variable_bindings(gfit)),
        operationType=OperationType.BAYESIAN_INFERENCE,
        parameter=parameters,
        covariance=covariance,
        appliesTo=_composition_conditions(gfit.group),
        domain=domain,
        qualityMetric=quality,
        nPoints=gfit.group.n_points,
        sourceDatapoint=_source_datapoints(gfit.group),
        sourceSeries=_source_series(gfit.group),
        externalReference=external,
        software="fairfluids.analysis.bayesian (NumPyro)",
        description="; ".join(desc_bits),
    )


def save_posterior_samples(
    fit: "BayesianFit",
    directory: str | Path,
    *,
    overwrite: bool = False,
) -> dict[tuple[str, tuple[Any, ...]], str]:
    """Write every fit's posterior draws to netCDF; return their locations.

    A ``FittedModel`` reports a point estimate and a credible interval, which
    is a Gaussian summary of a posterior and does not reproduce it. Pass the
    returned mapping to :func:`fit_to_fitted_models` and each written fit
    points at its own draws as a ``POSTERIOR_SAMPLES`` ``externalReference``
    (v3.3 D12).

    The key is ``(model_name, group_id)``, the same key ``BayesianFit.fits``
    uses. Existing files are kept unless ``overwrite`` is set, so re-running a
    writeback does not silently replace draws from another run.
    """
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    locations: dict[tuple[str, tuple[Any, ...]], str] = {}
    for key, gfit in fit.fits.items():
        model_name, group_id = key
        # ``group_id`` is a tuple for a real fit; accept a bare key too rather
        # than making the file name depend on the caller's shape.
        parts = group_id if isinstance(group_id, tuple) else (group_id,)
        stem = "__".join(
            [_slug_for_file(model_name)] + [_slug_for_file(str(p)) for p in parts]
        )
        path = out / f"{stem}.nc"
        if path.exists() and not overwrite:
            locations[key] = str(path)
            continue
        gfit.inference_data.to_netcdf(str(path))
        locations[key] = str(path)
    return locations


def _slug_for_file(text: str) -> str:
    from ..regression.result import _slug

    return _slug(text, fallback="x")


def fit_to_fitted_models(
    fit: "BayesianFit",
    *,
    coverage_probability: float = 0.95,
    point_estimate: PointEstimate = "median",
    include_model_sigma: bool = True,
    posterior_samples: Optional[Mapping[tuple[str, tuple[Any, ...]], str]] = None,
) -> list[Any]:
    """Map every ``(model, group)`` fit onto a ``core.lib.FittedModel``.

    ``posterior_samples`` is what :func:`save_posterior_samples` returns (or
    any mapping from ``(model_name, group_id)`` to a resolvable location — a
    path, URL or DOI); each fit that appears in it gains a
    ``POSTERIOR_SAMPLES`` reference.
    """
    locations = posterior_samples or {}
    return [
        _group_fit_to_fitted_model(
            gfit,
            coverage_probability=coverage_probability,
            point_estimate=point_estimate,
            include_model_sigma=include_model_sigma,
            posterior_identifier=locations.get(key),
        )
        for key, gfit in fit.fits.items()
    ]


def fit_to_document(
    fit: "BayesianFit",
    document: Any,
    *,
    dataset_index: int = 0,
    coverage_probability: float = 0.95,
    point_estimate: PointEstimate = "median",
    include_model_sigma: bool = True,
    posterior_samples: Optional[Mapping[tuple[str, tuple[Any, ...]], str]] = None,
) -> Any:
    """Append the posterior summaries to ``document.dataset[dataset_index].fittedModel``.

    ``posterior_samples`` is passed through to :func:`fit_to_fitted_models`.
    Returns the (mutated) ``document`` for chaining.
    """
    from fairfluids.core.identity import assign_ids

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
        posterior_samples=posterior_samples,
    )
    document.dataset[dataset_index].fittedModel.extend(models)
    assign_ids(document)  # the fits arrived with random @ids; address them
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
    posterior_samples: Optional[Mapping[tuple[str, tuple[Any, ...]], str]] = None,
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
        posterior_samples=posterior_samples,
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


__all__ = [
    "fit_to_fitted_models",
    "fit_to_document",
    "fit_to_datasets",
    "save_posterior_samples",
]
