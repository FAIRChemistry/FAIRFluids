"""Regression fits are object-driven: ``fit_model`` / ``fit_documents`` accept a
``SymbolicModel`` instance directly, without registering it, and the resulting
``FitResult`` carries its spec so writeback needs no registry lookup.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import sympy as sp

from fairfluids.analysis import models as fm
from fairfluids.analysis import regression as reg
from fairfluids.analysis.models.registry import registry as sym_registry
from fairfluids.analysis.regression import stack_from_results

ADHOC = "adhoc_arrhenius_object_fit_test"
R_GAS = 8.314462618


def _adhoc_model():
    """An unregistered Arrhenius SymbolicModel: ln(eta) = A + B / T."""
    T, A, B = sp.symbols("T A B")
    model = fm.define_model(
        ADHOC,
        property="viscosity",
        expr=sp.exp(A + B / T),
        features=["T"],
        p0={"A": -10.0, "B": 2000.0},
        log_observation=True,
        register=False,
        description="ln(eta) = A + B/T (ad hoc)",
    )
    assert ADHOC not in sym_registry.names()
    assert ADHOC not in reg.list_models()
    return model


def _synthetic_frame(n_groups: int = 2, n_per: int = 8) -> pd.DataFrame:
    rows = []
    rng = np.random.default_rng(0)
    for gi in range(n_groups):
        A, B = -10.0 - gi, 2000.0 + 300.0 * gi
        T = np.linspace(280.0, 350.0, n_per)
        eta = np.exp(A + B / T) * np.exp(rng.normal(0.0, 0.02, n_per))
        for t, e in zip(T, eta):
            rows.append(
                {
                    "temperature": t,
                    "viscosity_value": e,
                    "source_doi": f"10.x/{gi}",
                    "mole_fractions": [0.3 + 0.1 * gi, 0.7 - 0.1 * gi],
                    "fluid_compounds": ["glycerol", "water"],
                }
            )
    return pd.DataFrame(rows)


def test_fit_model_accepts_unregistered_object():
    model = _adhoc_model()
    df = _synthetic_frame()
    stack = reg.fit_model(model, df, value_col="viscosity_value", min_points=4)
    assert len(stack) == 2
    # every result carries the spec it was produced from
    for res in stack:
        assert res.model_name == ADHOC
        assert res.spec is not None and res.spec.name == ADHOC
        assert res.value("A") is not None and res.value("B") is not None


def test_writeback_uses_result_spec_not_registry():
    model = _adhoc_model()
    df = _synthetic_frame()
    stack = reg.fit_model(model, df, value_col="viscosity_value", min_points=4)
    fitted = stack.to_fitted_models(coverage_probability=0.95)
    assert fitted, "no FittedModels produced"
    # the model equation comes from the spec on the result — a registry lookup
    # would have failed for this unregistered model
    assert all(fmodel.model_name == ADHOC for fmodel in fitted)
    assert any("ad hoc" in (fmodel.model_equation or "") for fmodel in fitted)


def test_mixing_store_model_and_object_in_one_stack():
    model = _adhoc_model()
    df = _synthetic_frame()
    adhoc_stack = reg.fit_model(model, df, value_col="viscosity_value", min_points=4)
    store_stack = reg.fit_model("arrhenius", df, value_col="viscosity_value", min_points=4)

    combined = stack_from_results(list(adhoc_stack.results) + list(store_stack.results))
    models = set(combined.to_dataframe()["model_name"].unique())
    assert {ADHOC, "arrhenius"} <= models
    # writeback of the mixed stack still succeeds end to end
    assert len(combined.to_fitted_models()) == len(combined)


def test_string_path_is_backward_compatible():
    df = _synthetic_frame()
    stack = reg.fit_model("arrhenius", df, value_col="viscosity_value", min_points=4)
    assert len(stack) == 2
    for res in stack:
        assert res.model_name == "arrhenius"
        assert res.spec is not None
