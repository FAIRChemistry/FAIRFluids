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

mcp = _Server("fairfluids-pdf")


@mcp.tool()
def ingest_pdf(
    pdf_path: str,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
) -> dict:
    """Parse a PDF into a workspace with MinerU. Start here.

    Runs locally — nothing leaves the machine. Produces the markdown that all
    later quotes are checked against, and one CSV per detected table.

    **A paper is often two files.** The article carries the methods, compounds
    and citation; the supporting information usually carries the measurement
    tables. Put both in the *same* workspace under different ``source`` ids, so
    they share one citation and one set of compounds while each keeps its own
    text, tables and content hash::

        ingest_pdf("paper.pdf",  name="wang2024")                 # -> source "paper"
        ingest_pdf("paper_si.pdf", name="wang2024", source="si")  # -> source "si"

    Table ids are prefixed with their source (``si_t1``), so the two files
    cannot collide.

    Args:
        pdf_path: Path to the PDF.
        name: Workspace name; defaults to the file stem. Use the *same* name for
            an article and its supporting information.
        source: Slot for this file. Defaults to ``paper`` for the first file in
            a workspace; required for any further file.
        label: Human description, e.g. "supporting information".
        replace: Re-parse an already-registered source. Its mappings are dropped,
            since a re-parse may move the columns they name.
    """
    return pipeline.ingest_pdf(
        pdf_path, name=name, source=source, label=label, replace=replace
    )


@mcp.tool()
def register_parsed(
    content_list_path: str,
    name: Optional[str] = None,
    source: Optional[str] = None,
    label: Optional[str] = None,
    replace: bool = False,
) -> dict:
    """Register a MinerU ``*_content_list.json`` produced elsewhere.

    Use instead of :func:`ingest_pdf` when MinerU was run separately or its
    output is cached. Same ``source`` semantics.
    """
    return pipeline.register_parsed(
        content_list_path, name=name, source=source, label=label, replace=replace
    )


@mcp.tool()
def list_sources(name: str) -> dict:
    """The files a workspace was built from, and what each contributed.

    Check this when measurements seem to be missing: they are frequently only
    in the supporting information, which may not have been registered yet.
    """
    return pipeline.list_sources(name)


@mcp.tool()
def drop_source(name: str, source: str) -> dict:
    """Remove one parsed file, together with its tables and mappings."""
    return pipeline.drop_source(name, source)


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
def map_table(name: str, table_id: str, spec: dict, preview: int = 3) -> dict:
    """Say what a table's columns mean; the engine reads the values.

    ``spec`` is a TableSpec (see ``docs/tabular-ingest.md``). Give the mapping
    only — never the measurements. The tool reports how many series and points
    the mapping produces so a wrong reading shows up immediately.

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
    return pipeline.map_table(name, table_id, spec, preview=preview)


@mcp.tool()
def list_mappings(name: str) -> dict:
    """Return the tables mapped so far."""
    return pipeline.list_mappings(name)


@mcp.tool()
def clear_mapping(name: str, table_id: str) -> dict:
    """Discard a table's mapping so it can be re-mapped."""
    return pipeline.clear_mapping(name, table_id)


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
def build_document(name: str, document_id: Optional[str] = None) -> dict:
    """Assemble the workspace into a document and run every check.

    Returns the check results: the validator, the numeric round trip against the
    parsed tables, the declared-coordinate check, anchor re-verification and
    compound identity. ``checks_passed`` false means the document was written
    but should not be trusted yet — the findings say why.
    """
    return pipeline.build_document(name, document_id=document_id)


def main() -> None:
    """Run the server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
