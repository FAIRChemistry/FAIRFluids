"""The ``fairfluids`` command-line interface.

One entry point over the pipeline stages::

    fairfluids ingest thermoml paper.xml -o doc.json
    fairfluids validate doc.json --format text
    fairfluids export rocrate doc.json -o doc.eln
    fairfluids info doc.json

Every subcommand reads and writes plain files, so the CLI composes with shell
tooling. ``validate`` exits non-zero when the document has ERROR-level issues,
which makes it usable as a CI or pre-commit gate.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Optional, Sequence

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------


def _cmd_ingest_thermoml(args: argparse.Namespace) -> int:
    from fairfluids.ingest.thermoml import convert

    if not args.input.exists():
        print(f"error: file not found: {args.input}", file=sys.stderr)
        return EXIT_USAGE

    doc = convert(args.input, fetch_from_pubchem=args.pubchem)
    payload = json.dumps(doc, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(payload)
    return EXIT_OK


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------


def _cmd_validate(args: argparse.Namespace) -> int:
    from fairfluids.validation import Config, Severity, validate

    if not args.input.exists():
        print(f"error: file not found: {args.input}", file=sys.stderr)
        return EXIT_USAGE

    cfg = Config()
    if args.external:
        cfg.allow_external = True
    report = validate(args.input, level=args.level, config=cfg)

    if args.format == "json":
        print(json.dumps(report.to_json(), indent=2, ensure_ascii=False))
    else:
        shown = [
            i
            for i in report.issues
            if i.severity >= (Severity.WARNING if args.quiet else Severity.INFO)
        ]
        for issue in shown:
            print(issue)
        counts = (len(report.errors()), len(report.warnings()), len(report.infos()))
        print(
            f"{args.input.name}: {counts[0]} error(s), {counts[1]} warning(s), "
            f"{counts[2]} info — {'OK' if report.ok() else 'INVALID'}"
        )
    return EXIT_OK if report.ok() else EXIT_INVALID


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


def _cmd_export_rocrate(args: argparse.Namespace) -> int:
    from fairfluids.export.rocrate import main as rocrate_main

    argv = [str(args.input), "-o", str(args.out), "--grain", args.grain]
    for src in args.source:
        argv += ["--source", str(src)]
    return rocrate_main(argv)


# ---------------------------------------------------------------------------
# info
# ---------------------------------------------------------------------------


def _cmd_info(args: argparse.Namespace) -> int:
    from fairfluids.viz import summary

    if not args.input.exists():
        print(f"error: file not found: {args.input}", file=sys.stderr)
        return EXIT_USAGE

    info = summary(args.input)
    if args.format == "json":
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        width = max(len(k) for k in info)
        for key, value in info.items():
            if isinstance(value, list):
                value = f"{len(value)}: {', '.join(map(str, value[:8]))}" + (
                    " …" if len(value) > 8 else ""
                )
            print(f"{key:<{width}}  {value}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fairfluids",
        description="FAIRFluids v3.2 — ingest, validate, export and inspect documents.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log at INFO level")
    sub = parser.add_subparsers(dest="command", required=True)

    # --- ingest ---
    ingest = sub.add_parser("ingest", help="build a document from a source format")
    ingest_sub = ingest.add_subparsers(dest="format", required=True)
    thermoml = ingest_sub.add_parser("thermoml", help="ThermoML XML → FAIRFluids JSON-LD")
    thermoml.add_argument("input", type=Path, help="ThermoML XML file")
    thermoml.add_argument("-o", "--out", type=Path, help="output JSON (default: stdout)")
    thermoml.add_argument(
        "--pubchem", action="store_true", help="enrich compounds from PubChem (network access)"
    )
    thermoml.set_defaults(func=_cmd_ingest_thermoml)

    # --- validate ---
    val = sub.add_parser("validate", help="run the semantic validator (exit 1 on ERROR)")
    val.add_argument("input", type=Path, help="FAIRFluids document JSON")
    val.add_argument("--level", type=int, metavar="L", help="cap the highest rule layer (0–7)")
    val.add_argument(
        "--external", action="store_true", help="enable L7 external-consistency rules (opt-in)"
    )
    val.add_argument("--format", choices=["text", "json"], default="text")
    val.add_argument("-q", "--quiet", action="store_true", help="hide INFO-level issues")
    val.set_defaults(func=_cmd_validate)

    # --- export ---
    exp = sub.add_parser("export", help="export a document to another format")
    exp_sub = exp.add_subparsers(dest="format", required=True)
    rocrate = exp_sub.add_parser("rocrate", help="FAIRFluids JSON → ELN RO-Crate (.eln)")
    rocrate.add_argument("input", type=Path, help="FAIRFluids document JSON")
    rocrate.add_argument("-o", "--out", type=Path, required=True, help="output .eln path")
    rocrate.add_argument("--grain", choices=["dataset", "document"], default="dataset")
    rocrate.add_argument(
        "--source", type=Path, action="append", default=[], help="source file to attach (repeatable)"
    )
    rocrate.set_defaults(func=_cmd_export_rocrate)

    # --- info ---
    info = sub.add_parser("info", help="print document-level counts and identifiers")
    info.add_argument("input", type=Path, help="FAIRFluids document JSON")
    info.add_argument("--format", choices=["text", "json"], default="text")
    info.set_defaults(func=_cmd_info)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s | %(name)s | %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
