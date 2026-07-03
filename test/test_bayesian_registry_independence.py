"""The Bayesian downstream is object-driven, not registry-driven.

Every ``GroupFit`` carries the exact (group-bound) model instance used for the
fit, so predict / posterior_summary / compare / writeback / plotting read the
model off the result instead of re-hydrating it from the global registry.

These tests prove that by fitting a model that has been *removed* from the
registry, mixed with a builtin store model in the same run — the scenario of
"my own model object alongside an off-the-shelf one". Before the object-based
refactor each downstream step raised ``KeyError`` on the unregistered model.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("jax")
pytest.importorskip("numpyro")

os.environ.setdefault("JAX_PLATFORM_NAME", "cpu")

from fairfluids.analysis.bayesian import (  # noqa: E402
    BayesianDataset,
    BayesianGroup,
    Uniform,
    get_model,
)
from fairfluids.analysis.bayesian.comparison import (  # noqa: E402
    compare_models,
    posterior_summary,
)
from fairfluids.analysis.bayesian.inference import (  # noqa: E402
    fit_groups,
    predict,
    predict_averaged,
)
from fairfluids.analysis.bayesian.models import BayesianModel, ModelRegistry  # noqa: E402
from fairfluids.analysis.bayesian.writeback import fit_to_fitted_models  # noqa: E402

R_GAS = 8.314462618
ADHOC = "adhoc_arrhenius_registry_independence_test"


class _AdHocArrhenius(BayesianModel):
    """ln(eta) = logA + Ea / (R T) — a user-defined model, not a builtin."""

    name = ADHOC
    property_name = "viscosity"
    feature_names = ("temperature",)
    param_names = ("logA", "Ea")
    log_observation = True

    def mean(self, features, params):  # type: ignore[override]
        T = features["temperature"]
        return params["logA"] + params["Ea"] / (R_GAS * T)


def _unregistered_adhoc() -> _AdHocArrhenius:
    """A configured ad-hoc model instance that is absent from the global registry."""
    # Subclasses self-register via __init_subclass__; drop it so the only way to
    # reach this model downstream is through the fit result itself.
    ModelRegistry._entries.pop(ADHOC, None)
    assert ADHOC not in ModelRegistry.names()
    return _AdHocArrhenius().set_priors(
        logA=Uniform(low=-30.0, high=-10.0),
        Ea=Uniform(low=10_000.0, high=60_000.0),
    )


def _synth(logA: float, Ea: float, *, seed: int, n: int = 10):
    rng = np.random.default_rng(seed)
    T = np.linspace(280.0, 360.0, n)
    log_eta = logA + Ea / (R_GAS * T) + rng.normal(0.0, 0.05, n)
    return T, np.exp(log_eta)


def _dataset() -> BayesianDataset:
    groups = []
    for logA, Ea, doi, w, seed in [
        (-20.0, 30_000.0, "10.x/a", 0.3, 1),
        (-22.0, 35_000.0, "10.x/b", 0.7, 2),
    ]:
        T, eta = _synth(logA, Ea, seed=seed)
        df = pd.DataFrame(
            {"temperature": T, "viscosity_value": eta, "source_doi": doi,
             "mole_fraction_water": w}
        )
        groups.append(
            BayesianGroup(
                group_id=(doi, w),
                group_label=f"{doi} w={w}",
                metadata={
                    "source_doi": doi,
                    "mole_fraction_water": w,
                    "fluid_compounds": ["water"],
                    "mole_fractions": [w],
                    "group_by": {"source_doi": doi},
                },
                features={"temperature": T.astype(float)},
                observation=np.log(eta).astype(float),
                observation_uncertainty=None,
                raw_observation=eta.astype(float),
                log_observation=True,
                dataframe=df,
            )
        )
    return BayesianDataset(
        property="viscosity",
        feature_names=("temperature",),
        group_by=("source_doi", "mole_fraction_water"),
        log_observation=True,
        groups=groups,
    )


@pytest.fixture(scope="module")
def mixed_fit():
    """Fit an unregistered ad-hoc model together with a builtin store model."""
    ds = _dataset()
    custom = _unregistered_adhoc()
    store = get_model("litovitz").set_priors(
        a=Uniform(low=-30.0, high=10.0),
        b=Uniform(low=-1.0e9, high=1.0e9),
    )
    fit = fit_groups(
        ds, [custom, store], num_warmup=60, num_samples=60, num_chains=1, seed=0
    )
    return fit


def test_group_fit_carries_the_model_instance(mixed_fit):
    for (m_name, _gid), gfit in mixed_fit.fits.items():
        assert gfit.model is not None
        assert gfit.model.name == m_name
    # and the ad-hoc model is genuinely not reachable via the registry
    assert ADHOC not in ModelRegistry.names()


def test_predict_on_unregistered_model(mixed_fit):
    out = predict(mixed_fit, ADHOC, {"temperature": np.array([300.0, 320.0])})
    assert out["mean"].shape == (2,)
    assert np.all(np.isfinite(out["mean"]))


def test_predict_averaged_across_mixed_models(mixed_fit):
    out = predict_averaged(
        mixed_fit,
        {"temperature": np.array([300.0])},
        weights={ADHOC: 0.5, "litovitz": 0.5},
    )
    assert np.all(np.isfinite(out["mean"]))


def test_posterior_summary_includes_unregistered_model(mixed_fit):
    summary = posterior_summary(mixed_fit)
    assert ADHOC in set(summary["model"])
    # ad-hoc parameters surface without a registry lookup
    adhoc_params = set(summary.loc[summary["model"] == ADHOC, "parameter"])
    assert {"logA", "Ea"} <= adhoc_params


def test_compare_models_ranks_mixed_set(mixed_fit):
    comp = compare_models(mixed_fit)
    ranked = set(comp.global_ranking["model"])
    assert {ADHOC, "litovitz"} <= ranked


def test_writeback_of_unregistered_model(mixed_fit):
    fitted = fit_to_fitted_models(mixed_fit)
    names = {fm.model_name for fm in fitted}
    assert ADHOC in names
