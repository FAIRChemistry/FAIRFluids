"""Check that the generated schema still matches the Markdown spec.

``src/fairfluids/core/lib.py`` is generated from ``specifications/model3.3.md``
by ``mdmodels-core``, the Python build of md-models (the ``schema`` extra, where
its version is pinned). This script regenerates it and compares.

The generator emits the prefixes of the JSON-LD ``@context`` dictionaries in
**non-deterministic order** (Rust hash-map iteration). Since ``@context`` is a
mapping, entry order carries no meaning: every context block is sorted before it
is written or compared, so the same spec always gives the same file. Any
difference is a real drift and fails the check.

Usage::

    uv pip install -e ".[schema]"
    python scripts/check_schema_sync.py            # check only, exit 1 on drift
    python scripts/check_schema_sync.py --write    # regenerate in place
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

from rich.console import Console

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "specifications" / "model3.3.md"
TARGET = ROOT / "src" / "fairfluids" / "core" / "lib.py"

#: Rich directly, not ``fairfluids.console``: importing the package
#: would import the generated module this script repairs.
_CONSOLE = {"markup": False, "emoji": False, "highlight": False, "soft_wrap": True}
stdout = Console(**_CONSOLE)
stderr = Console(stderr=True, **_CONSOLE)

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


def generate() -> str:
    """The Pydantic module the spec describes, with sorted ``@context`` blocks."""
    try:
        from mdmodels_core import DataModel, Templates
    except ImportError:
        sys.exit(
            "error: mdmodels-core is not installed in this Python.\n"
            'Install it with: uv pip install -e ".[schema]"'
        )
    model = DataModel.from_markdown(str(SPEC))
    return normalize(model.convert_to(Templates.PythonPydantic, {}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="regenerate the schema in place instead of checking"
    )
    args = parser.parse_args(argv)

    expected = generate()

    if args.write:
        TARGET.write_text(expected, encoding="utf-8")
        stdout.print(f"regenerated {TARGET.relative_to(ROOT)}", style="green")
        return 0

    actual = TARGET.read_text(encoding="utf-8")

    if expected == actual:
        stdout.print(f"ok: {TARGET.relative_to(ROOT)} matches {SPEC.relative_to(ROOT)}", style="green")
        return 0

    diff = difflib.unified_diff(
        actual.splitlines(keepends=True),
        expected.splitlines(keepends=True),
        fromfile="committed lib.py",
        tofile="regenerated from spec",
        n=2,
    )
    for line in diff:
        colour = {"+": "green", "-": "red", "@": "cyan"}.get(line[0])
        stdout.print(line, style=colour, end="")
    stderr.print(
        f"\nerror: {TARGET.relative_to(ROOT)} is out of sync with {SPEC.relative_to(ROOT)}.\n"
        "Run: python scripts/check_schema_sync.py --write",
        style="red",
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
