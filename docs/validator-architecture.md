# FAIRFluids v3.3 — Validator-Architektur

*Architektur der semantischen Validierungsschicht. Pydantic erzwingt die
**Struktur** (L0: Typen, Enums, Pflichtfelder); das `validation/`-Paket erzwingt
darüber die „MUST"-Invarianten des Schemas (Referenz-Integrität,
Kompositions-Summen, `appliesTo`-Regeln, condition-XOR-varying,
`phaseGroup`-Kohärenz, GUM-Vollständigkeit).*

> **Status:** implementiert. `validation/` deckt L1–L7 mit 40 Regeln ab
> (`STR001`, `REF00x`, `SS00x`, `CND00x`, `CMP00x`, `UNI/UNC00x`, `PHS00x`,
> `PRV/FIT/MTH00x`, `EXT00x`), getestet in `tests/test_validation.py` plus dem
> v3.3-Szenario-Gate (`tests/test_v33_scenarios.py`) und über das
> NIST-ThermoML-Archiv (11.923 Dateien) validiert. Offen: das SHACL-Backend
> (§6, Phase 4).

---

## 0. Die Grenze: Pydantic vs. Validator

Seit v3.2.1 markiert die Spec strukturell erforderliche Felder mit der
`__fett__`-Syntax von md-models. Damit gibt es zwei Durchsetzungsstellen, mit
einer klaren Arbeitsteilung:

| | Pydantic (`core/lib.py`) | Validator (`validation/`) |
|---|---|---|
| **Wann** | bei der Konstruktion | auf dem serialisierten dict, jederzeit |
| **Wofür** | Typen, Enums, Pflichtfelder | semantische MUST-Invarianten |
| **Gilt für** | Dokumente, die durch das Modell gebaut werden | **auch fremdes JSON** |

Der Punkt: Fremd-JSON sieht Pydantic nie. Genau deshalb spiegelt **STR001** (L1)
die Pflichtfeld-Anforderung auf dict-Ebene — und liest die Feldmenge per
Introspektion aus dem generierten Modell (`model_fields[...].is_required()`),
statt sie zu wiederholen. Die beiden können also nicht auseinanderlaufen;
`tests/test_schema_required.py` prüft die Übereinstimmung.

**Was erzwungen wird und was nicht.** md-models erzeugt für ein erforderliches
Skalar/Enum `default=...` (echte Pydantic-Pflicht), für eine erforderliche
**Liste** aber weiterhin `default_factory=list`. „Mindestens ein Eintrag" ist
daher *keine* Konstruktions-Garantie und bleibt Sache der Regeln (SS00x für
State-Space-Achsen, CMP00x für Kompositionen). Die `__fett__`-Markierung an
Listenfeldern ist reine Dokumentation der Absicht.

**Bewusst nicht erforderlich:** `UnitDefinition.ucumCode` (der ThermoML-Ingest
behält bei nicht abbildbaren Einheiten das Rohlabel, statt Information zu
verwerfen), `Composition.compositionID` (eine Condition hat höchstens eine
Composition — die ID trägt keine Information) sowie alles Bibliographische und
Dokument-Metadaten, damit inkrementell gebaute Dokumente (marimo-Authoring,
PDF-Extraktion) jederzeit serialisierbar bleiben.

---

## 1. Motivation & Ziele

- **Vertrauen:** Ein Dokument, das „valide" ist, soll auch semantisch korrekt
  sein — nicht nur strukturell wohlgeformt.
- **Früh & überall:** Am Ingest-Ausgang, an API-Grenzen, vor DB-Insert, in CI
  über den Korpus.
- **Diagnostisch:** Fehler zeigen **wo** (JSON-Pointer/Pfad) und **warum**, nicht
  nur „invalid".
- **Nicht-blockierend abstufbar:** Harte Fehler (ERROR) vs. Hinweise (WARNING/INFO).
- **Auch für Fremd-JSON:** Der Validator arbeitet auf dem **serialisierten dict**
  (nicht nur auf dem pydantic-Objekt), damit extern erzeugte Dokumente prüfbar sind.

**Nicht-Ziele:** Der Validator repariert nicht (kein Auto-Fix im Kern; optional
separat), und er ist keine Einheiten-*Umrechnung* (das ist `viz.units`).

---

## 2. Schichtenmodell

Validierung ist in Ebenen organisiert, von billig/lokal zu teuer/global. Höhere
Ebenen setzen die niedrigeren voraus (ein Referenzfehler macht Ebene ≥2 unnötig).

| Ebene | Name | Prüft | Kosten |
|---|---|---|---|
| **L0** | Struktur | Typen, Enums, Pflichtfelder | pydantic (nur beim Bauen) |
| **L1** | Struktur & Referenzen | Pflichtfelder auch in Fremd-JSON (`STR001`); jede `*ID`-Referenz löst auf; IDs eindeutig je Scope | O(n), Index |
| **L2** | State-Space-Konsistenz | condition-XOR-varying, `dimensionID`-Bindung, `axisIndex`, `appliesTo` Pflicht/Verbot, `referenceState` | O(points) |
| **L3** | Kompositions-Semantik | Summe≈1, Entries>0, Compound∈System, eine `CompositionType` | O(compositions) |
| **L4** | Einheiten/Dimension | UCUM parsebar; Wert-Dimension passt zur Größe; GUM-Vollständigkeit | O(values) |
| **L5** | Phasen-Kopplung | `phaseGroup`-Koordinaten identisch & phasen-verschieden; `phaseOf`/`observedPhaseOf`-Regeln | O(points) |
| **L6** | Provenienz/Analyse | nicht-primär ⇒ `Derivation`; `covariance`-Form; Quellen auflösen | O(models) |
| **L7** | Cross-Doc/Ontologie | InChIKey↔Formel/CID konsistent; QUDT/DOI auflösbar (extern, opt-in) | Netz |

---

## 3. Regelkatalog (Auswahl, mit Regel-IDs aus dem Regelwerk)

Jede Regel ist eine reine Funktion `document_dict → list[Issue]`.

**L1 — Struktur & Referenz-Integrität**
- `STR001` Jedes Objekt trägt die vom Schema geforderten Pflichtfelder
  (R1.1). Die Feldmenge wird aus dem generierten Modell gelesen, nicht hier
  wiederholt — siehe §0.
- `REF001` Alle `*ID` eindeutig je Scope (R1.1). Seit v3.3 ist `datapointID`
  **dokumentweit** eindeutig (sie wird dokumentweit referenziert).
- `REF002` `DataSet.systemID/stateSpaceID/methodID` lösen auf (R1.2).
- `REF003` `Condition.dimensionID`, `DimensionValue.dimensionID` lösen auf eine
  Dimension der referenzierten StateSpace (R3.2).
- `REF004` `appliesTo`, `CompositionEntry.compoundID`, `Component.compoundID`,
  `MolarBasisConstituent.compoundID` lösen auf einen dokument-globalen
  Compound (R1.2, R2.5).
- `REF005` `Derivation.source*` / `FittedModel.source*` lösen auf (R7.2).
  Die Felder sind `Identifier[]`; jeder Listeneintrag wird einzeln
  geprüft und der JSON-Pointer zeigt auf den fehlerhaften Index.
- `REF006` (v3.3) Jede `derivationID`-Referenz — Dimension (abgeleitete
  Spalte), DataPoint, DimensionValue — löst auf eine Dokument-Derivation auf;
  `Derivation.sourceDimension` existiert in der StateSpace jedes
  referenzierenden Datasets (D8).

**L2 — State-Space**
- `SS001` Keine Größe zugleich fix (`condition`) und varying (`inputValue`) in
  einer Series (R3.1).
- `SS002` `appliesTo` gesetzt gdw. Größe komponenten-spezifisch (R3.3) — die
  dreiwertige Klassifikation (required/optional/forbidden) liegt als
  Single-Source-of-Truth in `core/quantity_rules.py` (`applies_to_rule`),
  geteilt mit dem Ingest. Seit v3.3 **seitenunabhängig**: die Pflicht hängt an
  der Größe, nicht an Input/Output (D4).
- `SS003` `axisIndex` je Gruppe eindeutig & lückenlos (R3.4).
- `SS004` `referenceState` vorhanden für Excess/Relativ/Apparent-Größen (R3.6).
- `SS005` Jede `DimensionValue` referenziert eine Dimension der *richtigen* Rolle
  (Input vs. Output).
- `SS006` (v3.3) Die QuantityKind-Gruppierung ist **advisory** (D4): Zustands-
  größe als Output (Konoden-x/y, gemessene a_w) oder Property als Input → INFO,
  nie ERROR. Messparameter als Output → WARNING (physikalisch sinnlos).
- `SS007` (v3.3) Messparameter (wavelength/frequency/shear_rate) als Condition
  nur **achsengebunden** (`dimensionID` gesetzt); freie Metadaten-Condition →
  ERROR — fixe Geräteeinstellungen gehören in `Method.parameter` (D6).
- `SS008` (v3.3) `molarBasis` nur auf mol-basierten Größen (WARNING, Allowlist
  `may_carry_molar_basis`); Konstituenten-Koeffizienten > 0 (ERROR) (D9).
- `CND001` (v3.3) Condition hat **genau eine** von drei Formen: Skalar
  (`quantity`+`value`+`unit`), Composition, Constraint (`quantity`+
  `constraint`, kein Zahlenwert — z.B. p = p_sat) (D11).
- `CND002` (v3.3) `Condition.phase` verboten bei gesetzter `dimensionID` (die
  Achse trägt die Phase) und auf der Composition-Form (`Composition.phase`
  ist dort der Träger) (D11).

**L3 — Komposition**
- `CMP001` Σ Entries = 1 (R2.3), **closure-aware** und **präzisionsbewusst**:
  greift auf Objekt- *und* Skalar-Form (letztere pro DataPoint). Σ>1 → ERROR;
  `closure`-markiert unvollständig ∧ Σ<1 → INFO (gewollt); vollständig ∧ Σ≠1 →
  ERROR; Skalar Σ<1 (kein Marker) → WARNING. Die Toleranz ist **nicht** fix,
  sondern das Rundungsbudget der berichteten Präzision (`core/precision.py`
  `rounding_budget` = Σᵢ 0.5·10⁻ᵈⁱ, gefloort auf `Config.composition_tol`) —
  0.3334+0.6667=1.0001 ist ok, echte Blow-ups bleiben ERROR.
- `CMP002` alle Entries > 0 (R2.2); kein Null-Compound explizit (R2.1).
- `CMP003` genau ein gültiger `CompositionType` je Composition (R2.4).
- `CMP004` `compoundID` ∈ System-Komponenten (R2.5).
- `CMP005` **ein System = eine Mischung** (R2.5, Gegenrichtung zu CMP004) →
  WARNING. Ein System, dessen Series-Mengen **unvergleichbar** sind (keine ist
  Teilmenge der anderen), beschreibt mehrere Mischungen: drei DES unter einem
  System über alle vier Verbindungen behaupten im einzigen Feld, das sagt *was*
  gemessen wurde, eine quaternäre Mischung, die niemand angesetzt hat. Nicht
  geprüft wird „jede Komponente kommt vor" — bei drei DES kommt jede vor, nur
  nie gemeinsam. **Kriterium (verschärft 2026-11-17):** gewarnt wird nur, wenn
  **keine gemessene** Mischung alle anderen enthält. Eine ternäre Studie samt
  ihrer binären Ränder ({LiCl,water}, {ZnCl2,water}, {LiCl,ZnCl2,water}) hat
  paarweise *unvergleichbare* Mengen, aber die Ternäre enthält beide Ränder —
  eine Mischung über ihrem Simplex, legitim (Abwesenheit kodiert Null,
  Designprinzip 5). Die drei DES haben kein solches Maximum, weil die Mischung
  über alle vier Verbindungen nie angesetzt wurde. Das frühere Kriterium
  (paarweise Vergleichbarkeit) warnte im Sweep über 6305 ThermoML-Dateien bei
  245 legitimen Randstudien je 2 echten Defekten — so erzieht eine Regel ihre
  Nutzer zum Wegklicken. Abhilfe ist je ein System, referenziert über
  `DataSet.systemID` — der Tabellen-Ingest tut das automatisch und leitet die
  `systemID` aus der Zugehörigkeit ab.
- `CMP006` (v3.3) `CompositionEntry.dimensionID` löst auf eine **Input**-
  Dimension der Dataset-StateSpace mit passender Quantity (= Composition-Typ)
  und passendem `appliesTo` (= Entry-Compound) — sonst korrumpiert der
  ID-Join (D1).
- `CMP007` (v3.3) Signatur-Abdeckung (D1), aggregiert pro Dataset: Achse
  deklariert, aber Entry ungebunden → ERROR (der Join verliert die Koordinate
  still); gar keine Achse deklariert → **ein** ERROR pro Dataset mit den
  fehlenden Achsen. Seit dem Korpus-Re-Ingest (Phase 5) sind beide Befunde
  ERROR: in v3.3 *ist* eine fixe Kompositionskoordinate eine Input-Dimension,
  ein Dokument ohne sie ist kein unvollständiges 3.3-, sondern ein
  3.2-Dokument. Zum Lesen eines Altdokuments vor der Migration pro Aufruf
  entschärfbar: `Config(severity_overrides={"CMP007": Severity.WARNING})`;
  `scripts/migrate_3_2_to_3_3.py` erledigt die Bindung mechanisch.

**L4 — Einheiten & Unsicherheit**
- `UNI001` `ucumCode` UCUM-parsebar (keine Klammern) (R5.1).
- `UNI002` Dimension der Einheit passt zur Größe (z.B. `temperature` ⇒
  Temperatur-Dimension) — via QUDT/Dimensionsvektor.
- `UNC001` Überdeckung muss das Intervall festnageln (R6.2): bei
  `EXPANDED_UNCERTAINTY` **entweder** `coverageFactor` **oder**
  `coverageProbability` (beide Formen sind GUM-konforme Berichte); fehlt
  *beides*, ist der Bericht unvollständig, nicht widersprüchlich → **WARNING**
  (verschärft/entschärft 2026-11-17). Grund: ThermoML liefert in 405 von 1,3 M
  Werten eine erweiterte Unsicherheit ohne jede Überdeckungsangabe, und jede
  Alternative verliert mehr — als Standardunsicherheit umlabeln (um Faktor k
  falsch), k = 2 erfinden, oder den Wert wegwerfen. Coverage-Intervalle ohne
  `coverageProbability` bleiben ERROR.
- `UNC002` Beträge ≥ 0; **genau eine** Betragsform je Uncertainty:
  `value` XOR `relativeValue` XOR `lowerValue`+`upperValue` (R6.1, R6.3;
  `relativeValue` seit v3.3, D7).
- `UNC003` (v3.3) `UncertaintyComponent`: genau eine von `value` |
  `relativeValue`, Betrag ≥ 0 (D7).
- `UNC004` (v3.3, INFO) Budget-Konsistenz: kombinierte per-Wert-Unsicherheit ≥
  Quadratursumme der deklarierten Achsen-Komponenten (10 % Varianz-Slack) (D7).

**L5 — Phasen**
- `PHS001` alle DataPoints eines `phaseGroup` mit identischen Input/Condition-
  Koordinaten (R4.3).
- `PHS002` `phaseOf`/`observedPhaseOf` nur mit zugehörigem `phase`/`observedPhase`
  (R4.4).
- `PHS003` (v3.3) Kein Kodierungs-Mix (D3): ein phaseGroup-Mitglied trägt Werte
  **genau einer** Phase — Koexistenz entweder als EIN DataPoint mit
  phasengetaggten Dimensionen (bevorzugt) oder als phaseGroup einphasiger
  Punkte, nie beides zugleich.

**L6 — Provenienz/Analyse**
- `PRV001` Jede Dokument-`Derivation` nennt mindestens eine Quelle (R7.1; seit
  v3.3 auf Dokumentebene, inkl. `sourceDimension`). Die Präsenz von
  `operationType` gehört STR001 (Pflichtfeld), nicht dieser Regel.
- `MTH001` (v3.3, WARNING) Kein `Method.parameter`-Key dupliziert eine Größe,
  die ein das Method nutzendes Dataset als Dimension deklariert — eine
  Kodierung pro Fakt (D6).
- `FIT001` `covariance` ist **flach** row-major über die führenden k
  Parameter, also `len == k²` mit k ≤ n (R7.4). Flach, weil md-models
  `float[][]` still zu `float[]` reduziert — eine Matrix ist im Schema nicht
  ausdrückbar.
- `FIT002` `FittedModel.appliesTo`-Conditions gültig (wie L2/L3 für den Fit).

**L7 — Cross-Doc/Ontologie (opt-in, extern)**
- `EXT001` InChIKey konsistent mit `molecularFormula`/`pubChemID` (Lookup).
- `EXT002` `QuantityKind`/`ucumCode` in QUDT auflösbar (nutzt `semantics/verify_qudt`).
- `EXT003` DOI auflösbar.

---

## 4. Datenmodell des Validators

```python
class Severity(Enum): ERROR; WARNING; INFO

@dataclass(frozen=True)
class Issue:
    code: str            # "CMP001"
    severity: Severity
    path: str            # JSON-Pointer: "/dataset/0/series/2/datapoint/5"
    message: str
    context: dict        # betroffene Werte (erwartet/gefunden), IDs …

@dataclass
class Report:
    issues: list[Issue]
    def errors(self) -> list[Issue]: ...
    def ok(self) -> bool: ...        # keine ERROR
    def to_json(self) -> list[dict]: ...
    def group_by_code(self) -> dict[str, list[Issue]]: ...
```

- **Pfad = JSON-Pointer** (RFC 6901), damit UIs/CI direkt zur Fundstelle springen.
- `context` trägt maschinenlesbare Details (z.B. `{"sum": 1.0043, "tol": 1e-6}`).

---

## 5. Ausführungsarchitektur

```python
validate(document, *, level=None, config=None) -> Report   # validation/__init__.py
    cfg  = config or Config();  cfg.max_level = level if level is not None else cfg.max_level
    doc  = as_dict(document)                  # Modell | dict | Pfad
    idx  = Indexes(doc)                       # einmalig: scope-aware ID-Register,
                                              # StateSpace→Dim-, System→Compound-Index
    report = Report(); l1_failed = False
    for r in enabled_rules(cfg):              # nach (level, code) sortiert
        if r.level >= 7 and not cfg.allow_external: continue   # L7 opt-in
        if cfg.short_circuit and r.level >= 2 and l1_failed: continue
        issues = r(doc, idx, cfg); report.extend(issues)
        if r.level == 1 and any(i.severity is ERROR for i in issues): l1_failed = True
    return report
```

- **Rule-Registry** (`validation/registry.py`): jede Regel `@rule(code, *, level, severity)`
  registriert sich; per `Config` ab-/zuschaltbar (`disabled`), Severity je Code
  überschreibbar (`severity_overrides`, z.B. `CMP001` als WARNING in explorativen
  Pipelines). Der Decorator gibt die Funktion unverändert zurück → direkt testbar.
- **Ein gemeinsamer Index** (`validation/index.py`) baut das scope-aware ID-Register
  (R1.1-Scopes), StateSpace→Dimensionen und System→Compounds **einmal** → O(n) statt
  O(n·rules). Folgt `analysis.resolve` als Blaupause, ist aber unabhängig (kein
  pandas/`analysis`-Import).
- **L7 ist opt-in** (`Config.allow_external=False`): externe/ontologische Regeln
  (`EXT00x`) laufen nur auf Wunsch — Default-`validate()` bleibt offline.
- **Kurzschluss** (`Config.short_circuit`, default an): bei L1-ERROR die höheren
  Ebenen überspringen. Regeln bleiben zusätzlich defensiv gegen dangling refs.
- **Rein & seiteneffektfrei:** Regeln lesen nur, geben `Issue`s zurück.

---

## 6. Zwei komplementäre Backends

Das Schema wird aus `specifications/model3.3.md` generiert — md-models kann
**mehrere** Validierungsformen erzeugen. Empfohlen ist ein **Zwei-Backend-Ansatz**:

1. **Python-Rule-Engine (dieses Dokument).** Für imperative/semantische Regeln
   (Kompositions-Summen, phaseGroup-Kohärenz, Kovarianz-Form). Läuft auf dem
   dict, integriert in Ingest/CI/DB.
2. **SHACL (RDF/JSON-LD).** md-models emittiert bereits SHACL
   (`md-models convert -t shacl`). Für die JSON-LD/RDF-Welt: Kardinalitäten,
   Datentypen, `sh:pattern` (ID-Muster), Referenz-Ziele. Läuft im Triplestore
   (pyshacl) und ist die natürliche Wahl für die DB-/Föderations-Schicht (§DB im
   Vergleichsdokument).

Aufgabenteilung: **SHACL** deckt L0/L1 und einfache Wert-Constraints deklarativ
ab; die **Python-Engine** deckt L2–L6 (rechnende/aggregierende Invarianten), die
SHACL nur umständlich ausdrückt. L7 ist extern (Lookups).

---

## 7. Integrationspunkte

- **Ingest:** `from_thermoml(...)` optional mit `validate=True` → `Report`;
  Adapter-Tests prüfen `report.ok()`.
- **CI:** über den Korpus laufen, aggregierte `group_by_code`-Statistik als
  Regressionsschutz (z.B. „keine neuen ERROR-Codes").
- **DB-Insert:** `report.ok()` als Gate; `WARNING`s geloggt.
- **API:** eingehende Dokumente vor Persistenz validieren.
- **Autoren-Tooling:** `Report.to_json()` → Editor-Diagnostics (Pfad = Sprungziel).

---

## 8. Severity-Politik

- **ERROR:** Schema-„MUST"-Verletzung (Referenz kaputt, Σ≠1, appliesTo fehlt).
  Blockiert Persistenz/Publikation.
- **WARNING:** „SHOULD"/advisory (fehlende empfohlene Felder wie InChIKey; Wert
  außerhalb `domain`; fehlende Unsicherheit; unmapped QUDT-Term).
- **INFO:** Hinweise/Statistik (z.B. „Komposition vervollständigt").

Severity ist **konfigurierbar** — dieselbe Regel kann in einem strengen
Publikations-Profil ERROR und in einem explorativen Profil WARNING sein.

---

## 9. Test- & Qualitätsstrategie

- **Positiv-/Negativ-Fixtures** je Regel-Code (ein minimal-valides und ein gezielt
  verletztes Dokument).
- **Property-based** (Hypothesis): zufällige Dokumente erzeugen, Invarianten prüfen.
- **Korpus-Regression:** die 146 ThermoML-Beispiele als „soll ERROR-frei" (nach
  Ingest); neue ERRORs brechen CI.
- **Konsistenz Python↔SHACL:** wo beide dieselbe Regel prüfen, dürfen sie nicht
  widersprechen (gemeinsame Fixtures).

---

## 10. Roadmap (Phasen)

1. ✅ **Phase 1 — L1 + L3 (Referenz + Komposition).** `REF00x`, `CMP00x`.
2. ✅ **Phase 2 — L2 + L5 (State-Space + Phasen).** `SS00x`, `PHS00x`.
3. ✅ **Phase 3 — L4 + L6 (Einheiten/GUM + Provenienz/Fit).** `UNI/UNC00x`,
   `PRV/FIT00x`. (`UNI002` prüft aktuell die QUDT-Crosswalk-Auflösbarkeit; die
   volle Einheiten-Dimension-vs-Größe-Prüfung über QUDT-Dimensionsvektoren ist
   noch offen.)
4. ⬜ **Phase 4 — SHACL-Backend** aus md-models + pyshacl für die RDF/DB-Schicht.
5. ✅ **Phase 5 — L7 externe Lookups** (`EXT00x`), opt-in (`allow_external`).
   `EXT001`/`EXT002` arbeiten offline (InChI-Formelschicht, QUDT-Crosswalk),
   `EXT003` prüft die DOI-Form; Live-Resolution (doi.org/PubChem) ist eine
   weitere Opt-in-Erweiterung.

Der Validator wurde über das **NIST-ThermoML-Archiv** (11.923 Dateien, 2,6 Mio
DataPoints) getrieben; die dort gefundenen echten Ingest-Bugs (Ratio-Normalisierung,
Basis-Mehrdeutigkeit, untagged Solubility-Outputs) sind gefixt (siehe
`docs/rules-and-best-practices.md` §9).

---

## 11. Skizze der Modul-Struktur

```
validation/
├── __init__.py         validate(document, *, level, config) -> Report
├── model.py            Issue, Severity, Report, Config, json_pointer
├── registry.py         @rule-Decorator, RULES, enabled_rules(cfg)
├── index.py            Indexes(doc): scope-aware ID-Register, StateSpace/System-Index
└── rules/
    ├── referential.py  REF00x   (L1)
    ├── statespace.py   SS00x    (L2)
    ├── composition.py  CMP00x   (L3)
    ├── units.py        UNI/UNC  (L4)
    ├── phases.py       PHS00x   (L5)
    ├── provenance.py   PRV/FIT  (L6)
    └── external.py     EXT00x   (L7, opt-in)

core/quantity_rules.py  appliesTo-Klassifikation + referenceState (mit Ingest geteilt)
core/precision.py       rounding_budget/decimals (mit Ingest geteilt)
                        [shacl/ — md-models-SHACL + pyshacl-Runner, Phase 4, offen]
```

Der Validator ist damit **additiv** (wie der Rest des Stacks): er liest das
bestehende Modell auf dem serialisierten dict, hängt nichts an. Die semantischen
Klassifikationen (`quantity_rules`, `precision`) liegen in `core/`, damit Validator
*und* Ingest **eine** Wahrheit teilen und nicht auseinanderdriften.
