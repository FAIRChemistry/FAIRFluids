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


# --- v3.3 D12: symbols, series and the draws behind the summary -------------


def _resolved_gfit(doc, datapoint_ids, source_doi):
    """A fake GroupFit that carries what a real one does since v3.3: the model's
    symbolic form and the resolved axes of its group."""
    from fairfluids.analysis import resolve
    from fairfluids.analysis.models.registry import get_model

    rd = resolve(doc, normalize_composition=True)
    axes = {k: ax for s in rd.series for k, ax in s.axes.items()}
    series_id = rd.series[0].series_id

    gfit = _fake_gfit(datapoint_ids, source_doi)
    gfit.group.metadata["group_by"] = {"series": series_id}
    gfit.group.axes = axes
    type(gfit.model).symbolic_model = get_model("vft")
    return gfit, series_id


def test_bayesian_fit_binds_its_symbols_and_names_its_series(tmp_path):
    pytest.importorskip("sympy")
    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    gfit, series_id = _resolved_gfit(doc, dps, doc.citation.doi)
    try:
        models = fit_to_fitted_models(_FakeFit([gfit]))
    finally:
        del type(gfit.model).symbolic_model

    model = models[0]
    assert {v.symbol for v in model.variable} == {"T", "eta"}
    bound = {v.symbol: (v.dimensionID, v.quantity.value) for v in model.variable}
    assert bound["T"][1] == "temperature" and bound["T"][0]
    assert bound["eta"][1] == "viscosity" and bound["eta"][0]
    # The equation is the equation, not the docstring's prose.
    assert model.modelEquation.startswith("eta =")

    # Every parameter of a per-series fit belongs to that series, stated rather
    # than encoded in a group label.
    assert {p.appliesToSeries for p in model.parameter} == {series_id}
    assert model.sourceSeries == [series_id]


def test_a_pooled_fit_claims_no_single_series(tmp_path):
    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    gfit = _fake_gfit(dps, doc.citation.doi)
    gfit.group.metadata["group_by"] = {"series": "pooled"}
    model = fit_to_fitted_models(_FakeFit([gfit]))[0]
    assert all(p.appliesToSeries is None for p in model.parameter)


def test_the_posterior_draws_are_referenced_not_just_summarised(tmp_path):
    """A credible interval is a Gaussian summary of a posterior; only the draws
    reproduce it, so the fit points at them."""
    az = pytest.importorskip("arviz")
    from fairfluids.analysis.bayesian.writeback import save_posterior_samples

    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    gfit = _fake_gfit(dps, doc.citation.doi)
    samples = gfit.samples()
    gfit.inference_data = az.from_dict(
        {"posterior": {k: v.reshape(1, -1) for k, v in samples.items()}}
    )

    fit = _FakeFit([gfit])
    locations = save_posterior_samples(fit, tmp_path / "draws")
    assert len(locations) == 1
    path = next(iter(locations.values()))
    assert path.endswith(".nc")

    model = fit_to_fitted_models(fit, posterior_samples=locations)[0]
    (reference,) = model.externalReference
    assert reference.type.value == "posterior_samples"
    assert reference.identifier == path
    # and the file really holds the draws
    assert az.from_netcdf(path).posterior["B"].size == samples["B"].size


def test_a_fit_without_saved_draws_claims_no_reference(tmp_path):
    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    model = fit_to_fitted_models(_FakeFit([_fake_gfit(dps, doc.citation.doi)]))[0]
    assert model.externalReference == []


def test_the_credible_interval_is_written_as_one_magnitude_form(tmp_path):
    """UNC002 allows exactly one magnitude form per Uncertainty.

    A credible interval is reported as its bounds; adding the posterior standard
    deviation alongside them would make the written document invalid, and the
    spread is not lost anyway (`posterior_summary()`, and the netCDF draws).
    """
    from fairfluids import validate

    doc = _viscosity_doc(tmp_path)
    dps = [dp.datapointID for s in doc.dataset[0].series for dp in s.datapoint]
    fit_to_datasets(_FakeFit([_fake_gfit(dps, doc.citation.doi)]), doc, replace=True)

    for parameter in doc.dataset[0].fittedModel[0].parameter:
        unc = parameter.uncertainty
        assert unc.value is None
        assert unc.lowerValue is not None and unc.upperValue is not None
        assert unc.coverageProbability is not None

    offenders = [i for i in validate(doc).errors() if i.code == "UNC002"]
    assert not offenders, offenders
