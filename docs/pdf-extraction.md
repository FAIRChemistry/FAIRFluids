# PDF → FAIRFluids

Extracting a paper is LLM-assisted, but the parts that must not be guessed are
not left to a model. The division of labour is the whole design:

- **the model decides meaning** — which table holds measurements, what a column
  is, what `x1 = 0.25` in a header means, which sentence states the instrument;
- **code moves the data** — MinerU parses tables into cells, the tabular engine
  reads them, the validator gates the result.

A measurement is never retyped by a model, and a fact that cannot be pointed at
in the source is not recorded.

## Why it is built this way

Better prompting does not make extraction trustworthy. Five things do, and each
is a place where the pipeline says *no* rather than producing something
plausible:

**1. Layout parsing first.** MinerU turns tables into cells before any model
sees them. The model writes a mapping; the engine reads the cells. This removes
the dominant failure mode of PDF extraction — a digit transposed, a row drifting,
a gap filled in.

**2. Verbatim anchors.** Every non-tabular fact must come with a quote from the
paper, which the server checks against the parsed text before storing anything.
Matching tolerates what a PDF parser mangles (whitespace, ligatures, hyphens
across line breaks) and nothing else. In particular **the numbers in a quote
must be identical** — a quote with one falsified digit still reads at ~98%
similarity, so similarity alone would wave it through.

**3. Typed submissions.** A fragment is validated against its kind at the tool
boundary, so a malformed extraction fails loudly instead of half-landing in a
document.

**4. Deterministic checks after assembly.** The validator, a numeric round trip
of every measured value against the parsed cells, a check of the coordinates the
mapping *declares* against the header they claim to read, anchor
re-verification, and offline compound-identity checks (CAS check digit, InChIKey
shape, formula vs. molecular weight).

**5. Review status that only a human moves.** Everything is written with
`reviewStatus: unreviewed` and `extractionMethod: llm_extracted`. Confirming a
fragment is a separate, second-pass decision; disagreement marks it rejected and
keeps the record rather than reconciling it silently.

What none of this catches: a mapping that reads the right cells under the wrong
name — density declared as viscosity. No numeric check can. That is what human
review is for, and why nothing is promoted automatically.

## Setup

```bash
pip install -e ".[mcp]"
pip install "mineru[core]"     # separate: large, and optional (see below)
```

Register the server with your MCP client — for Claude Code, a `.mcp.json` in the
project root:

```json
{
  "mcpServers": {
    "fairfluids-pdf": {
      "command": "/path/to/FF2/.venv/bin/python",
      "args": ["-m", "fairfluids.mcp"],
      "env": { "FAIRFLUIDS_MCP_WORKSPACE": "/path/to/FF2/workspaces" }
    }
  }
}
```

`FAIRFLUIDS_MINERU_BIN` overrides the MinerU executable if it is not next to the
interpreter or on `PATH`.

## The workflow

| tool | what it does |
|---|---|
| `ingest_pdf` | MinerU parses the PDF into markdown + one CSV per table |
| `register_parsed` | same, from a MinerU content list produced elsewhere |
| `list_tables` / `describe_table` | inspect a table with its caption and surrounding prose |
| `read_source` / `find_in_source` | read the parsed text, to copy a quote exactly |
| `map_table` | say what the columns mean; reports what the mapping produces |
| `register_extraction` | record one fact + its verbatim quote |
| `verify_extraction` | second-pass confirm or reject a fact |
| `build_document` | assemble, run every check, write the document |
| `workspace_status` | what is done, what is missing |

### Mapping a published table

Publication tables are usually *wide*: one column per composition, with the
coordinate in the header rather than in a cell.

```
T / K     x1 = 0.25   x1 = 0.20
293.15    1.1902      1.1703
303.15    1.1841      1.1642
```

Reading `x1 = 0.25` is a judgement, so it is declared once and applied by code:

```json
{
  "reshape": {
    "id_columns": ["T / K"],
    "value_column": "density",
    "columns": {
      "x1 = 0.25": {"mole_fraction(chcl)": 0.25, "mole_fraction(glycerol)": 0.75},
      "x1 = 0.20": {"mole_fraction(chcl)": 0.20, "mole_fraction(glycerol)": 0.80}
    }
  },
  "columns": {
    "T / K":   {"role": "input",  "quantity": "temperature", "unit": "K"},
    "density": {"role": "output", "quantity": "density", "unit": "g/cm3"},
    "mole_fraction(chcl)":     {"role": "composition", "quantity": "mole_fraction",
                                "compound": "chcl"},
    "mole_fraction(glycerol)": {"role": "composition", "quantity": "mole_fraction",
                                "compound": "glycerol"}
  }
}
```

That yields two `Series` — two prepared mixtures, three temperatures each. The
declared fractions are the only numbers a model types anywhere in this pipeline,
which is why `check_declared_values` holds them against the header text.

### Recording a fact

```python
register_extraction(
    name="jced_demo",
    kind="method",
    payload={"type": "experimental", "name": "Anton Paar DMA 4500 M"},
    quote="Densities were measured with an Anton Paar DMA 4500 M vibrating-tube densimeter",
    page=3,
)
```

Kinds: `citation`, `compound`, `method`, `preparation`, `purity`, `storage`,
`system`, `external_reference`.

If the quote is not in the paper, nothing is stored and the reason comes back —
including what the source actually says at the closest match.

## The workspace

One directory per paper, all plain files, resumable and diffable:

```
<root>/<slug>/
  source.json          where the PDF came from, and its sha256
  parsed/markdown.md   the parsed text — what quotes are checked against
  parsed/tables.json   table blocks: caption, page, cells
  tables/t1.csv        one parsed table, as the mapping engine reads it
  mappings/t1.yaml     a TableSpec
  fragments/*.json     one extracted fact + its anchor + its review state
  document.json        the assembled document
  report.json          the check results
```

You can stop after "compounds + citation" and resume next week. Nothing is held
in the server process.

## Without MinerU, and without an LLM

The pipeline is an ordinary importable module, so it can be scripted and tested
end to end:

```python
from fairfluids.mcp import pipeline as p

p.register_parsed("paper_content_list.json", name="demo")   # any MinerU output
p.map_table("demo", "t1", spec)
p.register_extraction("demo", "method", {...}, quote="...")
result = p.build_document("demo")
assert result["checks_passed"]
```

`tests/test_mcp_pipeline.py` drives exactly this against a stand-in content
list, which is how the guard rails are tested: paraphrase, altered number,
invented sentence, mistyped header reading, fabricated value.

## Not done yet

A **gold evaluation set** — hand-annotated papers with reference documents, and
field-level precision/recall in CI — is not built. It needs real papers with
known-correct answers, which is a curation task rather than a coding one. The
harness would sit naturally next to `tests/test_mcp_pipeline.py`.
