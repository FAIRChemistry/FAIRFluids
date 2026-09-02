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
| `composition` | one component's fraction; several make up a mixture |
| `composition_ratio` | a molar ratio ("1:8"), converted to mole fractions in code |
| `uncertainty` | the standard uncertainty of another column |
| `series_key` | a sample label — distinct values are distinct samples |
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

## Known limitation

Re-ingesting the same table gives the same document *content*, but not the same
bytes: the schema fills every object's JSON-LD `@id` with a random UUID, so two
runs differ in those fields alone. Compare documents with the `@id` keys
stripped.
