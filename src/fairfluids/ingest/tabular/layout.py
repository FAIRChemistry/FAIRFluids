"""Undoing what the printed page did to a table.

A published table and a data table are not the same object. What a PDF parser
hands back carries the page with it: the caption sometimes lands in the first
row, a cell merged down the page comes back filled once and empty underneath,
and a footnote marker rides along inside the value it annotates. None of it is
a data problem, and none of it can be fixed by the mapping — by then the column
names are already wrong, or the cell already reads as missing.

The two structural repairs are **declared, never inferred**. Guessing which row
is the header would be a reading, and filling cells down automatically would
invent data exactly where it costs most: an empty cell in a measurement column
means the paper reports no value there, and repeating the one above would
fabricate a measurement that every later check would then confirm.

Stripping a footnote marker needs no declaration, because it cannot change a
number: only characters that can play no part in one are removed.
"""

from __future__ import annotations

import re
from typing import Any, Literal, Optional

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

#: What a footnote marker on a value means for the value.
#:
#: ``keep``  the footnote explains something about the measurement but does not
#:           change what the number is ("measured in triplicate").
#: ``drop``  the value is not this paper's to report ("taken from our previous
#:           study for comparison"), so the cell is treated as empty.
FootnotePolicy = Literal["keep", "drop"]

#: A footnote marker riding on a number: ``1.185 ^ b )``, ``0.030 ^ [ b ]``,
#: ``1.24 (a)``. It must follow a digit and be either superscripted or
#: bracketed, and it must be a single letter — ``1.24 ^ 2`` is an exponent, and
#: the final ``l`` of ``ChCl`` is part of a name.
_FOOTNOTE_MARKER = re.compile(
    r"(?<=\d)\s*(?:\^\s*[\[(]?\s*([a-zA-Z])\s*[\])]?|[\[(]\s*([a-zA-Z])\s*[\])])"
)


def split_footnote_markers(text: str) -> tuple[str, list[str]]:
    """Separate a cell's value from the footnote markers printed on it.

    A parser renders ``1.185<sup>b)</sup>`` as ``1.185 ^ b )``, which reads as
    missing and loses the whole column. But the marker is not noise: it points
    at a footnote that may say the value came from another study, or that the
    sample contained water. Removing it silently would turn a foreign number
    into this paper's measurement, and no later check could tell.

    So the two are separated and both handed back. Nothing removed here could
    have been part of a number, so the value that remains is the one the paper
    printed.
    """
    markers = [m.group(1) or m.group(2) for m in _FOOTNOTE_MARKER.finditer(text)]
    if not markers:
        return text, []
    return _FOOTNOTE_MARKER.sub("", text).strip(), markers


class LayoutError(ValueError):
    """The declared layout does not fit the table."""


class GroupRowsSpec(BaseModel):
    """A label that sits in the table body as a row of its own.

    The normal shape of a thermophysical table: the system is written once,
    across the full width, and the rows beneath it belong to it ::

        TB: P2 (x1) + Water (x2)
        0.0000   1.0976
        0.1000   1.1234
        TB: P4 (x1) + Water (x2)
        0.0000   1.0976

    `fill_down` cannot reach this — the label is a row, not a blank cell — and
    without it every group collapses into one, because the rows that tell them
    apart read as data.
    """

    model_config = ConfigDict(extra="forbid")

    column: str = Field(
        description="Name for the column the label is lifted into. Map it as "
        "`series_key`, or read the components out of it."
    )
    when: str = Field(
        description="Regular expression identifying a label row, matched against "
        "the row's joined text. Declared rather than guessed: a row with one "
        "filled cell may equally be a measurement the paper did not take."
    )

    @model_validator(mode="after")
    def _check(self) -> "GroupRowsSpec":
        try:
            re.compile(self.when)
        except re.error as exc:
            raise ValueError(f"`when` is not a valid regular expression: {exc}") from exc
        return self


class LayoutSpec(BaseModel):
    """How to turn the parsed page back into a data table."""

    model_config = ConfigDict(extra="forbid")

    header_row: int = Field(
        default=0,
        ge=0,
        description="0-based index of the row in the file that holds the column "
        "names. Use it when a caption or a group heading sits above them, as "
        "table parsers routinely leave it. Rows above are dropped.",
    )
    fill_down: list[str] = Field(
        default_factory=list,
        description="Columns whose blank cells continue the value above — how a "
        "vertically merged cell arrives. Name them explicitly: a blank in a "
        "measurement column means the paper reports nothing there, and carrying "
        "the value down would invent one.",
    )
    group_from_rows: Optional[GroupRowsSpec] = Field(
        default=None,
        description="Lift a label written across a row of the body into a column "
        "of its own, so the rows beneath it can be told apart.",
    )


def apply_header_row(df: pd.DataFrame, header_row: int) -> pd.DataFrame:
    """Promote the row the caller names to be the header.

    The reader has already taken file row 0 as the header, so file row *n* is
    ``df.iloc[n - 1]``. Everything above it is page furniture and goes.
    """
    if header_row <= 0:
        return df
    if header_row > len(df):
        raise LayoutError(
            f"header_row={header_row} is past the end of a table with {len(df)} "
            "row(s) below its first line"
        )
    out = df.iloc[header_row:].copy()
    out.columns = [str(c).strip() for c in df.iloc[header_row - 1]]
    return out.reset_index(drop=True)


def apply_fill_down(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Carry each named column's value into the blank cells beneath it."""
    if not columns:
        return df
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise LayoutError(
            f"fill_down names column(s) {missing} that the table does not have; "
            f"it has {list(df.columns)}"
        )
    out = df.copy()
    for column in columns:
        out[column] = out[column].map(_blank_to_none).ffill()
    return out


def _blank_to_none(value: Any) -> Any:
    """Empty strings are blanks too — a parser writes '' where a cell was merged."""
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    return None if str(value).strip() == "" else value


def apply_group_rows(df: pd.DataFrame, spec: GroupRowsSpec) -> pd.DataFrame:
    """Lift the label rows out of the body into a column of their own."""
    if spec.column in df.columns:
        raise LayoutError(
            f"group_from_rows would add a column {spec.column!r}, but the table "
            f"already has one. Pick a name it does not use: {list(df.columns)}"
        )

    pattern = re.compile(spec.when)
    label: Optional[str] = None
    labels: list[str] = []
    keep: list[int] = []
    for position, (_, row) in enumerate(df.iterrows()):
        cells = [str(v).strip() for v in row.tolist() if _blank_to_none(v) is not None]
        if pattern.search(" ".join(cells)):
            # A merged row reaches the parser either as one filled cell or as
            # the same text repeated across the width.
            unique = list(dict.fromkeys(cells))
            label = unique[0] if len(unique) == 1 else " ".join(unique)
            continue
        if label is None:
            raise LayoutError(
                f"row {position + 2} holds data but no group heading has appeared "
                f"yet — the first row matching {spec.when!r} must come before it. "
                f"That row reads: {' | '.join(cells) or '(empty)'}"
            )
        keep.append(position)
        labels.append(label)

    if not keep:
        raise LayoutError(
            f"every row of the table matched {spec.when!r}, so nothing is left as "
            "data. The expression is meant to single out the group headings."
        )

    out = df.iloc[keep].copy()
    out[spec.column] = labels
    return out.reset_index(drop=True)


def apply_layout(df: pd.DataFrame, spec: LayoutSpec) -> pd.DataFrame:
    """Header, then group rows, then fill.

    In that order: the columns must exist before they can be named, and the
    label rows must be gone before a value is carried downwards — otherwise it
    is carried across a heading into the next group.
    """
    df = apply_header_row(df, spec.header_row)
    if spec.group_from_rows is not None:
        df = apply_group_rows(df, spec.group_from_rows)
    return apply_fill_down(df, spec.fill_down)
