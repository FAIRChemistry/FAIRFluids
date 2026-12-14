"""ThermoML → FAIRFluids → ThermoML round trip over a corpus (Project 14).

    # one JSONL line per file; resumable — files already in the journal are skipped
    python scripts/thermoml_roundtrip.py run CORPUS_DIR_OR_LIST -o out.jsonl --jobs 8 \
        --xsd /path/to/ThermoML.xsd
    # the loss budget as Markdown
    python scripts/thermoml_roundtrip.py report out.jsonl > budget.md
    python scripts/thermoml_roundtrip.py report out.jsonl --only sample.txt  # a subset

CORPUS may be a directory (every ``*.xml`` below it) or a text file listing
paths, one per line (``fairfluids-neo4j/batch-runs/sample-1000-seed42.txt``).
Write outputs outside the repository: corpus files and results stay out of git.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fairfluids.console import data, err, wrote  # noqa: E402
from fairfluids.export.thermoml_diff import STRUCTURE_XPATHS, is_structural  # noqa: E402
from fairfluids.export.thermoml_roundtrip import LOSS_CLASSES, roundtrip_file  # noqa: E402

_XSD = None


def _init(xsd: str | None) -> None:
    global _XSD
    _XSD = xsd
    logging.disable(logging.CRITICAL)


def _one(path: str) -> dict:
    try:
        return roundtrip_file(path, xsd=_XSD)
    except Exception as exc:  # noqa: BLE001 — a crash is a finding, not a stop
        return {"path": path, "error": f"crash: {type(exc).__name__}: {exc}"[:400]}


def _files(corpus: Path) -> list[str]:
    if corpus.is_dir():
        return sorted(str(p) for p in corpus.rglob("*.xml"))
    return [ln.strip() for ln in corpus.read_text().splitlines() if ln.strip()]


def run(args: argparse.Namespace) -> int:
    files = _files(args.corpus)
    done: set[str] = set()
    if args.out.exists():
        with open(args.out) as fh:
            for ln in fh:
                try:
                    done.add(json.loads(ln)["path"])
                except (json.JSONDecodeError, KeyError):
                    continue  # a line cut by an interrupted run
    todo = [f for f in files if f not in done]
    err.print(f"{len(files)} files, {len(done)} in journal, {len(todo)} to do")
    xsd = str(args.xsd) if args.xsd else os.environ.get("FAIRFLUIDS_THERMOML_XSD")
    with ProcessPoolExecutor(max_workers=args.jobs, initializer=_init, initargs=(xsd,)) as pool, \
            open(args.out, "a") as fh:
        for i, rec in enumerate(pool.map(_one, todo, chunksize=4), 1):
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
            fh.flush()
            if i % 250 == 0:
                err.print(f"{i}/{len(todo)}")
    wrote(args.out, console=err)
    return 0


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

LEVELS = ("core", "context", "bib")
CLASSES = tuple(LOSS_CLASSES)


def _table(header: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f} %" if d else "–"


def report(args: argparse.Namespace) -> int:
    recs = [json.loads(ln) for ln in open(args.journal) if ln.strip()]
    if args.only:
        keep = set(_files(args.only))
        recs = [r for r in recs if r["path"] in keep]
    errors = [r for r in recs if "error" in r]
    ok = [r for r in recs if "error" not in r]
    valid = [r for r in ok if r.get("valid") is True]
    invalid = [r for r in ok if r.get("valid") is False]

    by_level: dict[str, Counter] = defaultdict(Counter)  # level -> status/class -> n
    by_pclass: dict[str, Counter] = defaultdict(Counter)
    by_kind: dict[tuple, Counter] = defaultdict(Counter)
    xpath_lost: Counter = Counter()
    reasons: dict[str, Counter] = defaultdict(Counter)
    extras: Counter = Counter()
    for r in ok:
        for level, kind, xpath, status, c, reason, pclass, n in r["counts"]:
            if status == "extra":
                extras[(level, kind, xpath)] += n
                continue
            key = c if status == "lost" else "kept"
            by_level[level][key] += n
            by_kind[(level, kind)][key] += n
            if level == "core":
                by_pclass[pclass][key] += n
            if status == "lost":
                xpath_lost[(xpath, c)] += n
                reasons[c][reason] += n
    examples: dict[str, list] = {}
    for r in ok:
        for c, exs in r.get("examples", {}).items():
            if c not in examples and exs:
                examples[c] = [r["path"]] + exs[0]
    cov_lost: Counter = Counter()
    structure: Counter = Counter()
    for r in ok:
        for x, (n0, n1) in r.get("coverage", {}).items():
            if is_structural(x):
                structure[x] += n0  # numbering: not a fact, written afresh
            elif n0 > n1:
                cov_lost[x] += n0 - n1
    not_repr: Counter = Counter()
    skipped: Counter = Counter()
    placeholders: Counter = Counter()
    ingest_ds: Counter = Counter()
    ingest_series: Counter = Counter()
    for r in ok:
        not_repr.update(r["export"].get("not_representable", {}))
        skipped.update(r["export"].get("skipped", {}))
        placeholders.update(r["export"].get("placeholders", {}))
        ingest_ds.update(r["ingest"].get("datasets_dropped", {}))
        ingest_series.update(r["ingest"].get("series_dropped", {}))

    p = partial(data, json=False)  # Markdown, usually redirected to a file
    p(f"Journal: `{args.journal}` — {len(recs)} files, {len(ok)} round-tripped, "
      f"{len(errors)} failed before comparison.\n")
    p(f"XSD validation of T1: {len(valid)} valid, {len(invalid)} invalid"
      f" ({_pct(len(valid), len(valid) + len(invalid))} valid).\n")

    p("#### Loss budget by level × class (facts of T0)\n")
    rows = []
    tot = Counter()
    for level in LEVELS:
        c = by_level[level]
        n = sum(c.values())
        tot.update(c)
        rows.append([level, n, f"{c['kept']} ({_pct(c['kept'], n)})"]
                    + [f"{c[k]} ({_pct(c[k], n)})" for k in CLASSES])
    n = sum(tot.values())
    rows.append(["**all**", n, f"{tot['kept']} ({_pct(tot['kept'], n)})"]
                + [f"{tot[k]} ({_pct(tot[k], n)})" for k in CLASSES])
    p(_table(["level", "facts", "kept"] + [f"{k}: {v}" for k, v in LOSS_CLASSES.items()], rows))

    p("\n#### Core facts by property class (ThermoML PropertyGroup) × class\n")
    rows = []
    for pc, c in sorted(by_pclass.items(), key=lambda kv: -sum(kv[1].values())):
        n = sum(c.values())
        rows.append([pc, n, _pct(c["kept"], n)] + [c[k] for k in CLASSES])
    p(_table(["property class", "core facts", "kept"] + list(CLASSES), rows))

    p("\n#### By fact kind\n")
    rows = []
    for (level, kind), c in sorted(by_kind.items()):
        n = sum(c.values())
        rows.append([level, kind, n, _pct(c["kept"], n)] + [c[k] for k in CLASSES])
    p(_table(["level", "kind", "facts", "kept"] + list(CLASSES), rows))

    p("\n#### Structure, not counted as facts\n")
    p("Numbers that only tie parts of a file together; an export numbers them afresh "
      f"({', '.join(f'`{x}`' for x in STRUCTURE_XPATHS)}):\n")
    p(_table(["XPath", "elements in T0"], [[f"`{x}`", n] for x, n in structure.most_common()]))

    p("\n#### Top 20 lost XPaths (facts)\n")
    p(_table(["XPath", "class", "lost"],
             [[f"`{x}`", c, n] for (x, c), n in xpath_lost.most_common(20)]))

    p("\n#### Top 20 XPaths by element coverage (count in T0 − count in T1)\n")
    p(_table(["XPath", "elements lost"], [[f"`{x}`", n] for x, n in cov_lost.most_common(20)]))

    p("\n#### Reasons per class\n")
    for c in CLASSES:
        top = ", ".join(f"{r} {n}" for r, n in reasons[c].most_common(12))
        p(f"- **{c}** ({LOSS_CLASSES[c]}): {top or '–'}")

    p("\n#### One example per class\n")
    for c in CLASSES:
        if c in examples:
            path, kind, xpath, key, t0, t1, reason = examples[c]
            p(f"- **{c}** `{Path(path).name}` — `{xpath}` ({kind}, {reason}): "
              f"{key!s} T0={t0!r} T1={t1!r}")

    p("\n#### Additions in T1 (not losses)\n")
    p(_table(["level", "kind", "XPath", "n"],
             [[lv, k, f"`{x}`", n] for (lv, k, x), n in extras.most_common(10)]))

    p("\n#### Ingest drops (IngestReport)\n")
    p(f"- datasets: {dict(ingest_ds.most_common())}")
    p(f"- series: {dict(ingest_series.most_common())}")

    p("\n#### Exporter: skipped, placeholders, not representable in ThermoML\n")
    p(f"- skipped: {dict(skipped.most_common(15))}")
    p(f"- placeholders: {dict(placeholders.most_common())}")
    p(f"- not representable (document paths): {dict(not_repr.most_common(15))}")

    if invalid:
        p("\n#### XSD failures\n")
        for r in invalid[:100]:
            p(f"- `{r['path']}`: {r['xsd_errors'][0] if r.get('xsd_errors') else '?'}")
    if errors:
        p("\n#### Files that failed before comparison\n")
        by_err = Counter(r["error"].split(":", 2)[0] + ":" + r["error"].split(":", 2)[1] for r in errors)
        p(f"{dict(by_err.most_common())}\n")
        for r in errors[:30]:
            p(f"- `{r['path']}`: {r['error'][:200]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("corpus", type=Path, help="directory, or a text file listing paths")
    r.add_argument("-o", "--out", type=Path, required=True, help="JSONL journal (appended)")
    r.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    r.add_argument("--xsd", type=Path, default=None)
    r.set_defaults(func=run)
    s = sub.add_parser("report")
    s.add_argument("journal", type=Path)
    s.add_argument("--only", type=Path, default=None,
                   help="restrict to the files listed (or found) here, e.g. the 1000-file sample")
    s.set_defaults(func=report)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
