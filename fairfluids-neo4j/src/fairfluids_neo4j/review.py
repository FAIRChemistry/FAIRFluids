"""Review-status gate for the graph store.

Nothing ``unreviewed`` enters the store by default. The document-side
curation model (Project 04) writes that status on every programmatic and
LLM-extracted record; only AUTO_VALIDATED and above are loadable unless
the caller opts in.
"""

from __future__ import annotations

from typing import Any

REVIEW_RANK = {
    "unreviewed": 0,
    "auto_validated": 1,
    "human_reviewed": 2,
    "published": 3,
}

MINIMUM_LOADABLE = "auto_validated"


class ReviewGateError(ValueError):
    """Raised when a document is below the default review threshold."""


def review_status_of(document: Any) -> str:
    """Read ``Curation.reviewStatus``, defaulting to unreviewed."""

    curation = getattr(document, "curation", None)
    if curation is None and isinstance(document, dict):
        curation = document.get("curation")
    if curation is None:
        return "unreviewed"
    status = getattr(curation, "reviewStatus", None)
    if status is None and isinstance(curation, dict):
        status = curation.get("reviewStatus")
    if status is None:
        return "unreviewed"
    return str(getattr(status, "value", status)).strip().lower()


def is_loadable(status: str, *, include_unreviewed: bool = False) -> bool:
    if include_unreviewed:
        return True
    return REVIEW_RANK.get(status, 0) >= REVIEW_RANK[MINIMUM_LOADABLE]


def assert_loadable(document: Any, *, include_unreviewed: bool = False) -> str:
    status = review_status_of(document)
    if not is_loadable(status, include_unreviewed=include_unreviewed):
        doc_id = getattr(document, "documentID", None) or (
            document.get("documentID") if isinstance(document, dict) else None
        )
        raise ReviewGateError(
            f"document {doc_id!r} has reviewStatus {status!r}; "
            "the graph store only loads auto_validated and above. "
            "Pass include_unreviewed=True (or --include-unreviewed) to override."
        )
    return status


__all__ = [
    "MINIMUM_LOADABLE",
    "REVIEW_RANK",
    "ReviewGateError",
    "assert_loadable",
    "is_loadable",
    "review_status_of",
]
