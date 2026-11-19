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

MinerU passes table cells through a formula recogniser, which returns LaTeX even
for ordinary numbers: `416.0 ± 2.4` arrives as `$4 1 6 . 0 \pm 2 . 4$`. That is
decoded back to text at parse time, since otherwise the column reads as entirely
missing. Digits are only rejoined **inside** `$…$`, where whitespace separates
LaTeX tokens and carries no meaning; outside it a space between two numbers
separates two numbers, and closing that gap would invent a value.

Cells that print a value with its uncertainty are split by the engine when the
mapping declares `inline_uncertainty: true` — see
[`tabular-ingest.md`](tabular-ingest.md). Both numbers still come from the cell.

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
mapping *declares* against the header they claim to read, a check that every
mapping still names a table of a registered file, anchor re-verification against
the file each quote was found in, and offline compound-identity checks (CAS check
digit, InChIKey shape, formula vs. molecular weight).

Those identity checks establish internal agreement, which is all a machine can
do on its own: `67-48-2` fails its check digit and is caught, while glycerol's
`56-81-5` written on choline chloride is a perfectly valid number and is not.
`build_document(online=true)` closes that gap by looking each compound up at
PubChem and comparing the record — formula, InChIKey, molecular weight, and the
CAS against every registry number PubChem lists for the substance. It is opt-in
because it needs the network, and a compound PubChem does not know is reported
as a note rather than a failure: the mixtures this corpus is about routinely
have no PubChem record, and failing them would make the check unusable.

**5. Review status: machines reach `auto_validated`, only people reach
`human_reviewed`.** Everything is written with `extractionMethod:
llm_extracted` and starts as `reviewStatus: unreviewed`. Confirming a fragment
is a separate, second-pass decision; disagreement marks it rejected and keeps
the record rather than reconciling it silently. When every fragment is
confirmed *and* the whole check suite passes, the build raises the status to
`auto_validated` — the graph store's default loading threshold — and writes
the verdict with a hash of the check results into `curation.description`.
The second pass is run by a model too, so it never stands in for a person.

What none of this catches: a mapping that reads the right cells under the wrong
name — density declared as viscosity. No numeric check can. That is what human
review is for, and why `human_reviewed` is never set automatically.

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
    "fairfluids-ff2": {
      "command": "/path/to/FF2/.venv/bin/python",
      "args": ["-m", "fairfluids.mcp"],
      "env": { "FAIRFLUIDS_MCP_WORKSPACE": "/path/to/FF2/workspaces" }
    }
  }
}
```

Use the venv's interpreter by absolute path: an MCP client does not necessarily
have the virtualenv's `bin` on `PATH`, and the server has to find the same
install that `fairfluids` and MinerU live in.

The name is deliberately not `fairfluids-pdf` — the predecessor repository
registers a server under that name, and two servers sharing one name leaves no
way to tell which answered. Check with `list_sources`: the tool exists here and
not in the predecessor, which also calls its assemble step `build_fairfluids`
rather than `build_document`.

To verify the server runs before wiring it up:

```bash
python -c "import asyncio; from fairfluids.mcp.server import mcp; \
           print(len(asyncio.run(mcp.list_tools())), 'tools')"    # -> 24 tools
```

`FAIRFLUIDS_MINERU_BIN` overrides the MinerU executable if it is not next to the
interpreter or on `PATH`.

## The workflow

| tool | what it does |
|---|---|
| `ingest_pdf` | MinerU parses the PDF into markdown + one CSV per table (`pdf_base64` if the file is not on this machine) |
| `find_pdf` | search this host for a PDF by filename fragment, title word or year |
| `ingest_doi` | fetch an *open-access* paper by DOI (Crossref + Unpaywall); closed articles stay local |
| `ingest_table_file` | register a CSV or Excel file as tables, without MinerU |
| `register_parsed` | same, from a MinerU content list produced elsewhere |
| `list_sources` / `drop_source` | which files this paper is made of |
| `mark_source_no_data` | record that a file holds nothing to ingest, and why |
| `list_tables` / `describe_table` | inspect a table with its caption and surrounding prose |
| `read_source` / `find_in_source` | read the parsed text, to copy a quote exactly |
| `merge_tables` | join the pieces of a table the page broke across several |
| `map_table` | say what the columns mean; reports what the mapping produces (`commit=false` for a dry run) |
| `copy_mapping` | reuse a mapping on a table laid out the same way |
| `resolve_compound` | fetch a compound's identifiers from PubChem, before writing them down |
| `fetch_citation` | fetch a paper's citation from Crossref, by DOI |
| `register_extraction` | record one fact + its verbatim quote |
| `verify_extraction` | second-pass confirm or reject a fact |
| `build_document` | assemble, run every check, write the document (`online=true` also confirms the compounds at PubChem) |
| `read_document` | read the document back, with what changed since the build before |
| `workspace_status` | what is done, what is missing; with no argument, one line per paper |
| `drop_workspace` | delete a whole paper's workspace |

### A paper is usually two files

The article carries the citation, the compounds and the methods; the supporting
information usually carries the measurement tables. They are one paper, so they
go in **one workspace** under different source ids:

```python
ingest_pdf("paper.pdf",    name="wang2024")                    # -> source "paper"
ingest_pdf("paper_si.pdf", name="wang2024", source="si")       # -> source "si"
```

One citation, one set of compounds, one document — while each file keeps its own
parsed text, its own tables and its own content hash. Table ids are prefixed
with their source (`paper_t1`, `si_t1`), so two files can both have a "Table 1".

Quotes are searched across every registered file and the fragment records **which
one** it was found in, so a method stated in the SI is attributed to the SI. Each
dataset carries the hash of the file *its* numbers came from — `Curation` is
overridable per DataSet for exactly this reason, since one string cannot honestly
stand for two artifacts.

Registering a second file without naming its slot is **refused**, and re-parsing
a source drops the mappings written against it. Both refusals exist because the
alternative is silent: a mapping written for the article's Table 1 that now
describes the SI's Table S1 reads the right cells under the wrong name, and the
round trip cannot see it — the values really are in a parsed cell.

If `workspace_status` lists a source with tables but none mapped, that is usually
the SI, and usually where the measurements are.

Sometimes it is not. A supporting information may hold only figures, or a single
table comparing this work against the literature — rows of other people's
numbers with a `Ref` column. Those belong to the papers they cite, not to this
one, and taking them would file foreign measurements under this citation while
duplicating this paper's own values at the lower precision a comparison table
prints. There is nothing to map, so say so once:

```python
mark_source_no_data("nowacki2025", "si",
                    "Table S1 compares this work against the literature; "
                    "the three 'This work' rows are rounded copies of Table 2.")
```

The reason is required and stays with the source. Marking a file that *has*
mappings is refused, and mapping a file already marked is reported by the
`sources` check — the two statements contradict each other, and a workspace
should not hold both quietly.

### What a sample *is*, when the paper says it elsewhere

A measurement table names its samples and leaves it at that: "BETCl⁻:GLY,
1.2533 g/cm³". Which compounds that is, and at which ratio, sits in a
formulation table pages earlier. Join the two and let code do the arithmetic:

```json
{
  "lookup": {"table": "paper_t1", "on": "NADES",
             "columns": ["HBA", "HBD", "Molar ratio (HBA: HBD)"]},
  "compound_names": {"Betaine hydrochloride": "betcl",
                     "Glycerol (propane-1,2,3- triol)": "gly"},
  "columns": {
    "Molar ratio (HBA: HBD)": {"role": "composition_ratio",
                               "component_columns": ["HBA", "HBD"]}
  }
}
```

`map_table` reports the mole fractions it derived, per series, so the conversion
is reviewed rather than trusted. See [`tabular-ingest.md`](tabular-ingest.md)
for the rules the join refuses to bend.

### The page furniture holds the citation

MinerU sorts a page into blocks, and peels the running head, the footer and the
page footnotes off the body as furniture. That is exactly where a paper says
what it *is*: the head carries the DOI, the footer the journal, year, volume and
article number, the footnotes the affiliations and the dates. Dropping those
blocks left a citation fragment with nothing to anchor to — `find_in_source`
could not find the paper's own DOI anywhere in its own parsed text.

They are kept, deduplicated, under a `## Document metadata` heading at the end:
a running head repeats on every page, and eight copies only dilute the text.
Reference lists (a `list` block, whose text sits in `list_items`, not `text`)
and figure captions (a `chart` block) were being dropped the same way, and are
now kept in place.

### Getting the file in

The server reads files on the machine it runs on. An agent in a sandbox does
not share that disk, which is why `ingest_pdf("/mnt/user-data/uploads/…")`
returns a structured miss (host, cwd, nearby files) rather than a bare "not
found". Three other ways in:

- `find_pdf("sharma 2022")` searches `FAIRFLUIDS_PDF_ROOTS` (cwd, `~/Downloads`,
  `~/Zotero/storage`, `./papers` by default) and returns paths as this host sees
  them.
- `ingest_pdf(pdf_base64=…)` writes the bytes here and parses that, for an agent
  that can see the file but cannot name a path on the server.
- `ingest_doi("10.1016/…")` asks Crossref for the citation and Unpaywall for a
  free PDF. Publisher pages are never scraped: a closed article has to be
  brought in as a local file. This is the one ingest path that leaves the
  machine — `ingest_pdf` still promises that nothing does.

Supporting information that arrives as `.xlsx` or `.csv` goes through
`ingest_table_file`, not MinerU: the file already is a table.

### Word supporting information

MinerU reads PDFs, and `ingest_pdf` refuses anything else rather than failing
obscurely. If a `.docx` supplement holds real Word tables, `pandoc file.docx -t
markdown` keeps them *as tables* — better than rendering to PDF and recognising
the layout again, which throws away structure the file already has. Check first
whether there is anything tabular in it at all: Elsevier `mmc*.docx` supplements
are frequently figures only.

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
declared fractions are typed by a model, which is why `check_declared_values`
holds them against the header text.

They are not the only typed numbers. A pressure held for the whole table
(`constants`), a composition stated in a caption (`composition`) and a
footnote's uncertainty (`uncertainties`) are typed too, so each carries a
`quote`. The check requires three things of every one of them: the quote is
there, the quote is found in the paper, and the number is printed in the quote
(compared as a number, so `5e-5` matches "5 × 10⁻⁵"; a composition may state
the complement instead). A fact recorded with `register_extraction` is held to
the same rule: every number in its payload must stand in its quote, or it is
not stored.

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
  sources.json              one entry per parsed file, in order; the first is primary
  parsed/paper/markdown.md  the parsed text — what quotes are checked against
  parsed/paper/tables.json  table blocks: caption, page, cells
  parsed/si/markdown.md     the supporting information, kept separate
  tables/paper_t1.csv       one parsed table, as the mapping engine reads it
  mappings/paper_t1.yaml    a TableSpec
  fragments/*.json          one extracted fact + its anchor (incl. which file) + review state
  document.json             the assembled document
  report.json               the check results
```

You can stop after "compounds + citation" and resume next week. Nothing is held
in the server process.

## Without MinerU, and without an LLM

The pipeline is an ordinary importable module, so it can be scripted and tested
end to end:

```python
from fairfluids.mcp import pipeline as p

p.register_parsed("paper_content_list.json", name="demo")                 # any MinerU output
p.register_parsed("si_content_list.json", name="demo", source="si")
p.map_table("demo", "paper_t1", spec)
p.register_extraction("demo", "method", {...}, quote="...")
result = p.build_document("demo")
assert result["checks_passed"]
```

`tests/test_mcp_pipeline.py` drives exactly this against a stand-in content
list, which is how the guard rails are tested: paraphrase, altered number,
invented sentence, mistyped header reading, fabricated value.
`tests/test_mcp_sources.py` covers the two-file case, including the regression
that motivated it — registering an SI must not leave the article's mapping
pointing at the SI's table.

## Not done yet

A **gold evaluation set** — hand-annotated papers with reference documents, and
field-level precision/recall in CI — is not built. It needs real papers with
known-correct answers, which is a curation task rather than a coding one. The
harness would sit naturally next to `tests/test_mcp_pipeline.py`.
