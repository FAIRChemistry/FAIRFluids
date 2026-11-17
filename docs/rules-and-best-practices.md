# FAIRFluids v3.2 — Regeln, Grenzen & Best Practices

*Regelwerk für Autoren von Dokumenten, Ingest-Adaptern und Erweiterungen. Die
„MUST/SHOULD/MAY"-Sprache folgt RFC 2119. Was hier steht, ist teils vom Schema
strukturell (L0/pydantic) erzwungen, teils vom semantischen Validator geprüft —
die Regel-IDs unten sind auf dessen Codes gemappt (`REF/SS/CMP/UNI/UNC/PHS/PRV/FIT/EXT`,
siehe *`validator-architecture.md`*). Das `validation/`-Paket ist implementiert;
nutze `from fairfluids.validation import validate`.*

---

## 0. Leitprinzipien (der „Geist" des Modells)

1. **Gleichgewicht-only.** Jeder DataPoint ist ein eingeschwungener Zustand.
  Keine Zeitachse, keine Relaxation. Zeitaufgelöstes → `externalReference`.
2. **Zustand als Funktionsauswertung.** `f: R^n → R^m`. Die `StateSpace`
  deklariert die Signatur; Konsumenten brauchen keine Heuristik.
3. **Eine sample lineage, eine** `Series`**.** Eine Präparation + eine Lagerhistorie.
  Frische Probe = neue Series.
4. **Identität ist explizit und total.** Jedes referenzierbare Objekt hat eine
  typisierte ID; jede Referenz löst zu genau einem Ziel auf.
5. **Keine Ambiguität by construction.** Wo zwei Kodierungen dasselbe ausdrücken
  könnten, erlaubt das Schema genau eine. **Abwesenheit kodiert Null.**. 
6. **Minimaler Kern, Links für den Rest.**

Jede Erweiterung MUSS diese Prinzipien wahren. Wenn eine Erweiterung eines
verletzt, gehört sie wahrscheinlich in ein *verlinktes* Modell, nicht in den Kern.

---



## 1. Identität & Referenzen

- **R1.1** Jede `*ID` MUSS eindeutig sein innerhalb ihres deklarierten Scopes
(Compound/System/StateSpace/Method/DataSet: dokumentweit; Dimension: je
StateSpace; Condition/DataPoint: je Series; CompositionEntry: je Composition).
- **R1.2** Jede Referenz (`systemID`, `stateSpaceID`, `methodID`, `compoundID`,
`dimensionID`, `appliesTo`, `sourceSeries`, `sourceDatapoint`,
`sourceFittedModel`) MUSS auflösen.
- **R1.3** IDs SOLLTEN (optional) stabil und menschenlesbar sein (`water`, `T`, `rho`), nicht
UUIDs — Muster `^[a-z][a-z0-9_-]*$`.
- **R1.4** `standardInChIKey` ist der **Identitätsanker** eines Compounds. Zwei
Compounds mit gleichem InChIKey sind derselbe Stoff. SOLLTE immer gesetzt sein.
Als alternative gelten auch die PubchemID oder der SmilesCode. Jedoch sollte es hierarchisch gelten. 
- **R1.5** Beim Merge mehrerer Dokumente namespaced `documentID` die lokalen IDs.



## 2. Komposition

- **R2.1** **Abwesenheit = Null.** Ein Compound, der nicht in der Composition
gelistet ist, hat Bruch 0 und wird NICHT explizit geschrieben.
- **R2.2** Jeder `CompositionEntry.value` MUSS `> 0` sein.
- **R2.3** Die Summe aller Entries MUSS `= 1` sein. Der Validator (`CMP001`) prüft
das **präzisionsbewusst**: die Toleranz ist das Rundungsbudget der berichteten
Präzision (Σᵢ 0.5·10⁻ᵈⁱ, gefloort auf `Config.composition_tol`, default `1e-6`),
nicht ein fixer Wert. Σ>1 ist ein harter ERROR.
- **R2.4** Eine `Composition` nutzt **genau einen** `CompositionType`
(mole/mass/volume) für alle Entries.
- **R2.5** Jeder `compoundID` einer Composition MUSS Komponente des Systems der
Series sein und ist innerhalb der Composition eindeutig.
- **R2.6** Skalar-Form (`quantity=MOLE_FRACTION` + `appliesTo`) und
`Composition`-Objekt sind Alternativen — nicht beides für dieselbe Größe.
- **R2.7** **`mole_fraction` ist die kanonische Kompositionsform.** Alle Komponenten
werden, wenn möglich, auf Molenbruch umgerechnet; die Original-Basis lebt nur als
Provenance (`CompositionEntry.sourceBasis`/`sourceValue`/`sourceUnit`), nicht als
eigene Bruch-Condition. Nicht-Bruch-Maße (molality, concentration) bleiben skalar
mit `appliesTo`.
- **R2.8** **`closure`-Marker.** Eine `Composition` mit Σ<1 trägt einen
`CompositionClosure` (`under_determined` / `needs_density` / `multi_solvent_molality`),
der die Unvollständigkeit als *gewollt* kennzeichnet — `CMP001` meldet sie dann als
INFO statt ERROR. Abwesend ⇒ `complete` (Σ=1) angenommen.
- **R2.9** **Unauflösbar ⇒ nicht aufnehmen.** Lässt sich eine Komposition nicht zu
Molenbrüchen auflösen (mixed basis ohne gemeinsamen Bezug, fehlende Dichte,
Σ>1-mehrdeutig), wird die Series **gedroppt** statt in fremder Basis oder als
unmögliche Komposition gespeichert. Der Ingest protokolliert das je Dokument
(low-verbose Summary).


## 3. State-Space & Dimensionen

- **R3.1** Eine Größe, die in `Series.condition` **fix** ist, DARF NICHT zugleich
als variierender `inputValue` in derselben Series auftreten (fix XOR variiert).
- **R3.2** Eine `Condition`, die zu einer deklarierten Input-Dimension gehört,
MUSS deren `dimensionID` referenzieren (kein Quantity-Matching per Heuristik).
- **R3.3** `appliesTo` ist **Pflicht** für komponenten-spezifische Größen
(mole/mass/volume_fraction, molality, molar/mass_concentration, partial_pressure)
und **verboten** für globale Größen (temperature, pressure, water_activity, …).
- **R3.4** `axisIndex` (wenn gesetzt) MUSS je Gruppe (Input/Output getrennt)
eindeutig und lückenlos sein; sonst ordnen Konsumenten über `dimensionID`.
- **R3.5** Eine StateSpace SOLLTE ≥ 1 Input- und ≥ 1 Output-Dimension haben.
- **R3.6** `referenceState` ist Pflicht für Größen, deren Wert ohne sie
undefiniert ist (Excess-, Relativ-, Apparent-Größen).
- **R3.7** `Dimension.methodID` überschreibt `DataSet.methodID` nur pro Achse;
ein wirklich anderes Instrument = eigener `DataSet`.



## 4. Series, Phasen & DataPoints

- **R4.1** Eine `Series` = eine kontinuierliche physische Probe. Frische
Präparation ⇒ neue Series. `replicateGroup` verbindet unabhängige
Realisierungen derselben Nominal-Bedingungen.
- **R4.2** Einphasig: `Series.phase` setzen. Koexistierende Phasen (VLE/LLE/SLE):
`Series.phase` leer lassen, `DataPoint.phaseGroup` nutzen.
- **R4.3** Alle DataPoints eines `phaseGroup` MÜSSEN identische Input-/Condition-
Koordinaten haben und sich nur in der Phase (via Output-Dimensionen) unterscheiden.
- **R4.4** `observedPhaseOf` nur zusammen mit `observedPhase`; `Dimension.phaseOf`
nur zusammen mit `Dimension.phase`.
- **R4.5** Leere `outputValue`-Liste + Ausfall-Phase (z.B. `CRYSTALLIZED`) kodiert
eine versucht-aber-unmögliche Messung — das ist erlaubt und informativ.
- **R4.6** `limitType` (`upper/lower_bound`) kodiert zensierte Werte; solche Werte
DÜRFEN NICHT als exakte Beobachtungen konsumiert werden.



## 5. Einheiten & Werte

- **R5.1** Einheiten werden als **UCUM** (`ucumCode`) angegeben; dimensionslos = `"1"`.
UCUM erlaubt **keine Klammern** (`J/(mol.K)` ist ungültig → `J.mol-1.K-1`).
- **R5.2** Der Zahlenwert steht in der Einheit der referenzierten Dimension.
- **R5.3** `reportedDigits` bewahrt die berichtete Präzision (Round-Trip); es ist
Metadaten, kein Rundungsbefehl.



## 6. Unsicherheit (GUM)

- **R6.1** `Uncertainty.value` ist in derselben Einheit wie die Größe, `≥ 0`.
- **R6.2** `coverageFactor` ist Pflicht bei `EXPANDED_UNCERTAINTY`;
`coverageProbability` bei Konfidenz-/Credible-Intervallen.
- **R6.3** Asymmetrisch: `lowerValue`/`upperValue` statt `value`.
- **R6.4** `evaluationType` unterscheidet GUM Typ A (statistisch) vs. B (a-priori).



## 7. Provenienz & abgeleitete Werte

- **R7.1** Nicht-primäre DataPoints (Fit/Inferenz/Prädiktion/Aggregation) MÜSSEN
eine `Derivation` tragen; primäre Messungen NICHT.
- **R7.2** `Derivation`-Quellen (`sourceDatapoint/Series/FittedModel`) MÜSSEN
auflösen.
- **R7.3** Nur Korrelationen **der eigenen Daten** werden als `FittedModel`
eingebettet; fremde Modellparameter werden verlinkt.
- **R7.4** `FittedModel.covariance` (Zeilen/Spalten in Parameter-Reihenfolge) ist
REQUIRED, um korrelierte Parameter (z.B. VFT B–T0) korrekt zu propagieren.
- **R7.5** `Curation` beschreibt, wie der *Record* entstand (nicht die Physik):
`extractionMethod`, `tool`, `reviewStatus`, optional `confidence`.



## 8. Erweiterungs-Regeln (für Weiterentwickler)

- **R8.1** `src/fairfluids/core/lib.py` ist **generiert** — niemals von Hand editieren. Änderungen
gehen in `specifications/model3.3.md`, dann `md-models convert … -o src/fairfluids/core/lib.py`.
- **R8.2** Neue `QuantityKind`/`MethodType`-Werte werden im Markdown-Enum ergänzt.
Für component-spezifische Größen die `appliesTo`-Regel dokumentieren.
- **R8.3** Ontologie-Terme werden als `Term:`-Annotationen im Markdown gebunden
(Prefixes im Frontmatter) → md-models bäckt sie in den `@context`. Wert-Ebene
(Enum-Wert → IRI) lebt in `semantics/qudt.py`.
- **R8.4** Neue Größen SOLLTEN eine QUDT-Entsprechung bekommen (`semantics/qudt.py`
  - `verify_qudt`), sonst als „unmapped" transparent bleiben.
- **R8.5** Erweiterungen, die eine Zeitachse, fremde Modelle oder Nicht-Gleichgewicht
einführen, gehören in ein **verlinktes** Modell, nicht in den Kern (§0).



## 9. Best Practices für Ingest-Adapter (Producer)

- **P9.1** Größen per `QuantityKind` mappen, Einheiten als gültiges UCUM emittieren
(siehe `ingest/thermoml/vocab.py` als Referenz).
- **P9.2** Series **pro Komposition splitten** (eine sample lineage) — fixe
Komposition als `condition`, nur echte Zustandsachsen (T, P) variieren.
- **P9.3** Komposition auf Molenbruch auflösen (Massenbruch/Molalität/Konzentration
→ mole_fraction via Molmassen bzw. `<Solvent>`-Mitgliedschaft), Original als
Provenance mitziehen (R2.7). Konservativ vervollständigen (nur *eine* fehlende
Komponente als `1 − Σ`); nie Daten erfinden. Bleibt Σ<1 → `closure`-Marker (R2.8);
unauflösbar → Series droppen (R2.9). ThermoML-Referenz: `ingest/thermoml/builder.py`
+ `analysis/composition.py` (`to_mole_fractions`).
- **P9.4** Ungemappte Größen mit **Warnung überspringen**, nicht falsch zuordnen;
optional als `KeyValue`/`tag` erhalten statt verwerfen.
- **P9.5** `reportedDigits` und Unsicherheiten aus der Quelle bewahren.
- **P9.6** Provenienz stempeln (`Curation.extractionMethod`, `tool`, `sourceHash`).
- **P9.7** Nach dem Ingest **semantisch validieren**: `validate(doc)` muss
`report.ok()` liefern (keine ERROR). Über den Korpus als CI-Regression laufen
lassen (das NIST-Archiv ist so ERROR-frei ingestierbar).



## 10. Anti-Patterns (nicht tun)

- ✗ Komposition per Spaltennamen (`mole_fraction_water`) hart verdrahten — nutze
`appliesTo` + Identität (InChIKey/compoundID).
- ✗ Nullbruch-Komponenten explizit schreiben (verletzt R2.1).
- ✗ Dieselbe Größe zugleich als Condition **und** varying Input in einer Series.
- ✗ UCUM mit Klammern.
- ✗ `src/fairfluids/core/lib.py` von Hand patchen.
- ✗ Fremde Modellparameter/Phasendiagramm-Topologie in den Kern einbetten.
- ✗ Abgeleitete Punkte ohne `Derivation` als „primär" ausgeben.



## 11. Versionierung

- **V11.1** `FAIRFluidsDocument.version` trägt die Schema-Version (`"3.2"`).
- **V11.2** Breaking Changes am Schema erhöhen die Minor/Major-Version; der
Ingest-`SCHEMA_VERSION` und die Doku ziehen nach.
- **V11.3** Rückwärtskompatibilität wird über Konverter (alt→neu) hergestellt,
nicht durch stille Feldumdeutung.

---



### Schnell-Checkliste (Autoren)

- [ ] Alle IDs eindeutig & alle Referenzen auflösbar
- [ ] Komposition: mole_fraction, Summe 1 (oder `closure`-Marker), alle > 0
- [ ] Fix (`condition`) vs. variiert (`inputValue`) sauber getrennt
- [ ] UCUM gültig (keine Klammern), dimensionslos = `"1"`
- [ ] Unsicherheiten GUM-konform (coverageFactor/probability wo nötig)
- [ ] Abgeleitete Punkte mit `Derivation`
- [ ] Provenienz (`Curation`) gesetzt
- [ ] `validate(doc).ok()` — semantisch validiert (L1–L7)