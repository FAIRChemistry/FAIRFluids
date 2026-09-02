"""Document-to-graph orchestration and command-line entry point."""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from pydantic import BaseModel

from .cypher import WRITE_QUERIES
from .driver import Neo4jConfig, Neo4jConnection
from .input_adapter import DocumentIR, load_document
from .projection import GraphProjection, project_document

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoadSummary:
    document_id: str
    system_keys: dict[str, str]
    projected_counts: dict[str, int]
    written_rows: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "documentId": self.document_id,
            "systemKeys": self.system_keys,
            "projectedCounts": self.projected_counts,
            "writtenRows": self.written_rows,
        }


class Neo4jLoader:
    def __init__(
        self,
        config: Neo4jConfig,
        connection: Neo4jConnection | None = None,
    ):
        self.config = config
        self._connection = connection
        self._owns_connection = connection is None

    def __enter__(self) -> "Neo4jLoader":
        if self._connection is None:
            self._connection = Neo4jConnection(self.config)
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def connection(self) -> Neo4jConnection:
        if self._connection is None:
            self._connection = Neo4jConnection(self.config)
        return self._connection

    def close(self) -> None:
        if self._connection is not None and self._owns_connection:
            self._connection.close()
            self._connection = None

    def init_schema(self) -> None:
        self.connection.init_schema()

    def load(
        self,
        source: str | Path | dict[str, Any] | BaseModel | DocumentIR,
        *,
        init_schema: bool = True,
    ) -> LoadSummary:
        document = source if isinstance(source, DocumentIR) else load_document(source)
        projection: GraphProjection = project_document(document)
        if init_schema:
            self.init_schema()

        batches = projection.batches()
        written_rows = 0
        for name, query in WRITE_QUERIES:
            rows = batches[name]
            if not rows:
                continue
            LOGGER.debug("Writing %d %s rows", len(rows), name)
            written_rows += self.connection.execute_batch(query, rows)

        system_keys = {row["systemId"]: row["systemKey"] for row in projection.systems}
        return LoadSummary(
            document_id=document.documentID,
            system_keys=system_keys,
            projected_counts=projection.counts(),
            written_rows=written_rows,
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fairfluids-neo4j",
        description="Load FAIRFluids 3.1/3.2 JSON or YAML into Neo4j.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Optional dotenv file (defaults to .env in the current directory).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable diagnostic logging.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    load = subparsers.add_parser("load", help="Load one FAIRFluids document.")
    load.add_argument("document", type=Path)
    load.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help="Rows per transaction (default: 1000 or environment setting).",
    )

    init = subparsers.add_parser(
        "init-schema", help="Create constraints and indexes idempotently."
    )
    init.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help=argparse.SUPPRESS,
    )

    load_thermoml = subparsers.add_parser(
        "load-thermoml",
        help="Load all ThermoML .xml files from a directory.",
    )
    load_thermoml.add_argument("directory", type=Path)
    load_thermoml.add_argument("--env-file", type=Path)
    load_thermoml.add_argument("--ff2-root", type=Path)
    load_thermoml.add_argument("--no-recursive", action="store_true")
    load_thermoml.add_argument("--limit", type=int)
    load_thermoml.add_argument("--skip", type=int, default=0)
    load_thermoml.add_argument("--fail-fast", action="store_true")
    load_thermoml.add_argument("--no-init-schema", action="store_true")
    load_thermoml.add_argument("--fetch-from-pubchem", action="store_true")
    load_thermoml.add_argument("--report", type=Path)
    load_thermoml.add_argument("--progress-every", type=int, default=25)
    load_thermoml.add_argument("--verbose", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("neo4j.notifications").setLevel(logging.WARNING)
    try:
        if args.command == "load-thermoml":
            from .thermoml_batch import load_thermoml_directory

            config = Neo4jConfig.from_env(args.env_file)
            summary = load_thermoml_directory(
                args.directory,
                config,
                ff2_root=args.ff2_root,
                recursive=not args.no_recursive,
                limit=args.limit,
                skip=args.skip,
                continue_on_error=not args.fail_fast,
                init_schema=not args.no_init_schema,
                fetch_from_pubchem=args.fetch_from_pubchem,
                progress_every=args.progress_every,
            )
            payload = summary.as_dict()
            print(json.dumps(payload, indent=2, sort_keys=True))
            if args.report is not None:
                args.report.write_text(
                    json.dumps(payload, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
            return 1 if summary.failed else 0

        config = Neo4jConfig.from_env(
            args.env_file,
            batch_size=getattr(args, "batch_size", None),
        )
        with Neo4jLoader(config) as loader:
            if args.command == "init-schema":
                loader.init_schema()
                print("Neo4j constraints and indexes are ready.")
            else:
                summary = loader.load(args.document)
                print(json.dumps(summary.as_dict(), indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        LOGGER.error("%s", exc)
        return 1


__all__ = ["LoadSummary", "Neo4jLoader", "main"]
