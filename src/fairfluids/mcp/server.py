"""The FAIRFluids PDF-extraction MCP server.

Exposes the workflow in :mod:`fairfluids.mcp.pipeline` as tools, so a model can
drive it from natural language while the parts that must not be guessed stay in
code. The division of labour is the whole design:

* **the model decides meaning** — which table holds measurements, what a column
  is, what "x1 = 0.25" in a header means, which sentence states the instrument;
* **code moves the data** — MinerU parses the tables, the tabular engine reads
  the cells, the validator gates the result.

A value is never typed by the model. Every non-tabular fact must come with a
verbatim quote that the server checks against the parsed text before storing it.

Run with ``python -m fairfluids.mcp`` (stdio transport).
"""

from __future__ import annotations

import inspect
from typing import Optional

from . import pipeline

# `FastMCP` became `MCPServer` in mcp 2.0. The decorator and `run()` surfaces
# used here are identical, so both are supported rather than pinning one: the
# server is meant to be installed next to whatever the user already has.
try:
    from mcp.server.mcpserver import MCPServer as _Server  # mcp >= 2
except ImportError:  # pragma: no cover - depends on the install
    try:
        from mcp.server.fastmcp import FastMCP as _Server  # mcp 1.x
    except ImportError as exc:
        raise ImportError(
            "The MCP server needs the `mcp` package. Install with: "
            "pip install 'fairfluids[mcp]'"
        ) from exc


def _version() -> str:
    import fairfluids

    return fairfluids.__version__


# The version reaches `serverInfo`, so a client can tell which build answered.
# It is an mcp >= 2 argument; FastMCP 1.x derives its own and swallows unknown
# keywords as settings, so pass it only where the constructor names it.
_settings = {}
if "version" in inspect.signature(_Server).parameters:
    _settings["version"] = _version()

mcp = _Server("fairfluids-pdf", **_settings)


@mcp.tool()
def ingest_pdf(
    pdf_path: Optional[str] = None,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    pdf_base64: Optional[str] = None,
    wait_seconds: float = 20,
) -> dict:
    """Parse a PDF into a workspace with MinerU. Start here.

    Runs locally — nothing leaves the machine. Produces the markdown that all
    later quotes are checked against, and one CSV per detected table.

    **Parsing runs as a background job.** MinerU needs about 5 s per page on a
    CPU, longer than a tool call may last. This call waits up to
    ``wait_seconds``: a parse finished by then returns its tables right here;
    a longer one returns ``state: running`` and a ``job_id``. The parse keeps
    going on its own — call ``job_status`` until it reports ``succeeded``; do
    not call ``ingest_pdf`` again for the same file.

    **A paper is often two files.** The article carries the methods, compounds
    and citation; the supporting information usually carries the measurement
    tables. Put both in the *same* workspace under different ``source`` ids, so
    they share one citation and one set of compounds while each keeps its own
    text, tables and content hash::

        ingest_pdf("paper.pdf",  name="wang2024")                 # -> source "paper"
        ingest_pdf("paper_si.pdf", name="wang2024", source="si")  # -> source "si"

    Table ids are prefixed with their source (``si_t1``), so the two files
    cannot collide.

    If the file is not on this machine, pass ``pdf_base64`` instead of a path —
    the server writes it here and parses that. Or call ``find_pdf`` /
    ``ingest_doi``.

    Args:
        pdf_path: Path to the PDF on the machine running the server.
        name: Workspace name; defaults to the file stem. Use the *same* name for
            an article and its supporting information.
        source: Slot for this file. Defaults to ``paper`` for the first file in
            a workspace; required for any further file.
        label: Human description, e.g. "supporting information".
        replace: Re-parse an already-registered source. Its mappings are dropped,
            since a re-parse may move the columns they name.
        pdf_base64: The PDF's bytes, when the agent cannot see the server's disk.
        wait_seconds: How long to wait for the parse before returning a job id.
    """
    return pipeline.ingest_pdf(
        pdf_path, name=name, source=source, label=label, replace=replace,
        pdf_base64=pdf_base64, background=True, wait_seconds=wait_seconds,
    )


@mcp.tool()
def find_pdf(query: str, max_results: int = 20) -> dict:
    """Search this machine for a PDF by filename fragment, title word or year.

    The server and the agent do not share a filesystem. A path the agent types
    is a path on the *server*, and a missing-file error cannot tell the two
    apart. This looks in ``FAIRFLUIDS_PDF_ROOTS`` (cwd, ~/Downloads,
    ~/Zotero/storage, ./papers by default) and returns paths as this host sees
    them.

    Args:
        query: e.g. ``"sharma 2022"`` or a DOI suffix.
        max_results: Cap on hits returned.
    """
    return pipeline.find_pdf(query, max_results=max_results)


@mcp.tool()
def ingest_doi(
    doi: str,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    wait_seconds: float = 20,
) -> dict:
    """Fetch an open-access paper by DOI and ingest it. Needs the network.

    Asks Crossref for the citation and Unpaywall for a free PDF. Publisher
    pages are never scraped: a closed article has to be brought in as a local
    file. This is the one ingest path that leaves the machine — ``ingest_pdf``
    still promises that nothing does.

    Args:
        doi: e.g. ``10.1016/j.molliq.2022.120278``.
        name: Workspace name; defaults to the paper's title.
        source: Slot for this file; same semantics as ``ingest_pdf``.
        label: Human description.
        replace: Re-parse an already-registered source.
        wait_seconds: How long to wait for the parse before returning a job id;
            the parse runs as a background job, as in ``ingest_pdf``.
    """
    return pipeline.ingest_doi(
        doi, name=name, source=source, label=label, replace=replace,
        background=True, wait_seconds=wait_seconds,
    )


@mcp.tool()
def job_status(name: str, job_id: Optional[str] = None) -> dict:
    """Follow a background parse started by ``ingest_pdf`` or ``ingest_doi``.

    Returns ``state`` (``queued``, ``running``, ``succeeded``, ``failed``,
    ``cancelled``), the elapsed time and the tail of the log. Once it has
    succeeded, the result is the same as a quick ``ingest_pdf`` would have
    returned — the tables are in the workspace. A worker that died (killed,
    out of memory, machine restarted) is reported as ``failed``.

    Without ``job_id``, lists every job of the workspace.
    """
    return pipeline.job_status(name, job_id)


@mcp.tool()
def cancel_job(name: str, job_id: str) -> dict:
    """Stop a background parse, MinerU included. Nothing from it is stored."""
    return pipeline.cancel_job(name, job_id)


@mcp.tool()
def ingest_table_file(
    path: str,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
) -> dict:
    """Register a CSV or Excel file as tables, without MinerU.

    Supporting information arrives as ``.xlsx`` more and more. Each sheet
    becomes one table; ``map_table`` then describes it the same way it
    describes a parsed PDF table.

    Args:
        path: Path to a ``.csv``, ``.tsv`` or ``.xlsx`` on this machine.
        name: Workspace name; defaults to the file stem.
        source: Slot for this file; use ``si`` for a spreadsheet supplement.
        label: Human description.
        replace: Re-read an already-registered source.
    """
    return pipeline.ingest_table_file(
        path, name=name, source=source, label=label, replace=replace
    )


@mcp.tool()
def register_parsed(
    content_list_path: str,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
    pdf_path: Optional[str] = None,
) -> dict:
    """Register a MinerU ``*_content_list.json`` produced elsewhere.

    Use instead of :func:`ingest_pdf` when MinerU was run separately or its
    output is cached. Same ``source`` semantics. Pass ``pdf_path`` (the PDF the
    list was made from) so the tables are checked against its text layer, as
    after ``ingest_pdf``; without it they stay unverified.
    """
    return pipeline.register_parsed(
        content_list_path, name=name, source=source, label=label, replace=replace,
        pdf_path=pdf_path,
    )


@mcp.tool()
def list_sources(name: str) -> dict:
    """The files a workspace was built from, and what each contributed.

    Check this when measurements seem to be missing: they are frequently only
    in the supporting information, which may not have been registered yet.
    """
    return pipeline.list_sources(name)


@mcp.tool()
def mark_source_no_data(name: str, source: str, reason: Optional[str] = None) -> dict:
    """Record that a parsed file holds nothing to ingest, and why.

    Use it when a file has been read and found to carry no measurements of this
    paper's own — a supporting information that only compares the work against
    the literature, or one that is all figures. The workspace then stops
    reporting it as unmapped. State the reason; without one there is no way to
    tell the file apart from one nobody opened. Pass no reason to undo.
    """
    return pipeline.mark_source_no_data(name, source, reason)


@mcp.tool()
def drop_source(name: str, source: str) -> dict:
    """Remove one parsed file, together with its tables and mappings."""
    return pipeline.drop_source(name, source)


@mcp.tool()
def drop_workspace(name: str) -> dict:
    """Delete a whole paper's workspace: text, tables, mappings, fragments.

    Irreversible. Use it for a workspace created by a mistyped name — without
    it such a directory can only be removed outside the server.
    """
    return pipeline.drop_workspace(name)


@mcp.tool()
def workspace_status(name: Optional[str] = None) -> dict:
    """What is done and what is still missing for a paper.

    Call it with no name to list workspaces. The ``todo`` list is the shortest
    path to a complete document.
    """
    return pipeline.workspace_status(name)


@mcp.tool()
def list_tables(name: str, source: Optional[str] = None) -> dict:
    """List the parsed tables of a workspace, and which are already mapped.

    Covers every registered file unless ``source`` narrows it to one. Table ids
    carry their source as a prefix (``paper_t1``, ``si_t1``).
    """
    return pipeline.list_tables(name, source=source)


@mcp.tool()
def describe_table(name: str, table_id: str, max_rows: int = 20) -> dict:
    """Show a table's caption, header, first rows and surrounding text.

    Read this before writing a mapping: the units are often defined in the
    prose around the table rather than in the header.
    """
    return pipeline.describe_table(name, table_id, max_rows=max_rows)


@mcp.tool()
def read_source(
    name: str, source: Optional[str] = None, start: int = 0, length: int = 4000
) -> dict:
    """Read a slice of one parsed file — the exact wording quotes must match.

    Defaults to the primary file; pass ``source="si"`` for the supporting
    information.
    """
    return pipeline.read_source(name, source=source, start=start, length=length)


@mcp.tool()
def find_in_source(name: str, query: str, source: Optional[str] = None) -> dict:
    """Find a phrase across the parsed files, to copy a quote exactly.

    Use this before :func:`register_extraction` when unsure of the wording: a
    quote that is not in the source is refused. Each hit names the file it is
    in, so the fact can be attributed to the article or its SI correctly.
    """
    return pipeline.find_in_source(name, query, source=source)


@mcp.tool()
def map_table(
    name: str, table_id: str, spec: dict, preview: int = 3, commit: bool = True
) -> dict:
    """Say what a table's columns mean; the engine reads the values.

    ``spec`` is a TableSpec (see ``docs/tabular-ingest.md``). Give the mapping
    only — never the measurements. The tool reports how many series and points
    the mapping produces so a wrong reading shows up immediately. Pass
    ``commit=false`` for a dry run that writes nothing.

    For a wide table, where the header encodes a coordinate ("x1 = 0.25"),
    declare a ``reshape`` naming what each column means; the melt is done in
    code::

        {
          "reshape": {
            "id_columns": ["T / K"],
            "value_column": "density",
            "columns": {
              "x1 = 0.25": {"mole_fraction(chcl)": 0.25,
                            "mole_fraction(glycerol)": 0.75}
            }
          },
          "columns": {
            "T / K":   {"role": "input",  "quantity": "temperature", "unit": "K"},
            "density": {"role": "output", "quantity": "density", "unit": "g/cm3"},
            "mole_fraction(chcl)": {"role": "composition",
                                    "quantity": "mole_fraction", "compound": "chcl"}
          }
        }

    When the coordinate instead heads a block of rows as a label on its own row
    ("T = 293.15 K"), declare a ``row_band``; the value is carried down to the
    rows below it and the label rows are dropped::

        {
          "row_band": {"column": "x _ 1", "pattern": "T = {value} K",
                       "into": "T_K"},
          "columns": {"T_K": {"role": "input", "quantity": "temperature",
                              "unit": "K"}}
        }

    A band row that also carries values in other columns is refused with those
    values listed — the parser merged two rows at a page break, and both the
    label and the measurements have to be kept.
    """
    return pipeline.map_table(name, table_id, spec, preview=preview, commit=commit)


@mcp.tool()
def list_mappings(name: str) -> dict:
    """Return the tables mapped so far."""
    return pipeline.list_mappings(name)


@mcp.tool()
def clear_mapping(name: str, table_id: str) -> dict:
    """Discard a table's mapping so it can be re-mapped."""
    return pipeline.clear_mapping(name, table_id)


@mcp.tool()
def merge_tables(name: str, table_ids: list[str], into: Optional[str] = None) -> dict:
    """Join a table the page broke into "Table 2 (continued)" pieces back into one.

    Name the pieces in the order they appear. Not automatic: on a real review
    the same header came back as 9, 10, 11 and 12 columns on successive pages,
    so matching on header text would have joined the wrong things confidently.
    Each continuation's first row is dropped as its repeated header, and the
    widths must agree. The originals are kept.
    """
    return pipeline.merge_tables(name, table_ids, into=into)


@mcp.tool()
def copy_mapping(
    name: str,
    from_table: str,
    to_table: str,
    changes: Optional[dict] = None,
    commit: bool = True,
) -> dict:
    """Reuse a mapping on a table laid out the same way.

    A paper reporting density and viscosity prints them as twin tables: same
    groups, same compositions, same temperatures, one column renamed. Writing
    the mapping twice is where the two drift apart, and a drifted mapping reads
    the right cells under the wrong name.

    ``changes`` is merged one key deep, so only what differs is restated::

        changes={"columns": {"density": None,
                             "viscosity": {"role": "output",
                                           "quantity": "viscosity",
                                           "unit": "mPa.s"}}}

    A null value removes a key. The copy is built against the target table
    before it is stored, so a layout that does not in fact match is refused.
    """
    return pipeline.copy_mapping(
        name, from_table, to_table, changes=changes, commit=commit
    )


@mcp.tool()
def resolve_compound(query: str) -> dict:
    """Look a compound up at PubChem from its name or CAS number. Needs the network.

    Use it *before* :func:`register_extraction`, not after. Asked for an
    InChIKey, a model produces a well-formed one whether or not it knows the
    right answer, and a well-formed wrong key passes every offline check.

    Nothing is stored. The returned payload still needs a `compoundID` and a
    quote from the paper: the name is the paper's claim, the identifiers are
    PubChem's and carry `pubChemID` as their provenance.
    """
    return pipeline.resolve_compound(query)


@mcp.tool()
def fetch_citation(doi: str) -> dict:
    """Fetch a paper's citation from Crossref, by DOI. Needs the network.

    The DOI is printed on the page and can be quoted; the volume, pages and
    authors hanging off it are what gets written from memory. Nothing is
    stored — register the result with a quote so it stays anchored in the paper.
    """
    return pipeline.fetch_citation(doi)


@mcp.tool()
def register_extraction(
    name: str,
    kind: str,
    payload: dict,
    quote: str,
    source: Optional[str] = None,
    page: Optional[int] = None,
    section: Optional[str] = None,
    extractor: Optional[str] = None,
    confidence: Optional[float] = None,
) -> dict:
    """Record one non-tabular fact, with the sentence that states it.

    ``kind`` is one of ``citation``, ``compound``, ``method``, ``preparation``,
    ``purity``, ``storage``, ``system``, ``external_reference``.

    ``quote`` must be **verbatim** from the parsed document. It is checked
    before anything is stored, and the numbers in it must match the source
    exactly — a paraphrase, a translation or an altered value is refused. Use
    :func:`find_in_source` to copy the wording.

    All registered files are searched. Which one the quote was found in is
    recorded on the fragment, so a method stated in the supporting information
    is attributed there rather than to the article.

    Args:
        name: Workspace name.
        kind: Which kind of fact this is.
        payload: The fields for that kind.
        quote: Verbatim supporting text from the paper.
        source: Restrict the search to one file, if you know which states it.
        page: 1-based page number, if known.
        section: Section heading, if known.
        extractor: Your model identifier, recorded as provenance.
        confidence: Your confidence in (0, 1], used to triage human review.
    """
    return pipeline.register_extraction(
        name, kind, payload, quote,
        source=source, page=page, section=section,
        extractor=extractor, confidence=confidence,
    )


@mcp.tool()
def list_fragments(name: str, kind: Optional[str] = None) -> dict:
    """List the facts recorded so far, with their quotes and review state."""
    return pipeline.list_fragments(name, kind=kind)


@mcp.tool()
def drop_fragment(name: str, fragment_id: str) -> dict:
    """Remove a recorded fact."""
    return pipeline.drop_fragment(name, fragment_id)


@mcp.tool()
def verify_extraction(
    name: str, fragment_id: str, agrees: bool, note: Optional[str] = None
) -> dict:
    """Second-pass confirmation of one recorded fact.

    Re-read the cited region of the source and judge the fragment on its own.
    Answer ``agrees=false`` if the source does not support it; the fragment is
    then kept as a record but excluded from the document. Disagreement is never
    silently reconciled.
    """
    return pipeline.verify_extraction(name, fragment_id, agrees=agrees, note=note)


@mcp.tool()
def build_document(
    name: str, document_id: Optional[str] = None, online: bool = False
) -> dict:
    """Assemble the workspace into a document and run every check.

    Returns the check results: the validator, the numeric round trip against the
    parsed tables, the parsed tables against the PDF's text layer, the
    declared-coordinate check, anchor re-verification and compound identity. ``checks_passed`` false means the document was written
    but should not be trusted yet — the findings say why.

    Set ``online=true`` to also confirm each compound against PubChem, which
    catches a well-formed identifier attached to the wrong substance. It needs
    the network; without it the build is otherwise unchanged.
    """
    return pipeline.build_document(name, document_id=document_id, online=online)


@mcp.tool()
def read_document(name: str) -> dict:
    """Read the assembled document back, with what changed since the build before.

    A re-build overwrites in place, so this is the only way to see what a
    corrected mapping did — a fix that quietly halves the datapoints looks
    exactly like a successful re-run, with every check still passing.
    """
    return pipeline.read_document(name)


def main() -> None:
    """Run the server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
