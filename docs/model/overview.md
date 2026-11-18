# Data model at a glance (v3.3)

A guided overview of the schema in three views: the logical structure, how
measurements are bound to the state space, and the metrology layer. For every
field, enumeration and ontology term, see the [full reference](index.md).

## The idea in one paragraph

Every measurement is one evaluation of a function **f: Rⁿ → Rᵐ**. The inputs are
the intensive state variables (temperature, pressure, composition), the outputs
are the observed properties. A `StateSpace` declares this signature once; a
`Series` (one physical sample) says which inputs are *fixed* for that sample; each
`DataPoint` supplies the inputs that *vary* plus the measured outputs. Everything
that can be referenced — compounds, systems, state spaces, methods, derivations —
is defined **once** at document level and referenced by ID.

## 1. Logical structure

```mermaid
flowchart TB
    doc["<b>FAIRFluidsDocument</b><br/>container, define-once, by ID"]

    subgraph catalogue["Catalogues (defined once)"]
        direction LR
        compound["<b>Compound</b><br/>substance, InChIKey"]
        system["<b>System</b><br/>which compounds"]
        statespace["<b>StateSpace</b><br/>dimensions in → out"]
        method["<b>Method</b><br/>how measured"]
    end

    subgraph dataset["DataSet — one table: 1 system, 1 state space"]
        direction LR
        subgraph series["Series — one physical sample"]
            direction LR
            condition["<b>Condition</b><br/>fixed: T, p, composition"]
            datapoint["<b>DataPoint</b><br/>varying inputs → outputs"]
        end
        fitted["<b>FittedModel</b><br/>fit + covariance"]
    end

    cross["<b>Cross-cutting</b><br/>Citation · Curation · Derivation · ExternalReference"]

    doc --> catalogue
    doc --> dataset
    doc --> cross
    system --> compound
    dataset -. "systemID" .-> system
    dataset -. "stateSpaceID" .-> statespace
    dataset -. "methodID" .-> method
```

Solid arrows are containment; dashed arrows are references by ID.

### Logical relations

| Relation | Key | References | Core attributes |
|---|---|---|---|
| **Document** | `documentID` | contains everything below | `version`, `citation`, `curation` |
| **Compound** | `compoundID` | | `standardInChIKey`, `casNumber`, `smiles`, `molecularWeight`, `charge` |
| **System** | `systemID` | → `Compound` via `Component` (N:M) | `name`, `Component.role` (advisory only) |
| **StateSpace** | `stateSpaceID` | contains `Dimension` | `inputDimension[]`, `outputDimension[]`, at least one of each |
| **Dimension** | `dimensionID` (per StateSpace) | → `Compound` (`appliesTo`, `phaseOf`), → `Method`, → `Derivation` | `quantity`, `unit`, `phase`, `axisIndex`, `referenceState`, `molarBasis`, `uncertaintyComponent[]` |
| **Method** | `methodID` | | `type`, `name`, `parameter[]` |
| **DataSet** | `datasetID` | → `System`, → `StateSpace`, → `Method` | `citation` and `curation` as overrides |
| **Series** | `seriesID` | belongs to one `DataSet` | `phase`, `replicateGroup`, `Preparation`, `SampleStorage` |
| **Condition** | `conditionID` (per Series) | → `Dimension` via `dimensionID` | exactly one of three forms: scalar (`value`, `unit`), `composition`, or `constraint` |
| **Composition** | | contains `CompositionEntry` | `type`, `closure`, `waterBasis` |
| **CompositionEntry** | `compoundID` within a Composition | → `Compound`, → `Dimension` | `value > 0`, `sourceBasis`, `sourceValue` |
| **DataPoint** | `datapointID` (document-wide unique) | belongs to one `Series` | `phaseGroup`, `observedPhase`, `derivationID` |
| **DimensionValue** | | → `Dimension` | `value`, `limitType`, `uncertainty`, `derivationID` |
| **Derivation** | `derivationID` | → `DataPoint`, `Series`, `FittedModel`, `Dimension` | `operationType`, `parameter[]`, `qualityMetric[]` |
| **FittedModel** | `modelID` | → `Series` and `DataPoint` (sources), `Dimension` via `ModelVariable` | `parameter[]` with `covariance` (k², flattened) |

### Cardinalities

```
Document   1─* Compound, System, StateSpace, Method, Derivation, DataSet
System     *─* Compound            (via Component)
DataSet    *─1 System, StateSpace, Method
DataSet    1─* Series, FittedModel
Series     1─* DataPoint, Condition
DataPoint  1─* DimensionValue      (inputValue and outputValue kept apart)
Dimension  1─* DimensionValue, Condition
```

### Rules that shape the structure

- **One method precedence.** `Dimension.methodID` overrides `DataSet.methodID`;
  there are no further override levels.
- **Derivations at three levels.** A `Derivation` can hang on a `Dimension` (a
  whole derived column), a `DataPoint`, or a single `DimensionValue`; the most
  specific reference wins.
- **Absence encodes zero.** In a complete composition, a compound that is not
  listed has fraction 0 and is never written explicitly. Under a non-`COMPLETE`
  `closure`, absence means *unknown* instead.

## 2. How measurements bind to the state space

Every value in a document finds its axis through a `dimensionID`. There are three
places where such a binding can sit, and they never overlap for the same axis:

| Where | What it carries | When |
|---|---|---|
| `Condition.dimensionID` | a fixed scalar (e.g. pressure) | the quantity is constant for the whole Series |
| `CompositionEntry.dimensionID` | a fixed composition fraction | the composition is constant for the whole Series |
| `DimensionValue.dimensionID` | a varying value in a `DataPoint` | the quantity changes from point to point |

The full input vector of a point is therefore assembled by a **pure ID join** —
no matching by quantity, no heuristics.

### Worked example

A density T-scan of choline chloride + water at fixed composition and pressure:

```mermaid
flowchart BT
    subgraph ss["StateSpace"]
        direction LR
        T["<b>T</b><br/>temperature"]
        p["<b>p</b><br/>pressure"]
        xc["<b>x_chcl</b><br/>mole_fraction"]
        xw["<b>x_water</b><br/>mole_fraction"]
        rho["<b>rho</b><br/>density"]
    end

    subgraph s["Series — fixed by the sample"]
        direction LR
        condp["<b>Condition</b><br/>p = 101325 Pa"]
        ec["<b>Entry chcl</b><br/>0.2"]
        ew["<b>Entry water</b><br/>0.8"]
    end

    subgraph dp["DataPoint — varies per point"]
        direction LR
        inT["<b>inputValue</b><br/>T = 293.15 K"]
        outR["<b>outputValue</b><br/>ρ = 1182 kg/m³"]
    end

    condp -- dimensionID --> p
    ec -- dimensionID --> xc
    ew -- dimensionID --> xw
    inT -- dimensionID --> T
    outR -- dimensionID --> rho
```

- The **signature is always complete.** Composition coordinates are declared as
  input dimensions even when the composition is fixed per Series — in v3.3 a
  fixed composition coordinate *is* an input dimension.
- **Fixed XOR varying.** An axis is bound either in the Series (as a `Condition`
  or `CompositionEntry`) or per point (as an `inputValue`), never both. Validator
  rule `SS001` enforces this.
- **A real titration** (composition varying inside one sample lineage) simply
  moves the composition axes from the Series into the `DataPoint` as
  `inputValue`s. The state space does not change.
- **`appliesTo` identifies the compound.** A `mole_fraction` axis carries
  `appliesTo`, so `x_chcl` is unambiguously the fraction of choline chloride.

### Why (T, p, x)?

The Gibbs phase rule gives the number of free intensive variables,
**F = C − P + 2**. For a single-phase mixture of C components, F = C + 1: the
temperature, the pressure and C−1 independent composition fractions. All measured
properties (ρ, η, c_p, μᵢ, …) are derivatives of G(T, p, n), so (T, p, x) is the
natural coordinate set, and the state space declares all of it. Whether a variable
is fixed or scanned is a property of the *experiment* (the Series), not of the
state space.

Two consequences worth knowing:

- **The composition axes are deliberately redundant.** Because Σxᵢ = 1, the last
  fraction carries no new information. The schema nevertheless declares all C axes:
  the signature stays readable without computing anything, and every entry has an
  axis to bind to. The validator checks the sum (`CMP001`). Consumers that fit a
  linear model with an intercept should drop one composition column, otherwise the
  design matrix is rank-deficient (for example by omitting the axis with the highest
  `axisIndex`). A Redlich–Kister equation, written symmetrically in x₁ and x₂,
  profits from having both axes bound through `ModelVariable`.
- **Saturation removes a degree of freedom.** With two coexisting phases, F = C:
  the pressure is no longer independent. This is what the `constraint` form of a
  `Condition` expresses (`quantity = PRESSURE`, `constraint = SATURATION`) — no
  fabricated number.

## 3. Metrology layer

```mermaid
flowchart TB
    users["<b>Dimension · Condition · FittedParameter</b><br/>carry a unit"]
    unit["<b>UnitDefinition</b><br/>ucumCode, canonical"]
    base["<b>BaseUnit[]</b><br/>optional SI decomposition"]
    users --> unit --> base

    subgraph budget["UncertaintyComponent[] — budget per Dimension"]
        direction LR
        pt["<b>POINT</b><br/>repeatability"]
        se["<b>SERIES</b><br/>purity"]
        ds["<b>DATASET</b><br/>calibration"]
    end

    unc["<b>Uncertainty</b><br/>GUM, combined marginal per value"]
    budget -- "combined ≥ quadrature sum" --> unc

    subgraph hosts["Uncertainty is attached to"]
        direction LR
        dv["DimensionValue"]
        cond["Condition"]
        ce["CompositionEntry"]
        fp["FittedParameter"]
    end
    unc --> hosts
```

### Units

`UnitDefinition` is the only unit format. The UCUM code is canonical
(`K`, `Pa.s`, `kg/m3`, `1` for dimensionless). `ucumCode` is deliberately optional,
because the ThermoML ingest keeps an unmappable unit's raw label instead of
discarding it. `BaseUnit[]` is an optional SI decomposition for explicit
dimensional analysis.

A unit normally sits on the **Dimension**; a `DimensionValue` is a bare number and
inherits it. Objects without a Dimension carry their own unit field: `Condition`,
`FittedParameter`, `KeyValue`, `sourceUnit`, and the `*Unit` fields in
`Preparation`.

### Uncertainty budget

The budget is declared **once per Dimension**, not per value. Each
`UncertaintyComponent` has a name (`calibration`, `purity`, `repeatability`) and a
`correlationScope` stating across which values the error is fully correlated:

| Scope | Meaning |
|---|---|
| `POINT` | independent per DataPoint (the noise floor) |
| `SERIES` | shared within one sample, independent between samples |
| `DATASET` | shared by all Series of the dataset, e.g. instrument calibration |

The pair (`name`, `correlationScope`) is the **correlation key**: the same source on
several axes (say, one temperature calibration affecting both ρ and η) is
recognisably one error source. This is the split that GLS covariance assembly and
hierarchical Bayesian models require.

### Uncertainty per value

`Uncertainty` follows the GUM (JCGM 100:2008); without further qualification it is
a standard uncertainty (k = 1). Exactly one magnitude form is allowed: `value`,
`relativeValue` (for relatively reported figures), or the pair
`lowerValue`/`upperValue` (asymmetric). `EXPANDED_UNCERTAINTY` needs a
`coverageFactor`; confidence and credible intervals need a `coverageProbability`.

It is attached to `DimensionValue`, `Condition`, `CompositionEntry` and
`FittedParameter` (the marginal error; the joint correlation lives in
`FittedModel.covariance`). When both levels are given, the combined per-value
uncertainty should be at least the quadrature sum of the applicable budget
components (validator rule `UNC004`).

Two fields on `DimensionValue` concern the quality of a figure rather than its
uncertainty: `limitType` (censored values such as "solubility < x") and
`reportedDigits` (the precision as reported, for faithful round trips).
