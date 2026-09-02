"""Deterministic plot styling helpers (colors + markers), shared by plotting code.

Ported from the FAIRFluids visualization layer: a DOI (or any string) maps
deterministically to a stable hue, and a fixed marker cycle gives distinguishable
series. Kept dependency-free (stdlib only) so any plotting module can use it.
"""

from __future__ import annotations

import colorsys
import hashlib
from typing import Any, Optional


def _string_to_hex_color(s: str, sat: float = 0.65, val: float = 0.85) -> str:
    """Deterministically map a string to a hex color (used for DOI coloring)."""
    h = hashlib.sha256(str(s).encode()).hexdigest()
    h_int = int(h[:8], 16)
    hue = (h_int * 0.618033988749895) % 1.0
    r, g, b = colorsys.hsv_to_rgb(hue, sat, val)
    return "#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255))


def _get_doi_plot_style(
    doi: Any, custom_styles: Optional[dict[str, dict[str, str]]] = None
) -> dict[str, str]:
    """Return a ``{"color", "marker"}`` style for a DOI; caller styles win."""
    doi_str = str(doi)
    style = custom_styles.get(doi_str, {}) if custom_styles else {}
    return {
        "color": style.get("color", _string_to_hex_color(doi_str)),
        "marker": style.get("marker", "o"),
    }


def get_marker_styles() -> list[str]:
    """A list of distinct matplotlib marker styles for cycling across series."""
    return [
        "o",
        "s",
        "^",
        "v",
        "D",
        "p",
        "*",
        "h",
        "H",
        "8",
        "X",
        "P",
        "d",
        "|",
        "_",
        "+",
        "x",
        "<",
        ">",
        "1",
        "2",
        "3",
        "4",
    ]


__all__ = ["_string_to_hex_color", "_get_doi_plot_style", "get_marker_styles"]
