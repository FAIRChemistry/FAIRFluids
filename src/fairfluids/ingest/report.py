"""What an ingest did, as a value — not only as log lines.

The ThermoML ingest drops what it cannot resolve without guessing (the policy):
a series whose composition has no common frame, a dataset of out-of-scope
process-state composition. Those decisions used to reach only the log, and a
dataset whose every series was dropped stayed in the document as an empty
shell that validated clean. A caller — the CLI, a corpus sweep, the graph
loader — could not tell a complete document from one that lost half its data.

:class:`IngestReport` carries that account, and :func:`finalize` is the last
step every writer runs: it completes the curation record, mints the ``@id``s
and validates, so a document never leaves an ingest unchecked.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

__all__ = ["DatasetDrop", "IngestReport", "SeriesDrop", "finalize"]


@dataclass(frozen=True)
class SeriesDrop:
    """A series not written: its composition could not be resolved."""

    source_dataset: Any  # the source's own dataset number / label
    reason: str


@dataclass(frozen=True)
class DatasetDrop:
    """A whole source dataset not written, and why."""

    source_dataset: Any
    reason: str


@dataclass(frozen=True)
class Note:
    """Something written, but read with a judgement the user should know of."""

    source_dataset: Any
    reason: str


@dataclass
class IngestReport:
    """The account of one ingest: what was written, kept partial, or dropped."""

    source: Optional[str] = None
    composition_complete: int = 0
    composition_partial: Counter = field(default_factory=Counter)  # closure -> n
    composition_scalar: Counter = field(default_factory=Counter)   # basis -> n
    series_dropped: list[SeriesDrop] = field(default_factory=list)
    datasets_dropped: list[DatasetDrop] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    n_datasets: int = 0
    n_series: int = 0
    n_datapoints: int = 0
    validation: Any = None  # fairfluids.validation.Report, once finalized

    def ok(self) -> bool:
        """No validator ERROR (``True`` before validation has run)."""
        return self.validation is None or self.validation.ok()

    @property
    def lost_anything(self) -> bool:
        return bool(self.series_dropped or self.datasets_dropped)

    def drop_reasons(self) -> Counter:
        return Counter(
            [d.reason for d in self.series_dropped]
            + [d.reason for d in self.datasets_dropped]
        )

    def summary(self) -> str:
        parts = [
            f"{self.n_datasets} dataset(s), {self.n_series} series, "
            f"{self.n_datapoints} datapoint(s)"
        ]
        if self.composition_partial:
            parts.append(
                f"{sum(self.composition_partial.values())} composition(s) kept partial "
                f"{dict(self.composition_partial)}"
            )
        if self.series_dropped:
            reasons = Counter(d.reason for d in self.series_dropped)
            parts.append(f"{len(self.series_dropped)} series dropped {dict(reasons)}")
        if self.datasets_dropped:
            reasons = Counter(d.reason for d in self.datasets_dropped)
            parts.append(f"{len(self.datasets_dropped)} dataset(s) dropped {dict(reasons)}")
        if self.notes:
            parts.append(f"notes {dict(Counter(n.reason for n in self.notes))}")
        if self.validation is not None:
            v = self.validation
            parts.append(
                f"validation: {len(v.errors())} error(s), {len(v.warnings())} warning(s)"
            )
        return "; ".join(parts)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def finalize(
    doc: Any,
    report: Optional[IngestReport] = None,
    *,
    source_path: Union[str, Path, None] = None,
    validate: bool = True,
) -> tuple[Any, IngestReport]:
    """The last step of every writer: curation, ``@id``s, counts, validation.

    * ``curation.toolVersion`` and ``curation.sourceHash`` (sha256 of the source
      file) are filled in when the writer left them empty;
    * the ``@id``s are minted (:func:`core.identity.assign_ids`);
    * the report gets the written counts and, with *validate*, the
      validator's report on the finished document.
    """
    import fairfluids
    from fairfluids.core.identity import assign_ids

    report = report or IngestReport()
    if source_path is not None:
        report.source = str(source_path)

    curation = getattr(doc, "curation", None)
    if curation is not None:
        if not getattr(curation, "toolVersion", None):
            curation.toolVersion = fairfluids.__version__
        if not getattr(curation, "sourceHash", None) and source_path is not None:
            path = Path(source_path)
            if path.is_file():
                curation.sourceHash = _sha256(path)

    doc = assign_ids(doc)

    report.n_datasets = len(doc.dataset or [])
    report.n_series = sum(len(ds.series or []) for ds in doc.dataset or [])
    report.n_datapoints = sum(
        len(s.datapoint or []) for ds in doc.dataset or [] for s in ds.series or []
    )
    if validate:
        from fairfluids.validation import validate as run_validation

        report.validation = run_validation(doc)
    return doc, report
