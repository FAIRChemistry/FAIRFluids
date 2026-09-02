"""Melt a wide table into the long form the engine maps.

Published tables are usually wide: one column per composition or per pressure,
with the varied coordinate written in the *header* rather than in a cell —

    T / K     x1 = 0.25   x1 = 0.20
    293.15    1.1902      1.1703

Reading that requires interpreting "x1 = 0.25", which is exactly the kind of
judgement a person (or a model) should make once, explicitly, and a machine
should then apply to every row. So the reshape is declared:

    reshape:
      id_columns: ["T / K"]
      value_column: "density"
      columns:
        "x1 = 0.25": {"mole_fraction(chcl)": 0.25, "mole_fraction(glycerol)": 0.75}
        "x1 = 0.20": {"mole_fraction(chcl)": 0.20, "mole_fraction(glycerol)": 0.80}

The declaration names what each column *means*; the melt itself moves the
numbers, untouched, out of the cells. No value is ever restated in the spec —
only the coordinates the header encodes, which are not measurements.
"""

from __future__ import annotations

from typing import Optional

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReshapeSpec(BaseModel):
    """How to turn a wide table into one row per measurement."""

    model_config = ConfigDict(extra="forbid")

    id_columns: list[str] = Field(
        default_factory=list,
        description="Columns repeated on every melted row (the varied coordinate, "
        "e.g. temperature).",
    )
    value_column: str = Field(
        description="Name of the column the melted values land in — map this as the "
        "measured property."
    )
    columns: dict[str, dict[str, float]] = Field(
        description="For each wide column: the fixed coordinates its header encodes, "
        "as {new column name: value}."
    )

    @model_validator(mode="after")
    def _check(self) -> "ReshapeSpec":
        if not self.columns:
            raise ValueError("`reshape` needs at least one wide column")
        widths = {tuple(sorted(v)) for v in self.columns.values()}
        if len(widths) > 1:
            raise ValueError(
                "every wide column must encode the same set of coordinates; got "
                f"{sorted(widths)}"
            )
        if self.value_column in self.id_columns:
            raise ValueError(f"`value_column` {self.value_column!r} is also an id column")
        return self


def apply_reshape(df: pd.DataFrame, spec: ReshapeSpec) -> pd.DataFrame:
    """Melt *df* according to *spec*, returning the long table."""
    missing = [c for c in list(spec.columns) + spec.id_columns if c not in df.columns]
    if missing:
        raise ValueError(
            f"reshape names column(s) {missing} that the table does not have. "
            f"Table columns: {list(df.columns)}"
        )

    coordinate_names = sorted(next(iter(spec.columns.values())))
    frames = []
    for column, coordinates in spec.columns.items():
        part = df[spec.id_columns].copy()
        part[spec.value_column] = df[column]
        for name in coordinate_names:
            part[name] = coordinates.get(name)
        frames.append(part)

    out = pd.concat(frames, ignore_index=True)
    # A wide table's blank cells mean "not measured at this combination".
    return out.dropna(subset=[spec.value_column]).reset_index(drop=True)


def describe_reshape(df: pd.DataFrame, spec: Optional[ReshapeSpec]) -> str:
    if spec is None:
        return "no reshape"
    return (
        f"{len(spec.columns)} wide column(s) melted into {spec.value_column!r}, "
        f"keeping {spec.id_columns}"
    )
