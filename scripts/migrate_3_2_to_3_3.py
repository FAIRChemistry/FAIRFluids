#!/usr/bin/env python3
"""Migrate hand-built FAIRFluids documents from schema 3.2 to 3.3.

Documents that came out of an ingest are **re-ingested**, not migrated (the
source XML/PDF is the authority, and the v3.3 writers produce more than a
mechanical rewrite can: measurement-parameter axes, typed uncertainties).
What is left are the hand-built ones, and for those the three breaking changes
of v3.3 are mechanical:

1. **Composition coordinates become declared input dimensions** (D1). One axis
   per (composition type, compound), appended to the dataset's state space with
   contiguous ``axisIndex``, and every fixed entry bound to it via
   ``dimensionID``. This is the change that makes the input vector a pure ID
   join; without it a consumer has to guess from the quantity.
2. **``Derivation`` is hoisted to the document** (D8). An inline
   ``DataPoint.derivation`` becomes one document-level entry — identical ones
   collapse into a single node, which is the point of defining it once — and
   the point keeps a ``derivationID`` reference.
3. **``datapointID`` becomes document-unique** (D2), with the writer scheme
   ``{seriesID}_p{row}``. References to the old IDs (``sourceDatapoint``,
   ``observedPhaseOf``) are rewritten with it.

What this script deliberately does **not** do: invent an uncertainty budget, a
molar basis, a water basis or a saturation constraint. Those say something
about the measurement that is not in a 3.2 document, so they stay absent —
absence is honest, a default would not be.

Nothing is written unless you ask: the default is a dry run that reports what
would change. ``--in-place`` rewrites the inputs, ``-o DIR`` writes copies.

    python scripts/migrate_3_2_to_3_3.py docs/*.json           # dry run
    python scripts/migrate_3_2_to_3_3.py doc.json -o migrated/
    python scripts/migrate_3_2_to_3_3.py doc.json --in-place
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

TARGET_VERSION = "3.3"
_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_-]*$")
_DIMENSIONLESS = {"ucumCode": "1", "name": "dimensionless"}
_JSONLD = ("@id", "@type", "@context")


@dataclass
class Migration:
    """One document's migration: the result plus what was done to it."""

    document: dict
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: Optional[str] = None

    @property
    def changed(self) -> bool:
        return bool(self.changes)


# ---------------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------------


def slug(text: Any, *, fallback: str = "x") -> str:
    """Nearest Identifier-pattern string: ``^[a-z][a-z0-9_-]*$``."""
    out = re.sub(r"[^a-z0-9_-]", "_", str(text).lower())
    if not out or not out[0].isalpha():
        out = f"{fallback}{out}" if out else fallback
    return out


def _unique(base: str, taken: set[str]) -> str:
    candidate = base
    n = 2
    while candidate in taken:
        candidate = f"{base}_{n}"
        n += 1
    taken.add(candidate)
    return candidate


# ---------------------------------------------------------------------------
# The three steps
# ---------------------------------------------------------------------------


def declare_composition_axes(doc: dict, report: Migration) -> None:
    """D1: one input Dimension per fixed composition coordinate, entries bound."""
    spaces = {
        space.get("stateSpaceID"): space for space in doc.get("stateSpace", []) or []
    }
    for dataset in doc.get("dataset", []) or []:
        space = spaces.get(dataset.get("stateSpaceID"))
        if space is None:
            report.warnings.append(
                f"dataset {dataset.get('datasetID')!r} references unknown state "
                f"space {dataset.get('stateSpaceID')!r}; composition axes skipped"
            )
            continue
        inputs = space.setdefault("inputDimension", [])
        by_id = {dim.get("dimensionID"): dim for dim in inputs}
        axis = 1 + max(
            (
                dim.get("axisIndex", -1)
                for dim in inputs + (space.get("outputDimension") or [])
                if isinstance(dim.get("axisIndex"), int)
            ),
            default=-1,
        )
        for series in dataset.get("series", []) or []:
            for condition in series.get("condition", []) or []:
                composition = condition.get("composition")
                if not isinstance(composition, dict):
                    continue
                ctype = composition.get("type") or "mole_fraction"
                for entry in composition.get("entry", []) or []:
                    compound = entry.get("compoundID")
                    if compound is None or entry.get("dimensionID") is not None:
                        continue
                    existing = next(
                        (
                            dim
                            for dim in inputs
                            if dim.get("quantity") == ctype
                            and dim.get("appliesTo") == compound
                        ),
                        None,
                    )
                    if existing is None:
                        dim_id = _unique(f"x_{slug(compound)}", set(by_id))
                        existing = {
                            "dimensionID": dim_id,
                            "axisIndex": axis,
                            "quantity": ctype,
                            # The three CompositionType values (mole, mass and
                            # volume fraction) are all dimensionless.
                            "unit": dict(_DIMENSIONLESS),
                            "appliesTo": compound,
                        }
                        axis += 1
                        inputs.append(existing)
                        by_id[dim_id] = existing
                        report.changes.append(
                            f"declared input axis {dim_id!r} "
                            f"({ctype} of {compound}) in state space "
                            f"{space.get('stateSpaceID')!r}"
                        )
                    entry["dimensionID"] = existing["dimensionID"]
                    report.changes.append(
                        f"bound composition entry {compound!r} of series "
                        f"{series.get('seriesID')!r} to "
                        f"{existing['dimensionID']!r}"
                    )


def hoist_derivations(doc: dict, report: Migration) -> None:
    """D8: inline ``DataPoint.derivation`` → ``FAIRFluidsDocument.derivation[]``."""
    hoisted: list[dict] = list(doc.get("derivation", []) or [])
    taken = {item.get("derivationID") for item in hoisted if item.get("derivationID")}
    by_content: dict[str, str] = {}
    for item in hoisted:
        by_content[_canonical(item)] = item.get("derivationID")

    for dataset in doc.get("dataset", []) or []:
        for series in dataset.get("series", []) or []:
            for point in series.get("datapoint", []) or []:
                inline = point.pop("derivation", None)
                if not isinstance(inline, dict):
                    continue
                key = _canonical(inline)
                existing = by_content.get(key)
                if existing is None:
                    stated = inline.get("derivationID")
                    derivation_id = (
                        stated
                        if stated and _IDENTIFIER.match(stated) and stated not in taken
                        else _unique(f"der_{len(hoisted) + 1}", set(taken))
                    )
                    taken.add(derivation_id)
                    inline["derivationID"] = derivation_id
                    hoisted.append(inline)
                    by_content[key] = derivation_id
                    report.changes.append(
                        f"hoisted the derivation of datapoint "
                        f"{point.get('datapointID')!r} to the document as "
                        f"{derivation_id!r}"
                    )
                    existing = derivation_id
                else:
                    report.changes.append(
                        f"datapoint {point.get('datapointID')!r} reuses the "
                        f"identical derivation {existing!r}"
                    )
                point["derivationID"] = existing
    if hoisted:
        doc["derivation"] = hoisted


def reid_datapoints(doc: dict, report: Migration) -> None:
    """D2: document-unique ``{seriesID}_p{row}`` IDs, references rewritten."""
    taken: set[str] = set()
    # (seriesID, oldID) -> newID, plus a global view to resolve a reference that
    # names a point of another series.
    per_series: dict[tuple[Any, str], str] = {}
    global_map: dict[str, set[str]] = {}

    for dataset in doc.get("dataset", []) or []:
        for series in dataset.get("series", []) or []:
            series_id = series.get("seriesID")
            base = slug(series_id, fallback="s")
            for row, point in enumerate(series.get("datapoint", []) or [], 1):
                old = point.get("datapointID")
                new = _unique(f"{base}_p{row}", taken)
                point["datapointID"] = new
                if old is not None and old != new:
                    per_series[(series_id, str(old))] = new
                    global_map.setdefault(str(old), set()).add(new)
    if not per_series:
        return
    report.changes.append(
        f"re-identified {len(per_series)} datapoint(s) as "
        f"'{{seriesID}}_p{{row}}' (document-unique, D2)"
    )

    def resolve(old: Any, series_id: Any, where: str) -> Any:
        key = (series_id, str(old))
        if key in per_series:
            return per_series[key]
        candidates = global_map.get(str(old), set())
        if len(candidates) == 1:
            return next(iter(candidates))
        if candidates:
            report.warnings.append(
                f"{where} references datapoint {old!r}, which several series "
                f"used; left unchanged — resolve it by hand"
            )
        return old

    for derivation in doc.get("derivation", []) or []:
        sources = derivation.get("sourceDatapoint")
        if isinstance(sources, list):
            derivation["sourceDatapoint"] = [
                resolve(item, None, f"derivation {derivation.get('derivationID')!r}")
                for item in sources
            ]
    for dataset in doc.get("dataset", []) or []:
        for series in dataset.get("series", []) or []:
            series_id = series.get("seriesID")
            for point in series.get("datapoint", []) or []:
                target = point.get("observedPhaseOf")
                if target is not None:
                    point["observedPhaseOf"] = resolve(
                        target,
                        series_id,
                        f"datapoint {point.get('datapointID')!r} (observedPhaseOf)",
                    )


def _canonical(node: dict) -> str:
    """Content key for a derivation, ignoring its ID and the JSON-LD envelope."""
    stripped = {
        key: value
        for key, value in node.items()
        if key not in _JSONLD and key != "derivationID"
    }
    return json.dumps(stripped, sort_keys=True, default=str)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def migrate_document(document: dict) -> Migration:
    """Return the 3.3 form of *document* (a copy) and what was changed."""
    doc = json.loads(json.dumps(document))  # never mutate the caller's dict
    report = Migration(document=doc)
    version = str(doc.get("version") or "").strip()
    if version and _as_tuple(version) >= (3, 3):
        report.skipped = f"already version {version}"
        return report
    if version and _as_tuple(version) < (3, 2):
        report.warnings.append(
            f"version {version} predates 3.2; migrating anyway, but check the "
            "result by hand"
        )

    declare_composition_axes(doc, report)
    hoist_derivations(doc, report)
    reid_datapoints(doc, report)
    doc["version"] = TARGET_VERSION
    report.changes.append(f"version {version or '(unset)'} -> {TARGET_VERSION}")
    return report


def _as_tuple(version: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in version.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def validate_result(document: dict) -> tuple[int, int, list[str]]:
    """``(errors, warnings, first messages)`` from the semantic validator."""
    from fairfluids.validation import Severity, validate

    report = validate(document)
    errors = [issue for issue in report.issues if issue.severity is Severity.ERROR]
    warnings = [issue for issue in report.issues if issue.severity is Severity.WARNING]
    messages = [f"{issue.code} {issue.path}: {issue.message}" for issue in errors[:5]]
    return len(errors), len(warnings), messages


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+", type=Path, help="FAIRFluids JSON files")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--in-place", action="store_true", help="rewrite the inputs")
    target.add_argument("-o", "--out-dir", type=Path, help="write copies here")
    parser.add_argument(
        "--no-validate",
        action="store_true",
        help="skip the validator self-check on the result",
    )
    parser.add_argument("--quiet", action="store_true", help="only print the summary")
    args = parser.parse_args(argv)

    dry_run = not (args.in_place or args.out_dir)
    if args.out_dir:
        args.out_dir.mkdir(parents=True, exist_ok=True)

    migrated = skipped = failed = 0
    for path in args.paths:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"{path}: cannot read ({exc})", file=sys.stderr)
            failed += 1
            continue

        report = migrate_document(document)
        if report.skipped:
            skipped += 1
            if not args.quiet:
                print(f"{path}: skipped — {report.skipped}")
            continue

        migrated += 1
        if not args.quiet:
            print(f"{path}: {len(report.changes)} change(s)")
            for change in report.changes:
                print(f"  - {change}")
        for warning in report.warnings:
            print(f"  ! {path}: {warning}", file=sys.stderr)

        if not args.no_validate:
            errors, warnings, messages = validate_result(report.document)
            status = "ok" if not errors else f"{errors} ERROR(s)"
            if not args.quiet or errors:
                print(f"  validator: {status}, {warnings} warning(s)")
            for message in messages:
                print(f"    {message}", file=sys.stderr)
            if errors:
                failed += 1

        if dry_run:
            continue
        out = path if args.in_place else args.out_dir / path.name
        out.write_text(
            json.dumps(report.document, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        if not args.quiet:
            print(f"  wrote {out}")

    print(
        f"\n{migrated} migrated, {skipped} already 3.3, {failed} with findings"
        + (" (dry run — nothing written)" if dry_run and migrated else "")
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
