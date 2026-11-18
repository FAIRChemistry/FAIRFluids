# FAIRFluids — old vs. new data model

*Internal working document. Comparison of the old FAIRFluids structure (v3.1,
`Fluid`/`Measurement`) with the new state-space model (v3.3, `core/lib.py`):
advantages, coverage, gaps, possible extensions, comparison with ThermoML,
database integration.*

---

## 1. Overview of the two models

### Old (v3.1) — "Fluid + flat measurements"

```
FAIRFluidsDocument
├── Citation, Compound[]
└── Fluid[]
    ├── compounds[]                 (references)
    ├── property[]   = Property{ properties: Properties(enum), unit }
    ├── parameter[]  = Parameter{ parameters: Parameters(enum), unit, associated_compounds }
    └── sample = Sample{ measurement[] }
        └── Measurement{ propertyValue[], parameterValue[], method, source_doi }
```

- One `Fluid` = one system. Properties and parameters are created as definitions
  and filled with values per `Measurement`.
- **Composition** sits in every measurement as a `ParameterValue` with
  `Parameters.MOLE_FRACTION` + `parameterID = <compound>`.
- **Vocabulary** is fixed by two closed enums (`Properties`, `Parameters`); the
  unit is a `UnitDefinition` with SI decomposition.

### New (v3.2) — "State space + sample lineage"

```
FAIRFluidsDocument                        (JSON-LD: @id/@type/@context)
├── Citation, Curation, Compound[], ExternalReference[]
├── System[]        = membership (which compounds), define-once
├── StateSpace[]    = f: R^n → R^m  (inputDimension[], outputDimension[])
│   └── Dimension{ quantity: QuantityKind, unit(UCUM), appliesTo, phase,
│                  referenceState, domain, methodID, axisIndex }
├── Method[]        = { type: MethodType, name, description, software }
└── DataSet[]
    ├── systemID, stateSpaceID, methodID   (references)
    ├── Series[]     = ONE sample lineage (one preparation)
    │   ├── condition[] = fixed quantities (incl. composition)
    │   ├── preparation, sampleStorage, phase
    │   └── DataPoint[]{ inputValue[], outputValue[], phaseGroup,
    │                    observedPhase, derivation }
    └── FittedModel[] = embedded correlations (analysis layer)
```

Core idea: **every measurement is a function evaluation** `f(state) = properties`.
The `StateSpace` declares the signature explicitly; `Series.condition` says what is
*fixed*, `DataPoint.inputValue` what *varies*.

---

## 2. What the new model does better

| Topic | Old (v3.1) | New (v3.2) |
|---|---|---|
| **State space** | implicit; T/P/x are equal-ranking "parameters" per measurement | **explicit** as `StateSpace` (n inputs → m outputs), ordered by `axisIndex` → directly an ML feature/label schema |
| **Fixed vs. varying** | not distinguishable (everything sits per measurement) | structural: `condition` (fixed) vs. `inputValue` (varying) → the **regime** (isobaric/isothermal) falls out of the model |
| **Sample identity** | one flat `Measurement` list per fluid | **`Series` = one sample lineage** (one preparation, one storage history) → natural ML grouping & provenance |
| **Composition** | `ParameterValue` rows, zeros sometimes explicit | `Composition`/`CompositionEntry` with "absence = 0", sum = 1, exactly one form; or scalar via `appliesTo` |
| **Uncertainty** | flat (`uncertainty`, `UncertaintyEvaluation`) | **GUM `Uncertainty`**: type (standard/expanded/credible/…), `coverageFactor`, `coverageProbability`, `degreesOfFreedom`, asymmetric |
| **Derived values** | not marked as such | **`Derivation`** — non-primary points carry their origin (fit/inference/aggregation + sources) |
| **Fits** | flat `FittedModel` | first-class: `parameter` with GUM `Uncertainty`, **`covariance`**, `appliesTo` (composition), `domain`, `qualityMetric`, `operationType` |
| **Phases (VLE/LLE/SLE)** | barely expressible | `phase`/`phaseOf` per dimension, **`phaseGroup`** couples the coexisting phases of one equilibrium |
| **Censored values** | — | `limitType` (`upper/lower_bound`) for "solubility < x" |
| **Reported precision** | — | `reportedDigits` → lossless round trip |
| **Linked data** | — | **JSON-LD** (`@id`/`@type`/`@context`), term binding to QUDT/schema.org |
| **Provenance of the record** | — | `Curation` (who/with what/from what, `extractionMethod`, `reviewStatus`, `confidence`) |
| **Units vocabulary** | SI decomposition | **UCUM** (`ucumCode`) — canonical, machine-resolvable (→ QUDT) |
| **External linking** | — | `ExternalReference` (EnzymeML, ChEBI, PubChem, spectral data …) |

The practical gain runs through the entire stack (this repo): regime selectors,
`resolve()`, `fit_resolved`, `from_resolved`, multi-feature fits (η(T,x)) — all
of this is only possible **because the structure carries the semantics** instead
of hiding it in column names.

---

## 3. What is covered — and what is not

### Covered (scope)

- Thermophysical **equilibrium** properties of pure substances and mixtures
  (density, viscosity, conductivity, heat capacity, …).
- Phase-separated equilibria (VLE/LLE/SLE) via `phase`/`phaseGroup`.
- Composition as a state coordinate (scan over x).
- Embedded empirical correlations **of the document's own data** (`FittedModel`),
  including Bayesian posteriors.
- Complete provenance (Citation, Curation, Method, Derivation).

### Deliberately *not* covered (→ external reference)

- **Time-resolved / kinetic** data → EnzymeML / STRENDA (no time axis).
- **Spectra** (UV/VIS, IR, NMR) → dedicated spectral model.
- **Foreign model parameters** (PC-SAFT, COSMO-RS, force fields) → model repositories.
- **Full phase-diagram topology** (binodals, critical points, tie-line
  construction) → dedicated phase-equilibrium model; what is stored are the
  *measured* coexisting points, not the derived topology.
- **Reaction/process data**.
- **Process-state compositions** — ThermoML's `Initial/Final … of solute`
  (initial/final mole fraction, mass fraction, molality of a solute) describe a
  mixing/reaction end point, **not** the equilibrium composition. By default the
  ingest discards such records **with a warning** (instead of silently reading
  them as an ordinary fraction through the substring fallback). Anyone who wants
  to resolve them anyway — best effort, on their underlying basis — calls the
  builder with `resolve_nonequilibrium_composition=True`.

This boundary is deliberate ("minimal core, links for the rest") — it keeps the
model small and composable.

---

## 4. Current gaps / limitations (implementation)

Stated honestly, so that further development knows where to start:

1. **`QuantityKind` is a closed enum** (90 quantities, v3.3.2). New quantities
   require a spec change + md-models regeneration. ThermoML has hundreds of
   `ePropName` values — of the 11,923-file reference corpus, v3.3.2 nevertheless
   covers **all 105 names that occur** (v3.3: 76).
   The substring fallback in `vocab.quantity_for` *must not* fill the gap: it
   discards words, and when those words change the quantity, the label is wrong
   rather than missing ("Molar conductivity" ≠ conductivity). Since v3.3.1 it
   blocks exactly such names, which means a missing quantity costs the column —
   and that is precisely what made the gap measurable that v3.3.2 closed. For new
   sources the mechanism stays the same: an unknown name is discarded, never
   absorbed.
2. **`MethodType` is coarse** (5 values) + free-text `name`. No controlled method
   vocabulary like ThermoML's `eMethodName`.
3. **Composition resolution** (improved): mole_fraction is canonical, with
   mixed-basis conversion (molality + solvent fractions **as well as** mixed
   mole-fraction/mass-fraction statements per component, exact for ≤1 open
   component), a `closure` marker for intentionally incomplete compositions and a
   drop for the unresolvable. Pure mass fractions with ≥2 missing components are
   **no longer** normalized into an apparently complete composition, but dropped
   as `under_determined` (no fabrication). *Amount-per-mass* bases are covered as
   well: `Ratio of amount of solute to mass of solution` (mol/kg solution, pure or
   mixed with mole fraction, |U|≤1) and `Solvent: Ratio of amount of component to
   mass of solvent`. An archive-wide survey of combinations (11,923 files, 61,395
   composition blocks, 74 basis combinations) shows ~96 % resolved correctly **or**
   correctly discarded. What remains open is a **physical** limit (not a code
   problem): density-dependent bases (volume fraction, molarity, mass-per-volume,
   ~3.3 %) need component densities that the offline pipeline does not have — a
   density source is the only lever for these.
4. ~~No hard semantic validation~~ **done:** the `validation/` package enforces
   L1–L7 (reference integrity, composition sum, `appliesTo`, condition XOR
   varying, `phaseGroup` coherence, GUM, provenance, QUDT/DOI form). See
   `validator-architecture.md`. Still open: only the SHACL/RDF backend.
5. **No identity resolution across documents**: the same substance in two
   documents = two `Compound` objects; joining only via InChIKey (manual).
6. **No persistence/database layer** (see §7).
7. **Ingest StateSpace dedup**: one StateSpace per DataSet (no sharing of
   identical signatures) — functionally correct, but not optimal for "many
   datasets share one feature schema".
8. **`referenceState`** is filled for excess quantities (ideal-mixture
   reference); `Domain` remains unfilled by the ingest.

---

## 5. Where it (still) lags behind ThermoML

ThermoML is a mature IUPAC/NIST standard; the new model is younger and
deliberately leaner. Concretely, it lags here:

| Dimension | ThermoML | FAIRFluids v3.2 |
|---|---|---|
| **Property vocabulary** | hundreds of standardized `ePropName` values | 90 `QuantityKind` (v3.3.2; covers the reference corpus completely) |
| **Method vocabulary** | extensive `eMethodName`/`ePredictionType` | 5 `MethodType` + free text |
| **Uncertainty typing** | per value: combined/expanded/std, confidence | GUM `Uncertainty` (good), but the ingest only fills standard/expanded |
| **Equation/correlation library** | `sEqName` + named parameter sets | own `FittedModel` (only *own* fits, no standard equation IDs) |
| **Sample/purity detail** | very granular (source, purity analysis, batch) | `Preparation`/`ComponentPurity` present, but less standardized |
| **Ecosystem** | NIST/TRC archive, validation tools, guide documentation, broad adoption | young, no official archive/tooling, small user base |
| **Governance** | IUPAC standard with a versioning process | project-driven |

**Conversely**, v3.2 is *ahead* where ThermoML is weak: explicit state-space
semantics (ML-ready), sample lineage, JSON-LD/linked data, first-class Bayesian
fits, a clean fixed/varying separation. The pragmatic path is to ingest ThermoML
**with little loss** (which this repo does) and to mirror the rich ThermoML
semantics step by step in QUDT/`QuantityKind`.

---

## 6. Possible extensions

**Vocabulary & semantics**
- Align `QuantityKind` fully with QUDT `quantitykind` (the basis is in
  `semantics/qudt.py`); extend via term annotations in the Markdown.
- Controlled method vocabulary (ThermoML `eMethodName` → `Method`).
- Standard equation library (VFT/Antoine/Redlich-Kister …) with stable IDs.

**Model**
- Fill `referenceState`/`domain` during ingest.
- StateSpace dedup (signature-based) → shared feature schema.
- Richer `ComponentPurity`/`Preparation` from ThermoML.

**Analysis / ML**
- Feature-store export (`resolve().to_ml()` → parquet/tensor) with a stable
  column specification; the state space as an **active sampling domain** (design
  of experiments / active learning — the `domain` per dimension is the natural
  search-space definition).
- Covariance-driven uncertainty propagation for derived quantities.

**Interoperability**
- EnzymeML coupling via `ExternalReference` (medium ↔ enzyme kinetics).
- Model-repository links (PC-SAFT parameters).

---

## 7. Database integration / persistence (potential)

The model is **well prepared** for persistence, because it uses *define-once +
reference-by-ID* and is JSON-LD capable. Three realistic routes:

1. **Relational (SQL).** The objects map almost 1:1 to tables:
   `compound`, `system`, `system_component`, `state_space`, `dimension`,
   `dataset`, `series`, `condition`, `datapoint`, `dimension_value`,
   `fitted_model`, `fitted_parameter`. `DataPoint`/`DimensionValue` is the
   **fact table** (narrow, many rows) → ideal for OLAP/feature queries.
   `documentID` namespaces the local IDs on merge. InChIKey is the global join
   key for `compound`.

2. **Property graph (Neo4j).** Nodes = Compound/System/Series/DataPoint/…,
   edges = the ID references. The schema's `@type:@id` fields are effectively
   edges already. Good for "which Series share substance X and regime Y".

3. **Triple store (RDF/SPARQL).** JSON-LD → RDF directly. With the
   QUDT/schema.org `@context` (see `semantics/`), quantities/units/compounds
   become resolvable IRIs → federated queries across several FAIR datasets and
   external vocabularies (ChEBI/PubChem/QUDT). The price (context overhead) is
   manageable through root hoisting (`viz.compact_jsonld`).

**Recommendation:** SQL as the operational source of truth (fast feature/regime
queries, validation before insert), plus an optional RDF export for
publication/federation. The `resolve()` layer of this repo is already the
natural ETL stage document → normalized facts.

---

## 8. Conclusion (for myself)

The new model trades ThermoML's *vocabulary richness & ecosystem* for
*structural clarity, ML-readiness and linked data*. For the own use case
(fitting, uncertainty, pipelines, ML) this is the right trade. **Semantic
validation (b)** is now implemented (`validation/`, L1–L7) and has been driven
over the NIST ThermoML archive (11,923 files) — it was the prerequisite for
trusting the data. What remains open is **(a) vocabulary alignment to
QUDT/ThermoML** (the crosswalk covers the core quantities, `EXT002` makes gaps
transparent) and **(c) a persistence layer** — both additive projects.
