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

from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .band import RowBandSpec
from .layout import FootnotePolicy, LayoutSpec
from .lookup import LookupSpec
from .reshape import ReshapeSpec

Role = Literal[
    "input", "output", "composition", "composition_ratio",
    "series_key", "uncertainty", "preparation", "sample", "storage", "phase",
    "ignore",
]

#: Fields of ``SampleStorage`` a table column can fill (role='storage'), and
#: whether the value is a number with a unit. Storage is per series: one
#: sample can be measured at several ages, each with its own water content.
STORAGE_FIELDS: dict[str, bool] = {
    "duration": True,
    "waterContent": True,
    "temperature": True,
    "container": False,
    "atmosphere": False,
    "lightExposure": False,
    "stabilityObservation": False,
}

#: Fields of ``Preparation`` a table column can fill, and whether the value is
#: a number with a unit. A formulation table routinely prints how the sample
#: was made next to what it is made of, and that is not a measurement: it
#: describes the sample rather than being measured on it.
PREPARATION_FIELDS: dict[str, bool] = {
    "temperature": True,
    "waterContent": True,
    "method": False,
    "description": False,
    "atmosphere": False,
    "dryingProcedure": False,
    "purityControl": False,
}


class ColumnSpec(BaseModel):
    """What one spreadsheet column contains."""

    model_config = ConfigDict(extra="forbid")

    role: Role
    quantity: Optional[str] = Field(
        default=None, description="A QuantityKind value, e.g. 'temperature'."
    )
    unit: Optional[str] = Field(default=None, description="UCUM code, e.g. 'K', 'kg/m3'.")
    scale: Optional[float] = Field(
        default=None,
        description="Factor the printed cell is multiplied by to give the value in "
        "`unit`. A header reading 'V_m^E (x 10^6 m3 mol-1)' prints the value "
        "multiplied by a million, so the factor here is the inverse: `scale: 1e-6`, "
        "`unit: m3/mol`. Declared rather than folded into the numbers, so the cell "
        "and the document still hold the same digits. It applies to the column's "
        "per-row uncertainty too, which is printed at the same scale — but not to "
        "an entry in `uncertainties:`, which is written in `unit` directly.",
    )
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
    field: Optional[str] = Field(
        default=None,
        description="For role='preparation': which field of the sample's "
        f"Preparation the column fills — one of {sorted(PREPARATION_FIELDS)}. "
        "Use it for a column that describes how the sample was made (the "
        "temperature it was synthesised at) rather than something measured on it. "
        "For role='storage': which field of the series' SampleStorage — one of "
        f"{sorted(STORAGE_FIELDS)} (the sample's age and water content at use).",
    )
    method: Optional[str] = Field(
        default=None,
        description="For role='output': the key in `methods` of the method this "
        "property was measured with, when it is not the table's `method` (a "
        "viscosity from a rheometer next to a density from a densimeter).",
    )

    @model_validator(mode="after")
    def _check(self) -> "ColumnSpec":
        if self.role in ("input", "output") and not self.quantity:
            raise ValueError(f"role={self.role!r} needs a `quantity`")
        if self.role in ("input", "output") and not self.unit:
            raise ValueError(f"role={self.role!r} needs a `unit` (UCUM code)")
        if self.scale is not None:
            if self.role not in ("input", "output"):
                raise ValueError(
                    f"`scale` applies to a measured or varied quantity, not to a "
                    f"{self.role!r} column"
                )
            if self.scale == 0:
                raise ValueError("`scale` of 0 would erase every value in the column")
        if self.role in ("preparation", "storage"):
            fields = PREPARATION_FIELDS if self.role == "preparation" else STORAGE_FIELDS
            if self.field not in fields:
                raise ValueError(
                    f"role={self.role!r} needs a `field`, one of "
                    f"{sorted(fields)} (got {self.field!r})"
                )
            if fields[self.field] and not self.unit:
                raise ValueError(f"{self.role} field {self.field!r} needs a `unit`")
        elif self.field:
            raise ValueError("`field` only applies to role='preparation' or 'storage'")
        if self.method and self.role != "output":
            raise ValueError("`method` only applies to role='output'")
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


class UncertaintySpec(BaseModel):
    """An uncertainty the paper states once, for a whole column.

    Thermophysical tables print the uncertainties in a footnote rather than in
    a column — *"Standard uncertainties are u(T) = 0.05 K, u(ρ) = 0.05
    g·cm⁻³"* — and it applies to every value above it. There is no column to
    point `ColumnSpec.uncertainty` at, so without this the whole statement had
    to be dropped.

    Keep the footnote in `quote`: it is the only record of where the number
    came from, and it lands in `Uncertainty.source`.
    """

    model_config = ConfigDict(extra="forbid")

    value: float = Field(description="The uncertainty, in the column's own unit.")
    unit: Optional[str] = Field(
        default=None,
        description="UCUM code, which must be the column's — the uncertainty is "
        "not converted. Omit it for a composition column.",
    )
    type: Optional[str] = Field(
        default=None,
        description="'standard', 'expanded', 'combined' or 'standard_deviation'. "
        "Defaults to standard, which is what these footnotes report.",
    )
    quote: Optional[str] = Field(
        default=None,
        description="The footnote, verbatim. Recorded as the uncertainty's source.",
    )

    @model_validator(mode="after")
    def _check(self) -> "UncertaintySpec":
        if self.value <= 0:
            raise ValueError(f"an uncertainty must be positive, got {self.value}")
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
    uncertainty: Optional[UncertaintySpec] = Field(
        default=None,
        description="The uncertainty of the fixed value, as the table's footnote "
        "states it — 'u(P) = 0.5 kPa' for a pressure held at 101.325 kPa.",
    )
    quote: Optional[str] = Field(
        default=None,
        description="Where the paper states the value, verbatim ('measured at "
        "101.325 kPa'). The PDF-extraction checks require it: a number typed "
        "into a mapping must stand in the source.",
    )


class PurificationStepSpec(BaseModel):
    """One stage of a lot's purification history (schema: PurificationStep)."""

    model_config = ConfigDict(extra="forbid")

    step: Optional[int] = Field(default=None, description="Ordinal; defaults to the position.")
    purificationMethod: list[str] = Field(default_factory=list)
    purity: Optional[float] = Field(default=None, description="Percent, in (0, 100].")
    purityBasis: Optional[Literal["mole_fraction", "mass_fraction", "volume_fraction"]] = None
    waterMassPercent: Optional[float] = None
    waterMolePercent: Optional[float] = None
    halideMassPercent: Optional[float] = None
    halideMolePercent: Optional[float] = None
    analysisMethod: list[str] = Field(
        default_factory=list,
        description="How the values were determined; 'Stated by supplier' for a "
        "certificate of analysis.",
    )


class LotSpec(BaseModel):
    """A lot of a source chemical (schema: ChemicalLot)."""

    model_config = ConfigDict(extra="forbid")

    lotID: Optional[str] = Field(
        default=None, description="Defaults to '<compoundID>_lot_<n>'."
    )
    source: Optional[str] = Field(
        default=None, description="A LotSource value, e.g. 'commercial'."
    )
    status: Optional[str] = None
    supplier: Optional[str] = None
    productNumber: Optional[str] = None
    lotNumber: Optional[str] = None
    step: list[PurificationStepSpec] = Field(default_factory=list)
    externalReference: list[dict[str, str]] = Field(
        default_factory=list,
        description="Links, e.g. a certificate or an XDL drying protocol: "
        "{referenceID, type, identifier, description}.",
    )


class CompoundSpec(BaseModel):
    """Identity of one compound. Only what is given is written."""

    model_config = ConfigDict(extra="forbid")

    commonName: Optional[str] = None
    iupacName: Optional[str] = None
    casNumber: Optional[str] = None
    standardInChI: Optional[str] = None
    standardInChIKey: Optional[str] = None
    smiles: Optional[str] = None
    molecularFormula: Optional[str] = None
    molecularWeight: Optional[float] = None
    pubChemID: Optional[int] = None
    role: Optional[str] = Field(
        default=None,
        description="A ComponentRole value for this compound in the measured "
        "system, e.g. 'hba' / 'hbd' for the acceptor and donor of a DES.",
    )
    lot: list[LotSpec] = Field(
        default_factory=list, description="The lots of this compound that were used."
    )


class KeyValueSpec(BaseModel):
    """A method setting (schema: KeyValue)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    value: Optional[str] = None
    numericValue: Optional[float] = None
    unit: Optional[str] = Field(default=None, description="UCUM code of numericValue.")


class MethodSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "experimental"
    name: Optional[str] = None
    description: Optional[str] = None
    software: Optional[str] = None
    parameter: list[KeyValueSpec] = Field(
        default_factory=list,
        description="Fixed settings: a rheometer's shear rate, pHScale = apparent …",
    )


class WeighingSpec(BaseModel):
    """The mass of one compound's lot weighed in (schema: Weighing)."""

    model_config = ConfigDict(extra="forbid")

    mass: float
    unit: str = Field(default="g", description="UCUM code of mass and balanceResolution.")
    balanceResolution: Optional[float] = None
    lot: Optional[str] = Field(
        default=None, description="The lotID; defaults to the compound's only lot."
    )


class NominalCompositionSpec(BaseModel):
    """What a sample was made to be (schema: Preparation.nominalComposition).

    A molar ratio, fractions of the whole, or both: the ratio fixes the
    proportions within its compounds (a eutectic solvent at 1:2), the fractions
    are the shares of the others (20 wt% of added water).
    """

    model_config = ConfigDict(extra="forbid")

    ratio: dict[str, float] = Field(
        default_factory=dict, description="Molar parts per compoundID, e.g. {chcl: 1, glycerol: 2}."
    )
    type: Literal["mole_fraction", "mass_fraction"] = Field(
        default="mole_fraction", description="What `entry` holds."
    )
    entry: dict[str, float] = Field(
        default_factory=dict, description="Fraction of the whole per compoundID."
    )

    @model_validator(mode="after")
    def _check(self) -> "NominalCompositionSpec":
        if not (self.ratio or self.entry):
            raise ValueError("`nominalComposition` needs a `ratio`, an `entry`, or both")
        if any(not (v >= 0 and v < float("inf")) for v in [*self.ratio.values(), *self.entry.values()]):
            raise ValueError("`nominalComposition`: parts and fractions are zero or positive numbers")
        if self.ratio and not any(self.ratio.values()):
            raise ValueError("`nominalComposition`: every part of the ratio is 0")
        return self


class PreparationSpec(BaseModel):
    """How a sample was prepared (schema: Preparation)."""

    model_config = ConfigDict(extra="forbid")

    method: Optional[str] = None
    description: Optional[str] = None
    temperature: Optional[float] = None
    temperatureUnit: Optional[str] = None
    atmosphere: Optional[str] = None
    dryingProcedure: Optional[str] = None
    purityControl: Optional[str] = None
    waterContent: Optional[float] = None
    waterContentUnit: Optional[str] = None
    waterContentMethod: Optional[str] = Field(
        default=None, description="Key in `methods` of the water-content method."
    )
    sourceLot: list[str] = Field(
        default_factory=list,
        description="The lotIDs mixed. Defaults to the only lot of each compound "
        "in the sample's composition.",
    )
    weighing: dict[str, WeighingSpec] = Field(
        default_factory=dict, description="Weighed mass per compoundID."
    )
    nominalComposition: Optional[NominalCompositionSpec] = None


class SampleSpec(BaseModel):
    """One prepared batch (schema: Sample), referenced by a `sample` column."""

    model_config = ConfigDict(extra="forbid")

    description: Optional[str] = None
    preparedAt: Optional[str] = Field(default=None, description="ISO 8601 date or date-time.")
    derivedFrom: Optional[str] = Field(
        default=None, description="Key in `samples` of the batch this one was recovered from."
    )
    reuseCycle: Optional[int] = None
    recoveryMethod: Optional[str] = None
    recoveredFraction: Optional[float] = None
    preparation: Optional[PreparationSpec] = None
    externalReference: list[dict[str, str]] = Field(
        default_factory=list,
        description="Links, e.g. an NMR spectrum of the batch (type 'spectral') "
        "or its XDL preparation protocol (type 'xdl').",
    )


class StorageSpec(BaseModel):
    """Storage shared by every series (schema: SampleStorage); `storage`
    columns override it per series."""

    model_config = ConfigDict(extra="forbid")

    container: Optional[str] = None
    atmosphere: Optional[str] = None
    temperature: Optional[float] = None
    temperatureUnit: Optional[str] = None
    lightExposure: Optional[str] = None
    duration: Optional[float] = None
    durationUnit: Optional[str] = None
    waterContent: Optional[float] = None
    waterContentUnit: Optional[str] = None
    waterContentMethod: Optional[str] = Field(
        default=None, description="Key in `methods` of the water-content method."
    )
    stabilityObservation: Optional[str] = None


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


#: Molality — mol per kg of *solvent* — is the one non-fraction composition a
#: mapping may state: it converts to mole fractions with molar masses alone
#: (no density). Amount per kg of *solution* is a different quantity with the
#: same unit, and is not accepted under this name.
MOLALITY = "molality"
MOLALITY_UNIT = "mol/kg"


def _check_molality_unit(unit: Optional[str], *, where: str) -> None:
    from fairfluids.core.units import compatible

    if not unit or not compatible(unit, MOLALITY_UNIT):
        raise ValueError(
            f"{where}: a molality is stated in mol/kg (or mmol/kg), got {unit!r}. "
            "Check that the paper means per kg of solvent — an amount per kg of "
            "solution has the same unit and is a different quantity."
        )


class CompositionSpec(BaseModel):
    """A composition that is fixed for the whole table and stated outside it.

    Use this when the mixture is named in a caption rather than in a column
    ("Table 3: glyceline at x_water = 0.2"). Fractions must sum to 1 — the
    ingest never infers a remainder — unless a `composition_ratio` column
    states the rest: then they are the shares of the compounds outside the
    ratio (the water content of a eutectic solvent prepared at 1:2).
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["mole_fraction", "mass_fraction", "volume_fraction", "molality"] = (
        "mole_fraction"
    )
    entry: dict[str, float] = Field(default_factory=dict)
    unit: Optional[str] = Field(
        default=None,
        description="For type 'molality' only: the unit of the entries, mol/kg "
        "(the default) or mmol/kg. Molality is per kg of *solvent*; see `solvent`.",
    )
    quote: Optional[str] = Field(
        default=None,
        description="The caption or sentence that states the composition, verbatim. "
        "The PDF-extraction checks require every fraction (or its complement) in it.",
    )

    @model_validator(mode="after")
    def _check(self) -> "CompositionSpec":
        if self.type == MOLALITY:
            _check_molality_unit(self.unit or MOLALITY_UNIT, where="`composition`")
        elif self.unit not in (None, "1"):
            raise ValueError(
                f"`composition` of type {self.type!r} is dimensionless; `unit` is "
                "only for type 'molality'"
            )
        return self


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
    phase: Optional[str] = Field(
        default=None,
        description="The phase state of every sample at use (a Phase value, e.g. "
        "'liquid'): MIDES asks for the appearance at the measuring temperature.",
    )


class TableSpec(BaseModel):
    """The whole mapping: table columns plus the context asked once."""

    model_config = ConfigDict(extra="forbid")

    document: DocumentSpec = Field(default_factory=DocumentSpec)
    dataset: DataSetSpec = Field(default_factory=DataSetSpec)
    system: SystemSpec = Field(default_factory=SystemSpec)
    series: SeriesSpec = Field(default_factory=SeriesSpec)
    method: Optional[MethodSpec] = None
    methods: dict[str, MethodSpec] = Field(
        default_factory=dict,
        description="Further methods by key: one per property measured with a "
        "different instrument, and the water-content method of samples and storage.",
    )
    compounds: dict[str, CompoundSpec] = Field(default_factory=dict)
    samples: dict[str, SampleSpec] = Field(
        default_factory=dict,
        description="The prepared batches by sampleID. A `sample` column says "
        "which batch each row was measured on; several series may share one.",
    )
    storage: Optional[StorageSpec] = None
    water_basis: Optional[Literal["nominal", "water_included"]] = Field(
        default=None,
        description="'water_included' when the composition columns hold the water "
        "as measured (Karl Fischer) — MIDES reports the solvent as used.",
    )
    compound_names: dict[str, str] = Field(
        default_factory=dict,
        description="Compound names as *printed in the table* → compoundID, e.g. "
        "{'Glycolic acid (hydroxyacetic acid)': 'ga'}. Needed when a "
        "composition_ratio column reads its components from other columns.",
    )
    columns: dict[str, ColumnSpec] = Field(default_factory=dict)
    uncertainties: dict[str, UncertaintySpec] = Field(
        default_factory=dict,
        description="Uncertainties the table states once in a footnote instead of "
        "in a column, keyed by the column each applies to. Every value in that "
        "column gets it. Use `ColumnSpec.uncertainty` instead when the table has "
        "a column of its own, and `inline_uncertainty` when one cell holds both.",
    )
    constants: list[ConstantSpec] = Field(default_factory=list)
    composition: Optional[CompositionSpec] = None
    solvent: list[str] = Field(
        default_factory=list,
        description="For molalities (mol per kg of solvent): the compound(s) the "
        "kilogram refers to. Needed only when it does not follow from the "
        "mapping — a composition_ratio is the solvent itself (a salt in a "
        "eutectic solvent), and otherwise the one declared compound nothing else "
        "is stated for is taken. A solvent of several compounds needs its "
        "composition, given as a composition_ratio.",
    )
    layout: Optional["LayoutSpec"] = Field(
        default=None,
        description="Repairs to the parsed table before anything is read from it: "
        "which row holds the column names, and which columns continue downwards "
        "where a merged cell left them blank. `columns` then describes the "
        "repaired table.",
    )
    footnotes: dict[str, FootnotePolicy] = Field(
        default_factory=dict,
        description="What each footnote marker printed on a value means: 'keep' "
        "if the footnote does not affect what the number is, 'drop' if the value "
        "is not this paper's measurement (\"taken from our previous study\"). A "
        "marker the mapping does not declare stops the ingest — read the "
        "footnote, because it can say the value belongs to someone else.",
    )
    row_band: Optional["RowBandSpec"] = Field(
        default=None,
        description="For a table that writes a coordinate as a band label on its own "
        "row ('T = 293.15 K') instead of in a column: read it into a new column, "
        "carried down to the rows the band heads. `columns:` then describes that "
        "column. Applied right after `layout`, so the lookup and the melt see one "
        "row per measurement.",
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

    @property
    def preparation_columns(self) -> dict[str, ColumnSpec]:
        return self.by_role("preparation")

    @property
    def storage_columns(self) -> dict[str, ColumnSpec]:
        return self.by_role("storage")

    def lot_ids(self) -> dict[str, list[str]]:
        """compoundID -> its lotIDs, defaults filled in."""
        return {
            cid: [lot.lotID or f"{cid}_lot_{n}" for n, lot in enumerate(c.lot, 1)]
            for cid, c in self.compounds.items()
        }

    def _check_samples(self) -> None:
        for role, what in (("sample", "name the sample"), ("phase", "state the phase")):
            if len(self.by_role(role)) > 1:
                raise ValueError(f"only one column can {what} (role={role!r})")
        method_keys = set(self.methods)
        for col, s in self.columns.items():
            if s.method and s.method not in method_keys:
                raise ValueError(f"column {col!r} names method {s.method!r}, not in `methods`")
        lots = {lid for ids in self.lot_ids().values() for lid in ids}
        for sid, sample in self.samples.items():
            if sample.derivedFrom and sample.derivedFrom not in self.samples:
                raise ValueError(f"sample {sid!r} is derived from {sample.derivedFrom!r}, "
                                 "which is not in `samples`")
            prep = sample.preparation
            if prep is None:
                continue
            if prep.waterContentMethod and prep.waterContentMethod not in method_keys:
                raise ValueError(f"sample {sid!r}: waterContentMethod "
                                 f"{prep.waterContentMethod!r} is not in `methods`")
            for lid in prep.sourceLot:
                if lid not in lots:
                    raise ValueError(f"sample {sid!r} names lot {lid!r}, which no compound has")
            nominal = prep.nominalComposition
            for cid in [*nominal.ratio, *nominal.entry] if nominal else []:
                if cid not in self.compounds:
                    raise ValueError(f"sample {sid!r}: nominalComposition names undeclared "
                                     f"compound {cid!r}")
            for cid, w in prep.weighing.items():
                if cid not in self.compounds:
                    raise ValueError(f"sample {sid!r} weighs undeclared compound {cid!r}")
                if w.lot and w.lot not in self.lot_ids()[cid]:
                    raise ValueError(f"sample {sid!r}: lot {w.lot!r} is not a lot of {cid!r}")
        if self.storage and self.storage.waterContentMethod \
                and self.storage.waterContentMethod not in method_keys:
            raise ValueError(f"storage: waterContentMethod {self.storage.waterContentMethod!r} "
                             "is not in `methods`")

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
        # Carrying a value down is safe for what *describes* a sample and never
        # for what was measured on it: a blank measurement cell means the paper
        # reports no value there, and repeating the one above fabricates a
        # number that every later check would then happily confirm.
        for col in (self.layout.fill_down if self.layout else []):
            role = self.columns[col].role if col in self.columns else None
            if role in ("input", "output", "uncertainty", "composition"):
                raise ValueError(
                    f"fill_down names {col!r}, a {role!r} column. A blank cell "
                    "there means the paper reports no value, so filling it "
                    "would invent a measurement."
                )

        for col, u in self.uncertainties.items():
            if col not in known:
                raise ValueError(
                    f"`uncertainties` names column {col!r}, which is not in `columns`"
                )
            s = self.columns[col]
            if s.role not in ("input", "output", "composition"):
                raise ValueError(
                    f"`uncertainties` names {col!r}, a {s.role!r} column. An "
                    "uncertainty belongs to a measured or stated value."
                )
            if s.uncertainty or s.inline_uncertainty:
                raise ValueError(
                    f"column {col!r} already reports its own uncertainty per row, so "
                    "the footnote's value cannot also apply to it. Keep the per-row "
                    "one — it is more specific — and drop the entry here."
                )
            # The stated unit has to be the column's: converting an uncertainty
            # behind the author's back is how 0.05 K becomes 0.05 °C.
            if s.role == "composition" and s.quantity != MOLALITY:
                if u.unit not in (None, "1"):
                    raise ValueError(
                        f"`uncertainties[{col!r}]` gives unit {u.unit!r} for a "
                        "composition column, which is dimensionless"
                    )
            elif u.unit != s.unit:
                raise ValueError(
                    f"`uncertainties[{col!r}]` is stated in {u.unit!r} but the column "
                    f"is in {s.unit!r}. State it in the column's unit — the ingest "
                    "does not convert an uncertainty."
                )

        unknown_names = set(self.compound_names.values()) - set(self.compounds)
        if unknown_names:
            raise ValueError(
                f"`compound_names` maps to undeclared compound(s) {sorted(unknown_names)}"
            )
        self._check_ratio_and_shares()
        self._check_molality()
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
        self._check_samples()
        if self.row_band is not None:
            self._check_row_band(known)
        return self

    def _check_ratio_and_shares(self) -> None:
        """A ratio and fractions describe one sample together, not twice.

        The ratio fixes the proportions *within* its compounds (a DES at 1:2);
        fractions — columns or a fixed `composition:` — are *shares of the
        whole* for the other compounds (its water content). A compound in both
        would be stated twice. Where the ratio names its compounds per row,
        the engine checks the same row by row.
        """
        shares ={s.compound for s in self.composition_columns.values()}
        if self.composition:
            shares |= set(self.composition.entry)
        for col, s in self.ratio_columns.items():
            both = sorted(shares & set(s.components or []))
            if both:
                raise ValueError(
                    f"{both} is in the ratio {col!r} and also given as a fraction. "
                    "The ratio fixes the proportions within its compounds, the "
                    "fractions are the shares of the other compounds — a compound "
                    "belongs to one of them"
                )

    def _check_molality(self) -> None:
        """Molality is a composition, stated per kg of a known solvent."""
        molal_cols = {
            c: s for c, s in self.composition_columns.items() if s.quantity == MOLALITY
        }
        for col, s in molal_cols.items():
            _check_molality_unit(s.unit, where=f"column {col!r}")
        for col, s in self.columns.items():
            if s.role == "composition" and s.quantity != MOLALITY and s.unit not in (None, "1"):
                raise ValueError(
                    f"column {col!r}: a fraction is dimensionless, so `unit` is "
                    f"'1' or omitted, got {s.unit!r}"
                )
            if s.role == "input" and s.quantity == MOLALITY and not self.series.in_situ:
                # Each molality is a different prepared sample, and a sample's
                # composition is stored as mole fractions (decision 7.2).
                raise ValueError(
                    f"column {col!r} gives a molality as an input axis. Rows of "
                    "different molality are different samples: declare it "
                    "`role: composition` with its `compound`, and it is stored as "
                    "mole fractions. An input axis is only right for a titration "
                    "(`series.in_situ`)."
                )
        molal_fixed = self.composition is not None and self.composition.type == MOLALITY
        # A molality held for the whole table is a composition too: it is
        # resolved with the rest into mole fractions (except in a titration,
        # where it stays a fixed condition next to the composition axis).
        molal_constants = [c for c in self.constants if c.quantity == MOLALITY]
        for c in molal_constants:
            if not c.compound:
                raise ValueError(
                    "a molality constant needs its `compound`: it is the amount of "
                    "that compound per kg of solvent"
                )
            _check_molality_unit(c.unit, where=f"constant molality of {c.compound!r}")
        unknown = sorted(set(self.solvent) - set(self.compounds))
        if unknown:
            raise ValueError(f"`solvent` names undeclared compound(s) {unknown}")
        if self.solvent and not (molal_cols or molal_fixed or molal_constants):
            raise ValueError(
                "`solvent` is read for molalities only, and the mapping states none"
            )
        stated = {s.compound for s in molal_cols.values()}
        if molal_fixed:
            stated |= set(self.composition.entry)  # type: ignore[union-attr]
        twice = sorted(stated & {c.compound for c in molal_constants})
        if twice:
            raise ValueError(f"{twice} is given a molality twice (a constant and a column "
                             "or the fixed `composition:`)")
        stated |= {c.compound for c in molal_constants}  # type: ignore[misc]
        both = sorted(stated & set(self.solvent))
        if both:
            raise ValueError(
                f"{both} is given a molality and named as the solvent; a molality "
                "is an amount per kg of the *other* compounds"
            )
        for col, s in self.ratio_columns.items():
            in_ratio = sorted(stated & set(s.components or []))
            if in_ratio:
                raise ValueError(
                    f"{in_ratio} is in the ratio {col!r} and also given a molality. "
                    "Next to a molality the ratio describes the solvent, and a "
                    "molality is an amount per kg of the other compounds"
                )
            if self.solvent and s.components and set(self.solvent) != set(s.components):
                raise ValueError(
                    f"`solvent` {self.solvent} differs from the compounds of the ratio "
                    f"{col!r} {s.components}; next to a molality the ratio describes "
                    "the solvent, so give one or make them agree"
                )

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


def _exists(path: Path) -> bool:
    """Does this name a file on disk?

    A spec handed over as YAML text is also a ``str``, so it reaches here as a
    candidate path. Anything the OS refuses to even look up — a component over
    NAME_MAX, a path over PATH_MAX — is not a filename; say so rather than
    letting the ENAMETOOLONG out, so the caller falls through to parsing it.
    """
    try:
        return path.exists()
    except OSError:
        return False


def load_spec(source: Any) -> TableSpec:
    """Load a :class:`TableSpec` from a path, a YAML/JSON string, or a dict."""
    import json

    if isinstance(source, TableSpec):
        return source
    if isinstance(source, dict):
        return TableSpec.model_validate(source)

    text = None
    path = Path(source) if isinstance(source, (str, Path)) else None
    if path is not None and _exists(path):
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
