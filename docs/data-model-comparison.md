# FAIRFluids — altes vs. neues Datenmodell

*Internes Arbeitsdokument. Vergleich der alten FAIRFluids-Struktur (v3.1,
`Fluid`/`Measurement`) mit dem neuen State-Space-Modell (v3.3, `core/lib.py`):
Vorteile, Abdeckung, Lücken, mögliche Erweiterungen, Vergleich mit ThermoML,
DB-Anbindung.*

---

## 1. Kurzüberblick der beiden Modelle

### Alt (v3.1) — „Fluid + flache Messungen"

```
FAIRFluidsDocument
├── Citation, Compound[]
└── Fluid[]
    ├── compounds[]                 (Referenzen)
    ├── property[]   = Property{ properties: Properties(enum), unit }
    ├── parameter[]  = Parameter{ parameters: Parameters(enum), unit, associated_compounds }
    └── sample = Sample{ measurement[] }
        └── Measurement{ propertyValue[], parameterValue[], method, source_doi }
```

- Ein `Fluid` = ein System. Eigenschaften und Parameter werden als Definitionen
  angelegt und pro `Measurement` mit Werten befüllt.
- **Komposition** steckt als `ParameterValue` mit `Parameters.MOLE_FRACTION` +
  `parameterID = <compound>` in jeder Messung.
- **Vokabular** ist über zwei geschlossene Enums (`Properties`, `Parameters`)
  fixiert; die Einheit ist eine `UnitDefinition` mit SI-Zerlegung.

### Neu (v3.2) — „State-Space + Sample-Lineage"

```
FAIRFluidsDocument                        (JSON-LD: @id/@type/@context)
├── Citation, Curation, Compound[], ExternalReference[]
├── System[]        = Membership (welche Compounds), define-once
├── StateSpace[]    = f: R^n → R^m  (inputDimension[], outputDimension[])
│   └── Dimension{ quantity: QuantityKind, unit(UCUM), appliesTo, phase,
│                  referenceState, domain, methodID, axisIndex }
├── Method[]        = { type: MethodType, name, description, software }
└── DataSet[]
    ├── systemID, stateSpaceID, methodID   (Referenzen)
    ├── Series[]     = EINE sample lineage (eine Präparation)
    │   ├── condition[] = fixierte Größen (inkl. Komposition)
    │   ├── preparation, sampleStorage, phase
    │   └── DataPoint[]{ inputValue[], outputValue[], phaseGroup,
    │                    observedPhase, derivation }
    └── FittedModel[] = eingebettete Korrelationen (Analysis-Layer)
```

Kernidee: **Jede Messung ist eine Funktionsauswertung** `f(state) = properties`.
Die `StateSpace` deklariert die Signatur explizit; `Series.condition` sagt, was
*fix* ist, `DataPoint.inputValue`, was *variiert*.

---

## 2. Was das neue Modell besser macht

| Thema | Alt (v3.1) | Neu (v3.2) |
|---|---|---|
| **Zustandsraum** | implizit; T/P/x sind gleichrangige „Parameter" pro Messung | **explizit** als `StateSpace` (n Inputs → m Outputs), mit `axisIndex`-Ordnung → direkt ein ML-Feature/Label-Schema |
| **Fix vs. variiert** | nicht unterscheidbar (alles steht pro Messung) | strukturell: `condition` (fix) vs. `inputValue` (variiert) → **Regime** (isobar/isotherm) fällt aus dem Modell |
| **Probenidentität** | eine flache `Measurement`-Liste je Fluid | **`Series` = eine sample lineage** (eine Präparation, eine Lagerhistorie) → natürliche ML-Gruppierung & Provenienz |
| **Komposition** | `ParameterValue`-Zeilen, Nullen teils explizit | `Composition`/`CompositionEntry` mit „Abwesenheit = 0", Summe = 1, genau eine Form; oder skalar per `appliesTo` |
| **Unsicherheit** | flach (`uncertainty`, `UncertaintyEvaluation`) | **GUM-`Uncertainty`**: Typ (standard/expanded/credible/…), `coverageFactor`, `coverageProbability`, `degreesOfFreedom`, asymmetrisch |
| **Abgeleitete Werte** | nicht als solche markiert | **`Derivation`** — nicht-primäre Punkte tragen Herkunft (Fit/Inferenz/Aggregation + Quellen) |
| **Fits** | flacher `FittedModel` | erstklassig: `parameter` mit GUM-`Uncertainty`, **`covariance`**, `appliesTo` (Komposition), `domain`, `qualityMetric`, `operationType` |
| **Phasen (VLE/LLE/SLE)** | kaum ausdrückbar | `phase`/`phaseOf` je Dimension, **`phaseGroup`** koppelt koexistierende Phasen eines Gleichgewichts |
| **Zensierte Werte** | — | `limitType` (`upper/lower_bound`) für „Löslichkeit < x" |
| **Reportierte Präzision** | — | `reportedDigits` → verlustfreier Round-Trip |
| **Linked Data** | — | **JSON-LD** (`@id`/`@type`/`@context`), Term-Bindung an QUDT/schema.org |
| **Provenienz des Records** | — | `Curation` (wer/womit/woraus, `extractionMethod`, `reviewStatus`, `confidence`) |
| **Vokabular-Einheiten** | SI-Zerlegung | **UCUM** (`ucumCode`) — kanonisch, maschinen-auflösbar (→ QUDT) |
| **Externe Verlinkung** | — | `ExternalReference` (EnzymeML, ChEBI, PubChem, spektrale Daten …) |

Der praktische Gewinn zieht sich durch den ganzen Stack (dieses Repo):
Regime-Selektoren, `resolve()`, `fit_resolved`, `from_resolved`, Multi-Feature-
Fits (η(T,x)) — all das ist nur möglich, **weil die Struktur die Semantik trägt**
statt sie in Spaltennamen zu verstecken.

---

## 3. Was abgedeckt ist — und was nicht

### Abgedeckt (Scope)

- Thermophysikalische **Gleichgewichts**-Eigenschaften von Reinstoffen und
  Mischungen (Dichte, Viskosität, Leitfähigkeit, Wärmekapazität, …).
- Phasen-getrennte Gleichgewichte (VLE/LLE/SLE) über `phase`/`phaseGroup`.
- Komposition als Zustandskoordinate (Scan über x).
- Eingebettete empirische Korrelationen **der eigenen Daten** (`FittedModel`),
  inkl. Bayes-Posterior.
- Vollständige Provenienz (Citation, Curation, Method, Derivation).

### Bewusst *nicht* abgedeckt (→ externe Referenz)

- **Zeitaufgelöste / kinetische** Daten → EnzymeML / STRENDA (kein Zeitachse).
- **Spektren** (UV/VIS, IR, NMR) → dediziertes Spektralmodell.
- **Fremde Modellparameter** (PC-SAFT, COSMO-RS, Kraftfelder) → Modell-Repos.
- **Vollständige Phasendiagramm-Topologie** (Binodalen, kritische Punkte,
  Tie-Line-Konstruktion) → dediziertes Phasengleichgewichtsmodell; gespeichert
  werden die *gemessenen* koexistierenden Punkte, nicht die abgeleitete Topologie.
- **Reaktions-/Prozessdaten**.
- **Prozess-Zustands-Kompositionen** — ThermoMLs `Initial/Final … of solute`
  (Anfangs-/End-Molenbruch, -Massenbruch, -Molalität eines Solutes) beschreiben
  einen Misch-/Reaktions-Endpunkt, **nicht** die Gleichgewichts-Komposition.
  Der Ingest verwirft solche Datensätze standardmäßig **mit Warnung** (statt sie
  über den Substring-Fallback stillschweigend als gewöhnliche Fraktion zu lesen).
  Wer sie trotzdem — als Best-Effort auf ihrer zugrunde liegenden Basis —
  auflösen will, ruft den Builder mit `resolve_nonequilibrium_composition=True`.

Diese Grenzziehung ist Absicht („minimaler Kern, Links für den Rest") — sie hält
das Modell klein und komponierbar.

---

## 4. Aktuelle Lücken / Limitierungen (Implementierung)

Ehrlich, damit die Weiterentwicklung weiß, wo sie ansetzen muss:

1. **`QuantityKind` ist ein geschlossenes Enum** (90 Größen, v3.3.2). Neue
   Größen erfordern eine Spec-Änderung + md-models-Regenerierung. ThermoML hat
   hunderte `ePropName` — vom 11923-Dateien-Referenzkorpus deckt v3.3.2
   allerdings **alle 105 vorkommenden Namen** ab (v3.3: 76).
   Der Substring-Fallback in `vocab.quantity_for` *darf* die Lücke nicht
   füllen: er verwirft Wörter, und wenn diese Wörter die Größe ändern, ist das
   Label falsch statt fehlend („Molar conductivity" ≠ Leitfähigkeit). Seit
   v3.3.1 blockt er genau solche Namen, womit eine fehlende Größe die Spalte
   kostet — und genau das machte die Lücke messbar, die v3.3.2 geschlossen hat.
   Für neue Quellen bleibt der Mechanismus der gleiche: ein unbekannter Name
   wird verworfen, nie eingemeindet.
2. **`MethodType` ist grob** (5 Werte) + Freitext-`name`. Kein kontrolliertes
   Methoden-Vokabular wie ThermoMLs `eMethodName`.
3. **Kompositions-Auflösung** (verbessert): mole_fraction ist kanonisch, mit
   mixed-basis-Umrechnung (molality + solvent-Fractions **sowie** gemischte
   Molenbruch-/Massenbruch-Angaben pro Komponente, exakt bei ≤1 offener
   Komponente), `closure`-Marker für gewollt-unvollständige und Drop für
   Unauflösbares. Reine Massenbrüche mit ≥2 fehlenden Komponenten werden
   **nicht** mehr zu einer scheinbar vollständigen Komposition normalisiert,
   sondern als `under_determined` gedroppt (kein Fabrizieren). Auch
   *amount-per-mass*-Basen sind abgedeckt: `Ratio of amount of solute to mass of
   solution` (mol/kg Lösung, rein oder gemischt mit Molenbruch, |U|≤1) und
   `Solvent: Ratio of amount of component to mass of solvent`. Eine archivweite
   Kombinations-Erhebung (11.923 Dateien, 61.395 Kompositions-Blöcke, 74 Basis-
   Kombinationen) zeigt ~96 % korrekt aufgelöst **oder** korrekt verworfen.
   Bleibt offen als **physikalische** Grenze (kein Code-Problem): dichte-
   abhängige Basen (Volumenbruch, Molarität, Masse-pro-Volumen, ~3,3 %) brauchen
   Komponenten-Dichten, die die Offline-Pipeline nicht hat — eine Dichte-Quelle
   ist der einzige Hebel dafür.
4. ~~Keine harte semantische Validierung~~ **erledigt:** das `validation/`-Paket
   erzwingt L1–L7 (Referenz-Integrität, Kompositions-Summe, `appliesTo`,
   condition-XOR-varying, `phaseGroup`-Kohärenz, GUM, Provenienz, QUDT/DOI-Form).
   Siehe `validator-architecture.md`. Offen: nur noch das SHACL/RDF-Backend.
5. **Keine Identitäts-Auflösung über Dokumente**: gleicher Stoff in zwei Docs =
   zwei `Compound`-Objekte; Join nur über InChIKey (manuell).
6. **Keine Persistenz-/DB-Schicht** (siehe §7).
7. **Ingest-StateSpace-Dedup**: eine StateSpace pro DataSet (kein Teilen
   identischer Signaturen) — funktional korrekt, aber nicht optimal für „viele
   Datensätze teilen ein Feature-Schema".
8. **`referenceState`** wird für Excess-Größen befüllt (ideal-mixture-Referenz);
   `Domain` bleibt vom Ingest ungefüllt.

---

## 5. Wo es (noch) hinter ThermoML zurückliegt

ThermoML ist ein reifer IUPAC/NIST-Standard; das neue Modell ist jünger und
bewusst schlanker. Konkret hinkt es hier:

| Dimension | ThermoML | FAIRFluids v3.2 |
|---|---|---|
| **Property-Vokabular** | hunderte standardisierte `ePropName` | 90 `QuantityKind` (v3.3.2; deckt das Referenzkorpus vollständig) |
| **Methoden-Vokabular** | umfangreiche `eMethodName`/`ePredictionType` | 5 `MethodType` + Freitext |
| **Unsicherheits-Typisierung** | pro Wert: combined/expanded/std, Konfidenz | GUM-`Uncertainty` (gut), aber Ingest füllt nur Standard/Expanded |
| **Gleichungs-/Korrelations-Bibliothek** | `sEqName` + benannte Parameter-Sets | eigenes `FittedModel` (nur *eigene* Fits, keine Standard-Gleichungs-IDs) |
| **Proben-/Reinheitsdetail** | sehr granular (Quelle, Reinheitsanalytik, Charge) | `Preparation`/`ComponentPurity` vorhanden, aber weniger normiert |
| **Ökosystem** | NIST/TRC-Archiv, Validierungs-Tools, Guide-Doku, breite Adoption | jung, kein offizielles Archiv/Tooling, kleine Nutzerbasis |
| **Governance** | IUPAC-Standard mit Versionsprozess | projektgetrieben |

**Umgekehrt** ist v3.2 dort *voraus*, wo ThermoML schwach ist: explizite
State-Space-Semantik (ML-tauglich), Sample-Lineage, JSON-LD/Linked-Data,
first-class Bayes-Fits, saubere Fix/Variiert-Trennung. Der pragmatische Weg ist,
ThermoML **verlustarm zu ingesten** (macht dieses Repo) und die reiche
ThermoML-Semantik schrittweise in QUDT/`QuantityKind` zu spiegeln.

---

## 6. Mögliche Erweiterungen

**Vokabular & Semantik**
- `QuantityKind` gegen QUDT-`quantitykind` vollständig alignen (Basis liegt in
  `semantics/qudt.py`); Erweiterung über Term-Annotationen im Markdown.
- Kontrolliertes Methoden-Vokabular (ThermoML-`eMethodName` → `Method`).
- Standard-Gleichungs-Bibliothek (VFT/Antoine/Redlich-Kister …) mit stabilen IDs.

**Modell**
- `referenceState`/`domain` beim Ingest befüllen.
- StateSpace-Dedup (Signatur-basiert) → geteiltes Feature-Schema.
- Reichere `ComponentPurity`/`Preparation` aus ThermoML.

**Analyse / ML**
- Feature-Store-Export (`resolve().to_ml()` → parquet/tensor) mit stabiler
  Spaltenspezifikation; State-Space als **aktive Sampling-Domäne** (Design of
  Experiments / Active Learning — die `domain` je Dimension ist die natürliche
  Suchraum-Definition).
- Kovarianz-getriebene Unsicherheits-Propagation abgeleiteter Größen.

**Interoperabilität**
- EnzymeML-Kopplung über `ExternalReference` (Medium ↔ Enzymkinetik).
- Modell-Repo-Links (PC-SAFT-Parameter).

---

## 7. DB-Anbindung / Persistenz (Potential)

Das Modell ist für Persistenz **gut vorbereitet**, weil es *define-once +
reference-by-ID* nutzt und JSON-LD-fähig ist. Drei realistische Wege:

1. **Relational (SQL).** Die Objekte mappen fast 1:1 auf Tabellen:
   `compound`, `system`, `system_component`, `state_space`, `dimension`,
   `dataset`, `series`, `condition`, `datapoint`, `dimension_value`,
   `fitted_model`, `fitted_parameter`. `DataPoint`/`DimensionValue` ist die
   **Fakten-Tabelle** (schmal, viele Zeilen) → ideal für OLAP/Feature-Queries.
   `documentID` namespaced die lokalen IDs beim Merge. InChIKey ist der globale
   Join-Key für `compound`.

2. **Property-Graph (Neo4j).** Knoten = Compound/System/Series/DataPoint/…,
   Kanten = die ID-Referenzen. Die `@type:@id`-Felder des Schemas sind faktisch
   schon Kanten. Gut für „welche Series teilen Stoff X und Regime Y".

3. **Triplestore (RDF/SPARQL).** JSON-LD → RDF direkt. Mit der QUDT/schema.org-
   `@context` (siehe `semantics/`) werden Größen/Einheiten/Compounds zu
   auflösbaren IRIs → föderierte Abfragen über mehrere FAIR-Datensätze und
   externe Vokabulare (ChEBI/PubChem/QUDT). Der Preis (Context-Overhead) ist
   durch Root-Hoisting beherrschbar (`viz.compact_jsonld`).

**Empfehlung:** SQL als operative Wahrheit (schnelle Feature-/Regime-Queries,
Validierung vor Insert), plus optionaler RDF-Export für Publikation/Föderation.
Die `resolve()`-Schicht dieses Repos ist bereits die natürliche ETL-Stufe
Document → normalisierte Fakten.

---

## 8. Fazit (für mich)

Das neue Modell tauscht ThermoMLs *Vokabular-Reichtum & Ökosystem* gegen
*strukturelle Klarheit, ML-Tauglichkeit und Linked-Data*. Für den eigenen
Use-Case (Fitten, Unsicherheit, Pipelines, ML) ist das der richtige Tausch. Die
**semantische Validierung (b)** ist inzwischen implementiert (`validation/`, L1–L7)
und über das NIST-ThermoML-Archiv (11.923 Dateien) getrieben — sie war die
Voraussetzung für Vertrauen in die Daten. Offen bleiben **(a) Vokabular-Alignment
zu QUDT/ThermoML** (die Crosswalk deckt die Kern-Größen, `EXT002` macht Lücken
transparent) und **(c) eine Persistenzschicht** — beides additive Projekte.
