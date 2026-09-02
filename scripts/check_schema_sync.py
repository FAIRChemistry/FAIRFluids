"""Check that the generated schema still matches the Markdown spec.

``src/fairfluids/core/lib.py`` is generated from ``specifications/model3.2.md``
by md-models. This script regenerates it into a temporary file and compares.

md-models emits the JSON-LD ``@context`` dictionaries in **non-deterministic
order** (Rust hash-map iteration), so a byte-exact comparison produces spurious
failures on every run. Since ``@context`` is a mapping, entry order carries no
meaning; both sides are normalised by sorting the entries of each context block
before diffing. Any other difference is a real drift and fails the check.

Usage::

    python scripts/check_schema_sync.py            # check only, exit 1 on drift
    python scripts/check_schema_sync.py --write    # regenerate in place
"""

from __future__ import annotations

import argparse
import difflib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "specifications" / "model3.2.md"
TARGET = ROOT / "src" / "fairfluids" / "core" / "lib.py"

#: A plain ``"key": "value",`` entry of a JSON-LD ``@context`` dictionary.
CONTEXT_ENTRY = re.compile(r'^\s*"[A-Za-z_][\w]*": "[^"]*",$')
CONTEXT_START = 'serialization_alias="@context"'


def normalize(text: str) -> str:
    """Sort the entries of every ``@context`` block so ordering can't cause drift."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    in_context = False
    while i < len(lines):
        line = lines[i]
        if CONTEXT_START in line:
            in_context = True
        elif in_context and line.strip() in (")", "}"):
            in_context = False

        if in_context and CONTEXT_ENTRY.match(line):
            run = []
            while i < len(lines) and CONTEXT_ENTRY.match(lines[i]):
                run.append(lines[i])
                i += 1
            out.extend(sorted(run))
            continue

        out.append(line)
        i += 1
    return "\n".join(out) + "\n"


def regenerate(destination: Path) -> None:
    if shutil.which("md-models") is None:
        sys.exit(
            "error: md-models not found on PATH.\n"
            "Install it from https://fairchemistry.github.io/md-models/"
        )
    subprocess.run(
        ["md-models", "convert", "-i", str(SPEC), "-t", "python-pydantic", "-o", str(destination)],
        check=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="regenerate the schema in place instead of checking"
    )
    args = parser.parse_args(argv)

    if args.write:
        regenerate(TARGET)
        print(f"regenerated {TARGET.relative_to(ROOT)}")
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp) / "lib.py"
        regenerate(fresh)
        expected = normalize(fresh.read_text(encoding="utf-8"))
        actual = normalize(TARGET.read_text(encoding="utf-8"))

    if expected == actual:
        print(f"ok: {TARGET.relative_to(ROOT)} matches {SPEC.relative_to(ROOT)}")
        return 0

    diff = difflib.unified_diff(
        actual.splitlines(keepends=True),
        expected.splitlines(keepends=True),
        fromfile="committed lib.py",
        tofile="regenerated from spec",
        n=2,
    )
    sys.stdout.writelines(diff)
    print(
        f"\nerror: {TARGET.relative_to(ROOT)} is out of sync with {SPEC.relative_to(ROOT)}.\n"
        "Run: python scripts/check_schema_sync.py --write",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
