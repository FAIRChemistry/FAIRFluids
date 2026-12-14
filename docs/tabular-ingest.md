# Spreadsheets → FAIRFluids

Two entry points into one engine (`fairfluids.ingest.tabular`):

- **a generated template** the lab fills in — the safest path, because the
  units, the components and the metadata fields are fixed before anyone types
  a number;
- **a mapping spec** for a table that already exists, describing once what its
  columns mean.

Both end in the same place: `TableSpec` + table → `FAIRFluidsDocument`, gated by
the validator.

## The rule the engine follows

**The engine never interprets a cell.** It copies numbers into
`DimensionValue.value` and takes every meaning from the mapping. That is what
keeps the path from spreadsheet to document auditable: the mapping is a short
file a human can check, and there is no transcription step to review.

Two consequences worth knowing before you start:

- **Compositions must close.** If the fractions in a row do not sum to 1, the
  ingest reports the row and stops. It never infers a missing remainder — the
  same policy the ThermoML ingest follows. "Sum to 1" is judged at the
  precision the values were reported at, not against a fixed tolerance: each
  value quoted to *d* decimals carries an error up to 0.5·10⁻ᵈ, so the budget
  grows with the number of components. An equimolar ternary written as 0.3333
  three times sums to 0.9999 and is accepted; 0.4/0.4/0.4 is not. This is the
  same rule the validator's CMP001 applies, so the ingest never rejects a
  composition the validator would pass.
- **A wrong unit is worse than a missing one.** When the scaffold cannot read a
  unit it leaves the column as `ignore` and says so, rather than falling back to
  a default that could be off by a factor of 1000.

## Templates

```bash
fairfluids template -p density,viscosity -c water,glycerol -o study.xlsx
```

| flag | meaning |
|---|---|
| `-p, --properties` | what was measured — one column each |
| `-i, --inputs` | state coordinates varied along them (default `temperature`) |
| `-c, --compounds` | components; each gets a mole-fraction column |
| `-u, --unit Q=UCUM` | override a default unit, e.g. `-u temperature=Cel` |
| `--no-uncertainty` | drop the `u(...)` columns |
| `--mides` | also ask for the MIDES context: lots, prepared batches, storage, water at use |
| `--list-quantities` | print the quantity vocabulary |

The workbook has four sheets: `README` (what to do), `data` (the measurements),
`compounds` (CAS/InChIKey/SMILES per component) and `metadata` (document,
citation, dataset and method context, asked once). Every data cell is validated
as numeric; `method.type` is a dropdown of the schema's vocabulary.

Reading a filled template back needs **no mapping file**:

```bash
fairfluids ingest csv study.xlsx -o document.json
```

because the headers are the canonical `quantity(compound) [unit]` form and the
workbook carries its own compounds and metadata.

## Mapping an existing table

Start from a draft and correct it — the scaffold guesses, and says where:

```bash
fairfluids ingest csv legacy.csv --scaffold -o mapping.yaml
fairfluids ingest csv legacy.csv -m mapping.yaml -o document.json
```

```yaml
document:
  documentID: glyceline_density_2026
dataset:
  name: Densities of glyceline/water
method:
  type: experimental
  name: Anton Paar DMA 4500 M
compounds:
  water:    {commonName: Water, casNumber: "7732-18-5"}
  glycerol: {commonName: Glycerol, casNumber: "56-81-5"}
columns:
  "T (°C)":        {role: input,  quantity: temperature, unit: Cel}
  "rho / g cm-3":  {role: output, quantity: density, unit: g/cm3, uncertainty: "u_rho"}
  "u_rho":         {role: uncertainty}
  "x_water":       {role: composition, quantity: mole_fraction, compound: water}
  "x_glycerol":    {role: composition, quantity: mole_fraction, compound: glycerol}
  "Bemerkung":     {role: ignore}
constants:
  - {quantity: pressure, value: 101.325, unit: kPa}
```

### Column roles

| role | meaning |
|---|---|
| `input` | a state coordinate that varies down the table |
| `output` | a measured property |
| `composition` | one component's fraction — or its molality — in the sample |
| `composition_ratio` | a molar ratio ("1:8"), converted to mole fractions in code |
| `uncertainty` | the standard uncertainty of another column |
| `series_key` | a sample label — distinct values are distinct samples |
| `preparation` | how the sample was made, not what was measured on it |
| `sample` | which prepared batch a row was measured on (a sampleID) |
| `storage` | the sample's storage at measurement: its age, its water content then |
| `phase` | the phase the sample was found in (`liquid`, `crystallized`, …) |
| `ignore` | carried in the file, not in the document |

When the mixture is named outside the table ("Table 3: glyceline at
x_water = 0.2"), state it once instead of adding columns:

```yaml
composition:
  type: mole_fraction
  entry: {water: 0.2, glycerol: 0.8}
```

### Composition given as a molar ratio

Papers on eutectic solvents almost never print mole fractions. They print the
ratio the mixture was prepared at — "BETCl:GLY 1:8". Converting is arithmetic
(`x_i = r_i / Σr`), so it happens in code:

```yaml
columns:
  "Molar ratio": {role: composition_ratio, components: [betcl, gly]}
```

`components` names the compound at each position of the ratio. Ratios of any
order work — `1:4:2.5` with three components.

Each entry keeps where it came from: `sourceBasis: amount_ratio` and its own
part as `sourceValue` (1 and 8 for "1:8"), so the printed ratio can be read back
from the document — the numbers in the paper, not a computed 0.1111.

This matters more than it looks. A mapping that declares `mole_fraction: 0.1111`
states the result of a calculation that nobody can check against the paper; a
mapping that declares "position one is betcl" states a claim the paper's
formulation table either supports or does not.

When the components differ per row — one column of hydrogen-bond acceptors, one
of donors — read them from those columns instead, and say once what the printed
names mean:

```yaml
compound_names:
  "Betaine hydrochloride": betcl
  "Glycerol (propane-1,2,3- triol)": gly
columns:
  HBA: {role: ignore}
  HBD: {role: ignore}
  "Molar ratio (HBA: HBD)": {role: composition_ratio,
                             component_columns: [HBA, HBD]}
```

A name with no `compound_names` entry is an error listing it — deciding that
"Glycolic acid (hydroxyacetic acid)" is the `ga` of the mapping is a judgement,
and it stays with the person making it.

### A ratio together with a water content

A eutectic solvent is often measured with water in it: "ChCl:urea 1:2,
w(water) = 0.01". The ratio and the water fraction describe one sample
together — the ratio fixes the proportions *within* its compounds, the fraction
is the share of the *whole* sample the other compound holds. Give both, and the
ingest resolves them exactly (the same resolver as for ThermoML):

```yaml
compounds:
  chcl:  {molecularFormula: C5H14ClNO}
  urea:  {molecularFormula: CH4N2O}
  water: {molecularFormula: H2O}
columns:
  "Molar ratio": {role: composition_ratio, components: [chcl, urea]}
  "w(water)":    {role: composition, quantity: mass_fraction, compound: water}
```

For 1:2 at w(water) = 0.01 that stores x(chcl) = 0.3179, x(urea) = 0.6358,
x(water) = 0.0463; the water entry keeps `sourceBasis: mass_fraction` and
`sourceValue: 0.01`. A water content stated once for the whole table goes into
a fixed `composition:` instead of a column. The rules:

- A compound is either in the ratio or given as a fraction, never both.
- The fractions are shares of the whole, so they need not close to 1 — the
  ratio states the rest. Fractions above 1 are an error.
- Fractions that make up the whole sample (w(water) = 1, the end of a dilution
  series) are that sample: the ratio's compounds are absent.
- A blank fraction cell leaves the ratio alone.
- Mass fractions need the molar mass of every compound involved, the ratio's
  included.

### Composition given as a molality

A molality — mol per kg of *solvent* — converts to mole fractions with molar
masses alone; no density is needed. On one kilogram of solvent the solute
amounts are the molalities, and the solvent is `1000 / M` mol:

```yaml
compounds:
  water: {molecularFormula: H2O}
  nacl:  {molecularFormula: NaCl}
columns:
  "m(NaCl) / mol kg-1": {role: composition, quantity: molality, unit: mol/kg,
                         compound: nacl}
```

1 mol/kg NaCl is stored as x(nacl) = 0.017696 with `sourceBasis: molality`,
`sourceValue: 1.0`, `sourceUnit: mol/kg`; a molality of 0 is the pure solvent.
A molality fixed for the whole table goes into
`composition: {type: molality, entry: {nacl: 1.0}}` — or stays where a caption
put it, under `constants:` with its `compound` and `quote`: a molality constant
is resolved into the composition the same way. It does not become a fixed
condition or an axis of its own. Only in a titration (`series.in_situ`), where
the composition is an axis, does it stay a fixed condition.

**Which kilogram?** The molality is per kg of the solvent, and the mapping must
make that unambiguous:

- next to a `composition_ratio`, the ratio's compounds are the solvent — a salt
  in a eutectic solvent at 1:2 is per kg of the eutectic solvent;
- next to fractions that close to 1 *without* the molality's compounds, those
  fractions are the solvent, given salt free — NaCl at 0.5 mol/kg in
  water/ethanol at x' = 0.7/0.3 (the fractions keep
  `sourceBasis: solvent_mole_fraction`);
- otherwise the one declared compound nothing else is stated for;
- otherwise name it: `solvent: [water]`. A solvent of several compounds needs
  their proportions, given as a `composition_ratio`.

Only the solvent's molar mass is needed, not the solute's.

**Check the paper's definition.** An amount per kg of *solution* has the same
unit, mol/kg, and is a different quantity (at 1 mol/kg NaCl the two readings
differ by about 6 %). Map a column as `molality` only when the paper means per
kg of solvent; the scaffold proposes it and says so. A molality is a
composition, so it is not an `input` axis — except for a titration
(`series.in_situ`), where the axis stays in mol/kg.

### A coordinate written outside the columns

Published tables often state a coordinate once, for a whole block of numbers,
instead of repeating it in a column. It happens in two places, and each has its
own declaration. Both are applied *before* `columns:` is read, so `columns:`
always describes one row per measurement.

**In the header** — one column per composition or per pressure:

```
T / K     x1 = 0.25   x1 = 0.20
293.15    1.1902      1.1703
```

```yaml
reshape:
  id_columns: ["T / K"]
  value_column: density
  columns:
    "x1 = 0.25": {"mole_fraction(chcl)": 0.25, "mole_fraction(glycerol)": 0.75}
    "x1 = 0.20": {"mole_fraction(chcl)": 0.20, "mole_fraction(glycerol)": 0.80}
```

**On a row of its own** — a band label heading the rows it applies to:

```
x_1        d         u
T = 293.15 K
0.00000    0.998203  1482.66
0.00091    0.999079  1484.11
T = 298.15 K
0.00000    0.997043  1496.96
```

The temperature of row four is stated two rows above it and nowhere else. Say
where the label sits and how it is written; the machine carries the value down:

```yaml
row_band:
  column: "x _ 1"           # the column the label sits in
  pattern: "T = {value} K"  # or a regex with one capture group
  quantity: temperature     # optional, for the reader
  unit: K
  into: T_K                 # a new column
columns:
  T_K:     {role: input,  quantity: temperature, unit: K}
  "x _ 1": {role: composition, quantity: mole_fraction, compound: peg}
  d:       {role: output, quantity: density, unit: g/cm3}
```

Rows matching the pattern set the band and are dropped; the rows below carry the
value in `into`, which `columns:` then describes like any other column. `{value}`
marks the one place the coordinate is written, and the surrounding text is
matched literally except for whitespace — a parser that emits `T=293.15K` on one
page and `T = 293.15 K` on the next reads the same either way. A pattern with no
`{value}` is taken as a regular expression with exactly one capture group.

`quantity` and `unit` are optional and say nothing the engine needs; `columns:`
is what it maps. Where the two overlap they must agree, and disagreeing is an
error — one column is not described twice.

This is the one reshape that restates **nothing**: `reshape` has to declare what
each header means, and its numbers are checked back against the header text by
the pipeline's `declared_values` check. A row band declares only a *shape*. Every
value, coordinates included, still comes out of a cell.

Row numbers are not renumbered when the band rows come out, so a later complaint
about row 6 means line 6 of the file.

#### What is refused, and why

Each of these is a way the table could be read wrongly without anyone noticing,
so each stops the ingest and names the row:

| the table does this | what you get |
|---|---|
| a data row before any band label | an error naming the row and its contents — usually the table was split across a page break and the label is on the page before |
| a band row that also carries values in other columns | an error listing those values |
| a row holding text alone in the band column that the pattern does not match | an error quoting the text and the pattern |

The middle one is worth stating plainly, because it is not hypothetical. Running
this against the table that motivated it — `s10973-019-08730-7`, Table 3 — the
parser had merged the `T = 313.15 K` label into the first data row of its block
*and* shifted that row's columns:

```
T = 313.15 K,,1529.08,431.05,,0.000,1.3287,3.69,0.662,,
```

Dropping the row silently would drop a measurement; keeping it would store
shifted numbers under the wrong properties. So the row is reported with its
contents listed, and it gets split by hand in the parsed table before the ingest
runs again. Silently discarding data is the failure mode this codebase exists to
prevent, and a merged band row is that failure mode wearing a hat.

The unmatched-label check closes the quieter version of the same hole: a label
the pattern misses is not a data row, it is a *band* row, and left as data it
would inherit the temperature of the block above it — a wrong number, stored
with no sign that anything went wrong.

### Joining the formulation table

The measurements and the formulation are usually in *different* tables: one says
"BETCl⁻:GLY, 1.2533 g/cm³", the other says what BETCl⁻:GLY is. Neither alone
says what was measured. Join them on the sample label:

```yaml
lookup:
  table: paper_t1                # another parsed table, or a CSV path
  on: NADES                      # or "sample=NADES" if spelled differently
  columns: [HBA, HBD, "Molar ratio (HBA: HBD)"]
```

`columns:` then describes the joined table. Labels match up to case and
whitespace, because `BETCl⁻: GA` and `BETCl⁻:GA` are the same sample; everything
else is refused. A label with no row in the other table, a label listed twice
there, and a column that would overwrite a measurement column are all errors —
each of them would otherwise make a composition quietly disappear.

### One table, several mixtures

A table that lists three eutectic solvents describes **three systems**, not one.
A `System` declares which compounds are present, and `systemID` sits on the
`DataSet`, so the ingest emits one System and one DataSet per distinct set of
components — while the compounds, the citation, the method and the state space
stay shared. It is one paper and one document.

Nothing extra is declared for this. Membership follows from each Series'
composition, which the mapping already had to state:

```
system  sys_betcl_ga    [betcl, ga]     dataset_betcl_ga
system  sys_betcl_meg   [betcl, meg]    dataset_betcl_meg
system  sys_betcl_gly   [betcl, gly]    dataset_betcl_gly
```

The identifier is derived from the membership rather than fixed, so two tables
of one paper measuring the *same* mixture land on one system when their
documents are merged, and two measuring different mixtures do not.

The validator's `CMP005` reports the mistake this prevents: a system whose
samples have **incomparable** memberships — neither contained in the other — is
several mixtures filed as one. Nested memberships are fine, because absence
encodes zero: a ternary study whose samples are sometimes binary is still one
mixture.

### Uncertainty printed in the cell

Published tables rarely give the uncertainty its own column — they print
`1.3486 ± 0.0003` in one cell. Say so, and the split happens in code:

```yaml
columns:
  "rho / g cm-3": {role: output, quantity: density, unit: g/cm3,
                   inline_uncertainty: true}
```

Both numbers still come out of the cell; the mapping only says how the cell is
written. `±`, `+/-` and `+-` are all recognised, and a cell without one is read
as a plain value with no uncertainty.

The kind of uncertainty defaults to *standard*, which is what most tables
report. Set `uncertainty_type` to `expanded`, `combined` or `standard_deviation`
only when the paper states which it means — guessing here would put a number in
the document that the source does not support.

### Uncertainty stated once, under the table

More often there is no column and no `±` at all: the uncertainties are in the
footnote, and they apply to everything above them. *"Standard uncertainties are
u(T) = 0.05 K, u(x) = 1·10⁻⁴, u(ρ) = 0.05 g·cm⁻³, and u(P) = 0.5 kPa."*

```yaml
uncertainties:
  "T / K": {value: 0.05, unit: K, quote: "Standard uncertainties are u(T) = 0.05 K"}
  "rho": {value: 0.05, unit: g/cm3, quote: "u(rho) = 0.05 g cm-3"}
  "x1": {value: 0.0001, quote: "u(x) = 1e-4"}      # a fraction takes no unit

constants:
  - {quantity: pressure, value: 101.325, unit: kPa,
     uncertainty: {value: 0.5, unit: kPa, quote: "u(P) = 0.5 kPa"}}
```

Every value in that column gets it, the composition entry gets `u(x)`, and the
fixed condition gets `u(P)`. Keep the `quote`: the number is the one part of an
uncertainty that sits in no cell, so the sentence is its only provenance, and it
is stored as the uncertainty's `source`.

The unit has to be the column's own. An uncertainty is never converted here —
0.05 K and 0.05 °C are not the same error bar, and a silent conversion is
unreviewable. A column that already reports its own uncertainty per row, by
column or inline, **refuses** a footnote value on top: two uncertainties for one
number, with nothing to say which was meant.

A composition column takes `uncertainty: <column>` too. It reaches the mole
fractions where the value is one already, or where a molar ratio and a single
uncertain share make up the mixture — a eutectic solvent and the water measured
in it. Then u(w) is propagated to every mole fraction (first order, the ratio
taken as exact). Any other conversion drops it, as it would need covariances.

One paper stating two different uncertainties for the same quantity — the
article's tables saying u(ρ) = 0.05 g·cm⁻³ and the supporting information
saying 0.01 — is reported by the `uncertainties` check at build time. Both are
ingestible and each looks right alone; a document whose error bars contradict
each other is what nobody wants, so the disagreement surfaces with both
footnotes rather than being resolved by the machine.

### A factor in the header

Excess properties are printed scaled, because the values are small:
`V_m^E (×10⁶ m³·mol⁻¹)` over a column of `-0.1234`. The factor is declared, not
folded into the numbers:

```yaml
columns:
  "VmE": {role: output, quantity: excess_molar_volume, unit: m3/mol, scale: 1e-6}
```

`scale` is what the printed cell is multiplied by to reach `unit` — so a header
reading ×10⁶ takes `1e-6`, the inverse. It applies to the column's per-row
uncertainty too, which is printed at the same scale, but not to an entry in
`uncertainties:`, which is written in `unit` directly.

The multiplication runs in decimal. In binary `-0.1234 * 1e-6` is
`-1.2339999999999998e-07`, which would put sixteen digits into a document that
reported four. The round-trip check knows about the declared factors, so the
printed digits are not read as invented — which does mean a `scale` applied to
the wrong column is not something it can see.

### How the sample was made

A formulation table often prints how a sample was prepared next to what it is
made of — the temperature it was stirred at until it turned liquid. That is not
measured *on* the sample, so it does not belong on an axis; calling it a melting
point would be a reading the paper never made:

```yaml
columns:
  "T_F / Cel": {role: preparation, field: temperature, unit: Cel}
```

The value lands in that series' `Preparation`. Available fields are
`temperature`, `waterContent` (both need a `unit`), `method`, `description`,
`atmosphere`, `dryingProcedure` and `purityControl`. One series is one sample,
so its rows must agree about how it was made; rows that disagree are refused,
because that means the grouping is wrong rather than that one row wins.

### The solvent as used (MIDES)

MIDES (Minimum Information for DES Experiments) asks what the solvent *was*
when it was measured: which lots it was mixed from, how much of each, when,
how it was stored, and its water content at use. A table rarely prints this;
it is stated once in the mapping, and the rows only say which batch they were
measured on:

```yaml
compounds:
  chcl:
    role: hba
    lot:
      - {source: commercial, supplier: "Example Chemicals", productNumber: EX-1001,
         lotNumber: L-24-0317,
         step: [{purity: 98.0, purityBasis: mass_fraction, analysisMethod: ["Stated by supplier"]},
                {purificationMethod: ["Dried by vacuum heating"], waterMassPercent: 0.05,
                 analysisMethod: ["Karl Fischer titration"]}]}
methods:
  karl_fischer: {name: "Coulometric Karl Fischer titration"}
  rheometer: {name: "Rotational rheometer",
              parameter: [{name: shearRate, numericValue: 100, unit: /s}]}
samples:
  glyceline_b1:
    preparedAt: "2026-03-02T09:00"
    preparation:
      method: heating and stirring
      temperature: 80
      temperatureUnit: Cel
      weighing: {chcl: {mass: 13.962, unit: g, balanceResolution: 0.0001}, ...}
      nominalComposition: {ratio: {chcl: 1, glycerol: 2}, type: mass_fraction, entry: {water: 0.2}}
      waterContentMethod: karl_fischer
  glyceline_b1_c1: {derivedFrom: glyceline_b1, reuseCycle: 1, recoveredFraction: 0.91, ...}
storage: {container: "glass vial, PTFE cap", atmosphere: N2, temperature: 25,
          temperatureUnit: Cel, lightExposure: dark, waterContentMethod: karl_fischer,
          stabilityObservation: "clear liquid"}
water_basis: water_included     # the mole fractions hold the water as measured;
                                # a blank water cell is then refused, not read as dry
series: {phase: liquid}
columns:
  batch: {role: sample}
  "age / d": {role: storage, field: duration, unit: d}
  "water at use / %": {role: storage, field: waterContent, unit: "%"}
  "eta / mPa s": {role: output, quantity: viscosity, unit: mPa.s, method: rheometer}
```

- `nominalComposition` is what the batch was made to be (1:2, plus 20 wt% of
  water); the composition columns say what it was when measured.
- Rows on different batches are different series, as rows of different
  compositions are; several series may stand on one batch (measured at two
  ages, say) and then share one `Sample`.
- A sample's lots default to the only lot of each compound in its
  composition; a compound with several lots must be named in
  `preparation.sourceLot`. Weighed masses are given per compound.
- Storage is per series: the `storage` block holds what is the same for all,
  `storage` columns what differs (age, water content at use).
- One batch stored differently — longer, in an open or a closed vessel, in the
  fridge — is one `Sample` in several series. `duration`, `container`,
  `atmosphere`, `temperature` and `lightExposure` columns tell the states
  apart by themselves; a blank beside several states is an error. Within a
  series the rows must agree on the water content and the observation.
- A sample that could not be measured keeps its row: leave the value blank
  and give the `phase` (`crystallized`, `precipitated`, …). It is stored as an
  attempted measurement. What has no phase of its own ("dead") goes into a
  `stabilityObservation` column. Rows that state neither are left out, with a
  warning that names them.
- The complete example is `scripts/make_mides_example.py`, which builds
  `examples/mides_reference_glyceline.json` from a mapping like this one, and
  `fairfluids validate … --profile mides` checks the result.

For a lab that fills in a template instead, `fairfluids template … --mides`
adds the sheets `lots` (one row per lot) and `samples` (one row per batch,
with the weighed masses), a `sampleID`, the storage columns and a `phase` on
`data`, and the storage, water-method, phase, pressure and composition-uncertainty fields
on `metadata`. Reading it back needs no mapping file, as for any template.

### What the printed page did to the table

A parsed table carries the page with it. Three artifacts are common enough to
have a remedy:

```yaml
layout:
  header_row: 1            # the caption landed in row 0
  fill_down: [DES, HBD]    # cells merged down the page arrive blank
```

`header_row` names the row of the file that holds the column names and drops
what sits above it. `fill_down` continues a column's value into the blank cells
beneath it, which is how a vertically merged cell arrives.

A third artifact is the label written across a row of the body, which is how
most thermophysical tables name their systems:

```
TB: P2 (x1) + Water (x2)
0.0000   1.0976
0.1000   1.1234
TB: P4 (x1) + Water (x2)
0.0000   1.0976
```

`fill_down` cannot reach that — the label is a row, not a blank cell — and
without it every block collapses into one, because the rows that tell them
apart read as data:

```yaml
layout:
  group_from_rows: {column: system, when: "^TB:"}
series:
  key: [system]
```

The label is lifted into a column of its own, which can then be a `series_key`
or the source of the component names. The expression is declared rather than
inferred: a row with one filled cell is just as likely to be a measurement the
paper did not take. Data appearing before the first heading is **refused**,
because assigning it to no group would quietly make a nameless extra sample.

Both must be declared. Guessing the header row would be a reading, and filling
cells automatically would invent data exactly where it costs most — so naming a
column with role `input`, `output`, `uncertainty` or `composition` in
`fill_down` is **refused**: a blank measurement cell means the paper reports no
value there, and repeating the one above would fabricate a number that the
round-trip check would then confirm, since it does occur in a parsed cell.

### A footnote marker is provenance, not decoration

A parser renders `1.185<sup>b)</sup>` as `1.185 ^ b )`, which reads as missing
and loses the whole column. The obvious remedy is to strip the marker — and on
the first real table that was tried, footnote (b) read *"Data were taken from
our previous study for comparison."* Stripping it filed another paper's
measurement under this one, and no check could have caught it: the number
genuinely does sit in a parsed cell, so the round trip confirms it.

So each marker has to be declared, per table:

```yaml
footnotes:
  a: keep   # "Including 29 wt.% H2O added during the preparation"
  b: drop   # "Data were taken from our previous study for comparison"
```

`keep` strips the marker and uses the value. `drop` treats the cell as empty,
so the foreign value never enters the document — per cell, not per row, since a
table may take one column from the literature and measure the rest itself. An
undeclared marker **stops the ingest** and names the marker, column and row,
because its meaning exists nowhere except in the footnote a person has to read.

A marker is only recognised where it cannot be anything else: directly after a
digit, and either superscripted or bracketed. `1.24 ^ 2` is an exponent, and
the final `l` of `ChCl` is part of a name.

## Mixtures of any order

Nothing in the engine is binary-specific. A mixture has as many
`mole_fraction(...)` columns as it has components, and rows are grouped into
samples by the whole composition tuple:

```bash
fairfluids template -p density,viscosity -c chcl,glycerol,water -o des.xlsx
```

| mole_fraction(chcl) | mole_fraction(glycerol) | mole_fraction(water) | temperature [K] | density [kg/m3] |
|---|---|---|---|---|
| 0.25 | 0.50 | 0.25 | 293.15 | 1190.0 |
| 0.25 | 0.50 | 0.25 | 303.15 | 1184.0 |
| 0.20 | 0.40 | 0.40 | 293.15 | 1170.0 |

gives two `Series` — the 1:2 ChCl/glycerol eutectic at two water contents — each
with its full ternary composition fixed in `condition`.

## How rows become Series

A `Series` is **one physical sample** (design principle 3), so this is a
modelling decision, not a formatting one:

- Rows that differ in **composition** were measured on different preparations →
  one `Series` each, with the composition fixed in `condition`.
- A **`series_key`** column splits further, which is how replicate preparations
  of the same composition stay apart.
- A **`sample`** column splits by prepared batch, and links each series to its
  `Sample`: rows on different batches are different samples.
- `series: {in_situ: true}` is the exception: one sample whose composition was
  changed in place (a titration). Then composition becomes an input dimension of
  a single `Series`, as the schema prescribes for that case.

## Provenance

Every ingested document carries `Curation` with
`extractionMethod: programmatic`, the tool and version, the SHA-256 of the source
file, and `reviewStatus: unreviewed`.

## From Python

```python
from fairfluids.ingest.tabular import from_table, scaffold_spec, write_template

doc, report = from_table("study.xlsx")              # filled template
doc, report = from_table("legacy.csv", "map.yaml")  # explicit mapping
doc, report = from_table(dataframe, spec_dict)      # in memory

spec, notes = scaffold_spec("legacy.csv")           # draft + what was guessed
```

`from_table` validates and raises on ERROR by default; pass `strict=False` to
get the document and the report instead.

## Reproducibility

Re-ingesting the same table gives a byte-identical document, `@id`s included, so
two revisions can be diffed and a document can be hashed for provenance.

The generated schema mints every `@id` from a random UUID, which would make that
impossible; `core.identity` replaces them, after the objects exist, with the
object's address in the document:

```
fairfluids:Compound/water
fairfluids:DataPoint/dataset/series_1/s1_p1
```

An object the schema gives no identifier — `Curation`, `Uncertainty` — is
addressed by a short hash of its content instead. Every ingest path stamps its
document on the way out; `fairfluids.core.canonical_ids(dumped)` re-stamps one
whose identifiers were rewritten after serialising.
