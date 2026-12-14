"""Generate ``src/fairfluids/export/thermoml_names.py`` from the ThermoML XSD.

The ThermoML exporter has to write names the schema enumerates — property
names per PropertyGroup, variable/constraint names per category element,
phases, purposes — and it must do so without the XSD at hand at run time
(the XSD is not shipped with the package). This script
reads the XSD once and writes those enumerations as plain Python data.

    python scripts/gen_thermoml_names.py [--xsd PATH]          # (re)write
    python scripts/gen_thermoml_names.py [--xsd PATH] --check  # CI: file is current

The XSD path defaults to ``$FAIRFLUIDS_THERMOML_XSD`` or the maintainer's
copy on the Desktop.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from pprint import pformat
from xml.etree import ElementTree as ET

from rich.console import Console

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "fairfluids" / "export" / "thermoml_names.py"
X = "{http://www.w3.org/2001/XMLSchema}"

#: Rich directly, not ``fairfluids.console``: importing the package
#: should not be needed to generate one of its modules.
_CONSOLE = {"markup": False, "emoji": False, "highlight": False, "soft_wrap": True}
stdout = Console(**_CONSOLE)
stderr = Console(stderr=True, **_CONSOLE)


def _enums(el: ET.Element) -> list[str]:
    return [e.get("value") for e in el.iter(X + "enumeration")]


def _named_simple(root: ET.Element, name: str) -> list[str]:
    for st in root.iter(X + "simpleType"):
        if st.get("name") == name:
            return _enums(st)
    raise KeyError(name)


def _first_named_element(node: ET.Element, name: str) -> ET.Element:
    for el in node.iter(X + "element"):
        if el.get("name") == name:
            return el
    raise KeyError(name)


def extract(xsd: Path) -> dict:
    root = ET.parse(xsd).getroot()
    pom = _first_named_element(root, "PureOrMixtureData")
    prop = _first_named_element(pom, "Property")
    pmid = _first_named_element(prop, "Property-MethodID")
    pgroup = _first_named_element(pmid, "PropertyGroup")
    choice = pgroup.find(f"{X}complexType/{X}choice")

    groups: dict[str, list[str]] = {}
    methods: dict[str, list[str]] = {}
    for grp in choice.findall(X + "element"):
        gname = grp.get("name")
        names, meths = [], []
        for el in grp.iter(X + "element"):
            if el.get("name") == "ePropName":
                names = _enums(el)
            elif el.get("name") == "eMethodName":
                meths = _enums(el)
        groups[gname] = names
        methods[gname] = meths

    cvt = None
    for ct in root.iter(X + "complexType"):
        if ct.get("name") == "ConstraintVariableType":
            cvt = ct
    categories: dict[str, list[str]] = {}
    for el in cvt.find(X + "choice").findall(X + "element"):
        categories[el.get("name")] = _enums(el)

    cu = None
    for el in root.findall(X + "element"):
        if el.get("name") == "CombinedUncertainty":
            cu = el
    comb_eval = _enums(_first_named_element(cu, "eCombUncertEvalMethod"))
    lit_types = _enums(_first_named_element(root, "eType"))

    return {
        "PROPERTY_GROUPS": groups,
        "GROUP_METHODS": methods,
        "VARIABLE_CATEGORIES": categories,
        "PHASES": _named_simple(root, "ePhaseName"),
        "EXP_PURPOSES": _named_simple(root, "eExpPurpose"),
        "PRESENTATIONS": _named_simple(root, "ePresentation"),
        "LIT_TYPES": lit_types,
        "COMB_UNCERT_EVAL_METHODS": comb_eval,
        "SAMPLE_SOURCES": _named_simple(root, "eSampleSource"),
        "SAMPLE_STATUSES": _named_simple(root, "eSampleStatus"),
        "PURIF_METHODS": _named_simple(root, "ePurifMethod"),
        "PURITY_ANAL_METHODS": _named_simple(root, "ePurityAnalMethod"),
    }


HEADER = '''"""ThermoML 4.0 enumerations, generated from the XSD — do not edit.

Regenerate with ``python scripts/gen_thermoml_names.py``. The exporter
(:mod:`fairfluids.export.thermoml`) writes only names listed here, so its
output validates against the schema without the XSD at run time.
"""

# ruff: noqa: E501
'''


def render(data: dict) -> str:
    parts = [HEADER]
    for key, value in data.items():
        parts.append(f"{key} = {pformat(value, width=100, sort_dicts=False)}\n")
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--xsd",
        type=Path,
        default=os.environ.get("FAIRFLUIDS_THERMOML_XSD"),
        help="the ThermoML XSD (default: $FAIRFLUIDS_THERMOML_XSD); it is not shipped",
    )
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.xsd is None:
        ap.error("pass --xsd or set FAIRFLUIDS_THERMOML_XSD")
    text = render(extract(args.xsd))
    if args.check:
        if OUT.read_text(encoding="utf-8") != text:
            stderr.print(f"{OUT} is stale; rerun scripts/gen_thermoml_names.py", style="red")
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    stdout.print(f"wrote {OUT}", style="green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
