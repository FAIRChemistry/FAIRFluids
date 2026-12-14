"""Generate the Mermaid class diagram from the Markdown spec.

The diagram in ``schemes/`` is a projection of ``specifications/model3.3.md``
and drifts when maintained by hand (that is how v3.2 lost ``closure`` and the
``source*`` fields). This script derives it mechanically: every ``###`` class
section becomes a ``class`` block with its attributes, every ``###`` enum
section (a ``\x60\x60\x60python`` fence of ``NAME = value`` lines) an
``<<enumeration>>`` block, and every field whose type names another class or
enum a relation — in spec order, one relation per field.

Usage::

    python scripts/gen_mermaid.py            # write schemes/mermaid_v3.3.md
    python scripts/gen_mermaid.py --check    # exit 1 if the file is stale
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from rich.console import Console

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "specifications" / "model3.3.md"
TARGET = ROOT / "schemes" / "mermaid_v3.3.md"

#: Rich directly, not ``fairfluids.console``: this script needs no
#: more than the spec.
_CONSOLE = {"markup": False, "emoji": False, "highlight": False, "soft_wrap": True}
stdout = Console(**_CONSOLE)
stderr = Console(stderr=True, **_CONSOLE)

#: md-models primitives; Identifier renders as string, like the hand diagram did.
PRIMITIVES = {"string": "string", "float": "float", "integer": "integer",
              "boolean": "boolean", "Identifier": "string"}

H3 = re.compile(r"^### (\w+)\s*$")
FIELD = re.compile(r"^- (?:__)?(\w+?)(?:__)?\s*$")
TYPE = re.compile(r"^  - Type: (\S+)\s*$")
ENUM_MEMBER = re.compile(r"^([A-Z][A-Z0-9_]*) = \S+")


def parse(spec_text: str):
    """Return (classes, enums) in spec order.

    classes: list of (name, [(field, base_type, is_list, required)])
    enums:   list of (name, [members])
    """
    classes: list[tuple[str, list]] = []
    enums: list[tuple[str, list[str]]] = []

    sections: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for line in spec_text.splitlines():
        m = H3.match(line)
        if m:
            current = (m.group(1), [])
            sections.append(current)
        elif line.startswith("#"):
            current = None
        elif current is not None:
            current[1].append(line)

    for name, body in sections:
        members = [m.group(1) for ln in body if (m := ENUM_MEMBER.match(ln))]
        if members:
            enums.append((name, members))
            continue
        fields: list = []
        pending: tuple[str, bool] | None = None
        for ln in body:
            fm = FIELD.match(ln)
            if fm:
                pending = (fm.group(1), ln.lstrip("- ").startswith("__"))
                continue
            tm = TYPE.match(ln)
            if tm and pending is not None:
                raw = tm.group(1)
                is_list = raw.endswith("[]")
                fields.append((pending[0], raw.rstrip("[]"), is_list, pending[1]))
                pending = None
        if fields:
            classes.append((name, fields))
    return classes, enums


def render(classes, enums) -> str:
    enum_names = {n for n, _ in enums}
    class_names = {n for n, _ in classes}
    out: list[str] = [
        "```mermaid",
        "classDiagram",
        "    %% GENERATED from specifications/model3.3.md by"
        " scripts/gen_mermaid.py — do not edit by hand",
        "    %% Class definitions with attributes",
    ]

    for name, fields in classes:
        out.append(f"    class {name} {{")
        for fname, base, is_list, _required in fields:
            shown = PRIMITIVES.get(base, base)
            if is_list:
                out.append(f"        +{fname}[0..*]: {shown}")
            else:
                out.append(f"        +{fname}?: {shown}")
        out.append("    }")
        out.append("")

    for name, members in enums:
        out.append(f"    class {name} {{")
        out.append("        <<enumeration>>")
        for m in sorted(members):
            out.append(f"        {m}")
        out.append("    }")
        out.append("")

    out.append("    %% Relationships (one per referencing field, spec order)")
    for name, fields in classes:
        for _fname, base, is_list, _required in fields:
            if base in class_names or base in enum_names:
                card = "*" if is_list else "1"
                out.append(f'    {name} "1" <|-- "{card}" {base}')
    out.append("```")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if the committed diagram is stale")
    args = ap.parse_args()

    generated = render(*parse(SPEC.read_text(encoding="utf-8")))
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != generated:
            stderr.print(f"{TARGET} is stale — run scripts/gen_mermaid.py", style="red")
            return 1
        stdout.print(f"{TARGET} is in sync with {SPEC.name}", style="green")
        return 0
    TARGET.write_text(generated, encoding="utf-8")
    stdout.print(f"wrote {TARGET}", style="green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
