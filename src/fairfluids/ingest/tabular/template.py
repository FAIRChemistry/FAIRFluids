"""Generate a pre-structured workbook for scientists to fill in.

The point is to move error prevention from review time to entry time. A blank
spreadsheet lets someone write "20 °C" in a kelvin column, forget which
component a mole fraction refers to, or leave the instrument unrecorded; a
generated template cannot, because the units are in the headers, the compounds
are fixed up front, and the metadata fields are named and validated.

A filled template also needs **no mapping file**: the data headers are the
canonical ``quantity(compound) [unit]`` form, and the workbook carries its own
compounds and metadata sheets. :func:`read_filled` reconstructs the mapping from
the file itself.

Sheets
------
``README``     what to do, and the two rules that matter
``data``       the measurements — one row per measured point
``compounds``  identity of each component (CAS/InChIKey/SMILES)
``metadata``   document, citation, dataset and method context, asked once

With ``mides=True`` (``fairfluids template --mides``) the workbook also asks
what MIDES (Minimum Information for DES Experiments) requires:

``lots``       one row per lot of a source chemical: supplier, product and lot
               number, purity, pre-treatment, water content
``samples``    one row per prepared batch: date, procedure, weighed masses,
               reuse; the ``data`` sheet names the batch of each row
``data``       gains ``sampleID``, the sample's storage (age, container,
               temperature), and its water content, look and phase at use
``metadata``   gains storage, the water-content method, the phase at use and
               the uncertainty of the mole fractions
"""

from __future__ import annotations

import re
from copy import copy
from pathlib import Path
from typing import Any, Optional, Union

import pandas as pd

from fairfluids.core.identity import IDENTIFIER_PATTERN
from fairfluids.core.lib import MethodType, Phase, QuantityKind

from .spec import STORAGE_FIELDS, ColumnSpec, TableSpec

DATA_SHEET = "data"
COMPOUND_SHEET = "compounds"
METADATA_SHEET = "metadata"
README_SHEET = "README"
LOTS_SHEET = "lots"
SAMPLES_SHEET = "samples"

#: MIDES columns of the data sheet: header -> ColumnSpec arguments.
MIDES_DATA_COLUMNS: dict[str, dict] = {
    "sampleID": {"role": "sample"},
    "storage.duration [d]": {"role": "storage", "field": "duration", "unit": "d"},
    "storage.waterContent [%]": {"role": "storage", "field": "waterContent", "unit": "%"},
    "storage.container": {"role": "storage", "field": "container"},
    "storage.temperature [Cel]": {"role": "storage", "field": "temperature", "unit": "Cel"},
    "storage.stabilityObservation": {"role": "storage", "field": "stabilityObservation"},
    "phase": {"role": "phase"},
}

#: The note beside the compounds sheet's table.
COMPOUND_HINT = (
    "compoundID must match the composition column headers on 'data'. "
    "Leave the ids as generated."
)

#: Extra columns of the compounds sheet in a MIDES template.
MIDES_COMPOUND_COLUMNS = ["role", "pubChemID"]

#: lots sheet: one row per lot; the first purity stage is the material as
#: received, a second one (pre-treatment, water) is written when given.
LOT_COLUMNS = [
    "compoundID", "lotID", "source", "supplier", "productNumber", "lotNumber",
    "purity [%]", "purityBasis", "purityStatedBy", "pretreatment",
    "water [mass %]", "waterMethod",
]

#: samples sheet: one row per prepared batch; mass(<compound>) [g] columns follow.
SAMPLE_COLUMNS = [
    "sampleID", "preparedAt", "method", "description", "temperature [Cel]",
    "atmosphere", "purityControl", "waterContent [%]", "derivedFrom", "reuseCycle",
    "recoveryMethod", "recoveredFraction", "balanceResolution [g]",
]

#: metadata sheet, MIDES block: (field, default, help text)
MIDES_METADATA_FIELDS: list[tuple[str, str, str]] = [
    ("waterMethod.name", "", "Water-content method (e.g. 'Coulometric Karl Fischer titration')."),
    ("waterMethod.description", "", "Instrument, sample size, check standard."),
    ("storage.container", "", "Container and closure: open, capped or sealed (e.g. 'glass vial, PTFE-lined cap')."),
    ("storage.atmosphere", "", "Storage atmosphere (e.g. 'N2, in a desiccator')."),
    ("storage.temperature [Cel]", "", "Storage temperature in °C."),
    ("storage.lightExposure", "", "e.g. 'dark', 'amber vial'."),
    ("storage.stabilityObservation", "", "What was seen in storage: clear, turbid, crystallized, "
     "precipitated, phase separation, colour change or unchanged."),
    ("practice.calibration", "", "Reference standard of the calibration (recommended)."),
    ("practice.controlSample", "", "What was measured as a control in every session."),
    ("practice.replicates", "", "How many readings stand behind a value (1, 2, 3 …)."),
    ("practice.replicateKind", "", "'repeated readings' of one sample or 'separate samples'."),
    ("series.phase", "liquid", "Phase at use: liquid, solid, gel, biphasic_liquid …"),
    ("pressure [kPa]", "", "Pressure of all measurements, if not a column on 'data' (e.g. 101.3)."),
    ("composition.uncertainty", "", "Standard uncertainty of each mole fraction (e.g. 0.0005)."),
]

#: Sensible default unit per quantity, so a template never ships unitless.
DEFAULT_UNITS: dict[str, str] = {
    "temperature": "K",
    "pressure": "kPa",
    "density": "kg/m3",
    "viscosity": "mPa.s",
    "kinematic_viscosity": "mm2/s",
    "electrical_conductivity": "mS/cm",
    "thermal_conductivity": "W.m-1.K-1",
    "surface_tension": "mN/m",
    "speed_of_sound": "m/s",
    "refractive_index": "1",
    "relative_permittivity": "1",
    "specific_heat_capacity": "J.kg-1.K-1",
    "molar_heat_capacity": "J.mol-1.K-1",
    "molar_volume": "cm3/mol",
    "excess_molar_volume": "cm3/mol",
    "vapor_pressure": "kPa",
    "melting_point": "K",
    "boiling_point": "K",
    "glass_transition_temperature": "K",
    "molality": "mol/kg",
    "molar_concentration": "mol/L",
    "ph": "1",
}

#: metadata sheet: (field, default, help text)
METADATA_FIELDS: list[tuple[str, str, str]] = [
    ("documentID", "", "Short identifier, lowercase (e.g. glyceline_density_2026)."),
    ("dataset.name", "", "What this table is (e.g. 'Densities of glyceline/water')."),
    ("dataset.description", "", "Anything a reader needs that has no own field."),
    ("system.name", "", "Name of the fluid system (e.g. 'Glyceline/water')."),
    ("method.type", "experimental", "experimental | simulation | correlation | prediction."),
    ("method.name", "", "Instrument or technique (e.g. 'Anton Paar DMA 4500 M')."),
    ("method.description", "", "Calibration, cell, protocol — free text."),
    ("citation.doi", "", "DOI of the publication, if there is one."),
    ("citation.title", "", "Title of the work."),
    ("citation.publicationYear", "", "Year, e.g. 2026."),
]

COMPOUND_COLUMNS = [
    "compoundID",
    "commonName",
    "casNumber",
    "standardInChIKey",
    "smiles",
    "molecularFormula",
]

README_TEXT = [
    ("FAIRFluids data template", True),
    ("", False),
    ("Fill in the 'data', 'compounds' and 'metadata' sheets, then run:", False),
    ("    fairfluids ingest csv <this file> -o document.json", False),
    ("", False),
    ("No mapping file is needed — the headers carry the meaning.", False),
    ("", False),
    ("Two rules that matter:", True),
    ("", False),
    ("1. Do not rename or reorder the columns of 'data'.", False),
    ("   The unit is part of the header, e.g. 'density [kg/m3]'. Enter the", False),
    ("   number in THAT unit. If you measured in another unit, convert it", False),
    ("   first, or ask for a template with your unit.", False),
    ("", False),
    ("2. Give every component's fraction in each row, so they sum to 1.", False),
    ("   The ingest never infers a missing remainder — it reports an error.", False),
    ("   A component that is absent from a mixture gets 0 (or a blank cell).", False),
    ("", False),
    ("Rows measured on different mixtures become separate samples (Series)", False),
    ("automatically. Leave a cell blank if you did not measure that property", False),
    ("at that point; blanks are fine, guesses are not.", False),
    ("", False),
    ("Uncertainty columns 'u(...)' are optional — fill them if you know the", False),
    ("standard uncertainty of that value.", False),
]


MIDES_README_TEXT = [
    ("", False),
    ("MIDES (Minimum Information for DES Experiments)", True),
    ("", False),
    ("'lots': one row per lot of each chemical you weighed in.", False),
    ("'samples': one row per prepared batch, with the weighed masses.", False),
    ("'data': give in 'sampleID' the batch each row was measured on, and in", False),
    ("   the storage columns its age and water content when measured.", False),
    ("   A batch stored in several ways (open, closed, fridge) is told apart by", False),
    ("   'storage.container' and 'storage.temperature'; left blank on every row,", False),
    ("   they take what 'metadata' says.", False),
    ("   A sample that could not be measured keeps its row: leave the value blank", False),
    ("   and pick what happened in 'phase' (crystallized, precipitated ...).", False),
    ("The mole fractions on 'data' include the water as measured at use", False),
    ("(Karl Fischer), not as weighed: MIDES reports the solvent as used.", False),
    ("Check the result with:  fairfluids validate document.json --profile mides", False),
]


class TemplateError(ValueError):
    """A template cannot be built or read as asked."""


def _require_openpyxl():
    try:
        import openpyxl  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise TemplateError(
            "Excel templates need openpyxl. Install with: pip install 'fairfluids[tabular]'"
        ) from exc
    return openpyxl


def _check_quantity(name: str) -> str:
    try:
        return QuantityKind(name).value
    except ValueError as exc:
        raise TemplateError(
            f"unknown quantity {name!r}. See `fairfluids template --list-quantities`."
        ) from exc


def header_for(quantity: str, *, unit: Optional[str] = None, compound: Optional[str] = None) -> str:
    """Canonical column header, e.g. ``mole_fraction(water)`` or ``density [kg/m3]``."""
    unit = unit or DEFAULT_UNITS.get(quantity, "1")
    stem = f"{quantity}({compound})" if compound else quantity
    return stem if unit == "1" and compound else f"{stem} [{unit}]"


def build_template_spec(
    *,
    properties: list[str],
    inputs: Optional[list[str]] = None,
    compounds: Optional[list[str]] = None,
    units: Optional[dict[str, str]] = None,
    uncertainty: bool = True,
    composition: bool = True,
    document_id: str = "my_measurements",
    mides: bool = False,
) -> TableSpec:
    """Describe the table a scientist should fill in.

    *properties* are what was measured (outputs), *inputs* the state coordinates
    varied along them (temperature by default), *compounds* the components of
    the mixture — one composition column each, unless *composition* is off.
    """
    units = units or {}
    inputs = ["temperature"] if inputs is None else inputs
    compounds = compounds or []
    if not properties:
        raise TemplateError("a template needs at least one measured property")

    columns: dict[str, ColumnSpec] = {}
    if mides:
        for head, args in MIDES_DATA_COLUMNS.items():
            columns[head] = ColumnSpec(**args)

    for cid in compounds if composition else []:
        columns[header_for("mole_fraction", unit="1", compound=cid)] = ColumnSpec(
            role="composition", quantity="mole_fraction", compound=cid
        )

    for q in inputs:
        q = _check_quantity(q)
        if q == "molality":
            # Each molality is a different prepared sample: a composition,
            # stored as mole fractions — not an axis to vary along.
            raise TemplateError(
                "molality is a composition, not an input axis: give the compounds "
                "and fill their molalities into composition columns, declared "
                "`quantity: molality` with `unit: mol/kg`."
            )
        unit = units.get(q, DEFAULT_UNITS.get(q, "1"))
        columns[header_for(q, unit=unit)] = ColumnSpec(role="input", quantity=q, unit=unit)

    for q in properties:
        q = _check_quantity(q)
        unit = units.get(q, DEFAULT_UNITS.get(q, "1"))
        head = header_for(q, unit=unit)
        u_head = f"u({head})" if uncertainty else None
        columns[head] = ColumnSpec(
            role="output", quantity=q, unit=unit, uncertainty=u_head,
            # The README defines the u(...) columns as standard uncertainties.
            uncertainty_type="standard" if u_head else None,
        )
        if u_head:
            columns[u_head] = ColumnSpec(role="uncertainty")

    spec = TableSpec(
        columns=columns,
        compounds={cid: {} for cid in compounds},  # type: ignore[arg-type]
    )
    spec.document.documentID = document_id
    return spec


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def write_template(spec: TableSpec, path: Union[str, Path], *, n_rows: int = 24) -> Path:
    """Write *spec* as a fillable ``.xlsx`` (or a plain ``.csv`` header row)."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        pd.DataFrame(columns=list(spec.columns)).to_csv(path, index=False)
        return path
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        raise TemplateError(f"unsupported template format {path.suffix!r}; use .xlsx or .csv")
    return _write_xlsx(spec, path, n_rows=n_rows)


def _write_xlsx(spec: TableSpec, path: Path, *, n_rows: int) -> Path:
    openpyxl = _require_openpyxl()
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="2F5597")
    note_font = Font(italic=True, color="666666")

    def header_row(ws, values: list[str], *, widths: Optional[list[int]] = None) -> None:
        for i, value in enumerate(values, start=1):
            cell = ws.cell(row=1, column=i, value=value)
            cell.font = head_font
            cell.fill = head_fill
            cell.alignment = Alignment(horizontal="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(i)].width = (
                widths[i - 1] if widths else max(12, min(28, len(value) + 4))
            )
        ws.freeze_panes = "A2"

    # -- README ---------------------------------------------------------
    ws = wb.active
    ws.title = README_SHEET
    ws.column_dimensions["A"].width = 78
    for r, (line, bold) in enumerate(README_TEXT, start=1):
        cell = ws.cell(row=r, column=1, value=line)
        if bold:
            cell.font = Font(bold=True)

    # -- data -----------------------------------------------------------
    ws = wb.create_sheet(DATA_SHEET)
    header_row(ws, list(spec.columns))
    for i, (col, cs) in enumerate(spec.columns.items(), start=1):
        letter = get_column_letter(i)
        if cs.role == "phase":
            dv = DataValidation(type="list", formula1=f'"{",".join(p.value for p in Phase)}"',
                                allow_blank=True, showErrorMessage=True, errorTitle="Pick one",
                                error="Pick a phase from the list, or leave it blank.")
            ws.add_data_validation(dv)
            dv.add(f"{letter}2:{letter}{n_rows + 1}")
            continue
        if cs.role in ("ignore", "sample") or (
            cs.role == "storage" and not STORAGE_FIELDS[cs.field]
        ):
            continue
        # Numeric-only guard rail: catches "20 °C" typed into a number column.
        dv = DataValidation(
            type="decimal",
            operator="between",
            formula1="-1e15",
            formula2="1e15",
            allow_blank=True,
            showErrorMessage=True,
            errorTitle="Number required",
            error=f"'{col}' takes a plain number in the unit given in the header.",
        )
        ws.add_data_validation(dv)
        dv.add(f"{letter}2:{letter}{n_rows + 1}")

    # -- compounds ------------------------------------------------------
    ws = wb.create_sheet(COMPOUND_SHEET)
    header_row(ws, COMPOUND_COLUMNS, widths=[16, 22, 16, 30, 28, 20])
    for r, cid in enumerate(spec.compounds, start=2):
        ws.cell(row=r, column=1, value=cid)
    # The hint goes in a spare column, never in compoundID — a note in column A
    # would be read back as a compound — nor in one a MIDES template adds.
    hint_column = len(COMPOUND_COLUMNS) + len(MIDES_COMPOUND_COLUMNS) + 2
    ws.cell(row=2, column=hint_column, value=COMPOUND_HINT).font = note_font
    ws.column_dimensions[get_column_letter(hint_column)].width = 60

    # -- metadata -------------------------------------------------------
    ws = wb.create_sheet(METADATA_SHEET)
    header_row(ws, ["field", "value", "what it is"], widths=[26, 34, 62])
    for r, (field, default, help_text) in enumerate(METADATA_FIELDS, start=2):
        ws.cell(row=r, column=1, value=field).font = Font(bold=True)
        ws.cell(row=r, column=2, value=default or None)
        ws.cell(row=r, column=3, value=help_text).font = note_font
        if field == "documentID":
            ws.cell(row=r, column=2, value=spec.document.documentID)

    mides = any(cs.role == "sample" for cs in spec.columns.values())
    if mides:
        start = len(METADATA_FIELDS) + 2
        for r, (field, default, help_text) in enumerate(MIDES_METADATA_FIELDS, start=start):
            ws.cell(row=r, column=1, value=field).font = Font(bold=True)
            ws.cell(row=r, column=2, value=default or None)
            ws.cell(row=r, column=3, value=help_text).font = note_font

    method_row = next(
        r for r, (f, _, _) in enumerate(METADATA_FIELDS, start=2) if f == "method.type"
    )
    choices = ",".join(m.value for m in MethodType)
    dv = DataValidation(type="list", formula1=f'"{choices}"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Pick one",
                        error=f"method.type must be one of: {choices}")
    ws.add_data_validation(dv)
    dv.add(f"B{method_row}")

    if mides:
        _write_mides_sheets(wb, spec, header_row, note_font)

    wb.save(path)
    return path


def _write_mides_sheets(wb: Any, spec: TableSpec, header_row: Any, note_font: Any) -> None:
    from openpyxl.styles import Font
    from openpyxl.worksheet.datavalidation import DataValidation

    readme = wb[README_SHEET]
    start = readme.max_row + 1
    for r, (line, bold) in enumerate(MIDES_README_TEXT, start=start):
        cell = readme.cell(row=r, column=1, value=line)
        if bold:
            cell.font = Font(bold=True)

    from fairfluids.core.lib import ComponentRole, LotSource

    def pick(ws: Any, column: str, choices: list[str], rows: int = 30) -> None:
        dv = DataValidation(type="list", formula1=f'"{",".join(choices)}"', allow_blank=True,
                            showErrorMessage=True, errorTitle="Pick one",
                            error=f"one of: {', '.join(choices)}")
        ws.add_data_validation(dv)
        dv.add(f"{column}2:{column}{rows + 1}")

    ws = wb.create_sheet(LOTS_SHEET)
    header_row(ws, LOT_COLUMNS)
    for r, cid in enumerate(spec.compounds, start=2):
        ws.cell(row=r, column=1, value=cid)
    pick(ws, "C", [m.value for m in LotSource])
    pick(ws, "H", ["mass_fraction", "mole_fraction", "volume_fraction"])
    ws.cell(row=2, column=len(LOT_COLUMNS) + 2,
            value="One row per lot used. purityStatedBy: 'Stated by supplier' for a "
                  "certificate, else the analysis (e.g. 'Gas chromatography'). Leave a "
                  "compound out if it was not weighed in (residual water).").font = note_font

    ws = wb.create_sheet(SAMPLES_SHEET)
    masses = [f"mass({cid}) [g]" for cid in spec.compounds]
    header_row(ws, SAMPLE_COLUMNS + masses)
    ws.cell(row=2, column=len(SAMPLE_COLUMNS) + len(masses) + 2,
            value="One row per prepared batch. sampleID is what the 'data' sheet's "
                  "sampleID column refers to. preparedAt: 2026-03-14 or 2026-03-14T10:30. "
                  "A recovered batch names its parent in derivedFrom.").font = note_font

    # Roles of the compounds (HBA/HBD) and their PubChem CID go on the
    # compounds sheet, after its own columns.
    from openpyxl.utils import get_column_letter

    comp = wb[COMPOUND_SHEET]
    for offset, name in enumerate(MIDES_COMPOUND_COLUMNS, start=1):
        cell = comp.cell(row=1, column=len(COMPOUND_COLUMNS) + offset, value=name)
        cell.font = copy(comp.cell(row=1, column=1).font)
        cell.fill = copy(comp.cell(row=1, column=1).fill)
    pick(comp, get_column_letter(len(COMPOUND_COLUMNS) + 1), [m.value for m in ComponentRole])


# ---------------------------------------------------------------------------
# Reading a filled template
# ---------------------------------------------------------------------------


def read_filled(path: Union[str, Path]) -> tuple[pd.DataFrame, TableSpec]:
    """Read a filled template back into ``(data, spec)`` — no mapping file needed."""
    from .scaffold import scaffold_spec

    path = Path(path)
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path), scaffold_spec(path)[0]

    book = pd.read_excel(path, sheet_name=None)
    if DATA_SHEET not in book:
        raise TemplateError(
            f"{path.name} has no '{DATA_SHEET}' sheet — is it a FAIRFluids template?"
        )
    data = book[DATA_SHEET].dropna(how="all")

    spec, _notes = scaffold_spec(data)
    for head, args in MIDES_DATA_COLUMNS.items():
        if head in data.columns:
            spec.columns[head] = ColumnSpec(**args)
    _apply_compounds(spec, book.get(COMPOUND_SHEET))
    _apply_metadata(spec, book.get(METADATA_SHEET))
    if "sampleID" in data.columns or SAMPLES_SHEET in book:
        _apply_mides(spec, book, data)
    # The u(...) columns of a template are standard uncertainties (README).
    for s in spec.columns.values():
        if s.role == "output" and s.uncertainty and s.uncertainty_type is None:
            s.uncertainty_type = "standard"
    try:  # re-run the cross-checks on what the sheets added
        spec = TableSpec.model_validate(spec.model_dump())
    except ValueError as exc:
        raise TemplateError(f"{path.name}: {exc}") from exc
    return data, spec


def _clean(value: Any) -> Optional[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    return text or None


#: compoundID is an Identifier — anything else in that column is a stray note.
_IDENTIFIER = IDENTIFIER_PATTERN


def _apply_compounds(spec: TableSpec, sheet: Optional[pd.DataFrame]) -> None:
    if sheet is None or sheet.empty:
        return
    from .spec import CompoundSpec

    for _, row in sheet.iterrows():
        cid = _clean(row.get("compoundID"))
        if not cid or not _IDENTIFIER.match(cid):
            continue
        props: dict[str, Any] = {
            k: _clean(row.get(k))
            for k in [*COMPOUND_COLUMNS, *MIDES_COMPOUND_COLUMNS]
            if k != "compoundID" and _clean(row.get(k))
        }
        # The first MIDES templates put the hint into the pubChemID column.
        if props.get("pubChemID") == COMPOUND_HINT:
            del props["pubChemID"]
        if "pubChemID" in props:
            try:
                props["pubChemID"] = int(float(props["pubChemID"]))
            except ValueError as exc:
                raise TemplateError(f"{COMPOUND_SHEET}: pubChemID of {cid!r} is not a "
                                    f"number ({props['pubChemID']!r})") from exc
        spec.compounds[cid] = CompoundSpec(**props)


def _apply_metadata(spec: TableSpec, sheet: Optional[pd.DataFrame]) -> None:
    if sheet is None or sheet.empty:
        return
    from .spec import CitationSpec, MethodSpec

    values = {}
    for _, row in sheet.iterrows():
        field = _clean(row.get("field"))
        value = _clean(row.get("value"))
        if field and value:
            values[field] = value

    if "documentID" in values:
        spec.document.documentID = re.sub(
            r"[^a-z0-9_-]+", "_", values["documentID"].lower()
        ).strip("_")
    spec.dataset.name = values.get("dataset.name", spec.dataset.name)
    spec.dataset.description = values.get("dataset.description", spec.dataset.description)
    spec.system.name = values.get("system.name", spec.system.name)

    method = {k.split(".", 1)[1]: v for k, v in values.items() if k.startswith("method.")}
    if method:
        spec.method = MethodSpec(**method)
    citation = {k.split(".", 1)[1]: v for k, v in values.items() if k.startswith("citation.")}
    if citation:
        spec.document.citation = CitationSpec(**citation)


# ---------------------------------------------------------------------------
# MIDES sheets
# ---------------------------------------------------------------------------


def _number(value: Any, where: str) -> Optional[float]:
    text = _clean(value)
    if text is None:
        return None
    try:
        return float(text.replace(",", ".") if text.count(",") == 1 else text)
    except ValueError as exc:
        raise TemplateError(f"{where}: {text!r} is not a number") from exc


def _apply_mides(spec: TableSpec, book: dict, data: pd.DataFrame) -> None:
    from .spec import (
        LotSpec,
        MethodSpec,
        PreparationSpec,
        PurificationStepSpec,
        SampleSpec,
        StorageSpec,
        UncertaintySpec,
        WeighingSpec,
    )

    meta: dict[str, str] = {}
    sheet = book.get(METADATA_SHEET)
    if sheet is not None:
        for _, row in sheet.iterrows():
            field, value = _clean(row.get("field")), _clean(row.get("value"))
            if field and value:
                meta[field] = value

    water_method = None
    if meta.get("waterMethod.name"):
        water_method = "water_method"
        spec.methods[water_method] = MethodSpec(
            name=meta["waterMethod.name"], description=meta.get("waterMethod.description")
        )

    practice = {k.split(".", 1)[1]: v for k, v in meta.items() if k.startswith("practice.")}
    if practice:
        from .spec import KeyValueSpec

        if spec.method is None:
            spec.method = MethodSpec()
        for key in ("calibration", "controlSample"):
            if practice.get(key):
                spec.method.parameter.append(KeyValueSpec(name=key, value=practice[key]))
        number = _number(practice.get("replicates"), METADATA_SHEET)
        if number is not None or practice.get("replicateKind"):
            spec.method.parameter.append(KeyValueSpec(
                name="replicates", value=practice.get("replicateKind"), numericValue=number))

    # -- lots ----------------------------------------------------------------
    lots = book.get(LOTS_SHEET)
    for i, row in (lots.iterrows() if lots is not None else []):
        cid = _clean(row.get("compoundID"))
        if not cid or not _IDENTIFIER.match(cid):
            continue
        if not any(_clean(row.get(c)) for c in LOT_COLUMNS if c != "compoundID"):
            continue  # the pre-filled id of a compound that was not weighed in
        if cid not in spec.compounds:
            raise TemplateError(f"{LOTS_SHEET} row {i + 2}: compound {cid!r} is not on "
                                f"the '{COMPOUND_SHEET}' sheet")
        where = f"{LOTS_SHEET} row {i + 2}"
        received = PurificationStepSpec(
            purity=_number(row.get("purity [%]"), where),
            purityBasis=_clean(row.get("purityBasis")),
            analysisMethod=[m for m in [_clean(row.get("purityStatedBy"))] if m],
        )
        steps = [received]
        pretreatment = _clean(row.get("pretreatment"))
        water = _number(row.get("water [mass %]"), where)
        if pretreatment or water is not None:
            steps.append(PurificationStepSpec(
                purificationMethod=[pretreatment] if pretreatment else [],
                waterMassPercent=water,
                analysisMethod=[m for m in [_clean(row.get("waterMethod"))] if m],
            ))
        spec.compounds[cid].lot.append(LotSpec(
            lotID=_clean(row.get("lotID")),
            source=_clean(row.get("source")),
            supplier=_clean(row.get("supplier")),
            productNumber=_clean(row.get("productNumber")),
            lotNumber=_clean(row.get("lotNumber")),
            step=steps,
        ))

    # -- samples -------------------------------------------------------------
    samples = book.get(SAMPLES_SHEET)
    for i, row in (samples.iterrows() if samples is not None else []):
        sid = _clean(row.get("sampleID"))
        if not sid:
            continue
        where = f"{SAMPLES_SHEET} row {i + 2}"
        if not _IDENTIFIER.match(sid):
            raise TemplateError(f"{where}: {sid!r} is not a valid sampleID "
                                "(lowercase, starting with a letter)")
        resolution = _number(row.get("balanceResolution [g]"), where)
        weighing = {}
        for cid in spec.compounds:
            mass = _number(row.get(f"mass({cid}) [g]"), where)
            if mass is not None:
                weighing[cid] = WeighingSpec(mass=mass, unit="g", balanceResolution=resolution)
        temperature = _number(row.get("temperature [Cel]"), where)
        water = _number(row.get("waterContent [%]"), where)
        cycle = _number(row.get("reuseCycle"), where)
        spec.samples[sid] = SampleSpec(
            preparedAt=_iso(row.get("preparedAt")),
            description=_clean(row.get("description")),
            derivedFrom=_clean(row.get("derivedFrom")),
            reuseCycle=int(cycle) if cycle is not None else None,
            recoveryMethod=_clean(row.get("recoveryMethod")),
            recoveredFraction=_number(row.get("recoveredFraction"), where),
            preparation=PreparationSpec(
                method=_clean(row.get("method")),
                description=_clean(row.get("description")),
                temperature=temperature,
                temperatureUnit="Cel" if temperature is not None else None,
                atmosphere=_clean(row.get("atmosphere")),
                purityControl=_clean(row.get("purityControl")),
                waterContent=water,
                waterContentUnit="%" if water is not None else None,
                waterContentMethod=water_method if water is not None else None,
                weighing=weighing,
            ),
        )

    # -- storage, phase, composition uncertainty -------------------------------
    temperature = _number(meta.get("storage.temperature [Cel]"), METADATA_SHEET)
    spec.storage = StorageSpec(
        container=meta.get("storage.container"),
        atmosphere=meta.get("storage.atmosphere"),
        temperature=temperature,
        temperatureUnit="Cel" if temperature is not None else None,
        lightExposure=meta.get("storage.lightExposure"),
        stabilityObservation=meta.get("storage.stabilityObservation"),
        waterContentMethod=water_method if "storage.waterContent [%]" in data.columns else None,
    )
    if meta.get("series.phase"):
        spec.series.phase = meta["series.phase"]
    u = _number(meta.get("composition.uncertainty"), METADATA_SHEET)
    if u is not None:
        for col in spec.composition_columns:
            spec.uncertainties.setdefault(col, UncertaintySpec(value=u))
    spec.water_basis = "water_included"
    pressure = _number(meta.get("pressure [kPa]"), METADATA_SHEET)
    if pressure is not None and not any(
        s.quantity == "pressure" for s in spec.by_role("input").values()
    ):
        from .spec import ConstantSpec

        spec.constants.append(ConstantSpec(quantity="pressure", value=pressure, unit="kPa"))


def _iso(value: Any) -> Optional[str]:
    """A date cell as ISO 8601: Excel hands back a datetime for a typed date."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if hasattr(value, "isoformat"):
        text = value.isoformat()
        return text[:10] if text.endswith("T00:00:00") else text
    return _clean(value)
