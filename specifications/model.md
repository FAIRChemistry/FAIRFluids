---
repo: "https://github.com/FAIRChemistry/FAIRFluids/"
prefix: "fairfluids"
prefixes:
  qudt: http://qudt.org/schema/qudt/
  quantitykind: http://qudt.org/vocab/quantitykind/
  unit: http://qudt.org/vocab/unit/
  schema: https://schema.org/
  prov: http://www.w3.org/ns/prov#
---

# FAIRFluids

A focused data model for **thermophysical property data of fluid systems
at thermodynamic equilibrium** — pure substances and mixtures, including
phase-separated (VLE / LLE / SLE) equilibrium states.

## Design principles

1. **Equilibrium-only.** Every data point is a settled thermodynamic
   state. There is no time axis, no relaxation, no reaction progress.
   Time-resolved data belongs in EnzymeML or a dedicated kinetics model,
   linked via `externalReference`.

2. **State as a function evaluation.** Each measurement realizes a
   function f: R^n → R^m, where the n inputs form the state
   (temperature, pressure, composition) and the m outputs are the
   observed properties. The `StateSpace` declares this signature
   explicitly — composition coordinates included, also when they are
   fixed per series — so the signature is complete and ML consumers and
   knowledge graphs assemble input vectors by pure ID join, with no
   heuristics.

3. **One sample lineage, one Series per dataset.** A `Series` groups
   the measurements of one dataset made on a single continuous physical
   sample: one preparation and one storage history, optionally modified
   in situ (e.g. stepwise titration in the same vessel). This is the unit
   of provenance and the natural ML grouping. The sample itself is a
   document-level `Sample`, referenced by `Series.sampleID`, so that
   series in different datasets can state that they measured the same
   batch. Composition coordinates are
   always declared as input dimensions of the state space; a series with
   fixed composition binds them through its `condition` (entry-level
   `dimensionID`), and only composition that genuinely varies in situ
   within the same sample lineage supplies per-point input values.
   Preparing a fresh sample always starts a new Series.

   Fluid identity (a unique `System` + composition + phase, e.g. for a
   canonical ML key or a knowledge-graph node) is a *derived projection*
   over Series, computed by consumers — not stored identity. The schema
   keeps composition as a state coordinate so that composition-dependent
   analysis (property vs. mole fraction) needs no cross-object joins in
   the tidy view; the "unique fluid" view is reconstructed on demand.

4. **Identity is explicit and total.** Every object that can be
   referenced has a typed identifier. Every reference resolves to
   exactly one target. No positional coupling, no implicit matching.

5. **No ambiguity by construction.** Where two encodings could express
   the same fact, the schema permits exactly one and a validator
   enforces it. In a COMPLETE composition, absence encodes zero: a
   compound not listed has fraction 0 and is never written explicitly
   (under a non-COMPLETE `closure`, absence means *unknown* — see
   CompositionClosure). Only what is actually present in the fluid is
   serialized — ThermoML-style padding of a mixture with zero-fraction
   constituents is dropped at ingest.

6. **Minimal core, external links for everything else.** Reaction
   kinetics, spectra, *foreign* thermodynamic-model parameters (PC-SAFT,
   COSMO-RS, force fields — large shared model libraries), and full
   phase diagrams live in dedicated models and are referenced, not
   embedded. Empirical property correlations fitted to *this document's
   own measurements* (VFT/Litovitz/Arrhenius over a composition's η(T),
   an excess-volume Redlich–Kister fit, a Bayesian posterior over such a
   model) are a derived summary of the contained data and ARE embedded,
   as `FittedModel`. The boundary is ownership of the underlying data,
   not the mathematics.

## Out of scope (referenced, never embedded)

- Reaction kinetics and time-resolved data → EnzymeML / STRENDA
- Spectroscopic data (UV-VIS, IR, NMR, …) → dedicated spectral model
- Thermodynamic model parameters (PC-SAFT, COSMO-RS, force fields) →
  dedicated model repositories
- Full phase-diagram topology (binodals, critical points, tie-line
  construction) → dedicated phase-equilibrium model. FAIRFluids stores
  the *measured* coexisting-phase data points, not the derived topology.

# 1. Root

### FAIRFluidsDocument

The top-level container. Bundles the chemical entities, the systems they
form, the reusable state-space definitions, and the datasets that report
measured properties. A document organizes knowledge; it does not itself
describe physics.

- documentID
  - Type: Identifier
  - Description: Globally unique identifier for this document (e.g. a
    DOI-derived slug or UUID). Namespaces all local identifiers when
    multiple documents are merged into one store or knowledge graph.
- version
  - Type: string
  - Description: Schema version this document conforms to, as a semantic
    version string (e.g. '1.0'). Which software wrote the document is
    recorded in Curation.tool and Curation.toolVersion.
- citation
  - Type: Citation
  - Description: Default bibliographic source for the whole document.
    Individual datasets may override it.
- curation
  - Type: Curation
  - Description: Default data-provenance / curation context for the whole
    document (who produced this record, how, with which tool, review
    status). Individual datasets may override it. Distinct from
    `citation` (the scientific source) and from `Method` (how the data
    themselves were measured): this describes how the *record* came to
    exist.
- compound
  - Type: Compound[]
  - Description: Every chemical entity referenced anywhere in the
    document. Compounds are defined once here and referenced by ID.
- system
  - Type: System[]
  - Description: Every chemical system (compositional identity) referenced
    in the document. Systems are defined once here and referenced by ID.
- sample
  - Type: Sample[]
  - Description: Every physical sample (prepared batch) measured in the
    document. Samples are defined once here and referenced by
    `Series.sampleID`, so that several series — also in different
    datasets — can state that they measured the same physical sample.
- stateSpace
  - Type: StateSpace[]
  - Description: Reusable state-space definitions. A dataset references
    one of these by ID rather than declaring it inline, so that datasets
    sharing an identical function signature share one definition.
- method
  - Type: Method[]
  - Description: Every method referenced in the document. Methods are
    defined once here and referenced by methodID, mirroring the
    define-once pattern of compounds, systems, and state spaces.
- derivation
  - Type: Derivation[]
  - Description: Every derivation referenced in the document, defined
    once and referenced by derivationID from dimensions, data points,
    or single values. A derivation shared by a whole derived column is
    thus written once, not per row.
- dataset
  - Type: DataSet[]
  - Description: The measured data, grouped into datasets.
- externalReference
  - Type: ExternalReference[]
  - Description: Document-level links to records in other data models.

## Identifier

All fields of type Identifier are strings matching
`^[a-z][a-z0-9_-]*$` — lowercase, starting with a letter, no whitespace,
no path separators or quotes. Semantic, human-readable IDs are strongly
recommended (e.g. 'water', 'glyceline_w020', 'T', 'rho'). The uniqueness
scope is stated per field. When documents are merged into a shared store
or knowledge graph, local identifiers are namespaced by `documentID`.

# 2. Bibliographic layer

### Citation

Bibliographic metadata for a data source.

- doi
  - Type: string
  - Term: schema:identifier
  - Description: Digital Object Identifier. The preferred persistent
    identifier; provide it whenever one exists.
- litType
  - Type: LitType
  - Description: Type of source document.
- title
  - Type: string
  - Term: schema:name
  - Description: Title of the cited work.
- author
  - Type: Author[]
  - Description: Ordered list of authors.
- publicationYear
  - Type: string
  - Description: Year of publication (ISO 8601 year, e.g. '2024').
- pubName
  - Type: string
  - Description: Name of the journal, book, or conference.
- volume
  - Type: string
  - Description: Volume identifier, if applicable.
- page
  - Type: string
  - Description: Page range, e.g. '123-135'.
- url
  - Type: string
  - Description: Direct URL to the publication landing page.
- identifier
  - Type: KeyValue[]
  - Description: Additional source identifiers without a dedicated field
    (e.g. TRCRefID, CODEN, ISSN, ISBN, patent number). Preserves
    ThermoML bibliographic detail without widening the core.

### Author

- givenName
  - Type: string
  - Term: schema:givenName
  - Description: Given (first) name.
- familyName
  - Type: string
  - Term: schema:familyName
  - Description: Family (last) name.
- orcid
  - Type: string
  - Term: schema:identifier
  - Description: ORCID iD in the canonical form '0000-0000-0000-0000'.
- email
  - Type: string
  - Term: schema:email
  - Description: Contact email.
- affiliation
  - Type: string
  - Description: Institutional affiliation at time of publication.

# 3. Chemical layer

### Compound

A chemical entity identified by structure. Compounds are defined once at
document level and referenced by `compoundID` everywhere else. They carry
no state and no amount — only identity and structural descriptors.

- __compoundID__
  - Type: Identifier
  - Description: Document-unique identifier. Stable, human-readable
    recommended (e.g. 'water', 'chcl'). MUST be unique among all
    compounds in the document.
- standardInChIKey
  - Type: string
  - Description: The InChIKey — the canonical identity anchor for this
    compound. Two compounds with the same InChIKey are the same
    substance. Strongly recommended as the primary chemical identity.
- standardInChI
  - Type: string
  - Description: Full standard InChI string.
- smiles
  - Type: string
  - Description: Canonical SMILES.
- selfies
  - Type: string
  - Description: SELFIES encoding. Recommended for ML pipelines.
- iupacName
  - Type: string
  - Description: Standardized IUPAC name.
- commonName
  - Type: string
  - Description: Short human-readable name.
- pubChemID
  - Type: integer
  - Description: PubChem CID for external cross-reference.
- casNumber
  - Type: string
  - Description: CAS Registry Number (e.g. '67-48-1'). Strongly
    recommended: ThermoML/TRC records are keyed by CAS RegNum, so this
    field makes ThermoML ingest lossless and offline.
- molecularFormula
  - Type: string
  - Description: Molecular formula in Hill notation (e.g. 'C5H14ClNO').
- molecularWeight
  - Type: float
  - Description: Molar mass in g/mol. Enables mass↔mole conversion and
    ML feature extraction.
- charge
  - Type: integer
  - Description: Net molecular charge. Defaults to 0. Required for ions.
- tag
  - Type: string[]
  - Description: Free-form descriptors, not interpreted by the schema.
    Useful for grouping and ML features (e.g. 'hbd', 'hba', 'ionic',
    'protic'). Vocabulary agreed per project.
- lot
  - Type: ChemicalLot[]
  - Description: The physical lots of this compound used as source
    chemicals in the document (ThermoML: Compound/Sample), each with its
    origin and purification history. Referenced by
    `Preparation.sourceLot`.

### System

The compositional identity of a fluid: which compounds may be present
and in what structural role. A System declares *membership*, not
*amount* — the amounts (compositions) live in each Series. Defined once
at document level, referenced by `systemID`.

- __systemID__
  - Type: Identifier
  - Description: Document-unique identifier. MUST be unique among all
    systems in the document.
- name
  - Type: string
  - Description: Optional human-readable name (e.g. 'Glyceline',
    'ChCl/water'). For browsing and display; carries no semantics.
- description
  - Type: string
  - Description: Optional free-text description of the system.
- component
  - Type: Component[]
  - Description: One entry per compound that participates in this system.
    A pure substance has exactly one component; a mixture has two or more.
    A compound appears at most once in a system's component list.

### Component

A compound's membership in a system, with an optional structural role.

- __compoundID__
  - Type: Identifier
  - Description: References Compound.compoundID. MUST resolve to a
    compound defined in the document.
- role
  - Type: ComponentRole
  - Description: Optional, **nominal/advisory only**. A human orientation
    hint, never consumed by analysis: roles are composition-dependent
    (in a DES/water mixture, water is a minor cosolvent at low water
    content and the dominant solvent at high water content) and often
    undefined for n-ary fluids. The dominant component is derivable from
    the composition when needed. Domain-specific semantics (substrate,
    catalyst, drug, …) belong in linked external documents, not here.

# 4. State-space layer

### StateSpace

Declares the signature of the function f: R^n → R^m that a dataset
samples: which quantities are the independent inputs (the state) and
which are the observed outputs (the properties). Defined once at document
level; datasets reference it by ID. Datasets with an identical signature
MAY share one definition, but this deduplication is a store optimization
performed by the builder — authors and ingest adapters emit a StateSpace
per dataset and a canonicalization pass merges identical ones. Consumers
never depend on sharing having happened.

Because FAIRFluids is equilibrium-only, state inputs are always
intensive state variables (temperature, pressure, composition) — never
time. Composition coordinates are always declared here, one dimension
per compound whose fraction is part of the state, also when the
composition is fixed per series (the fixed values then bind via
`CompositionEntry.dimensionID`). A third axis class, measurement
parameters (wavelength, frequency, shear rate), parametrizes the
observation rather than the thermodynamic state: declared as input
dimensions only when genuinely scanned; fixed instrument settings
belong in `Method.parameter`.

Input axes are called *parameters* and output axes *properties* — the
terms of FAIRFluids v1 (J. Chem. Eng. Data 71 (2026) 3155) and, for
outputs, of ThermoML (`Property`; its inputs are `Variable` and, when
fixed, `Constraint`). Both lists hold `Dimension`s: whether a quantity is
a parameter or a property is its role in this signature, not a property
of the quantity. A temperature is an input parameter of a density
dataset and the output property of a melting-point dataset.

- __stateSpaceID__
  - Type: Identifier
  - Description: Document-unique identifier. MUST be unique among all
    state spaces in the document.
- name
  - Type: string
  - Description: Optional human-readable name (e.g. 'T-scan -> density,
    viscosity').
- __inputParameter__
  - Type: Dimension[]
  - Description: The independent axes — the n in R^n. At least one input
    dimension is required. Array position carries NO meaning; the
    canonical input-vector ordering for ML is given by each Dimension's
    `axisIndex` (or, if unset, by sorting on `dimensionID`).
- __outputProperty__
  - Type: Dimension[]
  - Description: The observed properties — the m in R^m. At least one
    output dimension is required. As for inputs, ordering is carried by
    `axisIndex`, not by array position.

### Dimension

A single axis of a state space, either input or output. Binds a physical
quantity to a unit, and — for compositional or phase-resolved axes — to
the compound and/or phase it refers to.

Every DimensionValue in a DataPoint references a Dimension by
`dimensionID`; that reference carries the quantity, unit, compound, and
phase, so the value itself stays a bare number.

- __dimensionID__
  - Type: Identifier
  - Description: Identifier unique within its StateSpace. Used to bind
    values in DataPoints to this axis.
- axisIndex
  - Type: integer
  - Description: Optional explicit ordinal for canonical vector assembly
    (0-based). Within a StateSpace, input dimensions and output
    dimensions are indexed independently; where present, indices MUST be
    unique and contiguous within their group. When omitted for all
    dimensions of a group, consumers order that group by `dimensionID`.
    Replaces reliance on array position.
- __quantity__
  - Type: QuantityKind
  - Term: qudt:hasQuantityKind
  - Description: The physical quantity this axis represents.
- __unit__
  - Type: UnitDefinition
  - Description: The unit of values along this axis.
- appliesTo
  - Type: Identifier
  - Description: For component-specific quantities (mole fraction, mass
    fraction, partial pressure, activity coefficient, …), references the
    Compound the axis describes. REQUIRED for such quantities — on input
    AND output dimensions alike — and forbidden otherwise (see the
    QuantityKind section).
- phase
  - Type: Phase
  - Description: For phase-resolved data (VLE / LLE / SLE), the phase in
    which this quantity is measured. Two dimensions may share the same
    quantity and appliesTo but differ in phase (e.g. liquid-phase vs
    vapor-phase mole fraction of the same compound). Omit for
    single-phase data.
- phaseOf
  - Type: Identifier
  - Description: Optional. For phases that consist of (or are dominated
    by) one compound — e.g. the crystal of a specific component in SLE —
    references that Compound. Only valid together with `phase`. Maps
    ThermoML PhaseID.nCompIndex.
- referenceState
  - Type: ReferenceState
  - Description: Optional. For properties reported relative to a
    reference or standard state (excess, relative, and apparent
    quantities). REQUIRED for quantities whose value is undefined
    without it.
- domain
  - Type: Domain
  - Description: Optional declared validity range. Advisory only — points
    outside it produce warnings, not errors. Mainly useful for
    correlation/model datasets.
- methodID
  - Type: Identifier
  - Description: Optional per-axis override of the dataset's default
    Method (e.g. densimetry for the density axis and rheometry for the
    viscosity axis of the same dataset). This is the only override level:
    effective method = Dimension.methodID if set, else DataSet.methodID.
    A series that used a genuinely different instrument is modelled as
    its own DataSet.
- molarBasis
  - Type: MolarBasis
  - Description: Optional. For molar and excess quantities whose mole
    refers to a formula unit other than the true compounds (pseudo-binary
    DES work: ChCl + 2 glycerol counted as one mole of DES). Absent means
    per mole of true compounds. For excess quantities the ideal reference
    combines this basis with `referenceState`.
- uncertaintyComponent
  - Type: UncertaintyComponent[]
  - Description: Optional uncertainty budget of this axis: systematic and
    random components with an explicit correlation scope, declared once
    per axis instead of per value. Per-value `uncertainty` remains the
    combined marginal. Components with the same (name, correlationScope)
    on different dimensions of one dataset describe the SAME error source
    and are fully correlated across those axes.
- derivationID
  - Type: Identifier
  - Description: Optional. References a document-level Derivation when
    every value along this axis is derived rather than measured (e.g. an
    excess volume computed row-wise from the measured density — see
    Derivation.sourceDimension). Per-point and per-value overrides exist
    on DataPoint and DimensionValue; the most specific reference wins.

### Domain

- min
  - Type: float
  - Description: Lower bound (inclusive).
- max
  - Type: float
  - Description: Upper bound (inclusive).
- discreteValues
  - Type: float[]
  - Description: Optional explicit set of allowed values for a discrete
    axis. Mutually exclusive with min/max.

### ReferenceState

Reference or standard state for relative quantities. Maps ThermoML
nRefTemp / nRefPressure / eRefStateType / eStandardState.

- temperature
  - Type: float
  - Description: Reference temperature.
- temperatureUnit
  - Type: UnitDefinition
  - Description: Unit of `temperature`.
- pressure
  - Type: float
  - Description: Reference pressure.
- pressureUnit
  - Type: UnitDefinition
  - Description: Unit of `pressure`.
- standardState
  - Type: string
  - Description: Standard-state convention (e.g. 'pure liquid',
    'infinite dilution', 'ideal gas, 1 bar').

### MolarBasis

Defines what "one mole" means for a molar or excess quantity when it is
not one mole of true compounds — the pseudo-component convention of
DES / pseudo-binary work. The numeric value of such a quantity is
uninterpretable without this declaration.

- description
  - Type: string
  - Description: Human-readable statement of the basis (e.g. 'one mole
    of DES = 1 ChCl + 2 glycerol').
- __constituent__
  - Type: MolarBasisConstituent[]
  - Description: The formula unit counted as one mole: each true
    compound with its stoichiometric coefficient.

### MolarBasisConstituent

- __compoundID__
  - Type: Identifier
  - Description: References a Compound. MUST resolve.
- __stoichiometricCoefficient__
  - Type: float
  - Description: Moles of this compound per mole of the formula unit.
    MUST be > 0.

# 5. Data layer

### DataSet

A coherent block of measurements sharing one system, one state-space
signature, and one default method context. Typically corresponds to one
table (or one coherent group of tables) in a publication.

- __datasetID__
  - Type: Identifier
  - Description: Document-unique identifier.
- name
  - Type: string
  - Description: Optional human-readable name (e.g. 'Densities of
    Glyceline/water, Table 2').
- description
  - Type: string
  - Description: Optional free-text description; also the place for
    source metadata without a dedicated field (compiler, contributor,
    experimental purpose).
- __systemID__
  - Type: Identifier
  - Description: References the System characterized. MUST resolve.
- __stateSpaceID__
  - Type: Identifier
  - Description: References the StateSpace this dataset samples. MUST
    resolve to a document-level StateSpace.
- methodID
  - Type: Identifier
  - Description: References the document-level Method that is the
    default context for all measurements in this dataset. Overridable
    per Dimension (Dimension.methodID) for property-specific instruments.
- citation
  - Type: Citation
  - Description: Optional. Overrides the document-level citation for
    this dataset's data.
- series
  - Type: Series[]
  - Description: One or more series, each a set of measurements on one
    physical sample.
- fittedModel
  - Type: FittedModel[]
  - Description: Optional. Empirical property correlations fitted to
    measurements in this dataset (per-composition or across several
    series), with their jointly estimated parameters, covariance, and
    diagnostics. See the Analysis layer.
- curation
  - Type: Curation
  - Description: Optional. Overrides the document-level curation context
    for this dataset (e.g. this table was LLM-extracted while the rest
    of the document was imported from ThermoML).
- externalReference
  - Type: ExternalReference[]
  - Description: DataSet-level links (e.g. to a parent campaign).

### Series

All equilibrium measurements of one dataset made on **one physical
sample** (`sampleID`): one preparation, one storage history, one
continuous composition lineage —
normally fixed; in-situ modification (e.g. stepwise titration) varies
it within the same lineage. The Series is the unit of provenance and
the natural grouping for machine learning — its `condition` values
become input features shared by all its DataPoints.

Rule of thumb: if the measurements come from the same physical sample,
they are one Series; if a fresh sample was prepared, that is a new Series.

- __seriesID__
  - Type: Identifier
  - Description: Document-unique identifier.
- description
  - Type: string
  - Description: Optional free-text note on this sample.
- condition
  - Type: Condition[]
  - Description: The quantities held fixed across every DataPoint in this
    series — always including the sample's composition (its entries bound
    to the declared composition axes via CompositionEntry.dimensionID),
    and any state variable not varied within the series (e.g. pressure
    for an isobaric T-scan). A quantity that appears here MUST NOT also
    appear as an input dimension used with varying values in this
    series' DataPoints.
- replicateGroup
  - Type: string
  - Description: Optional grouping key. Series sharing the same
    replicateGroup are independent realizations of nominally the same
    experiment (separate preparations of the same composition and
    conditions). Distinguishes sample-to-sample (epistemic) from
    within-sample (aleatoric) variation. Scope: unique within the
    enclosing DataSet.
- phase
  - Type: Phase
  - Description: The macroscopic phase state of the sample in this series.
    For a single-phase sample, set it here. For coexisting phases
    (VLE / LLE / SLE), leave unset and use per-DataPoint phase coupling
    via `phaseGroup`.
- sampleID
  - Type: Identifier
  - Description: References the document-level Sample this series was
    measured on. MUST resolve. Several series may reference one sample
    (e.g. density and viscosity measured on the same batch in two
    datasets); series measured on different preparations reference
    different samples. Optional, but recommended whenever anything is
    known about the sample's preparation or source chemicals.
- sampleStorage
  - Type: SampleStorage
  - Description: How the sample was stored between preparation and
    measurement. Optional.
- externalReference
  - Type: ExternalReference[]
  - Description: Series-level links (e.g. to the EnzymeML run performed
    in this exact medium, or a spectral file for this sample).
- datapoint
  - Type: DataPoint[]
  - Description: The individual equilibrium measurements.

### Condition

A fixed quantity for a Series, in exactly one of three forms: a single
scalar state variable, a composition, or a constraint (a quantity fixed
by physics rather than by a number, e.g. pressure at saturation).

Non-fraction composition measures (molality, molarity, water content)
are always expressed in the scalar form with `appliesTo` — never inside
a Composition. This keeps exactly one encoding per fact.

- __conditionID__
  - Type: Identifier
  - Description: Identifier unique within its Series.
- dimensionID
  - Type: Identifier
  - Description: Scalar form: if the fixed quantity corresponds to a
    declared input dimension of the dataset's StateSpace, this reference
    is REQUIRED and names it. Consumers assemble the full input vector
    by joining condition values, composition entries
    (CompositionEntry.dimensionID), and DataPoint input values on
    dimensionID — no quantity-matching heuristics. Omitted for fixed
    quantities that are not part of the state-space signature (pure
    metadata conditions) and for the composition form, whose binding is
    per entry.
- quantity
  - Type: QuantityKind
  - Term: qudt:hasQuantityKind
  - Description: For the scalar form: the quantity held fixed. Mutually
    exclusive with `composition`.
- value
  - Type: float
  - Description: For the scalar form: the fixed value.
- unit
  - Type: UnitDefinition
  - Description: For the scalar form: the unit of `value`. Required with
    the scalar form.
- uncertainty
  - Type: Uncertainty
  - Description: Optional GUM-aligned uncertainty on the scalar value.
- appliesTo
  - Type: Identifier
  - Description: For the scalar form, when the quantity is
    component-specific: the Compound it refers to.
- phase
  - Type: Phase
  - Description: Optional, scalar form only: the phase the fixed
    quantity refers to, for phase-resolved conditions. Forbidden when
    `dimensionID` is set — the referenced Dimension already carries the
    phase.
- constraint
  - Type: StateConstraint
  - Description: For the constraint form: the physical constraint that
    fixes the quantity named by `quantity`, in place of a numeric value
    (e.g. quantity PRESSURE with constraint SATURATION — the pressure is
    the mixture's saturation vapor pressure at each point's
    temperature). Mutually exclusive with `value`/`unit` and
    `composition`.
- composition
  - Type: Composition
  - Description: For the composition form: the full multi-component
    composition. Mutually exclusive with quantity/value/unit.

### Composition

A simplex-constrained specification of the relative amounts of the
compounds in a sample. Fractions sum to 1 when `closure` is COMPLETE or
absent; the other closure values mark intentionally partial
compositions.

Absence encodes zero: a compound of the system not listed in `entry`
has fraction 0 and MUST NOT be written explicitly. This keeps
"which mixtures contain compound X" a single-hop query, and means only
what is actually present in the fluid is serialized.

Compositions are always fully explicit on the whole-sample basis. Every
non-zero fraction is written as its own entry; there is no implied or
computed component in the stored form. Convenience input forms — a
single reported binary fraction (the complement is filled in), solute-free
("solvent basis") fractions, and ratio representations (e.g. 'ChCl:Gly
1:2', ThermoML eSolventComposition and ratio types) — are expanded and
normalized to explicit whole-sample fractions by the ingest adapter
before storage; the original representation is preserved on each entry
via `sourceBasis` / `sourceValue` / `sourceUnit`, the single canonical
encoding for such conversions.

- compositionID
  - Type: Identifier
  - Description: Identifier unique within its Condition.
- __type__
  - Type: CompositionType
  - Description: The kind of fraction used by every entry
    (mole / mass / volume fraction).
- closure
  - Type: CompositionClosure
  - Description: Completeness status of this composition. COMPLETE (or
    absent) asserts the entries sum to 1 within tolerance. The other
    values mark an intentionally partial composition the ingest could
    not close — only one of n mole fractions given (UNDER_DETERMINED),
    missing densities for a volume/concentration basis (NEEDS_DENSITY),
    or a multi-solvent molality whose solvent split is unknown
    (MULTI_SOLVENT_MOLALITY) — for which the entries sum to less than
    one and this MUST NOT be reported as an error.
- waterBasis
  - Type: WaterBasis
  - Description: Whether residual water is accounted for. NOMINAL (or
    absent): fractions as weighed; residual water is not an entry and
    lives in the Preparation / SampleStorage / PurificationStep water
    measurements. WATER_INCLUDED: analytically determined water (e.g.
    Karl Fischer) is an explicit water entry and the other fractions are
    renormalized. A weighed hydrate is expanded to anhydrous compound +
    water entries with the hydrate basis recorded via `sourceBasis` /
    `sourceValue`; a hydrate persisting as such in the fluid is its own
    Compound.
- phase
  - Type: Phase
  - Description: Optional. The phase this composition describes, for
    phase-resolved fixed compositions. Absent means the overall (feed /
    whole-sample) composition.
- __entry__
  - Type: CompositionEntry[]
  - Description: One entry per compound present with non-zero fraction.
    The sum of all entry values MUST equal 1 within tolerance when
    `closure` is COMPLETE or absent. Every entry value MUST be > 0.

### CompositionEntry

- __compoundID__
  - Type: Identifier
  - Description: References a Compound. MUST be a component of the
    Series' system. MUST be unique within the Composition.
- __value__
  - Type: float
  - Description: The fraction, in the units given by Composition.type.
    MUST be > 0.
- dimensionID
  - Type: Identifier
  - Description: References the input Dimension that declares this
    coordinate in the dataset's StateSpace (quantity = the composition's
    type, appliesTo = this entry's compound). REQUIRED when the dataset
    declares that axis — which the v3.3 signature rule mandates for all
    composition coordinates of the state — so that input-vector assembly
    is a pure ID join, exactly as for scalar conditions. Omitted only in
    contexts where no state space is in scope.
- uncertainty
  - Type: Uncertainty
  - Description: Optional GUM-aligned uncertainty on the fraction.
- sourceBasis
  - Type: string
  - Description: Provenance for a converted composition. When this entry's
    value was derived from a different basis (e.g. the source reported a
    mass fraction or molality and it was canonicalised to a mole fraction),
    this records the original QuantityKind (e.g. 'mass_fraction',
    'molality'). Absent when the value was reported directly in
    Composition.type.
- sourceValue
  - Type: float
  - Description: The original numeric value in the source basis, preserved
    verbatim so the conversion is auditable and reversible. Only meaningful
    together with sourceBasis.
- sourceUnit
  - Type: UnitDefinition
  - Description: Unit of sourceValue when the source basis is dimensional
    (e.g. 'mol/kg' for molality). Omitted for dimensionless source bases.

### DataPoint

A single equilibrium measurement: one evaluation of f. Supplies a value
for each varying input dimension and for the measured output dimensions.

- __datapointID__
  - Type: Identifier
  - Description: Document-unique identifier. Referenced document-wide
    (Derivation.sourceDatapoint, FittedModel.sourceDatapoint), so
    series-local uniqueness is not enough.
- inputValue
  - Type: DimensionValue[]
  - Description: One entry per input dimension that VARIES within this
    series. Input dimensions held fixed for the series appear in
    Series.condition instead, not here. Together, the condition values
    and these input values fully locate the point in state space.
- outputValue
  - Type: DimensionValue[]
  - Description: One entry per measured output dimension. Sparse output
    is allowed: not every property need be measured at every point. An
    empty list combined with a failure phase (e.g. CRYSTALLIZED) records
    an attempted-but-impossible measurement.
- phaseGroup
  - Type: string
  - Description: Optional. DataPoints sharing a phaseGroup value are the
    coexisting phases of ONE equilibrium state (VLE / LLE / SLE),
    measured at the same conditions but in different phases. The phase
    of each such point is carried by its output dimensions' `phase`.
    All DataPoints in a phaseGroup MUST share identical input/condition
    coordinates. Scope: within one Series — coexisting phases of one
    equilibrium state always belong to the same physical sample. The
    preferred encoding for coexisting phases is a SINGLE DataPoint with
    phase-differentiated dimensions; when phaseGroup is used instead,
    each member point carries the values of exactly one phase — a
    phaseGroup member MUST NOT itself hold values on dimensions of more
    than one phase (no mixed encodings).
- observedPhase
  - Type: Phase
  - Description: Optional. The phase state observed at this specific
    point, overriding Series.phase (e.g. CRYSTALLIZED at the lowest
    temperatures of a T-scan). Combined with an empty outputValue list,
    this records an attempted-but-impossible measurement.
- observedPhaseOf
  - Type: Identifier
  - Description: Optional. The Compound constituting the observed phase
    (e.g. which component crystallized). Only valid together with
    `observedPhase`.
- derivationID
  - Type: Identifier
  - Description: Optional. References a document-level Derivation when
    the whole point is non-primary (obtained by fitting, inference,
    prediction, or aggregation rather than direct measurement). For a
    whole derived column use Dimension.derivationID; for a single
    value, DimensionValue.derivationID. The most specific reference
    wins.

### DimensionValue

A bare numerical value bound to a Dimension. All semantics (quantity,
unit, compound, phase) come from the referenced Dimension.

- __dimensionID__
  - Type: Identifier
  - Description: References a Dimension in the dataset's StateSpace.
    MUST resolve.
- __value__
  - Type: float
  - Description: The numerical value, in the unit declared by the
    referenced Dimension.
- limitType
  - Type: LimitType
  - Description: Optional; defaults to EXACT. UPPER_BOUND / LOWER_BOUND
    encode censored values ('solubility < x'). Bounded values MUST NOT
    be consumed as exact observations.
- reportedDigits
  - Type: integer
  - Description: Optional. Significant digits as reported in the source.
    Preserves reported precision for faithful round-trip export
    (ThermoML n_*_digits).
- uncertainty
  - Type: Uncertainty
  - Description: Optional GUM-aligned uncertainty.
- derivationID
  - Type: Identifier
  - Description: Optional. References a document-level Derivation for
    THIS value alone, overriding any Dimension- or DataPoint-level
    reference (most specific wins). Use for single non-primary values
    inside an otherwise measured point.

# 6. Provenance layer

### Method

How data were obtained. Methods are defined once at document level and
referenced by methodID everywhere else. Precedence, most specific first:
Dimension.methodID → DataSet.methodID. Knowledge-graph exports SHOULD
materialize the resolved effective method as a direct link on each
dimension, so consumers never walk the precedence chain at query time.

- __methodID__
  - Type: Identifier
  - Description: Document-unique identifier.
- type
  - Type: MethodType
  - Description: Coarse classification of how the data were generated.
- name
  - Type: string
  - Description: Specific technique or instrument (e.g. 'Anton Paar
    DMA 4500 M', 'PC-SAFT EoS').
- description
  - Type: string
  - Description: Free text: instrument model, calibration, sample cell,
    simulation protocol, fitting model, etc.
- software
  - Type: string
  - Description: Software name and version, for computational methods.
- parameter
  - Type: KeyValue[]
  - Description: Fixed instrument or protocol settings that qualify the
    measured values (wavelength of a refractometer, shear rate of a
    rheometer, DSC heating rate, calibration fluid). Use KeyValue.unit
    and numericValue for dimensional settings. A setting that is
    genuinely scanned is an input dimension of the state space instead
    (WAVELENGTH, FREQUENCY, SHEAR_RATE), and a key here MUST NOT
    duplicate a quantity declared as a dimension of a dataset using
    this method. A pH measured in a non-aqueous medium (a deep eutectic
    solvent) is not on the aqueous scale: its method carries the key
    `pHScale` with the value 'apparent', and the electrode, calibration
    buffers and any dilution are stated in `description`.

### Derivation

Documents how non-primary data were obtained from other data. Defined
once at document level and referenced by derivationID from a Dimension
(a whole derived column), a DataPoint (a whole non-primary point), or a
DimensionValue (a single value); the most specific reference wins.

At least one of `sourceDatapoint`, `sourceSeries`, `sourceFittedModel`,
`sourceDimension`, or `externalSource` MUST be non-empty.

- __derivationID__
  - Type: Identifier
  - Description: Document-unique identifier.
- __operationType__
  - Type: OperationType
  - Description: Coarse category of the operation.
- operationName
  - Type: string
  - Description: Specific operation (e.g. 'redlich_kister_fit',
    'NUTS_posterior_mean', 'inverse_variance_weighted_mean').
- sourceDatapoint
  - Type: Identifier[]
  - Description: Internal datapointIDs consumed. MUST resolve.
- sourceSeries
  - Type: Identifier[]
  - Description: Internal seriesIDs whose points were consumed. MUST
    resolve.
- sourceFittedModel
  - Type: Identifier[]
  - Description: Internal modelIDs of FittedModels this point was
    produced from (e.g. a smoothed or interpolated value evaluated from
    a fitted correlation). MUST resolve.
- sourceDimension
  - Type: Identifier[]
  - Description: dimensionIDs of axes whose values of the SAME DataPoint
    were consumed, for row-wise derivations (e.g. V^E computed from the
    measured ρ of the same row). Resolved against the state space of
    each dataset the derivation is referenced from.
- externalSource
  - Type: ExternalReference[]
  - Description: External data consumed (other publications, model
    repositories, prediction services).
- parameter
  - Type: KeyValue[]
  - Description: Operation parameters and hyperparameters (model formula,
    priors, weighting, MCMC settings, …).
- qualityMetric
  - Type: KeyValue[]
  - Description: Fit / inference diagnostics (RMSE, R², reduced χ²,
    R-hat, ESS, log-likelihood, …).
- software
  - Type: string
  - Description: Software used.
- softwareVersion
  - Type: string
  - Description: Version string.
- description
  - Type: string
  - Description: Free-text context.

### KeyValue

A name–value pair. Values are strings so heterogeneous content (numbers,
formulas, distribution specs) needs no typed union.

- name
  - Type: string
  - Description: Parameter or metric name.
- value
  - Type: string
  - Description: Value serialized as a string; numeric values use a
    decimal point and ASCII digits.
- numericValue
  - Type: float
  - Description: Optional numeric mirror of `value` when it is a number.
    Enables typed, indexable queries on parameters and quality metrics
    (e.g. R-hat < 1.01) without string casting.
- unit
  - Type: UnitDefinition
  - Description: Optional unit, when the value is a dimensional quantity.

### ExternalReference

A typed link to a record in another data model.

- referenceID
  - Type: Identifier
  - Description: Document-unique identifier.
- type
  - Type: ReferenceType
  - Description: The target system / record type.
- identifier
  - Type: string
  - Description: The ID, URI, or URL in the target system.
- description
  - Type: string
  - Description: Optional human-readable note.

### Sample

One physical sample: a batch prepared once, from defined chemical lots,
by one procedure. Defined at document level and referenced by
`Series.sampleID`. What happened to the sample *after* preparation —
storage, its age and water content at the time of a measurement — is
stated per series (`Series.sampleStorage`), because one sample can be
measured several times.

- __sampleID__
  - Type: Identifier
  - Description: Document-unique identifier (the batch identifier).
- description
  - Type: string
  - Description: Optional free-text note on the sample.
- preparedAt
  - Type: string
  - Description: When the sample was prepared, ISO 8601 date or date-time
    (e.g. '2026-03-14', '2026-03-14T10:30'). With the storage duration of
    a series it states how old the sample was when measured.
- derivedFrom
  - Type: Identifier
  - Description: The sampleID of the sample this one was obtained from —
    the recovered solvent of the previous reuse cycle, a re-dried or
    diluted batch. MUST resolve; the chain MUST NOT return to a sample.
- reuseCycle
  - Type: integer
  - Description: The reuse cycle this sample stands for: 0 (or absent) for
    a freshly prepared solvent, n for the solvent recovered after its
    n-th use. From cycle 1 on, `derivedFrom` names the sample of the
    previous cycle.
- recoveryMethod
  - Type: string
  - Description: How the sample was recovered from the previous cycle
    (e.g. 'product extracted with ethyl acetate, 3 × 5 mL; solvent
    vacuum-dried 2 h at 333 K').
- recoveredFraction
  - Type: float
  - Description: Recovered mass of the sample as a fraction of the mass
    of the sample it was derived from, in (0, 1].
- preparation
  - Type: Preparation
  - Description: How the sample was prepared and from which lots.
- externalReference
  - Type: ExternalReference[]
  - Description: Sample-level links (e.g. an NMR spectrum of the batch,
    an XDL preparation protocol).

### Preparation

How a physical sample was prepared before measurement.

- method
  - Type: string
  - Description: Preparation procedure name (e.g. 'gravimetric mixing').
- description
  - Type: string
  - Description: Free-text step-by-step protocol.
- temperature
  - Type: float
  - Description: Temperature during preparation.
- temperatureUnit
  - Type: UnitDefinition
  - Description: Unit of `temperature`.
- atmosphere
  - Type: string
  - Description: Atmosphere during preparation (e.g. 'N2', 'Ar', 'air',
    'vacuum'). Important for moisture-sensitive systems.
- dryingProcedure
  - Type: string
  - Description: Drying/purity treatment of components before mixing.
- waterContent
  - Type: float
  - Description: Measured water content of the sample just after
    preparation.
- waterContentUnit
  - Type: UnitDefinition
  - Description: Unit of `waterContent` (e.g. mass fraction, ppm).
- purityControl
  - Type: string
  - Description: Analytical checks performed (e.g. 'Karl Fischer
    titration', 'NMR purity').
- sourceLot
  - Type: Identifier[]
  - Description: The lotIDs of the chemical lots (`Compound.lot`) mixed to
    prepare the sample. Each MUST resolve; a compound contributes at most
    one lot.
- weighing
  - Type: Weighing[]
  - Description: The mass of each lot weighed in, the gravimetric basis of
    the sample's composition and of its uncertainty. Each names a lot of
    `sourceLot`, at most once. Intentionally added water is a lot of
    water weighed in like any other.
- nominalComposition
  - Type: Composition
  - Description: The composition the sample was made to have: the molar
    ratio it was mixed at and the water added on purpose. Each entry keeps
    the stated number (a part of the ratio, a mass fraction of water) as
    its source value. It MUST NOT be WATER_INCLUDED: the
    composition the sample actually had, with the water it contained,
    belongs to each Series.
- waterContentMethodID
  - Type: Identifier
  - Description: References the document-level Method that measured
    `waterContent` (e.g. coulometric Karl Fischer titration). MUST
    resolve.
- externalReference
  - Type: ExternalReference[]
  - Description: Link to a detailed external protocol.

### Weighing

The mass of one chemical lot weighed in to prepare a sample.

- __lotID__
  - Type: Identifier
  - Description: The lot weighed in. MUST be listed in the preparation's
    `sourceLot`.
- __mass__
  - Type: float
  - Description: The weighed mass. MUST be positive.
- __massUnit__
  - Type: UnitDefinition
  - Description: Unit of `mass` and of `balanceResolution`.
- balanceResolution
  - Type: float
  - Description: Readability of the balance, in `massUnit`. MUST be
    positive.

### ChemicalLot

One physical lot of a source chemical (ThermoML: Compound/Sample): where
it came from and how it was purified before use. Defined under its
Compound and referenced by `Preparation.sourceLot`. A lot describes the
chemical *as supplied and treated*; the prepared mixture is the Sample.

- __lotID__
  - Type: Identifier
  - Description: Document-unique identifier of the lot.
- source
  - Type: LotSource
  - Description: Origin of the material (commercial, synthesized, …).
- supplier
  - Type: string
  - Description: Supplier and grade as stated (e.g. 'Sigma-Aldrich,
    ≥ 99 %').
- productNumber
  - Type: string
  - Description: The supplier's product or catalogue number.
- lotNumber
  - Type: string
  - Description: The supplier's lot or batch number. Impurity profile and
    water content differ between lots of one product.
- status
  - Type: LotStatus
  - Description: Set when the source says why no lot is described (not
    described, no sample used, described in a previous paper).
- step
  - Type: PurificationStep[]
  - Description: The purification history in order, from the material as
    received to the material as used. The last step that states a purity
    is the purity as used.
- externalReference
  - Type: ExternalReference[]
  - Description: Links to a certificate of analysis or to an executable
    purification protocol (type XDL).

### PurificationStep

One stage of a lot's purification history (ThermoML: Sample/purity).
Each value is in percent of the stated basis.

- __step__
  - Type: integer
  - Description: Ordinal of the stage, starting at 1 (as received).
- purificationMethod
  - Type: string[]
  - Description: Treatments applied in this stage, by name (ThermoML
    ePurifMethod term such as 'Fractional distillation', or free text such as
    'vacuum dried 48 h at 333 K').
- purity
  - Type: float
  - Description: Purity after this stage, in percent. MUST be in
    (0, 100].
- purityBasis
  - Type: CompositionType
  - Description: Basis of `purity` (mole / mass / volume fraction).
    Absent when the source gives the purity in percent without a basis
    (ThermoML nUnknownPerCent).
- waterMassPercent
  - Type: float
  - Description: Water content, in mass percent.
- waterMolePercent
  - Type: float
  - Description: Water content, in mole percent.
- halideMassPercent
  - Type: float
  - Description: Halide content, in mass percent.
- halideMolePercent
  - Type: float
  - Description: Halide content, in mole percent.
- analysisMethod
  - Type: string[]
  - Description: Methods used to determine the values of this stage
    (ThermoML ePurityAnalMethod term such as 'Gas chromatography', or
    free text).

### SampleStorage

How a sample was stored between preparation and measurement.

- container
  - Type: string
  - Description: Storage vessel (e.g. 'sealed amber vial, PTFE cap').
- atmosphere
  - Type: string
  - Description: Storage atmosphere.
- temperature
  - Type: float
  - Description: Storage temperature.
- temperatureUnit
  - Type: UnitDefinition
  - Description: Unit of `temperature`.
- lightExposure
  - Type: string
  - Description: Light conditions (e.g. 'dark', 'amber vial').
- duration
  - Type: float
  - Description: Time between preparation and measurement.
- durationUnit
  - Type: UnitDefinition
  - Description: Unit of `duration` (e.g. 'h', 'd').
- waterContent
  - Type: float
  - Description: Measured water content just before measurement, after
    storage. Comparing with Preparation.waterContent quantifies uptake.
- waterContentUnit
  - Type: UnitDefinition
  - Description: Unit of `waterContent`.
- waterContentMethodID
  - Type: Identifier
  - Description: References the document-level Method that measured
    `waterContent`. MUST resolve.
- stabilityObservation
  - Type: string
  - Description: Free-text observation about sample stability in storage.

# 7. Metrology layer

### UnitDefinition

Unit representation. The UCUM code is the canonical machine-readable
form; the optional base-unit decomposition supports explicit dimensional
analysis.

- ucumCode
  - Type: string
  - Term: qudt:ucumCode
  - Description: Unified Code for Units of Measure, e.g. 'K', 'Pa',
    'Pa.s', 'kg/m3', 'mol/kg', 's', '1' (dimensionless). The canonical
    unit representation; provide it whenever possible.
- name
  - Type: string
  - Description: Optional human-readable label.
- baseUnit
  - Type: BaseUnit[]
  - Description: Optional explicit SI decomposition.

### BaseUnit

- kind
  - Type: string
  - Description: Physical quantity (mass, length, time, temperature, …).
- exponent
  - Type: integer
  - Description: Exponent on the base unit.
- multiplier
  - Type: float
  - Description: Numerical multiplier (e.g. 1000 for g→kg).
- scale
  - Type: float
  - Description: Power-of-ten scale factor, applied as 10^scale.

### Uncertainty

GUM-aligned uncertainty descriptor (JCGM 100:2008). Without further
qualification, an Uncertainty value is a standard uncertainty (k = 1).

- value
  - Type: float
  - Description: The uncertainty magnitude, in the same unit as the
    quantity it qualifies. MUST be ≥ 0. Exactly one of `value`,
    `relativeValue`, or the lowerValue/upperValue pair is given.
- relativeValue
  - Type: float
  - Description: The uncertainty as a dimensionless fraction of the
    qualified value (e.g. 0.02 for u_r = 2 %), preserving relatively
    reported figures in their original form. MUST be ≥ 0. Consumers
    obtain the absolute magnitude as |value of the qualified quantity|
    × relativeValue.
- lowerValue
  - Type: float
  - Description: Optional. Magnitude of the downward component of an
    asymmetric uncertainty. If set, `upperValue` MUST also be set and
    `value` is omitted.
- upperValue
  - Type: float
  - Description: Optional. Upward component of an asymmetric uncertainty.
- type
  - Type: UncertaintyType
  - Description: Which kind of uncertainty this is.
- coverageFactor
  - Type: float
  - Description: The factor k for an expanded uncertainty (U = k·u_c).
    Required when type is EXPANDED_UNCERTAINTY.
- coverageProbability
  - Type: float
  - Description: Coverage probability in (0, 1), for confidence and
    credible intervals. Required for those types.
- evaluationType
  - Type: EvaluationType
  - Description: GUM Type A (statistical) vs Type B (a-priori) vs mixed.
- degreesOfFreedom
  - Type: float
  - Description: Effective degrees of freedom, if known.
- source
  - Type: string
  - Description: Free-text provenance (e.g. 'replicate SD, n=5',
    'calibration certificate', 'MCMC posterior SD').

### UncertaintyComponent

One entry of a Dimension's uncertainty budget: an error source with an
explicit correlation structure, declared once per axis (see
Dimension.uncertaintyComponent). Components let consumers separate what
averages down over points (POINT scope) from what does not (SERIES /
DATASET scope) — the split that GLS covariance assembly and
hierarchical Bayesian models require. The per-value `Uncertainty` stays
the combined marginal; when both are present, the combined value SHOULD
be at least the quadrature sum of the applicable components.

- __name__
  - Type: string
  - Description: Short key naming the error source ('calibration',
    'composition', 'purity', 'repeatability'). The pair
    (name, correlationScope) is the correlation key: components sharing
    it on different dimensions of one dataset are the SAME source and
    fully correlated across those axes.
- description
  - Type: string
  - Description: Free-text provenance (certificate, statement in the
    source paper).
- value
  - Type: float
  - Description: Component magnitude as a standard uncertainty in the
    Dimension's unit. Exactly one of `value` or `relativeValue` is
    given. MUST be ≥ 0.
- relativeValue
  - Type: float
  - Description: Component magnitude as a dimensionless fraction of the
    measured value. MUST be ≥ 0.
- type
  - Type: UncertaintyType
  - Description: Optional; defaults to STANDARD_UNCERTAINTY.
- evaluationType
  - Type: EvaluationType
  - Description: GUM Type A / Type B provenance of this component
    (typically TYPE_B for calibration, TYPE_A for repeatability).
- __correlationScope__
  - Type: CorrelationScope
  - Description: Across which values this component is fully correlated:
    POINT (independent per DataPoint — the noise floor), SERIES (shared
    within a series, independent between series), DATASET (shared by all
    series of the dataset, e.g. instrument calibration).

# 8. Analysis layer

Empirical correlations fitted to the document's own measurements. This
is deliberately in scope (see design principle 6): a FittedModel is a
derived, reusable summary of contained data — it lets consumers evaluate
a property at arbitrary conditions, and propagate correlated parameter
uncertainty, without re-running the fit. Foreign thermodynamic-model
parameters (EoS, force fields) remain out of scope and are linked via
externalReference.

### FittedModel

A parametric model fitted to a group of measurements — typically one
composition and one property over a temperature range (no-pooling), or a
composition-spanning model over several series (hierarchical). It groups
the jointly estimated parameters with their covariance so they are
reported and propagated together. The same structure serves least-squares
regression and Bayesian inference; which one is recorded in
`operationType`.

- __modelID__
  - Type: Identifier
  - Description: Document-unique identifier.
- name
  - Type: string
  - Description: Short machine-readable model name (e.g. 'vft',
    'litovitz', 'macedo_litovitz', 'redlich_kister', 'exp_density').
- modelEquation
  - Type: string
  - Description: Human-readable equation defining what the parameters
    mean (e.g. 'ln(eta) = ln(A) + B / (T - T0)').
- fittedQuantity
  - Type: QuantityKind
  - Term: qudt:hasQuantityKind
  - Description: The property the model describes (e.g. VISCOSITY),
    linking the fit to the standard quantity vocabulary.
- variable
  - Type: ModelVariable[]
  - Description: Binds each non-parameter symbol of `modelEquation` to a
    state-space axis (dimensionID) or to a quantity + unit, so the
    equation is evaluable from the document alone — no external name
    registry is needed to know what 'T' or 'eta' means, or in which
    unit.
- operationType
  - Type: OperationType
  - Description: How the parameters were obtained (e.g.
    LEAST_SQUARES_FIT, WEIGHTED_LEAST_SQUARES_FIT, BAYESIAN_INFERENCE).
- __parameter__
  - Type: FittedParameter[]
  - Description: The derived parameters, in a fixed order. This order
    defines the row/column order of `covariance`.
- covariance
  - Type: float[]
  - Description: Optional parameter covariance matrix (posterior
    covariance for Bayesian fits, the estimated covariance of the
    estimator for regression), stored **flattened in row-major order**
    over the first k entries of `parameter`, so its length is exactly
    k². A fit may cover fewer parameters than are reported (k ≤ n);
    the covariance basis is always the leading k of `parameter`.
    REQUIRED to correctly propagate correlated parameters — e.g. the
    VFT B–T0 or the E_a–V0 correlation — into predicted quantities.
    (Flat rather than nested because a matrix type is not expressible:
    md-models silently collapses `float[][]` to `float[]`.)
- appliesTo
  - Type: Condition[]
  - Description: Optional fixed conditions the fit is pinned to (e.g. the
    composition and pressure of the series it summarizes). Uses the same
    Condition form as a Series, so a fit's location in state space is
    expressed identically to a measurement's.
- domain
  - Type: Domain
  - Description: Optional validity range of the fit (e.g. the temperature
    interval). Predictions outside it are advisory-flagged, as for a
    Dimension domain.
- sourceSeries
  - Type: Identifier[]
  - Description: Optional seriesIDs whose points entered the fit, for
    traceability. MUST resolve.
- sourceDatapoint
  - Type: Identifier[]
  - Description: Optional datapointIDs used, when a fit is over a subset
    finer than whole series. MUST resolve.
- parameterDefinition
  - Type: KeyValue[]
  - Description: Fit configuration and hyperparameters (priors, sampler
    settings, weighting scheme, fixed constants, non-default options),
    mirroring Derivation.parameter.
- qualityMetric
  - Type: KeyValue[]
  - Description: Goodness-of-fit / inference diagnostics (RMSE, R², reduced
    χ², R-hat, ESS, LOO, WAIC, log-likelihood, …). Use `numericValue`
    for typed queries (e.g. R-hat < 1.01).
- nPoints
  - Type: integer
  - Description: Optional number of measurement points used in the fit.
- software
  - Type: string
  - Description: Software used (e.g. 'NumPyro').
- softwareVersion
  - Type: string
  - Description: Version string.
- description
  - Type: string
  - Description: Free-text context.
- externalReference
  - Type: ExternalReference[]
  - Description: Links to artifacts of this fit that are not expressible
    as parameters + covariance — above all full posterior draws
    (ArviZ / netCDF, type POSTERIOR_SAMPLES) for non-Gaussian posteriors
    such as the VFT B–T0 correlation.

### ModelVariable

Binds one symbol of a FittedModel's equation to its physical meaning.
Parameters are bound by name via FittedParameter; ModelVariable covers
the remaining symbols — the state variables and the modelled property.

- __symbol__
  - Type: string
  - Description: The symbol as it appears in `modelEquation` (e.g. 'T',
    'eta').
- role
  - Type: VariableRole
  - Description: Whether the symbol is an input (state variable /
    measurement parameter) or the model's output (the fitted property).
- dimensionID
  - Type: Identifier
  - Description: Optional. Binds the symbol to an axis of the dataset's
    StateSpace — the strongest binding; the quantity follows from the
    Dimension, and so does the unit unless the unit field is set.
- quantity
  - Type: QuantityKind
  - Term: qudt:hasQuantityKind
  - Description: Optional. Quantity binding when no axis applies.
- unit
  - Type: UnitDefinition
  - Description: Optional. Unit the equation expects for this symbol
    (the parameters were fitted in it). It may differ from the bound
    Dimension's unit — a fit works in canonical units — and then a
    reader converts the axis values into it before evaluating. Writers
    set it for every dimensional symbol; REQUIRED when no dimensionID is
    set and the symbol is dimensional.

### FittedParameter

A single derived quantity with its uncertainty. The same fields serve
regression (standard uncertainty = standard error; interval =
confidence interval) and Bayesian inference (standard uncertainty =
posterior SD; interval = credible interval); the distinction is carried
by the parameter's `uncertainty.type`.

- __name__
  - Type: string
  - Description: Parameter name as used in `modelEquation` (e.g. 'Ea',
    'lnA', 'B', 'T0', 'V0').
- __value__
  - Type: float
  - Description: Best estimate — fitted coefficient, or posterior
    mean/median.
- unit
  - Type: UnitDefinition
  - Description: The unit of the parameter value.
- quantity
  - Type: QuantityKind
  - Term: qudt:hasQuantityKind
  - Description: Optional link to a standard quantity when the parameter
    is itself a physical property (e.g. an activation energy), so derived
    quantities stay discoverable through the vocabulary.
- uncertainty
  - Type: Uncertainty
  - Description: Optional GUM-aligned marginal uncertainty on this
    parameter (posterior SD or credible interval for Bayesian fits,
    standard error or confidence interval for regression). The joint
    correlation between parameters lives in FittedModel.covariance.
- distribution
  - Type: string
  - Description: Optional marginal distribution the estimate/interval
    refers to (e.g. 'normal', 'lognormal', 'empirical_posterior'), giving
    meaning to an asymmetric interval.
- appliesToSeries
  - Type: Identifier
  - Description: Optional. For hierarchical / partial-pooling fits: the
    Series this parameter instance belongs to (e.g. a per-series offset
    or a group-level deviation). MUST resolve when set. Replaces naming
    conventions for indexed parameters.

### Curation

Data-provenance for a record: how this FAIRFluids content came to exist,
as opposed to how the underlying data were measured (Method) or where
they were published (Citation). Central to auditing an automated
extraction pipeline.

- curator
  - Type: string
  - Description: Person or agent responsible for the record (name, or a
    pipeline/service identifier).
- curatorOrcid
  - Type: string
  - Description: Optional ORCID iD of a human curator.
- date
  - Type: string
  - Description: Curation date (ISO 8601).
- extractionMethod
  - Type: ExtractionMethod
  - Description: How the record was produced (manual entry, LLM
    extraction, ThermoML import, programmatic, …).
- tool
  - Type: string
  - Description: Tool or pipeline used (e.g. 'FAIRFluids-extract',
    'MinerU', an LLM model name).
- toolVersion
  - Type: string
  - Description: Version of the tool / pipeline / model.
- sourceHash
  - Type: string
  - Description: Optional content hash of the source artifact (PDF, XML)
    the record was extracted from, for reproducibility and audit.
- reviewStatus
  - Type: ReviewStatus
  - Description: Human/automated review state of the record.
- confidence
  - Type: float
  - Description: Optional extractor confidence in (0, 1). Meaningful for
    LLM-extracted records; enables triage of what needs human review.
- description
  - Type: string
  - Description: Free-text curation note (e.g. which tables were merged,
    known ambiguities left for review).

# 9. Enumerations

### LitType

```python
JOURNAL = journal
BOOK = book
REPORT = report
PATENT = patent
THESIS = thesis
CONFERENCE_PROCEEDINGS = conferenceProceedings
PERSONAL_CORRESPONDENCE = personalCorrespondence
UNSPECIFIED = unspecified
```

### ComponentRole

Generic structural roles. Domain-specific semantics belong in external
documents.

```python
SOLVENT_MAJOR = solvent_major
SOLVENT_MINOR = solvent_minor
COSOLVENT = cosolvent
SOLUTE = solute
ELECTROLYTE = electrolyte
ION = ion
DISPERSED_PHASE = dispersed_phase
HBA = hba
HBD = hbd
UNSPECIFIED = unspecified
```

`HBA` and `HBD` are the hydrogen-bond acceptor and donor of a deep
eutectic solvent. The role belongs to the system: one compound can be
the acceptor in one system and the donor in another.

### LotSource

Origin of a chemical lot (ThermoML eSampleSource).

```python
COMMERCIAL = commercial
SYNTHESIZED_BY_AUTHORS = synthesized_by_authors
SYNTHESIZED_BY_OTHERS = synthesized_by_others
REFERENCE_MATERIAL = reference_material
NATURAL_PRODUCT = natural_product
NOT_STATED = not_stated
NO_SAMPLE = no_sample
```

### LotStatus

Why a source does not describe a lot (ThermoML eSampleStatus).

```python
NOT_DESCRIBED = not_described
NO_SAMPLE = no_sample
PREVIOUS_PAPER = previous_paper
UNKNOWN = unknown
```

### Phase

Macroscopic sample state, aligned with IUPAC physical-state nomenclature
where applicable. For full phase-equilibrium topology, link to a
dedicated model via externalReference.

LIQUID denotes a homogeneous single liquid phase. Which compound
constitutes a solid or dispersed phase is expressed via the `phaseOf` /
`observedPhaseOf` fields, never via the enum.

```python
LIQUID = liquid
GAS = gas
SOLID = solid
SUPERCRITICAL = supercritical
BIPHASIC_LIQUID = biphasic_liquid
SUSPENSION = suspension
EMULSION = emulsion
GEL = gel
CRYSTALLIZED = crystallized
PRECIPITATED = precipitated
GLASSY = glassy
DECOMPOSED = decomposed
UNSTABLE = unstable
UNSPECIFIED = unspecified
```

### CompositionType

```python
MOLE_FRACTION = mole_fraction
MASS_FRACTION = mass_fraction
VOLUME_FRACTION = volume_fraction
```

### CompositionClosure

Whether a stored composition is complete (its fractions sum to 1) and, if
not, why. Lets the validator distinguish an intentionally partial
composition from a defective one. Absent on a Composition means COMPLETE
is assumed. Varying compositions carried as scalar per-DataPoint inputs
have no stored marker; their closure is computed per state.

```python
COMPLETE = complete
UNDER_DETERMINED = under_determined
NEEDS_DENSITY = needs_density
MULTI_SOLVENT_MOLALITY = multi_solvent_molality
```

### WaterBasis

Whether a Composition accounts for residual water
(Composition.waterBasis). Absent means NOMINAL.

```python
NOMINAL = nominal
WATER_INCLUDED = water_included
```

### StateConstraint

A physical constraint fixing a Condition's quantity without a numeric
value (Condition.constraint).

```python
SATURATION = saturation
```

### MethodType

```python
EXPERIMENTAL = experimental
SIMULATION = simulation
CORRELATION = correlation
PREDICTION = prediction
LITERATURE = literature
```

### OperationType

```python
LEAST_SQUARES_FIT = least_squares_fit
WEIGHTED_LEAST_SQUARES_FIT = weighted_least_squares_fit
NONLINEAR_REGRESSION = nonlinear_regression
BAYESIAN_INFERENCE = bayesian_inference
ML_PREDICTION = ml_prediction
INTERPOLATION = interpolation
EXTRAPOLATION = extrapolation
AVERAGING = averaging
REPLICATE_AGGREGATION = replicate_aggregation
UNIT_CONVERSION = unit_conversion
OTHER = other
```

### ReferenceType

```python
ENZYMEML = enzymeml
STRENDA = strenda
SPECTRAL = spectral
PHASE_EQUILIBRIUM = phase_equilibrium
MODEL_REPOSITORY = model_repository
POSTERIOR_SAMPLES = posterior_samples
RHEA = rhea
UNIPROT = uniprot
CHEBI = chebi
PUBCHEM = pubchem
XDL = xdl
DOI = doi
URL = url
OTHER = other
```

### UncertaintyType

Aligned with JCGM 100:2008. Default when unspecified: STANDARD_UNCERTAINTY.

```python
STANDARD_UNCERTAINTY = standard_uncertainty
COMBINED_STANDARD_UNCERTAINTY = combined_standard_uncertainty
EXPANDED_UNCERTAINTY = expanded_uncertainty
STANDARD_DEVIATION = standard_deviation
CONFIDENCE_INTERVAL = confidence_interval
CREDIBLE_INTERVAL = credible_interval
FIT_RESIDUAL = fit_residual
```

### EvaluationType

GUM evaluation method (JCGM 100:2008 §4.2–4.3).

```python
TYPE_A = type_a
TYPE_B = type_b
MIXED = mixed
NOT_SPECIFIED = not_specified
```

### CorrelationScope

Across which values an UncertaintyComponent is fully correlated.

```python
POINT = point
SERIES = series
DATASET = dataset
```

### VariableRole

Role of a ModelVariable symbol in a fitted model's equation.

```python
INPUT = input
OUTPUT = output
```

### LimitType

Qualifies a DimensionValue as exact or censored.

```python
EXACT = exact
UPPER_BOUND = upper_bound
LOWER_BOUND = lower_bound
```

### ExtractionMethod

How a record was produced (Curation.extractionMethod).

```python
MANUAL = manual
LLM_EXTRACTED = llm_extracted
THERMOML_IMPORT = thermoml_import
PROGRAMMATIC = programmatic
OTHER = other
```

### ReviewStatus

Review state of a curated record (Curation.reviewStatus).

```python
UNREVIEWED = unreviewed
AUTO_VALIDATED = auto_validated
HUMAN_REVIEWED = human_reviewed
PUBLISHED = published
```

### QuantityKind

One vocabulary; the grouping below states the *typical* role of each
quantity, not a hard constraint. What is independent in an experiment
is decided by the phase rule and the experiment itself, not by the
quantity: tie-line mole fractions, y(T, p, x), a measured water
activity or partial pressure are outputs even though their kinds
typically serve as state variables. Validators MAY flag an atypical
side as INFO, never as an error. The `appliesTo` obligation is a
property of the quantity alone: REQUIRED for component-specific kinds
on input and output dimensions alike, forbidden for the rest — except
DIFFUSION_COEFFICIENT, where the diffusing species is optional.

State variables — typically input dimensions or scalar conditions.

```python
TEMPERATURE = temperature
PRESSURE = pressure
MOLE_FRACTION = mole_fraction
MASS_FRACTION = mass_fraction
VOLUME_FRACTION = volume_fraction
MOLALITY = molality
MOLARITY = molarity
MOLAR_CONCENTRATION = molar_concentration
MASS_CONCENTRATION = mass_concentration
WATER_CONTENT_MASS = water_content_mass
WATER_CONTENT_MOLE = water_content_mole
WATER_ACTIVITY = water_activity
PARTIAL_PRESSURE = partial_pressure
AMOUNT_RATIO_SOLUTE_SOLVENT = amount_ratio_solute_solvent
MASS_RATIO_SOLUTE_SOLVENT = mass_ratio_solute_solvent
SOLUTE_AMOUNT_PER_SOLUTION_MASS = solute_amount_per_solution_mass
```

The last three name one component (`appliesTo` REQUIRED) but are not
simplex fractions and are *not* convertible to a mole fraction by the
composition resolver, so they stay scalar conditions or declared axes
and never enter a `Composition`. `SOLUTE_AMOUNT_PER_SOLUTION_MASS` is
not `MOLALITY`: the denominator is the mass of the solution, not of the
solvent.

Thermophysical properties — typically output dimensions.
Component-specific among them (appliesTo REQUIRED):
ACTIVITY_COEFFICIENT and SELF_DIFFUSION_COEFFICIENT;
DIFFUSION_COEFFICIENT takes an optional appliesTo (the diffusing
species).

```python
DENSITY = density
VISCOSITY = viscosity
KINEMATIC_VISCOSITY = kinematic_viscosity
THERMAL_CONDUCTIVITY = thermal_conductivity
ELECTRICAL_CONDUCTIVITY = electrical_conductivity
SPECIFIC_HEAT_CAPACITY = specific_heat_capacity
MOLAR_HEAT_CAPACITY = molar_heat_capacity
SURFACE_TENSION = surface_tension
INTERFACIAL_TENSION = interfacial_tension
DIFFUSION_COEFFICIENT = diffusion_coefficient
SELF_DIFFUSION_COEFFICIENT = self_diffusion_coefficient
ACTIVITY_COEFFICIENT = activity_coefficient
OSMOTIC_COEFFICIENT = osmotic_coefficient
ISOTHERMAL_COMPRESSIBILITY = isothermal_compressibility
ISOBARIC_EXPANSION_COEFFICIENT = isobaric_expansion_coefficient
SPEED_OF_SOUND = speed_of_sound
REFRACTIVE_INDEX = refractive_index
RELATIVE_PERMITTIVITY = relative_permittivity
MELTING_POINT = melting_point
BOILING_POINT = boiling_point
GLASS_TRANSITION_TEMPERATURE = glass_transition_temperature
EUTECTIC_TEMPERATURE = eutectic_temperature
VAPOR_PRESSURE = vapor_pressure
MOLAR_VOLUME = molar_volume
SPECIFIC_VOLUME = specific_volume
EXCESS_MOLAR_VOLUME = excess_molar_volume
EXCESS_MOLAR_ENTHALPY = excess_molar_enthalpy
MOLAR_ENTHALPY = molar_enthalpy
MOLAR_ENTROPY = molar_entropy
MOLAR_GIBBS_ENERGY = molar_gibbs_energy
PH = ph
ET30 = et30
KAMLET_TAFT_ALPHA = kamlet_taft_alpha
KAMLET_TAFT_BETA = kamlet_taft_beta
KAMLET_TAFT_PI_STAR = kamlet_taft_pi_star
NILE_RED_POLARITY = nile_red_polarity
AMOUNT_DENSITY = amount_density
VOLUMETRIC_HEAT_CAPACITY = volumetric_heat_capacity
MOLAR_CONDUCTIVITY = molar_conductivity
THERMAL_DIFFUSIVITY = thermal_diffusivity
THERMAL_PRESSURE_COEFFICIENT = thermal_pressure_coefficient
JOULE_THOMSON_COEFFICIENT = joule_thomson_coefficient
COMPRESSIBILITY_FACTOR = compressibility_factor
SECOND_VIRIAL_COEFFICIENT = second_virial_coefficient
THIRD_VIRIAL_COEFFICIENT = third_virial_coefficient
MOLAR_ENTHALPY_FUNCTION = molar_enthalpy_function
ACTIVITY = activity
FUGACITY_COEFFICIENT = fugacity_coefficient
OSTWALD_COEFFICIENT = ostwald_coefficient
HENRY_CONSTANT_MOLE_FRACTION = henry_constant_mole_fraction
HENRY_CONSTANT_MOLALITY = henry_constant_molality
HENRY_CONSTANT_CONCENTRATION = henry_constant_concentration
EQUILIBRIUM_CONSTANT_MOLE_FRACTION = equilibrium_constant_mole_fraction
EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE = equilibrium_constant_partial_pressure
THERMODYNAMIC_EQUILIBRIUM_CONSTANT = thermodynamic_equilibrium_constant
```

`AMOUNT_DENSITY` shares its dimension with `MOLAR_CONCENTRATION` and is
a different quantity: the amount of substance per volume of the fluid
as a whole, not of one component, so it takes no `appliesTo`.
`MOLAR_ENTHALPY_FUNCTION` is ThermoML's
`{Hm(T)-Hm(0)}/T` — an entropy by dimension, which is why it cannot be
a molar enthalpy. `ACTIVITY`, `FUGACITY_COEFFICIENT`,
`OSTWALD_COEFFICIENT` and the three Henry constants name one component
(`appliesTo` REQUIRED for the first two, OPTIONAL for the rest, which
sources often report without naming the solute).

`NILE_RED_POLARITY` is E_NR, the molar transition energy of the dye Nile
red (28591/λmax in nm gives kcal/mol). It is not `ET30`: the two dyes
answer to different interactions, the scales run in opposite directions,
and no conversion holds across solvents.

The three Henry constants and the two equilibrium constants are one
quantity per *scale*, because the scale decides the dimension and no
conversion between them exists without the solvent's molar mass and
density. `EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE` has the dimension
kPa^Δν, which the source states as the literal unit string `kPa^n`:
only Δν = 1 has a UCUM code, so any other reaction keeps the raw label
and is stored without a canonical value.

Process and excess quantities — the change of a molar quantity across a
process, and the departure of a mixture from its reference. They are not
the state function of the same name: a molar enthalpy of vaporization
is not a molar enthalpy, and labelling it as one puts a transition
energy beside an absolute one. ThermoML names every quantity below, and
before v3.3.1 the ingest's substring fallback mapped them onto the bare
state function.

Which process a value belongs to is not representable: v3.3.1 states
that a number is a transition enthalpy, not which phases it joins, nor
the dilution limit of an enthalpy of solution. `Method.description` and
`Derivation` carry that prose today. The excess quantities take a
`referenceState` (R3.6) like the two that preceded them; the process
quantities do not, because the ideal mixture is not their reference.
`appliesTo` names the solute where a source gives one (OPTIONAL) for
the solution, dilution and mixing enthalpies, and is forbidden for the
rest: a reaction or a phase change is not a property of one component.

`EXCESS_MOLAR_ENTHALPY` is the enthalpy of mixing of the pure
components, referenced to the ideal mixture, and keeps that name
because that is how sources report it. `MOLAR_ENTHALPY_OF_MIXING` is
ThermoML's "molar enthalpy of mixing with solvent", where one component
is designated the solvent — the same physical change under a different
convention. One kind per name the sources use leaves the choice between
them to a consumer, which is the only place the two conventions can be
told apart.

```python
MOLAR_ENTHALPY_OF_TRANSITION = molar_enthalpy_of_transition
MOLAR_ENTHALPY_OF_VAPORIZATION = molar_enthalpy_of_vaporization
MOLAR_ENTHALPY_OF_SOLUTION = molar_enthalpy_of_solution
MOLAR_ENTHALPY_OF_DILUTION = molar_enthalpy_of_dilution
MOLAR_ENTHALPY_OF_MIXING = molar_enthalpy_of_mixing
MOLAR_ENTHALPY_OF_REACTION = molar_enthalpy_of_reaction
MOLAR_ENTROPY_OF_REACTION = molar_entropy_of_reaction
MOLAR_GIBBS_ENERGY_OF_REACTION = molar_gibbs_energy_of_reaction
MOLAR_INTERNAL_ENERGY_OF_REACTION = molar_internal_energy_of_reaction
SPECIFIC_INTERNAL_ENERGY_OF_REACTION = specific_internal_energy_of_reaction
EXCESS_MOLAR_GIBBS_ENERGY = excess_molar_gibbs_energy
EXCESS_MOLAR_HEAT_CAPACITY = excess_molar_heat_capacity
```

Relative molar quantities — one component's contribution to a mixture
property. An apparent molar quantity is the whole mixture's departure
from the pure solvent assigned to the solute, so it is undefined
without a `referenceState` (R3.6) and takes `standardState =
"pure solvent"`; a partial molar quantity is a derivative at
composition and needs none. A partial molar quantity names its
component (`appliesTo` REQUIRED, which sources state); an apparent
molar one is the solute's, and that is what sources leave implied —
ThermoML names the *solvent* on the property instead — so there it is
OPTIONAL. Before v3.3.2 the ingest refused these names outright,
because the substring fallback would have read them as the bare molar
quantity.

```python
APPARENT_MOLAR_VOLUME = apparent_molar_volume
APPARENT_MOLAR_ENTHALPY = apparent_molar_enthalpy
APPARENT_MOLAR_HEAT_CAPACITY = apparent_molar_heat_capacity
PARTIAL_MOLAR_VOLUME = partial_molar_volume
PARTIAL_MOLAR_ENTHALPY = partial_molar_enthalpy
```

Measurement parameters — parametrize the observation, not the
thermodynamic state. Valid as input dimensions when genuinely scanned
(dispersion n(λ), dielectric spectra ε(f), flow curves η(γ̇)) and, held
fixed per series, as conditions bound to such a declared axis. A fixed
instrument setting belongs in `Method.parameter`; a free metadata
condition of these kinds is forbidden.

```python
WAVELENGTH = wavelength
FREQUENCY = frequency
SHEAR_RATE = shear_rate
```

# 10. Changelog

## FAIRFluids 1.0

The first released version of this schema, and the version every document
written from now on declares (`version` = '1.0'). Its content is that of the
internal draft 3.4 described below.

**Version numbers.** FAIRFluids 0.x is the schema of the first publication
(Gabriel & Pleiss, J. Chem. Eng. Data 2026; tag `jced-2026` of the
repository, the last 0.x state tag `v0.1.0`).
The schema was then developed further in drafts numbered 3.0 to 3.4, which
were never released; the sections below keep their history under those
numbers. The schema and the `fairfluids` package now share one version line,
starting at 1.0.

**Breaking against 0.x, without migration.** A 0.x document (a root
`fluid` list, its version an object of `versionMajor`/`versionMinor`) is
refused by every reader; it is re-ingested from its source. Documents of the
drafts 3.3 and 3.4 are read as 1.0, under the conditions of v3.4 below;
earlier drafts are refused.

## v3.3.2 → v3.4

**The physical sample is its own entity.** Until v3.3 a `Series` was the
sample: it carried `preparation` inline. A batch measured in two datasets
(density and viscosity) therefore appeared as two unrelated
preparations. v3.4 adds a document-level `Sample` (`sampleID`,
`preparation`, `externalReference`), referenced by `Series.sampleID`.
`Series.preparation` is removed; what happens to a sample after
preparation stays per series (`sampleStorage`).

**Purity belongs to the chemical lot, not to the mixture.** ThermoML
states purity per lot of a source chemical (Compound/Sample), as an
ordered purification history; 49 % of the lots in the 11 921-file
reference corpus have two or more stages. `ComponentPurity` (one flat
record, copied into every preparation) is replaced by
`Compound.lot: ChemicalLot[]` with `PurificationStep[]`, and
`Preparation.sourceLot` references the lots a sample was mixed from. New
enums `LotSource` and `LotStatus`; `ReferenceType` gains `XDL` for
executable preparation and purification protocols.

**Input parameters and output properties.** `StateSpace.inputDimension`
and `outputDimension` are renamed `inputParameter` and `outputProperty`,
the terms of FAIRFluids 0.x and ThermoML. The structure is unchanged: both
are lists of `Dimension`, and the role, not the quantity, decides which
list an axis belongs to. `DataPoint.inputValue`/`outputValue` keep their
names, which pair with the new ones by prefix.

**MIDES fields** (Minimum Information for DES Experiments), all optional:
`Sample.preparedAt`, `derivedFrom`, `reuseCycle`, `recoveryMethod`,
`recoveredFraction` (sample age and solvent reuse); `Preparation.weighing:
Weighing[]` (mass per lot and balance resolution) and
`waterContentMethodID`, also on `SampleStorage`;
`Preparation.nominalComposition` (as mixed, next to the composition as
measured in each Series); `ChemicalLot.productNumber`
and `lotNumber`; `ComponentRole` `HBA` and `HBD`. An apparent pH is a
`Method.parameter` convention (key `pHScale`, value 'apparent'), not a quantity of
its own: ThermoML knows one pH, and a second kind would collapse on export.

**Nile red polarity.** `QuantityKind` gains `NILE_RED_POLARITY` (E_NR),
a polarity scale common for deep eutectic solvents.

**Breaking, without migration.** Documents are re-ingested from their
source. A reader refuses a document whose series still carry
`preparation`, or whose state spaces still use `inputDimension` /
`outputDimension`, instead of silently dropping them.

## v3.3.1 → v3.3.2

Additive: 29 more `QuantityKind` members, and with them every property
name in the 11923-file ThermoML reference corpus now resolves — 105 of
105, where before 29 of them were dropped with a warning.

**What the fallback guard made visible.** v3.3.1 stopped the ingest
reading a name as the quantity it merely contains. That turned silent
mislabelling into a measurable gap, and this closes it: the bulk
properties (`AMOUNT_DENSITY`, `VOLUMETRIC_HEAT_CAPACITY`,
`MOLAR_CONDUCTIVITY`, `THERMAL_DIFFUSIVITY`,
`THERMAL_PRESSURE_COEFFICIENT`, `JOULE_THOMSON_COEFFICIENT`,
`COMPRESSIBILITY_FACTOR`, the two virial coefficients,
`MOLAR_ENTHALPY_FUNCTION`), the component-specific ones (`ACTIVITY`,
`FUGACITY_COEFFICIENT`, `OSTWALD_COEFFICIENT`, the five relative molar
quantities), the constants (three Henry scales, two equilibrium
constants, the thermodynamic one), the three composition measures that
are not simplex fractions, and two reaction internal energies.

**One kind per scale.** A Henry constant on the mole-fraction, molality
and concentration scale are three quantities, not one in three units:
the scale sets the dimension and converting between them needs the
solvent's molar mass and density. The same holds for the equilibrium
constants.

**`appliesTo` follows what sources state, not what is ideal.** Every
obligation here was set against the corpus rather than from first
principles, because an obligation a source cannot meet makes honest
documents invalid. Partial molar quantities name their component and
are REQUIRED; apparent molar ones are the solute's, but ThermoML names
the *solvent* on the property, so they are OPTIONAL — as are the Henry
constants, the Ostwald coefficient and molar conductivity, which 302 of
310 declarations report with a solvent and no solute.

**`referenceState` now depends on the quantity.** R3.6 says a relative
quantity is undefined without one; it does not say which. The excess
quantities are referenced to the ideal mixture, the apparent molar ones
to the pure solvent, and a process quantity to its process — which the
model cannot state, so it requires none rather than being given a wrong
one. `quantity_rules.default_reference_state` is the single table.

## v3.3 → v3.3.1

Additive: ten `QuantityKind` members, no field or type changed, so a
v3.3 document stays valid.

**Process and excess quantities get their own kinds.** `MOLAR_ENTHALPY_OF_`
`{TRANSITION, VAPORIZATION, SOLUTION, DILUTION, MIXING, REACTION}`,
`MOLAR_ENTROPY_OF_REACTION`, `MOLAR_GIBBS_ENERGY_OF_REACTION`,
`EXCESS_MOLAR_GIBBS_ENERGY` and `EXCESS_MOLAR_HEAT_CAPACITY`. A ThermoML
corpus of 11923 files declares them 6500 times; the ingest's substring
fallback had been reading each as the bare state function, so a 40 kJ/mol
enthalpy of vaporization was stored as a molar enthalpy. The fallback now
refuses a name whose discarded words change the quantity, which is why
these kinds had to exist: without them the only honest alternative was to
drop the property, and 337 of those files hold nothing else.

The ingest keeps one entry per name a source uses rather than merging
near-synonyms, so `EXCESS_MOLAR_ENTHALPY` (mixing of the pure components)
and `MOLAR_ENTHALPY_OF_MIXING` (ThermoML's "mixing with solvent") stay
apart. Still not representable, and the reason these are the last
additions rather than a redesign: which phases a transition joins, and
the dilution limit of an enthalpy of solution.

## v3.2.1 → v3.3

Closes the lossless gaps found by a 14-point audit of v3.2 against the
validator, the ThermoML ingest, and the consumers (decisions D1 to D13,
cited in the code as "v3.3 D1" and so on).

**Signature completeness.** Composition coordinates are always declared
as input dimensions, also when fixed per series; `CompositionEntry`
gained `dimensionID` to bind fixed entries to their axes. Input-vector
assembly is now one uniform ID join (scalar conditions + composition
entries + per-point values). `datapointID` is document-unique (it was
series-unique yet referenced document-wide).

**Measurement parameters.** `Method.parameter` (KeyValue[]) records
fixed instrument settings; new QuantityKinds WAVELENGTH / FREQUENCY /
SHEAR_RATE serve genuinely scanned parameters as input dimensions. The
input/output partition of QuantityKind is demoted to advisory — what is
independent is decided by the experiment (phase rule) — legalizing
y(T,p,x), tie-line fractions and measured water activities as outputs;
the appliesTo obligation now keys on the quantity alone.

**Output basis & composition semantics.** `Dimension.molarBasis` (new
classes MolarBasis / MolarBasisConstituent) declares the
pseudo-component mole of molar and excess quantities.
`Composition.waterBasis` (NOMINAL | WATER_INCLUDED) distinguishes
as-weighed from Karl-Fischer-corrected compositions.
`Composition.phase` and `Condition.phase` give fixed values a phase
context; the new Condition `constraint` form (StateConstraint,
SATURATION) expresses saturation conditions without a fabricated
number. The stale UNIT_CONVERSION-Derivation sentence was removed:
entry-level `sourceBasis`/`sourceValue`/`sourceUnit` is the single
canonical encoding for composition conversions.

**Uncertainty.** `Uncertainty.relativeValue` preserves relatively
reported figures. New class `UncertaintyComponent` on Dimension with
`correlationScope` (POINT | SERIES | DATASET) separates systematic
from random error sources; (name, scope) is the correlation key across
axes. Per-value uncertainty stays the combined marginal.

**Derivation granularity.** Derivation is hoisted to document level and
referenced by `derivationID` from Dimension (derived column), DataPoint
(non-primary point) and DimensionValue (single value), most specific
wins; new `sourceDimension` captures row-wise derivations (ρ → V^E).
The inline `DataPoint.derivation` was replaced by the reference.

**Analysis layer.** `FittedModel.variable` (new class ModelVariable,
enum VariableRole) binds equation symbols to axes and units;
`FittedModel.externalReference` plus ReferenceType.POSTERIOR_SAMPLES
links posterior draws; `FittedParameter.appliesToSeries` binds
partial-pooling parameters without naming conventions.

**Coexisting phases.** The single-DataPoint encoding
(phase-differentiated dimensions) is the stated preference; a
phaseGroup member MUST NOT carry values of more than one phase (no
mixed encodings). The field itself stays; removal is re-evaluated in
v3.4.

**Prose repairs.** Principle 3 and the Series description reflect the
composition-lineage model; "sum to 1 by construction" is qualified by
`closure`; "absence encodes zero" is explicitly conditional on a
COMPLETE closure.

## v3.2 → v3.2.1

**Required fields.** Structurally-required attributes are now marked with
md-models' `__bold__` syntax, so the generated model enforces them at
construction: the identifier of every referenceable object, plus
`Dimension.quantity`/`unit`, `DataSet.systemID`/`stateSpaceID`,
`DimensionValue.value`, `CompositionEntry.compoundID`/`value`,
`Composition.type`, `Derivation.operationType` and
`FittedParameter.name`/`value`.

Deliberately left optional: `UnitDefinition.ucumCode` (the ThermoML ingest
keeps an unmappable unit's raw label rather than discarding it),
`Composition.compositionID` (a Condition holds at most one Composition, so
the id carries no information), and all bibliographic / document-level
metadata, so that incrementally built documents stay serializable.

Note that a *required list* is not enforceable: md-models emits
`default_factory=list` for it either way. The markers on `StateSpace`'s
dimension lists, `Composition.entry` and `FittedModel.parameter` therefore
state intent; the validator owns "at least one entry".

**`FittedModel.covariance` is `float[]`, not `float[][]`.** The nested type
was never representable — md-models silently collapses two-dimensional
arrays in both the Pydantic and the JSON-Schema target. The stored form is
documented as flattened row-major over the leading k of `parameter`
(`len == k²`), which is what the analysis stack has always written.

## v3.1 → v3.2

Series & composition (design principle 3): a Series is now one
*continuous physical sample lineage*, so composition may vary in situ
within one series (titration) and then appears as an input dimension;
otherwise composition stays fixed in `condition`, as before. Fluid
identity (System + composition + phase) is stated as a *derived
projection* for ML keys and KG nodes, not stored identity — resolving
whether "each fluid is unique" belongs in the schema (it does not).

State-space ordering: array position no longer carries meaning;
Dimension gained `axisIndex` for canonical input/output vector assembly.
StateSpace deduplication is demoted to a builder/store optimization,
not an authoring or ingest obligation.

Method precedence collapsed from three levels to two: `DataSet.methodID`
default, optional `Dimension.methodID` override. `Series.methodOverrideID`
was removed (a series with a different instrument is its own DataSet).

Composition simplified: `impliedComponent` removed from the stored form;
only compounds actually present (non-zero fraction) are serialized.
Convenience input forms (single binary fraction, solvent basis, ratios)
are expanded to explicit whole-sample fractions by the ingest adapter,
with the original recorded via a UNIT_CONVERSION Derivation.

`Component.role` is now explicitly nominal/advisory — never consumed by
analysis, since roles are composition-dependent and often undefined for
n-ary fluids.

Analysis layer (new): `FittedModel` and `FittedParameter` bring empirical
correlations fitted to the document's own data in scope — jointly
estimated parameters with `covariance` (for VFT B–T0, E_a–V0
propagation), GUM uncertainty via the existing Uncertainty class, fit
configuration and diagnostics as KeyValue lists, and source-data
references. Design principle 6 was clarified: fits of the contained data
are embedded; foreign EoS/force-field parameters stay external.
`Derivation` gained `sourceFittedModel` so points evaluated from a fit
are traceable.

Data provenance (new): `Curation` records who produced a record, how
(`ExtractionMethod`, including `llm_extracted`), with which tool and
version, a `sourceHash`, `reviewStatus`, and an optional extractor
`confidence`. Set as a document default and overridable per DataSet.
New enums: `ExtractionMethod`, `ReviewStatus`.

## v3.0 → v3.1

Consistency fixes: `Identifier` is now formally defined; `Version` is a
semver string; Method is hoisted to document level and referenced by
methodID everywhere (DataSet.methodID, Series.methodOverrideID,
Dimension.methodID), completing the define-once pattern and repairing
the previously dangling precedence chain; Condition gained `dimensionID`
so input-vector assembly is a pure ID join; scopes of `replicateGroup`
(DataSet) and `phaseGroup` (Series) are now explicit; `appliesTo`
requirements are annotated per QuantityKind; HOMOGENEOUS_LIQUID was
removed (LIQUID is defined as homogeneous); POLARITY was replaced by
ET30 and Kamlet–Taft scales.

Per-point observations: DataPoint gained `observedPhase` /
`observedPhaseOf` to record phase changes (e.g. crystallization) at
individual points of a scan.

ThermoML ingest completeness: Compound gained `casNumber` and
`molecularFormula`; Preparation gained structured `componentPurity`
(new class ComponentPurity); Dimension gained `referenceState` (new
class ReferenceState) and `phaseOf`; Uncertainty supports asymmetric
bounds (lowerValue/upperValue); DimensionValue gained `limitType`
(censored values) and `reportedDigits`; Citation gained a generic
`identifier` list (TRCRefID, CODEN, ISSN, …). Composition is defined as
whole-sample basis with normative normalization of solvent-basis and
ratio representations; `impliedComponent` MUST be expanded by
validators, exporters, and the knowledge-graph projection.

Human readability: optional `name`/`description` on System, DataSet,
StateSpace, and Series; FAIRFluidsDocument gained `documentID` for
namespacing in multi-document stores; KeyValue gained `numericValue`
for typed metric queries.
