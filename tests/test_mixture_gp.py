"""analysis.mixture_gp + viz.ternary: GP over composition and temperature."""

import pytest

pytest.importorskip("scipy")

import numpy as np
import pandas as pd

from fairfluids.analysis.mixture_gp import MixtureGP, simplex_grid

COMPONENTS = ["mole_fraction(a)", "mole_fraction(b)", "mole_fraction(c)"]


def true_ln(x: np.ndarray, temperature: np.ndarray) -> np.ndarray:
    """Ideal log-mixing with Arrhenius ends plus a smooth excess term."""

    tau = 1000.0 / temperature
    ends = np.array([[-4.0, 1.5], [-6.0, 2.2], [-9.0, 0.6]])  # A_i, B_i
    ideal = x @ ends[:, 0] + (x @ ends[:, 1]) * tau
    return ideal + 1.2 * x[:, 0] * x[:, 1] + 0.8 * x[:, 1] * x[:, 2]


def synthetic(seed: int = 1) -> pd.DataFrame:
    """Two edges and one ray through the triangle; the a-corner stays empty."""

    rng = np.random.default_rng(seed)
    rows = []
    temperatures = np.array([283.15, 298.15, 313.15, 328.15])
    for frac in np.linspace(0.0, 1.0, 9):
        rows += [("edge-bc", (0.0, frac, 1 - frac), t) for t in temperatures]
    for w in np.linspace(0.0, 0.9, 7):  # the a:b = 1:2 ray towards c
        rows += [("ray", ((1 - w) / 3, 2 * (1 - w) / 3, w), t) for t in temperatures]
    x = np.array([r[1] for r in rows])
    t = np.array([r[2] for r in rows])
    ln_y = true_ln(x, t) + rng.normal(0, 0.01, len(x))
    frame = pd.DataFrame(x, columns=COMPONENTS)
    frame["temperature [K]"] = t
    frame["eta"] = np.exp(ln_y)
    frame["eta ±"] = 0.01 * frame["eta"]
    frame["doi"] = [r[0] for r in rows]
    return frame


@pytest.fixture(scope="module")
def model() -> MixtureGP:
    return MixtureGP.from_frame(synthetic(), COMPONENTS, "eta", uncertainty_column="eta ±")


def test_recovers_the_surface_where_data_exist(model):
    probe = np.array([[0.2, 0.4, 0.4], [0.0, 0.5, 0.5], [1 / 3, 2 / 3, 0.0]])
    mean, sd = model.predict(probe, 305.0)
    truth = true_ln(probe, np.full(3, 305.0))
    assert np.max(np.abs(mean - truth)) < 0.05
    assert np.all(sd < 0.05)


def test_uncertainty_grows_towards_the_empty_corner(model):
    near = model.at((0.2, 0.4, 0.4), 298.15)
    far = model.at((0.9, 0.05, 0.05), 298.15)
    assert far["sd"] > 5 * near["sd"]
    assert far["distance_to_data"] > 0.5
    assert near["lo95"] < near["median"] < near["hi95"]


def test_surface_covers_the_simplex(model):
    surface = model.surface(298.15, resolution=10)
    assert len(surface) == 66  # (n+1)(n+2)/2
    assert np.allclose(surface[COMPONENTS].sum(axis=1), 1.0)
    assert {"median", "sd", "lo95", "hi95", "distance_to_data"} <= set(surface)


def test_cross_validation_reports_each_source(model):
    cv = model.cross_validate()
    assert set(cv["group"]) == {"edge-bc", "ray"}
    assert (cv["n"] > 0).all()
    assert cv["rmse"].notna().all()


def test_rejects_rows_that_are_not_compositions():
    frame = synthetic()
    frame.loc[0, COMPONENTS[0]] = 0.5
    with pytest.raises(ValueError, match="composition"):
        MixtureGP.from_frame(frame, COMPONENTS, "eta")


def test_log_model_needs_a_positive_property():
    frame = synthetic()
    frame.loc[0, "eta"] = -1.0
    with pytest.raises(ValueError, match="positive"):
        MixtureGP.from_frame(frame, COMPONENTS, "eta")


def test_at_refuses_a_composition_that_does_not_sum_to_one(model):
    with pytest.raises(ValueError, match="sum to 1"):
        model.at((0.5, 0.5, 0.5), 298.15)


def test_simplex_grid_sizes():
    assert simplex_grid(2, 4).shape == (5, 2)
    assert simplex_grid(3, 4).shape == (15, 3)
    with pytest.raises(ValueError):
        simplex_grid(4, 4)


def test_ternary_plot_draws_both_panels(model):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    from fairfluids.viz.ternary import plot_mixture_gp, to_cartesian

    x, y = to_cartesian(np.eye(3))
    assert np.allclose(x, [0.0, 1.0, 0.5])
    assert np.allclose(y, [0.0, 0.0, np.sqrt(3) / 2])

    surface = model.surface(298.15, resolution=12)
    fig = plot_mixture_gp(
        surface, COMPONENTS, data=synthetic(), property_column="eta",
        selected=(0.2, 0.4, 0.4), max_distance=0.2,
    )
    assert len(fig.axes) == 4  # two triangles, two colour bars
    matplotlib.pyplot.close(fig)


def test_plotly_ternary_carries_compositions_and_hides_unsupported(model):
    pytest.importorskip("plotly")
    from fairfluids.viz.ternary import (
        composition_from_selection,
        plotly_mixture_ternary,
        supported_mask,
    )

    surface = model.surface(298.15, resolution=12)
    fig = plotly_mixture_ternary(
        surface, COMPONENTS, data=synthetic(), property_column="eta",
        selected=(0.2, 0.4, 0.4), max_distance=0.2,
    )
    names = [trace.name for trace in fig.data]
    assert names == ["model", "not supported by data", "measured", "selected"]
    supported = supported_mask(surface, 0.25, 0.2)
    assert len(fig.data[0].a) == supported.sum()
    assert len(fig.data[1].a) == (~supported).sum()
    assert fig.layout.dragmode == "select"
    # plotly's a/b/c are top/left/right = components 2/0/1
    first = surface[COMPONENTS].to_numpy()[supported][0]
    assert (fig.data[0].b[0], fig.data[0].c[0], fig.data[0].a[0]) == pytest.approx(tuple(first))

    picked = composition_from_selection(
        fig, [{"curveNumber": 0, "pointIndex": 0}, {"curveNumber": 0, "pointIndex": 1}]
    )
    expected = surface[COMPONENTS].to_numpy()[supported][:2].mean(0)
    assert picked == pytest.approx(tuple(expected), abs=1e-4)
    assert sum(picked) == pytest.approx(1.0)
    assert composition_from_selection(fig, []) is None


def test_plotly_ternary_can_colour_by_uncertainty(model):
    pytest.importorskip("plotly")
    from fairfluids.viz.ternary import plotly_mixture_ternary

    fig = plotly_mixture_ternary(model.surface(298.15, resolution=8), COMPONENTS, color="sd")
    assert fig.data[0].marker.colorbar.title.text == "sd (ln)"
    with pytest.raises(ValueError, match="color"):
        plotly_mixture_ternary(model.surface(298.15, resolution=8), COMPONENTS, color="x")


def test_the_analytic_gradient_matches_central_differences(model):
    objective = model._objective(None)
    theta = np.log([0.6, 0.4, 0.7, 0.3, 0.8, 0.04])
    _, grad = objective(theta)
    step = 1e-4
    numeric = np.array([
        (objective(theta + step * e)[0] - objective(theta - step * e)[0]) / (2 * step)
        for e in np.eye(len(theta))
    ])
    assert grad == pytest.approx(numeric, rel=1e-3, abs=1e-3)


def test_the_hyperparameter_subset_covers_every_composition():
    from fairfluids.analysis.mixture_gp import _fit_subset

    # 300 points of one corner, 1 point each of 20 mixtures
    x = np.vstack([np.tile([0.0, 0.0, 1.0], (300, 1)),
                   np.column_stack([np.linspace(0.05, 0.5, 20), np.full(20, 0.3),
                                    0.7 - np.linspace(0.05, 0.5, 20)])])
    idx = _fit_subset(x, 50, seed=0)
    assert len(idx) == 50
    picked = {tuple(np.round(row, 3)) for row in x[idx]}
    assert len(picked) == 21                      # every composition is in
    assert _fit_subset(x, 1000, seed=0) is None   # small enough: use all


def test_a_warm_start_reuses_the_hyperparameters(model):
    frame = synthetic()
    warm = MixtureGP.from_frame(frame, COMPONENTS, "eta", uncertainty_column="eta ±",
                                init=model)
    assert warm.amplitude == pytest.approx(model.amplitude, rel=0.05)
    assert warm.summary()["fit_points"] == len(frame)
    assert set(model.hyperparameters) == {"amplitude", "lengthscales", "extra_noise"}


def test_closed_form_cross_validation_equals_refitting_without_the_group(model):
    """The block LOO formula must give what conditioning on the rest gives."""

    from scipy import linalg

    cv = model.cross_validate().set_index("group")
    for group in ("edge-bc", "ray"):
        test = model.groups == group
        train = ~test
        k = model._train_cov(model.amplitude, model.lengthscales, model.extra_noise, train)
        chol = linalg.cho_factor(k, lower=True)
        alpha = linalg.cho_solve(chol, model.z[train])
        mean, sd = model._posterior(model.x[test], model.temperature[test], chol, alpha, train)
        resid = model.z[test] - mean
        pred_sd = np.sqrt(sd**2 + model.noise_var[test] + model.extra_noise**2)
        assert cv.loc[group, "rmse"] == pytest.approx(np.sqrt(np.mean(resid**2)), rel=1e-4)
        assert cv.loc[group, "bias"] == pytest.approx(np.mean(resid), rel=1e-4, abs=1e-8)
        assert cv.loc[group, "coverage95"] == pytest.approx(
            np.mean(np.abs(resid) <= 1.959963984540054 * pred_sd))
