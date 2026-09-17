"""PDF → markdown + structured tables.

This stage is deterministic and has no LLM in it, which is the point: tables
arrive as cells, not as prose an LLM has to retype. That single decision removes
the dominant failure mode of PDF data extraction — digits transposed, rows
drifting, values invented to fill a gap.

MinerU is the default backend (local, offline). The interface is one function,
:func:`parse_pdf`, so another layout parser can be substituted without touching
anything downstream.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_TR = re.compile(r"<tr>(.*?)</tr>", re.S)
_TD = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S)
_TAG = re.compile(r"<[^>]+>")
_LATEX_JUNK = ("mathbf", "mathrm", "mathit", "left", "right", "text")

#: Inline math, which MinerU's formula recogniser emits for numbers in tables.
_MATH = re.compile(r"\$(.+?)\$", re.S)
#: A LaTeX control word: ``\pm``, ``\rho``, ``\begin`` …
_COMMAND = re.compile(r"\\([a-zA-Z]+)")
#: Whitespace between the pieces of one number, inside math mode only.
_SPLIT_NUMBER = re.compile(r"(?<=[\d.])\s+(?=[\d.])")

#: LaTeX names for characters that carry meaning in a thermophysical table.
#: Everything not listed is dropped as markup rather than guessed at.
_SYMBOLS = {
    "pm": "±", "mp": "∓", "times": "×", "cdot": "·", "percent": "%",
    "circ": "°", "degree": "°", "approx": "≈", "sim": "~",
    "leq": "≤", "geq": "≥", "neq": "≠", "infty": "∞", "pm0": "±",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ",
    "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "chi": "χ",
    "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
    "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}


class ParseError(RuntimeError):
    """The PDF could not be parsed."""


@dataclass
class ParsedTable:
    """One table as the parser found it."""

    table_id: str
    caption: str
    page: Optional[int]
    cells: list[list[str]] = field(default_factory=list)

    @property
    def n_rows(self) -> int:
        return len(self.cells)

    @property
    def n_cols(self) -> int:
        return max((len(r) for r in self.cells), default=0)

    def as_dict(self) -> dict:
        return {
            "table_id": self.table_id,
            "caption": self.caption,
            "page": self.page,
            "n_rows": self.n_rows,
            "n_cols": self.n_cols,
            "cells": self.cells,
        }


@dataclass
class ParsedDocument:
    markdown: str
    tables: list[ParsedTable]
    backend: str
    source_hash: str
    #: Which parser build produced this, and how it was invoked. A content hash
    #: identifies the *input*; after a MinerU upgrade the same PDF yields
    #: different tables from the same hash, and without this there is nothing
    #: in the record that could explain it.
    parser: Optional[dict] = None


def _demath(match: re.Match) -> str:
    """Render one ``$…$`` span as plain text.

    MinerU runs table cells through a formula recogniser, which returns LaTeX
    even for ordinary numbers: ``416.0 ± 2.4`` comes back as
    ``$4 1 6 . 0 \\pm 2 . 4$``. Left alone the cell is not a number and the whole
    column reads as missing.

    Rejoining the digits is only safe *inside* math mode, where whitespace
    separates LaTeX tokens and carries no meaning. Outside it, a space between
    two numbers may well separate two numbers, and closing that gap would
    invent a value — so this deliberately does nothing there.
    """
    body = match.group(1)
    body = _COMMAND.sub(lambda m: _SYMBOLS.get(m.group(1), " "), body)
    body = body.replace("{", " ").replace("}", " ").replace("^", "^").replace("$", "")
    body = re.sub(r"\s+", " ", body)
    # ``4 1 6 . 0`` -> ``416.0``; applied repeatedly since each pass joins one gap.
    previous = None
    while previous != body:
        previous, body = body, _SPLIT_NUMBER.sub("", body)
    return f" {body.strip()} "


def clean_latex(text: str) -> str:
    """Strip the LaTeX/MathML wrapping parsers emit (``$\\mathbf{AC}$`` → ``AC``).

    Inline math is rendered first (see :func:`_demath`), so a number that the
    formula recogniser spaced out comes back as a number.
    """
    text = _MATH.sub(_demath, text)
    text = re.sub(r"[\\${}]", "", text)
    for junk in _LATEX_JUNK:
        text = text.replace(junk, "")
    return re.sub(r"\s+", " ", text).strip()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# MinerU
# ---------------------------------------------------------------------------


def find_mineru() -> Optional[str]:
    """Locate the MinerU CLI.

    Prefers ``FAIRFLUIDS_MINERU_BIN``, then the console script next to the
    running interpreter (the same virtualenv as this server, which matters when
    an MCP client does not put the venv's ``bin`` on ``PATH``), then ``PATH``.
    """
    for candidate in (
        os.environ.get("FAIRFLUIDS_MINERU_BIN"),
        str(Path(sys.executable).parent / "mineru"),
        shutil.which("mineru"),
    ):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def mineru_version() -> Optional[str]:
    """The MinerU build in use, as it reports itself."""
    binary = find_mineru()
    if not binary:
        return None
    try:
        done = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (done.stdout or done.stderr or "").strip() or None


def run_mineru(
    pdf: Path,
    out_dir: Path,
    *,
    backend: str = "pipeline",
    device: str = "cpu",
    lang: str = "en",
    timeout: int = 1800,
) -> Path:
    """Run MinerU on *pdf*, returning the produced ``*_content_list.json``."""
    binary = find_mineru()
    if not binary:
        raise ParseError(
            "MinerU not found. Install it with `pip install \"mineru[core]\"`, or set "
            "FAIRFLUIDS_MINERU_BIN to the executable."
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [binary, "-p", str(pdf), "-o", str(out_dir),
             "-b", backend, "-d", device, "-l", lang],
            check=True, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ParseError(f"MinerU timed out after {timeout}s on {pdf.name}") from exc
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or "")[-800:]
        raise ParseError(f"MinerU failed on {pdf.name}:\n{tail}") from exc

    matches = sorted(out_dir.glob(f"{pdf.stem}/**/*_content_list.json"))
    if not matches:
        raise ParseError(f"MinerU produced no content list for {pdf.name}")
    return matches[0]


#: Block types MinerU peels off the body as page furniture. They are where a
#: paper states what it *is*: the running head carries the DOI, the footer the
#: journal, year, volume and article number, and the page footnotes the
#: affiliations and the dates. Dropping them leaves a citation with nothing to
#: anchor to, which is how a whole workspace ends up unable to cite its paper.
_FURNITURE = ("header", "footer", "page_footnote")

#: The heading the furniture is collected under, once, at the end.
METADATA_HEADING = "## Document metadata (headers, footers, page footnotes)"


def read_content_list(path: Path, *, source_hash: str = "") -> ParsedDocument:
    """Turn a MinerU content list into markdown plus structured tables."""
    blocks = json.loads(Path(path).read_text(encoding="utf-8"))
    lines: list[str] = []
    tables: list[ParsedTable] = []
    furniture: list[str] = []

    for block in blocks:
        kind = block.get("type")
        page = block.get("page_idx")
        page = page + 1 if isinstance(page, int) else None

        if kind == "text":
            text = str(block.get("text", "")).strip()
            if not text:
                continue
            level = block.get("text_level")
            lines.append(f"{'#' * min(int(level), 6)} {text}" if level else text)
        elif kind == "table":
            index = len(tables) + 1
            table = ParsedTable(
                table_id=f"t{index}",
                caption=_caption(block),
                page=page,
                cells=table_cells(block),
            )
            tables.append(table)
            # The table's caption stays in the markdown so a quote about it can
            # still be anchored; the cells themselves are not prose.
            lines.append(f"[TABLE {table.table_id}] {table.caption}".strip())
        elif kind == "list":
            # The reference list arrives as `list_items`, not `text`, so it was
            # being dropped whole — along with every work the paper cites.
            for item in block.get("list_items", []) or []:
                item = clean_latex(str(item)).strip()
                if item:
                    lines.append(item)
        elif kind in ("equation", "image", "chart"):
            caption = _caption(block)
            if caption:
                lines.append(caption)
        elif kind in _FURNITURE:
            text = str(block.get("text", "")).strip()
            # A running head repeats on every page; keeping it once is enough to
            # quote from, and repeating it eight times only dilutes the text.
            if text and text not in furniture:
                furniture.append(text)

    if furniture:
        lines.append(METADATA_HEADING)
        lines.extend(furniture)

    return ParsedDocument(
        markdown="\n\n".join(lines),
        tables=tables,
        backend="mineru",
        source_hash=source_hash,
    )


def _caption(block: dict) -> str:
    for key in ("table_caption", "img_caption", "chart_caption", "caption"):
        value = block.get(key)
        if value:
            if isinstance(value, list):
                value = " ".join(str(v) for v in value)
            return clean_latex(str(value))
    return ""


def table_cells(block: dict) -> list[list[str]]:
    """Parse a table block's HTML body into row-major string cells.

    Inline math is rendered to plain text, because MinerU returns LaTeX for
    perfectly ordinary numbers and a column of ``$4 1 6 . 0 \\pm 2 . 4$`` reads
    as entirely missing. That is a decoding step, not a correction: no digit is
    added, removed or reordered.
    """
    body = block.get("table_body", "") or ""
    rows: list[list[str]] = []
    for tr in _TR.findall(body):
        rows.append(
            [clean_latex(html.unescape(_TAG.sub("", cell))) for cell in _TD.findall(tr)]
        )
    return [r for r in rows if any(c for c in r)]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def parse_pdf(
    pdf: Path,
    work_dir: Path,
    *,
    backend: str = "pipeline",
    device: str = "cpu",
    lang: str = "en",
) -> ParsedDocument:
    """Parse *pdf* into markdown and tables, caching MinerU's output in *work_dir*."""
    pdf = Path(pdf).expanduser().resolve()
    if not pdf.exists():
        raise ParseError(f"PDF not found: {pdf}")
    if pdf.suffix.lower() != ".pdf":
        raise ParseError(
            f"{pdf.name} is not a PDF. MinerU reads PDFs; for a Word supporting "
            "information, convert it first — `pandoc file.docx -t markdown` keeps "
            "real Word tables as tables, which is better than rendering to PDF and "
            "recognising the layout again. Many Elsevier .docx supplements hold only "
            "figures, in which case there is nothing tabular to ingest."
        )
    content_list = run_mineru(pdf, work_dir, backend=backend, device=device, lang=lang)
    parsed = read_content_list(content_list, source_hash=sha256_of(pdf))
    parsed.parser = {
        "name": "mineru",
        "version": mineru_version(),
        "backend": backend,
        "device": device,
        "lang": lang,
    }
    return parsed
