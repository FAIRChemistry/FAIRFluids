"""Hand-authoring support: turn a lab spreadsheet + a registered sample into a
FAIRFluidsDocument.

Backs the marimo notebook ``notebooks/authoring.py`` — all logic lives here so
it stays importable and testable; the notebook is wiring only.

A *sample* is the lab-side notion of a mixture, kept in a small JSON registry
(``notebooks/samples.json``)::

    {"sampleID": "GLY-W-60", "name": "Glycerin/Wasser 60/40",
     "type": "mole_fraction",
     "components": [{"compoundID": "glycerol", "commonName": "Glycerin",
                     "fraction": 0.6}, ...]}

The measured table contributes the varying dimensions (columns); everything
constant (sample, pressure, method, device uncertainty) is asked once and
expanded into the document here.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any, Optional

from fairfluids.core.lib import (
    Component,
    Composition,
    CompositionEntry,
    CompositionType,
    Compound,
    Condition,
    DataPoint,
    DataSet,
    Dimension,
    DimensionValue,
    FAIRFluidsDocument,
    Method,
    MethodType,
    QuantityKind,
    Series,
    StateSpace,
    System,
    Uncertainty,
    UncertaintyType,
    UnitDefinition,
)


def _default_samples_path() -> Path:
    """Locate the sample registry.

    The registry is lab-side *user data*, not package data, so it is not shipped
    inside ``fairfluids``. ``FAIRFLUIDS_SAMPLES`` wins; otherwise a source
    checkout's ``notebooks/samples.json`` is used when present, falling back to
    ``./samples.json`` for installed copies.
    """
    env = os.environ.get("FAIRFLUIDS_SAMPLES")
    if env:
        return Path(env).expanduser()
    checkout = Path(__file__).resolve().parents[3] / "notebooks"
    if checkout.is_dir():
        return checkout / "samples.json"
    return Path("samples.json").resolve()


SAMPLES_PATH = _default_samples_path()

# ---------------------------------------------------------------------------
# Sample registry


def load_samples(path: Path = SAMPLES_PATH) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text())


def save_sample(sample: dict, path: Path = SAMPLES_PATH) -> list[dict]:
    """Append or replace *sample* (keyed by sampleID); returns the registry."""
    total = sum(c["fraction"] for c in sample["components"])
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"Anteile müssen sich zu 1 summieren (aktuell {total:g})")
    CompositionType(sample["type"])  # raises on unknown basis
    samples = [s for s in load_samples(path) if s["sampleID"] != sample["sampleID"]]
    samples.append(sample)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(samples, indent=2, ensure_ascii=False))
    return samples


def parse_components(text: str) -> list[dict]:
    """Parse ``Glycerin=0.6, Wasser=0.4`` (or one pair per line) into components.

    The compoundID is a slug of the given name; commonName keeps the spelling.
    """
    comps = []
    for pair in re.split(r"[,\n;]+", text.strip()):
        if not pair.strip():
            continue
        name, _, frac = pair.partition("=")
        if not frac:
            raise ValueError(f"Erwarte 'Name=Anteil', bekam: {pair!r}")
        cid = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
        comps.append(
            {"compoundID": cid, "commonName": name.strip(), "fraction": float(frac)}
        )
    return comps


# ---------------------------------------------------------------------------
# Column mapping

#: header-regex -> (quantity, default UCUM, unit choices)
COLUMN_PATTERNS: list[tuple[str, str, str, list[str]]] = [
    (r"temp|^t\b|°c", "temperature", "Cel", ["Cel", "K"]),
    (r"visc|visk|eta|η", "viscosity", "mPa.s", ["mPa.s", "Pa.s", "cP"]),
    (r"kin.*visc|nu|ν", "kinematic_viscosity", "mm2/s", ["mm2/s", "m2/s"]),
    (r"dens|rho|ρ|dichte", "density", "g/cm3", ["g/cm3", "kg/m3"]),
    (r"press|druck|^p\b", "pressure", "kPa", ["kPa", "MPa", "bar"]),
    (r"cond|leitf|kappa|κ", "electrical_conductivity", "mS/cm", ["mS/cm", "S/m"]),
    (r"sample|probe|name|id", "sample", "", []),
]

#: quantities measured as outputs; everything else mapped is an input coordinate
OUTPUT_QUANTITIES = {
    "viscosity",
    "kinematic_viscosity",
    "density",
    "electrical_conductivity",
}

UNIT_NAMES = {
    "Cel": "degree Celsius",
    "K": "kelvin",
    "mPa.s": "millipascal second",
    "Pa.s": "pascal second",
    "cP": "centipoise",
    "mm2/s": "square millimetre per second",
    "m2/s": "square metre per second",
    "g/cm3": "gram per cubic centimetre",
    "kg/m3": "kilogram per cubic metre",
    "kPa": "kilopascal",
    "MPa": "megapascal",
    "bar": "bar",
    "mS/cm": "millisiemens per centimetre",
    "S/m": "siemens per metre",
}


def quantity_choices() -> list[str]:
    return sorted(q.value for q in QuantityKind)


def guess_mapping(columns: list[str]) -> list[dict]:
    """Guess a role for every spreadsheet column.

    Returns one dict per column: ``{"column", "quantity", "ucum", "role"}``
    where role is ``input``/``output``/``sample``/``ignore``. The notebook
    shows these as prefilled dropdowns; the user confirms or corrects.
    """
    mapping = []
    for col in columns:
        low = str(col).lower()
        hit = next(
            (p for p in COLUMN_PATTERNS if re.search(p[0], low)),
            None,
        )
        if hit is None:
            mapping.append(
                {"column": col, "quantity": "", "ucum": "", "role": "ignore"}
            )
        elif hit[1] == "sample":
            mapping.append(
                {"column": col, "quantity": "", "ucum": "", "role": "sample"}
            )
        else:
            role = "output" if hit[1] in OUTPUT_QUANTITIES else "input"
            mapping.append(
                {"column": col, "quantity": hit[1], "ucum": hit[2], "role": role}
            )
    return mapping


def _unit(ucum: str) -> UnitDefinition:
    return UnitDefinition(ucumCode=ucum, name=UNIT_NAMES.get(ucum, ucum))


# ---------------------------------------------------------------------------
# Document assembly


def build_document(
    sample: dict,
    rows: list[dict],
    mapping: list[dict],
    *,
    pressure_kpa: Optional[float] = None,
    method_type: Optional[str] = None,
    method_description: Optional[str] = None,
    output_rel_uncertainty_pct: Optional[float] = None,
    document_id: str = "manual_entry",
) -> FAIRFluidsDocument:
    """Expand sample + table + once-asked context into a full document.

    *rows* is the spreadsheet as a list of dicts (``df.to_dict("records")``).
    Varying columns become StateSpace dimensions with per-DataPoint values;
    pressure and the sample composition become fixed ``Condition`` objects.
    """
    inputs = [m for m in mapping if m["role"] == "input"]
    outputs = [m for m in mapping if m["role"] == "output"]
    if not outputs:
        raise ValueError("Mindestens eine Spalte muss eine Messgröße (output) sein")

    compounds = [
        Compound(compoundID=c["compoundID"], commonName=c["commonName"])
        for c in sample["components"]
    ]
    system = System(
        systemID="sys1",
        name=sample.get("name", sample["sampleID"]),
        component=[Component(compoundID=c.compoundID) for c in compounds],
    )

    in_dims = [
        Dimension(
            dimensionID=f"in{i}",
            axisIndex=i,
            quantity=QuantityKind(m["quantity"]),
            unit=_unit(m["ucum"]),
        )
        for i, m in enumerate(inputs)
    ]
    conditions: list[Condition] = []
    if pressure_kpa is not None:
        p_dim = Dimension(
            dimensionID=f"in{len(in_dims)}",
            axisIndex=len(in_dims),
            quantity=QuantityKind("pressure"),
            unit=_unit("kPa"),
        )
        in_dims.append(p_dim)
        conditions.append(
            Condition(
                conditionID="cond_pressure",
                dimensionID=p_dim.dimensionID,
                quantity=QuantityKind("pressure"),
                value=pressure_kpa,
                unit=_unit("kPa"),
            )
        )
    conditions.append(
        Condition(
            conditionID="cond_composition",
            composition=Composition(
                type=CompositionType(sample["type"]),
                entry=[
                    CompositionEntry(compoundID=c["compoundID"], value=c["fraction"])
                    for c in sample["components"]
                ],
            ),
        )
    )

    out_dims = [
        Dimension(
            dimensionID=f"out{i}",
            axisIndex=i,
            quantity=QuantityKind(m["quantity"]),
            unit=_unit(m["ucum"]),
        )
        for i, m in enumerate(outputs)
    ]

    datapoints = []
    for n, row in enumerate(rows, start=1):
        in_vals = [
            DimensionValue(dimensionID=d.dimensionID, value=float(row[m["column"]]))
            for d, m in zip(in_dims, inputs)
        ]
        out_vals = []
        for d, m in zip(out_dims, outputs):
            val = float(row[m["column"]])
            unc = None
            if output_rel_uncertainty_pct:
                unc = Uncertainty(
                    value=abs(val) * output_rel_uncertainty_pct / 100.0,
                    type=UncertaintyType("standard_uncertainty"),
                )
            out_vals.append(
                DimensionValue(dimensionID=d.dimensionID, value=val, uncertainty=unc)
            )
        datapoints.append(
            DataPoint(datapointID=f"dp{n}", inputValue=in_vals, outputValue=out_vals)
        )

    method = None
    if method_type:
        method = Method(
            methodID="m1",
            type=MethodType(method_type),
            description=method_description,
        )

    doc = FAIRFluidsDocument(
        documentID=document_id,
        version="1.0",
        compound=compounds,
        system=[system],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss1",
                name=f"{sample['sampleID']} {date.today().isoformat()}",
                inputDimension=in_dims,
                outputDimension=out_dims,
            )
        ],
        method=[method] if method else [],
        dataset=[
            DataSet(
                datasetID="ds1",
                name=f"Manual entry {sample['sampleID']}",
                systemID=system.systemID,
                stateSpaceID="ss1",
                methodID="m1" if method else None,
                series=[
                    Series(
                        seriesID="ser1",
                        condition=conditions,
                        datapoint=datapoints,
                    )
                ],
            )
        ],
    )
    return doc


# ---------------------------------------------------------------------------
# Validation -> checklist


def run_validation(doc: FAIRFluidsDocument):
    """Serialize like the corpus files and run the semantic validator."""
    from fairfluids.validation import validate

    dump = json.loads(doc.model_dump_json(by_alias=True, exclude_none=True))
    return validate(dump), dump


def checklist(doc: FAIRFluidsDocument, report: Any) -> tuple[int, list[dict]]:
    """Turn validator output + advisory gaps into (percent, items).

    Items: ``{"state": "ok"|"error"|"warning"|"info", "text": ...}``. The
    percent is a simple honest ratio of satisfied checks — meant as a nudge,
    not a metric.
    """
    items: list[dict] = []
    sev = {"ERROR": "error", "WARNING": "warning", "INFO": "info"}
    for issue in report.issues:
        items.append(
            {
                "state": sev.get(str(issue.severity.name), "info"),
                "text": f"{issue.code} {issue.message}",
            }
        )
    ds = doc.dataset[0] if doc.dataset else None
    ser = ds.series[0] if ds and ds.series else None
    npts = len(ser.datapoint) if ser else 0
    items.insert(0, {"state": "ok", "text": f"{npts} Datenpunkte erfasst"})
    comp_cond = next(
        (c for c in (ser.condition if ser else []) if c.composition), None
    )
    if comp_cond:
        total = sum(e.value or 0 for e in comp_cond.composition.entry)
        items.insert(
            1, {"state": "ok", "text": f"Zusammensetzung vollständig (Σ = {total:g})"}
        )
    has_p = any(
        c.quantity and c.quantity.value == "pressure"
        for c in (ser.condition if ser else [])
    )
    if not has_p:
        items.append({"state": "warning", "text": "Druck fehlt — Umgebungsdruck übernehmen?"})
    if not doc.method:
        items.append({"state": "info", "text": "Methode/Gerät nicht angegeben (optional)"})
    has_unc = ser and any(
        v.uncertainty for dp in ser.datapoint for v in dp.outputValue
    )
    if not has_unc:
        items.append({"state": "warning", "text": "Messunsicherheit fehlt — Geräte-Standard eintragen?"})

    open_items = sum(1 for i in items if i["state"] in ("error", "warning"))
    done = sum(1 for i in items if i["state"] == "ok")
    percent = round(100 * done / max(done + open_items, 1))
    return percent, items
