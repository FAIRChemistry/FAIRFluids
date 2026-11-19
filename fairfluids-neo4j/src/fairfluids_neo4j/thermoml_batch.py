"""Batch-load ThermoML XML files into Neo4j via ``from_thermoml``."""

from __future__ import annotations

import argparse
import json
import logging
import os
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
    # What did not reach the graph although the file loaded: series/datasets
    # the ingest dropped (IngestReport) and columns/compositions the projection
    # could not store (GraphProjection.skipped). Both used to reach only logs.
    ingest_dropped: dict[str, int] = field(default_factory=dict)
    projection_skipped: list[dict[str, Any]] = field(default_factory=list)
    projection_version: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "status": self.status,
            "documentId": self.document_id,
            "writtenRows": self.written_rows,
            "error": self.error,
            "elapsedSeconds": self.elapsed_seconds,
            "ingestDropped": self.ingest_dropped,
            "projectionSkipped": self.projection_skipped,
            "projectionVersion": self.projection_version,
        }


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
            "results": [item.as_dict() for item in self.results],
        }


#: The fairfluids release this projection is written against.
MIN_FAIRFLUIDS = (3, 3, 2)


def _version_tuple(text: str) -> tuple[int, ...]:
    parts = []
    for piece in str(text).split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def read_journal(path: Path) -> dict[str, dict[str, Any]]:
    """The last journal line per source path (a JSONL file, one line per file)."""
    done: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue  # a line cut off by a crash is simply redone
        done[entry.get("path", "")] = entry
    return done


def _append_journal(path: Path, result: "FileResult") -> None:
    """Append one line and make it durable before the next file starts: a
    crash (or a reboot, as on 2026-11-19) loses at most the file in flight."""
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(result.as_dict(), sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def default_ff2_root() -> Path:
    """Return the FAIRFluids repository root (parent of ``fairfluids-neo4j``)."""

    return Path(__file__).resolve().parents[3]


def ensure_ff2_importable(ff2_root: Path | None = None) -> Path:
    """Make ``fairfluids`` (>= the version this projection is written for)
    importable, and return the FF2 root used.

    An installed ``fairfluids`` is used when it is recent enough. Otherwise the
    sibling source tree is put *first* on ``sys.path`` — it used to be
    appended, so any stale installed copy silently won. Which one is used, and
    its version, is logged.
    """
    root = (ff2_root or default_ff2_root()).resolve()
    try:
        import fairfluids

        if _version_tuple(getattr(fairfluids, "__version__", "0")) >= MIN_FAIRFLUIDS:
            LOGGER.info("using installed fairfluids %s", fairfluids.__version__)
            return root
        LOGGER.warning(
            "installed fairfluids %s is older than %s; using the source tree at %s",
            fairfluids.__version__, ".".join(map(str, MIN_FAIRFLUIDS)), root,
        )
        for name in [m for m in sys.modules if m == "fairfluids" or m.startswith("fairfluids.")]:
            del sys.modules[name]
    except ImportError:
        pass
    src_str = str(root / "src")
    if src_str in sys.path:
        sys.path.remove(src_str)
    sys.path.insert(0, src_str)
    try:
        import fairfluids  # noqa: F401
        import fairfluids.ingest.thermoml  # noqa: F401
    except ImportError as exc:
        raise ImportError(
            "Cannot import fairfluids.ingest.thermoml. Install it into this "
            f"environment (pip install -e {root}, or the [ff2] extra)."
        ) from exc
    LOGGER.info("using fairfluids %s from %s", fairfluids.__version__, src_str)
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
    journal: Path | None = None,
    resume: bool = False,
) -> BatchSummary:
    ensure_ff2_importable(ff2_root)
    from fairfluids.ingest.thermoml import ingest_thermoml

    from .cypher import PROJECTION_VERSION

    files = discover_xml_files(directory, recursive=recursive)
    discovered = len(files)
    if skip:
        files = files[skip:]
    if resume:
        if journal is None:
            raise ValueError("--resume needs --journal")
        # Done means: loaded by *this* projection version. A file loaded by an
        # older projection, or one that failed, is attempted again.
        done = {
            path for path, entry in read_journal(journal).items()
            if entry.get("status") == "loaded"
            and entry.get("projectionVersion") == PROJECTION_VERSION
        }
        files = [f for f in files if str(f) not in done]
        LOGGER.info("resuming: %d file(s) already loaded per %s", len(done), journal)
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
                document, ingest_report = ingest_thermoml(
                    xml_path,
                    fetch_from_pubchem=fetch_from_pubchem,
                    validate=False,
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
                    ingest_dropped=dict(ingest_report.drop_reasons()),
                    projection_skipped=summary.skipped,
                    projection_version=PROJECTION_VERSION,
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
                    if journal is not None:
                        _append_journal(journal, result)
                    raise
            results.append(result)
            if journal is not None:
                _append_journal(journal, result)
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
        help="Write a JSON summary to this file (at the end of the run).",
    )
    parser.add_argument(
        "--journal",
        type=Path,
        help="Append one JSON line per file as it finishes (durable; survives a crash).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip files the --journal records as loaded by this projection version.",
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
            journal=args.journal,
            resume=args.resume,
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
