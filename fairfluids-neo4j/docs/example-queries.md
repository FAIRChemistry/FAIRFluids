# Example Cypher queries

Written against the graph produced by `fairfluids-neo4j` (projection version
4). Every quantity has one canonical unit — mostly SI, with deliberate
exceptions chosen to match the corpus: temperature in `K`, pressure in `kPa`,
viscosity in `Pa.s`, density in `kg/m3`, mole fraction in `1`, frequency in
`MHz`, wavelength in `nm` (`canonicalize.CANONICAL_UNITS`). Queries target
Neo4j 5.

Since projection version 5, a `Dimension` carries `phase` (and `phaseOf`): the
phase its column describes, e.g. `liquid` or `gas`. Filter on it before you
compare values across papers; a vapour viscosity of water is 10⁻⁵ Pa·s.

Since projection version 4:

* every node a document owns carries `docId`; a `Document` has
  `loadState` (`loading` until its last batch is in, then `complete`),
  `projectionVersion` and `loadedAt` — filter `loadState = 'complete'` to skip a
  load that died half-way;
* a `StateValue`/`PropValue` may carry `uncertainty` (or `uncertaintyLower` /
  `uncertaintyUpper`) in the value's canonical unit, plus `uncertaintyType`,
  `coverageProbability`, `coverageFactor`, `uncertaintyRelative`;
* a `HAS_COMPOSITION` edge with `closure = 'under_determined'` is a partial
  composition: the components it does not name are unknown, not absent;
* `System` and `FluidIdentity` keys are versioned (`system:v2:…`) and hash
  membership only; each paper's component roles are on its
  `(:Document)-[:DECLARES_SYSTEM {roles}]->(:System)` edge.

## Schema at a glance

```
(:Document)-[:HAS_DATASET]->(:DataSet)-[:OF_SYSTEM]->(:System)
(:System)-[:HAS_COMPONENT {role}]->(:Compound)          // chemical membership
(:DataSet)-[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(:DataPoint)

// State axis — Rule 1: every DataPoint carries uniform :AT edges
(:DataPoint)-[:AT {isFixed, dimensionIndex}]->(:StateValue {quantity, value, ucum,
                                                            sourceQuantity, appliesTo})
(:DataPoint)-[:MEASURED]->(:PropValue {quantity, value, ucum, sourceQuantity})

// Composition rides the SAME :AT axis as T and p (one query form for T/p/x)
(:DataPoint)-[:AT {isFixed}]->(:StateValue {quantity:'mole_fraction'})
            -[:OF_COMPOUND]->(:Compound)                 // per-point, cross-document
(:Series)-[:HAS_COMPOSITION {fraction, closure, waterBasis}]->(:Compound)
            // series-level constant, coarse filter. closure=UNDER_DETERMINED means a
            // missing component is unknown, not absent; waterBasis=WATER_INCLUDED
            // means KF water is in the fractions, so the numbers are not comparable
            // with a nominal one.

// Method — Rule 3: precedence resolved to a direct edge
(:PropValue)-[:EFFECTIVE_METHOD]->(:Method)
(:Series)-[:EFFECTIVE_METHOD]->(:Method)

// Fluid identity — System + binned composition + phase, shared across papers
(:DataPoint)-[:OF_FLUID]->(:FluidIdentity)-[:OF_SYSTEM]->(:System)
(:Series)-[:OF_FLUID]->(:FluidIdentity)
(:FluidIdentity)-[:HAS_COMPOSITION {fraction}]->(:Compound)
(:Document {doi, reviewStatus})

// Provenance (off the retrieval path) — Rule 2 / non-scalar conversions
(:StateValue|:PropValue)-[:DERIVED_BY]->(:Derivation {operationType, operationName})

// Provenance the document itself declares (v3.3): one Derivation node, referenced
// from the column, the point, or the single value — most specific wins
(:Document)-[:DECLARES_DERIVATION]->(:Derivation {derivationId, operationType,
                                                  operationName, sourceDimension})
(:Dimension)-[:DERIVED_BY]->(:Derivation)   // the whole column is computed
(:DataPoint)-[:DERIVED_BY]->(:Derivation)   // the point is not primary
(:StateValue|:PropValue)-[:DERIVED_BY]->(:Derivation)

// v3.3 context that changes what a number means
(:Dimension {molarBasis})   // JSON: the formula unit counted as one mole, so two
                            // papers' molar volumes are comparable only if it matches
(:Series {stateConstraint}) // e.g. ["pressure=saturation"]: the quantity is pinned by
                            // a constraint, and no pressure number exists to store
```

Key identifiers used below:
- Glycerol InChIKey `PEDCQBHIVMGVHV-UHFFFAOYSA-N`
- Water InChIKey `XLYOFNOQVPJJNP-UHFFFAOYSA-N`

---

## 1. Glycerol + water: viscosity vs temperature, all mole fractions

Binary glycerol/water. Composition is read off the same `:AT` axis as temperature,
so a single point yields `(T, x_glycerol, x_water, η)`. `OF_COMPOUND` resolves each
mole fraction to the globally deduplicated compound, so this works no matter which
document each series came from (Rule 4).

```cypher
MATCH (sys:System)-[:HAS_COMPONENT]->(:Compound {inchikey:'PEDCQBHIVMGVHV-UHFFFAOYSA-N'})
MATCH (sys)-[:HAS_COMPONENT]->(:Compound {inchikey:'XLYOFNOQVPJJNP-UHFFFAOYSA-N'})
WHERE count { (sys)-[:HAS_COMPONENT]->() } = 2          // exactly binary
MATCH (sys)<-[:OF_SYSTEM]-(:DataSet)-[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(dp:DataPoint)
MATCH (dp)-[:MEASURED]->(v:PropValue {quantity:'viscosity'})
MATCH (dp)-[:AT]->(t:StateValue {quantity:'temperature'})
MATCH (dp)-[:AT]->(x:StateValue {quantity:'mole_fraction'})-[:OF_COMPOUND]->(c:Compound)
RETURN t.value AS T_K,
       v.value AS eta_Pa_s,
       collect({compound: c.commonName, x: x.value}) AS mole_fractions
ORDER BY T_K
```

To pin one composition (e.g. glycerol mole fraction near 0.3):

```cypher
MATCH (sys:System)-[:HAS_COMPONENT]->(:Compound {inchikey:'PEDCQBHIVMGVHV-UHFFFAOYSA-N'})
MATCH (sys)-[:HAS_COMPONENT]->(:Compound {inchikey:'XLYOFNOQVPJJNP-UHFFFAOYSA-N'})
WHERE count { (sys)-[:HAS_COMPONENT]->() } = 2
MATCH (sys)<-[:OF_SYSTEM]-(:DataSet)-[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(dp:DataPoint)
MATCH (dp)-[:AT]->(xg:StateValue {quantity:'mole_fraction'})
      -[:OF_COMPOUND]->(:Compound {inchikey:'PEDCQBHIVMGVHV-UHFFFAOYSA-N'})
WHERE abs(xg.value - 0.30) < 0.02
MATCH (dp)-[:AT]->(t:StateValue {quantity:'temperature'})
MATCH (dp)-[:MEASURED]->(v:PropValue {quantity:'viscosity'})
RETURN xg.value AS x_glycerol, t.value AS T_K, v.value AS eta_Pa_s
ORDER BY T_K
```

---

## 2. All single-component (pure) systems

```cypher
MATCH (sys:System)-[:HAS_COMPONENT]->(c:Compound)
WITH sys, collect(c) AS components
WHERE size(components) = 1
RETURN sys.systemKey            AS systemKey,
       components[0].commonName AS compound,
       components[0].inchikey   AS inchikey
ORDER BY compound
```

Add measurement coverage per pure system:

```cypher
MATCH (sys:System)-[:HAS_COMPONENT]->(c:Compound)
WITH sys, collect(c) AS components
WHERE size(components) = 1
MATCH (sys)<-[:OF_SYSTEM]-(:DataSet)-[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(dp:DataPoint)
      -[:MEASURED]->(v:PropValue)
RETURN components[0].commonName AS compound,
       collect(DISTINCT v.quantity) AS properties,
       count(v) AS n_points
ORDER BY n_points DESC
```

---

## 3. (chosen) Isobaric slice at 1 bar — one query form, any series type

Rule 1 makes a point from an isobaric T-scan structurally identical to one from an
isothermal p-scan: both carry `T` and `p` `:AT` edges. So a single query returns
all viscosity at ~1 bar as a function of T, whatever the original series fixed.

```cypher
MATCH (dp:DataPoint)-[:AT]->(p:StateValue {quantity:'pressure'})
WHERE abs(p.value - 100.0) < 1.0                        // 1 bar ≈ 100 kPa
MATCH (dp)-[:AT]->(t:StateValue {quantity:'temperature'})
MATCH (dp)-[:MEASURED]->(v:PropValue {quantity:'viscosity'})
MATCH (dp)<-[:HAS_POINT]-(:Series)<-[:HAS_SERIES]-(:DataSet)-[:OF_SYSTEM]->(sys:System)
RETURN sys.name AS system, t.value AS T_K, v.value AS eta_Pa_s
ORDER BY system, T_K
```

`isFixed` on the `:AT` edge tells you whether p was a fixed series condition or a
scanned coordinate — the value is identical either way:

```cypher
MATCH (dp:DataPoint)-[at:AT]->(p:StateValue {quantity:'pressure'})
RETURN at.isFixed AS pressure_was_fixed, count(*) AS n
```

---

## 4. (chosen) Provenance: data reported as molarity

Molarity is density-dependent, so it is canonicalized to molality using the
same-state density and the component molar mass (`b = c / (ρ − c·M)`). The reported
quantity survives on `sourceQuantity`, and the conversion is logged as a
`:Derivation`, so "originally molarity" measurements remain findable and auditable.

```cypher
MATCH (dp:DataPoint)-[:MEASURED|AT]->(val)
WHERE val.sourceQuantity = 'molarity'
OPTIONAL MATCH (val)-[:DERIVED_BY]->(d:Derivation)-[:USED_VALUE]->(rho:StateValue|PropValue)
RETURN val.quantity      AS stored_as,          // 'molality'
       val.value         AS value_mol_per_kg,
       val.originalValue AS reported_value,
       val.originalUcum  AS reported_unit,       // e.g. 'mol/L'
       rho.value         AS density_used_kg_per_m3,
       d.operationName   AS derivation
LIMIT 50
```

General "what got relabeled on ingest" audit:

```cypher
MATCH (val) WHERE (val:StateValue OR val:PropValue) AND val.sourceQuantity <> val.quantity
RETURN val.sourceQuantity AS reported_as, val.quantity AS stored_as, count(*) AS n
ORDER BY n DESC
```

---

## 5. (chosen) Effective method behind a property (Rule 3)

The `Dimension → Series → DataSet` method precedence is resolved once into a direct
`EFFECTIVE_METHOD` edge, so attribution is a one-hop lookup — no precedence walk.

```cypher
MATCH (v:PropValue {quantity:'viscosity'})
OPTIONAL MATCH (v)-[:EFFECTIVE_METHOD]->(m:Method)
RETURN coalesce(m.name, '(unspecified)') AS method,
       coalesce(m.type, '—')             AS method_type,
       count(*)                          AS n_points
ORDER BY n_points DESC
```

---

## 6. (chosen) Reconstruct a feature vector in ML order (Rule 5)

LPG edges are unordered, so the input/output vector order is carried as an edge
`index` property. Reconstruct an ordered `(inputs → outputs)` row per point.

```cypher
MATCH (ss:StateSpace)-[hi:HAS_INPUT_DIM]->(din:Dimension)
WITH ss, din, hi.index AS idx ORDER BY idx
WITH ss, collect(din.quantity) AS input_order
MATCH (ss)<-[:USES_STATE_SPACE]-(:DataSet)-[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(dp:DataPoint)
MATCH (dp)-[:AT]->(sv:StateValue)
WITH input_order, dp,
     collect({q: sv.quantity, v: sv.value}) AS state
RETURN dp.datapointKey AS point,
       input_order,
       [q IN input_order | head([s IN state WHERE s.q = q | s.v])] AS ordered_inputs
LIMIT 20
```

---

## 7. Fluid identity — same mixture across papers

A ``FluidIdentity`` node is System + binned mole fractions + phase. Two
documents that measured glycerol/water at *x*\(water) ≈ 0.30, liquid, share
one node. That is the graph feature the schema leaves to consumers.

```cypher
MATCH (f:FluidIdentity)<-[:OF_FLUID]-(:DataPoint)
      <-[:HAS_POINT]-(:Series)<-[:HAS_SERIES]-(:DataSet)
      <-[:HAS_DATASET]-(doc:Document)
WITH f, collect(DISTINCT doc.documentId) AS documents,
     collect(DISTINCT doc.doi) AS dois
WHERE size(documents) > 1
RETURN f.fluidKey AS fluid,
       f.phase AS phase,
       f.compositionSignature AS composition,
       documents,
       dois
ORDER BY size(documents) DESC
```

Members of one fluid, with the property they measured:

```cypher
MATCH (f:FluidIdentity {fluidKey: $fluidKey})<-[:OF_FLUID]-(dp:DataPoint)
      -[:MEASURED]->(v:PropValue)
MATCH (dp)<-[:HAS_POINT]-(:Series)<-[:HAS_SERIES]-(:DataSet)
      <-[:HAS_DATASET]-(doc:Document)
RETURN doc.doi AS doi,
       v.quantity AS property,
       v.value AS value,
       v.ucum AS unit
```

The Python equivalent is ``GraphQuery.fluids(min_documents=2)``.

---

## 8. Review-status filter

Documents enter the store with ``reviewStatus`` on the ``:Document`` node.
The loader refuses ``unreviewed`` unless ``--include-unreviewed`` is passed.
Queries can still filter:

```cypher
MATCH (doc:Document)-[:HAS_DATASET]->(:DataSet)-[:HAS_SERIES]->(:Series)
      -[:HAS_POINT]->(dp:DataPoint)-[:MEASURED]->(v:PropValue)
WHERE doc.reviewStatus IN ['auto_validated', 'human_reviewed', 'published']
RETURN doc.reviewStatus AS status, v.quantity AS property, count(*) AS n
ORDER BY status, property
```

Unreviewed documents (only present if someone opted in):

```cypher
MATCH (doc:Document)
WHERE coalesce(doc.reviewStatus, 'unreviewed') = 'unreviewed'
RETURN doc.documentId AS documentId, doc.doi AS doi
```

---

> The queries are written against the schema above and Neo4j 5 syntax. Start the
> database with `./install.sh` and load documents (`fairfluids graph load …`,
> `fairfluids-neo4j load …`, or `load-thermoml …`) before running them.
