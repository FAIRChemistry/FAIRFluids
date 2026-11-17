"""Batch-load ThermoML XML files into Neo4j via ``from_thermoml``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from .driver import Neo4jConfig
from .loader import LoadSummary, Neo4jLoader

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class FileResult:
    path: str
    status: str
    document_id: str | None = None
    written_rows: int | None = None
    error: str | None = None
    elapsed_seconds: float | None = None


@dataclass
class BatchSummary:
    directory: str
    discovered: int
    attempted: int
    loaded: int
    failed: int
    skipped: int
    total_written_rows: int
    elapsed_seconds: float
    results: list[FileResult] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "directory": self.directory,
            "discovered": self.discovered,
            "attempted": self.attempted,
            "loaded": self.loaded,
            "failed": self.failed,
            "skipped": self.skipped,
            "totalWrittenRows": self.total_written_rows,
            "elapsedSeconds": round(self.elapsed_seconds, 3),
            "results": [
                {
                    "path": item.path,
                    "status": item.status,
                    "documentId": item.document_id,
                    "writtenRows": item.written_rows,
                    "error": item.error,
                    "elapsedSeconds": item.elapsed_seconds,
                }
                for item in self.results
            ],
        }


def default_ff2_root() -> Path:
    """Return the FAIRFluids repository root (parent of ``fairfluids-neo4j``)."""

    return Path(__file__).resolve().parents[3]


def ensure_ff2_importable(ff2_root: Path | None = None) -> Path:
    """Ensure ``fairfluids.ingest.thermoml`` is importable, return the FF2 root used."""

    root = (ff2_root or default_ff2_root()).resolve()
    # Prefer an installed ``fairfluids``; fall back to the sibling source tree.
    src_str = str(root / "src")
    if src_str not in sys.path:
        sys.path.append(src_str)
    try:
        import numpy  # noqa: F401
        import fairfluids.ingest.thermoml  # noqa: F401
    except ImportError as exc:
        raise ImportError(
            "Cannot import fairfluids.ingest.thermoml. Install FAIRFluids, e.g.\n"
            f"  pip install -e {root}\n"
            "when using the fairfluids-neo4j virtual environment."
        ) from exc
    return root


def discover_xml_files(directory: Path, *, recursive: bool = True) -> list[Path]:
    if not directory.is_dir():
        raise NotADirectoryError(f"not a directory: {directory}")
    pattern = "**/*.xml" if recursive else "*.xml"
    return sorted(path for path in directory.glob(pattern) if path.is_file())


def configure_logging(*, verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("neo4j.notifications").setLevel(logging.WARNING)


def load_thermoml_directory(
    directory: Path,
    config: Neo4jConfig,
    *,
    ff2_root: Path | None = None,
    recursive: bool = True,
    limit: int | None = None,
    skip: int = 0,
    continue_on_error: bool = True,
    init_schema: bool = True,
    fetch_from_pubchem: bool = False,
    include_unreviewed: bool = False,
    progress_every: int = 25,
    on_file_loaded: Callable[[FileResult], None] | None = None,
) -> BatchSummary:
    ensure_ff2_importable(ff2_root)
    from fairfluids.ingest.thermoml import from_thermoml

    files = discover_xml_files(directory, recursive=recursive)
    discovered = len(files)
    if skip:
        files = files[skip:]
    if limit is not None:
        files = files[:limit]
    skipped = discovered - len(files)
    started = time.monotonic()
    results: list[FileResult] = []
    loaded = 0
    failed = 0
    total_written_rows = 0
    schema_initialized = not init_schema

    with Neo4jLoader(config) as loader:
        for index, xml_path in enumerate(files, start=1):
            file_started = time.monotonic()
            try:
                document = from_thermoml(
                    xml_path,
                    fetch_from_pubchem=fetch_from_pubchem,
                )
                summary: LoadSummary = loader.load(
                    document,
                    init_schema=not schema_initialized,
                    include_unreviewed=include_unreviewed,
                )
                schema_initialized = True
                loaded += 1
                total_written_rows += summary.written_rows
                result = FileResult(
                    path=str(xml_path),
                    status="loaded",
                    document_id=summary.document_id,
                    written_rows=summary.written_rows,
                    elapsed_seconds=time.monotonic() - file_started,
                )
            except Exception as exc:
                failed += 1
                result = FileResult(
                    path=str(xml_path),
                    status="failed",
                    error=f"{type(exc).__name__}: {exc}",
                    elapsed_seconds=time.monotonic() - file_started,
                )
                LOGGER.error("Failed to load %s: %s", xml_path, exc)
                if not continue_on_error:
                    results.append(result)
                    raise
            results.append(result)
            if on_file_loaded is not None:
                on_file_loaded(result)
            if progress_every > 0 and index % progress_every == 0:
                LOGGER.info(
                    "Progress: %d/%d loaded, %d failed, %d rows written",
                    loaded,
                    index,
                    failed,
                    total_written_rows,
                )

    return BatchSummary(
        directory=str(directory.resolve()),
        discovered=discovered,
        attempted=len(files),
        loaded=loaded,
        failed=failed,
        skipped=skipped,
        total_written_rows=total_written_rows,
        elapsed_seconds=time.monotonic() - started,
        results=results,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fairfluids-neo4j load-thermoml",
        description=(
            "Load all ThermoML .xml files from a directory into Neo4j using "
            "ingest.thermoml.from_thermoml."
        ),
    )
    parser.add_argument(
        "directory",
        type=Path,
        help="Root directory containing ThermoML .xml files.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Optional dotenv file (defaults to .env in the current directory).",
    )
    parser.add_argument(
        "--ff2-root",
        type=Path,
        help="FAIRFluids repository root (default: parent of fairfluids-neo4j).",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan the top-level directory, not subdirectories.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Load at most this many XML files (useful for smoke tests).",
    )
    parser.add_argument(
        "--skip",
        type=int,
        default=0,
        help="Skip the first N discovered XML files.",
    )
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop on the first file that cannot be loaded.",
    )
    parser.add_argument(
        "--include-unreviewed",
        action="store_true",
        help=(
            "Load documents the review gate would hold back. The ThermoML "
            "ingest marks every document 'unreviewed' (nobody has looked at "
            "it), so a corpus batch needs this; the gate's default stays."
        ),
    )
    parser.add_argument(
        "--no-init-schema",
        action="store_true",
        help="Do not create constraints/indexes before loading.",
    )
    parser.add_argument(
        "--fetch-from-pubchem",
        action="store_true",
        help="Resolve missing compound metadata via PubChem (slow).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Write a JSON summary to this file.",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=25,
        help="Log progress every N files (0 disables).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable diagnostic logging.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    configure_logging(verbose=args.verbose)
    try:
        config = Neo4jConfig.from_env(args.env_file)
        summary = load_thermoml_directory(
            args.directory,
            config,
            ff2_root=args.ff2_root,
            recursive=not args.no_recursive,
            limit=args.limit,
            skip=args.skip,
            continue_on_error=not args.fail_fast,
            include_unreviewed=args.include_unreviewed,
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
    except Exception as exc:
        LOGGER.error("%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
