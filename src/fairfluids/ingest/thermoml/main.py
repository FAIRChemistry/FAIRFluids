"""
CLI entry point for ThermoML → FAIRFluids (v3.3) conversion.

Usage::

    python -m fairfluids.ingest.thermoml.main <thermoml.xml> [output.json]

With an output path the result is written as formatted JSON-LD; otherwise it is
printed to standard output.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from . import convert


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s | %(name)s | %(message)s",
    )

    if len(sys.argv) < 2:
        print("Usage: python -m fairfluids.ingest.thermoml.main <thermoml.xml> [output.json]")
        sys.exit(1)

    xml_path = Path(sys.argv[1])
    if not xml_path.exists():
        print(f"Error: file not found: {xml_path}")
        sys.exit(1)

    result = convert(xml_path)

    if len(sys.argv) >= 3:
        out_path = Path(sys.argv[2])
        out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Written to {out_path}")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
