# FAIRFluids v3.3 — Validator architecture

*Architecture of the semantic validation layer. Pydantic enforces the
**structure** (L0: types, enums, required fields); on top of that, the
`validation/` package enforces the schema's "MUST" invariants (reference
integrity, composition sums, `appliesTo` rules, condition-XOR-varying,
`phaseGroup` coherence, GUM completeness).*

> **Status:** implemented. `validation/` covers L1–L7 with 40 rules
> (`STR001`, `REF00x`, `SS00x`, `CND00x`, `CMP00x`, `UNI/UNC00x`, `PHS00x`,
> `PRV/FIT/MTH00x`, `EXT00x`), tested in `tests/test_validation.py` plus the
> v3.3 scenario gate (`tests/test_v33_scenarios.py`) and validated over the
> NIST ThermoML archive (11,923 files). Open: the SHACL backend
> (§6, phase 4).

---

## 0. The boundary: Pydantic vs. validator

Since v3.2.1 the spec marks structurally required fields with md-models'
`__bold__` syntax. That gives two enforcement points, with a clear division of
labour:

| | Pydantic (`core/lib.py`) | Validator (`validation/`) |
|---|---|---|
| **When** | at construction | on the serialized dict, at any time |
| **For** | types, enums, required fields | semantic MUST invariants |
| **Applies to** | documents built through the model | **foreign JSON as well** |

The point: Pydantic never sees foreign JSON. That is exactly why **STR001** (L1)
mirrors the required-field requirement at dict level — and reads the set of
fields by introspection from the generated model
(`model_fields[...].is_required()`) instead of repeating it. The two therefore
cannot drift apart; `tests/test_schema_required.py` checks that they agree.

**What is enforced and what is not.** For a required scalar/enum, md-models
emits `default=...` (a true Pydantic requirement), but for a required **list** it
still emits `default_factory=list`. "At least one entry" is therefore *not* a
construction guarantee and remains a matter for the rules (SS00x for state-space
axes, CMP00x for compositions). The `__bold__` marker on list fields is purely
documentation of intent.

**Deliberately not required:** `UnitDefinition.ucumCode` (for units that cannot
be mapped, the ThermoML ingest keeps the raw label instead of discarding
information), `Composition.compositionID` (a Condition has at most one
Composition — the ID carries no information), and everything bibliographic and
document metadata, so that incrementally built documents (marimo authoring, PDF
extraction) stay serializable at all times.

---

## 1. Motivation & goals

- **Trust:** A document that is "valid" should also be semantically correct —
  not merely structurally well-formed.
- **Early & everywhere:** At the ingest output, at API boundaries, before a DB
  insert, in CI over the corpus.
- **Diagnostic:** Errors show **where** (JSON pointer/path) and **why**, not
  just "invalid".
- **Gradable without blocking:** Hard errors (ERROR) vs. hints (WARNING/INFO).
- **Foreign JSON too:** The validator works on the **serialized dict** (not only
  on the pydantic object), so that externally produced documents can be checked.

**Non-goals:** The validator does not repair (no auto-fix in the core; optionally
separate), and it is not a unit *conversion* (that is `viz.units`).

---

## 2. Layer model

Validation is organized in levels, from cheap/local to expensive/global. Higher
levels presuppose the lower ones (a reference error makes level ≥2 pointless).

| Level | Name | Checks | Cost |
|---|---|---|---|
| **L0** | Structure | types and enums (`STR000`, pydantic run over the dict); fields the schema does not have (`STR003`) | O(n) |
| **L1** | Structure & references | required fields (`STR001`) and required lists (`STR002`) also in foreign JSON; every `*ID` reference resolves; IDs unique per scope | O(n), index |
| **L2** | State-space consistency | condition-XOR-varying, `dimensionID` binding, `axisIndex`, `appliesTo` required/forbidden, `referenceState` | O(points) |
| **L3** | Composition semantics | sum≈1, entries>0, Compound∈System, one `CompositionType` | O(compositions) |
| **L4** | Units/dimension | UCUM parsable; value dimension matches the quantity; GUM completeness | O(values) |
| **L5** | Phase coupling | `phaseGroup` coordinates identical & phase-distinct; `phaseOf`/`observedPhaseOf` rules | O(points) |
| **L6** | Provenance/analysis | non-primary ⇒ `Derivation`; `covariance` shape; resolve sources | O(models) |
| **L7** | Cross-doc/ontology | InChIKey↔formula/CID consistent; QUDT/DOI resolvable (external, opt-in) | network |

---

## 3. Rule catalogue (selection, with rule IDs from the rulebook)

Each rule is a pure function `document_dict → list[Issue]`.

**L0 — Shape**
- `STR000` The document has the schema's types and enum values: the generated
  model is run over the dict, and each Pydantic error is reported at its JSON
  Pointer. A model instance passed to `validate()` was checked on construction
  and is skipped.
- `STR003` (WARNING) a key the schema does not define. Every reader ignores it,
  so a top-level `"datasets"` would otherwise hide all data silently.

**L1 — Structure & reference integrity**
- `STR001` Every object carries the required fields demanded by the schema
  (R1.1). The set of fields is read from the generated model, not repeated here
  — see §0. Objects are found by `core.walk` (the model's own containment), so
  a Condition under `FittedModel.appliesTo` is checked like a Series' one.
- `STR002` A list the spec marks required is not empty. md-models drops
  "required" on lists, so the table lives in `rules/structure.py` and a test
  re-reads it from the spec. `StateSpace.inputParameter` is not enforced yet:
  zero-dimensional state spaces (melting point of a pure compound) are an open
  v3.4 decision.
- `REF001` All `*ID` unique per scope (R1.1). Since v3.3, `datapointID` is
  unique **document-wide** (it is referenced document-wide).
- `REF002` `DataSet.systemID/stateSpaceID/methodID` resolve (R1.2).
- `REF003` `Condition.dimensionID`, `DimensionValue.dimensionID` resolve to a
  Dimension of the referenced StateSpace (R3.2).
- `REF004` `appliesTo`, `CompositionEntry.compoundID`, `Component.compoundID`,
  `MolarBasisConstituent.compoundID` resolve to a document-global Compound
  (R1.2, R2.5).
- `REF005` `Derivation.source*` / `FittedModel.source*` resolve (R7.2).
  The fields are `Identifier[]`; each list entry is checked individually and the
  JSON pointer points to the faulty index.
- `REF006` (v3.3) Every `derivationID` reference — Dimension (derived column),
  DataPoint, DimensionValue — resolves to a document Derivation;
  `Derivation.sourceDimension` exists in the StateSpace of every referencing
  dataset (D8).
- `REF007` (v3.4) `Series.sampleID` resolves to a document Sample, every
  `Preparation.sourceLot` entry to a `ChemicalLot` (lots live under their
  Compound but are document-unique; REF001 checks them in scope `lot`), and a
  preparation names at most one lot per compound.
- `REF008` (v3.4, MIDES) `Sample.derivedFrom` resolves and the chain never
  returns to a sample; every `Weighing.lotID` is one of its preparation's
  `sourceLot`, at most once; `waterContentMethodID` (Preparation,
  SampleStorage) resolves to a Method.

**L2 — State space**
- `SS001` No quantity both fixed (`condition`) and varying (`inputValue`) in one
  Series (R3.1).
- `SS002` `appliesTo` set iff the quantity is component-specific (R3.3) — the
  three-valued classification (required/optional/forbidden) lives as a single
  source of truth in `core/quantity_rules.py` (`applies_to_rule`), shared with
  the ingest. Since v3.3 it is **side-independent**: the obligation attaches to
  the quantity, not to input/output (D4).
- `SS003` `axisIndex` unique & contiguous per group (R3.4).
- `SS004` `referenceState` present for excess/relative/apparent quantities (R3.6).
- `SS005` Every `DimensionValue` references a Dimension of the *right* role
  (input vs. output).
- `SS006` (v3.3) The QuantityKind grouping is **advisory** (D4): a state
  quantity as output (tie-line x/y, measured a_w) or a property as input → INFO,
  never ERROR. A measurement parameter as output → WARNING (physically
  meaningless).
- `SS007` (v3.3) Measurement parameters (wavelength/frequency/shear_rate) as a
  Condition only **axis-bound** (`dimensionID` set); a free metadata condition →
  ERROR — fixed instrument settings belong in `Method.parameter` (D6).
- `SS008` (v3.3) `molarBasis` only on mole-based quantities (WARNING, allowlist
  `may_carry_molar_basis`); constituent coefficients > 0 (ERROR) (D9).
- `CND001` (v3.3) A Condition has **exactly one** of three forms: scalar
  (`quantity`+`value`+`unit`), composition, constraint (`quantity`+
  `constraint`, no numeric value — e.g. p = p_sat) (D11).
- `CND002` (v3.3) `Condition.phase` forbidden when `dimensionID` is set (the
  axis carries the phase) and on the composition form (`Composition.phase` is
  the carrier there) (D11).

**L3 — Composition**
- `CMP001` Σ entries = 1 (R2.3), **closure-aware** and **precision-aware**:
  applies to the object *and* the scalar form (the latter per DataPoint). Σ>1 →
  ERROR; `closure`-marked incomplete ∧ Σ<1 → INFO (intentional); complete ∧ Σ≠1
  → ERROR; scalar Σ<1 (no marker) → WARNING. The tolerance is **not** fixed, but
  the rounding budget of the reported precision (`core/precision.py`
  `rounding_budget` = Σᵢ 0.5·10⁻ᵈⁱ, floored at `Config.composition_tol`) —
  0.3334+0.6667=1.0001 is fine, real blow-ups remain ERROR.
- `CMP002` all entries > 0 (R2.2); no zero compound written explicitly (R2.1).
- `CMP003` exactly one valid `CompositionType` per Composition (R2.4).
- `CMP004` `compoundID` ∈ system components (R2.5).
- `CMP005` **one system = one mixture** (R2.5, the opposite direction of CMP004)
  → WARNING. A system whose Series sets are **incomparable** (none is a subset of
  another) describes several mixtures: three DES under one system over all four
  compounds claim, in the only field that says *what* was measured, a quaternary
  mixture that nobody prepared. What is not checked is "every component
  occurs" — with three DES every one does occur, just never together.
  **Criterion (tightened 2026-11-17):** a warning is raised only if **no
  measured** mixture contains all the others. A ternary study together with its
  binary margins ({LiCl,water}, {ZnCl2,water}, {LiCl,ZnCl2,water}) has pairwise
  *incomparable* sets, but the ternary contains both margins — one mixture over
  its simplex, legitimate (absence encodes zero, design principle 5). The three
  DES have no such maximum, because the mixture over all four compounds was never
  prepared. The earlier criterion (pairwise comparability) warned, in a sweep over
  6,305 ThermoML files, on 245 legitimate margin studies for every 2 real
  defects — that is how a rule trains its users to click it away. The remedy is
  one system each, referenced via `DataSet.systemID` — the table ingest does this
  automatically and derives the `systemID` from membership.
- `CMP006` (v3.3) `CompositionEntry.dimensionID` resolves to an **input**
  Dimension of the dataset StateSpace with a matching quantity (= composition
  type) and matching `appliesTo` (= entry compound) — otherwise the ID join is
  corrupted (D1).
- `CMP007` (v3.3) Signature coverage (D1), aggregated per dataset: axis
  declared but entry unbound → ERROR (the join silently loses the coordinate);
  no axis declared at all → **one** ERROR per dataset listing the missing axes.
  Since the corpus re-ingest (phase 5), both findings are ERROR: in v3.3 a fixed
  composition coordinate *is* an input dimension, so a document without it is not
  an incomplete 3.3 document but a 3.2 document. To read a legacy document before
  migration, it can be downgraded per call:
  `Config(severity_overrides={"CMP007": Severity.WARNING})`. (The
  3.2 → 3.3 migration script was retired with v3.4; legacy documents are
  re-ingested.)
- `CMP008` a stored `Composition` is a **mole fraction** (R2.7). A mass or
  volume fraction is the source of a composition, kept per entry in
  `sourceBasis`/`sourceValue`, never the stored type. An invalid type is left
  to `CMP003`.
- `CMP009` `Preparation.nominalComposition` is not `water_included`: it states
  what was mixed, the series state what was measured. Its compounds are checked
  by `CMP004` against the systems of the sample's series.

**L4 — Units & uncertainty**
- `UNI001` `ucumCode` UCUM-parsable (no parentheses) (R5.1).
- `UNI002` The unit's dimension matches the quantity (e.g. `temperature` ⇒
  temperature dimension) — via QUDT/dimension vector.
- `UNC001` Coverage must pin down the interval (R6.2): for
  `EXPANDED_UNCERTAINTY`, **either** `coverageFactor` **or**
  `coverageProbability` (both forms are GUM-compliant reports); if *both* are
  missing, the report is incomplete, not contradictory → **WARNING**
  (tightened/relaxed 2026-11-17). Reason: ThermoML supplies an expanded
  uncertainty without any coverage statement in 405 of 1.3 M values, and every
  alternative loses more — relabelling as a standard uncertainty (wrong by a
  factor k), inventing k = 2, or discarding the value. Coverage intervals without
  `coverageProbability` remain ERROR.
- `UNC002` Magnitudes ≥ 0; **exactly one** magnitude form per Uncertainty:
  `value` XOR `relativeValue` XOR `lowerValue`+`upperValue` (R6.1, R6.3;
  `relativeValue` since v3.3, D7).
- `UNC003` (v3.3) `UncertaintyComponent`: exactly one of `value` |
  `relativeValue`, magnitude ≥ 0 (D7).
- `UNC004` (v3.3, INFO) Budget consistency: combined per-value uncertainty ≥
  quadrature sum of the declared axis components (10 % variance slack) (D7).

**L5 — Phases**
- `PHS001` all DataPoints of one `phaseGroup` with identical input/condition
  coordinates (R4.3).
- `PHS002` `phaseOf`/`observedPhaseOf` only with the corresponding
  `phase`/`observedPhase` (R4.4).
- `PHS003` (v3.3) No encoding mix (D3): a phaseGroup member carries values of
  **exactly one** phase — coexistence either as ONE DataPoint with
  phase-tagged dimensions (preferred) or as a phaseGroup of single-phase
  points, never both at once.

**L6 — Provenance/analysis**
- `PRV001` Every document `Derivation` names at least one source (R7.1; at
  document level since v3.3, including `sourceDimension`). The presence of
  `operationType` belongs to STR001 (required field), not to this rule.
- `MTH001` (v3.3, WARNING) No `Method.parameter` key duplicates a quantity that
  a dataset using the Method declares as a dimension — one encoding per fact
  (D6).
- `FIT001` `covariance` is **flat** row-major over the leading k parameters, so
  `len == k²` with k ≤ n (R7.4). Flat because md-models silently reduces
  `float[][]` to `float[]` — a matrix cannot be expressed in the schema.
- `FIT002` `FittedModel.appliesTo` conditions valid (as L2/L3 for the fit).
- `SMP001` (v3.4) Purification-step values are percentages: `purity` in
  (0, 100], water and halide contents in [0, 100].
- `SMP002` (v3.4, MIDES) `Sample.preparedAt` is an ISO 8601 date or date-time,
  `reuseCycle` is not negative, `recoveredFraction` is in (0, 1], and a
  weighed mass and its balance resolution are positive.

**L7 — Cross-doc/ontology (opt-in, external)**
- `EXT001` InChIKey consistent with `molecularFormula`/`pubChemID` (lookup).
- `EXT002` `QuantityKind`/`ucumCode` resolvable in QUDT (uses `semantics/verify_qudt`).
- `EXT003` DOI resolvable.

---

## 4. Data model of the validator

```python
class Severity(Enum): ERROR; WARNING; INFO

@dataclass(frozen=True)
class Issue:
    code: str            # "CMP001"
    severity: Severity
    path: str            # JSON pointer: "/dataset/0/series/2/datapoint/5"
    message: str
    context: dict        # values involved (expected/found), IDs …

@dataclass
class Report:
    issues: list[Issue]
    def errors(self) -> list[Issue]: ...
    def ok(self) -> bool: ...        # no ERROR
    def to_json(self) -> list[dict]: ...
    def group_by_code(self) -> dict[str, list[Issue]]: ...
```

- **Path = JSON pointer** (RFC 6901), so that UIs/CI can jump straight to the
  location.
- `context` carries machine-readable details (e.g. `{"sum": 1.0043, "tol": 1e-6}`).

---

## 5. Execution architecture

```python
validate(document, *, level=None, config=None) -> Report   # validation/__init__.py
    cfg  = config or Config()                 # level= works on a copy, never the caller's
    doc  = as_dict(document)                  # model | dict | path
    idx  = Indexes(doc)                       # once: scope-aware ID registry,
                                              # StateSpace→Dim and System→Compound index
                                              # (a crash here → one INT001 ERROR)
    report = Report(); broken_scopes = set()  # "/dataset/<i>", or "" = whole document
    for r in enabled_rules(cfg):              # sorted by (level, code)
        if r.level >= 7 and not cfg.allow_external: continue   # L7 opt-in
        if cfg.short_circuit and r.level >= 2 and "" in broken_scopes: continue
        issues = r(doc, idx, cfg)             # a crash → INT001 ERROR (raise_rule_errors re-raises)
        if r.level >= 2: drop issues whose dataset scope is in broken_scopes
        report.extend(issues)
        if r.level == 1 and r.code != "STR001":
            broken_scopes |= {scope of every ERROR}
    return report
```

- **Rule registry** (`validation/registry.py`): every rule registers itself with
  `@rule(code, *, level, severity)`; it can be switched off/on via `Config`
  (`disabled`), and severity can be overridden per code (`severity_overrides`,
  e.g. `CMP001` as WARNING in exploratory pipelines). The decorator returns the
  function unchanged → directly testable.
- **One shared index** (`validation/index.py`) builds the scope-aware ID
  registry (R1.1 scopes), StateSpace→dimensions and System→compounds **once** →
  O(n) instead of O(n·rules). It follows `analysis.resolve` as a blueprint but is
  independent (no pandas/`analysis` import).
- **L7 is opt-in** (`Config.allow_external=False`): external/ontological rules
  (`EXT00x`) run only on request — the default `validate()` stays offline.
- **Short circuit** (`Config.short_circuit`, on by default): an L1 ERROR
  silences the higher levels **in its own DataSet** — a dangling reference in
  one dataset no longer hides a real error in another. A break outside any
  DataSet (a define-once entity) still silences them document-wide. `STR001`
  (missing required field) never short-circuits: that is the normal state of a
  document still being authored. Rules additionally stay defensive against
  dangling refs.
- **A rule never crashes `validate()`**: an exception inside a rule (or the
  index) on a document whose shape does not match the schema becomes one
  `INT001` ERROR naming the rule, and the other rules still run.
  `Config(raise_rule_errors=True)` re-raises instead, for tests.
- **Pure & side-effect free:** rules only read and return `Issue`s.

---

## 6. Two complementary backends

The schema is generated from `specifications/model3.3.md` — md-models can emit
**several** validation forms. A **two-backend approach** is recommended:

1. **Python rule engine (this document).** For imperative/semantic rules
   (composition sums, phaseGroup coherence, covariance shape). Runs on the dict,
   integrated into ingest/CI/DB.
2. **SHACL (RDF/JSON-LD).** md-models already emits SHACL
   (`md-models convert -t shacl`). For the JSON-LD/RDF world: cardinalities,
   datatypes, `sh:pattern` (ID pattern), reference targets. Runs in the triple
   store (pyshacl) and is the natural choice for the DB/federation layer (§DB in
   the comparison document).

Division of labour: **SHACL** covers L0/L1 and simple value constraints
declaratively; the **Python engine** covers L2–L6 (computing/aggregating
invariants) that SHACL expresses only awkwardly. L7 is external (lookups).

---

## 7. Integration points

- **Ingest:** `from_thermoml(...)` optionally with `validate=True` → `Report`;
  adapter tests check `report.ok()`.
- **CI:** run over the corpus, aggregated `group_by_code` statistics as
  regression protection (e.g. "no new ERROR codes").
- **DB insert:** `report.ok()` as a gate; `WARNING`s are logged.
- **API:** validate incoming documents before persistence.
- **Authoring tooling:** `Report.to_json()` → editor diagnostics (path = jump
  target).
- **Reporting profiles:** `validation/mides.py` checks a valid document for
  the MIDES minimum information (`fairfluids validate --profile mides`),
  outside the rule layers because it asks what a document *reports*, not
  whether it is consistent. See [MIDES profile](mides-profile.md).

---

## 8. Severity policy

- **ERROR:** violation of a schema "MUST" (broken reference, Σ≠1, appliesTo
  missing). Blocks persistence/publication.
- **WARNING:** "SHOULD"/advisory (missing recommended fields such as InChIKey;
  value outside `domain`; missing uncertainty; unmapped QUDT term).
- **INFO:** hints/statistics (e.g. "composition completed").

Severity is **configurable** — the same rule can be ERROR in a strict
publication profile and WARNING in an exploratory profile.

---

## 9. Testing & quality strategy

- **Positive/negative fixtures** per rule code (a minimal valid and a
  deliberately violated document).
- **Property-based** (Hypothesis): generate random documents, check invariants.
- **Corpus regression:** the 146 ThermoML examples as "must be ERROR-free"
  (after ingest); new ERRORs break CI.
- **Python↔SHACL consistency:** where both check the same rule, they must not
  contradict each other (shared fixtures).

---

## 10. Roadmap (phases)

1. ✅ **Phase 1 — L1 + L3 (references + composition).** `REF00x`, `CMP00x`.
2. ✅ **Phase 2 — L2 + L5 (state space + phases).** `SS00x`, `PHS00x`.
3. ✅ **Phase 3 — L4 + L6 (units/GUM + provenance/fit).** `UNI/UNC00x`,
   `PRV/FIT00x`. (`UNI002` currently checks QUDT-crosswalk resolvability; the
   full unit-dimension-vs-quantity check via QUDT dimension vectors is still
   open.)
4. ⬜ **Phase 4 — SHACL backend** from md-models + pyshacl for the RDF/DB layer.
5. ✅ **Phase 5 — L7 external lookups** (`EXT00x`), opt-in (`allow_external`).
   `EXT001`/`EXT002` work offline (InChI formula layer, QUDT crosswalk),
   `EXT003` checks the DOI form; live resolution (doi.org/PubChem) is a further
   opt-in extension.

The validator was driven over the **NIST ThermoML archive** (11,923 files, 2.6 M
DataPoints); the real ingest bugs found there (ratio normalization, basis
ambiguity, untagged solubility outputs) are fixed (see
`docs/rules-and-best-practices.md` §9).

---

## 11. Sketch of the module structure

```
validation/
├── __init__.py         validate(document, *, level, config) -> Report
├── model.py            Issue, Severity, Report, Config, json_pointer
├── registry.py         @rule decorator, RULES, enabled_rules(cfg)
├── index.py            Indexes(doc): scope-aware ID registry, StateSpace/System index
└── rules/
    ├── referential.py  REF00x   (L1)
    ├── statespace.py   SS00x    (L2)
    ├── composition.py  CMP00x   (L3)
    ├── units.py        UNI/UNC  (L4)
    ├── phases.py       PHS00x   (L5)
    ├── provenance.py   PRV/FIT  (L6)
    └── external.py     EXT00x   (L7, opt-in)

core/quantity_rules.py  appliesTo classification + referenceState (shared with ingest)
core/precision.py       rounding_budget/decimals (shared with ingest)
                        [shacl/ — md-models SHACL + pyshacl runner, phase 4, open]
```

The validator is thus **additive** (like the rest of the stack): it reads the
existing model on the serialized dict and attaches nothing to it. The semantic
classifications (`quantity_rules`, `precision`) live in `core/` so that validator
*and* ingest share **one** truth and do not drift apart.
