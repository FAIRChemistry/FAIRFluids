---
hide:
    - navigation
---

# FAIRFluids data model (v3.3)

This page provides comprehensive information about the structure and components of the data model, including detailed descriptions of the types and their properties, information on enumerations, and an overview of the ontologies used and their associated prefixes. Below, you will find a graph that visually represents the overall structure of the data model.

??? quote "Graph"
    ``` mermaid
    flowchart TB
        fairfluidsdocument(FAIRFluidsDocument)
        citation(Citation)
        author(Author)
        compound(Compound)
        system(System)
        component(Component)
        statespace(StateSpace)
        dimension(Dimension)
        domain(Domain)
        referencestate(ReferenceState)
        molarbasis(MolarBasis)
        molarbasisconstituent(MolarBasisConstituent)
        dataset(DataSet)
        series(Series)
        condition(Condition)
        composition(Composition)
        compositionentry(CompositionEntry)
        datapoint(DataPoint)
        dimensionvalue(DimensionValue)
        method(Method)
        derivation(Derivation)
        keyvalue(KeyValue)
        externalreference(ExternalReference)
        preparation(Preparation)
        componentpurity(ComponentPurity)
        samplestorage(SampleStorage)
        unitdefinition(UnitDefinition)
        baseunit(BaseUnit)
        uncertainty(Uncertainty)
        uncertaintycomponent(UncertaintyComponent)
        fittedmodel(FittedModel)
        modelvariable(ModelVariable)
        fittedparameter(FittedParameter)
        curation(Curation)
        littype(LitType)
        componentrole(ComponentRole)
        phase(Phase)
        compositiontype(CompositionType)
        compositionclosure(CompositionClosure)
        waterbasis(WaterBasis)
        stateconstraint(StateConstraint)
        methodtype(MethodType)
        operationtype(OperationType)
        referencetype(ReferenceType)
        uncertaintytype(UncertaintyType)
        evaluationtype(EvaluationType)
        correlationscope(CorrelationScope)
        variablerole(VariableRole)
        limittype(LimitType)
        extractionmethod(ExtractionMethod)
        reviewstatus(ReviewStatus)
        quantitykind(QuantityKind)
        fairfluidsdocument(FAIRFluidsDocument) --> citation(Citation)
        fairfluidsdocument(FAIRFluidsDocument) --> curation(Curation)
        fairfluidsdocument(FAIRFluidsDocument) --> compound(Compound)
        fairfluidsdocument(FAIRFluidsDocument) --> system(System)
        fairfluidsdocument(FAIRFluidsDocument) --> statespace(StateSpace)
        fairfluidsdocument(FAIRFluidsDocument) --> method(Method)
        fairfluidsdocument(FAIRFluidsDocument) --> derivation(Derivation)
        fairfluidsdocument(FAIRFluidsDocument) --> dataset(DataSet)
        fairfluidsdocument(FAIRFluidsDocument) --> externalreference(ExternalReference)
        citation(Citation) --> littype(LitType)
        citation(Citation) --> author(Author)
        citation(Citation) --> keyvalue(KeyValue)
        system(System) --> component(Component)
        component(Component) --> componentrole(ComponentRole)
        statespace(StateSpace) --> dimension(Dimension)
        statespace(StateSpace) --> dimension(Dimension)
        dimension(Dimension) --> quantitykind(QuantityKind)
        dimension(Dimension) --> unitdefinition(UnitDefinition)
        dimension(Dimension) --> phase(Phase)
        dimension(Dimension) --> referencestate(ReferenceState)
        dimension(Dimension) --> domain(Domain)
        dimension(Dimension) --> molarbasis(MolarBasis)
        dimension(Dimension) --> uncertaintycomponent(UncertaintyComponent)
        referencestate(ReferenceState) --> unitdefinition(UnitDefinition)
        referencestate(ReferenceState) --> unitdefinition(UnitDefinition)
        molarbasis(MolarBasis) --> molarbasisconstituent(MolarBasisConstituent)
        dataset(DataSet) --> citation(Citation)
        dataset(DataSet) --> series(Series)
        dataset(DataSet) --> fittedmodel(FittedModel)
        dataset(DataSet) --> curation(Curation)
        dataset(DataSet) --> externalreference(ExternalReference)
        series(Series) --> condition(Condition)
        series(Series) --> phase(Phase)
        series(Series) --> preparation(Preparation)
        series(Series) --> samplestorage(SampleStorage)
        series(Series) --> externalreference(ExternalReference)
        series(Series) --> datapoint(DataPoint)
        condition(Condition) --> quantitykind(QuantityKind)
        condition(Condition) --> unitdefinition(UnitDefinition)
        condition(Condition) --> uncertainty(Uncertainty)
        condition(Condition) --> phase(Phase)
        condition(Condition) --> stateconstraint(StateConstraint)
        condition(Condition) --> composition(Composition)
        composition(Composition) --> compositiontype(CompositionType)
        composition(Composition) --> compositionclosure(CompositionClosure)
        composition(Composition) --> waterbasis(WaterBasis)
        composition(Composition) --> phase(Phase)
        composition(Composition) --> compositionentry(CompositionEntry)
        compositionentry(CompositionEntry) --> uncertainty(Uncertainty)
        compositionentry(CompositionEntry) --> unitdefinition(UnitDefinition)
        datapoint(DataPoint) --> dimensionvalue(DimensionValue)
        datapoint(DataPoint) --> dimensionvalue(DimensionValue)
        datapoint(DataPoint) --> phase(Phase)
        dimensionvalue(DimensionValue) --> limittype(LimitType)
        dimensionvalue(DimensionValue) --> uncertainty(Uncertainty)
        method(Method) --> methodtype(MethodType)
        method(Method) --> keyvalue(KeyValue)
        derivation(Derivation) --> operationtype(OperationType)
        derivation(Derivation) --> externalreference(ExternalReference)
        derivation(Derivation) --> keyvalue(KeyValue)
        derivation(Derivation) --> keyvalue(KeyValue)
        keyvalue(KeyValue) --> unitdefinition(UnitDefinition)
        externalreference(ExternalReference) --> referencetype(ReferenceType)
        preparation(Preparation) --> unitdefinition(UnitDefinition)
        preparation(Preparation) --> unitdefinition(UnitDefinition)
        preparation(Preparation) --> componentpurity(ComponentPurity)
        preparation(Preparation) --> externalreference(ExternalReference)
        componentpurity(ComponentPurity) --> compositiontype(CompositionType)
        componentpurity(ComponentPurity) --> unitdefinition(UnitDefinition)
        samplestorage(SampleStorage) --> unitdefinition(UnitDefinition)
        samplestorage(SampleStorage) --> unitdefinition(UnitDefinition)
        samplestorage(SampleStorage) --> unitdefinition(UnitDefinition)
        unitdefinition(UnitDefinition) --> baseunit(BaseUnit)
        uncertainty(Uncertainty) --> uncertaintytype(UncertaintyType)
        uncertainty(Uncertainty) --> evaluationtype(EvaluationType)
        uncertaintycomponent(UncertaintyComponent) --> uncertaintytype(UncertaintyType)
        uncertaintycomponent(UncertaintyComponent) --> evaluationtype(EvaluationType)
        uncertaintycomponent(UncertaintyComponent) --> correlationscope(CorrelationScope)
        fittedmodel(FittedModel) --> quantitykind(QuantityKind)
        fittedmodel(FittedModel) --> modelvariable(ModelVariable)
        fittedmodel(FittedModel) --> operationtype(OperationType)
        fittedmodel(FittedModel) --> fittedparameter(FittedParameter)
        fittedmodel(FittedModel) --> condition(Condition)
        fittedmodel(FittedModel) --> domain(Domain)
        fittedmodel(FittedModel) --> keyvalue(KeyValue)
        fittedmodel(FittedModel) --> keyvalue(KeyValue)
        fittedmodel(FittedModel) --> externalreference(ExternalReference)
        modelvariable(ModelVariable) --> variablerole(VariableRole)
        modelvariable(ModelVariable) --> quantitykind(QuantityKind)
        modelvariable(ModelVariable) --> unitdefinition(UnitDefinition)
        fittedparameter(FittedParameter) --> unitdefinition(UnitDefinition)
        fittedparameter(FittedParameter) --> quantitykind(QuantityKind)
        fittedparameter(FittedParameter) --> uncertainty(Uncertainty)
        curation(Curation) --> extractionmethod(ExtractionMethod)
        curation(Curation) --> reviewstatus(ReviewStatus)

        click fairfluidsdocument "#fairfluidsdocument" "Go to FAIRFluidsDocument"
        click citation "#citation" "Go to Citation"
        click author "#author" "Go to Author"
        click compound "#compound" "Go to Compound"
        click system "#system" "Go to System"
        click component "#component" "Go to Component"
        click statespace "#statespace" "Go to StateSpace"
        click dimension "#dimension" "Go to Dimension"
        click domain "#domain" "Go to Domain"
        click referencestate "#referencestate" "Go to ReferenceState"
        click molarbasis "#molarbasis" "Go to MolarBasis"
        click molarbasisconstituent "#molarbasisconstituent" "Go to MolarBasisConstituent"
        click dataset "#dataset" "Go to DataSet"
        click series "#series" "Go to Series"
        click condition "#condition" "Go to Condition"
        click composition "#composition" "Go to Composition"
        click compositionentry "#compositionentry" "Go to CompositionEntry"
        click datapoint "#datapoint" "Go to DataPoint"
        click dimensionvalue "#dimensionvalue" "Go to DimensionValue"
        click method "#method" "Go to Method"
        click derivation "#derivation" "Go to Derivation"
        click keyvalue "#keyvalue" "Go to KeyValue"
        click externalreference "#externalreference" "Go to ExternalReference"
        click preparation "#preparation" "Go to Preparation"
        click componentpurity "#componentpurity" "Go to ComponentPurity"
        click samplestorage "#samplestorage" "Go to SampleStorage"
        click unitdefinition "#unitdefinition" "Go to UnitDefinition"
        click baseunit "#baseunit" "Go to BaseUnit"
        click uncertainty "#uncertainty" "Go to Uncertainty"
        click uncertaintycomponent "#uncertaintycomponent" "Go to UncertaintyComponent"
        click fittedmodel "#fittedmodel" "Go to FittedModel"
        click modelvariable "#modelvariable" "Go to ModelVariable"
        click fittedparameter "#fittedparameter" "Go to FittedParameter"
        click curation "#curation" "Go to Curation"
        click littype "#littype" "Go to LitType"
        click componentrole "#componentrole" "Go to ComponentRole"
        click phase "#phase" "Go to Phase"
        click compositiontype "#compositiontype" "Go to CompositionType"
        click compositionclosure "#compositionclosure" "Go to CompositionClosure"
        click waterbasis "#waterbasis" "Go to WaterBasis"
        click stateconstraint "#stateconstraint" "Go to StateConstraint"
        click methodtype "#methodtype" "Go to MethodType"
        click operationtype "#operationtype" "Go to OperationType"
        click referencetype "#referencetype" "Go to ReferenceType"
        click uncertaintytype "#uncertaintytype" "Go to UncertaintyType"
        click evaluationtype "#evaluationtype" "Go to EvaluationType"
        click correlationscope "#correlationscope" "Go to CorrelationScope"
        click variablerole "#variablerole" "Go to VariableRole"
        click limittype "#limittype" "Go to LimitType"
        click extractionmethod "#extractionmethod" "Go to ExtractionMethod"
        click reviewstatus "#reviewstatus" "Go to ReviewStatus"
        click quantitykind "#quantitykind" "Go to QuantityKind"
    ```


## Ontologies
- [schema](https://schema.org/)
- [unit](http://qudt.org/vocab/unit/)
- [prov](http://www.w3.org/ns/prov#)
- [qudt](http://qudt.org/schema/qudt/)
- [quantitykind](http://qudt.org/vocab/quantitykind/)


## Types


### FAIRFluidsDocument
The top-level container. Bundles the chemical entities, the systems they form, the reusable state-space definitions, and the datasets that report measured properties. A document organizes knowledge; it does not itself describe physics.

__documentID__ `string`

- Globally unique identifier for this document (e.g. a DOI-derived slug or UUID). Namespaces all local identifiers when multiple documents are merged into one store or knowledge graph.


__version__ `string`

- Schema version this document conforms to, as a semantic version string (e.g. '1.0'). Which software wrote the document is recorded in Curation.tool and Curation.toolVersion.


__citation__ [`Citation`](#citation)

- Default bibliographic source for the whole document. Individual datasets may override it.


__curation__ [`Curation`](#curation)

- Default data-provenance / curation context for the whole document (who produced this record, how, with which tool, review status). Individual datasets may override it. Distinct from  (the scientific source) and from  (how the data themselves were measured): this describes how the record  came to exist.


__compound__ [`list[Compound]`](#compound)

- Every chemical entity referenced anywhere in the document. Compounds are defined once here and referenced by ID.


__system__ [`list[System]`](#system)

- Every chemical system (compositional identity) referenced in the document. Systems are defined once here and referenced by ID.


__stateSpace__ [`list[StateSpace]`](#statespace)

- Reusable state-space definitions. A dataset references one of these by ID rather than declaring it inline, so that datasets sharing an identical function signature share one definition.


__method__ [`list[Method]`](#method)

- Every method referenced in the document. Methods are defined once here and referenced by methodID, mirroring the define-once pattern of compounds, systems, and state spaces.


__derivation__ [`list[Derivation]`](#derivation)

- Every derivation referenced in the document, defined once and referenced by derivationID from dimensions, data points, or single values. A derivation shared by a whole derived column is thus written once, not per row.


__dataset__ [`list[DataSet]`](#dataset)

- The measured data, grouped into datasets.


__externalReference__ [`list[ExternalReference]`](#externalreference)

- Document-level links to records in other data models.


------

### Citation
Bibliographic metadata for a data source.

__doi__ `string`

- Digital Object Identifier. The preferred persistent identifier; provide it whenever one exists.


__litType__ [`LitType`](#littype)

- Type of source document.


__title__ `string`

- Title of the cited work.


__author__ [`list[Author]`](#author)

- Ordered list of authors.


__publicationYear__ `string`

- Year of publication (ISO 8601 year, e.g. '2024').


__pubName__ `string`

- Name of the journal, book, or conference.


__volume__ `string`

- Volume identifier, if applicable.


__page__ `string`

- Page range, e.g. '123-135'.


__url__ `string`

- Direct URL to the publication landing page.


__identifier__ [`list[KeyValue]`](#keyvalue)

- Additional source identifiers without a dedicated field (e.g. TRCRefID, CODEN, ISSN, ISBN, patent number). Preserves ThermoML bibliographic detail without widening the core.


------

### Author


__givenName__ `string`

- Given (first) name.


__familyName__ `string`

- Family (last) name.


__orcid__ `string`

- ORCID iD in the canonical form '0000-0000-0000-0000'.


__email__ `string`

- Contact email.


__affiliation__ `string`

- Institutional affiliation at time of publication.


------

### Compound
A chemical entity identified by structure. Compounds are defined once at document level and referenced by everywhere else. They carry no state and no amount — only identity and structural descriptors.

__compoundID__* `string`

- Document-unique identifier. Stable, human-readable recommended (e.g. 'water', 'chcl'). MUST be unique among all compounds in the document.


__standardInChIKey__ `string`

- The InChIKey — the canonical identity anchor for this compound. Two compounds with the same InChIKey are the same substance. Strongly recommended as the primary chemical identity.


__standardInChI__ `string`

- Full standard InChI string.


__smiles__ `string`

- Canonical SMILES.


__selfies__ `string`

- SELFIES encoding. Recommended for ML pipelines.


__iupacName__ `string`

- Standardized IUPAC name.


__commonName__ `string`

- Short human-readable name.


__pubChemID__ `integer`

- PubChem CID for external cross-reference.


__casNumber__ `string`

- CAS Registry Number (e.g. '67-48-1'). Strongly recommended: ThermoML/TRC records are keyed by CAS RegNum, so this field makes ThermoML ingest lossless and offline.


__molecularFormula__ `string`

- Molecular formula in Hill notation (e.g. 'C5H14ClNO').


__molecularWeight__ `float`

- Molar mass in g/mol. Enables mass↔mole conversion and ML feature extraction.


__charge__ `integer`

- Net molecular charge. Defaults to 0. Required for ions.


__tag__ `list[string]`

- Free-form descriptors, not interpreted by the schema. Useful for grouping and ML features (e.g. 'hbd', 'hba', 'ionic', 'protic'). Vocabulary agreed per project.


------

### System
The compositional identity of a fluid: which compounds may be present and in what structural role. A System declares membership , not amount — the amounts (compositions) live in each Series. Defined once at document level, referenced by .

__systemID__* `string`

- Document-unique identifier. MUST be unique among all systems in the document.


__name__ `string`

- Optional human-readable name (e.g. 'Glyceline', 'ChCl/water'). For browsing and display; carries no semantics.


__description__ `string`

- Optional free-text description of the system.


__component__ [`list[Component]`](#component)

- One entry per compound that participates in this system. A pure substance has exactly one component; a mixture has two or more. A compound appears at most once in a system's component list.


------

### Component
A compound's membership in a system, with an optional structural role.

__compoundID__* `string`

- References Compound.compoundID. MUST resolve to a compound defined in the document.


__role__ [`ComponentRole`](#componentrole)

- Optional, nominal/advisory only . A human orientation hint, never consumed by analysis: roles are composition-dependent (in a DES/water mixture, water is a minor cosolvent at low water content and the dominant solvent at high water content) and often undefined for n-ary fluids. The dominant component is derivable from the composition when needed. Domain-specific semantics (substrate, catalyst, drug, …) belong in linked external documents, not here.


------

### StateSpace
Declares the signature of the function f: R^n → R^m that a dataset samples: which quantities are the independent inputs (the state) and which are the observed outputs (the properties). Defined once at document level; datasets reference it by ID. Datasets with an identical signature MAY share one definition, but this deduplication is a store optimization performed by the builder — authors and ingest adapters emit a StateSpace per dataset and a canonicalization pass merges identical ones. Consumers never depend on sharing having happened. Because FAIRFluids is equilibrium-only, state inputs are always intensive state variables (temperature, pressure, composition) — never time. Composition coordinates are always declared here, one dimension per compound whose fraction is part of the state, also when the composition is fixed per series (the fixed values then bind via ). A third axis class, measurement parameters (wavelength, frequency, shear rate), parametrizes the observation rather than the thermodynamic state: declared as input dimensions only when genuinely scanned; fixed instrument settings belong in .

__stateSpaceID__* `string`

- Document-unique identifier. MUST be unique among all state spaces in the document.


__name__ `string`

- Optional human-readable name (e.g. 'T-scan -> density, viscosity').


__inputParameter__* [`list[Dimension]`](#dimension)

- The independent axes — the n in R^n. At least one input dimension is required. Array position carries NO meaning; the canonical input-vector ordering for ML is given by each Dimension's  (or, if unset, by sorting on ).


__outputProperty__* [`list[Dimension]`](#dimension)

- The observed properties — the m in R^m. At least one output dimension is required. As for inputs, ordering is carried by , not by array position.


------

### Dimension
A single axis of a state space, either input or output. Binds a physical quantity to a unit, and — for compositional or phase-resolved axes — to the compound and/or phase it refers to. Every DimensionValue in a DataPoint references a Dimension by ; that reference carries the quantity, unit, compound, and phase, so the value itself stays a bare number.

__dimensionID__* `string`

- Identifier unique within its StateSpace. Used to bind values in DataPoints to this axis.


__axisIndex__ `integer`

- Optional explicit ordinal for canonical vector assembly (0-based). Within a StateSpace, input dimensions and output dimensions are indexed independently; where present, indices MUST be unique and contiguous within their group. When omitted for all dimensions of a group, consumers order that group by . Replaces reliance on array position.


__quantity__* [`QuantityKind`](#quantitykind)

- The physical quantity this axis represents.


__unit__* [`UnitDefinition`](#unitdefinition)

- The unit of values along this axis.


__appliesTo__ `string`

- For component-specific quantities (mole fraction, mass fraction, partial pressure, activity coefficient, …), references the Compound the axis describes. REQUIRED for such quantities — on input AND output dimensions alike — and forbidden otherwise (see the QuantityKind section).


__phase__ [`Phase`](#phase)

- For phase-resolved data (VLE / LLE / SLE), the phase in which this quantity is measured. Two dimensions may share the same quantity and appliesTo but differ in phase (e.g. liquid-phase vs vapor-phase mole fraction of the same compound). Omit for single-phase data.


__phaseOf__ `string`

- Optional. For phases that consist of (or are dominated by) one compound — e.g. the crystal of a specific component in SLE — references that Compound. Only valid together with . Maps ThermoML PhaseID.nCompIndex.


__referenceState__ [`ReferenceState`](#referencestate)

- Optional. For properties reported relative to a reference or standard state (excess, relative, and apparent quantities). REQUIRED for quantities whose value is undefined without it.


__domain__ [`Domain`](#domain)

- Optional declared validity range. Advisory only — points outside it produce warnings, not errors. Mainly useful for correlation/model datasets.


__methodID__ `string`

- Optional per-axis override of the dataset's default Method (e.g. densimetry for the density axis and rheometry for the viscosity axis of the same dataset). This is the only override level: effective method = Dimension.methodID if set, else DataSet.methodID. A series that used a genuinely different instrument is modelled as its own DataSet.


__molarBasis__ [`MolarBasis`](#molarbasis)

- Optional. For molar and excess quantities whose mole refers to a formula unit other than the true compounds (pseudo-binary DES work: ChCl + 2 glycerol counted as one mole of DES). Absent means per mole of true compounds. For excess quantities the ideal reference combines this basis with .


__uncertaintyComponent__ [`list[UncertaintyComponent]`](#uncertaintycomponent)

- Optional uncertainty budget of this axis: systematic and random components with an explicit correlation scope, declared once per axis instead of per value. Per-value  remains the combined marginal. Components with the same (name, correlationScope) on different dimensions of one dataset describe the SAME error source and are fully correlated across those axes.


__derivationID__ `string`

- Optional. References a document-level Derivation when every value along this axis is derived rather than measured (e.g. an excess volume computed row-wise from the measured density — see Derivation.sourceDimension). Per-point and per-value overrides exist on DataPoint and DimensionValue; the most specific reference wins.


------

### Domain


__min__ `float`

- Lower bound (inclusive).


__max__ `float`

- Upper bound (inclusive).


__discreteValues__ `list[float]`

- Optional explicit set of allowed values for a discrete axis. Mutually exclusive with min/max.


------

### ReferenceState
Reference or standard state for relative quantities. Maps ThermoML nRefTemp / nRefPressure / eRefStateType / eStandardState.

__temperature__ `float`

- Reference temperature.


__temperatureUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of .


__pressure__ `float`

- Reference pressure.


__pressureUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of .


__standardState__ `string`

- Standard-state convention (e.g. 'pure liquid', 'infinite dilution', 'ideal gas, 1 bar').


------

### MolarBasis
Defines what "one mole" means for a molar or excess quantity when it is not one mole of true compounds — the pseudo-component convention of DES / pseudo-binary work. The numeric value of such a quantity is uninterpretable without this declaration.

__description__ `string`

- Human-readable statement of the basis (e.g. 'one mole of DES = 1 ChCl + 2 glycerol').


__constituent__* [`list[MolarBasisConstituent]`](#molarbasisconstituent)

- The formula unit counted as one mole: each true compound with its stoichiometric coefficient.


------

### MolarBasisConstituent


__compoundID__* `string`

- References a Compound. MUST resolve.


__stoichiometricCoefficient__* `float`

- Moles of this compound per mole of the formula unit. MUST be > 0.


------

### DataSet
A coherent block of measurements sharing one system, one state-space signature, and one default method context. Typically corresponds to one table (or one coherent group of tables) in a publication.

__datasetID__* `string`

- Document-unique identifier.


__name__ `string`

- Optional human-readable name (e.g. 'Densities of Glyceline/water, Table 2').


__description__ `string`

- Optional free-text description; also the place for source metadata without a dedicated field (compiler, contributor, experimental purpose).


__systemID__* `string`

- References the System characterized. MUST resolve.


__stateSpaceID__* `string`

- References the StateSpace this dataset samples. MUST resolve to a document-level StateSpace.


__methodID__ `string`

- References the document-level Method that is the default context for all measurements in this dataset. Overridable per Dimension (Dimension.methodID) for property-specific instruments.


__citation__ [`Citation`](#citation)

- Optional. Overrides the document-level citation for this dataset's data.


__series__ [`list[Series]`](#series)

- One or more series, each a set of measurements on one physical sample.


__fittedModel__ [`list[FittedModel]`](#fittedmodel)

- Optional. Empirical property correlations fitted to measurements in this dataset (per-composition or across several series), with their jointly estimated parameters, covariance, and diagnostics. See the Analysis layer.


__curation__ [`Curation`](#curation)

- Optional. Overrides the document-level curation context for this dataset (e.g. this table was LLM-extracted while the rest of the document was imported from ThermoML).


__externalReference__ [`list[ExternalReference]`](#externalreference)

- DataSet-level links (e.g. to a parent campaign).


------

### Series
All equilibrium measurements made on one physical sample preparation, one storage history, one continuous composition lineage — normally fixed; in-situ modification (e.g. stepwise titration) varies it within the same lineage. The Series is the unit of provenance and the natural grouping for machine learning — its values become input features shared by all its DataPoints. Rule of thumb: if the measurements come from the same physical sample, they are one Series; if a fresh sample was prepared, that is a new Series.

__seriesID__* `string`

- Document-unique identifier.


__description__ `string`

- Optional free-text note on this sample.


__condition__ [`list[Condition]`](#condition)

- The quantities held fixed across every DataPoint in this series — always including the sample's composition (its entries bound to the declared composition axes via CompositionEntry.dimensionID), and any state variable not varied within the series (e.g. pressure for an isobaric T-scan). A quantity that appears here MUST NOT also appear as an input dimension used with varying values in this series' DataPoints.


__replicateGroup__ `string`

- Optional grouping key. Series sharing the same replicateGroup are independent realizations of nominally the same experiment (separate preparations of the same composition and conditions). Distinguishes sample-to-sample (epistemic) from within-sample (aleatoric) variation. Scope: unique within the enclosing DataSet.


__phase__ [`Phase`](#phase)

- The macroscopic phase state of the sample in this series. For a single-phase sample, set it here. For coexisting phases (VLE / LLE / SLE), leave unset and use per-DataPoint phase coupling via .


__preparation__ [`Preparation`](#preparation)

- How the sample was prepared. Optional but recommended for reproducibility, especially for moisture-sensitive systems.


__sampleStorage__ [`SampleStorage`](#samplestorage)

- How the sample was stored between preparation and measurement. Optional.


__externalReference__ [`list[ExternalReference]`](#externalreference)

- Series-level links (e.g. to the EnzymeML run performed in this exact medium, or a spectral file for this sample).


__datapoint__ [`list[DataPoint]`](#datapoint)

- The individual equilibrium measurements.


------

### Condition
A fixed quantity for a Series, in exactly one of three forms: a single scalar state variable, a composition, or a constraint (a quantity fixed by physics rather than by a number, e.g. pressure at saturation). Non-fraction composition measures (molality, molarity, water content) are always expressed in the scalar form with — never inside a Composition. This keeps exactly one encoding per fact.

__conditionID__* `string`

- Identifier unique within its Series.


__dimensionID__ `string`

- Scalar form: if the fixed quantity corresponds to a declared input dimension of the dataset's StateSpace, this reference is REQUIRED and names it. Consumers assemble the full input vector by joining condition values, composition entries (CompositionEntry.dimensionID), and DataPoint input values on dimensionID — no quantity-matching heuristics. Omitted for fixed quantities that are not part of the state-space signature (pure metadata conditions) and for the composition form, whose binding is per entry.


__quantity__ [`QuantityKind`](#quantitykind)

- For the scalar form: the quantity held fixed. Mutually exclusive with .


__value__ `float`

- For the scalar form: the fixed value.


__unit__ [`UnitDefinition`](#unitdefinition)

- For the scalar form: the unit of . Required with the scalar form.


__uncertainty__ [`Uncertainty`](#uncertainty)

- Optional GUM-aligned uncertainty on the scalar value.


__appliesTo__ `string`

- For the scalar form, when the quantity is component-specific: the Compound it refers to.


__phase__ [`Phase`](#phase)

- Optional, scalar form only: the phase the fixed quantity refers to, for phase-resolved conditions. Forbidden when  is set — the referenced Dimension already carries the phase.


__constraint__ [`StateConstraint`](#stateconstraint)

- For the constraint form: the physical constraint that fixes the quantity named by , in place of a numeric value (e.g. quantity PRESSURE with constraint SATURATION — the pressure is the mixture's saturation vapor pressure at each point's temperature). Mutually exclusive with /  and .


__composition__ [`Composition`](#composition)

- For the composition form: the full multi-component composition. Mutually exclusive with quantity/value/unit.


------

### Composition
A simplex-constrained specification of the relative amounts of the compounds in a sample. Fractions sum to 1 when is COMPLETE or absent; the other closure values mark intentionally partial compositions. Absence encodes zero: a compound of the system not listed in has fraction 0 and MUST NOT be written explicitly. This keeps "which mixtures contain compound X" a single-hop query, and means only what is actually present in the fluid is serialized. Compositions are always fully explicit on the whole-sample basis. Every non-zero fraction is written as its own entry; there is no implied or computed component in the stored form. Convenience input forms — a single reported binary fraction (the complement is filled in), solute-free ("solvent basis") fractions, and ratio representations (e.g. 'ChCl:Gly 1:2', ThermoML eSolventComposition and ratio types) — are expanded and normalized to explicit whole-sample fractions by the ingest adapter before storage; the original representation is preserved on each entry via / / , the single canonical encoding for such conversions.

__compositionID__ `string`

- Identifier unique within its Condition.


__type__* [`CompositionType`](#compositiontype)

- The kind of fraction used by every entry (mole / mass / volume fraction).


__closure__ [`CompositionClosure`](#compositionclosure)

- Completeness status of this composition. COMPLETE (or absent) asserts the entries sum to 1 within tolerance. The other values mark an intentionally partial composition the ingest could not close — only one of n mole fractions given (UNDER_DETERMINED), missing densities for a volume/concentration basis (NEEDS_DENSITY), or a multi-solvent molality whose solvent split is unknown (MULTI_SOLVENT_MOLALITY) — for which the entries sum to less than one and this MUST NOT be reported as an error.


__waterBasis__ [`WaterBasis`](#waterbasis)

- Whether residual water is accounted for. NOMINAL (or absent): fractions as weighed; residual water is not an entry and lives in the Preparation / SampleStorage / ComponentPurity water measurements. WATER_INCLUDED: analytically determined water (e.g. Karl Fischer) is an explicit water entry and the other fractions are renormalized. A weighed hydrate is expanded to anhydrous compound + water entries with the hydrate basis recorded via  / ; a hydrate persisting as such in the fluid is its own Compound.


__phase__ [`Phase`](#phase)

- Optional. The phase this composition describes, for phase-resolved fixed compositions. Absent means the overall (feed / whole-sample) composition.


__entry__* [`list[CompositionEntry]`](#compositionentry)

- One entry per compound present with non-zero fraction. The sum of all entry values MUST equal 1 within tolerance when  is COMPLETE or absent. Every entry value MUST be > 0.


------

### CompositionEntry


__compoundID__* `string`

- References a Compound. MUST be a component of the Series' system. MUST be unique within the Composition.


__value__* `float`

- The fraction, in the units given by Composition.type. MUST be > 0.


__dimensionID__ `string`

- References the input Dimension that declares this coordinate in the dataset's StateSpace (quantity = the composition's type, appliesTo = this entry's compound). REQUIRED when the dataset declares that axis — which the v3.3 signature rule mandates for all composition coordinates of the state — so that input-vector assembly is a pure ID join, exactly as for scalar conditions. Omitted only in contexts where no state space is in scope.


__uncertainty__ [`Uncertainty`](#uncertainty)

- Optional GUM-aligned uncertainty on the fraction.


__sourceBasis__ `string`

- Provenance for a converted composition. When this entry's value was derived from a different basis (e.g. the source reported a mass fraction or molality and it was canonicalised to a mole fraction), this records the original QuantityKind (e.g. 'mass_fraction', 'molality'). Absent when the value was reported directly in Composition.type.


__sourceValue__ `float`

- The original numeric value in the source basis, preserved verbatim so the conversion is auditable and reversible. Only meaningful together with sourceBasis.


__sourceUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of sourceValue when the source basis is dimensional (e.g. 'mol/kg' for molality). Omitted for dimensionless source bases.


------

### DataPoint
A single equilibrium measurement: one evaluation of f. Supplies a value for each varying input dimension and for the measured output dimensions.

__datapointID__* `string`

- Document-unique identifier. Referenced document-wide (Derivation.sourceDatapoint, FittedModel.sourceDatapoint), so series-local uniqueness is not enough.


__inputValue__ [`list[DimensionValue]`](#dimensionvalue)

- One entry per input dimension that VARIES within this series. Input dimensions held fixed for the series appear in Series.condition instead, not here. Together, the condition values and these input values fully locate the point in state space.


__outputValue__ [`list[DimensionValue]`](#dimensionvalue)

- One entry per measured output dimension. Sparse output is allowed: not every property need be measured at every point. An empty list combined with a failure phase (e.g. CRYSTALLIZED) records an attempted-but-impossible measurement.


__phaseGroup__ `string`

- Optional. DataPoints sharing a phaseGroup value are the coexisting phases of ONE equilibrium state (VLE / LLE / SLE), measured at the same conditions but in different phases. The phase of each such point is carried by its output dimensions' . All DataPoints in a phaseGroup MUST share identical input/condition coordinates. Scope: within one Series — coexisting phases of one equilibrium state always belong to the same physical sample. The preferred encoding for coexisting phases is a SINGLE DataPoint with phase-differentiated dimensions; when phaseGroup is used instead, each member point carries the values of exactly one phase — a phaseGroup member MUST NOT itself hold values on dimensions of more than one phase (no mixed encodings).


__observedPhase__ [`Phase`](#phase)

- Optional. The phase state observed at this specific point, overriding Series.phase (e.g. CRYSTALLIZED at the lowest temperatures of a T-scan). Combined with an empty outputValue list, this records an attempted-but-impossible measurement.


__observedPhaseOf__ `string`

- Optional. The Compound constituting the observed phase (e.g. which component crystallized). Only valid together with .


__derivationID__ `string`

- Optional. References a document-level Derivation when the whole point is non-primary (obtained by fitting, inference, prediction, or aggregation rather than direct measurement). For a whole derived column use Dimension.derivationID; for a single value, DimensionValue.derivationID. The most specific reference wins.


------

### DimensionValue
A bare numerical value bound to a Dimension. All semantics (quantity, unit, compound, phase) come from the referenced Dimension.

__dimensionID__* `string`

- References a Dimension in the dataset's StateSpace. MUST resolve.


__value__* `float`

- The numerical value, in the unit declared by the referenced Dimension.


__limitType__ [`LimitType`](#limittype)

- Optional; defaults to EXACT. UPPER_BOUND / LOWER_BOUND encode censored values ('solubility <  x'). Bounded values MUST NOT be consumed as exact observations.


__reportedDigits__ `integer`

- Optional. Significant digits as reported in the source. Preserves reported precision for faithful round-trip export (ThermoML n _ * _ digits).


__uncertainty__ [`Uncertainty`](#uncertainty)

- Optional GUM-aligned uncertainty.


__derivationID__ `string`

- Optional. References a document-level Derivation for THIS value alone, overriding any Dimension- or DataPoint-level reference (most specific wins). Use for single non-primary values inside an otherwise measured point.


------

### Method
How data were obtained. Methods are defined once at document level and referenced by methodID everywhere else. Precedence, most specific first: Dimension.methodID → DataSet.methodID. Knowledge-graph exports SHOULD materialize the resolved effective method as a direct link on each dimension, so consumers never walk the precedence chain at query time.

__methodID__* `string`

- Document-unique identifier.


__type__ [`MethodType`](#methodtype)

- Coarse classification of how the data were generated.


__name__ `string`

- Specific technique or instrument (e.g. 'Anton Paar DMA 4500 M', 'PC-SAFT EoS').


__description__ `string`

- Free text: instrument model, calibration, sample cell, simulation protocol, fitting model, etc.


__software__ `string`

- Software name and version, for computational methods.


__parameter__ [`list[KeyValue]`](#keyvalue)

- Fixed instrument or protocol settings that qualify the measured values (wavelength of a refractometer, shear rate of a rheometer, DSC heating rate, calibration fluid). Use KeyValue.unit and numericValue for dimensional settings. A setting that is genuinely scanned is an input dimension of the state space instead (WAVELENGTH, FREQUENCY, SHEAR_RATE), and a key here MUST NOT duplicate a quantity declared as a dimension of a dataset using this method.


------

### Derivation
Documents how non-primary data were obtained from other data. Defined once at document level and referenced by derivationID from a Dimension (a whole derived column), a DataPoint (a whole non-primary point), or a DimensionValue (a single value); the most specific reference wins. At least one of , , , , or MUST be non-empty.

__derivationID__* `string`

- Document-unique identifier.


__operationType__* [`OperationType`](#operationtype)

- Coarse category of the operation.


__operationName__ `string`

- Specific operation (e.g. 'redlich_kister_fit', 'NUTS_posterior_mean', 'inverse_variance_weighted_mean').


__sourceDatapoint__ `list[string]`

- Internal datapointIDs consumed. MUST resolve.


__sourceSeries__ `list[string]`

- Internal seriesIDs whose points were consumed. MUST resolve.


__sourceFittedModel__ `list[string]`

- Internal modelIDs of FittedModels this point was produced from (e.g. a smoothed or interpolated value evaluated from a fitted correlation). MUST resolve.


__sourceDimension__ `list[string]`

- dimensionIDs of axes whose values of the SAME DataPoint were consumed, for row-wise derivations (e.g. V^E computed from the measured ρ of the same row). Resolved against the state space of each dataset the derivation is referenced from.


__externalSource__ [`list[ExternalReference]`](#externalreference)

- External data consumed (other publications, model repositories, prediction services).


__parameter__ [`list[KeyValue]`](#keyvalue)

- Operation parameters and hyperparameters (model formula, priors, weighting, MCMC settings, …).


__qualityMetric__ [`list[KeyValue]`](#keyvalue)

- Fit / inference diagnostics (RMSE, R², reduced χ², R-hat, ESS, log-likelihood, …).


__software__ `string`

- Software used.


__softwareVersion__ `string`

- Version string.


__description__ `string`

- Free-text context.


------

### KeyValue
A name–value pair. Values are strings so heterogeneous content (numbers, formulas, distribution specs) needs no typed union.

__name__ `string`

- Parameter or metric name.


__value__ `string`

- Value serialized as a string; numeric values use a decimal point and ASCII digits.


__numericValue__ `float`

- Optional numeric mirror of  when it is a number. Enables typed, indexable queries on parameters and quality metrics (e.g. R-hat <  1.01) without string casting.


__unit__ [`UnitDefinition`](#unitdefinition)

- Optional unit, when the value is a dimensional quantity.


------

### ExternalReference
A typed link to a record in another data model.

__referenceID__ `string`

- Document-unique identifier.


__type__ [`ReferenceType`](#referencetype)

- The target system / record type.


__identifier__ `string`

- The ID, URI, or URL in the target system.


__description__ `string`

- Optional human-readable note.


------

### Preparation
How a physical sample was prepared before measurement.

__method__ `string`

- Preparation procedure name (e.g. 'gravimetric mixing').


__description__ `string`

- Free-text step-by-step protocol.


__temperature__ `float`

- Temperature during preparation.


__temperatureUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of .


__atmosphere__ `string`

- Atmosphere during preparation (e.g. 'N2', 'Ar', 'air', 'vacuum'). Important for moisture-sensitive systems.


__dryingProcedure__ `string`

- Drying/purity treatment of components before mixing.


__waterContent__ `float`

- Measured water content of the sample just after preparation.


__waterContentUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of  (e.g. mass fraction, ppm).


__purityControl__ `string`

- Analytical checks performed (e.g. 'Karl Fischer titration', 'NMR purity').


__componentPurity__ [`list[ComponentPurity]`](#componentpurity)

- Structured purity of each source chemical used to prepare the sample. One entry per compound; a compound appears at most once.


__externalReference__ [`list[ExternalReference]`](#externalreference)

- Link to a detailed external protocol.


------

### ComponentPurity
Purity of one source chemical as used for sample preparation. Maps losslessly from ThermoML Sample/Purity.

__compoundID__ `string`

- References the Compound. MUST resolve.


__value__ `float`

- Purity value in percent. MUST be in (0, 100 .


__basis__ [`CompositionType`](#compositiontype)

- Basis of the purity value (mole / mass / volume), expressed in percent.


__waterContent__ `float`

- Water content of the source chemical.


__waterContentUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of .


__analysisMethod__ `string`

- Analytical method (e.g. 'GC', 'Karl Fischer titration').


__purificationMethod__ `string`

- Treatment before use (e.g. 'used as received', 'vacuum dried 48 h at 333 K').


__supplier__ `string`

- Source, supplier, and grade (e.g. 'Sigma-Aldrich', at least 99 %).


------

### SampleStorage
How a sample was stored between preparation and measurement.

__container__ `string`

- Storage vessel (e.g. 'sealed amber vial, PTFE cap').


__atmosphere__ `string`

- Storage atmosphere.


__temperature__ `float`

- Storage temperature.


__temperatureUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of .


__lightExposure__ `string`

- Light conditions (e.g. 'dark', 'amber vial').


__duration__ `float`

- Time between preparation and measurement.


__durationUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of  (e.g. 'h', 'd').


__waterContent__ `float`

- Measured water content just before measurement, after storage. Comparing with Preparation.waterContent quantifies uptake.


__waterContentUnit__ [`UnitDefinition`](#unitdefinition)

- Unit of .


__stabilityObservation__ `string`

- Free-text observation about sample stability in storage.


------

### UnitDefinition
Unit representation. The UCUM code is the canonical machine-readable form; the optional base-unit decomposition supports explicit dimensional analysis.

__ucumCode__ `string`

- Unified Code for Units of Measure, e.g. 'K', 'Pa', 'Pa.s', 'kg/m3', 'mol/kg', 's', '1' (dimensionless). The canonical unit representation; provide it whenever possible.


__name__ `string`

- Optional human-readable label.


__baseUnit__ [`list[BaseUnit]`](#baseunit)

- Optional explicit SI decomposition.


------

### BaseUnit


__kind__ `string`

- Physical quantity (mass, length, time, temperature, …).


__exponent__ `integer`

- Exponent on the base unit.


__multiplier__ `float`

- Numerical multiplier (e.g. 1000 for g→kg).


__scale__ `float`

- Power-of-ten scale factor, applied as 10^scale.


------

### Uncertainty
GUM-aligned uncertainty descriptor (JCGM 100:2008). Without further qualification, an Uncertainty value is a standard uncertainty (k = 1).

__value__ `float`

- The uncertainty magnitude, in the same unit as the quantity it qualifies. MUST be ≥ 0. Exactly one of , , or the lowerValue/upperValue pair is given.


__relativeValue__ `float`

- The uncertainty as a dimensionless fraction of the qualified value (e.g. 0.02 for u_r = 2 %), preserving relatively reported figures in their original form. MUST be ≥ 0. Consumers obtain the absolute magnitude as |value of the qualified quantity| × relativeValue.


__lowerValue__ `float`

- Optional. Magnitude of the downward component of an asymmetric uncertainty. If set,  MUST also be set and  is omitted.


__upperValue__ `float`

- Optional. Upward component of an asymmetric uncertainty.


__type__ [`UncertaintyType`](#uncertaintytype)

- Which kind of uncertainty this is.


__coverageFactor__ `float`

- The factor k for an expanded uncertainty (U = k·u_c). Required when type is EXPANDED_UNCERTAINTY.


__coverageProbability__ `float`

- Coverage probability in (0, 1), for confidence and credible intervals. Required for those types.


__evaluationType__ [`EvaluationType`](#evaluationtype)

- GUM Type A (statistical) vs Type B (a-priori) vs mixed.


__degreesOfFreedom__ `float`

- Effective degrees of freedom, if known.


__source__ `string`

- Free-text provenance (e.g. 'replicate SD, n=5', 'calibration certificate', 'MCMC posterior SD').


------

### UncertaintyComponent
One entry of a Dimension's uncertainty budget: an error source with an explicit correlation structure, declared once per axis (see Dimension.uncertaintyComponent). Components let consumers separate what averages down over points (POINT scope) from what does not (SERIES / DATASET scope) — the split that GLS covariance assembly and hierarchical Bayesian models require. The per-value stays the combined marginal; when both are present, the combined value SHOULD be at least the quadrature sum of the applicable components. Empirical correlations fitted to the document's own measurements. This is deliberately in scope (see design principle 6): a FittedModel is a derived, reusable summary of contained data — it lets consumers evaluate a property at arbitrary conditions, and propagate correlated parameter uncertainty, without re-running the fit. Foreign thermodynamic-model parameters (EoS, force fields) remain out of scope and are linked via externalReference.

__name__* `string`

- Short key naming the error source ('calibration', 'composition', 'purity', 'repeatability'). The pair (name, correlationScope) is the correlation key: components sharing it on different dimensions of one dataset are the SAME source and fully correlated across those axes.


__description__ `string`

- Free-text provenance (certificate, statement in the source paper).


__value__ `float`

- Component magnitude as a standard uncertainty in the Dimension's unit. Exactly one of  or  is given. MUST be ≥ 0.


__relativeValue__ `float`

- Component magnitude as a dimensionless fraction of the measured value. MUST be ≥ 0.


__type__ [`UncertaintyType`](#uncertaintytype)

- Optional; defaults to STANDARD_UNCERTAINTY.


__evaluationType__ [`EvaluationType`](#evaluationtype)

- GUM Type A / Type B provenance of this component (typically TYPE_B for calibration, TYPE_A for repeatability).


__correlationScope__* [`CorrelationScope`](#correlationscope)

- Across which values this component is fully correlated: POINT (independent per DataPoint — the noise floor), SERIES (shared within a series, independent between series), DATASET (shared by all series of the dataset, e.g. instrument calibration).


------

### FittedModel
A parametric model fitted to a group of measurements — typically one composition and one property over a temperature range (no-pooling), or a composition-spanning model over several series (hierarchical). It groups the jointly estimated parameters with their covariance so they are reported and propagated together. The same structure serves least-squares regression and Bayesian inference; which one is recorded in .

__modelID__* `string`

- Document-unique identifier.


__name__ `string`

- Short machine-readable model name (e.g. 'vft', 'litovitz', 'macedo_litovitz', 'redlich_kister', 'exp_density').


__modelEquation__ `string`

- Human-readable equation defining what the parameters mean (e.g. 'ln(eta) = ln(A) + B / (T - T0)').


__fittedQuantity__ [`QuantityKind`](#quantitykind)

- The property the model describes (e.g. VISCOSITY), linking the fit to the standard quantity vocabulary.


__variable__ [`list[ModelVariable]`](#modelvariable)

- Binds each non-parameter symbol of  to a state-space axis (dimensionID) or to a quantity + unit, so the equation is evaluable from the document alone — no external name registry is needed to know what 'T' or 'eta' means, or in which unit.


__operationType__ [`OperationType`](#operationtype)

- How the parameters were obtained (e.g. LEAST_SQUARES_FIT, WEIGHTED_LEAST_SQUARES_FIT, BAYESIAN_INFERENCE).


__parameter__* [`list[FittedParameter]`](#fittedparameter)

- The derived parameters, in a fixed order. This order defines the row/column order of .


__covariance__ `list[float]`

- Optional parameter covariance matrix (posterior covariance for Bayesian fits, the estimated covariance of the estimator for regression), stored flattened in row-major order over the first k entries of , so its length is exactly k². A fit may cover fewer parameters than are reported (k ≤ n); the covariance basis is always the leading k of . REQUIRED to correctly propagate correlated parameters — e.g. the VFT B–T0 or the E_a–V0 correlation — into predicted quantities. (Flat rather than nested because a matrix type is not expressible: md-models silently collapses  to .)


__appliesTo__ [`list[Condition]`](#condition)

- Optional fixed conditions the fit is pinned to (e.g. the composition and pressure of the series it summarizes). Uses the same Condition form as a Series, so a fit's location in state space is expressed identically to a measurement's.


__domain__ [`Domain`](#domain)

- Optional validity range of the fit (e.g. the temperature interval). Predictions outside it are advisory-flagged, as for a Dimension domain.


__sourceSeries__ `list[string]`

- Optional seriesIDs whose points entered the fit, for traceability. MUST resolve.


__sourceDatapoint__ `list[string]`

- Optional datapointIDs used, when a fit is over a subset finer than whole series. MUST resolve.


__parameterDefinition__ [`list[KeyValue]`](#keyvalue)

- Fit configuration and hyperparameters (priors, sampler settings, weighting scheme, fixed constants, non-default options), mirroring Derivation.parameter.


__qualityMetric__ [`list[KeyValue]`](#keyvalue)

- Goodness-of-fit / inference diagnostics (RMSE, R², reduced χ², R-hat, ESS, LOO, WAIC, log-likelihood, …). Use for typed queries (e.g. R-hat <  1.01).


__nPoints__ `integer`

- Optional number of measurement points used in the fit.


__software__ `string`

- Software used (e.g. 'NumPyro').


__softwareVersion__ `string`

- Version string.


__description__ `string`

- Free-text context.


__externalReference__ [`list[ExternalReference]`](#externalreference)

- Links to artifacts of this fit that are not expressible as parameters + covariance — above all full posterior draws (ArviZ / netCDF, type POSTERIOR_SAMPLES) for non-Gaussian posteriors such as the VFT B–T0 correlation.


------

### ModelVariable
Binds one symbol of a FittedModel's equation to its physical meaning. Parameters are bound by name via FittedParameter; ModelVariable covers the remaining symbols — the state variables and the modelled property.

__symbol__* `string`

- The symbol as it appears in  (e.g. 'T', 'eta').


__role__ [`VariableRole`](#variablerole)

- Whether the symbol is an input (state variable / measurement parameter) or the model's output (the fitted property).


__dimensionID__ `string`

- Optional. Binds the symbol to an axis of the dataset's StateSpace — the strongest binding; unit and quantity follow from the Dimension.


__quantity__ [`QuantityKind`](#quantitykind)

- Optional. Quantity binding when no axis applies.


__unit__ [`UnitDefinition`](#unitdefinition)

- Optional. Unit the symbol is expressed in; REQUIRED when  is not set and the symbol is dimensional.


------

### FittedParameter
A single derived quantity with its uncertainty. The same fields serve regression (standard uncertainty = standard error; interval = confidence interval) and Bayesian inference (standard uncertainty = posterior SD; interval = credible interval); the distinction is carried by the parameter's .

__name__* `string`

- Parameter name as used in  (e.g. 'Ea', 'lnA', 'B', 'T0', 'V0').


__value__* `float`

- Best estimate — fitted coefficient, or posterior mean/median.


__unit__ [`UnitDefinition`](#unitdefinition)

- The unit of the parameter value.


__quantity__ [`QuantityKind`](#quantitykind)

- Optional link to a standard quantity when the parameter is itself a physical property (e.g. an activation energy), so derived quantities stay discoverable through the vocabulary.


__uncertainty__ [`Uncertainty`](#uncertainty)

- Optional GUM-aligned marginal uncertainty on this parameter (posterior SD or credible interval for Bayesian fits, standard error or confidence interval for regression). The joint correlation between parameters lives in FittedModel.covariance.


__distribution__ `string`

- Optional marginal distribution the estimate/interval refers to (e.g. 'normal', 'lognormal', 'empirical_posterior'), giving meaning to an asymmetric interval.


__appliesToSeries__ `string`

- Optional. For hierarchical / partial-pooling fits: the Series this parameter instance belongs to (e.g. a per-series offset or a group-level deviation). MUST resolve when set. Replaces naming conventions for indexed parameters.


------

### Curation
Data-provenance for a record: how this FAIRFluids content came to exist, as opposed to how the underlying data were measured (Method) or where they were published (Citation). Central to auditing an automated extraction pipeline.

__curator__ `string`

- Person or agent responsible for the record (name, or a pipeline/service identifier).


__curatorOrcid__ `string`

- Optional ORCID iD of a human curator.


__date__ `string`

- Curation date (ISO 8601).


__extractionMethod__ [`ExtractionMethod`](#extractionmethod)

- How the record was produced (manual entry, LLM extraction, ThermoML import, programmatic, …).


__tool__ `string`

- Tool or pipeline used (e.g. 'FAIRFluids-extract', 'MinerU', an LLM model name).


__toolVersion__ `string`

- Version of the tool / pipeline / model.


__sourceHash__ `string`

- Optional content hash of the source artifact (PDF, XML) the record was extracted from, for reproducibility and audit.


__reviewStatus__ [`ReviewStatus`](#reviewstatus)

- Human/automated review state of the record.


__confidence__ `float`

- Optional extractor confidence in (0, 1). Meaningful for LLM-extracted records; enables triage of what needs human review.


__description__ `string`

- Free-text curation note (e.g. which tables were merged, known ambiguities left for review).


## Enumerations

### LitType

| Alias | Value |
|-------|-------|
| `BOOK` | book |
| `CONFERENCE_PROCEEDINGS` | conferenceProceedings |
| `JOURNAL` | journal |
| `PATENT` | patent |
| `PERSONAL_CORRESPONDENCE` | personalCorrespondence |
| `REPORT` | report |
| `THESIS` | thesis |
| `UNSPECIFIED` | unspecified |

### ComponentRole

| Alias | Value |
|-------|-------|
| `COSOLVENT` | cosolvent |
| `DISPERSED_PHASE` | dispersed_phase |
| `ELECTROLYTE` | electrolyte |
| `ION` | ion |
| `SOLUTE` | solute |
| `SOLVENT_MAJOR` | solvent_major |
| `SOLVENT_MINOR` | solvent_minor |
| `UNSPECIFIED` | unspecified |

### Phase

| Alias | Value |
|-------|-------|
| `BIPHASIC_LIQUID` | biphasic_liquid |
| `CRYSTALLIZED` | crystallized |
| `DECOMPOSED` | decomposed |
| `EMULSION` | emulsion |
| `GAS` | gas |
| `GEL` | gel |
| `GLASSY` | glassy |
| `LIQUID` | liquid |
| `PRECIPITATED` | precipitated |
| `SOLID` | solid |
| `SUPERCRITICAL` | supercritical |
| `SUSPENSION` | suspension |
| `UNSPECIFIED` | unspecified |
| `UNSTABLE` | unstable |

### CompositionType

| Alias | Value |
|-------|-------|
| `MASS_FRACTION` | mass_fraction |
| `MOLE_FRACTION` | mole_fraction |
| `VOLUME_FRACTION` | volume_fraction |

### CompositionClosure

| Alias | Value |
|-------|-------|
| `COMPLETE` | complete |
| `MULTI_SOLVENT_MOLALITY` | multi_solvent_molality |
| `NEEDS_DENSITY` | needs_density |
| `UNDER_DETERMINED` | under_determined |

### WaterBasis

| Alias | Value |
|-------|-------|
| `NOMINAL` | nominal |
| `WATER_INCLUDED` | water_included |

### StateConstraint

| Alias | Value |
|-------|-------|
| `SATURATION` | saturation |

### MethodType

| Alias | Value |
|-------|-------|
| `CORRELATION` | correlation |
| `EXPERIMENTAL` | experimental |
| `LITERATURE` | literature |
| `PREDICTION` | prediction |
| `SIMULATION` | simulation |

### OperationType

| Alias | Value |
|-------|-------|
| `AVERAGING` | averaging |
| `BAYESIAN_INFERENCE` | bayesian_inference |
| `EXTRAPOLATION` | extrapolation |
| `INTERPOLATION` | interpolation |
| `LEAST_SQUARES_FIT` | least_squares_fit |
| `ML_PREDICTION` | ml_prediction |
| `NONLINEAR_REGRESSION` | nonlinear_regression |
| `OTHER` | other |
| `REPLICATE_AGGREGATION` | replicate_aggregation |
| `UNIT_CONVERSION` | unit_conversion |
| `WEIGHTED_LEAST_SQUARES_FIT` | weighted_least_squares_fit |

### ReferenceType

| Alias | Value |
|-------|-------|
| `CHEBI` | chebi |
| `DOI` | doi |
| `ENZYMEML` | enzymeml |
| `MODEL_REPOSITORY` | model_repository |
| `OTHER` | other |
| `PHASE_EQUILIBRIUM` | phase_equilibrium |
| `POSTERIOR_SAMPLES` | posterior_samples |
| `PUBCHEM` | pubchem |
| `RHEA` | rhea |
| `SPECTRAL` | spectral |
| `STRENDA` | strenda |
| `UNIPROT` | uniprot |
| `URL` | url |

### UncertaintyType

| Alias | Value |
|-------|-------|
| `COMBINED_STANDARD_UNCERTAINTY` | combined_standard_uncertainty |
| `CONFIDENCE_INTERVAL` | confidence_interval |
| `CREDIBLE_INTERVAL` | credible_interval |
| `EXPANDED_UNCERTAINTY` | expanded_uncertainty |
| `FIT_RESIDUAL` | fit_residual |
| `STANDARD_DEVIATION` | standard_deviation |
| `STANDARD_UNCERTAINTY` | standard_uncertainty |

### EvaluationType

| Alias | Value |
|-------|-------|
| `MIXED` | mixed |
| `NOT_SPECIFIED` | not_specified |
| `TYPE_A` | type_a |
| `TYPE_B` | type_b |

### CorrelationScope

| Alias | Value |
|-------|-------|
| `DATASET` | dataset |
| `POINT` | point |
| `SERIES` | series |

### VariableRole

| Alias | Value |
|-------|-------|
| `INPUT` | input |
| `OUTPUT` | output |

### LimitType

| Alias | Value |
|-------|-------|
| `EXACT` | exact |
| `LOWER_BOUND` | lower_bound |
| `UPPER_BOUND` | upper_bound |

### ExtractionMethod

| Alias | Value |
|-------|-------|
| `LLM_EXTRACTED` | llm_extracted |
| `MANUAL` | manual |
| `OTHER` | other |
| `PROGRAMMATIC` | programmatic |
| `THERMOML_IMPORT` | thermoml_import |

### ReviewStatus

| Alias | Value |
|-------|-------|
| `AUTO_VALIDATED` | auto_validated |
| `HUMAN_REVIEWED` | human_reviewed |
| `PUBLISHED` | published |
| `UNREVIEWED` | unreviewed |

### QuantityKind

| Alias | Value |
|-------|-------|
| `ACTIVITY` | activity |
| `ACTIVITY_COEFFICIENT` | activity_coefficient |
| `AMOUNT_DENSITY` | amount_density |
| `AMOUNT_RATIO_SOLUTE_SOLVENT` | amount_ratio_solute_solvent |
| `APPARENT_MOLAR_ENTHALPY` | apparent_molar_enthalpy |
| `APPARENT_MOLAR_HEAT_CAPACITY` | apparent_molar_heat_capacity |
| `APPARENT_MOLAR_VOLUME` | apparent_molar_volume |
| `BOILING_POINT` | boiling_point |
| `COMPRESSIBILITY_FACTOR` | compressibility_factor |
| `DENSITY` | density |
| `DIFFUSION_COEFFICIENT` | diffusion_coefficient |
| `ELECTRICAL_CONDUCTIVITY` | electrical_conductivity |
| `EQUILIBRIUM_CONSTANT_MOLE_FRACTION` | equilibrium_constant_mole_fraction |
| `EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE` | equilibrium_constant_partial_pressure |
| `ET30` | et30 |
| `EUTECTIC_TEMPERATURE` | eutectic_temperature |
| `EXCESS_MOLAR_ENTHALPY` | excess_molar_enthalpy |
| `EXCESS_MOLAR_GIBBS_ENERGY` | excess_molar_gibbs_energy |
| `EXCESS_MOLAR_HEAT_CAPACITY` | excess_molar_heat_capacity |
| `EXCESS_MOLAR_VOLUME` | excess_molar_volume |
| `FREQUENCY` | frequency |
| `FUGACITY_COEFFICIENT` | fugacity_coefficient |
| `GLASS_TRANSITION_TEMPERATURE` | glass_transition_temperature |
| `HENRY_CONSTANT_CONCENTRATION` | henry_constant_concentration |
| `HENRY_CONSTANT_MOLALITY` | henry_constant_molality |
| `HENRY_CONSTANT_MOLE_FRACTION` | henry_constant_mole_fraction |
| `INTERFACIAL_TENSION` | interfacial_tension |
| `ISOBARIC_EXPANSION_COEFFICIENT` | isobaric_expansion_coefficient |
| `ISOTHERMAL_COMPRESSIBILITY` | isothermal_compressibility |
| `JOULE_THOMSON_COEFFICIENT` | joule_thomson_coefficient |
| `KAMLET_TAFT_ALPHA` | kamlet_taft_alpha |
| `KAMLET_TAFT_BETA` | kamlet_taft_beta |
| `KAMLET_TAFT_PI_STAR` | kamlet_taft_pi_star |
| `KINEMATIC_VISCOSITY` | kinematic_viscosity |
| `MASS_CONCENTRATION` | mass_concentration |
| `MASS_FRACTION` | mass_fraction |
| `MASS_RATIO_SOLUTE_SOLVENT` | mass_ratio_solute_solvent |
| `MELTING_POINT` | melting_point |
| `MOLALITY` | molality |
| `MOLAR_CONCENTRATION` | molar_concentration |
| `MOLAR_CONDUCTIVITY` | molar_conductivity |
| `MOLAR_ENTHALPY` | molar_enthalpy |
| `MOLAR_ENTHALPY_FUNCTION` | molar_enthalpy_function |
| `MOLAR_ENTHALPY_OF_DILUTION` | molar_enthalpy_of_dilution |
| `MOLAR_ENTHALPY_OF_MIXING` | molar_enthalpy_of_mixing |
| `MOLAR_ENTHALPY_OF_REACTION` | molar_enthalpy_of_reaction |
| `MOLAR_ENTHALPY_OF_SOLUTION` | molar_enthalpy_of_solution |
| `MOLAR_ENTHALPY_OF_TRANSITION` | molar_enthalpy_of_transition |
| `MOLAR_ENTHALPY_OF_VAPORIZATION` | molar_enthalpy_of_vaporization |
| `MOLAR_ENTROPY` | molar_entropy |
| `MOLAR_ENTROPY_OF_REACTION` | molar_entropy_of_reaction |
| `MOLAR_GIBBS_ENERGY` | molar_gibbs_energy |
| `MOLAR_GIBBS_ENERGY_OF_REACTION` | molar_gibbs_energy_of_reaction |
| `MOLAR_HEAT_CAPACITY` | molar_heat_capacity |
| `MOLAR_INTERNAL_ENERGY_OF_REACTION` | molar_internal_energy_of_reaction |
| `MOLAR_VOLUME` | molar_volume |
| `MOLARITY` | molarity |
| `MOLE_FRACTION` | mole_fraction |
| `NILE_RED_POLARITY` | nile_red_polarity |
| `OSMOTIC_COEFFICIENT` | osmotic_coefficient |
| `OSTWALD_COEFFICIENT` | ostwald_coefficient |
| `PARTIAL_MOLAR_ENTHALPY` | partial_molar_enthalpy |
| `PARTIAL_MOLAR_VOLUME` | partial_molar_volume |
| `PARTIAL_PRESSURE` | partial_pressure |
| `PH` | ph |
| `PRESSURE` | pressure |
| `REFRACTIVE_INDEX` | refractive_index |
| `RELATIVE_PERMITTIVITY` | relative_permittivity |
| `SECOND_VIRIAL_COEFFICIENT` | second_virial_coefficient |
| `SELF_DIFFUSION_COEFFICIENT` | self_diffusion_coefficient |
| `SHEAR_RATE` | shear_rate |
| `SOLUTE_AMOUNT_PER_SOLUTION_MASS` | solute_amount_per_solution_mass |
| `SPECIFIC_HEAT_CAPACITY` | specific_heat_capacity |
| `SPECIFIC_INTERNAL_ENERGY_OF_REACTION` | specific_internal_energy_of_reaction |
| `SPECIFIC_VOLUME` | specific_volume |
| `SPEED_OF_SOUND` | speed_of_sound |
| `SURFACE_TENSION` | surface_tension |
| `TEMPERATURE` | temperature |
| `THERMAL_CONDUCTIVITY` | thermal_conductivity |
| `THERMAL_DIFFUSIVITY` | thermal_diffusivity |
| `THERMAL_PRESSURE_COEFFICIENT` | thermal_pressure_coefficient |
| `THERMODYNAMIC_EQUILIBRIUM_CONSTANT` | thermodynamic_equilibrium_constant |
| `THIRD_VIRIAL_COEFFICIENT` | third_virial_coefficient |
| `VAPOR_PRESSURE` | vapor_pressure |
| `VISCOSITY` | viscosity |
| `VOLUME_FRACTION` | volume_fraction |
| `VOLUMETRIC_HEAT_CAPACITY` | volumetric_heat_capacity |
| `WATER_ACTIVITY` | water_activity |
| `WATER_CONTENT_MASS` | water_content_mass |
| `WATER_CONTENT_MOLE` | water_content_mole |
| `WAVELENGTH` | wavelength |