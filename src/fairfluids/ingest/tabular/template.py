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
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional, Union

import pandas as pd

from fairfluids.core.identity import IDENTIFIER_PATTERN
from fairfluids.core.lib import MethodType, QuantityKind

from .spec import ColumnSpec, TableSpec

DATA_SHEET = "data"
COMPOUND_SHEET = "compounds"
METADATA_SHEET = "metadata"
README_SHEET = "README"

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
        columns[head] = ColumnSpec(role="output", quantity=q, unit=unit, uncertainty=u_head)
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
        if cs.role == "ignore":
            continue
        letter = get_column_letter(i)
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
    # would be read back as a compound.
    hint = ws.cell(row=2, column=len(COMPOUND_COLUMNS) + 2,
                   value="compoundID must match the composition column headers on 'data'. "
                         "Leave the ids as generated.")
    hint.font = note_font
    ws.column_dimensions[get_column_letter(len(COMPOUND_COLUMNS) + 2)].width = 60

    # -- metadata -------------------------------------------------------
    ws = wb.create_sheet(METADATA_SHEET)
    header_row(ws, ["field", "value", "what it is"], widths=[26, 34, 62])
    for r, (field, default, help_text) in enumerate(METADATA_FIELDS, start=2):
        ws.cell(row=r, column=1, value=field).font = Font(bold=True)
        ws.cell(row=r, column=2, value=default or None)
        ws.cell(row=r, column=3, value=help_text).font = note_font
        if field == "documentID":
            ws.cell(row=r, column=2, value=spec.document.documentID)

    method_row = next(
        r for r, (f, _, _) in enumerate(METADATA_FIELDS, start=2) if f == "method.type"
    )
    choices = ",".join(m.value for m in MethodType)
    dv = DataValidation(type="list", formula1=f'"{choices}"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Pick one",
                        error=f"method.type must be one of: {choices}")
    ws.add_data_validation(dv)
    dv.add(f"B{method_row}")

    wb.save(path)
    return path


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
    _apply_compounds(spec, book.get(COMPOUND_SHEET))
    _apply_metadata(spec, book.get(METADATA_SHEET))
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
        props = {
            k: _clean(row.get(k))
            for k in COMPOUND_COLUMNS
            if k != "compoundID" and _clean(row.get(k))
        }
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
