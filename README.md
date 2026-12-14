# FAIRFluids 1.0

A focused, FAIR data model for **thermophysical property data of fluid systems at
thermodynamic equilibrium** — pure substances and mixtures, including phase-
separated (VLE/LLE/SLE) states — plus the tooling around it: ThermoML ingest,
tidy visualization, JSON-LD/QUDT semantics, and a frequentist + Bayesian analysis
stack.

The schema itself is generated from a single Markdown spec
([`specifications/model.md`](specifications/model.md)) with
[md-models](https://fairchemistry.github.io/md-models/) into
[`src/fairfluids/core/lib.py`](src/fairfluids/core/lib.py).

## Versions

The schema and the `fairfluids` package share one version line. 1.0 is the
first release of this schema; it is **not compatible with FAIRFluids 0.x**, the
version of the first publication (J. Chem. Eng. Data 2026; tag `jced-2026`,
last 0.x state tag `v0.1.0`).
Readers refuse 0.x documents; they are re-ingested from their source. The
schema went through unreleased drafts numbered 3.0–3.4 on the way, and
documents of the drafts 3.3 and 3.4 read as 1.0
([`core/version.py`](src/fairfluids/core/version.py)).

Every document records both versions:

| Field | Holds |
|---|---|
| `version` | The schema version it conforms to, e.g. `1.0`. |
| `curation.tool`, `curation.toolVersion` | The software that wrote it, e.g. `fairfluids.ingest.thermoml` `1.0.0`. |

## Pipeline

```
ThermoML XML ──ingest──▶ FAIRFluidsDocument ──viz──▶ tidy DataFrame / plots
                 (1.0, JSON-LD)          │
                                         ├──semantics──▶ QUDT/schema.org @context
                                         └──analysis──▶ fits ──▶ DataSet.fittedModel
                                                       (LS + Bayesian)
```

Everything ships as one installable package, `fairfluids`, under `src/`:

| Subpackage | Role |
|---|---|
| [`fairfluids.core`](src/fairfluids/core) | The generated FAIRFluids 1.0 schema (`FAIRFluidsDocument`). |
| [`fairfluids.ingest`](src/fairfluids/ingest) | `ingest.thermoml`: ThermoML XML → `FAIRFluidsDocument`. |
| [`fairfluids.validation`](src/fairfluids/validation) | Semantic validator (L1–L7) over the serialized document. |
| [`fairfluids.viz`](src/fairfluids/viz) | `to_dataframe`, `plot_property`, UCUM unit conversion, JSON-LD compaction. |
| [`fairfluids.semantics`](src/fairfluids/semantics) | QUDT crosswalk + `@context` binding + verification (`verify_qudt`). |
| [`fairfluids.analysis`](src/fairfluids/analysis) | Symbolic models, least-squares + Bayesian fits → `FittedModel`. See [`analysis/README.md`](src/fairfluids/analysis/README.md). |
| [`fairfluids.export`](src/fairfluids/export) | RO-Crate / `.eln` export and eLabFTW upload. |
| [`fairfluids.enrichment`](src/fairfluids/enrichment) | Compound identity lookup (PubChem, formula parsing). |

## Install

The project is installable with [uv](https://docs.astral.sh/uv/) (or plain pip).
Dependencies are split into extras so the base install stays light (no
SciPy/NumPyro just to read a document).

### uv

```bash
uv venv                       # create .venv
uv pip install -e .           # core: schema + ingest + tidy dataframes + units
uv pip install -e ".[viz]"    # + matplotlib plotting
uv pip install -e ".[analysis]"   # + least-squares fitting (scipy, sympy)
uv pip install -e ".[bayesian]"   # + NumPyro/JAX/ArviZ (implies analysis + viz)
uv pip install -e ".[all]"    # everything
```

Run a one-off without installing into the environment:

```bash
uv run fairfluids validate examples/synthetic_water_urea_density.json
uv run --extra bayesian python -c "from fairfluids import analysis"
```

### pip

```bash
pip install -r requirements.txt            # non-Bayesian extras
pip install -r requirements-bayesian.txt   # everything incl. NumPyro/JAX
```

### Extras

| Extra | Adds | For |
|---|---|---|
| `viz` | matplotlib | `viz.plot_property`, `analysis.bayesian.plots` |
| `semantics` | rdflib | QUDT generation/verification (`semantics.gen_units`, `verify_qudt`) |
| `analysis` | scipy, sympy | frequentist model fits |
| `bayesian` | jax, numpyro, arviz, arviz-plots (+ analysis, viz) | NUTS inference + diagnostics |
| `all` | all of the above | — |

## Quickstart

```python
from fairfluids import analysis, validate, viz
from fairfluids.ingest.thermoml import from_thermoml

doc = from_thermoml("paper.xml")            # ThermoML -> FAIRFluidsDocument (1.0)
report = validate(doc)                       # semantic check (L1-L7)

df = viz.to_dataframe(doc)                   # tidy, one row per DataPoint
viz.plot_property(doc, y="viscosity", x="temperature", x_unit="Cel")

stack = analysis.fit_documents("vft", doc, property_type="viscosity")
stack.to_document(doc, coverage_probability=0.95)   # attach FittedModels
```

## CLI

```bash
fairfluids ingest thermoml paper.xml -o doc.json   # ThermoML -> JSON-LD
fairfluids ingest csv table.xlsx -o doc.json        # spreadsheet -> JSON-LD
fairfluids template -p density,viscosity -c water,glycerol   # fillable workbook
fairfluids validate doc.json                        # exits 1 on ERROR -> CI gate
fairfluids info doc.json                            # counts and identifiers
fairfluids export rocrate doc.json -o doc.eln       # ELN RO-Crate
```

`fairfluids validate` returns a non-zero exit code when the document has
ERROR-level issues, so it works directly as a CI or pre-commit gate.

## Spreadsheets

Two ways in, both landing in the same engine — see
[`docs/tabular-ingest.md`](docs/tabular-ingest.md).

**Hand out a template.** The units are in the headers, the components are fixed
up front, and every cell rejects non-numeric input, so the usual entry mistakes
cannot be made:

```bash
fairfluids template -p density,viscosity -c water,glycerol -o study.xlsx
# ...the lab fills it in...
fairfluids ingest csv study.xlsx -o document.json     # no mapping file needed
```

**Map an existing table.** Describe what its columns mean once, in YAML:

```bash
fairfluids ingest csv legacy.csv --scaffold -o mapping.yaml   # a draft to correct
fairfluids ingest csv legacy.csv -m mapping.yaml -o document.json
```

Rows that differ in composition become separate `Series` automatically — each
prepared mixture is its own sample. Numbers are copied from cells verbatim; the
mapping supplies the meaning and nothing in between interprets a value.

## PDFs

`fairfluids.mcp` extracts papers with MinerU plus an LLM, exposed as an MCP
server — see [`docs/pdf-extraction.md`](docs/pdf-extraction.md). The model
decides *meaning* (which table, what a column is, what `x1 = 0.25` in a header
means); code moves the *data*. A measurement is never retyped by a model, every
non-tabular fact must carry a verbatim quote that is checked against the parsed
text — numbers included — and the assembled document goes through the validator,
a numeric round trip against the parsed cells, and offline identity checks before
anyone trusts it. Nothing is promoted past `reviewStatus: unreviewed` without a
human.

An article and its supporting information are one paper in two files, and the
measurements are usually in the second. Both go into the same workspace as
separate sources, sharing one citation and one set of compounds while each keeps
its own text, tables and content hash:

```python
ingest_pdf("paper.pdf",    name="wang2024")                 # source "paper"
ingest_pdf("paper_si.pdf", name="wang2024", source="si")    # source "si"
```

## Notebooks

[`notebooks/thermoml_ingest_demo.ipynb`](notebooks/thermoml_ingest_demo.ipynb)
walks ingest → tidy table → plots → JSON-LD size/compaction → QUDT binding +
verification → unit conversion → least-squares & Bayesian fits.

[`notebooks/statespace_pipeline_demo.ipynb`](notebooks/statespace_pipeline_demo.ipynb)
covers the StateSpace-native path: `resolve` → regime selectors → `fit_resolved`
and `BayesianDataset.from_resolved` (VFT, η(T,x), posterior/corner plots).

## Repository layout

```
src/fairfluids/     the installable package (core, ingest, validation, viz, …)
tests/              pytest suite
examples/           synthetic example documents + their ThermoML source (scripts/make_examples.py)
specifications/     the Markdown spec that generates the schema
scripts/            maintenance tooling (schema sync check, figures)
docs/               design docs (validator architecture, best practices)
notebooks/          marimo authoring app + Jupyter demos
fairfluids-neo4j/   separate distribution: knowledge-graph loader
```

## Schema regeneration

`src/fairfluids/core/lib.py` is generated — do not edit by hand. After changing
the spec:

```bash
uv pip install -e ".[schema]"                  # the pinned generator, mdmodels-core
python scripts/check_schema_sync.py --write
```

CI runs `python scripts/check_schema_sync.py` to verify the committed schema
still matches the spec. The script sorts the JSON-LD `@context` blocks, which
the generator emits in non-deterministic order, so regenerating an unchanged
spec changes nothing.
