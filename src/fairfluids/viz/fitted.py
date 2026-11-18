"""Plot fitted models stored on a FAIRFluids document.

After a regression is written back (``ParameterStack.to_datasets``), each
``DataSet`` carries first-class :class:`~core.lib.FittedModel` objects. This
module reconstructs the fitted curve from the stored parameters, overlays the
data points it was fitted to (via ``sourceDatapoint`` provenance), and — when a
parameter ``covariance`` was stored — draws a **correlation-aware** uncertainty
band by Monte-Carlo sampling the multivariate-normal parameter distribution.

The curve is reconstructed with the same symbolic model registry the fit used
(:func:`analysis.models.get_model`), so no fit metadata beyond what the document
stores is needed.

Main entry point: :func:`plot_fitted_models`.
"""

from __future__ import annotations

from typing import Any, Optional, Union

_ABBR = {
    "choline_chloride": "ChCl",
    "urea": "Harnstoff",
    "water": "H2O",
    "methanol": "MeOH",
    "ethanol": "EtOH",
    "glycerol": "Glyc",
}


def _clean(q: Any) -> Optional[str]:
    """Enum value / string -> bare quantity name (strip any ``#…`` comment)."""
    if q is None:
        return None
    text = q.value if hasattr(q, "value") else str(q)
    return text.split("#")[0].strip()


def _dim_value(values: list, dimension_id: Optional[str]) -> Optional[float]:
    if dimension_id is None:
        return None
    for dv in values or []:
        if dv.dimensionID == dimension_id and dv.value is not None:
            return float(dv.value)
    return None


def _composition_label(fitted_model: Any, *, top: int = 2) -> Optional[str]:
    parts = [
        (c.appliesTo, float(c.value))
        for c in (fitted_model.appliesTo or [])
        if c.appliesTo is not None and c.value is not None and float(c.value) > 5e-3
    ]
    if not parts:
        return None
    parts.sort(key=lambda p: -p[1])
    return " ".join(f"{_ABBR.get(c, c)}={x:.3g}" for c, x in parts[:top])


def _select_datasets(document: Any, dataset: Union[None, int, str, list]) -> list:
    datasets = list(document.dataset or [])
    if dataset is None:
        return datasets
    if isinstance(dataset, int):
        return [datasets[dataset]]
    wanted = {dataset} if isinstance(dataset, str) else set(dataset)
    return [ds for ds in datasets if ds.datasetID in wanted]


def _observed_points(dataset: Any, fitted_model: Any, statespace: Any, feature_quantity: str):
    """(temperature, observation) arrays for the datapoints this fit used."""
    import numpy as np

    if statespace is None:
        return np.array([]), np.array([])
    fitted_q = _clean(fitted_model.fittedQuantity)
    x_dim = next(
        (d.dimensionID for d in statespace.inputDimension or [] if _clean(d.quantity) == feature_quantity),
        None,
    )
    y_dim = next(
        (d.dimensionID for d in statespace.outputDimension or [] if _clean(d.quantity) == fitted_q),
        None,
    )
    ids = set(fitted_model.sourceDatapoint or [])
    xs: list[float] = []
    ys: list[float] = []
    for series in dataset.series or []:
        for dp in series.datapoint or []:
            if ids and dp.datapointID not in ids:
                continue
            x = _dim_value(dp.inputValue, x_dim)
            y = _dim_value(dp.outputValue, y_dim)
            if x is not None and y is not None:
                xs.append(x)
                ys.append(y)
    dims = {
        d.dimensionID: d
        for d in list(statespace.inputDimension or []) + list(statespace.outputDimension or [])
    }
    return (
        _in_equation_unit(np.array(xs), dims.get(x_dim), fitted_model),
        _in_equation_unit(np.array(ys), dims.get(y_dim), fitted_model),
    )


def _in_equation_unit(values: Any, dimension: Any, fitted_model: Any) -> Any:
    """Express an axis' values in the unit the fit's equation expects.

    A ``ModelVariable`` bound to the axis may carry its own ``unit`` — the fit
    ran in canonical units while the document keeps the source unit (see
    ModelVariable.unit in the spec). Without that conversion a curve in Pa.s
    is drawn over points in mPa.s.
    """
    if dimension is None or not values.size:
        return values
    variable = next(
        (v for v in fitted_model.variable or [] if v.dimensionID == dimension.dimensionID),
        None,
    )
    target = getattr(getattr(variable, "unit", None), "ucumCode", None)
    source = getattr(getattr(dimension, "unit", None), "ucumCode", None)
    if not target or not source or target == source:
        return values
    from fairfluids.viz import units

    if not units.compatible(source, target):
        return values
    return units.convert(values, source, target)


def _covariance_basis(fitted_model, values):
    """(basis param names, k×k covariance matrix) — from a stored covariance, or
    a diagonal built from independent standard uncertainties as a fallback."""
    import numpy as np

    names = [p.name for p in fitted_model.parameter]
    cov = fitted_model.covariance
    if cov:
        k = int(round(len(cov) ** 0.5))
        return names[:k], np.array(cov, dtype=float).reshape(k, k)

    basis, variances = [], []
    for p in fitted_model.parameter:
        u = p.uncertainty
        if u is None or u.value is None:
            continue
        std = u.value / (getattr(u, "coverageFactor", None) or 1.0)
        basis.append(p.name)
        variances.append(std ** 2)
    if not basis:
        return [], None
    return basis, np.diag(variances)


def _parameter_band(model, compiled, feature, x_grid, fitted_model, *, coverage):
    """Delta-method confidence band for the fitted curve μ(x).

    Linearises the model in its parameters: ``Var[μ(x)] = Jₓ Σ Jₓᵀ`` with Jₓ the
    gradient of μ w.r.t. the fitted parameters (central finite differences) and Σ
    their covariance. This stays smooth and bounded even where naive sampling
    would blow up through a model singularity (e.g. VFT at ``T → T0``). Returns
    ``(low, high)`` on the model's raw scale, or ``(None, None)`` if no
    uncertainty is available.
    """
    from statistics import NormalDist

    import numpy as np

    from fairfluids.analysis.models.compile import evaluate

    values = {p.name: p.value for p in fitted_model.parameter}
    basis, sigma = _covariance_basis(fitted_model, values)
    if not basis:
        return None, None

    mu0 = evaluate(model, compiled, {feature: x_grid}, {}, values)
    jac = np.empty((x_grid.size, len(basis)), dtype=float)
    for j, name in enumerate(basis):
        step = max(abs(values[name]) * 1e-4, np.sqrt(abs(sigma[j, j])) * 1e-3, 1e-8)
        up, dn = dict(values), dict(values)
        up[name] = values[name] + step
        dn[name] = values[name] - step
        y_up = evaluate(model, compiled, {feature: x_grid}, {}, up)
        y_dn = evaluate(model, compiled, {feature: x_grid}, {}, dn)
        jac[:, j] = (y_up - y_dn) / (2.0 * step)

    variance = np.einsum("xi,ij,xj->x", jac, sigma, jac)
    sigma_mu = np.sqrt(np.clip(variance, 0.0, None))
    z = NormalDist().inv_cdf(0.5 * (1.0 + coverage))
    return mu0 - z * sigma_mu, mu0 + z * sigma_mu


def plot_fitted_models(
    document: Any,
    *,
    dataset: Union[None, int, str, list] = None,
    model_name: Optional[str] = None,
    band: bool = True,
    coverage: float = 0.95,
    max_models: Optional[int] = None,
    ax: Any = None,
    title: Optional[str] = None,
):
    """Plot each stored ``FittedModel``: curve, uncertainty band and data points.

    Args:
        document: a ``FAIRFluidsDocument`` with fitted models written back.
        dataset: restrict to a dataset by ``datasetID``, index, or a list of IDs
            (default: all datasets).
        model_name: only plot fits of this model (e.g. ``"vft"``).
        band: draw the parameter-uncertainty band (covariance-aware when stored).
        coverage: band coverage probability (default 0.95).
        max_models: cap the number of curves (readability).
        ax: existing matplotlib axis; created if omitted.
        title: plot title.

    Returns:
        The matplotlib ``Axes``. Only single-feature fits (e.g. η(T)) are drawn;
        multi-feature models are skipped.
    """
    import matplotlib.pyplot as plt
    import numpy as np

    from fairfluids.analysis.models import get_model
    from fairfluids.analysis.models.compile import compile_numpy, evaluate

    statespace_by_id = {ss.stateSpaceID: ss for ss in document.stateSpace or []}

    entries = []
    for ds in _select_datasets(document, dataset):
        for fitted_model in ds.fittedModel or []:
            if model_name is not None and fitted_model.name != model_name:
                continue
            entries.append((fitted_model, ds))
    if max_models is not None:
        entries = entries[:max_models]

    if ax is None:
        _, ax = plt.subplots(figsize=(10, 6))

    feature_quantity = "temperature"  # x-axis quantity for the supported models
    n_drawn = 0
    for i, (fitted_model, ds) in enumerate(entries):
        try:
            model = get_model(fitted_model.name)
        except Exception:
            continue
        if len(model.features) != 1:
            continue  # only single-feature curves (η(T)); multi-feature skipped
        feature = model.features[0]
        compiled = compile_numpy(model)
        params = {p.name: p.value for p in fitted_model.parameter}

        statespace = statespace_by_id.get(ds.stateSpaceID)
        x_obs, y_obs = _observed_points(ds, fitted_model, statespace, feature_quantity)

        lo = fitted_model.domain.min if fitted_model.domain else None
        hi = fitted_model.domain.max if fitted_model.domain else None
        if lo is None or hi is None:
            if not x_obs.size:
                continue
            lo, hi = float(x_obs.min()), float(x_obs.max())
        x_grid = np.linspace(lo, hi, 160)

        mu = evaluate(model, compiled, {feature: x_grid}, {}, params)
        y_curve = np.exp(mu) if model.log_observation else mu

        color = f"C{i % 10}"
        label = _composition_label(fitted_model) or ds.datasetID
        ax.plot(x_grid, y_curve, color=color, lw=2, label=label)
        if x_obs.size:
            ax.scatter(x_obs, y_obs, color=color, s=35, edgecolor="k", zorder=3)
        if band:
            band_lo, band_hi = _parameter_band(
                model, compiled, feature, x_grid, fitted_model, coverage=coverage,
            )
            if band_lo is not None:
                y_lo = np.exp(band_lo) if model.log_observation else band_lo
                y_hi = np.exp(band_hi) if model.log_observation else band_hi
                ax.fill_between(x_grid, y_lo, y_hi, color=color, alpha=0.18)
        n_drawn += 1

    ax.set_xlabel("temperature / K")
    ax.set_ylabel(f"{_clean(entries[0][0].fittedQuantity) if entries else 'property'}")
    if title is None:
        title = f"Fitted models ({n_drawn})" + (f" · {model_name}" if model_name else "")
    ax.set_title(title)
    if n_drawn:
        ax.legend(loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=8, ncol=2)
    return ax


__all__ = ["plot_fitted_models"]
