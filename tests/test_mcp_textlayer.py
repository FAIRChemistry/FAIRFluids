"""Parsed tables checked against the PDF's own text layer.

The motivating case, from a real paper parsed with MinerU 4.2.3: the PDF prints
an en dash ("no literature value") and the table model reads it as ``1``. The
round trip cannot see that — the ``1`` is in the cell it was invented in. Here a
small PDF is written by hand, so its text layer is exactly known.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fairfluids.mcp import pipeline as p
from fairfluids.mcp.checks import check_text_layer
from fairfluids.mcp.textlayer import check_tables, compare, summary
from fixtures_mineru import table_block, text_block

pytest.importorskip("pypdfium2")

#: The table as typeset: the dash is a dash.
PRINTED = [
    ("T/K", "Exp.", "Lit."),
    ("293.15", "1.200256", "1.2001"),
    ("298.15", "1.197389", "-"),
    ("303.15", "1.194614", "1.1945"),
]

#: What the table model returned: the dash became a 1.
PARSED = [list(r) for r in PRINTED]
PARSED[2][2] = "1"

#: The table's box in MinerU's units (thousandths of the page, top-left origin)
#: and on a 1000 x 1000 pt page the same numbers in points, y flipped.
BBOX = [100, 550, 900, 800]


def _pdf_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path, lines: list[tuple[float, float, str]]) -> Path:
    """A one-page PDF (1000 x 1000 pt) with Helvetica text at (x, y) from bottom left."""
    ops = " ".join(f"1 0 0 1 {x} {y} Tm ({_pdf_string(t)}) Tj" for x, y, t in lines)
    content = f"BT /F1 12 Tf {ops} ET" if lines else ""
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1000 1000] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    path.write_bytes(out)
    return path


def table_lines() -> list[tuple[float, float, str]]:
    """PRINTED, laid out inside BBOX (points 250..450 from the bottom)."""
    lines = []
    for r, row in enumerate(PRINTED):
        y = 420 - 45 * r
        for c, cell in enumerate(row):
            lines.append((150 + 220 * c, y, cell))
    return lines


@pytest.fixture
def paper(tmp_path):
    # A "1" in the running text *above* the table must not excuse the one in it.
    return write_pdf(
        tmp_path / "paper.pdf",
        [(100, 900, "Figure 1 shows the density at 1 bar.")] + table_lines(),
    )


# ---------------------------------------------------------------------------
# The comparison itself
# ---------------------------------------------------------------------------


def test_a_dash_read_as_one_is_reported_with_its_cell():
    text = " ".join(" ".join(r) for r in PRINTED)

    result = compare(PARSED, text)

    assert result["status"] == "mismatch"
    [item] = result["invented"]
    assert item["number"] == "1" and item["in_pdf_text"] == 0
    assert item["cells"] == [{"row": 2, "col": 2, "cell": "1"}]


def test_a_correctly_parsed_table_passes():
    text = " ".join(" ".join(r) for r in PRINTED)
    result = compare([list(r) for r in PRINTED], text)
    assert result["status"] == "ok" and result["invented"] == []


def test_unit_headers_with_superscripts_are_not_counted():
    # The text layer runs 10^12 together into "1012"; such cells are skipped,
    # not reported as invented.
    cells = [["10 ^ 12 × κ / m ^ 3 mol ^ - 1 Pa ^ - 1"], ["2.85"]]
    result = compare(cells, "1012 × κ/m3 mol−1 Pa−1 2.85")
    assert result["status"] == "ok"
    assert result["n_typeset_cells_skipped"] == 1


def test_without_a_text_layer_the_table_is_unverified_not_passed():
    assert compare(PARSED, None)["status"] == "no_text_layer"
    assert summary(None) == "unverified"


# ---------------------------------------------------------------------------
# Against a real PDF file
# ---------------------------------------------------------------------------


def test_the_table_box_is_read_from_the_pdf(paper):
    [result] = check_tables(
        paper, [{"table_id": "t1", "page": 1, "bbox": BBOX, "cells": PARSED}]
    ).values()

    # The "1" in "Figure 1" lies outside the box and does not mask the invented one.
    assert result["scope"] == "table"
    assert result["status"] == "mismatch"
    assert result["invented"][0]["number"] == "1"


def test_without_a_box_the_whole_page_is_used_and_is_more_lenient(paper):
    [result] = check_tables(
        paper, [{"table_id": "t1", "page": 1, "bbox": None, "cells": PARSED}]
    ).values()
    # The page holds "1" twice (Figure 1, 1 bar): the weaker comparison misses it.
    assert result["scope"] == "page" and result["status"] == "ok"


def test_a_page_without_text_is_unverified(tmp_path):
    blank = write_pdf(tmp_path / "scan.pdf", [])
    [result] = check_tables(
        blank, [{"table_id": "t1", "page": 1, "bbox": BBOX, "cells": PARSED}]
    ).values()
    assert result["status"] == "no_text_layer"


# ---------------------------------------------------------------------------
# Through the pipeline
# ---------------------------------------------------------------------------


@pytest.fixture
def registered(paper, tmp_path):
    block = table_block("Table 1. Densities of the DES.", PARSED, page=0)
    block["bbox"] = BBOX
    cl = tmp_path / "paper_content_list.json"
    cl.write_text(json.dumps([text_block("Results", level=2), block]), encoding="utf-8")
    root = tmp_path / "ws"
    result = p.register_parsed(str(cl), name="dash", root=root, pdf_path=str(paper))
    assert "error" not in result, result
    return root


SPEC = {
    "columns": {
        "T/K": {"role": "input", "quantity": "temperature", "unit": "K"},
        "Exp.": {"role": "output", "quantity": "density", "unit": "g/cm3"},
    },
}


def test_the_tools_say_which_cells_are_suspect(registered):
    listed = p.list_tables("dash", root=registered)["tables"][0]
    assert listed["text_layer"].startswith("mismatch")

    described = p.describe_table("dash", "paper_t1", root=registered)
    assert described["text_layer"]["status"] == "mismatch"
    assert described["next"].startswith("CAUTION")
    assert "'1'" in described["next"]

    mapped = p.map_table("dash", "paper_t1", SPEC, root=registered)
    assert mapped["next"].startswith("CAUTION")


def _document(*values: float) -> dict:
    return {"dataset": [{"series": [{"datapoint": [
        {"outputValue": [{"value": v}]} for v in values
    ]}]}]}


def test_the_build_fails_only_when_the_invented_number_reached_the_document(registered):
    from fairfluids.mcp.workspace import Workspace

    p.map_table("dash", "paper_t1", SPEC, root=registered)
    ws = Workspace.open("dash", root=registered, create=False)

    # The "Lit." column with the invented 1 was not mapped: reported, not failed.
    clean = check_text_layer(ws, _document(1.200256, 1.197389, 1.194614))
    assert clean.passed and "only in unmapped cells" in clean.detail

    # Had the 1 been ingested, the build must not pass.
    leaked = check_text_layer(ws, _document(1.200256, 1.0))
    assert not leaked.passed
    assert leaked.findings[0]["cells"] == [{"row": 2, "col": 2, "cell": "1"}]


def test_a_content_list_registered_without_its_pdf_is_unverified(tmp_path):
    block = table_block("Table 1.", PARSED, page=0)
    cl = tmp_path / "cl.json"
    cl.write_text(json.dumps([block]), encoding="utf-8")
    root = tmp_path / "ws"
    p.register_parsed(str(cl), name="nopdf", root=root)
    p.map_table("nopdf", "paper_t1", SPEC, root=root)

    from fairfluids.mcp.workspace import Workspace

    result = check_text_layer(Workspace.open("nopdf", root=root, create=False), _document(1.0))
    assert result.passed
    assert "unverified" in result.detail and "paper_t1" in result.detail
