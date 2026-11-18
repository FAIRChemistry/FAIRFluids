# FAIRFluids v3.3 — Rules, Limits & Best Practices

*Rulebook for authors of documents, ingest adapters and extensions. The
"MUST/SHOULD/MAY" language follows RFC 2119. Some of what is stated here is
enforced structurally by the schema (L0/pydantic), some is checked by the
semantic validator — the rule IDs below are mapped to its codes
(`REF/SS/CMP/UNI/UNC/PHS/PRV/FIT/EXT`, see *`validator-architecture.md`*). The
`validation/` package is implemented; use `from fairfluids.validation import validate`.*

---

## 0. Guiding principles (the "spirit" of the model)

1. **Equilibrium only.** Every DataPoint is a settled state. No time axis, no
  relaxation. Time-resolved data → `externalReference`.
2. **State as a function evaluation.** `f: R^n → R^m`. The `StateSpace` declares
  the signature; consumers need no heuristics.
3. **One sample lineage, one** `Series`**.** One preparation + one storage
  history. A fresh sample = a new Series.
4. **Identity is explicit and total.** Every referenceable object has a typed
  ID; every reference resolves to exactly one target.
5. **No ambiguity by construction.** Where two encodings could express the same
  fact, the schema permits exactly one. **Absence encodes zero.**
6. **Minimal core, links for the rest.**

Every extension MUST uphold these principles. If an extension violates one of
them, it probably belongs in a *linked* model, not in the core.

---



## 1. Identity & references

- **R1.1** Every `*ID` MUST be unique within its declared scope
(Compound/System/StateSpace/Method/DataSet: document-wide; Dimension: per
StateSpace; Condition/DataPoint: per Series; CompositionEntry: per Composition).
- **R1.2** Every reference (`systemID`, `stateSpaceID`, `methodID`, `compoundID`,
`dimensionID`, `appliesTo`, `sourceSeries`, `sourceDatapoint`,
`sourceFittedModel`) MUST resolve.
- **R1.3** IDs SHOULD (optionally) be stable and human-readable (`water`, `T`,
`rho`), not UUIDs — pattern `^[a-z][a-z0-9_-]*$`.
- **R1.4** `standardInChIKey` is the **identity anchor** of a Compound. Two
Compounds with the same InChIKey are the same substance. It SHOULD always be set.
The PubChem ID or the SMILES code are acceptable alternatives, but they apply
hierarchically (InChIKey first).
- **R1.5** When several documents are merged, `documentID` namespaces the local IDs.



## 2. Composition

- **R2.1** **Absence = zero.** A Compound that is not listed in the Composition
has fraction 0 and is NOT written explicitly.
- **R2.2** Every `CompositionEntry.value` MUST be `> 0`.
- **R2.3** The sum of all entries MUST be `= 1`. The validator (`CMP001`) checks
this **precision-aware**: the tolerance is the rounding budget of the reported
precision (Σᵢ 0.5·10⁻ᵈⁱ, floored at `Config.composition_tol`, default `1e-6`),
not a fixed value. Σ>1 is a hard ERROR.
- **R2.4** A `Composition` uses **exactly one** `CompositionType`
(mole/mass/volume) for all entries.
- **R2.5** Every `compoundID` of a Composition MUST be a component of the
Series' system and is unique within the Composition.
- **R2.6** The scalar form (`quantity=MOLE_FRACTION` + `appliesTo`) and the
`Composition` object are alternatives — never both for the same quantity.
- **R2.7** **`mole_fraction` is the canonical composition form.** All components
are converted to mole fraction where possible; the original basis lives only as
provenance (`CompositionEntry.sourceBasis`/`sourceValue`/`sourceUnit`), not as a
separate fraction condition. Non-fraction measures (molality, concentration)
stay scalar with `appliesTo`. A `Composition` stored as `mass_fraction` or
`volume_fraction` is an ERROR (`CMP008`); every writer converts — the table
ingest with the compounds' molar masses, refusing volume fractions, which
would need densities.
- **R2.8** **`closure` marker.** A `Composition` with Σ<1 carries a
`CompositionClosure` (`under_determined` / `needs_density` / `multi_solvent_molality`)
that marks the incompleteness as *intentional* — `CMP001` then reports it as
INFO instead of ERROR. Absent ⇒ `complete` (Σ=1) is assumed.
- **R2.9** **Unresolvable ⇒ do not record.** If a composition cannot be resolved
to mole fractions (mixed basis without a common reference, missing density,
ambiguous Σ>1), the Series is **dropped** rather than stored in a foreign basis
or as an impossible composition. The ingest logs this per document (low-verbose
summary).


## 3. State space & dimensions

- **R3.1** A quantity that is **fixed** in `Series.condition` MUST NOT also appear
as a varying `inputValue` in the same Series (fixed XOR varying).
- **R3.2** A `Condition` that corresponds to a declared input dimension MUST
reference its `dimensionID` (no quantity matching by heuristic).
- **R3.3** `appliesTo` is **mandatory** for component-specific quantities
(mole/mass/volume_fraction, molality, molar/mass_concentration, partial_pressure)
and **forbidden** for global quantities (temperature, pressure, water_activity, …).
- **R3.4** `axisIndex` (when set) MUST be unique and contiguous per group (input
and output separately); otherwise consumers order by `dimensionID`.
- **R3.5** A StateSpace SHOULD have ≥ 1 input and ≥ 1 output dimension.
- **R3.6** `referenceState` is mandatory for quantities whose value is undefined
without it (excess, relative and apparent quantities).
- **R3.7** `Dimension.methodID` overrides `DataSet.methodID` per axis only; a
genuinely different instrument = its own `DataSet`.



## 4. Series, phases & DataPoints

- **R4.1** A `Series` = one continuous physical sample. A fresh preparation ⇒ a
new Series. `replicateGroup` links independent realizations of the same nominal
conditions.
- **R4.2** Single phase: set `Series.phase`. Coexisting phases (VLE/LLE/SLE):
leave `Series.phase` empty and use `DataPoint.phaseGroup`.
- **R4.3** All DataPoints of one `phaseGroup` MUST have identical input/condition
coordinates and differ only in the phase (via output dimensions).
- **R4.4** `observedPhaseOf` only together with `observedPhase`; `Dimension.phaseOf`
only together with `Dimension.phase`.
- **R4.5** An empty `outputValue` list + a failure phase (e.g. `CRYSTALLIZED`)
encodes an attempted-but-impossible measurement — this is allowed and informative.
- **R4.6** `limitType` (`upper/lower_bound`) encodes censored values; such values
MUST NOT be consumed as exact observations.



## 5. Units & values

- **R5.1** Units are given as **UCUM** (`ucumCode`); dimensionless = `"1"`. UCUM
allows **no parentheses** (`J/(mol.K)` is invalid → `J.mol-1.K-1`).
- **R5.2** The numeric value is in the unit of the referenced Dimension.
- **R5.3** `reportedDigits` preserves the reported precision (round trip); it is
metadata, not a rounding instruction.



## 6. Uncertainty (GUM)

- **R6.1** `Uncertainty.value` is in the same unit as the quantity, `≥ 0`.
- **R6.2** `coverageFactor` is mandatory for `EXPANDED_UNCERTAINTY`;
`coverageProbability` for confidence/credible intervals.
- **R6.3** Asymmetric: `lowerValue`/`upperValue` instead of `value`.
- **R6.4** `evaluationType` distinguishes GUM Type A (statistical) from Type B
(a priori).



## 7. Provenance & derived values

- **R7.1** Non-primary DataPoints (fit/inference/prediction/aggregation) MUST
carry a `Derivation`; primary measurements MUST NOT.
- **R7.2** `Derivation` sources (`sourceDatapoint/Series/FittedModel`) MUST
resolve.
- **R7.3** Only correlations **of the document's own data** are embedded as a
`FittedModel`; foreign model parameters are linked.
- **R7.4** `FittedModel.covariance` (rows/columns in parameter order) is
REQUIRED in order to propagate correlated parameters (e.g. VFT B–T0) correctly.
- **R7.5** `Curation` describes how the *record* came to exist (not the physics):
`extractionMethod`, `tool`, `reviewStatus`, optionally `confidence`.



## 8. Extension rules (for developers)

- **R8.1** `src/fairfluids/core/lib.py` is **generated** — never edit it by hand.
Changes go into `specifications/model3.3.md`, then `md-models convert … -o src/fairfluids/core/lib.py`.
- **R8.2** New `QuantityKind`/`MethodType` values are added in the Markdown enum.
For component-specific quantities, document the `appliesTo` rule.
- **R8.3** Ontology terms are bound as `Term:` annotations in the Markdown
(prefixes in the front matter) → md-models bakes them into the `@context`. The
value level (enum value → IRI) lives in `semantics/qudt.py`.
- **R8.4** New quantities SHOULD get a QUDT counterpart (`semantics/qudt.py`
  - `verify_qudt`), otherwise they stay transparently "unmapped".
- **R8.5** Extensions that introduce a time axis, foreign models or
non-equilibrium belong in a **linked** model, not in the core (§0).



## 9. Best practices for ingest adapters (producers)

- **P9.1** Map quantities via `QuantityKind`, emit units as valid UCUM (see
`ingest/thermoml/vocab.py` as the reference).
- **P9.2** **Split Series per composition** (one sample lineage) — fixed
composition as `condition`, only genuine state axes (T, P) vary.
- **P9.3** Resolve composition to mole fraction (mass fraction/molality/concentration
→ mole_fraction via molar masses or `<Solvent>` membership) and carry the
original along as provenance (R2.7). Complete conservatively (only *one* missing
component as `1 − Σ`); never invent data. If Σ<1 remains → `closure` marker
(R2.8); if unresolvable → drop the Series (R2.9). ThermoML reference:
`ingest/thermoml/builder.py` + `analysis/composition.py` (`to_mole_fractions`).
- **P9.4** **Skip unmapped quantities with a warning**, do not map them wrongly;
optionally keep them as `KeyValue`/`tag` instead of discarding them.
- **P9.5** Preserve `reportedDigits` and uncertainties from the source.
- **P9.6** Stamp provenance (`Curation.extractionMethod`, `tool`, `sourceHash`).
- **P9.7** **Validate semantically** after ingest: `validate(doc)` must return
`report.ok()` (no ERROR). Run it over the corpus as a CI regression (the NIST
archive can be ingested ERROR-free this way).



## 10. Anti-patterns (do not do this)

- ✗ Hard-wiring composition via column names (`mole_fraction_water`) — use
`appliesTo` + identity (InChIKey/compoundID).
- ✗ Writing zero-fraction components explicitly (violates R2.1).
- ✗ The same quantity as both a condition **and** a varying input in one Series.
- ✗ UCUM with parentheses.
- ✗ Hand-patching `src/fairfluids/core/lib.py`.
- ✗ Embedding foreign model parameters/phase-diagram topology in the core.
- ✗ Presenting derived points without a `Derivation` as "primary".



## 11. Versioning

- **V11.1** `FAIRFluidsDocument.version` carries the schema version (`"3.3"`).
- **V11.2** Breaking changes to the schema raise the minor/major version; the
ingest `SCHEMA_VERSION` and the documentation follow.
- **V11.3** Backward compatibility is provided by converters (old→new), not by
silently reinterpreting fields.

---



### Quick checklist (authors)

- [ ] All IDs unique & all references resolvable
- [ ] Composition: mole_fraction, sum 1 (or `closure` marker), all > 0
- [ ] Fixed (`condition`) vs. varying (`inputValue`) cleanly separated
- [ ] UCUM valid (no parentheses), dimensionless = `"1"`
- [ ] Uncertainties GUM-compliant (coverageFactor/probability where needed)
- [ ] Derived points carry a `Derivation`
- [ ] Provenance (`Curation`) set
- [ ] `validate(doc).ok()` — semantically validated (L1–L7)
