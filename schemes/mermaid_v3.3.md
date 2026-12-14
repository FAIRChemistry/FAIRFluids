```mermaid
classDiagram
    %% GENERATED from specifications/model3.3.md by scripts/gen_mermaid.py — do not edit by hand
    %% Class definitions with attributes
    class FAIRFluidsDocument {
        +documentID?: string
        +version?: string
        +citation?: Citation
        +curation?: Curation
        +compound[0..*]: Compound
        +system[0..*]: System
        +sample[0..*]: Sample
        +stateSpace[0..*]: StateSpace
        +method[0..*]: Method
        +derivation[0..*]: Derivation
        +dataset[0..*]: DataSet
        +externalReference[0..*]: ExternalReference
    }

    class Citation {
        +doi?: string
        +litType?: LitType
        +title?: string
        +author[0..*]: Author
        +publicationYear?: string
        +pubName?: string
        +volume?: string
        +page?: string
        +url?: string
        +identifier[0..*]: KeyValue
    }

    class Author {
        +givenName?: string
        +familyName?: string
        +orcid?: string
        +email?: string
        +affiliation?: string
    }

    class Compound {
        +compoundID?: string
        +standardInChIKey?: string
        +standardInChI?: string
        +smiles?: string
        +selfies?: string
        +iupacName?: string
        +commonName?: string
        +pubChemID?: integer
        +casNumber?: string
        +molecularFormula?: string
        +molecularWeight?: float
        +charge?: integer
        +tag[0..*]: string
        +lot[0..*]: ChemicalLot
    }

    class System {
        +systemID?: string
        +name?: string
        +description?: string
        +component[0..*]: Component
    }

    class Component {
        +compoundID?: string
        +role?: ComponentRole
    }

    class StateSpace {
        +stateSpaceID?: string
        +name?: string
        +inputParameter[0..*]: Dimension
        +outputProperty[0..*]: Dimension
    }

    class Dimension {
        +dimensionID?: string
        +axisIndex?: integer
        +quantity?: QuantityKind
        +unit?: UnitDefinition
        +appliesTo?: string
        +phase?: Phase
        +phaseOf?: string
        +referenceState?: ReferenceState
        +domain?: Domain
        +methodID?: string
        +molarBasis?: MolarBasis
        +uncertaintyComponent[0..*]: UncertaintyComponent
        +derivationID?: string
    }

    class Domain {
        +min?: float
        +max?: float
        +discreteValues[0..*]: float
    }

    class ReferenceState {
        +temperature?: float
        +temperatureUnit?: UnitDefinition
        +pressure?: float
        +pressureUnit?: UnitDefinition
        +standardState?: string
    }

    class MolarBasis {
        +description?: string
        +constituent[0..*]: MolarBasisConstituent
    }

    class MolarBasisConstituent {
        +compoundID?: string
        +stoichiometricCoefficient?: float
    }

    class DataSet {
        +datasetID?: string
        +name?: string
        +description?: string
        +systemID?: string
        +stateSpaceID?: string
        +methodID?: string
        +citation?: Citation
        +series[0..*]: Series
        +fittedModel[0..*]: FittedModel
        +curation?: Curation
        +externalReference[0..*]: ExternalReference
    }

    class Series {
        +seriesID?: string
        +description?: string
        +condition[0..*]: Condition
        +replicateGroup?: string
        +phase?: Phase
        +sampleID?: string
        +sampleStorage?: SampleStorage
        +externalReference[0..*]: ExternalReference
        +datapoint[0..*]: DataPoint
    }

    class Condition {
        +conditionID?: string
        +dimensionID?: string
        +quantity?: QuantityKind
        +value?: float
        +unit?: UnitDefinition
        +uncertainty?: Uncertainty
        +appliesTo?: string
        +phase?: Phase
        +constraint?: StateConstraint
        +composition?: Composition
    }

    class Composition {
        +compositionID?: string
        +type?: CompositionType
        +closure?: CompositionClosure
        +waterBasis?: WaterBasis
        +phase?: Phase
        +entry[0..*]: CompositionEntry
    }

    class CompositionEntry {
        +compoundID?: string
        +value?: float
        +dimensionID?: string
        +uncertainty?: Uncertainty
        +sourceBasis?: string
        +sourceValue?: float
        +sourceUnit?: UnitDefinition
    }

    class DataPoint {
        +datapointID?: string
        +inputValue[0..*]: DimensionValue
        +outputValue[0..*]: DimensionValue
        +phaseGroup?: string
        +observedPhase?: Phase
        +observedPhaseOf?: string
        +derivationID?: string
    }

    class DimensionValue {
        +dimensionID?: string
        +value?: float
        +limitType?: LimitType
        +reportedDigits?: integer
        +uncertainty?: Uncertainty
        +derivationID?: string
    }

    class Method {
        +methodID?: string
        +type?: MethodType
        +name?: string
        +description?: string
        +software?: string
        +parameter[0..*]: KeyValue
    }

    class Derivation {
        +derivationID?: string
        +operationType?: OperationType
        +operationName?: string
        +sourceDatapoint[0..*]: string
        +sourceSeries[0..*]: string
        +sourceFittedModel[0..*]: string
        +sourceDimension[0..*]: string
        +externalSource[0..*]: ExternalReference
        +parameter[0..*]: KeyValue
        +qualityMetric[0..*]: KeyValue
        +software?: string
        +softwareVersion?: string
        +description?: string
    }

    class KeyValue {
        +name?: string
        +value?: string
        +numericValue?: float
        +unit?: UnitDefinition
    }

    class ExternalReference {
        +referenceID?: string
        +type?: ReferenceType
        +identifier?: string
        +description?: string
    }

    class Sample {
        +sampleID?: string
        +description?: string
        +preparedAt?: string
        +derivedFrom?: string
        +reuseCycle?: integer
        +recoveryMethod?: string
        +recoveredFraction?: float
        +preparation?: Preparation
        +externalReference[0..*]: ExternalReference
    }

    class Preparation {
        +method?: string
        +description?: string
        +temperature?: float
        +temperatureUnit?: UnitDefinition
        +atmosphere?: string
        +dryingProcedure?: string
        +waterContent?: float
        +waterContentUnit?: UnitDefinition
        +purityControl?: string
        +sourceLot[0..*]: string
        +weighing[0..*]: Weighing
        +nominalComposition?: Composition
        +waterContentMethodID?: string
        +externalReference[0..*]: ExternalReference
    }

    class Weighing {
        +lotID?: string
        +mass?: float
        +massUnit?: UnitDefinition
        +balanceResolution?: float
    }

    class ChemicalLot {
        +lotID?: string
        +source?: LotSource
        +supplier?: string
        +productNumber?: string
        +lotNumber?: string
        +status?: LotStatus
        +step[0..*]: PurificationStep
        +externalReference[0..*]: ExternalReference
    }

    class PurificationStep {
        +step?: integer
        +purificationMethod[0..*]: string
        +purity?: float
        +purityBasis?: CompositionType
        +waterMassPercent?: float
        +waterMolePercent?: float
        +halideMassPercent?: float
        +halideMolePercent?: float
        +analysisMethod[0..*]: string
    }

    class SampleStorage {
        +container?: string
        +atmosphere?: string
        +temperature?: float
        +temperatureUnit?: UnitDefinition
        +lightExposure?: string
        +duration?: float
        +durationUnit?: UnitDefinition
        +waterContent?: float
        +waterContentUnit?: UnitDefinition
        +waterContentMethodID?: string
        +stabilityObservation?: string
    }

    class UnitDefinition {
        +ucumCode?: string
        +name?: string
        +baseUnit[0..*]: BaseUnit
    }

    class BaseUnit {
        +kind?: string
        +exponent?: integer
        +multiplier?: float
        +scale?: float
    }

    class Uncertainty {
        +value?: float
        +relativeValue?: float
        +lowerValue?: float
        +upperValue?: float
        +type?: UncertaintyType
        +coverageFactor?: float
        +coverageProbability?: float
        +evaluationType?: EvaluationType
        +degreesOfFreedom?: float
        +source?: string
    }

    class UncertaintyComponent {
        +name?: string
        +description?: string
        +value?: float
        +relativeValue?: float
        +type?: UncertaintyType
        +evaluationType?: EvaluationType
        +correlationScope?: CorrelationScope
    }

    class FittedModel {
        +modelID?: string
        +name?: string
        +modelEquation?: string
        +fittedQuantity?: QuantityKind
        +variable[0..*]: ModelVariable
        +operationType?: OperationType
        +parameter[0..*]: FittedParameter
        +covariance[0..*]: float
        +appliesTo[0..*]: Condition
        +domain?: Domain
        +sourceSeries[0..*]: string
        +sourceDatapoint[0..*]: string
        +parameterDefinition[0..*]: KeyValue
        +qualityMetric[0..*]: KeyValue
        +nPoints?: integer
        +software?: string
        +softwareVersion?: string
        +description?: string
        +externalReference[0..*]: ExternalReference
    }

    class ModelVariable {
        +symbol?: string
        +role?: VariableRole
        +dimensionID?: string
        +quantity?: QuantityKind
        +unit?: UnitDefinition
    }

    class FittedParameter {
        +name?: string
        +value?: float
        +unit?: UnitDefinition
        +quantity?: QuantityKind
        +uncertainty?: Uncertainty
        +distribution?: string
        +appliesToSeries?: string
    }

    class Curation {
        +curator?: string
        +curatorOrcid?: string
        +date?: string
        +extractionMethod?: ExtractionMethod
        +tool?: string
        +toolVersion?: string
        +sourceHash?: string
        +reviewStatus?: ReviewStatus
        +confidence?: float
        +description?: string
    }

    class LitType {
        <<enumeration>>
        BOOK
        CONFERENCE_PROCEEDINGS
        JOURNAL
        PATENT
        PERSONAL_CORRESPONDENCE
        REPORT
        THESIS
        UNSPECIFIED
    }

    class ComponentRole {
        <<enumeration>>
        COSOLVENT
        DISPERSED_PHASE
        ELECTROLYTE
        HBA
        HBD
        ION
        SOLUTE
        SOLVENT_MAJOR
        SOLVENT_MINOR
        UNSPECIFIED
    }

    class LotSource {
        <<enumeration>>
        COMMERCIAL
        NATURAL_PRODUCT
        NOT_STATED
        NO_SAMPLE
        REFERENCE_MATERIAL
        SYNTHESIZED_BY_AUTHORS
        SYNTHESIZED_BY_OTHERS
    }

    class LotStatus {
        <<enumeration>>
        NOT_DESCRIBED
        NO_SAMPLE
        PREVIOUS_PAPER
        UNKNOWN
    }

    class Phase {
        <<enumeration>>
        BIPHASIC_LIQUID
        CRYSTALLIZED
        DECOMPOSED
        EMULSION
        GAS
        GEL
        GLASSY
        LIQUID
        PRECIPITATED
        SOLID
        SUPERCRITICAL
        SUSPENSION
        UNSPECIFIED
        UNSTABLE
    }

    class CompositionType {
        <<enumeration>>
        MASS_FRACTION
        MOLE_FRACTION
        VOLUME_FRACTION
    }

    class CompositionClosure {
        <<enumeration>>
        COMPLETE
        MULTI_SOLVENT_MOLALITY
        NEEDS_DENSITY
        UNDER_DETERMINED
    }

    class WaterBasis {
        <<enumeration>>
        NOMINAL
        WATER_INCLUDED
    }

    class StateConstraint {
        <<enumeration>>
        SATURATION
    }

    class MethodType {
        <<enumeration>>
        CORRELATION
        EXPERIMENTAL
        LITERATURE
        PREDICTION
        SIMULATION
    }

    class OperationType {
        <<enumeration>>
        AVERAGING
        BAYESIAN_INFERENCE
        EXTRAPOLATION
        INTERPOLATION
        LEAST_SQUARES_FIT
        ML_PREDICTION
        NONLINEAR_REGRESSION
        OTHER
        REPLICATE_AGGREGATION
        UNIT_CONVERSION
        WEIGHTED_LEAST_SQUARES_FIT
    }

    class ReferenceType {
        <<enumeration>>
        CHEBI
        DOI
        ENZYMEML
        MODEL_REPOSITORY
        OTHER
        PHASE_EQUILIBRIUM
        POSTERIOR_SAMPLES
        PUBCHEM
        RHEA
        SPECTRAL
        STRENDA
        UNIPROT
        URL
        XDL
    }

    class UncertaintyType {
        <<enumeration>>
        COMBINED_STANDARD_UNCERTAINTY
        CONFIDENCE_INTERVAL
        CREDIBLE_INTERVAL
        EXPANDED_UNCERTAINTY
        FIT_RESIDUAL
        STANDARD_DEVIATION
        STANDARD_UNCERTAINTY
    }

    class EvaluationType {
        <<enumeration>>
        MIXED
        NOT_SPECIFIED
        TYPE_A
        TYPE_B
    }

    class CorrelationScope {
        <<enumeration>>
        DATASET
        POINT
        SERIES
    }

    class VariableRole {
        <<enumeration>>
        INPUT
        OUTPUT
    }

    class LimitType {
        <<enumeration>>
        EXACT
        LOWER_BOUND
        UPPER_BOUND
    }

    class ExtractionMethod {
        <<enumeration>>
        LLM_EXTRACTED
        MANUAL
        OTHER
        PROGRAMMATIC
        THERMOML_IMPORT
    }

    class ReviewStatus {
        <<enumeration>>
        AUTO_VALIDATED
        HUMAN_REVIEWED
        PUBLISHED
        UNREVIEWED
    }

    class QuantityKind {
        <<enumeration>>
        ACTIVITY
        ACTIVITY_COEFFICIENT
        AMOUNT_DENSITY
        AMOUNT_RATIO_SOLUTE_SOLVENT
        APPARENT_MOLAR_ENTHALPY
        APPARENT_MOLAR_HEAT_CAPACITY
        APPARENT_MOLAR_VOLUME
        BOILING_POINT
        COMPRESSIBILITY_FACTOR
        DENSITY
        DIFFUSION_COEFFICIENT
        ELECTRICAL_CONDUCTIVITY
        EQUILIBRIUM_CONSTANT_MOLE_FRACTION
        EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE
        ET30
        EUTECTIC_TEMPERATURE
        EXCESS_MOLAR_ENTHALPY
        EXCESS_MOLAR_GIBBS_ENERGY
        EXCESS_MOLAR_HEAT_CAPACITY
        EXCESS_MOLAR_VOLUME
        FREQUENCY
        FUGACITY_COEFFICIENT
        GLASS_TRANSITION_TEMPERATURE
        HENRY_CONSTANT_CONCENTRATION
        HENRY_CONSTANT_MOLALITY
        HENRY_CONSTANT_MOLE_FRACTION
        INTERFACIAL_TENSION
        ISOBARIC_EXPANSION_COEFFICIENT
        ISOTHERMAL_COMPRESSIBILITY
        JOULE_THOMSON_COEFFICIENT
        KAMLET_TAFT_ALPHA
        KAMLET_TAFT_BETA
        KAMLET_TAFT_PI_STAR
        KINEMATIC_VISCOSITY
        MASS_CONCENTRATION
        MASS_FRACTION
        MASS_RATIO_SOLUTE_SOLVENT
        MELTING_POINT
        MOLALITY
        MOLARITY
        MOLAR_CONCENTRATION
        MOLAR_CONDUCTIVITY
        MOLAR_ENTHALPY
        MOLAR_ENTHALPY_FUNCTION
        MOLAR_ENTHALPY_OF_DILUTION
        MOLAR_ENTHALPY_OF_MIXING
        MOLAR_ENTHALPY_OF_REACTION
        MOLAR_ENTHALPY_OF_SOLUTION
        MOLAR_ENTHALPY_OF_TRANSITION
        MOLAR_ENTHALPY_OF_VAPORIZATION
        MOLAR_ENTROPY
        MOLAR_ENTROPY_OF_REACTION
        MOLAR_GIBBS_ENERGY
        MOLAR_GIBBS_ENERGY_OF_REACTION
        MOLAR_HEAT_CAPACITY
        MOLAR_INTERNAL_ENERGY_OF_REACTION
        MOLAR_VOLUME
        MOLE_FRACTION
        NILE_RED_POLARITY
        OSMOTIC_COEFFICIENT
        OSTWALD_COEFFICIENT
        PARTIAL_MOLAR_ENTHALPY
        PARTIAL_MOLAR_VOLUME
        PARTIAL_PRESSURE
        PH
        PRESSURE
        REFRACTIVE_INDEX
        RELATIVE_PERMITTIVITY
        SECOND_VIRIAL_COEFFICIENT
        SELF_DIFFUSION_COEFFICIENT
        SHEAR_RATE
        SOLUTE_AMOUNT_PER_SOLUTION_MASS
        SPECIFIC_HEAT_CAPACITY
        SPECIFIC_INTERNAL_ENERGY_OF_REACTION
        SPECIFIC_VOLUME
        SPEED_OF_SOUND
        SURFACE_TENSION
        TEMPERATURE
        THERMAL_CONDUCTIVITY
        THERMAL_DIFFUSIVITY
        THERMAL_PRESSURE_COEFFICIENT
        THERMODYNAMIC_EQUILIBRIUM_CONSTANT
        THIRD_VIRIAL_COEFFICIENT
        VAPOR_PRESSURE
        VISCOSITY
        VOLUMETRIC_HEAT_CAPACITY
        VOLUME_FRACTION
        WATER_ACTIVITY
        WATER_CONTENT_MASS
        WATER_CONTENT_MOLE
        WAVELENGTH
    }

    %% Relationships (one per referencing field, spec order)
    FAIRFluidsDocument "1" <|-- "1" Citation
    FAIRFluidsDocument "1" <|-- "1" Curation
    FAIRFluidsDocument "1" <|-- "*" Compound
    FAIRFluidsDocument "1" <|-- "*" System
    FAIRFluidsDocument "1" <|-- "*" Sample
    FAIRFluidsDocument "1" <|-- "*" StateSpace
    FAIRFluidsDocument "1" <|-- "*" Method
    FAIRFluidsDocument "1" <|-- "*" Derivation
    FAIRFluidsDocument "1" <|-- "*" DataSet
    FAIRFluidsDocument "1" <|-- "*" ExternalReference
    Citation "1" <|-- "1" LitType
    Citation "1" <|-- "*" Author
    Citation "1" <|-- "*" KeyValue
    Compound "1" <|-- "*" ChemicalLot
    System "1" <|-- "*" Component
    Component "1" <|-- "1" ComponentRole
    StateSpace "1" <|-- "*" Dimension
    StateSpace "1" <|-- "*" Dimension
    Dimension "1" <|-- "1" QuantityKind
    Dimension "1" <|-- "1" UnitDefinition
    Dimension "1" <|-- "1" Phase
    Dimension "1" <|-- "1" ReferenceState
    Dimension "1" <|-- "1" Domain
    Dimension "1" <|-- "1" MolarBasis
    Dimension "1" <|-- "*" UncertaintyComponent
    ReferenceState "1" <|-- "1" UnitDefinition
    ReferenceState "1" <|-- "1" UnitDefinition
    MolarBasis "1" <|-- "*" MolarBasisConstituent
    DataSet "1" <|-- "1" Citation
    DataSet "1" <|-- "*" Series
    DataSet "1" <|-- "*" FittedModel
    DataSet "1" <|-- "1" Curation
    DataSet "1" <|-- "*" ExternalReference
    Series "1" <|-- "*" Condition
    Series "1" <|-- "1" Phase
    Series "1" <|-- "1" SampleStorage
    Series "1" <|-- "*" ExternalReference
    Series "1" <|-- "*" DataPoint
    Condition "1" <|-- "1" QuantityKind
    Condition "1" <|-- "1" UnitDefinition
    Condition "1" <|-- "1" Uncertainty
    Condition "1" <|-- "1" Phase
    Condition "1" <|-- "1" StateConstraint
    Condition "1" <|-- "1" Composition
    Composition "1" <|-- "1" CompositionType
    Composition "1" <|-- "1" CompositionClosure
    Composition "1" <|-- "1" WaterBasis
    Composition "1" <|-- "1" Phase
    Composition "1" <|-- "*" CompositionEntry
    CompositionEntry "1" <|-- "1" Uncertainty
    CompositionEntry "1" <|-- "1" UnitDefinition
    DataPoint "1" <|-- "*" DimensionValue
    DataPoint "1" <|-- "*" DimensionValue
    DataPoint "1" <|-- "1" Phase
    DimensionValue "1" <|-- "1" LimitType
    DimensionValue "1" <|-- "1" Uncertainty
    Method "1" <|-- "1" MethodType
    Method "1" <|-- "*" KeyValue
    Derivation "1" <|-- "1" OperationType
    Derivation "1" <|-- "*" ExternalReference
    Derivation "1" <|-- "*" KeyValue
    Derivation "1" <|-- "*" KeyValue
    KeyValue "1" <|-- "1" UnitDefinition
    ExternalReference "1" <|-- "1" ReferenceType
    Sample "1" <|-- "1" Preparation
    Sample "1" <|-- "*" ExternalReference
    Preparation "1" <|-- "1" UnitDefinition
    Preparation "1" <|-- "1" UnitDefinition
    Preparation "1" <|-- "*" Weighing
    Preparation "1" <|-- "1" Composition
    Preparation "1" <|-- "*" ExternalReference
    Weighing "1" <|-- "1" UnitDefinition
    ChemicalLot "1" <|-- "1" LotSource
    ChemicalLot "1" <|-- "1" LotStatus
    ChemicalLot "1" <|-- "*" PurificationStep
    ChemicalLot "1" <|-- "*" ExternalReference
    PurificationStep "1" <|-- "1" CompositionType
    SampleStorage "1" <|-- "1" UnitDefinition
    SampleStorage "1" <|-- "1" UnitDefinition
    SampleStorage "1" <|-- "1" UnitDefinition
    UnitDefinition "1" <|-- "*" BaseUnit
    Uncertainty "1" <|-- "1" UncertaintyType
    Uncertainty "1" <|-- "1" EvaluationType
    UncertaintyComponent "1" <|-- "1" UncertaintyType
    UncertaintyComponent "1" <|-- "1" EvaluationType
    UncertaintyComponent "1" <|-- "1" CorrelationScope
    FittedModel "1" <|-- "1" QuantityKind
    FittedModel "1" <|-- "*" ModelVariable
    FittedModel "1" <|-- "1" OperationType
    FittedModel "1" <|-- "*" FittedParameter
    FittedModel "1" <|-- "*" Condition
    FittedModel "1" <|-- "1" Domain
    FittedModel "1" <|-- "*" KeyValue
    FittedModel "1" <|-- "*" KeyValue
    FittedModel "1" <|-- "*" ExternalReference
    ModelVariable "1" <|-- "1" VariableRole
    ModelVariable "1" <|-- "1" QuantityKind
    ModelVariable "1" <|-- "1" UnitDefinition
    FittedParameter "1" <|-- "1" UnitDefinition
    FittedParameter "1" <|-- "1" QuantityKind
    FittedParameter "1" <|-- "1" Uncertainty
    Curation "1" <|-- "1" ExtractionMethod
    Curation "1" <|-- "1" ReviewStatus
```
