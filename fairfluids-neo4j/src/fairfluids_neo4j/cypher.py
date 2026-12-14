"""Cypher schema and batched MERGE statements."""

from __future__ import annotations

# Neo4j Community supports property uniqueness constraints but not NODE KEY.
# Composite UNIQUE plus mandatory IDs in DocumentIR provides the same uniqueness
# guarantee required by the projection contract.
SCHEMA_STATEMENTS_BASE: tuple[str, ...] = (
    """
    CREATE CONSTRAINT compound_inchikey IF NOT EXISTS
      FOR (c:Compound) REQUIRE c.inchikey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT compound_identity IF NOT EXISTS
      FOR (c:Compound) REQUIRE c.identityKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT compound_fallback IF NOT EXISTS
      FOR (c:Compound) REQUIRE c.fallbackKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT system_key IF NOT EXISTS
      FOR (s:System) REQUIRE s.systemKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT unit_ucum IF NOT EXISTS
      FOR (u:Unit) REQUIRE u.ucumCode IS UNIQUE
    """,
    """
    CREATE CONSTRAINT method_id IF NOT EXISTS
      FOR (m:Method) REQUIRE (m.docId, m.methodId) IS UNIQUE
    """,
    """
    CREATE CONSTRAINT datapoint_id IF NOT EXISTS
      FOR (d:DataPoint) REQUIRE (d.docId, d.seriesId, d.datapointId) IS UNIQUE
    """,
    """
    CREATE CONSTRAINT document_id IF NOT EXISTS
      FOR (d:Document) REQUIRE d.documentId IS UNIQUE
    """,
    """
    CREATE CONSTRAINT statespace_key IF NOT EXISTS
      FOR (s:StateSpace) REQUIRE s.stateSpaceKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT dimension_key IF NOT EXISTS
      FOR (d:Dimension) REQUIRE d.dimensionKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT dataset_key IF NOT EXISTS
      FOR (d:DataSet) REQUIRE d.datasetKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT series_key IF NOT EXISTS
      FOR (s:Series) REQUIRE s.seriesKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT statevalue_key IF NOT EXISTS
      FOR (sv:StateValue) REQUIRE sv.valueKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT propvalue_key IF NOT EXISTS
      FOR (pv:PropValue) REQUIRE pv.valueKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT derivation_key IF NOT EXISTS
      FOR (d:Derivation) REQUIRE d.derivationKey IS UNIQUE
    """,
    """
    CREATE CONSTRAINT fluid_key IF NOT EXISTS
      FOR (f:FluidIdentity) REQUIRE f.fluidKey IS UNIQUE
    """,
    """
    CREATE INDEX document_review IF NOT EXISTS
      FOR (d:Document) ON (d.reviewStatus)
    """,
    """
    CREATE INDEX statevalue_qty_val IF NOT EXISTS
      FOR (sv:StateValue) ON (sv.quantity, sv.value)
    """,
    """
    CREATE INDEX propvalue_qty IF NOT EXISTS
      FOR (pv:PropValue) ON (pv.quantity)
    """,
    """
    CREATE INDEX statevalue_src_qty IF NOT EXISTS
      FOR (sv:StateValue) ON (sv.sourceQuantity)
    """,
    """
    CREATE INDEX propvalue_src_qty IF NOT EXISTS
      FOR (pv:PropValue) ON (pv.sourceQuantity)
    """,
)


MERGE_DOCUMENTS = """
UNWIND $rows AS row
MERGE (d:Document {documentId: row.docId})
SET d.version = row.version,
    d.doi = row.doi,
    d.title = row.title,
    d.publicationYear = row.publicationYear,
    d.reviewStatus = row.reviewStatus,
    d.loadState = 'loading'
"""

MERGE_IDENTIFIED_COMPOUNDS = """
UNWIND $rows AS row
MERGE (c:Compound {inchikey: row.inchikey})
  ON CREATE SET c.identityKey = row.identityKey
SET c.commonName = coalesce(c.commonName, row.commonName),
    c.iupacName = coalesce(c.iupacName, row.iupacName),
    c.cas = coalesce(c.cas, row.cas),
    c.mw = coalesce(c.mw, row.mw),
    c.smiles = coalesce(c.smiles, row.smiles),
    c.formula = coalesce(c.formula, row.formula),
    c.unmergedIdentity = false
"""

MERGE_FALLBACK_COMPOUNDS = """
UNWIND $rows AS row
MERGE (c:Compound {fallbackKey: row.fallbackKey})
SET c.identityKey = row.identityKey,
    c.commonName = row.commonName,
    c.iupacName = row.iupacName,
    c.cas = row.cas,
    c.mw = row.mw,
    c.smiles = row.smiles,
    c.formula = row.formula,
    c.unmergedIdentity = true,
    c.sourceDocId = row.docId,
    c.sourceCompoundId = row.compoundId
"""

MERGE_SYSTEMS = """
UNWIND $rows AS row
MATCH (doc:Document {documentId: row.docId})
MERGE (s:System {systemKey: row.systemKey})
  ON CREATE SET s.identitySignature = row.identitySignature
SET s.name = coalesce(s.name, row.name),
    s.description = coalesce(s.description, row.description)
MERGE (doc)-[r:DECLARES_SYSTEM {systemId: row.systemId}]->(s)
SET r.roles = row.roles
"""

MERGE_SYSTEM_COMPONENTS = """
UNWIND $rows AS row
MATCH (s:System {systemKey: row.systemKey})
MATCH (c:Compound {identityKey: row.compoundIdentityKey})
MERGE (s)-[:HAS_COMPONENT]->(c)
"""

MERGE_METHODS = """
UNWIND $rows AS row
MATCH (doc:Document {documentId: row.docId})
MERGE (m:Method {docId: row.docId, methodId: row.methodId})
SET m.type = row.type,
    m.name = row.name,
    m.description = row.description,
    m.software = row.software
MERGE (doc)-[:DECLARES_METHOD]->(m)
"""

MERGE_UNITS = """
UNWIND $rows AS row
MERGE (u:Unit {ucumCode: row.ucumCode})
"""

MERGE_STATE_SPACES = """
UNWIND $rows AS row
MATCH (doc:Document {documentId: row.docId})
MERGE (ss:StateSpace {stateSpaceKey: row.stateSpaceKey})
SET ss.docId = row.docId,
    ss.stateSpaceId = row.stateSpaceId,
    ss.name = row.name
MERGE (doc)-[:DECLARES_STATE_SPACE]->(ss)
"""

MERGE_INPUT_DIMENSIONS = """
UNWIND $rows AS row
MATCH (ss:StateSpace {stateSpaceKey: row.stateSpaceKey})
MATCH (u:Unit {ucumCode: row.ucum})
MERGE (d:Dimension {dimensionKey: row.dimensionKey})
SET d.docId = row.docId,
    d.stateSpaceId = row.stateSpaceId,
    d.dimensionId = row.dimensionId,
    d.quantity = row.quantity,
    d.appliesTo = row.appliesTo,
    d.phase = row.phase,
    d.phaseOf = row.phaseOf,
    d.referenceState = row.referenceState,
    d.molarBasis = row.molarBasis,
    d.direction = 'input'
MERGE (ss)-[r:HAS_INPUT_DIM]->(d)
SET r.index = row.index
MERGE (d)-[:USES_UNIT]->(u)
"""

MERGE_OUTPUT_DIMENSIONS = """
UNWIND $rows AS row
MATCH (ss:StateSpace {stateSpaceKey: row.stateSpaceKey})
MATCH (u:Unit {ucumCode: row.ucum})
MERGE (d:Dimension {dimensionKey: row.dimensionKey})
SET d.docId = row.docId,
    d.stateSpaceId = row.stateSpaceId,
    d.dimensionId = row.dimensionId,
    d.quantity = row.quantity,
    d.appliesTo = row.appliesTo,
    d.phase = row.phase,
    d.phaseOf = row.phaseOf,
    d.referenceState = row.referenceState,
    d.molarBasis = row.molarBasis,
    d.direction = 'output'
MERGE (ss)-[r:HAS_OUTPUT_DIM]->(d)
SET r.index = row.index
MERGE (d)-[:USES_UNIT]->(u)
"""

MERGE_DATASETS = """
UNWIND $rows AS row
MATCH (doc:Document {documentId: row.docId})
MATCH (sys:System {systemKey: row.systemKey})
MATCH (ss:StateSpace {stateSpaceKey: row.stateSpaceKey})
MERGE (ds:DataSet {datasetKey: row.datasetKey})
SET ds.docId = row.docId,
    ds.datasetId = row.datasetId,
    ds.name = row.name,
    ds.description = row.description
MERGE (doc)-[:HAS_DATASET]->(ds)
MERGE (ds)-[:OF_SYSTEM]->(sys)
MERGE (ds)-[:USES_STATE_SPACE]->(ss)
"""

MERGE_SERIES = """
UNWIND $rows AS row
MATCH (ds:DataSet {datasetKey: row.datasetKey})
MERGE (s:Series {seriesKey: row.seriesKey})
SET s.docId = row.docId,
    s.datasetId = row.datasetId,
    s.seriesId = row.seriesId,
    s.description = row.description,
    s.replicateGroup = row.replicateGroup,
    s.phase = row.phase,
    s.stateConstraint = row.stateConstraint
MERGE (ds)-[:HAS_SERIES]->(s)
"""

# Series-level constant composition. Distinct relationship type from the
# System membership edge (:System)-[:HAS_COMPONENT] so a traversal never
# conflates chemical membership with a quantitative series composition.
MERGE_SERIES_COMPOSITION = """
UNWIND $rows AS row
MATCH (s:Series {seriesKey: row.seriesKey})
MATCH (c:Compound {identityKey: row.compoundIdentityKey})
MERGE (s)-[r:HAS_COMPOSITION]->(c)
SET r.fraction = row.fraction,
    r.quantity = 'mole_fraction',
    r.ucum = '1',
    r.closure = row.closure,
    r.waterBasis = row.waterBasis
"""

MERGE_DATAPOINTS = """
UNWIND $rows AS row
MATCH (s:Series {seriesKey: row.seriesKey})
MERGE (dp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.datapointId
})
SET dp.datapointKey = row.datapointKey,
    dp.phaseGroup = row.phaseGroup,
    dp.observedPhase = row.observedPhase,
    dp.observedPhaseOf = row.observedPhaseOf
MERGE (s)-[:HAS_POINT]->(dp)
"""

MERGE_STATE_VALUES = """
UNWIND $rows AS row
MATCH (dp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.datapointId
})
MATCH (u:Unit {ucumCode: row.props.ucum})
MERGE (sv:StateValue {valueKey: row.valueKey})
SET sv += row.props, sv.docId = row.docId
MERGE (dp)-[r:AT]->(sv)
SET r.isFixed = row.isFixed,
    r.dimensionIndex = row.dimensionIndex
MERGE (sv)-[:IN_UNIT]->(u)
"""

MERGE_COMPOSITION_STATE_VALUES = """
UNWIND $rows AS row
MATCH (dp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.datapointId
})
MATCH (u:Unit {ucumCode: row.props.ucum})
MATCH (c:Compound {identityKey: row.compoundIdentityKey})
MERGE (sv:StateValue {valueKey: row.valueKey})
SET sv += row.props, sv.docId = row.docId
MERGE (dp)-[r:AT]->(sv)
SET r.isFixed = row.isFixed
MERGE (sv)-[:IN_UNIT]->(u)
MERGE (sv)-[:OF_COMPOUND]->(c)
"""

MERGE_PROP_VALUES = """
UNWIND $rows AS row
MATCH (dp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.datapointId
})
MATCH (u:Unit {ucumCode: row.props.ucum})
MERGE (pv:PropValue {valueKey: row.valueKey})
SET pv += row.props, pv.docId = row.docId
MERGE (dp)-[:MEASURED]->(pv)
MERGE (pv)-[:IN_UNIT]->(u)
"""

MERGE_SERIES_METHODS = """
UNWIND $rows AS row
MATCH (s:Series {seriesKey: row.seriesKey})
MATCH (m:Method {docId: row.docId, methodId: row.methodId})
OPTIONAL MATCH (s)-[old:EFFECTIVE_METHOD]->(:Method)
DELETE old
MERGE (s)-[:EFFECTIVE_METHOD]->(m)
"""

MERGE_PROP_METHODS = """
UNWIND $rows AS row
MATCH (pv:PropValue {valueKey: row.valueKey})
MATCH (m:Method {docId: row.docId, methodId: row.methodId})
OPTIONAL MATCH (pv)-[old:EFFECTIVE_METHOD]->(:Method)
DELETE old
MERGE (pv)-[:EFFECTIVE_METHOD]->(m)
"""

# A Derivation the *document* declares (v3.3, D8): defined once, referenced
# from a Dimension (the whole column is computed), a DataPoint (the point is
# not primary) or a single DimensionValue. The loader's own unit conversions
# keep their separate statements below.
MERGE_DERIVATIONS = """
UNWIND $rows AS row
MATCH (doc:Document {documentId: row.docId})
MERGE (d:Derivation {derivationKey: row.derivationKey})
SET d.docId = row.docId,
    d.derivationId = row.derivationId,
    d.operationType = row.operationType,
    d.operationName = row.operationName,
    d.description = row.description,
    d.sourceDimension = row.sourceDimension,
    d.sourceDatapoint = row.sourceDatapoint,
    d.sourceSeries = row.sourceSeries,
    d.sourceFittedModel = row.sourceFittedModel
MERGE (doc)-[:DECLARES_DERIVATION]->(d)
"""

MERGE_DIMENSION_DERIVATIONS = """
UNWIND $rows AS row
MATCH (dim:Dimension {dimensionKey: row.dimensionKey})
MATCH (d:Derivation {derivationKey: row.derivationKey})
MERGE (dim)-[:DERIVED_BY]->(d)
"""

MERGE_DATAPOINT_DERIVATIONS = """
UNWIND $rows AS row
MATCH (dp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.datapointId
})
MATCH (d:Derivation {derivationKey: row.derivationKey})
MERGE (dp)-[:DERIVED_BY]->(d)
"""

MERGE_VALUE_DERIVATIONS = """
UNWIND $rows AS row
MATCH (d:Derivation {derivationKey: row.derivationKey})
OPTIONAL MATCH (sv:StateValue {valueKey: row.valueKey})
OPTIONAL MATCH (pv:PropValue {valueKey: row.valueKey})
FOREACH (_ IN CASE WHEN sv IS NULL THEN [] ELSE [1] END |
  MERGE (sv)-[:DERIVED_BY]->(d)
)
FOREACH (_ IN CASE WHEN pv IS NULL THEN [] ELSE [1] END |
  MERGE (pv)-[:DERIVED_BY]->(d)
)
"""

MERGE_COMPOSITION_DERIVATIONS = """
UNWIND $rows AS row
MATCH (s:Series {seriesKey: row.seriesKey})
MERGE (d:Derivation {derivationKey: row.derivationKey})
SET d.operationType = 'unit_conversion',
    d.operationName = row.operationName,
    d.sourceRepresentation = row.sourceRepresentation,
    d.docId = row.docId
MERGE (s)-[:DERIVED_BY]->(d)
"""

MERGE_STATE_DERIVATIONS = """
UNWIND $rows AS row
MATCH (target:StateValue {valueKey: row.targetValueKey})
MATCH (sourceDp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.sourceDatapoint
})
OPTIONAL MATCH (sourceState:StateValue {valueKey: row.sourceValueKey})
OPTIONAL MATCH (sourceProp:PropValue {valueKey: row.sourceValueKey})
MERGE (d:Derivation {derivationKey: row.derivationKey})
SET d.operationType = 'unit_conversion',
    d.operationName = row.operationName,
    d.sourceDatapoint = [row.sourceDatapoint],
    d.docId = row.docId
MERGE (target)-[:DERIVED_BY]->(d)
MERGE (d)-[:SOURCE_DATAPOINT]->(sourceDp)
FOREACH (_ IN CASE WHEN sourceState IS NULL THEN [] ELSE [1] END |
  MERGE (d)-[:USED_VALUE]->(sourceState)
)
FOREACH (_ IN CASE WHEN sourceProp IS NULL THEN [] ELSE [1] END |
  MERGE (d)-[:USED_VALUE]->(sourceProp)
)
"""

MERGE_PROP_DERIVATIONS = """
UNWIND $rows AS row
MATCH (target:PropValue {valueKey: row.targetValueKey})
MATCH (sourceDp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.sourceDatapoint
})
OPTIONAL MATCH (sourceState:StateValue {valueKey: row.sourceValueKey})
OPTIONAL MATCH (sourceProp:PropValue {valueKey: row.sourceValueKey})
MERGE (d:Derivation {derivationKey: row.derivationKey})
SET d.operationType = 'unit_conversion',
    d.operationName = row.operationName,
    d.sourceDatapoint = [row.sourceDatapoint],
    d.docId = row.docId
MERGE (target)-[:DERIVED_BY]->(d)
MERGE (d)-[:SOURCE_DATAPOINT]->(sourceDp)
FOREACH (_ IN CASE WHEN sourceState IS NULL THEN [] ELSE [1] END |
  MERGE (d)-[:USED_VALUE]->(sourceState)
)
FOREACH (_ IN CASE WHEN sourceProp IS NULL THEN [] ELSE [1] END |
  MERGE (d)-[:USED_VALUE]->(sourceProp)
)
"""

MERGE_FLUID_IDENTITIES = """
UNWIND $rows AS row
MATCH (sys:System {systemKey: row.systemKey})
MERGE (f:FluidIdentity {fluidKey: row.fluidKey})
SET f.systemKey = row.systemKey,
    f.phase = row.phase,
    f.compositionSignature = row.compositionSignature
MERGE (f)-[:OF_SYSTEM]->(sys)
"""

MERGE_FLUID_COMPONENTS = """
UNWIND $rows AS row
MATCH (f:FluidIdentity {fluidKey: row.fluidKey})
MATCH (c:Compound {identityKey: row.compoundIdentityKey})
MERGE (f)-[r:HAS_COMPOSITION]->(c)
SET r.fraction = row.fraction,
    r.quantity = 'mole_fraction',
    r.ucum = '1'
"""

MERGE_SERIES_FLUIDS = """
UNWIND $rows AS row
MATCH (s:Series {seriesKey: row.seriesKey})
MATCH (f:FluidIdentity {fluidKey: row.fluidKey})
MERGE (s)-[:OF_FLUID]->(f)
"""

MERGE_DATAPOINT_FLUIDS = """
UNWIND $rows AS row
MATCH (dp:DataPoint {
  docId: row.docId,
  seriesId: row.seriesId,
  datapointId: row.datapointId
})
MATCH (f:FluidIdentity {fluidKey: row.fluidKey})
MERGE (dp)-[:OF_FLUID]->(f)
"""

# Document-owned subgraph only. Shared Compound / System / Unit / FluidIdentity
# nodes stay; orphan cleanup runs after the delete.
DELETE_DOCUMENT = """
MATCH (d:Document {documentId: $docId})
OPTIONAL MATCH (d)-[:HAS_DATASET]->(ds:DataSet)
OPTIONAL MATCH (ds)-[:HAS_SERIES]->(s:Series)
OPTIONAL MATCH (s)-[:HAS_POINT]->(dp:DataPoint)
OPTIONAL MATCH (dp)-[:AT|MEASURED]->(val)
OPTIONAL MATCH (val)-[:DERIVED_BY]->(der1)
OPTIONAL MATCH (s)-[:DERIVED_BY]->(der2)
// v3.3 (D8): a Derivation the document declares is owned by it, and an
// inline one (<= v3.2) hangs off the DataPoint — both go with the document.
OPTIONAL MATCH (d)-[:DECLARES_DERIVATION]->(der3:Derivation)
OPTIONAL MATCH (dp)-[:DERIVED_BY]->(der4:Derivation)
OPTIONAL MATCH (d)-[:DECLARES_METHOD]->(m:Method)
OPTIONAL MATCH (d)-[:DECLARES_STATE_SPACE]->(ss:StateSpace)
OPTIONAL MATCH (ss)-[:HAS_INPUT_DIM|HAS_OUTPUT_DIM]->(dim:Dimension)
OPTIONAL MATCH (c:Compound {unmergedIdentity: true, sourceDocId: $docId})
DETACH DELETE der1, der2, der3, der4, val, dp, s, ds, m, dim, ss, c, d
"""

# Sweep order matters: an orphaned FluidIdentity still points at its System,
# so fluids go first (loader.unload) or the System survives one more reload.
DELETE_ORPHAN_SYSTEMS = """
MATCH (sys:System)
WHERE NOT (sys)<-[:DECLARES_SYSTEM]-() AND NOT (sys)<-[:OF_SYSTEM]-()
DETACH DELETE sys
"""

DELETE_ORPHAN_FLUIDS = """
MATCH (f:FluidIdentity)
WHERE NOT (f)<-[:OF_FLUID]-()
DETACH DELETE f
"""


WRITE_QUERIES: tuple[tuple[str, str], ...] = (
    ("documents", MERGE_DOCUMENTS),
    ("identified_compounds", MERGE_IDENTIFIED_COMPOUNDS),
    ("fallback_compounds", MERGE_FALLBACK_COMPOUNDS),
    ("systems", MERGE_SYSTEMS),
    ("system_components", MERGE_SYSTEM_COMPONENTS),
    ("methods", MERGE_METHODS),
    ("units", MERGE_UNITS),
    ("state_spaces", MERGE_STATE_SPACES),
    ("input_dimensions", MERGE_INPUT_DIMENSIONS),
    ("output_dimensions", MERGE_OUTPUT_DIMENSIONS),
    ("datasets", MERGE_DATASETS),
    ("series", MERGE_SERIES),
    ("series_composition", MERGE_SERIES_COMPOSITION),
    ("datapoints", MERGE_DATAPOINTS),
    ("state_values", MERGE_STATE_VALUES),
    ("composition_state_values", MERGE_COMPOSITION_STATE_VALUES),
    ("prop_values", MERGE_PROP_VALUES),
    ("series_methods", MERGE_SERIES_METHODS),
    ("prop_methods", MERGE_PROP_METHODS),
    ("derivations", MERGE_DERIVATIONS),
    ("dimension_derivations", MERGE_DIMENSION_DERIVATIONS),
    ("datapoint_derivations", MERGE_DATAPOINT_DERIVATIONS),
    ("value_derivations", MERGE_VALUE_DERIVATIONS),
    ("composition_derivations", MERGE_COMPOSITION_DERIVATIONS),
    ("state_derivations", MERGE_STATE_DERIVATIONS),
    ("prop_derivations", MERGE_PROP_DERIVATIONS),
    ("fluid_identities", MERGE_FLUID_IDENTITIES),
    ("fluid_components", MERGE_FLUID_COMPONENTS),
    ("series_fluids", MERGE_SERIES_FLUIDS),
    ("datapoint_fluids", MERGE_DATAPOINT_FLUIDS),
)


WORKED_QUERY = """
MATCH (sys:System {systemKey:$xy})<-[:OF_SYSTEM]-(:DataSet)
      -[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(dp:DataPoint)
MATCH (dp)-[:AT]->(t:StateValue {quantity:'temperature'})
      WHERE t.value >= 270 AND t.value <= 310
MATCH (dp)-[:AT]->(p:StateValue {quantity:'pressure'})
      WHERE abs(p.value - 100.0) < 1.0
MATCH (dp)-[:MEASURED]->(v:PropValue {quantity:'viscosity'})
OPTIONAL MATCH (v)-[:EFFECTIVE_METHOD]->(m:Method)
RETURN v.value AS eta, v.ucum, t.value AS T_K,
       coalesce(m.name,'—') AS method
ORDER BY T_K
"""


__all__ = [
    "DELETE_DOCUMENT",
    "DELETE_ORPHAN_FLUIDS",
    "DELETE_ORPHAN_SYSTEMS",
    "SCHEMA_STATEMENTS",
    "WORKED_QUERY",
    "WRITE_QUERIES",
]


# ---------------------------------------------------------------------------
# Document ownership (v4 projection): every node a document owns carries its
# docId, so unloading is one indexed delete per label in bounded transactions
# — not one traversal whose row count is the product of a document's values,
# derivations, methods and dimensions (that query hit the transaction memory
# limit on large documents and left the old subgraph in place).
# ---------------------------------------------------------------------------

#: Bumped whenever what a load writes changes; stored on the Document.
#: 5 (2026-12-07): Dimension.phase / phaseOf.
PROJECTION_VERSION = "5"

#: Labels whose nodes belong to exactly one document, leaves first.
OWNED_LABELS: tuple[str, ...] = (
    "StateValue",
    "PropValue",
    "DataPoint",
    "Derivation",
    "Series",
    "DataSet",
    "Dimension",
    "StateSpace",
    "Method",
)

OWNED_DOC_ID_INDEXES: tuple[str, ...] = tuple(
    f"CREATE INDEX {label.lower()}_doc IF NOT EXISTS FOR (n:{label}) ON (n.docId)"
    for label in OWNED_LABELS
)


def delete_owned(label: str) -> str:
    """Delete one label's nodes of a document, 2000 per transaction.

    Auto-commit only (``CALL … IN TRANSACTIONS``): run with
    ``Neo4jConnection.execute``, never inside an explicit transaction.
    """
    if label not in OWNED_LABELS:
        raise ValueError(f"{label!r} is not a document-owned label")
    return (
        f"MATCH (n:{label} {{docId: $docId}}) "
        "CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 2000 ROWS"
    )


DELETE_UNMERGED_COMPOUNDS = """
MATCH (c:Compound {unmergedIdentity: true, sourceDocId: $docId})
DETACH DELETE c
"""

DELETE_DOCUMENT_NODE = """
MATCH (d:Document {documentId: $docId})
DETACH DELETE d
"""

MARK_LOAD_COMPLETE = """
MATCH (d:Document {documentId: $docId})
SET d.loadState = 'complete',
    d.projectionVersion = $projectionVersion,
    d.loadedAt = datetime()
"""

DOCUMENT_PROJECTION_VERSION = """
MATCH (d:Document {documentId: $docId})
RETURN d.projectionVersion AS projectionVersion, d.loadState AS loadState
"""

SCHEMA_STATEMENTS: tuple[str, ...] = SCHEMA_STATEMENTS_BASE + OWNED_DOC_ID_INDEXES
