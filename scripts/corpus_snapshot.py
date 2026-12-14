"""Snapshot what the ThermoML ingest makes of a corpus, and diff two snapshots.

The safety net for refactoring the ingest: take a snapshot before, change the
code, take one after, and compare. Every difference must be explained before
the change is accepted. Corpus files stay out of git (audit decision 7.4), so
snapshots are written outside the repository.

    python scripts/corpus_snapshot.py snap CORPUS_DIR OUT.jsonl [--jobs 8]
    python scripts/corpus_snapshot.py diff BEFORE.jsonl AFTER.jsonl [--show 20]

A snapshot has one line per file:

* ``digest`` — sha256 of the whole ingested document (curation date excluded);
* ``series`` — per Series, its composition as the ingest wrote it: mole
  fractions with their source basis/value, the closure marker, and any
  composition kept as scalar conditions; phase-resolved compositions (VLE x
  and y) under ``phases``, keyed by phase — the key is absent when there are
  none, so snapshots taken before phases existed still compare;
* ``dropped`` / ``datasets_dropped`` — the IngestReport's drops with reasons;
* ``notes`` — what was written with a judgement (e.g. phase tags merged);
* ``error`` — when the file did not ingest at all.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from rich.console import Console

#: Rich directly, not ``fairfluids.console``: snapshots are also taken
#: of older versions of the package, which have no such module.
_CONSOLE = {"markup": False, "emoji": False, "highlight": False, "soft_wrap": True}
stdout = Console(**_CONSOLE)
stderr = Console(stderr=True, **_CONSOLE)

_COMPOSITION_SCALARS = {
    "mole_fraction", "mass_fraction", "volume_fraction", "molality",
    "molar_concentration", "mass_concentration", "molarity",
}


def _series_summary(doc: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for ds in doc.get("dataset", []):
        for series in ds.get("series", []):
            comp, phases, scalars = None, {}, []
            for cond in series.get("condition", []):
                c = cond.get("composition")
                if c is not None:
                    summary = {
                        "closure": c.get("closure"),
                        "entries": sorted(
                            (
                                e["compoundID"],
                                round(e["value"], 12),
                                e.get("sourceBasis"),
                                e.get("sourceValue"),
                            )
                            for e in c.get("entry", [])
                        ),
                    }
                    if c.get("phase") is None:
                        comp = summary
                    else:
                        phases[c["phase"]] = summary
                elif cond.get("quantity") in _COMPOSITION_SCALARS and cond.get("appliesTo"):
                    scalars.append((cond["quantity"], cond["appliesTo"], cond.get("value")))
            out[series["seriesID"]] = {
                "composition": comp,
                "scalars": sorted(scalars),
                "n_points": len(series.get("datapoint", [])),
            }
            if phases:
                out[series["seriesID"]]["phases"] = phases
    return out


def _one(path: str) -> dict[str, Any]:
    logging.disable(logging.CRITICAL)
    from fairfluids.ingest.thermoml import ingest_thermoml

    try:
        doc, report = ingest_thermoml(path, validate=False)
    except Exception as exc:  # noqa: BLE001 — the snapshot records it
        return {"path": path, "error": f"{type(exc).__name__}: {exc}"[:300]}
    data = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.get("curation", {}).pop("date", None)
    digest = hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "path": path,
        "digest": digest,
        "series": _series_summary(data),
        "dropped": sorted(Counter(d.reason for d in report.series_dropped).items()),
        "datasets_dropped": sorted(
            Counter(d.reason for d in report.datasets_dropped).items()
        ),
        "notes": sorted(Counter(n.reason for n in getattr(report, "notes", [])).items()),
    }


def snap(corpus: Path, out: Path, jobs: int) -> None:
    files = sorted(str(p) for p in corpus.rglob("*.xml"))
    with ProcessPoolExecutor(max_workers=jobs) as pool, open(out, "w") as fh:
        for i, row in enumerate(pool.map(_one, files, chunksize=16), 1):
            fh.write(json.dumps(row, sort_keys=True) + "\n")
            if i % 1000 == 0:
                stderr.print(f"{i}/{len(files)}")
    stderr.print(f"wrote {out} ({len(files)} files)", style="green")


def _load(path: Path) -> dict[str, dict]:
    return {r["path"]: r for r in map(json.loads, path.read_text().splitlines()) if r}


def diff(before: Path, after: Path, show: int) -> int:
    a, b = _load(before), _load(after)
    changed = [p for p in sorted(set(a) | set(b)) if a.get(p, {}).get("digest") != b.get(p, {}).get("digest")]
    stdout.print(f"{len(a)} files before, {len(b)} after; {len(changed)} with a different document")

    kinds: Counter = Counter()
    examples: dict[str, list[str]] = {}
    for path in changed:
        ra, rb = a.get(path, {}), b.get(path, {})
        if "error" in ra or "error" in rb:
            kind = f"error: {ra.get('error', 'ok')[:60]} -> {rb.get('error', 'ok')[:60]}"
            kinds[kind] += 1
            examples.setdefault(kind, []).append(path)
            continue
        if ra["dropped"] != rb["dropped"] or ra["datasets_dropped"] != rb["datasets_dropped"]:
            kind = f"drops: {ra['dropped']}{ra['datasets_dropped']} -> {rb['dropped']}{rb['datasets_dropped']}"
            kinds[kind[:160]] += 1
            examples.setdefault(kind[:160], []).append(path)
        sa, sb = ra["series"], rb["series"]
        for sid in sorted(set(sa) | set(sb)):
            if sa.get(sid) != sb.get(sid):
                kind = "series composition changed" if sid in sa and sid in sb else (
                    "series added" if sid in sb else "series removed")
                kinds[kind] += 1
                examples.setdefault(kind, []).append(f"{path} :: {sid}")
        if sa == sb and ra["dropped"] == rb["dropped"] and ra["datasets_dropped"] == rb["datasets_dropped"]:
            kinds["other document change (not composition)"] += 1
            examples.setdefault("other document change (not composition)", []).append(path)
    for kind, n in kinds.most_common():
        stdout.print(f"{n:6d}  {kind}")
        for ex in examples[kind][:show]:
            stdout.print(f"          {ex}", style="dim")
    notes_a: Counter = Counter()
    notes_b: Counter = Counter()
    for r in a.values():
        notes_a.update(dict(r.get("notes", [])))
    for r in b.values():
        notes_b.update(dict(r.get("notes", [])))
    if notes_a or notes_b:
        stdout.print(f"notes: {dict(notes_a)} -> {dict(notes_b)}")
    return 1 if changed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snap")
    s.add_argument("corpus", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--jobs", type=int, default=8)
    d = sub.add_parser("diff")
    d.add_argument("before", type=Path)
    d.add_argument("after", type=Path)
    d.add_argument("--show", type=int, default=3)
    args = parser.parse_args(argv)
    if args.cmd == "snap":
        snap(args.corpus, args.out, args.jobs)
        return 0
    return diff(args.before, args.after, args.show)


if __name__ == "__main__":
    raise SystemExit(main())
