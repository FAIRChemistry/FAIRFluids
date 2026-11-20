"""Check parsed table cells against the PDF's own text layer.

MinerU reads a table from its *image*: a layout model finds the cells and an
OCR or table-recognition model reads them. On a born-digital PDF the same
characters also sit in the file's text layer, exactly as typeset. The two can
disagree, and when they do the text layer is right.

The case that motivated this: MinerU 4 read an en dash ("no literature value")
as the digit ``1`` in four cells of one table. Nothing downstream could see it —
the round-trip check only asks whether a document value occurs in some cell,
and a ``1`` does. Here every number in a table's cells is counted against the
numbers the text layer holds inside the table's box on the page; a number the
cells hold more often than the text layer was put there by the parser.

The comparison is by count, not position: MinerU gives a box per table, not per
cell. That is enough for the failure above (four ``1`` in the cells, none in
the text) and it cannot raise a false alarm on a correct table, because a
correct table's numbers are all in its text layer.

A scanned PDF has no text layer; its tables are reported as unverifiable, not
as passing.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any, Optional

#: The numbers compared. The same pattern reads cells and text, so a convention
#: (decimal point, a superscript split off as its own number) cancels out.
_NUMBER = re.compile(r"\d+(?:\.\d+)?")

#: A cell with a super- or subscript left over from LaTeX (``10 ^ 12 × κ``,
#: ``x _ 1``). The text layer runs a superscript into its base (``1012``), so
#: such a cell cannot be counted against it digit for digit. These are unit
#: headers and symbols, not measured values; they are skipped, which only ever
#: makes the check more lenient, never raises a false alarm.
_TYPESET = re.compile(r"[\^_]")

#: MinerU's boxes are in thousandths of the page, top-left origin.
_BOX_SCALE = 1000.0

#: How far the box is widened, as a fraction of the page, so that a glyph
#: straddling the box edge is still read.
_MARGIN = 0.01

#: How many cells to list per suspicious number.
_MAX_CELLS = 10


def numbers(text: str) -> list[str]:
    return _NUMBER.findall(text or "")


def compare(cells: list[list[str]], text: Optional[str], *, scope: str = "table") -> dict:
    """Count each number in *cells* against the same number in *text*.

    ``invented`` lists the numbers the cells hold more often than the text, with
    the cells that hold them; ``lost`` the numbers the text holds more often than
    the cells (a dropped row, or a caption number caught by the box — reported,
    never failed on).
    """
    if text is None:
        return {"status": "no_text_layer", "scope": scope,
                "note": "the page has no text layer (scanned?) — the cells are unverified"}

    in_cells: Counter = Counter()
    where: dict[str, list[dict]] = {}
    skipped = 0
    for r, row in enumerate(cells):
        for c, cell in enumerate(row):
            if _TYPESET.search(cell):
                skipped += 1
                continue
            for token in numbers(cell):
                in_cells[token] += 1
                where.setdefault(token, []).append({"row": r, "col": c, "cell": cell})
    in_text = Counter(numbers(text))

    invented = []
    for token, n in sorted(in_cells.items()):
        if n > in_text.get(token, 0):
            invented.append({
                "number": token,
                "in_cells": n,
                "in_pdf_text": in_text.get(token, 0),
                "cells": where[token][:_MAX_CELLS],
            })
    lost = sorted((in_text - in_cells).elements())
    return {
        "status": "mismatch" if invented else "ok",
        "scope": scope,
        "n_numbers": sum(in_cells.values()),
        "n_typeset_cells_skipped": skipped,
        "invented": invented,
        "lost": lost[:50],
        "n_lost": len(lost),
    }


def _open(pdf: Path):
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    try:
        return pdfium.PdfDocument(str(pdf))
    except Exception:  # noqa: BLE001 — a PDF pdfium cannot open is simply unverifiable
        return None


def _page_text(document: Any, page: int, bbox: Optional[list]) -> tuple[Optional[str], str]:
    """The text inside *bbox* on 1-based *page*, or ``None`` without a text layer.

    A rotated page falls back to the whole page: MinerU's box is in the upright
    rendering, and mapping it back is not worth a wrong answer. Comparing with
    the whole page is weaker (more numbers to match against), never stricter.
    """
    pdf_page = document[page - 1]
    textpage = pdf_page.get_textpage()
    if textpage.count_chars() == 0:
        return None, "page"
    if not bbox or len(bbox) != 4 or pdf_page.get_rotation() % 360:
        return textpage.get_text_range(), "page"
    width, height = pdf_page.get_size()
    x0, y0, x1, y1 = (float(v) / _BOX_SCALE for v in bbox)
    left = max(0.0, (x0 - _MARGIN) * width)
    right = min(width, (x1 + _MARGIN) * width)
    top = min(height, (1.0 - y0 + _MARGIN) * height)
    bottom = max(0.0, (1.0 - y1 - _MARGIN) * height)
    return textpage.get_text_bounded(left=left, bottom=bottom, right=right, top=top), "table"


def check_tables(pdf: Path, tables: list) -> dict[str, dict]:
    """A text-layer verdict for each parsed table, keyed by its table id.

    *tables* are :class:`~fairfluids.mcp.parse.ParsedTable` objects (or dicts
    with ``table_id``, ``page``, ``bbox`` and ``cells``).
    """
    def field(table: Any, name: str) -> Any:
        return table.get(name) if isinstance(table, dict) else getattr(table, name, None)

    document = _open(Path(pdf))
    out: dict[str, dict] = {}
    for table in tables:
        table_id = field(table, "table_id")
        page = field(table, "page")
        if document is None:
            out[table_id] = {"status": "unavailable",
                             "note": "pypdfium2 is not installed or cannot open the PDF"}
            continue
        if not isinstance(page, int) or not 1 <= page <= len(document):
            out[table_id] = {"status": "no_position",
                             "note": "the parser gave no page for this table"}
            continue
        text, scope = _page_text(document, page, field(table, "bbox"))
        out[table_id] = compare(field(table, "cells") or [], text, scope=scope)
    if document is not None:
        document.close()
    return out


def summary(result: Optional[dict]) -> str:
    """One line for a table listing."""
    if not result:
        return "unverified"
    status = result.get("status")
    if status == "mismatch":
        n = sum(i["in_cells"] - i["in_pdf_text"] for i in result.get("invented", []))
        return f"mismatch: {n} number(s) in the cells are not in the PDF text"
    return status or "unverified"
