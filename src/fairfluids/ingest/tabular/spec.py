"""The mapping spec: a declarative description of what a table's columns mean.

A spec is written by hand (or scaffolded from a table, or emitted alongside a
generated template) and is the *only* configuration the ingest engine needs.
Values are never named in it — the engine copies numbers from cells verbatim.
That separation is deliberate: a mapping can be reviewed at a glance, and no
transcription step sits between the source table and the stored document.

Written as YAML::

    document:
      documentID: glyceline_water_density
    dataset:
      name: Densities of glyceline/water
    method:
      type: experimental
      name: Anton Paar DMA 4500 M
    compounds:
      water:    {commonName: Water, casNumber: "7732-18-5"}
      glycerol: {commonName: Glycerol, casNumber: "56-81-5"}
    columns:
      "T [K]":   {role: input,  quantity: temperature, unit: K}
      "rho":     {role: output, quantity: density, unit: kg/m3, uncertainty: u_rho}
      "u_rho":   {role: uncertainty}
      "x_water": {role: composition, compound: water}
    constants:
      - {quantity: pressure, value: 101.325, unit: kPa}
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .band import RowBandSpec
from .lookup import LookupSpec
from .reshape import ReshapeSpec

Role = Literal[
    "input", "output", "composition", "composition_ratio",
    "series_key", "uncertainty", "ignore",
]


class ColumnSpec(BaseModel):
    """What one spreadsheet column contains."""

    model_config = ConfigDict(extra="forbid")

    role: Role
    quantity: Optional[str] = Field(
        default=None, description="A QuantityKind value, e.g. 'temperature'."
    )
    unit: Optional[str] = Field(default=None, description="UCUM code, e.g. 'K', 'kg/m3'.")
    compound: Optional[str] = Field(
        default=None,
        description="For component-specific quantities and composition columns: "
        "the compoundID this column refers to.",
    )
    phase: Optional[str] = None
    uncertainty: Optional[str] = Field(
        default=None, description="Name of the column holding this column's uncertainty."
    )
    inline_uncertainty: bool = Field(
        default=False,
        description="Cells hold 'value ± uncertainty' in one field, as published "
        "tables usually print them. The split is done in code; do not retype "
        "the parts into separate columns.",
    )
    uncertainty_type: Optional[str] = Field(
        default=None,
        description="What the reported uncertainty means: 'standard', 'expanded', "
        "'combined' or 'repeatability'. Only set it if the paper says which — the "
        "default records it as standard, which is what most tables report.",
    )
    components: Optional[list[str]] = Field(
        default=None,
        description="For role='composition_ratio': the compoundID at each position "
        "of the ratio, in order. '1:8' with [betcl, gly] means one part betcl to "
        "eight parts glycerol.",
    )
    component_columns: Optional[list[str]] = Field(
        default=None,
        description="For role='composition_ratio' when the components differ per "
        "row: the columns holding their names, in the ratio's order. The names are "
        "resolved to compoundIDs through the mapping's `compound_names` block.",
    )

    @model_validator(mode="after")
    def _check(self) -> "ColumnSpec":
        if self.role in ("input", "output") and not self.quantity:
            raise ValueError(f"role={self.role!r} needs a `quantity`")
        if self.role in ("input", "output") and not self.unit:
            raise ValueError(f"role={self.role!r} needs a `unit` (UCUM code)")
        if self.role == "composition" and not self.compound:
            raise ValueError("role='composition' needs a `compound`")
        if self.role == "composition_ratio":
            if bool(self.components) == bool(self.component_columns):
                raise ValueError(
                    "role='composition_ratio' needs either `components` (the same "
                    "compounds in every row) or `component_columns` (their names "
                    "read per row), and not both"
                )
        elif self.components or self.component_columns:
            raise ValueError(
                "`components`/`component_columns` only apply to "
                "role='composition_ratio'"
            )
        if self.inline_uncertainty and self.uncertainty:
            raise ValueError(
                "set either `uncertainty` (a separate column) or `inline_uncertainty` "
                "(one cell holding both), not both"
            )
        return self


class ConstantSpec(BaseModel):
    """A quantity held fixed for every row of the table."""

    model_config = ConfigDict(extra="forbid")

    quantity: str
    value: float
    unit: str
    compound: Optional[str] = Field(
        default=None, description="For component-specific quantities."
    )


class CompoundSpec(BaseModel):
    """Identity of one compound. Only what is given is written."""

    model_config = ConfigDict(extra="forbid")

    commonName: Optional[str] = None
    iupacName: Optional[str] = None
    casNumber: Optional[str] = None
    standardInChIKey: Optional[str] = None
    smiles: Optional[str] = None
    molecularFormula: Optional[str] = None
    molecularWeight: Optional[float] = None
    pubChemID: Optional[int] = None


class MethodSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "experimental"
    name: Optional[str] = None
    description: Optional[str] = None
    software: Optional[str] = None


class CitationSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    doi: Optional[str] = None
    title: Optional[str] = None
    publicationYear: Optional[str] = None
    pubName: Optional[str] = None


class DocumentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documentID: str = "tabular_import"
    citation: Optional[CitationSpec] = None


class DataSetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = None
    description: Optional[str] = None


class SystemSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = None
    description: Optional[str] = None


class CompositionSpec(BaseModel):
    """A composition that is fixed for the whole table and stated outside it.

    Use this when the mixture is named in a caption rather than in a column
    ("Table 3: glyceline at x_water = 0.2"). Fractions must sum to 1 — the
    ingest never infers a remainder.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["mole_fraction", "mass_fraction", "volume_fraction"] = "mole_fraction"
    entry: dict[str, float] = Field(default_factory=dict)


class SeriesSpec(BaseModel):
    """How rows are grouped into Series — one physical sample each.

    A Series is one sample lineage (design principle 3), so rows measured on
    *different* samples must not share one. By default every distinct
    composition starts its own Series, which is what a table of "property vs.
    composition" actually represents: one prepared mixture per composition.

    Set ``in_situ`` only for a genuine titration — one sample whose composition
    was changed in place. Then composition becomes an input dimension of a
    single Series, as the schema prescribes for that case.
    """

    model_config = ConfigDict(extra="forbid")

    key: list[str] = Field(
        default_factory=list,
        description="Column(s) whose distinct values define a series. Combined "
        "with the composition columns unless `in_situ` is set.",
    )
    in_situ: bool = False


class TableSpec(BaseModel):
    """The whole mapping: table columns plus the context asked once."""

    model_config = ConfigDict(extra="forbid")

    document: DocumentSpec = Field(default_factory=DocumentSpec)
    dataset: DataSetSpec = Field(default_factory=DataSetSpec)
    system: SystemSpec = Field(default_factory=SystemSpec)
    series: SeriesSpec = Field(default_factory=SeriesSpec)
    method: Optional[MethodSpec] = None
    compounds: dict[str, CompoundSpec] = Field(default_factory=dict)
    compound_names: dict[str, str] = Field(
        default_factory=dict,
        description="Compound names as *printed in the table* → compoundID, e.g. "
        "{'Glycolic acid (hydroxyacetic acid)': 'ga'}. Needed when a "
        "composition_ratio column reads its components from other columns.",
    )
    columns: dict[str, ColumnSpec] = Field(default_factory=dict)
    constants: list[ConstantSpec] = Field(default_factory=list)
    composition: Optional[CompositionSpec] = None
    row_band: Optional["RowBandSpec"] = Field(
        default=None,
        description="For a table that writes a coordinate as a band label on its own "
        "row ('T = 293.15 K') instead of in a column: read it into a new column, "
        "carried down to the rows the band heads. `columns:` then describes that "
        "column. Applied first, so the lookup and the melt see one row per "
        "measurement.",
    )
    reshape: Optional["ReshapeSpec"] = Field(
        default=None,
        description="For a table whose header encodes a coordinate (one column per "
        "composition, say): melt it to long form before mapping. `columns` then "
        "describes the melted table, not the file's.",
    )
    lookup: Optional["LookupSpec"] = Field(
        default=None,
        description="Bring columns from another table of the same paper alongside "
        "the measurements, matched on a shared sample label — the usual case being "
        "a formulation table that states what each sample is. `columns` then "
        "describes the joined table.",
    )

    # -- derived views ---------------------------------------------------

    def by_role(self, *roles: str) -> dict[str, ColumnSpec]:
        return {c: s for c, s in self.columns.items() if s.role in roles}

    @property
    def composition_columns(self) -> dict[str, ColumnSpec]:
        return self.by_role("composition")

    @property
    def ratio_columns(self) -> dict[str, ColumnSpec]:
        return self.by_role("composition_ratio")

    @model_validator(mode="after")
    def _check(self) -> "TableSpec":
        # "must measure something" is an *ingest* precondition, not a property of
        # the data structure: a scaffolded draft is allowed to be incomplete so a
        # human can finish it. build_document enforces it.
        known = set(self.columns)
        for col, s in self.columns.items():
            if s.uncertainty and s.uncertainty not in known:
                raise ValueError(
                    f"column {col!r} names uncertainty column {s.uncertainty!r}, "
                    "which is not in `columns`"
                )
            if s.compound and s.compound not in self.compounds:
                raise ValueError(
                    f"column {col!r} refers to compound {s.compound!r}, "
                    f"which is not declared in `compounds` ({sorted(self.compounds)})"
                )
            for cid in s.components or []:
                if cid not in self.compounds:
                    raise ValueError(
                        f"column {col!r} names ratio component {cid!r}, "
                        f"which is not declared in `compounds` ({sorted(self.compounds)})"
                    )
            for other in s.component_columns or []:
                if other not in known:
                    raise ValueError(
                        f"column {col!r} reads its components from {other!r}, "
                        "which is not in `columns`"
                    )
        unknown_names = set(self.compound_names.values()) - set(self.compounds)
        if unknown_names:
            raise ValueError(
                f"`compound_names` maps to undeclared compound(s) {sorted(unknown_names)}"
            )
        if self.ratio_columns and self.composition_columns:
            raise ValueError(
                "the mapping gives both composition fractions and a composition "
                "ratio — the schema allows exactly one encoding per fact"
            )
        for c in self.constants:
            if c.compound and c.compound not in self.compounds:
                raise ValueError(f"constant refers to undeclared compound {c.compound!r}")
        if self.composition:
            if self.composition_columns:
                raise ValueError(
                    "the mapping gives both a fixed `composition:` and composition "
                    "columns — the schema allows exactly one encoding per fact"
                )
            unknown = set(self.composition.entry) - set(self.compounds)
            if unknown:
                raise ValueError(f"`composition` names undeclared compound(s) {sorted(unknown)}")
        for key in self.series.key:
            if key not in known:
                raise ValueError(f"series.key names unknown column {key!r}")
        if self.row_band is not None:
            self._check_row_band(known)
        return self

    def _check_row_band(self, known: set[str]) -> None:
        """The band column must be mapped, and say the same thing twice or once.

        A band read into a column nothing describes is the quiet failure this
        block exists to prevent: the coordinate would be lifted off every row and
        then dropped on the floor. `row_band.quantity`/`unit` are optional and
        only for the reader — where they overlap with `columns`, they must agree.
        """
        band = self.row_band
        assert band is not None
        if band.into not in known:
            raise ValueError(
                f"`row_band` reads the band label into column {band.into!r}, which "
                "`columns` does not describe, so the coordinate would be read off "
                f"every row and then dropped. Add {band.into!r} to `columns`."
            )
        declared = self.columns[band.into]
        for field, mine, theirs in (
            ("quantity", band.quantity, declared.quantity),
            ("unit", band.unit, declared.unit),
        ):
            if mine and theirs and mine != theirs:
                raise ValueError(
                    f"`row_band` calls the band {field} {mine!r} but `columns` "
                    f"[{band.into!r}] says {theirs!r} — they describe one column"
                )


def load_spec(source: Any) -> TableSpec:
    """Load a :class:`TableSpec` from a path, a YAML/JSON string, or a dict."""
    import json
    from pathlib import Path

    if isinstance(source, TableSpec):
        return source
    if isinstance(source, dict):
        return TableSpec.model_validate(source)

    text = None
    path = Path(source) if isinstance(source, (str, Path)) else None
    if path is not None and path.exists():
        text = path.read_text(encoding="utf-8")
    elif isinstance(source, str):
        text = source
    if text is None:
        raise FileNotFoundError(f"mapping spec not found: {source!r}")

    try:
        import yaml

        data = yaml.safe_load(text)
    except ImportError:  # pragma: no cover - PyYAML ships with the extra
        data = json.loads(text)
    return TableSpec.model_validate(data)


def dump_spec(spec: TableSpec) -> str:
    """Serialize a spec back to YAML, omitting everything left unset."""
    import yaml

    data = spec.model_dump(exclude_none=True, exclude_defaults=False)
    # Drop empty containers so a scaffolded file stays readable.
    data = {k: v for k, v in data.items() if v not in ({}, [], None)}
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
