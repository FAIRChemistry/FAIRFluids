"""A written fit evaluates from the document alone (v3.3 D12, Phase 6).

Before this, a ``FittedModel`` stated its mathematics as prose — the
``modelEquation`` field held the spec's description, and the reader had to know
from the model registry that ``T`` meant the temperature axis and ``eta`` the
viscosity column. Evaluating a fit therefore required the code that produced
it.

The acceptance criterion of the phase is this test: take a VFT fit written by
the pipeline, read *only* the document, and reproduce the fitted curve.
"""

from __future__ import annotations

import pytest

pytest.importorskip("scipy")
pytest.importorskip("sympy")

import numpy as np

from fairfluids.analysis import fit_resolved, resolve
from fairfluids.analysis import regime as R
from fairfluids.ingest.thermoml import from_thermoml
from fixtures_thermoml import Dataset, Term, write_thermoml

WATER = (1, "water", "H2O")
ETHANOL = (2, "ethanol", "C2H6O")

ETA0, B, T0 = 1e-4, 600.0, 150.0
TEMPS = [290.0, 300.0, 310.0, 320.0, 330.0, 340.0]


@pytest.fixture
def fitted_document(tmp_path):
    rows = [([T], ETA0 * float(np.exp(B / (T - T0)))) for T in TEMPS]
    path = write_thermoml(
        tmp_path / "visc.xml",
        [WATER, ETHANOL],
        [
            Dataset(
                components=[1, 2],
                property_name="Viscosity, Pa*s",
                property_group="TransportProp",
                constraints=[
                    ("Pressure, kPa", None, 101.0),
                    ("Mole fraction", 2, 0.3),
                ],
                variables=[Term("Temperature, K")],
                rows=rows,
            )
        ],
    )
    doc = from_thermoml(path)
    rd = resolve(doc, normalize_composition=True)
    iso = rd.filter(R.isobaric() & R.varies("temperature") & R.has_output("viscosity"))
    fit_resolved("vft", iso, per="series").to_datasets(doc, replace=True)
    return doc


def _only_model(doc):
    models = [m for ds in doc.dataset for m in ds.fittedModel]
    assert len(models) == 1, f"expected one fit, got {len(models)}"
    return models[0]


def test_every_symbol_of_the_equation_is_bound(fitted_document):
    model = _only_model(fitted_document)
    assert model.modelEquation, "no equation to bind"
    symbols = {v.symbol for v in model.variable}
    assert symbols == {"T", "eta"}
    roles = {v.symbol: v.role.value for v in model.variable}
    assert roles == {"T": "input", "eta": "output"}


def test_a_binding_names_the_document_s_own_axis(fitted_document):
    """The strongest binding is the dimensionID: unit and quantity then follow
    from the Dimension, and no convention has to be agreed on separately."""
    model = _only_model(fitted_document)
    declared = {
        dim.dimensionID
        for space in fitted_document.stateSpace
        for dim in list(space.inputDimension) + list(space.outputDimension)
    }
    bound = {v.symbol: v.dimensionID for v in model.variable}
    assert bound["T"] in declared
    assert bound["eta"] in declared
    quantities = {v.symbol: v.quantity.value for v in model.variable}
    assert quantities == {"T": "temperature", "eta": "viscosity"}
    units = {v.symbol: v.unit.ucumCode for v in model.variable}
    assert units == {"T": "K", "eta": "Pa.s"}


def test_the_fit_is_reproduced_from_the_document_alone(fitted_document):
    """No registry, no fit code: parse the equation, read the parameters, take
    the input column named by the binding, and the curve comes back."""
    import sympy as sp

    model = _only_model(fitted_document)

    lhs, rhs = model.modelEquation.split("=", 1)
    expr = sp.sympify(rhs)

    values = {p.name: p.value for p in model.parameter}
    inputs = [v for v in model.variable if v.role.value == "input"]
    output = [v for v in model.variable if v.role.value == "output"]
    assert len(inputs) == 1 and len(output) == 1
    assert lhs.strip() == output[0].symbol

    # The input axis the binding names, read straight out of the datapoints.
    dim_id = inputs[0].dimensionID
    measured = [
        (value.value, out.value)
        for ds in fitted_document.dataset
        for series in ds.series
        for point in series.datapoint
        for value in point.inputValue
        if value.dimensionID == dim_id
        for out in point.outputValue
    ]
    assert len(measured) == len(TEMPS)

    free = {s.name for s in expr.free_symbols}
    unknown = free - set(values) - {inputs[0].symbol}
    assert not unknown, f"equation needs {unknown}, which the document does not state"

    fn = sp.lambdify(
        [sp.Symbol(inputs[0].symbol)],
        expr.subs({sp.Symbol(k): v for k, v in values.items()}),
        "numpy",
    )
    for temperature, observed in measured:
        predicted = float(fn(temperature))
        assert predicted == pytest.approx(observed, rel=1e-3), temperature


def _pinned(model):
    return {
        c.appliesTo: c.value
        for c in model.appliesTo
        if c.quantity is not None and c.quantity.value == "mole_fraction"
    }


def test_a_series_fit_pins_the_series_composition(fitted_document):
    assert _pinned(_only_model(fitted_document)) == pytest.approx(
        {"ethanol": 0.3, "water": 0.7}
    )


def test_a_pooled_fit_pins_no_composition(tmp_path):
    """Composition varies across a pooled fit, so nothing is fixed. It used to
    be written as x = 0 for every compound — a fit of a mixture of nothing."""
    rows = [([T], ETA0 * float(np.exp(B / (T - T0)))) for T in TEMPS]
    path = write_thermoml(
        tmp_path / "visc.xml",
        [WATER, ETHANOL],
        [
            Dataset(
                components=[1, 2],
                property_name="Viscosity, Pa*s",
                property_group="TransportProp",
                constraints=[("Pressure, kPa", None, 101.0), ("Mole fraction", 2, 0.3)],
                variables=[Term("Temperature, K")],
                rows=rows,
            )
        ],
    )
    doc = from_thermoml(path)
    rd = resolve(doc, normalize_composition=True)
    iso = rd.filter(R.isobaric() & R.varies("temperature") & R.has_output("viscosity"))
    fit_resolved("vft", iso, per="pooled").to_datasets(doc, replace=True)
    assert _pinned(_only_model(doc)) == {}


@pytest.fixture
def fitted_document_in_mpas(tmp_path):
    """The same viscosity data, but the document keeps it in mPa.s — the unit
    most papers report. The resolver canonicalises to Pa.s before fitting."""
    rows = [([T], ETA0 * float(np.exp(B / (T - T0)))) for T in TEMPS]
    path = write_thermoml(
        tmp_path / "visc.xml",
        [WATER, ETHANOL],
        [
            Dataset(
                components=[1, 2],
                property_name="Viscosity, Pa*s",
                property_group="TransportProp",
                constraints=[("Pressure, kPa", None, 101.0), ("Mole fraction", 2, 0.3)],
                variables=[Term("Temperature, K")],
                rows=rows,
            )
        ],
    )
    doc = from_thermoml(path)
    viscosity = {
        dim.dimensionID
        for space in doc.stateSpace
        for dim in space.outputDimension
        if dim.quantity.value == "viscosity"
    }
    for space in doc.stateSpace:
        for dim in space.outputDimension:
            if dim.dimensionID in viscosity:
                dim.unit.ucumCode = "mPa.s"
                dim.unit.name = "mPa.s"
    for ds in doc.dataset:
        for series in ds.series:
            for point in series.datapoint:
                for value in point.outputValue:
                    if value.dimensionID in viscosity:
                        value.value *= 1000.0
    rd = resolve(doc, normalize_composition=True)
    iso = rd.filter(R.isobaric() & R.varies("temperature") & R.has_output("viscosity"))
    fit_resolved("vft", iso, per="series").to_datasets(doc, replace=True)
    return doc


def test_a_binding_states_the_unit_the_equation_expects(fitted_document_in_mpas):
    """The axis is in mPa.s, the fit ran in Pa.s. The binding keeps the axis
    and states the equation's unit, so a reader knows to convert by 1000."""
    from fairfluids.viz import units

    doc = fitted_document_in_mpas
    model = _only_model(doc)
    eta = next(v for v in model.variable if v.role.value == "output")
    declared = next(
        dim for space in doc.stateSpace for dim in space.outputDimension
        if dim.dimensionID == eta.dimensionID
    )
    assert declared.unit.ucumCode == "mPa.s"
    assert eta.unit.ucumCode == "Pa.s"

    params = {p.name: p.value for p in model.parameter}
    assert params["eta0"] == pytest.approx(ETA0, rel=1e-3)  # Pa.s, not mPa.s

    measured = [
        (value.value, out.value)
        for ds in doc.dataset for series in ds.series for point in series.datapoint
        for value in point.inputValue
        for out in point.outputValue
        if out.dimensionID == eta.dimensionID
    ]
    for temperature, observed in measured:
        predicted = params["eta0"] * np.exp(params["B"] / (temperature - params["T0"]))
        as_equation_unit = units.convert(observed, declared.unit.ucumCode, eta.unit.ucumCode)
        assert predicted == pytest.approx(as_equation_unit, rel=1e-3)


def test_the_plot_puts_points_into_the_equation_unit(fitted_document_in_mpas):
    from fairfluids.viz.fitted import _observed_points

    doc = fitted_document_in_mpas
    ds = next(d for d in doc.dataset if d.fittedModel)
    model = ds.fittedModel[0]
    space = next(s for s in doc.stateSpace if s.stateSpaceID == ds.stateSpaceID)
    _, ys = _observed_points(ds, model, space, "temperature")
    expected = [ETA0 * float(np.exp(B / (T - T0))) for T in TEMPS]
    assert sorted(ys) == pytest.approx(sorted(expected), rel=1e-6)


def test_the_prose_moves_to_the_description(fitted_document):
    """What the parameters mean is documentation, and documentation in the
    equation field is what made the equation unparsable."""
    model = _only_model(fitted_document)
    assert "=" in model.modelEquation
    assert "Vogel" not in (model.modelEquation or "")
    assert "Vogel" in (model.description or "")


def test_the_fit_names_the_series_it_came_from(fitted_document):
    model = _only_model(fitted_document)
    series_ids = {
        series.seriesID for ds in fitted_document.dataset for series in ds.series
    }
    assert model.sourceSeries and set(model.sourceSeries) <= series_ids
