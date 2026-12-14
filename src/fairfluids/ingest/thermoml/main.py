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

from fairfluids.console import data, out, setup_logging

from . import convert


def main() -> None:
    setup_logging(logging.INFO)

    if len(sys.argv) < 2:
        out.print("Usage: python -m fairfluids.ingest.thermoml.main <thermoml.xml> [output.json]")
        sys.exit(1)

    xml_path = Path(sys.argv[1])
    if not xml_path.exists():
        out.print(f"Error: file not found: {xml_path}", style="bold red")
        sys.exit(1)

    result = convert(xml_path)

    if len(sys.argv) >= 3:
        out_path = Path(sys.argv[2])
        out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        out.print(f"Written to {out_path}", style="green")
    else:
        data(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
