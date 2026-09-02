"""Bayesian writeback parity: posterior covariance + per-dataset routing.

Uses a fake ``GroupFit`` (correlated synthetic posterior samples) so the
parity logic is tested without running NUTS or importing NumPyro/JAX.
"""

import pytest

# ``analysis.bayesian`` imports arviz in its package __init__, so a base install
# cannot even collect this module — skip instead of erroring.
matplotlib = pytest.importorskip("matplotlib")
pytest.importorskip("arviz")

matplotlib.use("Agg")

from types import SimpleNamespace

import numpy as np
import pandas as pd

from fairfluids import viz
from fairfluids.analysis.bayesian.writeback import fit_to_datasets, fit_to_fitted_models
from fairfluids.ingest.thermoml import from_thermoml
from fixtures_thermoml import Dataset, Term, write_thermoml


class _FakeModel:
    """Minimal VFT-like model: parameter names, property, and a docstring."""

    __doc__ = "eta = eta0 * exp(B / (T - T0))"
    param_names = ("B", "T0", "ln_eta0")
    property_name = "viscosity"


def _fake_gfit(datapoint_ids, source_doi, *, seed=0):
    rng = np.random.default_rng(seed)
    n = 1000
    mean = [600.0, 150.0, -10.0]
    # Strong positive B–T0 correlation (as real VFT posteriors show).
    cov = [[100.0**2, 0.9 * 100 * 20, 0.0], [0.9 * 100 * 20, 20.0**2, 0.0], [0.0, 0.0, 0.5**2]]
    draws = rng.multivariate_normal(mean, cov, size=n)
    samples = {
        "B": draws[:, 0],
        "T0": draws[:, 1],
        "ln_eta0": draws[:, 2],
        "model_sigma": np.abs(rng.normal(0.1, 0.01, n)),
    }
    group = SimpleNamespace(
        metadata={
            "source_doi": source_doi,
            "fluid_compounds": ("water", "ethanol"),
            "mole_fractions": (0.7, 0.3),
        },
        features={"temperature": np.array([290.0, 300.0, 310.0])},
        n_points=len(datapoint_ids),
        dataframe=pd.DataFrame({"datapoint_id": datapoint_ids}),
    )
    return SimpleNamespace(
        model=_FakeModel(),
        model_name="vft",
        samples=lambda: samples,
        group=group,
        priors=SimpleNamespace(likelihood="normal"),
        num_divergences=0,
        rhat={"B": 1.01, "T0": 1.01, "ln_eta0": 1.01},
    )


class _FakeFit:
    def __init__(self, gfits):
        self.fits = {("vft", i): g for i, g in enumerate(gfits)}


def _viscosity_doc(tmp_path):
    path = write_thermoml(
        tmp_path / "b.xml",
        [(1, "water", "H2O"), (2, "ethanol", "C2H6O")],
        [
            Dataset(
                components=[1, 2],
                property_name="Viscosity, Pa*s",
                property_group="TransportProp",
                constraints=[("Pressure, kPa", None, 101.0), ("Mole fraction", 2, 0.3)],
                variables=[Term("Temperature, K")],
                rows=[([T], 1e-3) for T in (290.0, 300.0, 310.0)],
            )
        ],
    )
    return from_thermoml(path)


def test_bayesian_fittedmodel_stores_posterior_covariance(tmp_path):
    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    fit = _FakeFit([_fake_gfit(dps, doc.citation.doi)])

    fm = fit_to_fitted_models(fit)[0]
    # curve parameters first, model_sigma last; covariance is k×k over the curve
    assert [p.name for p in fm.parameter][:3] == ["B", "T0", "ln_eta0"]
    k = int(round(len(fm.covariance) ** 0.5))
    assert k == 3
    C = np.array(fm.covariance).reshape(k, k)
    assert np.allclose(C, C.T)
    corr = C / np.outer(np.sqrt(np.diag(C)), np.sqrt(np.diag(C)))
    assert corr[0, 1] > 0.5  # B–T0 correlation is preserved from the posterior


def test_bayesian_fit_to_datasets_routes(tmp_path):
    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    fit = _FakeFit([_fake_gfit(dps, doc.citation.doi)])

    report = fit_to_datasets(fit, doc, replace=True)
    assert report.n_written == 1 and not report.unrouted
    assert len(doc.dataset[0].fittedModel) == 1
    assert doc.dataset[0].fittedModel[0].operationType.value == "bayesian_inference"


def test_viz_plots_bayesian_fitted_model(tmp_path):
    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    fit_to_datasets(_FakeFit([_fake_gfit(dps, doc.citation.doi)]), doc, replace=True)

    ax = viz.plot_fitted_models(doc, model_name="vft", band=True)
    from matplotlib.collections import PolyCollection

    assert len(ax.lines) == 1  # posterior-median curve
    assert any(isinstance(c, PolyCollection) for c in ax.collections)  # covariance band
