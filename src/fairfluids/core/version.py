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
"""

from __future__ import annotations

from typing import Any, Optional

#: The schema version this package implements.
SCHEMA_VERSION = "3.3"

#: Oldest document version that can be read without migration.
MINIMUM_SUPPORTED_VERSION = (3, 3)

MIGRATION_HINT = (
    "Migrate it with scripts/migrate_3_2_to_3_3.py, or re-ingest the source "
    "(ThermoML/PDF) with this version of fairfluids."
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
    """Raise :class:`UnsupportedDocumentVersion` for a pre-v3.3 document.

    A missing or unparsable version is accepted (see the module docstring).
    """
    version = doc.get("version") if isinstance(doc, dict) else getattr(doc, "version", None)
    parsed = parse_version(version)
    if parsed is None:
        return
    if parsed < MINIMUM_SUPPORTED_VERSION:
        raise UnsupportedDocumentVersion(
            f"{source} declares schema version {version!r}, but this package "
            f"reads v{SCHEMA_VERSION} and later. {MIGRATION_HINT}"
        )
