"""Plotting helpers for the Bayesian analysis subpackage.

Two families live here:

* **Native ArviZ diagnostics** — :func:`plot_trace`, :func:`plot_posterior`,
  :func:`plot_pair`, :func:`plot_prior_vs_posterior`, :func:`plot_loo_comparison`,
  :func:`plot_energy`, :func:`plot_ess`, :func:`plot_rank` (and the
  :func:`summary` table) are thin wrappers over the native ``arviz`` 1.x
  functions. They return the native ``arviz_plots`` ``PlotCollection`` /
  ``PlotMatrix`` object; use :func:`figure_of` to reach the matplotlib figure.
* **Domain plots** — :func:`plot_posterior_predictive`,
  :func:`plot_parameter_vs_feature`, :func:`plot_residuals_and_pareto_k`,
  :func:`plot_prior_predictive` and :func:`plot_dataset_overview` are bespoke to
  the fluid-fitting problem and return ``(fig, ax)`` (matching
  :mod:`fairfluids.visualization.core_plots`).

No function calls ``plt.show()``. DOI styling is delegated to
:func:`fairfluids.core.functionalities._get_doi_plot_style` and marker cycles
come from :func:`fairfluids.visualization.core_plots.get_marker_styles`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from fairfluids.core.functionalities import _get_doi_plot_style, _string_to_hex_color
from fairfluids.visualization.core_plots import get_marker_styles

from .comparison import posterior_summary
from .data import BayesianDataset, BayesianGroup
from .inference import BayesianFit, GroupFit
from .priors import sample_prior

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.figure import Figure

    from .models import BayesianModel
    from .priors import PriorSet


_WATER_CMAP_STOPS: tuple[tuple[float, str], ...] = (
    (0.0, "#e0e5ec"),
    (0.15, "#c3ccd8"),
    (0.40, "#97abc6"),
    (0.70, "#5f8fc6"),
    (1.0, "#1f5aa6"),
)


def _composition_cmap(n: int) -> "LinearSegmentedColormap":
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("ff_composition", list(_WATER_CMAP_STOPS), N=max(2, n))


def _doi_marker(doi: str, doi_order: list[str]) -> str:
    markers = get_marker_styles()
    if doi in doi_order:
        return markers[doi_order.index(doi) % len(markers)]
    return markers[abs(hash(doi)) % len(markers)]


def _doi_color(doi: str, doi_styles: Mapping[str, dict[str, str]] | None = None) -> str:
    return _get_doi_plot_style(doi, custom_styles=dict(doi_styles or {}))["color"]


def _resolve_doi(group: BayesianGroup, doi_field: str = "source_doi") -> str:
    meta = group.metadata
    if doi_field in meta:
        return str(meta[doi_field])
    group_by = meta.get("group_by", {})
    if doi_field in group_by:
        return str(group_by[doi_field])
    return group.group_label


def _resolve_composition(
    group: BayesianGroup, composition_field: str | None
) -> float | None:
    if composition_field is None:
        return None
    meta = group.metadata
    if composition_field in meta and meta[composition_field] is not None:
        try:
            return float(meta[composition_field])
        except (TypeError, ValueError):
            return None
    group_by = meta.get("group_by", {})
    val = group_by.get(composition_field)
    try:
        return float(val) if val is not None else None
    except (TypeError, ValueError):
        return None


def _predictive_feature_arrays(
    model: "BayesianModel",
    group: BayesianGroup,
    feature: str,
    f_grid: np.ndarray,
) -> dict[str, Any]:
    """Build feature arrays for predictive plots, including optional model extras."""
    import jax.numpy as jnp

    features_jax: dict[str, Any] = {}
    for fname in model.feature_names:
        if fname == feature:
            features_jax[fname] = jnp.asarray(f_grid)
        else:
            features_jax[fname] = jnp.asarray(group.features[fname])
    return features_jax


def _predictive_sample_array(
    samples: dict[str, Any],
    *,
    model: "BayesianModel | None" = None,
) -> np.ndarray:
    """Prefer deterministic ``mu`` over noisy ``obs`` for band plots (likelihood scale)."""
    if "mu" in samples:
        return np.asarray(samples["mu"])
    return np.asarray(samples["obs"])


def _posterior_predictive_bands(
    model: "BayesianModel",
    fit: BayesianFit,
    group: BayesianGroup,
    *,
    feature: str,
    n_grid: int = 120,
    quantiles: tuple[float, float] = (0.05, 0.95),
    seed: int = 0,
    plot_scale: str | None = None,
) -> dict[str, np.ndarray]:
    """Predict the model's observation distribution on a dense feature grid."""
    import jax.numpy as jnp
    import jax.random as random
    from numpyro.infer import Predictive

    gfit = fit.get(model.name, group.group_id)
    run_model = gfit.model

    f_arr = group.features[feature]
    f_grid = np.linspace(float(np.min(f_arr)), float(np.max(f_arr)), n_grid)
    features_jax = _predictive_feature_arrays(run_model, group, feature, f_grid)

    predictive = Predictive(run_model.numpyro_model, gfit.mcmc.get_samples())
    key = random.fold_in(random.PRNGKey(seed), abs(hash(group.group_id)) % (2**31))
    samples = predictive(
        key,
        features=features_jax,
        observation=None,
        observation_uncertainty=None,
        priors=gfit.priors,
    )
    pred = _predictive_sample_array(samples, model=run_model)
    if run_model.resolve_plot_scale(plot_scale) == "property" and run_model.log_observation:
        pred = run_model.transform_mean_for_display(pred, plot_scale=plot_scale)
    return {
        "grid": f_grid,
        "mean": pred.mean(axis=0),
        "lo": np.quantile(pred, quantiles[0], axis=0),
        "hi": np.quantile(pred, quantiles[1], axis=0),
    }


def _resolve_feature_x_axis(
    feature_values: np.ndarray,
    *,
    feature: str,
    x_axis: str | Callable[[np.ndarray], np.ndarray],
    xlabel: str | None = None,
) -> tuple[np.ndarray, str]:
    """Map raw feature values to plot x-coordinates and an axis label.

    Built-in ``x_axis`` presets (``feature`` name must match when required):

    * ``"feature"`` — use the feature array as-is (e.g. ``T`` in K).
    * ``"inverse_temperature"`` — ``1000 / (R * T)`` with ``feature="temperature"``.
    """
    from .bridge import R_GAS

    arr = np.asarray(feature_values, dtype=float)

    if callable(x_axis):
        return np.asarray(x_axis(arr), dtype=float), xlabel or feature

    preset = x_axis.lower().replace(" ", "_")
    if preset == "feature":
        return arr, xlabel or feature

    if preset in {"inverse_temperature", "inv_temperature", "1000/(rt)", "1000/rt"}:
        if feature != "temperature":
            raise ValueError(
                f"x_axis={x_axis!r} requires feature='temperature', got {feature!r}."
            )
        return (
            1000.0 / (R_GAS * arr),
            xlabel or r"$(RT)^{-1}$ / mol kJ$^{-1}$",
        )

    raise ValueError(
        f"Unknown x_axis={x_axis!r}. Use 'feature', 'inverse_temperature', "
        "or pass a callable ``f(feature_array) -> x_array``."
    )


def _default_posterior_predictive_x_axis(
    feature: str,
    *,
    inverse_temperature_axis: bool,
) -> str | Callable[[np.ndarray], np.ndarray]:
    if inverse_temperature_axis and feature == "temperature":
        return "inverse_temperature"
    return "feature"


def plot_posterior_predictive(
    fit: BayesianFit,
    model: "BayesianModel",
    *,
    group_id: Any = None,
    feature: str = "temperature",
    x_axis: str | Callable[[np.ndarray], np.ndarray] | None = None,
    xlabel: str | None = None,
    composition_field: str | None = "mole_fraction_water",
    doi_field: str = "source_doi",
    inverse_temperature_axis: bool = True,
    figsize: tuple[float, float] = (10.0, 7.0),
    title: str | None = None,
    doi_styles: Mapping[str, dict[str, str]] | None = None,
    plot_scale: str | None = None,
) -> tuple["Figure", "Axes"]:
    """Posterior predictive curves with flexible x-axis scaling.

    Marker per DOI, colour per composition. By default, when ``feature`` is
    ``"temperature"``, the x-axis uses ``1000/(R*T)`` (Arrhenius-style). Pass
    ``x_axis="feature"`` to plot against raw temperature in K, or supply a
    callable ``f(T_array) -> x_array`` for custom scaling.

    ``group_id`` accepts the same flexible selectors as :func:`plot_posterior`
    (``None`` = all fitted groups, ``int`` index, label substring, metadata
    dict, raw ``group_id`` tuple, or :class:`BayesianGroup`).

    Args:
        x_axis: ``"feature"``, ``"inverse_temperature"``, or a callable. When
            ``None``, falls back to ``inverse_temperature_axis`` (legacy flag).
        xlabel: Optional axis label; preset labels are used when omitted.
        inverse_temperature_axis: Legacy toggle used only when ``x_axis`` is
            ``None``. Prefer explicit ``x_axis=...`` in new code.
    """
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    if feature not in model.feature_names:
        raise KeyError(
            f"feature={feature!r} not in model {model.name!r} features {model.feature_names}."
        )

    resolved_x_axis = (
        x_axis
        if x_axis is not None
        else _default_posterior_predictive_x_axis(
            feature, inverse_temperature_axis=inverse_temperature_axis
        )
    )

    fig, ax = plt.subplots(figsize=figsize)

    groups = [g for g in fit.group_ids if (model.name, g) in fit.fits]
    if not groups:
        raise ValueError(f"No fits found for model {model.name!r}.")

    if group_id is not None:
        groups = [_resolve_group_id(fit, model.name, group_id)]

    bayesian_groups = [fit.get(model.name, gid).group for gid in groups]
    doi_order = list(dict.fromkeys(_resolve_doi(g, doi_field) for g in bayesian_groups))
    compositions = sorted(
        {
            round(_resolve_composition(g, composition_field) or 0.0, 4)
            for g in bayesian_groups
            if _resolve_composition(g, composition_field) is not None
        }
    )
    cmap = _composition_cmap(len(compositions) or 2)
    comp_to_idx = {c: i for i, c in enumerate(compositions)}

    axis_label: str | None = None
    for group in bayesian_groups:
        doi = _resolve_doi(group, doi_field)
        comp = _resolve_composition(group, composition_field)
        comp_round = round(comp, 4) if comp is not None else None
        if comp_round is not None and comp_round in comp_to_idx and len(compositions) > 1:
            color = cmap(comp_to_idx[comp_round] / max(1, len(compositions) - 1))
        else:
            color = _doi_color(doi, doi_styles)
        marker = _doi_marker(doi, doi_order)

        bands = _posterior_predictive_bands(
            model, fit, group, feature=feature, plot_scale=plot_scale
        )
        f_grid = bands["grid"]
        f_obs = group.features[feature]
        x_grid, axis_label = _resolve_feature_x_axis(
            f_grid, feature=feature, x_axis=resolved_x_axis, xlabel=xlabel
        )
        x_obs, _ = _resolve_feature_x_axis(
            f_obs, feature=feature, x_axis=resolved_x_axis, xlabel=xlabel
        )

        ax.plot(x_grid, bands["mean"], color=color, lw=2, alpha=0.9, zorder=1)
        ax.fill_between(x_grid, bands["lo"], bands["hi"], color=color, alpha=0.2, zorder=1)
        ax.scatter(
            x_obs,
            model.observation_for_display(group, plot_scale=plot_scale),
            color=color,
            marker=marker,
            s=55,
            edgecolor="black",
            zorder=2,
            alpha=0.9,
        )

    ax.set_xlabel(axis_label or feature, fontsize=14)
    ax.set_ylabel(model.observation_axis_label(plot_scale=plot_scale), fontsize=14)
    ax.set_title(title or f"{model.name} posterior predictive", fontsize=15)

    legend_handles: list[Line2D] = []
    if compositions:
        for i, c in enumerate(compositions):
            color = cmap(i / max(1, len(compositions) - 1))
            legend_handles.append(
                Line2D(
                    [0],
                    [0],
                    marker="o",
                    color="w",
                    markerfacecolor=color,
                    markeredgecolor="k",
                    markersize=10,
                    label=f"{composition_field}={c:.3f}",
                )
            )
    for doi in doi_order:
        legend_handles.append(
            Line2D(
                [0],
                [0],
                marker=_doi_marker(doi, doi_order),
                color="black",
                linestyle="None",
                markersize=10,
                label=doi,
            )
        )
    if legend_handles:
        ax.legend(
            handles=legend_handles,
            loc="center left",
            bbox_to_anchor=(1.02, 0.5),
            fontsize=10,
            frameon=True,
        )
    fig.tight_layout()
    return fig, ax


def _prior_predictive_band(
    model: "BayesianModel",
    group: BayesianGroup,
    grid: np.ndarray,
    *,
    priors: "PriorSet",
    feature: str,
    n_samples: int,
    quantiles: tuple[float, ...],
    plot_scale: str | None,
    seed: int,
) -> tuple[dict[float, np.ndarray], float]:
    """Prior predictive quantile arrays over ``grid`` plus the invalid-draw fraction.

    Uses nan-robust quantiles: a prior that lets a positive-magnitude parameter go
    negative makes ``log(param)`` NaN for a log-observation model, and those draws
    must be ignored so the band still renders instead of collapsing to NaN.
    """
    import jax.random as random
    from numpyro.infer import Predictive

    features_jax = _predictive_feature_arrays(model, group, feature, grid)
    samples = Predictive(model.numpyro_model, num_samples=n_samples)(
        random.PRNGKey(seed),
        features=features_jax,
        observation=None,
        observation_uncertainty=None,
        priors=priors,
    )
    pred = _predictive_sample_array(samples, model=model)
    if model.resolve_plot_scale(plot_scale) == "property" and model.log_observation:
        pred = model.transform_mean_for_display(pred, plot_scale=plot_scale)
    invalid = float(np.mean(~np.isfinite(pred)))
    q_arrays = {q: np.nanquantile(pred, q, axis=0) for q in quantiles}
    return q_arrays, invalid


def plot_prior_predictive(
    model: "BayesianModel",
    groups: "BayesianGroup | Sequence[BayesianGroup]",
    *,
    priors: "PriorSet",
    feature: str = "temperature",
    n_samples: int = 2000,
    quantiles: tuple[float, ...] = (0.05, 0.5, 0.95),
    figsize: tuple[float, float] = (8.0, 5.0),
    plot_scale: str | None = None,
    seed: int = 0,
) -> tuple["Figure", "Axes"]:
    """Prior predictive band(s) with observed points for one, several, or all groups.

    ``groups`` may be a single :class:`BayesianGroup` or a sequence of them. Since
    the priors are shared across groups, this overlays every selected group's
    observed points so you can check that they all fall inside the prior band.

    For group-independent models the band is computed once over the union of the
    groups' feature ranges. For group-dependent (data-anchored) models — where the
    mean depends on per-group constants — one band is drawn per group instead.
    ``model`` is the unbound prototype; it is bound per group internally.
    """
    import matplotlib.pyplot as plt

    group_list = [groups] if isinstance(groups, BayesianGroup) else list(groups)
    if not group_list:
        raise ValueError("plot_prior_predictive needs at least one group.")

    lo, hi = min(quantiles), max(quantiles)
    has_band = lo != 0.5 and hi != 0.5
    group_dependent = bool(getattr(model, "has_dynamic_constants", False))
    cmap = plt.get_cmap("tab10")

    def _band_over(bound: "BayesianModel", grp: BayesianGroup, grid: np.ndarray):
        return _prior_predictive_band(
            bound, grp, grid, priors=priors, feature=feature,
            n_samples=n_samples, quantiles=quantiles, plot_scale=plot_scale, seed=seed,
        )

    fig, ax = plt.subplots(figsize=figsize)
    worst_invalid = 0.0

    if group_dependent:
        # One band per group (the mean depends on the group's anchor constants).
        for i, grp in enumerate(group_list):
            color = cmap(i % 10)
            bound = model.bind_group(grp)
            f_arr = np.asarray(grp.features[feature], dtype=float)
            grid = np.linspace(float(f_arr.min()), float(f_arr.max()), 200)
            q_arrays, invalid = _band_over(bound, grp, grid)
            worst_invalid = max(worst_invalid, invalid)
            ax.plot(grid, q_arrays[0.5], color=color, lw=1.8)
            if has_band:
                ax.fill_between(grid, q_arrays[lo], q_arrays[hi], color=color, alpha=0.15)
            y_obs = bound.observation_for_display(grp, plot_scale=plot_scale)
            ax.scatter(f_arr, y_obs, color=color, s=35, edgecolor="black",
                       label=grp.group_label)
    else:
        # Shared prior → a single band over the union feature range; all points.
        union = np.concatenate([np.asarray(g.features[feature], dtype=float) for g in group_list])
        grid = np.linspace(float(union.min()), float(union.max()), 200)
        q_arrays, worst_invalid = _band_over(model.bind_group(group_list[0]), group_list[0], grid)
        ax.plot(grid, q_arrays[0.5], color="#1f5aa6", lw=2, label="prior median")
        if has_band:
            ax.fill_between(grid, q_arrays[lo], q_arrays[hi], color="#1f5aa6",
                            alpha=0.2, label=f"prior {int(lo * 100)}-{int(hi * 100)}%")
        # All groups share one band, so collapse every group's observed points into
        # a single "observed" legend entry rather than one row per group.
        obs_f = np.concatenate(
            [np.asarray(g.features[feature], dtype=float) for g in group_list]
        )
        obs_y = np.concatenate(
            [np.asarray(model.observation_for_display(g, plot_scale=plot_scale), dtype=float)
             for g in group_list]
        )
        ax.scatter(obs_f, obs_y, color="black", s=35, marker="o", alpha=0.7, label="observed")

    ax.set_xlabel(feature, fontsize=13)
    ax.set_ylabel(model.observation_axis_label(plot_scale=plot_scale), fontsize=13)
    _scope = group_list[0].group_label if len(group_list) == 1 else f"{len(group_list)} groups"
    _title = f"{model.name} prior predictive — {_scope}"
    if worst_invalid > 0.03:
        _title += f"\n⚠ {worst_invalid:.0%} of prior draws invalid (prior too wide?)"
    ax.set_title(_title, fontsize=12)
    _n_entries = len(ax.get_legend_handles_labels()[0])
    ax.legend(loc="best", fontsize=8, ncol=2 if _n_entries > 8 else 1)
    fig.tight_layout()
    return fig, ax


def plot_parameter_vs_feature(
    fit: BayesianFit,
    model_name: str,
    *,
    parameter: str,
    feature: str,
    doi_field: str = "source_doi",
    system_field: str = "system_name",
    figsize: tuple[float, float] = (8.0, 5.0),
    xlabel: str | None = None,
    ylabel: str | None = None,
    title: str | None = None,
) -> tuple["Figure", "Axes"]:
    """Posterior median + 90 % CI of one parameter against a group-level feature.

    Useful for inspecting how a fitted parameter varies with composition or another
    grouping variable.
    """
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    summary = posterior_summary(fit)
    sub = summary[(summary["model"] == model_name) & (summary["parameter"] == parameter)].copy()
    if sub.empty:
        raise ValueError(
            f"No posterior samples for model={model_name!r}, parameter={parameter!r}."
        )

    feature_values: list[float] = []
    for gid in sub["group_id"]:
        gfit = fit.get(model_name, gid)
        val = _resolve_composition(gfit.group, feature)
        feature_values.append(val if val is not None else float("nan"))
    sub["__feature"] = feature_values

    dois: list[str] = []
    for gid in sub["group_id"]:
        dois.append(_resolve_doi(fit.get(model_name, gid).group, doi_field))
    sub["__doi"] = dois

    systems: list[str] = []
    for gid in sub["group_id"]:
        meta = fit.get(model_name, gid).group.metadata
        sys_val = meta.get(system_field)
        systems.append(str(sys_val) if sys_val is not None else "(unknown)")
    sub["__system"] = systems

    unique_systems = list(dict.fromkeys(sub["__system"]))
    sys_color = {s: _string_to_hex_color(s) for s in unique_systems}
    doi_order = list(dict.fromkeys(sub["__doi"]))

    fig, ax = plt.subplots(figsize=figsize)
    for _, row in sub.iterrows():
        ax.errorbar(
            row["__feature"],
            row["median"],
            yerr=[[row["err_minus_90"]], [row["err_plus_90"]]],
            fmt=_doi_marker(row["__doi"], doi_order),
            color=sys_color[row["__system"]],
            ecolor="gray",
            capsize=4,
            markersize=8,
            markeredgecolor="black",
            markeredgewidth=0.6,
            linestyle="none",
            alpha=0.9,
        )

    ax.set_xlabel(xlabel or feature, fontsize=13)
    ax.set_ylabel(ylabel or parameter, fontsize=13)
    ax.set_title(title or f"{model_name}: {parameter} vs {feature}", fontsize=13)

    handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            color="w",
            markerfacecolor=sys_color[s],
            markeredgecolor="k",
            markersize=9,
            label=s,
        )
        for s in unique_systems
    ]
    if handles:
        ax.legend(
            handles=handles,
            title="System",
            loc="center left",
            bbox_to_anchor=(1.02, 0.5),
            fontsize=9,
            frameon=True,
        )
    fig.tight_layout()
    return fig, ax


def plot_residuals_and_pareto_k(
    fit: BayesianFit,
    *,
    feature: str = "temperature",
    doi_field: str = "source_doi",
    figsize: tuple[float, float] = (12.0, 4.0),
    plot_scale: str | None = None,
) -> tuple["Figure", "np.ndarray"]:
    """One row per model: residual scatter (left) + Pareto-k scatter (right)."""
    import arviz as az
    import matplotlib.pyplot as plt

    model_names = list(fit.model_names)
    fig, axes = plt.subplots(
        len(model_names), 2, figsize=(figsize[0], figsize[1] * len(model_names)), squeeze=False
    )

    doi_order: list[str] = []
    for (m, gid), gfit in fit.fits.items():
        d = _resolve_doi(gfit.group, doi_field)
        if d not in doi_order:
            doi_order.append(d)

    for row, m_name in enumerate(model_names):
        ax_res, ax_k = axes[row]
        for gid in fit.group_ids:
            if (m_name, gid) not in fit.fits:
                continue
            gfit = fit.get(m_name, gid)
            doi = _resolve_doi(gfit.group, doi_field)
            color = _doi_color(doi)
            marker = _doi_marker(doi, doi_order)
            loo = az.loo(gfit.inference_data, pointwise=True)
            k = _pareto_k_safe(loo)
            samples = gfit.mcmc.get_samples()
            # Reconstruct mean prediction at observed features
            import jax.numpy as jnp
            from numpyro.infer import Predictive
            import jax.random as random

            model = _get_model_for(m_name, gfit)
            features_jax = {f: jnp.asarray(gfit.group.features[f]) for f in gfit.group.features}
            pred = Predictive(model.numpyro_model, samples)
            key = random.fold_in(random.PRNGKey(123), abs(hash(gid)) % (2**31))
            pp = pred(
                key,
                features=features_jax,
                observation=None,
                observation_uncertainty=None,
                priors=gfit.priors,
            )
            mean_on_likelihood = _predictive_sample_array(pp, model=model).mean(axis=0)
            mean_pred = model.transform_mean_for_display(
                mean_on_likelihood, plot_scale=plot_scale
            )
            y_obs = model.observation_for_display(gfit.group, plot_scale=plot_scale)
            resid = y_obs - mean_pred
            x = gfit.group.features[feature]
            ax_res.scatter(x, resid, color=color, marker=marker, s=45, edgecolor="black", alpha=0.85)
            if k.size:
                ax_k.scatter(x[: k.size], k, color=color, marker=marker, s=45, edgecolor="black", alpha=0.85)

        ax_res.axhline(0.0, color="gray", linestyle=":")
        ax_k.axhline(0.7, color="gray", linestyle="--")
        ax_k.axhline(1.0, color="gray", linestyle=":")
        ax_res.set_xlabel(feature, fontsize=11)
        sample_gid = next(g for g in fit.group_ids if (m_name, g) in fit.fits)
        row_model = _get_model_for(m_name, fit.get(m_name, sample_gid))
        obs_lbl = row_model.observation_axis_label(plot_scale=plot_scale)
        ax_res.set_ylabel(f"residual {obs_lbl}", fontsize=11)
        ax_res.set_title(f"{m_name} residuals", fontsize=12)
        ax_k.set_xlabel(feature, fontsize=11)
        ax_k.set_ylabel("Pareto-k", fontsize=11)
        ax_k.set_title(f"{m_name} Pareto-k", fontsize=12)

    fig.tight_layout()
    return fig, axes


def _pareto_k_safe(loo: Any) -> np.ndarray:
    v = getattr(loo, "pareto_k", None)
    if v is None:
        return np.array([])
    return np.asarray(v)


def _get_model_for(model_name: str, gfit: GroupFit | None = None) -> "BayesianModel":
    # The fitted, group-bound model lives on the GroupFit; fall back to the
    # registry only when no fit is available (e.g. name-only callers).
    if gfit is not None:
        return gfit.model
    from .models import get_model

    return get_model(model_name)


def plot_loo_comparison(
    fit: BayesianFit,
    *,
    group_id: Any = None,
    backend: str = "matplotlib",
    **kwargs: Any,
) -> Any:
    """Native ELPD model comparison for one group via :func:`arviz.plot_compare`.

    Model comparison is per-group (each group has its own data/likelihood), so
    this compares every model fitted to the selected group with :func:`arviz.compare`
    and renders the ranking with :func:`arviz.plot_compare`. ``group_id`` defaults
    to the first fitted group. Returns the native ``PlotCollection``.
    """
    import arviz as az

    ref_model = fit.model_names[0]
    gid = _resolve_group_id(fit, ref_model, group_id)
    idata_dict = {
        m: fit.get(m, gid).inference_data
        for m in fit.model_names
        if (m, gid) in fit.fits
    }
    if len(idata_dict) < 2:
        raise ValueError(
            "plot_loo_comparison needs at least two models fitted to the same "
            f"group; found {list(idata_dict)} for group {gid!r}."
        )
    cmp_df = az.compare(idata_dict)
    return az.plot_compare(cmp_df, backend=backend, **kwargs)


def summary(
    fit: BayesianFit,
    *,
    model_name: str,
    group_id: Any = None,
    parameters: Iterable[str] | None = None,
    ci_prob: float = 0.95,
    **kwargs: Any,
) -> pd.DataFrame:
    """Native posterior summary table (mean, sd, HDI, ESS, r_hat) via :func:`arviz.summary`.

    ``parameters`` defaults to the model's ``param_names`` plus ``model_sigma``.
    Returns the ArviZ summary ``DataFrame`` for the selected ``(model, group)``.
    """
    import arviz as az

    gfit = _group_fit(fit, model_name, group_id)
    var_names = list(parameters) if parameters is not None else _default_var_names(gfit.model)
    return az.summary(
        gfit.inference_data, var_names=var_names, ci_prob=ci_prob, ci_kind="hdi", **kwargs
    )


def plot_energy(fit: BayesianFit, *, model_name: str, group_id: Any = None,
                backend: str = "matplotlib", **kwargs: Any) -> Any:
    """NUTS energy diagnostic for one fit via native :func:`arviz.plot_energy`."""
    import arviz as az

    gfit = _group_fit(fit, model_name, group_id)
    return az.plot_energy(gfit.inference_data, backend=backend, **kwargs)


def plot_ess(fit: BayesianFit, *, model_name: str, group_id: Any = None,
             parameters: Iterable[str] | None = None,
             backend: str = "matplotlib", **kwargs: Any) -> Any:
    """Effective-sample-size diagnostic via native :func:`arviz.plot_ess`."""
    import arviz as az

    gfit = _group_fit(fit, model_name, group_id)
    var_names = list(parameters) if parameters is not None else _default_var_names(gfit.model)
    return az.plot_ess(gfit.inference_data, var_names=var_names, backend=backend, **kwargs)


def plot_rank(fit: BayesianFit, *, model_name: str, group_id: Any = None,
              parameters: Iterable[str] | None = None,
              backend: str = "matplotlib", **kwargs: Any) -> Any:
    """Rank (chain-mixing) diagnostic via native :func:`arviz.plot_rank`."""
    import arviz as az

    gfit = _group_fit(fit, model_name, group_id)
    var_names = list(parameters) if parameters is not None else _default_var_names(gfit.model)
    return az.plot_rank(gfit.inference_data, var_names=var_names, backend=backend, **kwargs)


def plot_dataset_overview(
    dataset: BayesianDataset,
    *,
    feature: str = "temperature",
    doi_field: str = "source_doi",
    composition_field: str | None = "mole_fraction_water",
    figsize: tuple[float, float] = (10.0, 6.0),
) -> tuple["Figure", "Axes"]:
    """Scatter of all groups' observations in feature-vs-observation space."""
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=figsize)
    dois: list[str] = []
    for grp in dataset.groups:
        dois.append(_resolve_doi(grp, doi_field))
    doi_order = list(dict.fromkeys(dois))

    for grp in dataset.groups:
        doi = _resolve_doi(grp, doi_field)
        color = _doi_color(doi)
        marker = _doi_marker(doi, doi_order)
        comp = _resolve_composition(grp, composition_field)
        label = grp.group_label if comp is None else f"{doi} | {composition_field}={comp:.3f}"
        ax.scatter(
            grp.features[feature],
            grp.observation,
            color=color,
            marker=marker,
            s=45,
            edgecolor="black",
            alpha=0.85,
            label=label,
        )
    ax.set_xlabel(feature, fontsize=12)
    ax.set_ylabel(
        "ln(observation)" if dataset.log_observation else dataset.property, fontsize=12
    )
    ax.set_title("Dataset overview", fontsize=13)
    ax.legend(loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=8)
    fig.tight_layout()
    return fig, ax


def _resolve_group_id(
    fit: BayesianFit,
    model_name: str,
    selector: Any,
) -> tuple[Any, ...]:
    """Map a flexible group selector to the canonical ``group_id`` tuple.

    Supported selector types:
        * ``None`` — first available group (default).
        * ``int`` — index into the available groups (negative allowed).
        * ``str`` — exact match on ``group_label``; if no exact match, a unique
          substring match is accepted.
        * ``dict`` — keys/values are matched against ``metadata["group_by"]``
          (or top-level ``metadata``). The selector must match exactly one group.
        * ``tuple`` — exact ``group_id`` tuple (legacy path).
        * :class:`BayesianGroup` — direct group object.
    """
    available = fit.list_groups(model_name)
    if not available:
        raise KeyError(f"No fits available for model {model_name!r}.")

    if selector is None:
        return available[0]

    if isinstance(selector, BayesianGroup):
        if selector.group_id in available:
            return selector.group_id
        raise KeyError(
            f"BayesianGroup {selector.group_label!r} has no fit for model {model_name!r}."
        )

    if isinstance(selector, tuple):
        if selector in available:
            return selector
        raise KeyError(
            f"group_id {selector!r} not found for model {model_name!r}. "
            f"Available group_ids (first 5): {available[:5]}"
        )

    if isinstance(selector, bool):
        # bool is a subclass of int — guard against accidental True/False selectors.
        raise TypeError(
            f"Boolean is not a valid group selector. Pass an int index, label or dict instead."
        )

    if isinstance(selector, int):
        if not (-len(available) <= selector < len(available)):
            raise IndexError(
                f"group index {selector} out of range for {len(available)} fitted groups."
            )
        return available[selector]

    if isinstance(selector, str):
        labels = [fit.get(model_name, gid).group.group_label for gid in available]
        exact = [gid for gid, lbl in zip(available, labels) if lbl == selector]
        if exact:
            return exact[0]
        partial = [gid for gid, lbl in zip(available, labels) if selector in lbl]
        if len(partial) == 1:
            return partial[0]
        if len(partial) > 1:
            match_labels = [
                fit.get(model_name, gid).group.group_label for gid in partial
            ]
            raise KeyError(
                f"group label {selector!r} matches multiple groups: {match_labels}. "
                "Be more specific."
            )
        raise KeyError(
            f"No group label matches {selector!r} for model {model_name!r}. "
            f"Available labels: {labels}"
        )

    if isinstance(selector, dict):
        matches: list[tuple[Any, ...]] = []
        for gid in available:
            grp = fit.get(model_name, gid).group
            group_by = grp.metadata.get("group_by", {}) or {}
            meta = grp.metadata
            if all((group_by.get(k) == v) or (meta.get(k) == v) for k, v in selector.items()):
                matches.append(gid)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            match_labels = [
                fit.get(model_name, gid).group.group_label for gid in matches
            ]
            raise KeyError(
                f"selector {selector!r} matches {len(matches)} groups: {match_labels}. "
                "Be more specific."
            )
        raise KeyError(
            f"No group matches selector {selector!r} for model {model_name!r}."
        )

    raise TypeError(
        f"Cannot resolve group selector of type {type(selector).__name__}: {selector!r}. "
        "Pass None, an int index, a label substring, a dict of group_by values, "
        "a group_id tuple, or a BayesianGroup."
    )


def _figure_from_axes(ax_obj: Any) -> "Figure":
    """Best-effort extraction of a matplotlib Figure from whatever arviz returns."""
    if hasattr(ax_obj, "figure"):
        return ax_obj.figure  # type: ignore[no-any-return]
    if isinstance(ax_obj, np.ndarray) and ax_obj.size > 0:
        first = ax_obj.flat[0]
        return first.figure  # type: ignore[no-any-return]
    import matplotlib.pyplot as plt

    return plt.gcf()


def _default_var_names(model: "BayesianModel", include_sigma: bool = True) -> list[str]:
    names = list(model.param_names)
    if include_sigma:
        names.append("model_sigma")
    return names


def figure_of(plot_collection: Any) -> "Figure":
    """Return the matplotlib ``Figure`` backing an arviz-plots ``PlotCollection``.

    The native diagnostic plots return an ``arviz_plots`` ``PlotCollection`` /
    ``PlotMatrix`` rather than ``(fig, ax)``. This convenience pulls the
    underlying figure out (e.g. to save or ``plt.close`` it).
    """
    node = plot_collection.viz["figure"]
    return node.item() if hasattr(node, "item") else node


def _group_fit(fit: BayesianFit, model_name: str, group_id: Any) -> GroupFit:
    """Resolve ``group_id`` and return the matching :class:`GroupFit`."""
    gid = _resolve_group_id(fit, model_name, group_id)
    return fit.get(model_name, gid)


def _point_stats(
    samples: np.ndarray, ci_prob: float
) -> tuple[float, float, float, float]:
    """Return ``(median, mean, hdi_low, hdi_high)`` for a 1-D sample array."""
    import arviz as az

    arr = np.asarray(samples).reshape(-1)
    lo, hi = (float(x) for x in np.asarray(az.hdi(arr, prob=ci_prob)).reshape(-1)[:2])
    return float(np.median(arr)), float(np.mean(arr)), lo, hi


def _prior_posterior_idata(
    gfit: GroupFit,
    priors: "PriorSet",
    var_names: list[str],
    *,
    n_prior_samples: int,
    seed: int,
) -> Any:
    """Build an InferenceData carrying matching ``prior`` and ``posterior`` groups.

    Native :func:`arviz.plot_prior_posterior` needs both groups in one datatree;
    the fit only stores the posterior, so we draw prior samples from the model's
    configured priors (and the ``HalfNormal`` on ``model_sigma``) here.
    """
    from arviz_base import from_dict

    post_by_chain = gfit.mcmc.get_samples(group_by_chain=True)
    posterior: dict[str, np.ndarray] = {}
    prior: dict[str, np.ndarray] = {}
    for name in var_names:
        if name not in post_by_chain:
            continue
        posterior[name] = np.asarray(post_by_chain[name])
        if name in priors.parameters:
            prior[name] = np.asarray(
                sample_prior(priors.parameters[name], n_samples=n_prior_samples, seed=seed)
            ).reshape(1, -1)
        elif name == "model_sigma":
            import jax.random as random
            import numpyro.distributions as dist

            key = random.PRNGKey(seed)
            prior[name] = np.asarray(
                dist.HalfNormal(priors.sigma_scale).sample(key, sample_shape=(n_prior_samples,))
            ).reshape(1, -1)
    return from_dict({"posterior": posterior, "prior": prior})


def plot_posterior(
    fit: BayesianFit,
    *,
    model_name: str,
    group_id: Any = None,
    parameters: Iterable[str] | None = None,
    ci_prob: float = 0.95,
    point_estimate: str = "median",
    backend: str = "matplotlib",
    **kwargs: Any,
) -> Any:
    """Marginal posterior densities with a point estimate + credible interval.

    Thin wrapper over native :func:`arviz.plot_dist`. ``parameters`` defaults to
    the model's declared ``param_names`` plus ``model_sigma``. Returns the native
    ``arviz_plots`` ``PlotCollection`` (use :func:`figure_of` for the figure).
    """
    import arviz as az

    gfit = _group_fit(fit, model_name, group_id)
    var_names = list(parameters) if parameters is not None else _default_var_names(gfit.model)
    return az.plot_dist(
        gfit.inference_data,
        var_names=var_names,
        group="posterior",
        point_estimate=point_estimate,
        ci_kind="hdi",
        ci_prob=ci_prob,
        backend=backend,
        **kwargs,
    )


def plot_trace(
    fit: BayesianFit,
    *,
    model_name: str,
    group_id: Any = None,
    parameters: Iterable[str] | None = None,
    backend: str = "matplotlib",
    **kwargs: Any,
) -> Any:
    """Per-chain trace plot for checking chain mixing.

    Thin wrapper over native :func:`arviz.plot_trace`. ``parameters`` defaults to
    the model's ``param_names`` plus ``model_sigma``. Returns the native
    ``arviz_plots`` ``PlotCollection`` (use :func:`figure_of` for the figure).
    """
    import arviz as az

    gfit = _group_fit(fit, model_name, group_id)
    var_names = list(parameters) if parameters is not None else _default_var_names(gfit.model)
    return az.plot_trace(
        gfit.inference_data, var_names=var_names, backend=backend, **kwargs
    )


def plot_pair(
    fit: BayesianFit,
    *,
    model_name: str,
    group_id: Any = None,
    parameters: Iterable[str] | None = None,
    ci_prob: float = 0.95,
    triangle: str = "lower",
    show_median: bool = True,
    show_mean: bool = True,
    show_hdi: bool = True,
    backend: str = "matplotlib",
    **kwargs: Any,
) -> Any:
    """Corner plot of the joint posterior via native :func:`arviz.plot_pair`.

    Builds the scatter + marginal grid with ArviZ, then overlays the requested
    summaries per parameter: the **median** (solid) and **mean** (dashed) as
    reference lines, and the ``ci_prob`` **HDI** (default 95 %) as a shaded band
    on the marginals and reference lines on the scatter panels.

    ``parameters`` defaults to the model's ``param_names`` (without
    ``model_sigma``). Returns the native ``arviz_plots`` ``PlotMatrix`` (use
    :func:`figure_of` for the figure).
    """
    import arviz as az
    import matplotlib.axes

    gfit = _group_fit(fit, model_name, group_id)
    var_names = (
        list(parameters)
        if parameters is not None
        else _default_var_names(gfit.model, include_sigma=False)
    )
    samples = gfit.samples()
    names = [n for n in var_names if n in samples]
    if not names:
        raise ValueError("No requested parameters were found in the posterior samples.")

    pm = az.plot_pair(
        gfit.inference_data,
        var_names=names,
        marginal=True,
        triangle=triangle,
        backend=backend,
        **kwargs,
    )

    stats = {n: _point_stats(samples[n], ci_prob) for n in names}
    grid = np.asarray(pm.viz["plot"].values, dtype=object)
    rows = [int(r) for r in pm.viz["plot"].coords["row_index"].values]
    cols = [int(c) for c in pm.viz["plot"].coords["col_index"].values]

    def _vline(ax: "matplotlib.axes.Axes", x: float, *, mean: bool) -> None:
        ax.axvline(x, color="#c0392b" if mean else "black",
                   lw=1.2, ls="--" if mean else "-", alpha=0.9)

    def _hline(ax: "matplotlib.axes.Axes", y: float, *, mean: bool) -> None:
        ax.axhline(y, color="#c0392b" if mean else "black",
                   lw=1.2, ls="--" if mean else "-", alpha=0.9)

    for ri, i in enumerate(rows):
        for cj, j in enumerate(cols):
            ax = grid[ri, cj]
            if not isinstance(ax, matplotlib.axes.Axes) or not ax.get_visible():
                continue
            median_i, mean_i, lo_i, hi_i = stats[names[i]]
            median_j, mean_j, lo_j, hi_j = stats[names[j]]
            if i == j:  # marginal on the diagonal
                if show_hdi:
                    ax.axvspan(lo_i, hi_i, color="#1f5aa6", alpha=0.12)
                if show_median:
                    _vline(ax, median_i, mean=False)
                if show_mean:
                    _vline(ax, mean_i, mean=True)
            elif (triangle == "lower" and i > j) or (triangle == "upper" and i < j):
                if show_median:
                    _vline(ax, median_j, mean=False)
                    _hline(ax, median_i, mean=False)
                if show_mean:
                    _vline(ax, mean_j, mean=True)
                    _hline(ax, mean_i, mean=True)
    return pm


def plot_prior_vs_posterior(
    fit: BayesianFit,
    *,
    model: "BayesianModel",
    priors: "PriorSet",
    parameter: str | None = None,
    parameters: Iterable[str] | None = None,
    group_id: Any = None,
    n_prior_samples: int = 4000,
    seed: int = 0,
    backend: str = "matplotlib",
    **kwargs: Any,
) -> Any:
    """Overlay prior and posterior densities via native :func:`arviz.plot_prior_posterior`.

    The prior is drawn from each parameter's configured spec (and the
    ``HalfNormal`` on ``model_sigma``) into a combined datatree, which ArviZ then
    plots against the posterior. Pass ``parameter`` for a single site or
    ``parameters`` for a subset; the default is the model's ``param_names`` plus
    ``model_sigma``. Returns the native ``PlotCollection``.
    """
    import arviz as az

    gfit = _group_fit(fit, model.name, group_id)
    if parameter is not None:
        var_names = [parameter]
    elif parameters is not None:
        var_names = list(parameters)
    else:
        var_names = _default_var_names(gfit.model)

    samples = gfit.samples()
    missing = [p for p in var_names if p not in samples]
    if missing:
        raise KeyError(
            f"Posterior site(s) {missing} not found for model {model.name!r}. "
            f"Available: {sorted(samples)}"
        )

    idata = _prior_posterior_idata(
        gfit, priors, var_names, n_prior_samples=n_prior_samples, seed=seed
    )
    return az.plot_prior_posterior(
        idata, var_names=var_names, backend=backend, **kwargs
    )


__all__ = [
    "figure_of",
    "plot_posterior_predictive",
    "plot_prior_predictive",
    "plot_parameter_vs_feature",
    "plot_residuals_and_pareto_k",
    "plot_loo_comparison",
    "plot_dataset_overview",
    "plot_posterior",
    "plot_trace",
    "plot_pair",
    "plot_prior_vs_posterior",
    "summary",
    "plot_energy",
    "plot_ess",
    "plot_rank",
]
