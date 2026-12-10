"""Fact-level comparison of two ThermoML files (Project 14).

The round trip ThermoML → FAIRFluids → ThermoML is measured here, and the
measuring instrument must not share FAIRFluids' eyes: this module reads both
files with plain ElementTree and **does not import** ``fairfluids.ingest``
(a test enforces it). It knows ThermoML, not FAIRFluids.

Two steps:

:func:`read`
    One ThermoML file → a *reading*: plain dicts, lists and strings (citation
    leaves, compounds, datasets with properties, state quantities and rows),
    plus the element coverage per normalised XPath. Numbers stay the printed
    text, so the precision they were printed at is not lost before the diff.
    Any other ThermoML reader can be put through the diff by producing the
    same structure.

:func:`diff`
    Two readings → one :class:`Outcome` per fact of the first (``ok``,
    ``missing`` or ``changed``) and one per fact only the second has
    (``extra``). Things are matched by content, never by their numbers in the
    file: compounds by InChIKey → InChI → name → formula (→ position, so an
    identity change is reported on the compound and does not cascade);
    datasets by shared values; state quantities and properties by name and
    compound; rows by their state values.

Numbers compare **at the precision the first file printed them**: within half
a unit in the last significant digit (``nPropDigits`` / ``nVarDigits`` /
``nConstrDigits``, else the digits of the text). Variables and constraints are
one state vector — whether a fixed temperature is a Constraint or a constant
Variable is layout, not content.

Facts come in three levels: ``core`` (compounds, properties, state quantities
and their values), ``context`` (uncertainties, methods, phases, digits, sample
and purity, purpose …) and ``bib`` (citation). :func:`facts` flattens a
reading into ``(level, kind, key, value)`` tuples.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional, Union
from xml.etree import ElementTree as ET

__all__ = ["Outcome", "STRUCTURE_XPATHS", "is_structural", "read", "diff", "facts", "summarize", "normalized_xpath"]

# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _norm(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalized_xpath(parts: Iterable[str]) -> str:
    """``("PureOrMixtureData", "Property", …)`` → ``"PureOrMixtureData/Property/…"``."""
    return "/".join(parts)


def _leaves(el: ET.Element, prefix: str, skip: tuple[str, ...] = ()) -> list[tuple[str, str]]:
    """``(relative xpath, text)`` of every leaf under *el* (not under *skip*)."""
    out: list[tuple[str, str]] = []

    def walk(node: ET.Element, path: str) -> None:
        kids = list(node)
        if not kids:
            text = _norm(node.text)
            if text:
                out.append((path, text))
            return
        for k in kids:
            sub = f"{path}/{_local(k.tag)}" if path else _local(k.tag)
            if any(sub == s or sub.startswith(s + "/") for s in skip):
                continue
            walk(k, sub)

    walk(el, "")
    return [(f"{prefix}/{p}" if p else prefix, t) for p, t in out]


def _child(el: ET.Element, *path: str) -> Optional[ET.Element]:
    node: Optional[ET.Element] = el
    for name in path:
        if node is None:
            return None
        node = next((k for k in node if _local(k.tag) == name), None)
    return node


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [k for k in el if _local(k.tag) == name]


def _text(el: Optional[ET.Element]) -> Optional[str]:
    if el is None:
        return None
    t = _norm(el.text)
    return t or None


def _int(el: Optional[ET.Element]) -> Optional[int]:
    t = _text(el)
    try:
        return int(t) if t is not None else None
    except ValueError:
        return None


def _org(el: Optional[ET.Element]) -> Optional[int]:
    """The compound an element points at (``RegNum/nOrgNum`` or ``nCompIndex``)."""
    if el is None:
        return None
    n = _int(_child(el, "RegNum", "nOrgNum"))
    if n is None:
        n = _int(_child(el, "nCompIndex"))
        if n is not None:
            n = -n  # a different numbering space than nOrgNum
    return n


def _solvents(el: ET.Element) -> list[int]:
    out = []
    for s in _children(el, "Solvent"):
        for k in s:
            if _local(k.tag) == "RegNum":
                n = _int(_child(k, "nOrgNum"))
                if n is not None:
                    out.append(n)
            elif _local(k.tag) == "nCompIndex":
                n = _int(k)
                if n is not None:
                    out.append(-n)
    return out


def _type_name(el: Optional[ET.Element]) -> tuple[Optional[str], Optional[str]]:
    """``(category tag, name)`` under a VariableType/ConstraintType."""
    if el is None:
        return None, None
    for k in el:
        t = _text(k)
        if t:
            return _local(k.tag), t
    return None, None


_POM = "PureOrMixtureData"
_PROP_HANDLED = (
    "nPropNumber",
    "Property-MethodID",
    "PropPhaseID",
    "ePresentation",
    "Solvent",
    "CombinedUncertainty",
    "PropUncertainty",
)
_STATE_HANDLED = (
    "nVarNumber",
    "nConstraintNumber",
    "VariableID",
    "ConstraintID",
    "VarPhaseID",
    "ConstraintPhaseID",
    "Solvent",
    "nConstraintValue",
    "nConstrDigits",
)
_DS_HANDLED = (
    "nPureOrMixtureDataNumber",
    "Component",
    "Property",
    "Variable",
    "Constraint",
    "NumValues",
)
_ASSESS = {"nCombUncertAssessNum", "nUncertAssessNum", "nCurveDevAssessNum"}


def _value_leaves(el: ET.Element, prefix: str, skip: set[str]) -> list[tuple[str, str]]:
    return [
        (p, t)
        for p, t in _leaves(el, prefix)
        if p.rsplit("/", 1)[-1] not in _ASSESS and p[len(prefix) + 1 :] not in skip
    ]


def _read_property(p: ET.Element) -> dict[str, Any]:
    x = f"{_POM}/Property"
    group = _child(p, "Property-MethodID", "PropertyGroup")
    gname, name, method, method_tag, method_leaves = None, None, None, None, []
    if group is not None and len(group):
        g = list(group)[0]
        gname = _local(g.tag)
        name = _text(_child(g, "ePropName"))
        for k in g:
            tag = _local(k.tag)
            if tag in ("eMethodName", "sMethodName"):
                method, method_tag = _text(k), tag
            elif tag != "ePropName":
                method_leaves += _leaves(k, f"{x}/Property-MethodID/PropertyGroup/{gname}/{tag}")
    decls = []
    for tag in ("CombinedUncertainty", "PropUncertainty"):
        for d in _children(p, tag):
            decls += [
                (path, t)
                for path, t in _leaves(d, f"{x}/{tag}")
                if path.rsplit("/", 1)[-1] not in _ASSESS
            ]
    return {
        "num": _int(_child(p, "nPropNumber")),
        "group": gname,
        "name": name,
        "method": method,
        "method_tag": method_tag,
        "method_leaves": method_leaves,
        "compound": _org(_child(p, "Property-MethodID")),
        "phases": sorted(_text(k) or "" for k in _children(p, "PropPhaseID")
                         for k in [_child(k, "ePropPhase")] if k is not None),
        "presentation": _text(_child(p, "ePresentation")),
        "solvent": _solvents(p),
        "decls": decls,
        "info": _leaves(p, x, skip=_PROP_HANDLED),
    }


def _read_state(el: ET.Element, kind: str) -> dict[str, Any]:
    is_var = kind == "var"
    x = f"{_POM}/{'Variable' if is_var else 'Constraint'}"
    ident = _child(el, "VariableID" if is_var else "ConstraintID")
    cat, name = _type_name(_child(ident, "VariableType" if is_var else "ConstraintType"))
    phase_el = _child(el, "VarPhaseID" if is_var else "ConstraintPhaseID")
    phase = _text(_child(phase_el, "eVarPhase" if is_var else "eConstraintPhase")) if phase_el is not None else None
    return {
        "num": _int(_child(el, "nVarNumber" if is_var else "nConstraintNumber")),
        "kind": kind,
        "category": cat,
        "name": name,
        "compound": _org(ident),
        "phase": phase,
        "solvent": _solvents(el),
        "value": None if is_var else _text(_child(el, "nConstraintValue")),
        "digits": None if is_var else _int(_child(el, "nConstrDigits")),
        "info": _leaves(el, x, skip=_STATE_HANDLED),
    }


def _read_rows(pom: ET.Element) -> list[dict[str, Any]]:
    rows = []
    x = f"{_POM}/NumValues"
    for nv in _children(pom, "NumValues"):
        vars_: dict[int, dict] = {}
        for vv in _children(nv, "VariableValue"):
            n = _int(_child(vv, "nVarNumber"))
            if n is None:
                continue
            vars_[n] = {
                "v": _text(_child(vv, "nVarValue")),
                "d": _int(_child(vv, "nVarDigits")),
                "unc": _value_leaves(vv, f"{x}/VariableValue",
                                     {"nVarNumber", "nVarValue", "nVarDigits"}),
            }
        props: dict[int, dict] = {}
        for pv in _children(nv, "PropertyValue"):
            n = _int(_child(pv, "nPropNumber"))
            if n is None:
                continue
            limit = _child(pv, "PropLimit")
            lim = None
            if limit is not None:
                for k in limit:
                    if _local(k.tag) in ("nPropUpperLimitValue", "nPropLowerLimitValue"):
                        lim = (_local(k.tag), _text(k), _int(_child(limit, "nPropLimitDigits")))
            props[n] = {
                "v": _text(_child(pv, "nPropValue")),
                "d": _int(_child(pv, "nPropDigits")),
                "limit": lim,
                "unc": _value_leaves(
                    pv, f"{x}/PropertyValue",
                    {"nPropNumber", "nPropValue", "nPropDigits"},
                ),
            }
            props[n]["unc"] = [(p, t) for p, t in props[n]["unc"] if "/PropLimit/" not in p]
        rows.append({"vars": vars_, "props": props})
    return rows


#: Numbers that only tie one part of a file to another — a sample to the
#: datasets that used it, the order of purification steps. They are not facts:
#: an exporter numbers them afresh, and what they tie together is compared
#: instead (``sample_link``). Like nOrgNum, nPropNumber, nVarNumber,
#: nConstraintNumber, the dataset number and the uncertainty assessment
#: numbers, which the reader never turns into facts at all.
STRUCTURE_XPATHS = (
    "Compound/Sample/nSampleNm",
    "Compound/Sample/purity/nStep",
    "Compound/Sample/ComponentSample/*",
    f"{_POM}/Component/nSampleNm",
    "ReactionData/Participant/nSampleNm",
)


def is_structural(xpath: str) -> bool:
    return any(
        xpath == p or (p.endswith("/*") and xpath.startswith(p[:-1])) for p in STRUCTURE_XPATHS
    )


def _sample_content(smp: ET.Element) -> list[tuple[str, str]]:
    return [(p, t) for p, t in _leaves(smp, "Compound/Sample") if not is_structural(p)]


def _sample_key(smp: ET.Element) -> str:
    """A sample as what it is (source, purity …), whatever its number.

    Digit counts are left out: they are facts of their own (kind ``sample``),
    and counting a lost digit count again as a changed sample reference would
    book one loss twice.
    """
    return "; ".join(
        f"{p.rsplit('/', 1)[-1]}={t}"
        for p, t in sorted(_sample_content(smp))
        if not p.endswith("Digits")
    )


def read(source: Union[str, Path, bytes]) -> dict[str, Any]:
    """Read a ThermoML file (path or bytes) into a plain-data *reading*."""
    if isinstance(source, (bytes, bytearray)):
        root = ET.fromstring(source)
    else:
        root = ET.parse(str(source)).getroot()

    coverage: Counter = Counter()

    def walk(el: ET.Element, path: str) -> None:
        for k in el:
            if not isinstance(k.tag, str):
                continue
            sub = f"{path}/{_local(k.tag)}" if path else _local(k.tag)
            coverage[sub] += 1
            walk(k, sub)

    walk(root, "")

    cit = _child(root, "Citation")
    citation = _leaves(cit, "Citation") if cit is not None else []

    compounds = []
    for c in _children(root, "Compound"):
        org = _int(_child(c, "RegNum", "nOrgNum"))
        if org is None and _int(_child(c, "nCompIndex")) is not None:
            org = -_int(_child(c, "nCompIndex"))  # type: ignore[operator]
        names = [_text(k) for k in _children(c, "sCommonName") if _text(k)]
        compounds.append(
            {
                "org": org,
                "inchikey": _text(_child(c, "sStandardInChIKey")),
                "inchi": _text(_child(c, "sStandardInChI")),
                "name": names[0] if names else None,
                "formula": _text(_child(c, "sFormulaMolec")),
                "info": [
                    (p, t)
                    for p, t in _leaves(
                        c, "Compound",
                        skip=("RegNum/nOrgNum", "nCompIndex", "sStandardInChIKey",
                              "sStandardInChI", "sFormulaMolec", "Sample"),
                    )
                    # the first common name is the identity fact
                    if not (p == "Compound/sCommonName" and names and t == names[0])
                ]
                + [("Compound/sCommonName", n) for n in names[1:] if n == names[0]],
                "sample": [
                    lf for smp in _children(c, "Sample") for lf in _sample_content(smp)
                ],
                # nSampleNm -> what that sample is, for the datasets' references
                "samples": {
                    _int(_child(smp, "nSampleNm")): _sample_key(smp)
                    for smp in _children(c, "Sample")
                },
            }
        )

    datasets = []
    for pom in _children(root, _POM):
        states = [_read_state(v, "var") for v in _children(pom, "Variable")]
        states += [_read_state(v, "con") for v in _children(pom, "Constraint")]
        comps = []
        sample = []
        sample_refs = []
        for comp in _children(pom, "Component"):
            comps.append(_org(comp))
            num = _int(_child(comp, "nSampleNm"))
            if num is not None:
                sample_refs.append((_org(comp), num))
            sample += [
                (p, t) for p, t in _leaves(comp, f"{_POM}/Component")
                if not p.endswith("/nOrgNum") and not p.endswith("/nCompIndex")
                and not p.endswith("/nCASRNum") and not is_structural(p)
            ]
        datasets.append(
            {
                "number": _int(_child(pom, "nPureOrMixtureDataNumber")),
                "components": comps,
                "sample": sample,
                "sample_refs": sample_refs,
                "info": _leaves(pom, _POM, skip=_DS_HANDLED),
                "props": [_read_property(p) for p in _children(pom, "Property")],
                "states": states,
                "rows": _read_rows(pom),
            }
        )
    # Everything else at the top (ReactionData …) is data the reader keeps
    # as plain leaves, so its loss is counted too.
    other = [
        lf
        for el in root
        if isinstance(el.tag, str)
        and _local(el.tag) not in ("Version", "Citation", "Compound", _POM)
        for lf in _leaves(el, _local(el.tag))
        if not is_structural(lf[0])
    ]
    return {
        "citation": citation,
        "other": other,
        "compounds": compounds,
        "datasets": datasets,
        "coverage": dict(coverage),
    }


# ---------------------------------------------------------------------------
# Numbers at printed precision
# ---------------------------------------------------------------------------


def _float(text: Optional[str]) -> Optional[float]:
    if text is None:
        return None
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _ulp(text: str, digits: Optional[int]) -> float:
    """One unit in the last printed significant digit of *text*."""
    v = _float(text) or 0.0
    if digits is not None and 0 < digits <= 20 and v != 0.0:
        return 10.0 ** (math.floor(math.log10(abs(v))) - digits + 1)
    mant, _, exp = text.strip().lower().partition("e")
    dec = len(mant.split(".", 1)[1]) if "." in mant else 0
    try:
        e = int(exp) if exp else 0
    except ValueError:
        e = 0
    return 10.0 ** (e - dec)


def _close(t0: Optional[str], d0: Optional[int], v1: Optional[float]) -> bool:
    v0 = _float(t0)
    if v0 is None or v1 is None:
        return (t0 or None) == (None if v1 is None else repr(v1))
    if v0 == 0.0 and not re.search(r"[.eE]", t0 or ""):  # type: ignore[arg-type]
        # A bare "0" states no precision at all; ±0.5 would equate it with 0.5.
        return v1 == 0.0
    tol = 0.5 * _ulp(t0, d0) * (1 + 1e-9) + 1e-12 * abs(v0)  # type: ignore[arg-type]
    return abs(v1 - v0) <= tol


# Factors to a common base, for the few ThermoML unit spellings that differ.
_UNIT_FACTOR = {
    "K": 1.0, "kPa": 1e3, "Pa": 1.0, "MPa": 1e6, "bar": 1e5,
    "kg/m3": 1.0, "g/cm3": 1e3, "Pa*s": 1.0, "mPa*s": 1e-3,
    "m3/mol": 1.0, "cm3/mol": 1e-6, "m3/kg": 1.0, "J/mol": 1.0, "kJ/mol": 1e3,
    "mol/dm3": 1e3, "mol/m3": 1.0, "mol/kg": 1.0, "N/m": 1.0, "mN/m": 1e-3,
    "S/m": 1.0, "mS/cm": 0.1, "m2/s": 1.0, "mm2/s": 1e-6, "m/s": 1.0,
}


def _unit(name: Optional[str]) -> Optional[str]:
    if not name or "," not in name:
        return None
    return name.rsplit(",", 1)[1].strip()


def _base(name: Optional[str]) -> str:
    return _norm((name or "").rsplit(",", 1)[0] if _unit(name) else (name or "")).lower()


def _key(name: Optional[str]) -> str:
    return _norm(name or "").lower()


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """One fact of the first file, or one only the second has."""

    level: str  # core | context | bib
    kind: str
    xpath: str  # normalised XPath of the fact's element (first file; else second)
    status: str  # ok | missing | changed | extra
    key: str = ""  # human-readable locator
    t0: Optional[str] = None
    t1: Optional[str] = None
    ds: Optional[int] = None  # dataset number in the first file
    pclass: str = "-"  # ThermoML PropertyGroup of the dataset/property
    note: str = ""  # alignment detail (e.g. "row_unaligned", "unit_relabelled")

    @property
    def lost(self) -> bool:
        return self.status in ("missing", "changed")


class _Diff:
    def __init__(self, a: dict, b: dict):
        self.a, self.b = a, b
        self.out: list[Outcome] = []
        self.cmap: dict[int, int] = {}  # org in b -> org in a
        self.clabel: dict[int, str] = {}  # org in a -> label

    def emit(self, *args: Any, **kw: Any) -> None:
        self.out.append(Outcome(*args, **kw))

    # -- multiset of (xpath, text) leaves ------------------------------------

    def leaves(
        self,
        level: str,
        kind: str,
        l0: list[tuple[str, str]],
        l1: list[tuple[str, str]],
        key: str = "",
        ds: Optional[int] = None,
        pclass: str = "-",
        numeric: bool = False,
        missing_note: str = "",
    ) -> None:
        by0: dict[str, list[str]] = defaultdict(list)
        by1: dict[str, list[str]] = defaultdict(list)
        for p, t in l0:
            by0[p].append(t)
        for p, t in l1:
            by1[p].append(t)
        for path in list(by0) + [p for p in by1 if p not in by0]:
            r0, r1 = list(by0.get(path, [])), list(by1.get(path, []))
            ok0 = []
            for t in list(r0):
                hit = None
                for u in r1:
                    if (numeric and _float(t) is not None and _close(t, None, _float(u))) or (
                        _norm_text(path, t) == _norm_text(path, u)
                    ):
                        hit = u
                        break
                if hit is not None:
                    r1.remove(hit)
                    r0.remove(t)
                    ok0.append(t)
            for t in ok0:
                self.emit(level, kind, path, "ok", key, t, t, ds, pclass)
            for t, u in zip(r0, r1, strict=False):
                self.emit(level, kind, path, "changed", key, t, u, ds, pclass)
            for t in r0[len(r1):]:
                self.emit(level, kind, path, "missing", key, t, None, ds, pclass, missing_note)
            for u in r1[len(r0):]:
                self.emit(level, kind, path, "extra", key, None, u, ds, pclass)

    # -- compounds -------------------------------------------------------------

    def compounds(self) -> None:
        ca, cb = self.a["compounds"], self.b["compounds"]
        free_b = list(range(len(cb)))
        pairs: dict[int, int] = {}

        def match(field: str, norm=lambda s: s) -> None:
            for i, c in enumerate(ca):
                if i in pairs or not c.get(field):
                    continue
                hits = [j for j in free_b if cb[j].get(field) and norm(cb[j][field]) == norm(c[field])]
                if len(hits) == 1 or (hits and field in ("inchikey", "inchi")):
                    pairs[i] = hits[0]
                    free_b.remove(hits[0])

        match("inchikey")
        match("inchi")
        match("name", lambda s: s.lower())
        match("formula")
        # Last resort, by position: an identity change is reported on the
        # compound's fields instead of cascading into every dataset.
        rest_a = [i for i in range(len(ca)) if i not in pairs]
        for i, j in zip(rest_a, list(free_b), strict=False):
            pairs[i] = j
            free_b.remove(j)

        for i, c in enumerate(ca):
            label = c.get("inchikey") or c.get("name") or c.get("formula") or f"org{c['org']}"
            self.clabel[c["org"]] = label
            if i not in pairs:
                self.emit("core", "compound", "Compound", "missing", label, label)
                for f, x in _ID_FIELDS:
                    if c.get(f):
                        self.emit("core", "compound_id", x, "missing", label, c[f])
                self.leaves("context", "compound_info", c["info"], [], label)
                self.leaves("context", "sample", c["sample"], [], label)
                continue
            d = cb[pairs[i]]
            self.cmap[d["org"]] = c["org"]
            self.emit("core", "compound", "Compound", "ok", label, label, label)
            for f, x in _ID_FIELDS:
                t0, t1 = c.get(f), d.get(f)
                if t0 is None and t1 is None:
                    continue
                if t0 is None:
                    self.emit("core", "compound_id", x, "extra", label, None, t1)
                elif t1 is None:
                    self.emit("core", "compound_id", x, "missing", label, t0)
                elif t0 == t1:
                    self.emit("core", "compound_id", x, "ok", label, t0, t1)
                else:
                    self.emit("core", "compound_id", x, "changed", label, t0, t1)
            self.leaves("context", "compound_info", c["info"], d["info"], label)
            self.leaves("context", "sample", c["sample"], d["sample"], label)
        for j in free_b:
            d = cb[j]
            label = d.get("inchikey") or d.get("name") or f"org{d['org']}"
            self.emit("core", "compound", "Compound", "extra", label, None, label)

    def ckey(self, org: Optional[int], side: str) -> Optional[str]:
        """A compound reference as the first file's label (``None`` = none)."""
        if org is None:
            return None
        if side == "b":
            if org not in self.cmap:
                return f"b:org{org}"
            org = self.cmap[org]
        return self.clabel.get(org, f"org{org}")

    # -- datasets ----------------------------------------------------------------

    def datasets(self) -> None:
        da, db = self.a["datasets"], self.b["datasets"]
        vals_b = [_value_bag(d) for d in db]
        rows_b = [_row_index(d) for d in db]
        comp_b = [frozenset(self.ckey(o, "b") for o in d["components"]) for d in db]
        scores = []
        for i, d in enumerate(da):
            bag = _value_bag(d)
            sigs = _row_sigs(d)
            comps = frozenset(self.ckey(o, "a") for o in d["components"])
            for j in range(len(db)):
                shared = sum((bag & vals_b[j]).values())
                same = comps == comp_b[j]
                if shared or same:
                    # Whole rows found again outrank loose shared values: many
                    # one-row datasets share their property value and differ
                    # only in their state.
                    rows = _rows_contained(sigs, rows_b[j]) if shared else 0
                    scores.append((rows, same, shared, -abs(i - j), i, j))
        scores.sort(reverse=True)
        pair: dict[int, int] = {}
        used: set[int] = set()
        for _r, _same, _s, _dist, i, j in scores:
            if i in pair or j in used:
                continue
            pair[i] = j
            used.add(j)
        for i, d in enumerate(da):
            pclass = _pclass(d)
            if i not in pair:
                self.dataset_missing(d, pclass)
            else:
                self.dataset(d, db[pair[i]], pclass)
        for j, d in enumerate(db):
            if j not in used:
                self.emit("core", "dataset", _POM, "extra", f"ds{d['number']}", None,
                          str(d["number"]), None, _pclass(d))

    def dataset_missing(self, d: dict, pclass: str) -> None:
        n = d["number"]
        note = "dataset_unaligned"
        self.emit("core", "dataset", _POM, "missing", f"ds{n}", str(n), None, n, pclass, note)
        e = _empty_dataset()
        self.dataset(d, e, pclass, note=note)

    def dataset(self, d: dict, e: dict, pclass: str, note: str = "") -> None:
        n = d["number"]
        if not note:
            self.emit("core", "dataset", _POM, "ok", f"ds{n}", str(n), str(e["number"]), n, pclass)
        comps0 = sorted(str(self.ckey(o, "a")) for o in d["components"])
        comps1 = sorted(str(self.ckey(o, "b")) for o in e["components"])
        self.leaves("core", "component", [(f"{_POM}/Component", c) for c in comps0],
                    [(f"{_POM}/Component", c) for c in comps1], f"ds{n}", n, pclass,
                    missing_note=note)
        self.leaves("context", "sample", d["sample"], e["sample"], f"ds{n}", n, pclass,
                    missing_note=note)
        self.sample_links(d, e, n, pclass, note)
        self.leaves("context", "dataset_info", d["info"], e["info"], f"ds{n}", n, pclass,
                    missing_note=note)

        smap, free = self.match_states(d, e)
        rmap = self.align_rows(d, e, smap)
        moved = self.match_moved_states(d, e, smap, free, rmap)
        self.emit_states(d, e, smap, moved, free, n, pclass, note)
        pmap = self.align_props(d, e, rmap, n, pclass, note)
        self.state_values(d, e, smap, rmap, n, pclass, note)
        self.prop_values(d, e, pmap, rmap, n, pclass, note)

    def sample_links(self, d: dict, e: dict, n: int, pclass: str, note: str) -> None:
        """Which sample a dataset used — a fact only where the compound has several.

        With one sample per compound the reference says nothing the compound
        does not; with several, it says which purity the measurement had.
        """
        samples_a = {c["org"]: c.get("samples", {}) for c in self.a["compounds"]}
        samples_b = {c["org"]: c.get("samples", {}) for c in self.b["compounds"]}
        refs_b = {self.ckey(org, "b"): num for org, num in e.get("sample_refs", [])}
        x = f"{_POM}/Component/nSampleNm"
        for org, num in d.get("sample_refs", []):
            mine = samples_a.get(org, {})
            if len(mine) < 2:
                continue
            label = f"ds{n}:{self.ckey(org, 'a')}"
            t0 = mine.get(num)
            key = self.ckey(org, "a")
            num_b = refs_b.get(key)
            org_b = next((ob for ob, oa in self.cmap.items() if oa == org), None)
            t1 = samples_b.get(org_b, {}).get(num_b) if num_b is not None else None
            if t1 is None:
                self.emit("context", "sample_link", x, "missing", label, t0, None, n, pclass, note)
            else:
                self.emit("context", "sample_link", x, "ok" if t0 == t1 else "changed",
                          label, t0, t1, n, pclass)

    # -- states ------------------------------------------------------------------

    def _skey(self, s: dict, side: str) -> tuple:
        return (_key(s["name"]), self.ckey(s["compound"], side))

    def match_states(self, d: dict, e: dict) -> tuple[dict[int, tuple], list[int]]:
        """index in d.states -> (index in e.states, unit factor or None, relabelled)."""
        sa, sb = d["states"], e["states"]
        free = list(range(len(sb)))
        out: dict[int, tuple] = {}
        # Same name and compound — in the same phase first (the x and y of a
        # VLE set are two terms with one name).
        for same_phase in (True, False):
            for i, s in enumerate(sa):
                if i in out:
                    continue
                k = self._skey(s, "a")
                hit = next(
                    (j for j in free if self._skey(sb[j], "b") == k
                     and (not same_phase or (sb[j]["phase"] or None) == (s["phase"] or None))),
                    None,
                )
                if hit is not None:
                    out[i] = (hit, None, False)
                    free.remove(hit)
        for i, s in enumerate(sa):
            if i in out:
                continue
            k = (_base(s["name"]), self.ckey(s["compound"], "a"))
            hit = next(
                (j for j in free if (_base(sb[j]["name"]), self.ckey(sb[j]["compound"], "b")) == k),
                None,
            )
            if hit is not None:
                out[i] = (hit, _factor(s["name"], sb[hit]["name"]), True)
                free.remove(hit)
        # A composition term of the same compound restated in another basis
        # (a molality written back as a mole fraction): the same coordinate,
        # transformed — not one lost and another added.
        for i, s in enumerate(sa):
            if i in out or s["category"] not in _COMPOSITION_CATS or s["compound"] is None:
                continue
            c0 = self.ckey(s["compound"], "a")
            hit = next(
                (j for j in free if sb[j]["category"] in _COMPOSITION_CATS
                 and sb[j]["compound"] is not None and self.ckey(sb[j]["compound"], "b") == c0
                 and (sb[j]["phase"] or None) == (s["phase"] or None)),
                None,
            ) or next(
                (j for j in free if sb[j]["category"] in _COMPOSITION_CATS
                 and sb[j]["compound"] is not None and self.ckey(sb[j]["compound"], "b") == c0),
                None,
            )
            if hit is not None:
                out[i] = (hit, None, True)
                free.remove(hit)
        return out, free

    def match_moved_states(self, d: dict, e: dict, out: dict[int, tuple], free: list[int],
                           rmap: dict[int, int]) -> set[int]:
        """Same term, another compound, same numbers: the reference changed.

        Only on agreeing values — a mole fraction of B is not the mole
        fraction of A it complements.
        """
        sa, sb = d["states"], e["states"]
        moved: set[int] = set()
        for i, s in enumerate(sa):
            if i in out or s["compound"] is None:
                continue
            for j in free:
                t = sb[j]
                if _key(t["name"]) != _key(s["name"]):
                    continue
                agree = total = 0
                if s["kind"] == "con" and t["kind"] == "con":
                    total, agree = 1, int(_close(s["value"], s["digits"], _float(t["value"])))
                elif s["kind"] == "var" and t["kind"] == "var":
                    for ia, ib in rmap.items():
                        a = d["rows"][ia]["vars"].get(s["num"])
                        b = e["rows"][ib]["vars"].get(t["num"])
                        if a and b and a["v"] is not None:
                            total += 1
                            agree += _close(a["v"], a["d"], _float(b["v"]))
                if total and 2 * agree >= total:
                    out[i] = (j, None, False)
                    free.remove(j)
                    moved.add(i)
                    break
        return moved

    def emit_states(self, d: dict, e: dict, out: dict[int, tuple], moved: set[int],
                    free: list[int], n: int, pclass: str, note: str) -> None:
        sa, sb = d["states"], e["states"]
        for i, s in enumerate(sa):
            label = f"ds{n}:{s['name']}[{self.ckey(s['compound'], 'a')}]"
            x = _sx(s)
            if i not in out:
                self.emit("core", "state", f"{x}/{_type_path(s)}", "missing", label, s["name"],
                          None, n, pclass, note)
                self.leaves("context", "state_info", s["info"], [], label, n, pclass,
                            missing_note=note)
                continue
            t = sb[out[i][0]]
            self.emit("core", "state", f"{x}/{_type_path(s)}", "ok", label, s["name"], t["name"], n, pclass)
            if out[i][2]:
                self.emit("core", "state_name", f"{x}/{_type_path(s)}", "changed", label,
                          s["name"], t["name"], n, pclass)
            if i in moved:
                rid = "VariableID" if s["kind"] == "var" else "ConstraintID"
                self.emit("core", "state_compound", f"{x}/{rid}/RegNum/nOrgNum",
                          "missing" if t["compound"] is None else "changed",
                          label, self.ckey(s["compound"], "a"), self.ckey(t["compound"], "b"),
                          n, pclass)
            self._phase_fact("state_phase", f"{x}/{'VarPhaseID/eVarPhase' if s['kind'] == 'var' else 'ConstraintPhaseID/eConstraintPhase'}",
                             s["phase"], t["phase"], label, n, pclass)
            self._solvent_fact(f"{x}/Solvent/RegNum/nOrgNum", s["solvent"], t["solvent"], label, n, pclass)
            self.leaves("context", "state_info", s["info"], t["info"], label, n, pclass)
        for j in free:
            t = sb[j]
            label = f"ds{n}:{t['name']}[{self.ckey(t['compound'], 'b')}]"
            self.emit("core", "state", f"{_sx(t)}/{_type_path(t)}", "extra", label, None,
                      t["name"], n, pclass)

    def _phase_fact(self, kind: str, x: str, p0: Any, p1: Any, label: str, n: int, pclass: str) -> None:
        l0 = [(x, p) for p in (p0 if isinstance(p0, list) else [p0]) if p]
        l1 = [(x, p) for p in (p1 if isinstance(p1, list) else [p1]) if p]
        self.leaves("context", kind, l0, l1, label, n, pclass)

    def _solvent_fact(self, x: str, s0: list, s1: list, label: str, n: int, pclass: str) -> None:
        self.leaves(
            "context", "solvent",
            [(x, str(self.ckey(o, "a"))) for o in s0],
            [(x, str(self.ckey(o, "b"))) for o in s1],
            label, n, pclass,
        )

    # -- rows --------------------------------------------------------------------

    def align_rows(self, d: dict, e: dict, smap: dict[int, tuple]) -> dict[int, int]:
        """row index in d -> row index in e, keyed on the aligned varying states."""
        sa, sb = d["states"], e["states"]
        keys = []  # (var number in d, getter for e)
        for i, s in enumerate(sa):
            if s["kind"] != "var" or i not in smap:
                continue
            j, factor, relabelled = smap[i]
            if relabelled and factor is None:
                continue  # restated in another basis: its numbers are not comparable
            keys.append((s["num"], sb[j], factor))
        rows_a, rows_b = d["rows"], e["rows"]
        if not rows_b:
            return {}

        def b_value(row: dict, t: dict, factor: Optional[float]) -> Optional[float]:
            if t["kind"] == "con":
                v = _float(t["value"])
            else:
                v = _float((row["vars"].get(t["num"]) or {}).get("v"))
            if v is not None and factor is not None:
                v *= factor
            return v

        def score(ra: dict, rb: dict) -> tuple[int, int, int]:
            hit = miss = 0
            for num, t, factor in keys:
                a = ra["vars"].get(num)
                if a is None:
                    continue
                vb = b_value(rb, t, factor)
                if vb is None:
                    continue  # absent in the second file: no evidence either way
                if _close(a["v"], a["d"], vb):
                    hit += 1
                else:
                    miss += 1
            pv = 0
            for pa in ra["props"].values():
                if pa["v"] is None:
                    continue
                for pb in rb["props"].values():
                    if _close(pa["v"], pa["d"], _float(pb["v"])):
                        pv += 1
                        break
            return hit, miss, pv

        # Exact float keys find the untouched rows at once.
        # A zero and an absent value key alike: a fraction of 0 is often
        # written as no entry at all.
        def zk(v: Optional[float]) -> Optional[float]:
            return None if v == 0.0 else v

        index: dict[tuple, list[int]] = defaultdict(list)
        for j, rb in enumerate(rows_b):
            index[tuple(zk(b_value(rb, t, f)) for _, t, f in keys)].append(j)
        used: set[int] = set()
        out: dict[int, int] = {}
        pending = []
        for i, ra in enumerate(rows_a):
            k = tuple(
                zk(_float(ra["vars"][num]["v"]) if num in ra["vars"] else None) for num, _, _ in keys
            )
            cands = [j for j in index.get(k, []) if j not in used]
            if keys and cands and any(x is not None for x in k):
                best = max(cands, key=lambda j: (score(ra, rows_b[j])[2], -j))
                out[i] = best
                used.add(best)
            else:
                pending.append(i)
        # The rest by best agreement — a changed value must not lose its row.
        for i in pending:
            ra = rows_a[i]
            best, best_s = None, None
            for j, rb in enumerate(rows_b):
                if j in used:
                    continue
                hit, miss, pv = score(ra, rb)
                s = (hit - miss, pv, -j)
                if hit + pv == 0:
                    continue
                if miss > hit or (keys and hit == 0 and pv == 0):
                    continue
                if best_s is None or s > best_s:
                    best, best_s = j, s
            if best is not None:
                out[i] = best
                used.add(best)
        if not keys and not out:
            # No state to key on and no shared value: by order.
            for i in range(min(len(rows_a), len(rows_b))):
                out[i] = i
        return out

    # -- properties --------------------------------------------------------------

    def align_props(self, d: dict, e: dict, rmap: dict[int, int], n: int, pclass: str,
                    note: str) -> dict[int, tuple]:
        """prop number in d -> (prop dict in e, factor, relabelled)."""
        pa, pb = d["props"], e["props"]
        free = list(range(len(pb)))
        out: dict[int, tuple] = {}

        def k(p: dict, side: str, base: bool = False) -> tuple:
            return ((_base if base else _key)(p["name"]), self.ckey(p["compound"], side))

        for base in (False, True):
            for p in pa:
                if p["num"] in out:
                    continue
                hit = next((j for j in free if k(pb[j], "b", base) == k(p, "a", base)), None)
                if hit is not None:
                    out[p["num"]] = (pb[hit], _factor(p["name"], pb[hit]["name"]) if base else None, base)
                    free.remove(hit)
        def agreement(p: dict, q: dict) -> tuple[int, int]:
            agree = total = 0
            for ia, ib in rmap.items():
                va = d["rows"][ia]["props"].get(p["num"])
                vb = e["rows"][ib]["props"].get(q["num"])
                if va and vb and va["v"] is not None:
                    total += 1
                    agree += _close(va["v"], va["d"], _float(vb["v"]))
            return agree, total

        # Same property, another compound, same numbers: the reference changed.
        moved: set[int] = set()
        for p in pa:
            if p["num"] in out or p["compound"] is None:
                continue
            for j in free:
                if _key(pb[j]["name"]) != _key(p["name"]):
                    continue
                agree, total = agreement(p, pb[j])
                if total and 2 * agree >= total:
                    out[p["num"]] = (pb[j], None, False)
                    free.remove(j)
                    moved.add(p["num"])
                    break
        # Then by values: a renamed property keeps its numbers.
        for p in pa:
            if p["num"] in out or not free:
                continue
            best, best_n = None, 0
            for j in free:
                q = pb[j]
                agree = 0
                for ia, ib in rmap.items():
                    va = d["rows"][ia]["props"].get(p["num"])
                    vb = e["rows"][ib]["props"].get(q["num"])
                    if va and vb and va["v"] is not None and _close(va["v"], va["d"], _float(vb["v"])):
                        agree += 1
                if agree > best_n:
                    best, best_n = j, agree
            if best is not None:
                out[p["num"]] = (pb[best], None, True)
                free.remove(best)

        x = f"{_POM}/Property"
        for p in pa:
            label = f"ds{n}:{p['name']}[{self.ckey(p['compound'], 'a')}]"
            pc = p["group"] or pclass
            namex = f"{x}/Property-MethodID/PropertyGroup/{p['group']}/ePropName"
            if p["num"] not in out:
                self.emit("core", "property", namex, "missing", label, p["name"], None, n, pc, note)
                if p["method"]:
                    self.emit("context", "method", f"{x}/Property-MethodID/PropertyGroup/{p['group']}/{p['method_tag']}",
                              "missing", label, p["method"], None, n, pc, note)
                self.leaves("context", "prop_info", p["info"] + p["method_leaves"], [], label, n, pc,
                            missing_note=note)
                self.leaves("context", "unc_decl", p["decls"], [], label, n, pc, missing_note=note)
                continue
            q, factor, relabelled = out[p["num"]]
            self.emit("core", "property", namex, "ok", label, p["name"], q["name"], n, pc)
            if relabelled:
                self.emit("core", "property_name", namex, "changed", label, p["name"], q["name"], n, pc)
            if p["num"] in moved:
                self.emit("core", "property_compound", f"{x}/Property-MethodID/RegNum/nOrgNum",
                          "missing" if q["compound"] is None else "changed",
                          label, self.ckey(p["compound"], "a"),
                          self.ckey(q["compound"], "b"), n, pc)
            mx = f"{x}/Property-MethodID/PropertyGroup/{p['group']}/{p['method_tag'] or 'sMethodName'}"
            if p["method"] or q["method"]:
                st = ("ok" if p["method"] == q["method"] else
                      "missing" if q["method"] is None else
                      "extra" if p["method"] is None else "changed")
                self.emit("context", "method", mx, st, label, p["method"], q["method"], n, pc)
            self._phase_fact("prop_phase", f"{x}/PropPhaseID/ePropPhase", p["phases"], q["phases"], label, n, pc)
            self.leaves("context", "presentation",
                        [(f"{x}/ePresentation", p["presentation"])] if p["presentation"] else [],
                        [(f"{x}/ePresentation", q["presentation"])] if q["presentation"] else [],
                        label, n, pc)
            self._solvent_fact(f"{x}/Solvent/RegNum/nOrgNum", p["solvent"], q["solvent"], label, n, pc)
            self.leaves("context", "prop_info", p["info"] + p["method_leaves"],
                        q["info"] + q["method_leaves"], label, n, pc)
            self.leaves("context", "unc_decl", p["decls"], q["decls"], label, n, pc, numeric=True)
        for j in free:
            q = pb[j]
            label = f"ds{n}:{q['name']}[{self.ckey(q['compound'], 'b')}]"
            self.emit("core", "property", f"{x}/Property-MethodID/PropertyGroup/{q['group']}/ePropName",
                      "extra", label, None, q["name"], n, q["group"] or pclass)
        return out

    # -- values -------------------------------------------------------------------

    def _number(self, kind: str, x: str, label: str, t0: Optional[str], d0: Optional[int],
                v1: Optional[float], t1: Optional[str], d1: Optional[int], n: int, pclass: str,
                note: str = "", digits_x: Optional[str] = None) -> None:
        if t0 is None:
            return
        if v1 is None and t1 is None:
            self.emit("core", kind, x, "missing", label, t0, None, n, pclass, note)
            if d0 is not None and digits_x:
                self.emit("context", "digits", digits_x, "missing", label, str(d0), None, n, pclass, note)
            return
        ok = _close(t0, d0, v1)
        self.emit("core", kind, x, "ok" if ok else "changed", label, t0, t1, n, pclass)
        if d0 is not None and digits_x:
            st = "ok" if d1 == d0 else ("missing" if d1 is None else "changed")
            self.emit("context", "digits", digits_x, st, label, str(d0),
                      None if d1 is None else str(d1), n, pclass)

    def state_values(self, d: dict, e: dict, smap: dict, rmap: dict, n: int, pclass: str,
                     note: str) -> None:
        sa, sb = d["states"], e["states"]
        for i, s in enumerate(sa):
            label = f"ds{n}:{s['name']}[{self.ckey(s['compound'], 'a')}]"
            t = sb[smap[i][0]] if i in smap else None
            factor = smap[i][1] if i in smap else None
            relabel = smap[i][2] if i in smap else False
            if s["kind"] == "con":
                x = f"{_POM}/Constraint/nConstraintValue"
                if t is None:
                    self._number("state_value", x, label, s["value"], s["digits"], None, None,
                                 None, n, pclass, note or "state_unaligned",
                                 f"{_POM}/Constraint/nConstrDigits")
                    continue
                if t["kind"] == "con":
                    v1 = _scaled(_float(t["value"]), factor, s["value"], s["digits"], t["value"], relabel)
                    self._number("state_value", x, label, s["value"], s["digits"], v1,
                                 t["value"], t["digits"], n, pclass,
                                 digits_x=f"{_POM}/Constraint/nConstrDigits")
                else:
                    vals = [
                        (e["rows"][j]["vars"].get(t["num"]) or {}).get("v") for j in rmap.values()
                    ]
                    vals = [v for v in vals if v is not None]
                    if not vals:
                        self._number("state_value", x, label, s["value"], s["digits"], None, None,
                                     None, n, pclass, "no_row")
                        continue
                    bad = [v for v in vals if not _close(s["value"], s["digits"],
                                                         _scaled(_float(v), factor, s["value"], s["digits"], v, relabel))]
                    v1 = vals[0] if not bad else bad[0]
                    self._number("state_value", x, label, s["value"], s["digits"],
                                 _scaled(_float(v1), factor, s["value"], s["digits"], v1, relabel),
                                 v1, None, n, pclass)
                self.leaves("context", "value_unc", [], [], label, n, pclass)
                continue
            # a variable: one value per row
            x = f"{_POM}/NumValues/VariableValue/nVarValue"
            dx = f"{_POM}/NumValues/VariableValue/nVarDigits"
            for ia, ra in enumerate(d["rows"]):
                a = ra["vars"].get(s["num"])
                if a is None:
                    continue
                rlabel = f"{label}#{ia + 1}"
                ib = rmap.get(ia)
                if t is None or ib is None:
                    nt = note or ("row_unaligned" if ib is None else "state_unaligned")
                    self._number("state_value", x, rlabel, a["v"], a["d"], None, None, None, n,
                                 pclass, nt, dx)
                    self.leaves("context", "value_unc", a["unc"], [], rlabel, n, pclass,
                                missing_note=nt)
                    continue
                rb = e["rows"][ib]
                if t["kind"] == "con":
                    t1, d1, unc1 = t["value"], t["digits"], []
                else:
                    b = rb["vars"].get(t["num"]) or {}
                    t1, d1, unc1 = b.get("v"), b.get("d"), b.get("unc", [])
                v1 = _scaled(_float(t1), factor, a["v"], a["d"], t1, relabel)
                self._number("state_value", x, rlabel, a["v"], a["d"], v1, t1, d1, n, pclass,
                             digits_x=dx)
                self.leaves("context", "value_unc", a["unc"], unc1, rlabel, n, pclass, numeric=True)
        # values of states only the second file has
        for j, t in enumerate(sb):
            if j in {v[0] for v in smap.values()}:
                continue
            label = f"ds{n}:{t['name']}[{self.ckey(t['compound'], 'b')}]"
            if t["kind"] == "con":
                self.emit("core", "state_value", f"{_POM}/Constraint/nConstraintValue", "extra",
                          label, None, t["value"], n, pclass)
            else:
                for ib in sorted(set(rmap.values())):
                    b = e["rows"][ib]["vars"].get(t["num"])
                    if b is not None:
                        self.emit("core", "state_value", f"{_POM}/NumValues/VariableValue/nVarValue",
                                  "extra", label, None, b["v"], n, pclass)

    def prop_values(self, d: dict, e: dict, pmap: dict, rmap: dict, n: int, pclass: str,
                    note: str) -> None:
        x = f"{_POM}/NumValues/PropertyValue"
        for p in d["props"]:
            label = f"ds{n}:{p['name']}[{self.ckey(p['compound'], 'a')}]"
            pc = p["group"] or pclass
            q, factor, relabel = pmap.get(p["num"], (None, None, False))
            for ia, ra in enumerate(d["rows"]):
                a = ra["props"].get(p["num"])
                if a is None:
                    continue
                rlabel = f"{label}#{ia + 1}"
                ib = rmap.get(ia)
                b = None
                if q is not None and ib is not None:
                    b = e["rows"][ib]["props"].get(q["num"])
                nt = note or ("row_unaligned" if ib is None else "property_unaligned" if q is None else "")
                if a["limit"] is not None:
                    tag, t0, d0 = a["limit"]
                    blim = b["limit"] if b else None
                    t1 = blim[1] if blim and blim[0] == tag else None
                    self._number("prop_limit", f"{x}/PropLimit/{tag}", rlabel, t0, d0,
                                 _float(t1), t1, blim[2] if blim else None, n, pc, nt,
                                 f"{x}/PropLimit/nPropLimitDigits")
                else:
                    t1 = b["v"] if b else None
                    v1 = _scaled(_float(t1), factor, a["v"], a["d"], t1, relabel)
                    self._number("prop_value", f"{x}/nPropValue", rlabel, a["v"], a["d"], v1,
                                 t1, b["d"] if b else None, n, pc, nt, f"{x}/nPropDigits")
                self.leaves("context", "value_unc", a["unc"], b["unc"] if b else [], rlabel, n,
                            pc, numeric=True, missing_note=nt)
        mapped = {id(v[0]) for v in pmap.values()}
        for q in e["props"]:
            label = f"ds{n}:{q['name']}[{self.ckey(q['compound'], 'b')}]"
            unmatched_rows = set(range(len(e["rows"]))) - set(rmap.values())
            for ib, rb in enumerate(e["rows"]):
                if id(q) in mapped and ib not in unmatched_rows:
                    continue
                b = rb["props"].get(q["num"])
                if b is not None and b["v"] is not None:
                    self.emit("core", "prop_value", f"{x}/nPropValue", "extra", label, None,
                              b["v"], n, q["group"] or pclass)


def _scaled(v1: Optional[float], factor: Optional[float], t0: Optional[str], d0: Optional[int],
            t1: Optional[str], relabelled: bool) -> Optional[float]:
    """Second-file value in the first file's unit.

    A relabelled unit with an unchanged number (the label changed, the value
    did not follow) is compared raw: the loss is the unit, reported once on
    the name, not on every value.
    """
    if v1 is None or factor is None:
        return v1
    if relabelled and _close(t0, d0, v1):
        return v1
    return v1 * factor


def _factor(name0: Optional[str], name1: Optional[str]) -> Optional[float]:
    """Factor taking a value in name1's unit to name0's unit (``None`` = same/unknown)."""
    u0, u1 = _unit(name0), _unit(name1)
    if u0 == u1 or u0 not in _UNIT_FACTOR or u1 not in _UNIT_FACTOR:
        return None
    return _UNIT_FACTOR[u1] / _UNIT_FACTOR[u0]


_COMPOSITION_CATS = ("eComponentComposition", "eSolventComposition")

_ID_FIELDS = (
    ("inchikey", "Compound/sStandardInChIKey"),
    ("inchi", "Compound/sStandardInChI"),
    ("name", "Compound/sCommonName"),
    ("formula", "Compound/sFormulaMolec"),
)


def _norm_text(path: str, text: str) -> str:
    """Text as compared. A DOI is case-insensitive and the same in URL form."""
    if path.endswith("/sDOI"):
        t = text.strip().lower()
        for marker in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/",
                       "http://dx.doi.org/", "doi:"):
            if t.startswith(marker):
                t = t[len(marker):]
        return t
    return text


def _sx(s: dict) -> str:
    return f"{_POM}/{'Variable' if s['kind'] == 'var' else 'Constraint'}"


def _type_path(s: dict) -> str:
    if s["kind"] == "var":
        return f"VariableID/VariableType/{s['category']}"
    return f"ConstraintID/ConstraintType/{s['category']}"


def _pclass(d: dict) -> str:
    groups = [p["group"] for p in d["props"] if p["group"]]
    return groups[0] if groups else "-"


def _value_bag(d: dict) -> Counter:
    """Every number a dataset prints (rows and constraints), to 6 digits."""
    bag: Counter = Counter()
    for s in d["states"]:
        v = _float(s["value"])
        if v is not None:
            bag[_r6(v)] += 1
    for r in d["rows"]:
        for x in (*r["props"].values(), *r["vars"].values()):
            v = _float(x["v"])
            if v is not None:
                bag[_r6(v)] += 1
    return bag


def _r6(v: float) -> float:
    return float(f"{v:.6g}")


def _row_sigs(d: dict) -> list[tuple[Optional[float], frozenset]]:
    """Per row: (first property value, every non-zero number of the row)."""
    consts = [_float(s["value"]) for s in d["states"] if s["kind"] == "con"]
    consts = [_r6(v) for v in consts if v]
    out = []
    for r in d["rows"]:
        nums = set(consts)
        first = None
        for p in r["props"].values():
            v = _float(p["v"])
            if v:
                nums.add(_r6(v))
                first = first if first is not None else _r6(v)
        for v in r["vars"].values():
            x = _float(v["v"])
            if x:
                nums.add(_r6(x))
        out.append((first, frozenset(nums)))
    return out


def _row_index(d: dict) -> dict[Optional[float], list[frozenset]]:
    index: dict[Optional[float], list[frozenset]] = defaultdict(list)
    for r in d["rows"]:
        nums: set[float] = set()
        for p in r["props"].values():
            v = _float(p["v"])
            if v:
                nums.add(_r6(v))
        for v in r["vars"].values():
            x = _float(v["v"])
            if x:
                nums.add(_r6(x))
        consts = [_float(s["value"]) for s in d["states"] if s["kind"] == "con"]
        nums |= {_r6(v) for v in consts if v}
        sig = frozenset(nums)
        for v in nums:
            index[v].append(sig)
    return index


def _rows_contained(sigs: list[tuple[Optional[float], frozenset]],
                    index: dict[Optional[float], list[frozenset]]) -> int:
    n = 0
    for first, nums in sigs:
        if first is None:
            continue
        if any(nums <= cand for cand in index.get(first, ())):
            n += 1
    return n


def _empty_dataset() -> dict:
    return {"number": None, "components": [], "sample": [], "sample_refs": [], "info": [], "props": [],
            "states": [], "rows": []}


def diff(a: dict, b: dict) -> list[Outcome]:
    """Compare two readings (:func:`read`): the first is the reference."""
    d = _Diff(a, b)
    d.leaves("bib", "citation", a["citation"], b["citation"])
    d.compounds()
    d.datasets()
    d.leaves("core", "other_data", a.get("other", []), b.get("other", []))
    return d.out


def facts(reading: dict) -> list[tuple[str, str, str, Any]]:
    """A reading as ``(level, kind, key, value)`` tuples — the fact list of one file."""
    out: list[tuple[str, str, str, Any]] = []
    for p, t in reading["citation"]:
        out.append(("bib", "citation", p, t))
    labels = {}
    for c in reading["compounds"]:
        label = c.get("inchikey") or c.get("name") or c.get("formula") or f"org{c['org']}"
        labels[c["org"]] = label
        out.append(("core", "compound", label, label))
        for f, x in _ID_FIELDS:
            if c.get(f):
                out.append(("core", "compound_id", f"{label}:{x}", c[f]))
        out += [("context", "compound_info", f"{label}:{p}", t) for p, t in c["info"]]
        out += [("context", "sample", f"{label}:{p}", t) for p, t in c["sample"]]
    for ds in reading["datasets"]:
        n = ds["number"]
        for p in ds["props"]:
            out.append(("core", "property", f"ds{n}:{p['num']}", p["name"]))
        for s in ds["states"]:
            out.append(("core", "state", f"ds{n}:{s['kind']}{s['num']}", s["name"]))
            if s["kind"] == "con":
                out.append(("core", "state_value", f"ds{n}:con{s['num']}", s["value"]))
        for i, r in enumerate(ds["rows"], 1):
            for num, v in r["vars"].items():
                out.append(("core", "state_value", f"ds{n}:var{num}#{i}", v["v"]))
            for num, v in r["props"].items():
                out.append(("core", "prop_value", f"ds{n}:prop{num}#{i}", v["v"] or v["limit"]))
    return out


def summarize(outcomes: Iterable[Outcome]) -> Counter:
    """``(level, kind, status) -> count``."""
    return Counter((o.level, o.kind, o.status) for o in outcomes)
