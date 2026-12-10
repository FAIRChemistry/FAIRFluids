"""The ``fairfluids`` command-line interface.

One entry point over the pipeline stages::

    fairfluids ingest thermoml paper.xml -o doc.json
    fairfluids validate doc.json --format text
    fairfluids export rocrate doc.json -o doc.eln
    fairfluids export thermoml doc.json -o doc.xml --validate
    fairfluids info doc.json
    fairfluids graph load doc.json --include-unreviewed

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


def _csv_list(text: str) -> list[str]:
    """``"density, viscosity"`` -> ``["density", "viscosity"]``."""
    return [part.strip() for part in text.split(",") if part.strip()]


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------


def _cmd_ingest_csv(args: argparse.Namespace) -> int:
    from fairfluids.ingest.tabular import (
        TabularIngestError,
        dump_spec,
        from_table,
        scaffold_spec,
    )

    if not args.input.exists():
        print(f"error: file not found: {args.input}", file=sys.stderr)
        return EXIT_USAGE

    if args.scaffold:
        spec, notes = scaffold_spec(args.input)
        text = dump_spec(spec)
        if args.out:
            args.out.write_text(text, encoding="utf-8")
            print(f"wrote {args.out}")
        else:
            print(text)
        for note in notes:
            print(f"note: {note}", file=sys.stderr)
        print(
            "\nReview the mapping before using it — every guess above is a guess.",
            file=sys.stderr,
        )
        return EXIT_OK

    try:
        doc, report = from_table(args.input, args.map, strict=not args.force)
    except TabularIngestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INVALID

    payload = doc.model_dump_json(by_alias=True, exclude_none=True, indent=2)
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(payload)

    n_points = sum(len(s.datapoint) for ds in doc.dataset for s in ds.series)
    n_series = sum(len(ds.series) for ds in doc.dataset)
    print(
        f"{n_points} data point(s) in {n_series} series; "
        f"{len(report.errors())} error(s), {len(report.warnings())} warning(s)",
        file=sys.stderr,
    )
    return EXIT_OK if report.ok() else EXIT_INVALID


def _cmd_template(args: argparse.Namespace) -> int:
    from fairfluids.core.lib import QuantityKind
    from fairfluids.ingest.tabular import build_template_spec, write_template
    from fairfluids.ingest.tabular.template import TemplateError

    if args.list_quantities:
        for q in sorted(q.value for q in QuantityKind):
            print(q)
        return EXIT_OK

    units = {}
    for item in args.unit:
        quantity, _, unit = item.partition("=")
        if not unit:
            print(f"error: --unit expects quantity=ucum, got {item!r}", file=sys.stderr)
            return EXIT_USAGE
        units[quantity.strip()] = unit.strip()

    try:
        spec = build_template_spec(
            properties=args.properties,
            inputs=args.inputs,
            compounds=args.compounds,
            units=units,
            uncertainty=not args.no_uncertainty,
            document_id=args.document_id,
            mides=args.mides,
        )
        out = write_template(spec, args.out, n_rows=args.rows)
    except TemplateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    print(f"wrote {out}")
    print(f"columns: {', '.join(spec.columns)}", file=sys.stderr)
    print(
        "Fill it in, then: fairfluids ingest csv "
        f"{out.name} -o document.json  (no mapping file needed)",
        file=sys.stderr,
    )
    return EXIT_OK


def _cmd_ingest_thermoml(args: argparse.Namespace) -> int:
    from fairfluids.ingest.thermoml import ingest_thermoml

    if not args.input.exists():
        print(f"error: file not found: {args.input}", file=sys.stderr)
        return EXIT_USAGE

    # Validated and accounted for: what was dropped (and why) goes to stderr,
    # and validator ERRORs make the exit code non-zero — the document is still
    # written, so it can be inspected.
    doc, report = ingest_thermoml(args.input, fetch_from_pubchem=args.pubchem)
    payload = json.dumps(
        doc.model_dump(mode="json", by_alias=True, exclude_none=True),
        indent=2,
        ensure_ascii=False,
    )
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(payload)
    print(f"{args.input.name}: {report.summary()}", file=sys.stderr)
    if not report.ok():
        for issue in report.validation.errors()[:20]:
            print(f"  {issue}", file=sys.stderr)
        return EXIT_INVALID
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
    if args.profile == "mides":
        from fairfluids.validation.mides import check_mides

        report.extend(check_mides(json.loads(args.input.read_text(encoding="utf-8"))).issues)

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


def _cmd_export_thermoml(args: argparse.Namespace) -> int:
    from fairfluids.export.thermoml import main as thermoml_main

    argv = [str(args.input), "-o", str(args.out)]
    if args.validate:
        argv.append("--validate")
    if args.xsd:
        argv += ["--xsd", str(args.xsd)]
    if args.report:
        argv.append("--report")
    return thermoml_main(argv)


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
# graph
# ---------------------------------------------------------------------------


def _cmd_graph_load(args: argparse.Namespace) -> int:
    try:
        from fairfluids_neo4j.driver import Neo4jConfig
        from fairfluids_neo4j.loader import Neo4jLoader
        from fairfluids_neo4j.review import ReviewGateError
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.split(".")[0] != "fairfluids_neo4j":
            raise  # the adapter is there but one of *its* imports is broken
        # fairfluids-neo4j is a sibling project, not a PyPI extra.
        repo = Path(__file__).resolve().parents[2] / "fairfluids-neo4j"
        print(
            "error: graph commands need the fairfluids-neo4j adapter in this "
            f"environment:\n  pip install -e {repo}",
            file=sys.stderr,
        )
        return EXIT_USAGE

    if args.directory is None and args.document is None:
        print("error: graph load requires a document or --dir", file=sys.stderr)
        return EXIT_USAGE
    if args.directory is not None and args.document is not None:
        print("error: pass a document or --dir, not both", file=sys.stderr)
        return EXIT_USAGE

    try:
        config = Neo4jConfig.from_env()
        with Neo4jLoader(config) as loader:
            if args.directory:
                summary = loader.load_directory(
                    args.directory,
                    include_unreviewed=args.include_unreviewed,
                )
                print(json.dumps(summary.as_dict(), indent=2, sort_keys=True))
                return EXIT_INVALID if summary.failed else EXIT_OK
            summary = loader.load(
                args.document,
                include_unreviewed=args.include_unreviewed,
            )
            print(json.dumps(summary.as_dict(), indent=2, sort_keys=True))
            return EXIT_OK
    except ReviewGateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INVALID
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INVALID


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fairfluids",
        description="FAIRFluids v3.3 — ingest, validate, export and inspect documents.",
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

    csv = ingest_sub.add_parser(
        "csv",
        help="CSV/Excel table → FAIRFluids JSON (a filled template needs no mapping)",
    )
    csv.add_argument("input", type=Path, help="CSV, TSV or Excel table")
    csv.add_argument("-o", "--out", type=Path, help="output JSON (default: stdout)")
    csv.add_argument(
        "-m", "--map", type=Path, help="mapping spec (YAML). Omit for a filled template."
    )
    csv.add_argument(
        "--scaffold",
        action="store_true",
        help="do not ingest — guess a mapping from the headers and print it for editing",
    )
    csv.add_argument(
        "--force", action="store_true", help="write the document even if it has ERRORs"
    )
    csv.set_defaults(func=_cmd_ingest_csv)

    # --- validate ---
    val = sub.add_parser("validate", help="run the semantic validator (exit 1 on ERROR)")
    val.add_argument("input", type=Path, help="FAIRFluids document JSON")
    val.add_argument("--level", type=int, metavar="L", help="cap the highest rule layer (0–7)")
    val.add_argument(
        "--external", action="store_true", help="enable L7 external-consistency rules (opt-in)"
    )
    val.add_argument(
        "--profile",
        choices=["mides"],
        help="also check a reporting profile: 'mides' = Minimum Information for DES "
        "Experiments (missing R/R* items are ERRORs, Rec items INFO)",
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
    tml = exp_sub.add_parser("thermoml", help="FAIRFluids JSON → ThermoML 4.0 XML")
    tml.add_argument("input", type=Path, help="FAIRFluids document JSON")
    tml.add_argument("-o", "--out", type=Path, required=True, help="output .xml path")
    tml.add_argument(
        "--validate", action="store_true",
        help="validate against the ThermoML XSD ($FAIRFLUIDS_THERMOML_XSD or --xsd)",
    )
    tml.add_argument("--xsd", type=Path, default=None, help="path to ThermoML.xsd")
    tml.add_argument("--report", action="store_true", help="print the export report (JSON)")
    tml.set_defaults(func=_cmd_export_thermoml)

    # --- template ---
    tpl = sub.add_parser(
        "template",
        help="generate a fillable CSV/Excel template with units and validation built in",
    )
    tpl.add_argument(
        "-p",
        "--properties",
        type=_csv_list,
        default=[],
        metavar="Q[,Q...]",
        help="measured properties, e.g. density,viscosity",
    )
    tpl.add_argument(
        "-i",
        "--inputs",
        type=_csv_list,
        default=None,
        metavar="Q[,Q...]",
        help="varied state coordinates (default: temperature)",
    )
    tpl.add_argument(
        "-c",
        "--compounds",
        type=_csv_list,
        default=[],
        metavar="ID[,ID...]",
        help="components of the mixture; each gets a mole-fraction column",
    )
    tpl.add_argument(
        "-u",
        "--unit",
        action="append",
        default=[],
        metavar="Q=UCUM",
        help="override a default unit, e.g. -u temperature=Cel (repeatable)",
    )
    tpl.add_argument("-o", "--out", type=Path, default=Path("fairfluids_template.xlsx"))
    tpl.add_argument("--rows", type=int, default=24, help="pre-validated rows (default: 24)")
    tpl.add_argument("--document-id", default="my_measurements")
    tpl.add_argument("--no-uncertainty", action="store_true", help="omit the u(...) columns")
    tpl.add_argument(
        "--mides",
        action="store_true",
        help="also ask for the MIDES minimum information: lots, prepared batches, "
        "storage and water content at use (sheets 'lots' and 'samples')",
    )
    tpl.add_argument(
        "--list-quantities", action="store_true", help="print the quantity vocabulary and exit"
    )
    tpl.set_defaults(func=_cmd_template)

    # --- info ---
    info = sub.add_parser("info", help="print document-level counts and identifiers")
    info.add_argument("input", type=Path, help="FAIRFluids document JSON")
    info.add_argument("--format", choices=["text", "json"], default="text")
    info.set_defaults(func=_cmd_info)

    # --- graph ---
    graph = sub.add_parser("graph", help="load documents into Neo4j")
    graph_sub = graph.add_subparsers(dest="action", required=True)
    gload = graph_sub.add_parser(
        "load",
        help="project a document (or a folder of documents) into Neo4j",
    )
    gload.add_argument(
        "document",
        type=Path,
        nargs="?",
        help="FAIRFluids JSON/YAML file",
    )
    gload.add_argument(
        "--dir",
        type=Path,
        dest="directory",
        help="load every JSON/YAML document in this folder (recursive)",
    )
    gload.add_argument(
        "--include-unreviewed",
        action="store_true",
        help="also load documents whose curation reviewStatus is still unreviewed",
    )
    gload.set_defaults(func=_cmd_graph_load)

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
