"""Schema version of the documents this package reads and writes.

v3.3 changed how documents are *shaped*, not just what they may carry:
composition coordinates are declared axes bound by ``dimensionID``,
``datapointID`` is document-unique, and ``Derivation`` lives at document level
and is referenced. A pre-v3.3 document therefore does not merely lack fields —
its composition coordinates are invisible to the ID join every consumer now
performs, which would silently drop the most important coordinate instead of
failing. So the cutover is hard: loaders refuse such documents and point at the
migration, rather than half-reading them.

Documents with no ``version`` at all are accepted: the schema deliberately
keeps document metadata optional so incrementally built documents (authoring
UI, PDF extraction) stay serializable mid-construction.

v3.4 moved the sample out of the series (``Series.preparation`` became the
document-level ``Sample`` referenced by ``Series.sampleID``). A v3.3 document
without inline preparations reads unchanged, so the version floor stays at
3.3; one that still carries ``Series.preparation`` is refused, because a
reader would otherwise drop the preparation without a word. There is no
migration for this step: such documents are re-ingested from their source.
The same holds for state spaces that still use ``inputDimension`` /
``outputDimension`` (v3.4 names them ``inputParameter`` / ``outputProperty``):
read as they are, their axes would vanish.
"""

from __future__ import annotations

from typing import Any, Optional

#: The schema version this package implements.
SCHEMA_VERSION = "3.4"

#: Oldest document version that can be read without migration.
MINIMUM_SUPPORTED_VERSION = (3, 3)

MIGRATION_HINT = (
    "Re-ingest the source (ThermoML/PDF/table) with this version of fairfluids; "
    "there is no migration (the 3.2 -> 3.3 script was retired with v3.4, whose "
    "documents it could not produce)."
)


class UnsupportedDocumentVersion(ValueError):
    """A document declares a schema version this package cannot read."""


def parse_version(value: Any) -> Optional[tuple[int, ...]]:
    """``"3.2.1"`` → ``(3, 2, 1)``; ``None`` when unparsable."""
    if value is None:
        return None
    parts: list[int] = []
    for chunk in str(value).strip().split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts) or None


def check_document_version(doc: Any, *, source: str = "document") -> None:
    """Raise :class:`UnsupportedDocumentVersion` for a document this package
    cannot read without losing content: pre-v3.3, a series that still carries
    the inline ``preparation`` removed in v3.4, or a state space that still
    uses the pre-v3.4 axis names.

    A missing or unparsable version is accepted (see the module docstring).
    """
    if isinstance(doc, dict) and _has_inline_preparation(doc):
        raise UnsupportedDocumentVersion(
            f"{source} carries Series.preparation, which v3.4 moved to the "
            "document-level Sample (Series.sampleID). Re-ingest the source "
            "(ThermoML/PDF/table) with this version of fairfluids."
        )
    if isinstance(doc, dict) and _has_old_axis_names(doc):
        raise UnsupportedDocumentVersion(
            f"{source} uses StateSpace.inputDimension/outputDimension, which "
            "v3.4 renamed inputParameter/outputProperty. Re-ingest the source "
            "(ThermoML/PDF/table) with this version of fairfluids."
        )
    version = doc.get("version") if isinstance(doc, dict) else getattr(doc, "version", None)
    parsed = parse_version(version)
    if parsed is None:
        return
    if parsed < MINIMUM_SUPPORTED_VERSION:
        floor = ".".join(str(n) for n in MINIMUM_SUPPORTED_VERSION)
        raise UnsupportedDocumentVersion(
            f"{source} declares schema version {version!r}, but this package "
            f"reads v{floor} and later. {MIGRATION_HINT}"
        )


def _has_inline_preparation(doc: dict) -> bool:
    for ds in doc.get("dataset") or []:
        for series in (ds.get("series") if isinstance(ds, dict) else None) or []:
            if isinstance(series, dict) and series.get("preparation") is not None:
                return True
    return False


def _has_old_axis_names(doc: dict) -> bool:
    return any(
        isinstance(space, dict) and ("inputDimension" in space or "outputDimension" in space)
        for space in doc.get("stateSpace") or []
    )
