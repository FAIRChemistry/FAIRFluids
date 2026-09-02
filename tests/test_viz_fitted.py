"""viz.plot_fitted_models: curve + covariance band + data points from a document."""

import pytest

# Needs the [viz] (matplotlib) and [analysis] (scipy/sympy) extras.
matplotlib = pytest.importorskip("matplotlib")
pytest.importorskip("scipy")
pytest.importorskip("sympy")

matplotlib.use("Agg")

import numpy as np

from fairfluids import viz
from fairfluids.analysis import fit_resolved, resolve
from fairfluids.analysis import regime as R
from fairfluids.ingest.thermoml import from_thermoml
from fixtures_thermoml import Dataset, Term, write_thermoml

WATER = (1, "water", "H2O")
ETHANOL = (2, "ethanol", "C2H6O")


def _vft_viscosity_doc(tmp_path, *, eta0=1e-4, B=600.0, T0=150.0, x_ethanol=0.3):
    """A single η(T) series that follows a known VFT law (so the fit converges)."""
    temps = [290.0, 300.0, 310.0, 320.0, 330.0, 340.0]
    rows = [([T], eta0 * float(np.exp(B / (T - T0)))) for T in temps]
    path = write_thermoml(
        tmp_path / "visc.xml",
        [WATER, ETHANOL],
        [
            Dataset(
                components=[1, 2],
                property_name="Viscosity, Pa*s",
                property_group="TransportProp",
                constraints=[("Pressure, kPa", None, 101.0), ("Mole fraction", 2, x_ethanol)],
                variables=[Term("Temperature, K")],
                rows=rows,
            )
        ],
    )
    return from_thermoml(path)


def _fit_and_write(doc):
    rd = resolve(doc, normalize_composition=True)
    iso = rd.filter(R.isobaric() & R.varies("temperature") & R.has_output("viscosity"))
    stack = fit_resolved("vft", iso, per="series")
    stack.to_datasets(doc, coverage_probability=0.95, replace=True)
    return stack


def test_fitted_model_stores_covariance(tmp_path):
    doc = _vft_viscosity_doc(tmp_path)
    _fit_and_write(doc)
    fitted = doc.dataset[0].fittedModel
    assert len(fitted) == 1
    fm = fitted[0]
    k = int(round(len(fm.covariance) ** 0.5))
    assert k >= 2 and k * k == len(fm.covariance)  # square matrix over fitted params
    matrix = np.array(fm.covariance).reshape(k, k)
    assert np.allclose(matrix, matrix.T)  # symmetric


def test_plot_fitted_models_draws_curve_band_and_points(tmp_path):
    doc = _vft_viscosity_doc(tmp_path)
    _fit_and_write(doc)

    ax = viz.plot_fitted_models(doc, model_name="vft", band=True)
    assert len(ax.lines) == 1  # one fitted curve
    # a filled band (PolyCollection) plus the scatter of data points
    from matplotlib.collections import PathCollection, PolyCollection

    assert any(isinstance(c, PolyCollection) for c in ax.collections)  # band
    assert any(isinstance(c, PathCollection) for c in ax.collections)  # points


def test_band_is_finite_and_bounded(tmp_path):
    # The delta-method band must not blow up (naive sampling through T→T0 would).
    doc = _vft_viscosity_doc(tmp_path)
    _fit_and_write(doc)
    ax = viz.plot_fitted_models(doc, model_name="vft", band=True)
    from matplotlib.collections import PolyCollection

    poly = next(c for c in ax.collections if isinstance(c, PolyCollection))
    verts = np.concatenate([p for p in poly.get_paths()[0].vertices[:, 1:2]])
    assert np.all(np.isfinite(verts))
    assert verts.max() < 1e3  # viscosities stay physical (Pa·s), no 1e12 spikes


def test_band_toggle_off(tmp_path):
    doc = _vft_viscosity_doc(tmp_path)
    _fit_and_write(doc)
    ax = viz.plot_fitted_models(doc, model_name="vft", band=False)
    from matplotlib.collections import PolyCollection

    assert not any(isinstance(c, PolyCollection) for c in ax.collections)


def test_no_fitted_models_is_graceful(tmp_path):
    doc = _vft_viscosity_doc(tmp_path)  # never fitted
    ax = viz.plot_fitted_models(doc)
    assert len(ax.lines) == 0
