"""A stand-in for MinerU output, so the pipeline is testable without a PDF.

MinerU writes a ``*_content_list.json``: a flat list of blocks, where a table
block carries an HTML ``table_body`` and a caption. This builds one, including
the imperfections that matter — a hyphen across a line break, a ligature, and a
LaTeX-wrapped header — so the anchor and header handling are exercised on
something shaped like the real thing.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional


def table_html(rows: list[list[str]]) -> str:
    body = []
    for row in rows:
        tag = "td"
        cells = "".join(f"<{tag}>{c}</{tag}>" for c in row)
        body.append(f"<tr>{cells}</tr>")
    return "<table>" + "".join(body) + "</table>"


def text_block(text: str, page: int = 0, level: Optional[int] = None) -> dict:
    block = {"type": "text", "text": text, "page_idx": page}
    if level:
        block["text_level"] = level
    return block


def table_block(caption: str, rows: list[list[str]], page: int = 1) -> dict:
    return {
        "type": "table",
        "table_caption": [caption],
        "table_body": table_html(rows),
        "page_idx": page,
    }


MATERIALS = (
    "Choline chloride (ChCl, mass fraction purity 0.98) and glycerol (0.995) "
    "were purchased from Sigma-Aldrich and dried under vacuum at 333 K for 48 h "
    "before use. The water content was determined by Karl Fischer titration to "
    "be below 0.05 wt %."
)
APPARATUS = (
    "Densities were measured with an Anton Paar DMA 4500 M vibrating-tube "
    "densimeter, calibrated with dry air and ultrapure water, with a combined "
    "standard uncertainty of 5e-5 g cm-3."
)
PREPARATION = (
    "Mixtures were prepared gravimetrically in a nitrogen-filled glovebox using "
    "a balance with a resolution of 0.0001 g and stirred at 323 K until a clear "
    "homogeneous liquid formed."
)

DENSITY_ROWS = [
    ["T / K", "x1 = 0.25", "x1 = 0.20"],
    ["293.15", "1.1902", "1.1703"],
    ["303.15", "1.1841", "1.1642"],
    ["313.15", "1.1780", "1.1581"],
]


#: The supporting information: the methods are in the article, the measurements
#: are here. This split is the normal shape of a JCED-style paper.
SI_APPARATUS = (
    "Viscosities were determined with an Anton Paar MCR 302 rotational "
    "rheometer using a cone-plate geometry, with a combined standard "
    "uncertainty of 2 % of the reported value."
)

VISCOSITY_ROWS = [
    ["T / K", "x1 = 0.25", "x1 = 0.20"],
    ["293.15", "376.2", "412.8"],
    ["303.15", "198.4", "221.5"],
    ["313.15", "115.7", "128.3"],
]


def si_content_list(path: Path) -> Path:
    """A supporting-information file holding the viscosity table."""
    blocks = [
        text_block("Supporting Information", level=1),
        text_block(
            "Density of choline chloride/glycerol deep eutectic solvents", level=2
        ),
        text_block("S2. Viscosity measurements", level=2, page=0),
        text_block(SI_APPARATUS, page=0),
        table_block(
            "Table S1. Viscosities eta (mPa s) of ChCl/glycerol at x1 = 0.25 and 0.20.",
            VISCOSITY_ROWS,
            page=0,
        ),
    ]
    path.write_text(json.dumps(blocks, indent=1), encoding="utf-8")
    return path


#: What MinerU peels off the body as page furniture. The running head carries
#: the DOI and repeats on every page; the footer carries journal, year, volume
#: and article number. Seen on a real ChemCatChem paper, where dropping them
#: left the citation with nothing to anchor to.
FURNITURE = [
    {"type": "header", "text": "Research Article doi.org/10.1021/acs.jced.6b00001",
     "page_idx": 0},
    {"type": "header", "text": "Research Article doi.org/10.1021/acs.jced.6b00001",
     "page_idx": 1},
    {"type": "footer", "text": "J. Chem. Eng. Data 2026, 71, 1234-1240 (1 of 7)",
     "page_idx": 0},
    {"type": "page_footnote",
     "text": "[a] A. B. Mustermann, Institute of Technical Chemistry, "
             "Musterstadt University", "page_idx": 0},
]

#: The reference list arrives as `list_items`, not `text`.
REFERENCES = {
    "type": "list",
    "sub_type": "ref_text",
    "list_items": [
        "[1] Q. Zhang, K. De Oliveira Vigier, S. Royer, F. Jerome, "
        "Chem. Soc. Rev. 2012, 41, 7108-7146.",
    ],
    "page_idx": 1,
}

#: A chart block keeps its caption somewhere of its own.
CHART = {
    "type": "chart",
    "chart_caption": ["Figure 1. Density against temperature for both mixtures."],
    "img_path": "images/chart.jpg",
    "page_idx": 1,
}


def furnished_content_list(path: Path) -> Path:
    """A content list that also carries what MinerU classifies as page furniture."""
    blocks = json.loads(content_list(path).read_text(encoding="utf-8"))
    blocks = FURNITURE[:3] + blocks + [CHART, REFERENCES, FURNITURE[3]]
    path.write_text(json.dumps(blocks, indent=1), encoding="utf-8")
    return path


def content_list(path: Path) -> Path:
    """Write a small but realistically shaped MinerU content list."""
    blocks = [
        text_block("Density of choline chloride/glycerol deep eutectic solvents", level=1),
        text_block("J. Chem. Eng. Data, 2026, 71, 1234-1240. DOI: 10.1021/acs.jced.6b00001"),
        text_block("A. B. Mustermann, C. D. Beispiel", page=0),
        text_block("2. Experimental", level=2, page=0),
        text_block("2.1. Materials", level=3, page=0),
        text_block(MATERIALS, page=0),
        text_block("2.2. Sample preparation", level=3, page=0),
        text_block(PREPARATION, page=0),
        text_block("2.3. Apparatus", level=3, page=1),
        text_block(APPARATUS, page=1),
        table_block(
            "Table 1. Densities rho (g cm-3) of ChCl/glycerol at x1 = 0.25 and 0.20.",
            DENSITY_ROWS,
            page=1,
        ),
    ]
    path.write_text(json.dumps(blocks, indent=1), encoding="utf-8")
    return path
