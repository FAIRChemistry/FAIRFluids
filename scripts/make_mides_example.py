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
    for batch in ("fresh", "cycle_1"):
        for i, t in enumerate(T):
            x_chcl, x_gly, x_w = X[batch]
            rows.append({
                "T / K": t, "x(ChCl)": x_chcl, "x(glycerol)": x_gly, "x(water)": x_w,
                "rho / kg m-3": RHO[batch][i], "eta / mPa s": ETA[batch][i],
                "u(eta) / mPa s": round(0.02 * ETA[batch][i], 1),
            })
    return pd.DataFrame(rows)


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
    },
    "compounds": {
        "chcl": {
            "commonName": "Choline chloride",
            "standardInChIKey": "SGMZJAMFUVOLNK-UHFFFAOYSA-M",
            "smiles": "C[N+](C)(C)CCO.[Cl-]",
            "casNumber": "67-48-1",
            "pubChemID": 6209,
            "molecularWeight": 139.62,
        },
        "glycerol": {
            "commonName": "Glycerol",
            "standardInChIKey": "PEDCQBHIVMGVHV-UHFFFAOYSA-N",
            "smiles": "C(C(CO)O)O",
            "casNumber": "56-81-5",
            "pubChemID": 753,
            "molecularWeight": 92.094,
        },
        "water": {
            "commonName": "Water",
            "standardInChIKey": "XLYOFNOQVPJJNP-UHFFFAOYSA-N",
            "smiles": "O",
            "casNumber": "7732-18-5",
            "pubChemID": 962,
            "molecularWeight": 18.015,
        },
    },
    "columns": {
        "T / K": {"role": "input", "quantity": "temperature", "unit": "K"},
        "x(ChCl)": {"role": "composition", "quantity": "mole_fraction", "compound": "chcl"},
        "x(glycerol)": {"role": "composition", "quantity": "mole_fraction", "compound": "glycerol"},
        "x(water)": {"role": "composition", "quantity": "mole_fraction", "compound": "water"},
        "rho / kg m-3": {"role": "output", "quantity": "density", "unit": "kg/m3"},
        "eta / mPa s": {
            "role": "output", "quantity": "viscosity", "unit": "mPa.s",
            "uncertainty": "u(eta) / mPa s",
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

#: The two batches, in the order the table groups them into series.
BATCHES = ("fresh", "cycle_1")

LOTS = {
    "chcl": {
        "lotID": "chcl_lot_1",
        "source": "commercial",
        "supplier": "Example Chemicals, >= 98 %",
        "productNumber": "EX-1001",
        "lotNumber": "L-24-0317",
        "step": [
            {"step": 1, "purity": 98.0, "purityBasis": "mass_fraction",
             "analysisMethod": ["Stated by supplier"]},
            {"step": 2, "purificationMethod": ["Dried by vacuum heating"],
             "waterMassPercent": 0.05, "analysisMethod": ["Karl Fischer titration"]},
        ],
        "externalReference": [{
            "referenceID": "xdl_chcl_drying", "type": "xdl",
            "identifier": "protocols/chcl_drying.xdl",
            "description": "Drying of choline chloride: 24 h at 353 K under vacuum.",
        }],
    },
    "glycerol": {
        "lotID": "glycerol_lot_1",
        "source": "commercial",
        "supplier": "Example Chemicals, >= 99.5 %",
        "productNumber": "EX-2002",
        "lotNumber": "L-24-0522",
        "step": [
            {"step": 1, "purity": 99.5, "purityBasis": "mass_fraction",
             "analysisMethod": ["Stated by supplier"]},
            {"step": 2, "purificationMethod": ["Dried by vacuum heating"],
             "waterMassPercent": 0.08, "analysisMethod": ["Karl Fischer titration"]},
        ],
    },
}

METHODS = [
    {
        "methodID": "rheometer",
        "type": "experimental",
        "name": "Rotational rheometer, cone-plate (Example RM 100)",
        "description": "Cone-plate 50 mm / 1 deg, Peltier plate; Newtonian behaviour "
        "checked between 10 and 500 1/s.",
        "parameter": [{"name": "shearRate", "numericValue": 100.0, "unit": {"ucumCode": "/s"}}],
    },
    {
        "methodID": "karl_fischer",
        "type": "experimental",
        "name": "Coulometric Karl Fischer titration (Example KF 30)",
        "description": "About 0.1 g of sample per determination, triplicate; "
        "checked against a 0.1 % water standard.",
    },
]

PERCENT = {"ucumCode": "%"}


def _samples() -> list[dict]:
    lots = [LOTS["chcl"]["lotID"], LOTS["glycerol"]["lotID"]]
    fresh = {
        "sampleID": "glyceline_b1",
        "description": "Glyceline, ChCl : glycerol 1 : 2 (molar), batch 1.",
        "preparedAt": "2026-03-02T09:00",
        "reuseCycle": 0,
        "preparation": {
            "method": "heating and stirring",
            "description": "Weighed into a closed vial in a nitrogen glovebox; stirred "
            "at 353 K until a clear liquid had formed (about 1 h).",
            "temperature": 80.0,
            "temperatureUnit": {"ucumCode": "Cel"},
            "atmosphere": "N2",
            "sourceLot": lots,
            "weighing": [
                {"lotID": lots[0], "mass": 13.9620, "massUnit": {"ucumCode": "g"},
                 "balanceResolution": 0.0001},
                {"lotID": lots[1], "mass": 18.4188, "massUnit": {"ucumCode": "g"},
                 "balanceResolution": 0.0001},
            ],
            "waterContent": 0.35,
            "waterContentUnit": PERCENT,
            "waterContentMethodID": "karl_fischer",
            "purityControl": "1H NMR in DMSO-d6: no signals of choline esters.",
        },
    }
    recovered = {
        "sampleID": "glyceline_b1_c1",
        "description": "Batch 1 recovered after its first use in a biocatalytic reaction.",
        "preparedAt": "2026-03-09T14:00",
        "derivedFrom": fresh["sampleID"],
        "reuseCycle": 1,
        "recoveryMethod": "Product extracted with ethyl acetate (3 x 5 mL); "
        "solvent then vacuum-dried for 2 h at 333 K.",
        "recoveredFraction": 0.91,
        "preparation": {
            "method": "recovery after use",
            "temperature": 60.0,
            "temperatureUnit": {"ucumCode": "Cel"},
            "atmosphere": "vacuum",
            "sourceLot": lots,
            "waterContent": 2.08,
            "waterContentUnit": PERCENT,
            "waterContentMethodID": "karl_fischer",
            "purityControl": "1H NMR in DMSO-d6 after recovery: unchanged, no ethyl acetate.",
        },
    }
    return [fresh, recovered]


def _storage(days: float, water: float) -> dict:
    return {
        "container": "glass vial, PTFE-lined screw cap",
        "atmosphere": "N2, in a desiccator",
        "temperature": 25.0,
        "temperatureUnit": {"ucumCode": "Cel"},
        "lightExposure": "dark",
        "duration": days,
        "durationUnit": {"ucumCode": "d"},
        "waterContent": water,
        "waterContentUnit": PERCENT,
        "waterContentMethodID": "karl_fischer",
        "stabilityObservation": "clear, colourless liquid; no crystals or phase separation",
    }


def build() -> dict:
    doc = build_document(_table(), SPEC)
    data = json.loads(doc.model_dump_json(by_alias=True, exclude_none=True))

    for compound in data["compound"]:
        if compound["compoundID"] in LOTS:
            compound["lot"] = [LOTS[compound["compoundID"]]]
    roles = {"chcl": "hba", "glycerol": "hbd", "water": "solvent_minor"}
    for system in data["system"]:
        for component in system["component"]:
            component["role"] = roles[component["compoundID"]]

    data["method"].extend(METHODS)
    for dim in data["stateSpace"][0]["outputProperty"]:
        if dim["quantity"].startswith("viscosity"):
            dim["methodID"] = "rheometer"

    data["sample"] = _samples()
    storage = {"fresh": _storage(2.0, 0.36), "cycle_1": _storage(1.0, 2.10)}
    series = data["dataset"][0]["series"]
    for s, batch, sample in zip(series, BATCHES, data["sample"], strict=True):
        water = next(
            e["value"] for c in s["condition"] if c.get("composition")
            for e in c["composition"]["entry"] if e["compoundID"] == "water"
        )
        assert water == X[batch][2], f"series {s['seriesID']} is not batch {batch!r}"
        s["sampleID"] = sample["sampleID"]
        s["phase"] = "liquid"
        s["sampleStorage"] = storage[batch]
        for cond in s["condition"]:
            if cond.get("composition"):
                cond["composition"]["waterBasis"] = "water_included"
        for point in s["datapoint"]:
            for v in point.get("outputValue", []) + point.get("inputValue", []):
                if v.get("uncertainty") and not v["uncertainty"].get("type"):
                    v["uncertainty"]["type"] = "standard_uncertainty"
    return canonical_ids(data)


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    text = render()
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print(f"stale: {OUT.name} — run python scripts/make_mides_example.py", file=sys.stderr)
            return 1
        print(f"{OUT.name} is current")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
