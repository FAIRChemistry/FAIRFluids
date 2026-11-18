# `analysis` — fitting thermophysical models

Fit property models (Arrhenius, VFT, Litovitz, density polynomials, …) to measured
data in a `FAIRFluidsDocument` and write the results back as first-class
[`FittedModel`](../src/fairfluids/core/lib.py) objects — with GUM uncertainties, an
`operationType`, the fitted `fittedQuantity`, a validity `domain`, `qualityMetric`
key/values, and `appliesTo` conditions pinning the fitted composition.

Two backends share **one** definition of each model:

- **Frequentist** — SciPy `curve_fit` (`analysis.fit_documents` / `fit_model`).
- **Bayesian** — NumPyro NUTS (`analysis.bayesian`, needs the `[bayesian]` extra).

Because both compile the *same* symbolic `mean_expr`, the two paths can never
describe a model differently.

## Layers

```
models/      one sympy SymbolicModel per property = single source of truth
             (store/*.json + registry + resolvers + numpy/JAX compile)
fit/         least_squares (SciPy) + derived-quantity error propagation
             (+ mcmc.py NUTS backend, lazy — needs numpyro)
regression/  model-agnostic engine: group -> fit -> ParameterStack
extract.py   schema seam IN:  FAIRFluidsDocument -> tidy analysis DataFrame
             (regression/result.py, bayesian/writeback.py = seam OUT)
fluids.py    declarative fluid-system row selectors (system/contains/ratio/where)
bayesian/    NumPyro/NUTS: dataset -> fit_groups -> BayesianFit -> writeback
             (+ diagnostics, prediction, model comparison, plots)
```

Everything except the two schema seams is format-neutral — it operates on a
DataFrame and on `SymbolicModel`s, not on the schema.

## Schema seams

Only two files touch `core.lib`:

- **`extract.py`** (`extract_property_dataframe`) walks datasets → series →
  datapoints and produces one row per measurement with columns `temperature`,
  `<property>_value`, `<property>_uncertainty`, `source_doi`, `fluid_compounds`,
  `mole_fractions`, `mole_fraction_<compound>`, `measurement_id`. It uses the v3.2
  explicit composition (`appliesTo`) and completes the one implied component of a
  binary/ternary as `1 − Σ(reported)`.
- **`regression/result.py`** and **`bayesian/writeback.py`** map fit results onto
  `FittedModel` (frequentist: expanded Student-t `Uncertainty`; Bayesian:
  `credible_interval` `Uncertainty` from posterior quantiles), appended to
  `DataSet.fittedModel`.
- **`bindings.py`** (v3.3, D12) states what a written fit's symbols mean, so a
  reader does not need the registry that produced it. `modelEquation` holds the
  equation itself (`eta = exp(ln_eta0 + B/(T - T0))`) with the prose in
  `description`; `variable[]` binds each symbol to the dataset's own axis by
  `dimensionID`, or to a quantity and unit where no axis applies.
  `FittedParameter.appliesToSeries` names the series a per-series fit belongs
  to, and `sourceSeries` lists every series a pooled one consumed.
  `bayesian.writeback.save_posterior_samples` writes the draws to netCDF and
  returns the mapping `fit_to_fitted_models(..., posterior_samples=...)` turns
  into a `POSTERIOR_SAMPLES` `externalReference` — a credible interval is a
  summary, and only the draws reproduce it. `tests/test_fitted_model_bindings.py`
  evaluates a VFT fit from a document with nothing else loaded.

## Usage

### Frequentist

```python
from fairfluids.ingest.thermoml import from_thermoml
from fairfluids import analysis

doc   = from_thermoml("paper.xml")
stack = analysis.fit_documents("vft", doc, property_type="viscosity")

stack.to_dataframe()                       # one row per (doi, composition) fit
stack.to_document(doc, coverage_probability=0.95)   # -> doc.dataset[0].fittedModel
```

Fit a bespoke model ad hoc (no global registration):

```python
from fairfluids.analysis.models import define_model
m = define_model("my_vft", property="viscosity",
                 expr="exp(A + B/(T - T0))", features=["T"],
                 p0={"A": -4, "B": 600, "T0": 150})
analysis.fit_documents(m, doc, property_type="viscosity")
```

Select which rows to fit with the `fluids` selector algebra:

```python
from fairfluids.analysis import fluids as flu
df = analysis.extract_property_dataframe(doc, "density")
df = df[flu.system("glycerol", "water").ratio(glycerol=1, water=2)(df)]
```

### Bayesian (`[bayesian]` extra)

```python
import fairfluids.analysis.bayesian as bay
bay.enable_x64()
from fairfluids.analysis.bayesian import BayesianDataset, get_model, fit_groups, plots
from fairfluids.analysis.bayesian.priors import Normal

ds = BayesianDataset.from_documents([doc], property="viscosity",
        features=("temperature",), group_by=("source_doi", "mole_fraction_water"))
model = get_model("arrhenius").set_priors(logA=Normal(-15, 5), Ea=Normal(18000, 10000))
fit   = fit_groups(ds, [model], num_warmup=1000, num_samples=1000, num_chains=4)

fit.diagnostics()                          # R-hat / ESS / divergences per parameter
plots.plot_posterior_predictive(fit, model, group_id=0)
fit.to_document(doc, coverage_probability=0.9)   # posterior -> FittedModel

# Keep the draws the credible intervals summarise, and point the document at them.
from fairfluids.analysis.bayesian.writeback import (
    fit_to_datasets, save_posterior_samples,
)
locations = save_posterior_samples(fit, "posterior/")
fit_to_datasets(doc, fit, posterior_samples=locations)
```

The base `from fairfluids import analysis` never pulls in NumPyro; the Bayesian stack loads only
via `analysis.get_bayesian()` or an explicit `import fairfluids.analysis.bayesian`.

## Built-in models

`analysis.list_models()` → `arrhenius`, `extended_arrhenius`, `vft`, `litovitz`,
`litovitz_extended`, and five density variants (`density_exp_poly` and
data-anchored `t0` / `mean_centered` / `degC_anchored` forms). Models live as
plain JSON under [`models/store/`](models/store) in the same
`{"models": [...]}` shape a user would author by hand.

## Status

Fully ported and tested: models, least-squares, regression, extraction,
writeback, `fluids`, and the complete Bayesian stack (dataset, inference,
prediction, comparison, workflow, **plots**). The plotting layer's shared color/
marker helpers now live in [`viz.plot_style`](../viz/plot_style.py).
