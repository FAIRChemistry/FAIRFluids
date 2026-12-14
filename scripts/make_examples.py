"""Generate the shipped example documents — synthetic, not measured data.

The repository used to ship two real ThermoML files from the NIST/TRC archive
and the documents ingested from them. Corpus files stay out of git (audit
decision 7.4), so the examples are made here instead: smooth, plausible
water/urea numbers written as ThermoML, then ingested like any paper. They
exercise what the real ones did — a temperature scan at fixed pressure, a
composition axis, a fixed molality converted to mole fractions, two
properties — and they say on the label that they are synthetic.

    python scripts/make_examples.py          # (re)write examples/synthetic_*
    python scripts/make_examples.py --check  # CI: committed files are current
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))  # the ThermoML builder of the test suite

from fairfluids.console import error, out, wrote  # noqa: E402
from fixtures_thermoml import Dataset, Term, build_thermoml  # noqa: E402

EXAMPLES = ROOT / "examples"
TITLE = "Synthetic example data (not measured) - FAIRFluids"
WATER = (1, "water", "H2O")
UREA = (2, "urea", "CH4N2O")

TEMPERATURES = [283.15 + 5 * i for i in range(9)]  # 283.15 … 323.15 K


def _rho_water(t: float) -> float:
    return round(1000.0 - 0.0045 * (t - 277.13) ** 2, 2)


def _sound_water(t: float) -> float:
    c = t - 273.15
    return round(1402.4 + 5.0 * c - 0.058 * c * c, 1)


def density_xml() -> str:
    """Density of water and water/urea at 101.325 kPa: T scan, x(urea) axis."""
    pure = Dataset(
        components=[1],
        property_name="Mass density, kg/m3",
        property_group="VolumetricProp",
        constraints=[("Pressure, kPa", None, 101.325)],
        variables=[Term("Temperature, K")],
        rows=[([t], _rho_water(t)) for t in TEMPERATURES],
    )
    mixture = Dataset(
        components=[1, 2],
        property_name="Mass density, kg/m3",
        property_group="VolumetricProp",
        constraints=[("Pressure, kPa", None, 101.325)],
        variables=[Term("Temperature, K"), Term("Mole fraction", 2)],
        rows=[
            ([t, x], round(_rho_water(t) + 260.0 * x, 2))
            for x in (0.02, 0.05, 0.10)
            for t in TEMPERATURES
        ],
    )
    return build_thermoml(
        [WATER, UREA], [pure, mixture], doi="10.0000/fairfluids-example-density", title=TITLE
    )


def sound_speed_xml() -> str:
    """Speed of sound of water and of urea solutions at fixed molality."""
    pure = Dataset(
        components=[1],
        property_name="Speed of sound, m/s",
        property_group="RefractionSurfaceTensionSoundSpeed",
        constraints=[("Pressure, kPa", None, 101.325)],
        variables=[Term("Temperature, K")],
        rows=[([t], _sound_water(t)) for t in TEMPERATURES],
    )
    solutions = [
        Dataset(
            components=[1, 2],
            solvents=[1],
            property_name="Speed of sound, m/s",
            property_group="RefractionSurfaceTensionSoundSpeed",
            constraints=[("Pressure, kPa", None, 101.325), ("Molality, mol/kg", 2, m)],
            variables=[Term("Temperature, K")],
            rows=[([t], round(_sound_water(t) + 30.0 * m, 1)) for t in TEMPERATURES],
        )
        for m in (1.0, 2.0)
    ]
    return build_thermoml(
        [WATER, UREA], [pure, *solutions],
        doi="10.0000/fairfluids-example-sound-speed", title=TITLE,
    )


EXAMPLE_SOURCES = {
    "synthetic_water_urea_density": density_xml,
    "synthetic_water_urea_sound_speed": sound_speed_xml,
}


def render() -> dict[str, str]:
    """{file name: content} for every example XML and its ingested document."""
    import tempfile

    from fairfluids.ingest.thermoml import ingest_thermoml

    out: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for stem, make in EXAMPLE_SOURCES.items():
            xml = make()
            out[f"{stem}.xml"] = xml
            # ingest from a file of the same name, so the curation's source
            # hash is the committed file's
            path = Path(tmp) / f"{stem}.xml"
            path.write_text(xml, encoding="utf-8")
            doc, report = ingest_thermoml(path)
            if not report.ok():
                raise SystemExit(f"{stem}: the synthetic document does not validate")
            data = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
            # the ingest date is not part of the example
            data.get("curation", {}).pop("date", None)
            out[f"{stem}.json"] = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if examples/ is stale")
    args = parser.parse_args(argv)
    logging.disable(logging.WARNING)

    stale = []
    for name, content in render().items():
        path = EXAMPLES / name
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(name)
        else:
            path.write_text(content, encoding="utf-8")
            wrote(path.relative_to(ROOT))
    if stale:
        error(f"{stale} — run python scripts/make_examples.py", label="stale:")
        return 1
    if args.check:
        out.print("examples/ is current", style="green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
