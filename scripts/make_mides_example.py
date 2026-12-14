"""Generate the MIDES reference document — synthetic, not measured data.

``examples/mides_reference_glyceline.json`` shows every FAIRFluids field
MIDES (Minimum Information for DES Experiments) asks for, filled in for one
plausible experiment: glyceline (choline chloride : glycerol 1 : 2), a fresh
batch and the batch recovered after one use, density and viscosity measured
on both. It passes the semantic validator and the MIDES profile with no
finding at all, so it doubles as the test fixture of both.

The numbers are smooth and plausible, the suppliers and catalogue numbers
fictitious; the document says on its label that it is synthetic.

    python scripts/make_mides_example.py          # (re)write the example
    python scripts/make_mides_example.py --check  # CI: committed file is current

The measured core (compounds, state space, series, data points) is built by
the tabular ingest, so composition axes, IDs and units follow the same rules
as any lab table; the MIDES context is added on top of it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fairfluids.console import error, out, wrote  # noqa: E402
from fairfluids.core.identity import canonical_ids  # noqa: E402
from fairfluids.ingest.tabular import build_document  # noqa: E402

OUT = ROOT / "examples" / "mides_reference_glyceline.json"
TITLE = "Synthetic MIDES reference example (not measured) - FAIRFluids"

T = [293.15, 303.15, 313.15, 323.15, 333.15]
# Mole fractions from the weighed masses and the water found by Karl Fischer
# at use (fresh: 0.35 % by mass; recovered after one use: 2.10 %).
X = {
    "fresh": (0.32647, 0.65292, 0.02061),
    "cycle_1": (0.29537, 0.59074, 0.11389),
}
RHO = {  # kg/m3
    "fresh": [1195.6, 1190.1, 1184.6, 1179.1, 1173.7],
    "cycle_1": [1192.0, 1186.5, 1181.0, 1175.5, 1170.1],
}
ETA = {  # mPa.s
    "fresh": [381.0, 191.0, 104.0, 61.0, 38.0],
    "cycle_1": [214.0, 113.0, 64.0, 39.0, 25.0],
}


def _table() -> pd.DataFrame:
    rows = []
    for batch, sample, age, water in (
        ("fresh", "glyceline_b1", 2.0, 0.36),
        ("cycle_1", "glyceline_b1_c1", 1.0, 2.10),
    ):
        for i, t in enumerate(T):
            x_chcl, x_gly, x_w = X[batch]
            rows.append({
                "batch": sample, "age / d": age, "water at use / %": water,
                "T / K": t, "x(ChCl)": x_chcl, "x(glycerol)": x_gly, "x(water)": x_w,
                "rho / kg m-3": RHO[batch][i], "eta / mPa s": ETA[batch][i],
                "u(eta) / mPa s": round(0.02 * ETA[batch][i], 1),
            })
    return pd.DataFrame(rows)


WEIGHED = {
    "chcl": {"mass": 13.9620, "unit": "g", "balanceResolution": 0.0001},
    "glycerol": {"mass": 18.4188, "unit": "g", "balanceResolution": 0.0001},
}

SPEC = {
    "document": {
        "documentID": "fairfluids-example-mides-glyceline",
        "citation": {"title": TITLE},
    },
    "dataset": {"name": "Glyceline with water: density and viscosity"},
    "method": {
        "type": "experimental",
        "name": "Vibrating-tube density meter (Example DM 500)",
        "description": "Oscillating U-tube; calibrated with air and degassed water at 293.15 K.",
        "parameter": [
            {"name": "calibration", "value": "air and degassed water"},
            {"name": "controlSample", "value": "degassed water at 293.15 K, in every session"},
            {"name": "replicates", "value": "repeated readings", "numericValue": 1},
        ],
    },
    "methods": {
        "rheometer": {
            "type": "experimental",
            "name": "Rotational rheometer, cone-plate (Example RM 100)",
            "description": "Cone-plate 50 mm / 1 deg, Peltier plate; Newtonian behaviour "
            "checked between 10 and 500 1/s.",
            "parameter": [
                {"name": "shearRate", "numericValue": 100.0, "unit": "/s"},
                {"name": "calibration", "value": "viscosity standard oil"},
                {"name": "controlSample", "value": "glycerol at 293.15 K, in every session"},
                {"name": "replicates", "value": "repeated readings", "numericValue": 1},
            ],
        },
        "karl_fischer": {
            "type": "experimental",
            "name": "Coulometric Karl Fischer titration (Example KF 30)",
            "description": "About 0.1 g of sample per determination, triplicate; "
            "checked against a 0.1 % water standard.",
        },
    },
    "compounds": {
        "chcl": {
            "commonName": "Choline chloride",
            "standardInChIKey": "SGMZJAMFUVOLNK-UHFFFAOYSA-M",
            "smiles": "C[N+](C)(C)CCO.[Cl-]",
            "casNumber": "67-48-1",
            "pubChemID": 6209,
            "molecularWeight": 139.62,
            "role": "hba",
            "lot": [{
                "source": "commercial",
                "supplier": "Example Chemicals, >= 98 %",
                "productNumber": "EX-1001",
                "lotNumber": "L-24-0317",
                "step": [
                    {"purity": 98.0, "purityBasis": "mass_fraction",
                     "analysisMethod": ["Stated by supplier"]},
                    {"purificationMethod": ["Dried by vacuum heating"],
                     "waterMassPercent": 0.05, "analysisMethod": ["Karl Fischer titration"]},
                ],
                "externalReference": [{
                    "referenceID": "xdl_chcl_drying", "type": "xdl",
                    "identifier": "protocols/chcl_drying.xdl",
                    "description": "Drying of choline chloride: 24 h at 353 K under vacuum.",
                }],
            }],
        },
        "glycerol": {
            "commonName": "Glycerol",
            "standardInChIKey": "PEDCQBHIVMGVHV-UHFFFAOYSA-N",
            "smiles": "C(C(CO)O)O",
            "casNumber": "56-81-5",
            "pubChemID": 753,
            "molecularWeight": 92.094,
            "role": "hbd",
            "lot": [{
                "source": "commercial",
                "supplier": "Example Chemicals, >= 99.5 %",
                "productNumber": "EX-2002",
                "lotNumber": "L-24-0522",
                "step": [
                    {"purity": 99.5, "purityBasis": "mass_fraction",
                     "analysisMethod": ["Stated by supplier"]},
                    {"purificationMethod": ["Dried by vacuum heating"],
                     "waterMassPercent": 0.08, "analysisMethod": ["Karl Fischer titration"]},
                ],
            }],
        },
        "water": {
            "commonName": "Water",
            "standardInChIKey": "XLYOFNOQVPJJNP-UHFFFAOYSA-N",
            "smiles": "O",
            "casNumber": "7732-18-5",
            "pubChemID": 962,
            "molecularWeight": 18.015,
            "role": "solvent_minor",
        },
    },
    "samples": {
        "glyceline_b1": {
            "description": "Glyceline, ChCl : glycerol 1 : 2 (molar), batch 1.",
            "preparedAt": "2026-03-02T09:00",
            "reuseCycle": 0,
            "preparation": {
                "method": "heating and stirring",
                "description": "Weighed into a closed vial in a nitrogen glovebox; stirred "
                "at 353 K until a clear liquid had formed (about 1 h).",
                "temperature": 80.0, "temperatureUnit": "Cel",
                "atmosphere": "N2",
                "sourceLot": ["chcl_lot_1", "glycerol_lot_1"],
                "weighing": WEIGHED,
                "waterContent": 0.35, "waterContentUnit": "%",
                "waterContentMethod": "karl_fischer",
                "purityControl": "1H NMR in DMSO-d6: no signals of choline esters.",
            },
        },
        "glyceline_b1_c1": {
            "description": "Batch 1 recovered after its first use in a biocatalytic reaction.",
            "preparedAt": "2026-03-09T14:00",
            "derivedFrom": "glyceline_b1",
            "reuseCycle": 1,
            "recoveryMethod": "Product extracted with ethyl acetate (3 x 5 mL); "
            "solvent then vacuum-dried for 2 h at 333 K.",
            "recoveredFraction": 0.91,
            "preparation": {
                "method": "recovery after use",
                "temperature": 60.0, "temperatureUnit": "Cel",
                "atmosphere": "vacuum",
                "sourceLot": ["chcl_lot_1", "glycerol_lot_1"],
                "waterContent": 2.08, "waterContentUnit": "%",
                "waterContentMethod": "karl_fischer",
                "purityControl": "1H NMR in DMSO-d6 after recovery: unchanged, "
                "no ethyl acetate.",
            },
        },
    },
    "storage": {
        "container": "glass vial, PTFE-lined screw cap",
        "atmosphere": "N2, in a desiccator",
        "temperature": 25.0, "temperatureUnit": "Cel",
        "lightExposure": "dark",
        "waterContentMethod": "karl_fischer",
        "stabilityObservation": "clear, colourless liquid; no crystals or phase separation",
    },
    "water_basis": "water_included",
    "series": {"phase": "liquid"},
    "columns": {
        "batch": {"role": "sample"},
        "age / d": {"role": "storage", "field": "duration", "unit": "d"},
        "water at use / %": {"role": "storage", "field": "waterContent", "unit": "%"},
        "T / K": {"role": "input", "quantity": "temperature", "unit": "K"},
        "x(ChCl)": {"role": "composition", "quantity": "mole_fraction", "compound": "chcl"},
        "x(glycerol)": {"role": "composition", "quantity": "mole_fraction", "compound": "glycerol"},
        "x(water)": {"role": "composition", "quantity": "mole_fraction", "compound": "water"},
        "rho / kg m-3": {"role": "output", "quantity": "density", "unit": "kg/m3"},
        "eta / mPa s": {
            "role": "output", "quantity": "viscosity", "unit": "mPa.s",
            "uncertainty": "u(eta) / mPa s", "uncertainty_type": "standard",
            "method": "rheometer",
        },
        "u(eta) / mPa s": {"role": "uncertainty"},
    },
    "uncertainties": {
        "T / K": {"value": 0.02, "unit": "K"},
        "x(ChCl)": {"value": 0.0005},
        "x(glycerol)": {"value": 0.0005},
        "x(water)": {"value": 0.0005},
        "rho / kg m-3": {"value": 0.5, "unit": "kg/m3"},
    },
    "constants": [
        {"quantity": "pressure", "value": 101.3, "unit": "kPa",
         "uncertainty": {"value": 1.0, "unit": "kPa"}},
    ],
}


def build() -> dict:
    """The document, entirely from the mapping: no step after the ingest."""
    doc = build_document(_table(), SPEC)
    doc.curation.date = "2026-12-10"  # fixed, or the committed file goes stale every day
    return canonical_ids(json.loads(doc.model_dump_json(by_alias=True, exclude_none=True)))


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    text = render()
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            error(f"{OUT.name} — run python scripts/make_mides_example.py", label="stale:")
            return 1
        out.print(f"{OUT.name} is current", style="green")
        return 0
    OUT.write_text(text, encoding="utf-8")
    wrote(OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
