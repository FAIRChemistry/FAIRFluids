"""Schema version of the documents this package reads and writes.

**FAIRFluids 1.0** is the first released version of this schema. It is not
compatible with FAIRFluids 0.x (the schema of the JCED 2026 paper, tag
``jced-2026``; last 0.x state ``v0.1.0``): a 0.x document stated its version as an object
(``versionMajor``/``versionMinor``) and has none of the state-space structure
every reader here relies on. Such documents are refused; they are re-ingested
from their source.

Between 0.x and 1.0 the schema went through internal drafts numbered 3.0 to
3.4, which were never released (the changelog in ``specifications/model.md``
keeps their history). Documents written by those drafts still exist locally
— MCP workspaces, the Neo4j graph, stored corpora — so the two drafts whose
documents a 1.0 reader takes without losing anything are read as 1.0:

* 3.4 is 1.0 under its draft number.
* 3.3 differs only where the check below catches it: a series that still
  carries the inline ``preparation`` (since 3.4 the document-level ``Sample``,
  referenced by ``Series.sampleID``), or a state space that still uses
  ``inputDimension``/``outputDimension`` (since 3.4 ``inputParameter`` /
  ``outputProperty``). Read as they are, the preparation or the axes would
  vanish without a word, so such documents are refused.

Drafts before 3.3 are refused: their composition coordinates are not declared
axes bound by ``dimensionID``, so the ID join every consumer performs would
drop the most important coordinate instead of failing.

Documents with no ``version`` at all are accepted: the schema deliberately
keeps document metadata optional so incrementally built documents (authoring
UI, PDF extraction) stay serializable mid-construction. A version above 1.x is
accepted too; this package cannot know what a later one changed.

Which *package* wrote a document is recorded apart from this, in
``curation.tool`` and ``curation.toolVersion`` (``fairfluids.__version__``).
"""

from __future__ import annotations

from typing import Any, Optional

#: The schema version this package implements.
SCHEMA_VERSION = "1.0"

#: Unreleased draft versions read as 1.0 (see the module docstring).
DRAFT_VERSIONS: frozenset[tuple[int, int]] = frozenset({(3, 3), (3, 4)})

MIGRATION_HINT = (
    "Re-ingest the source (ThermoML/PDF/table) with this version of fairfluids; "
    "there is no migration."
)


class UnsupportedDocumentVersion(ValueError):
    """A document declares a schema version this package cannot read."""


def parse_version(value: Any) -> Optional[tuple[int, ...]]:
    """``"3.2.1"`` → ``(3, 2, 1)``; ``None`` when unparsable."""
    if value is None or isinstance(value, (dict, list)):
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
    cannot read without losing content: a FAIRFluids 0.x document, a draft
    before 3.3, a series that still carries the inline ``preparation``, or a
    state space that still uses the old axis names.

    A missing or unparsable version is accepted (see the module docstring).
    """
    version = doc.get("version") if isinstance(doc, dict) else getattr(doc, "version", None)
    if isinstance(version, dict) or (isinstance(doc, dict) and _is_0x(doc)):
        raise UnsupportedDocumentVersion(
            f"{source} is a FAIRFluids 0.x document, which FAIRFluids 1.0 cannot "
            f"read. {MIGRATION_HINT}"
        )
    if isinstance(doc, dict) and _has_inline_preparation(doc):
        raise UnsupportedDocumentVersion(
            f"{source} carries Series.preparation, which FAIRFluids 1.0 keeps in "
            "the document-level Sample (Series.sampleID). Re-ingest the source "
            "(ThermoML/PDF/table) with this version of fairfluids."
        )
    if isinstance(doc, dict) and _has_old_axis_names(doc):
        raise UnsupportedDocumentVersion(
            f"{source} uses StateSpace.inputDimension/outputDimension, which "
            "FAIRFluids 1.0 names inputParameter/outputProperty. Re-ingest the "
            "source (ThermoML/PDF/table) with this version of fairfluids."
        )
    parsed = parse_version(version)
    if parsed is None:
        return
    if parsed[0] == 3 and parsed[:2] not in DRAFT_VERSIONS:
        raise UnsupportedDocumentVersion(
            f"{source} declares the unreleased draft schema version {version!r}; "
            f"this package reads FAIRFluids 1.0 and the drafts 3.3 and 3.4. "
            f"{MIGRATION_HINT}"
        )
    if parsed[0] == 0:
        raise UnsupportedDocumentVersion(
            f"{source} declares schema version {version!r}, a FAIRFluids 0.x "
            f"document, which FAIRFluids 1.0 cannot read. {MIGRATION_HINT}"
        )


def _is_0x(doc: dict) -> bool:
    """A 0.x document keeps its measurements under a root ``fluid`` list,
    which 1.0 does not have; its version, if any, was an object."""
    return "fluid" in doc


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
