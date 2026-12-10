"""Bring columns from a second table alongside the measurements.

Papers split what belongs together. The measurement table says "BETCl⁻:GLY,
1.2533 g/cm³"; what BETCl⁻:GLY *is* — which compounds, at which molar ratio —
is in the formulation table two pages earlier. Neither table alone says what was
measured.

Joining them is a lookup on a shared label: deterministic, and checkable
afterwards because every value in the result came from a cell of one of the two
tables. The mapping supplies only the meaning — which table, which key, which
columns are worth carrying over.

Every way this can go quietly wrong is an error instead:

* a label in the measurements with no row in the other table (the composition
  would silently go missing);
* a label appearing twice in the other table (which row applies?);
* a column that would overwrite one the measurement table already has.
"""

from __future__ import annotations

import re
from typing import Optional

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator


class LookupSpec(BaseModel):
    """A join onto one other table of the same paper."""

    model_config = ConfigDict(extra="forbid")

    table: str = Field(
        description="The other table's id, e.g. 'paper_t1' — or a path to a CSV "
        "when ingesting files directly."
    )
    on: str = Field(
        description="The column holding the sample label, present in both tables. "
        "If the two spell it differently, give 'measurement=other'."
    )
    columns: list[str] = Field(
        default_factory=list,
        description="Columns to bring over. Empty means all of them.",
    )

    @model_validator(mode="before")
    @classmethod
    def _yaml_on(cls, data: object) -> object:
        # YAML 1.1 reads an unquoted `on:` key as the boolean true.
        if isinstance(data, dict) and True in data and "on" not in data:
            return {("on" if k is True else k): v for k, v in data.items()}
        return data


def _norm(value: object) -> str:
    """Match labels up to typography — ``'BETCl⁻: GA'`` is ``'BETCl⁻:GA'``.

    Papers do not repeat a label character for character between tables; a
    stray space around a colon is not a different sample. Case and whitespace
    are all that is forgiven, and the join is reported so it can be checked.
    """
    return re.sub(r"\s+", "", str(value)).casefold()


def key_columns(spec: LookupSpec) -> tuple[str, str]:
    """The key column on each side (``'NADES'`` or ``'sample=NADES'``)."""
    if "=" in spec.on:
        left, right = spec.on.split("=", 1)
        return left.strip(), right.strip()
    return spec.on.strip(), spec.on.strip()


def apply_lookup(
    df: pd.DataFrame, other: pd.DataFrame, spec: LookupSpec
) -> tuple[pd.DataFrame, dict]:
    """Add *spec*'s columns from *other* to *df*, matched on the label column.

    Returns the widened table and a report of which label matched which row, so
    a person can check the join against the paper rather than trust it.
    """
    left_key, right_key = key_columns(spec)
    if left_key not in df.columns:
        raise ValueError(
            f"lookup key {left_key!r} is not a column of this table "
            f"({sorted(df.columns)})"
        )
    if right_key not in other.columns:
        raise ValueError(
            f"lookup key {right_key!r} is not a column of table {spec.table!r} "
            f"({sorted(other.columns)})"
        )

    wanted = list(spec.columns) if spec.columns else [
        c for c in other.columns if c != right_key
    ]
    unknown = [c for c in wanted if c not in other.columns]
    if unknown:
        raise ValueError(
            f"table {spec.table!r} has no column(s) {unknown} "
            f"(it has {sorted(other.columns)})"
        )
    clashing = [c for c in wanted if c in df.columns]
    if clashing:
        raise ValueError(
            f"lookup would overwrite column(s) {clashing} of the measurement table; "
            "name only the columns you need in `columns`"
        )

    index: dict[str, int] = {}
    for position, value in enumerate(other[right_key].tolist()):
        key = _norm(value)
        if not key:
            continue
        if key in index:
            raise ValueError(
                f"table {spec.table!r} lists {value!r} more than once in "
                f"{right_key!r}, so it does not say which row applies"
            )
        index[key] = position

    matched: dict[str, str] = {}
    missing: list[str] = []
    positions: list[Optional[int]] = []
    for value in df[left_key].tolist():
        key = _norm(value)
        if key in index:
            positions.append(index[key])
            matched[str(value)] = str(other[right_key].iloc[index[key]])
        else:
            positions.append(None)
            if str(value) not in missing:
                missing.append(str(value))

    if missing:
        raise ValueError(
            f"{missing} appear in {left_key!r} but not in {right_key!r} of table "
            f"{spec.table!r}, which lists {sorted(set(str(v) for v in other[right_key]))}. "
            "Without a match the composition would silently go missing."
        )

    out = df.copy()
    for column in wanted:
        source = other[column].tolist()
        out[column] = [source[p] for p in positions]  # type: ignore[index]

    return out, {
        "table": spec.table,
        "on": f"{left_key}={right_key}" if left_key != right_key else left_key,
        "columns": wanted,
        "matched": matched,
    }
