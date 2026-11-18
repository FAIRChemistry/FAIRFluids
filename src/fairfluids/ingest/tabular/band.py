"""Read a coordinate written as a band label on its own row.

Published thermophysics tables routinely put a state coordinate not in a column
but on a row of its own, heading the block of rows it applies to —

    x_1        d         u
    T = 293.15 K
    0.00000    0.998203  1482.66
    0.00091    0.999079  1484.11
    T = 298.15 K
    0.00000    0.997043  1496.96

which is the row-wise twin of what :mod:`.reshape` handles in the header. The
temperature of row four is stated two rows above it, and nowhere else. So the
mapping says what the label *means* and the machine carries the value down:

    row_band:
      column: "x _ 1"           # the column the label sits in
      pattern: "T = {value} K"  # or a regex with one capture group
      quantity: temperature
      unit: K
      into: T_K                 # a new column; `columns:` then describes it

No number is restated in the mapping — not even the coordinates, which
``reshape`` does have to declare. The pattern says where in the label the value
is written; the values themselves still come out of cells.

Every way a band can go quietly wrong is an error instead:

* a data row before any band label — the coordinate would be unknown, and the
  usual cause is a table split across a page break, its label on the page
  before;
* a band row that also carries values in other columns — MinerU emits this
  when a page break merges two rows, and dropping the row would drop
  measurements;
* a row that looks like a label (text alone on an otherwise empty row) but does
  not match the pattern — it would otherwise become a data row inheriting the
  *previous* band's coordinate.
"""

from __future__ import annotations

import math
import re
from typing import Any, Optional

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

#: The placeholder marking where in the label the coordinate is written.
_VALUE = "{value}"

#: What may be read back as a number rather than kept as a label.
_NUMERIC = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


class RowBandSpec(BaseModel):
    """A coordinate stated once for the rows that follow it."""

    model_config = ConfigDict(extra="forbid")

    column: str = Field(
        description="The column the band label sits in — usually the first one."
    )
    pattern: str = Field(
        description="How the label is written, e.g. 'T = {value} K'. Whitespace is "
        "matched loosely. Without a {value} placeholder the pattern is read as a "
        "regular expression with exactly one capture group around the value."
    )
    into: str = Field(
        description="Name of the new column the band value lands in. It must not "
        "already be a column of the table, and `columns:` must describe it."
    )
    quantity: Optional[str] = Field(
        default=None,
        description="What the label means, e.g. 'temperature'. Optional and purely "
        "for the reader: `columns:` is what the engine maps. Stating something "
        "different there is an error.",
    )
    unit: Optional[str] = Field(
        default=None, description="UCUM code of the band value, cross-checked the same way."
    )

    @model_validator(mode="after")
    def _check(self) -> "RowBandSpec":
        compile_pattern(self.pattern)  # fail on load, not halfway down the table
        return self


def compile_pattern(pattern: str) -> "re.Pattern[str]":
    """Turn a band pattern into the regex matched against each label cell.

    ``"T = {value} K"`` is the form to reach for; it is escaped literally except
    that its whitespace matches any amount, including none, so a parser that
    emits ``T=293.15K`` on one page and ``T = 293.15 K`` on the next reads the
    same either way. A pattern without ``{value}`` is taken as a regular
    expression, for labels no template describes.
    """
    if _VALUE in pattern:
        parts = pattern.split(_VALUE)
        if len(parts) != 2:
            raise ValueError(
                f"row_band pattern {pattern!r} writes {{value}} {len(parts) - 1} times; "
                "it marks the one place the coordinate is written"
            )
        head, tail = (_literal(part) for part in parts)
        if not head and not tail:
            raise ValueError(
                f"row_band pattern {pattern!r} is only the placeholder, so it matches "
                "every row. Include the text around the value, e.g. 'T = {value} K'."
            )
        return re.compile(rf"\s*{head}(.+?){tail}\s*")

    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ValueError(
            f"row_band pattern {pattern!r} has no {{value}}, so it is read as a "
            f"regular expression, and it is not a valid one: {exc}"
        ) from exc
    if compiled.groups != 1:
        raise ValueError(
            f"row_band pattern {pattern!r} has {compiled.groups} capture group(s); "
            "a regular expression needs exactly one, around the value"
        )
    return compiled


def _literal(text: str) -> str:
    """Escape a run of literal text, letting its whitespace match any other."""
    return r"\s*".join(re.escape(part) for part in re.split(r"\s+", text))


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and not value.strip()


def _text(value: Any) -> str:
    return "" if _blank(value) else str(value).strip()


def _coerce(text: str) -> Any:
    """A numeric band value becomes a number; anything else stays a label."""
    return float(text) if _NUMERIC.fullmatch(text) else text


def _row_no(index: Any, position: int) -> int:
    """1-based, past the header — the same row number the engine reports."""
    try:
        return int(index) + 2
    except (TypeError, ValueError):
        return position + 2


def _shown(row: pd.Series, columns: list[str]) -> str:
    return ", ".join(f"{c}={row[c]!r}" for c in columns if not _blank(row[c]))


def apply_row_bands(df: pd.DataFrame, spec: RowBandSpec) -> pd.DataFrame:
    """Drop *df*'s band rows, carrying each band's value down in ``spec.into``.

    The row index is left alone, so a row that goes on to fail somewhere else is
    reported at the line it occupies in the source file rather than at its
    position after the band rows were removed.
    """
    if spec.column not in df.columns:
        raise ValueError(
            f"row_band reads its label from column {spec.column!r}, which the table "
            f"does not have. Table columns: {list(df.columns)}"
        )
    if spec.into in df.columns:
        raise ValueError(
            f"row_band would write the band value into {spec.into!r}, which is already "
            "a column of the table; `into` names a new one"
        )

    matcher = compile_pattern(spec.pattern)
    others = [c for c in df.columns if c != spec.column]

    band: Any = None
    keep: list[int] = []
    values: list[Any] = []

    for position, (index, row) in enumerate(df.iterrows()):
        row_no = _row_no(index, position)
        label = _text(row[spec.column])
        match = matcher.fullmatch(label) if label else None

        if match is not None:
            stray = _shown(row, others)
            if stray:
                raise ValueError(
                    f"row {row_no} is the band label {label!r} but also carries "
                    f"{stray}. A band label sits on a row of its own, so this is two "
                    "rows merged — a page break usually does it. Split them in the "
                    "parsed table; dropping the row would drop measurements."
                )
            band = _coerce(match.group(1).strip())
            continue

        empty_elsewhere = not _shown(row, others)
        if label and empty_elsewhere and not _NUMERIC.fullmatch(label):
            raise ValueError(
                f"row {row_no} holds {label!r} alone in column {spec.column!r}, so it "
                f"reads as a band label, but it does not match the row_band pattern "
                f"{spec.pattern!r}. Left as data it would inherit the band above it."
            )
        if not label and empty_elsewhere:
            # A blank row — parsers emit them at page boundaries — states
            # nothing, the coordinate included. Handing it the band would turn
            # it into a data point carrying a temperature and no measurement;
            # left empty it falls out of the engine with the other blanks.
            keep.append(position)
            values.append(None)
            continue
        if band is None:
            raise ValueError(
                f"row {row_no} ({_shown(row, list(df.columns))}) has data but no band "
                f"label has been seen yet: no earlier row of {spec.column!r} matched "
                f"the row_band pattern {spec.pattern!r}. A table split across a page "
                "break starts this way, its label left on the page before."
            )
        keep.append(position)
        values.append(band)

    out = df.iloc[keep].copy()
    out[spec.into] = values
    return out
