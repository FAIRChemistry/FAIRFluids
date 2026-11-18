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
from pathlib import Path
from typing import Any, Optional

from fairfluids.core.lib import CompositionType, FAIRFluidsDocument, QuantityKind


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

    This translates the notebook's shapes into a
    :class:`~fairfluids.ingest.tabular.TableSpec` and hands the actual assembly
    to the tabular engine, so hand entry and file ingest cannot drift apart.
    """
    import pandas as pd

    from fairfluids.ingest.tabular import build_document as build_from_table

    inputs = [m for m in mapping if m["role"] == "input"]
    outputs = [m for m in mapping if m["role"] == "output"]
    if not outputs:
        raise ValueError("Mindestens eine Spalte muss eine Messgröße (output) sein")

    df = pd.DataFrame(rows)
    columns: dict[str, dict] = {}
    for m in inputs:
        columns[m["column"]] = {
            "role": "input",
            "quantity": m["quantity"],
            "unit": m["ucum"],
        }
    for m in outputs:
        col = m["column"]
        columns[col] = {"role": "output", "quantity": m["quantity"], "unit": m["ucum"]}
        if output_rel_uncertainty_pct:
            # A relative device uncertainty is stated once and expanded here, so
            # the engine sees it the same way it sees a measured u(...) column.
            u_col = f"u({col})"
            df[u_col] = df[col].astype(float).abs() * output_rel_uncertainty_pct / 100.0
            columns[col]["uncertainty"] = u_col
            columns[u_col] = {"role": "uncertainty"}

    spec: dict = {
        "document": {"documentID": document_id},
        "dataset": {"name": f"Manual entry {sample['sampleID']}"},
        "system": {"name": sample.get("name", sample["sampleID"])},
        "compounds": {
            # A mass-fraction sample is converted to mole fractions, which needs
            # each compound's molar mass; pass on whatever identity it carries.
            c["compoundID"]: {
                k: c[k]
                for k in ("commonName", "molecularFormula", "molecularWeight")
                if c.get(k) is not None
            }
            for c in sample["components"]
        },
        "columns": columns,
        "composition": {
            "type": sample["type"],
            "entry": {c["compoundID"]: c["fraction"] for c in sample["components"]},
        },
    }
    if pressure_kpa is not None:
        spec["constants"] = [{"quantity": "pressure", "value": pressure_kpa, "unit": "kPa"}]
    if method_type:
        spec["method"] = {"type": method_type, "description": method_description}

    return build_from_table(df, spec)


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
