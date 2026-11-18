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
