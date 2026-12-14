"""FAIRFluids document → ThermoML 4.0 XML (Project 14).

FAIRFluids is the checking layer in front of ThermoML, so it has to be able to
write ThermoML again. This exporter does that **from document fields only**:
nothing of an original ThermoML file is kept or passed through. Whatever the
document does not hold is not invented either; where the XSD *requires* a
value the document cannot supply, the exporter writes a fixed placeholder and
records it in :attr:`ExportReport.placeholders`, so a round-trip comparison
can count that value as lost rather than as preserved.

Mapping (document → ThermoML)::

    Citation                      -> Citation
    Compound (document order)     -> Compound, nOrgNum = 1, 2, …
    DataSet                       -> PureOrMixtureData (one each)
      output Dimension            -> Property (+ PropPhaseID, method, uncertainty)
      input Dimension, per point  -> Variable + VariableValue
      Condition, same everywhere  -> Constraint
      Condition, differs by series-> Variable (one value per row of the series)
      Composition entry           -> its source basis (sourceBasis/sourceValue)
                                     if recorded, else a mole fraction
      DataPoint                   -> NumValues

ThermoML names carry their unit ("Mass density, kg/m3"), and every name must
come from the XSD's enumerations, so the property and variable names are
found by inverting the ingest vocabulary over the generated name table
(:mod:`.thermoml_names`). That inverse is many-to-one by nature ("Critical
temperature, K" and "Upper consolute temperature, K" are both a temperature);
the exporter prefers the name whose base is the vocabulary's own key, then XSD
order — deterministic, and the collapse shows up as a loss in the round trip.

A water activity has no ThermoML name. It is written the way the archive
states one: the "(Relative) activity" of water, relative to the pure compound.
That needs water among the dataset's components; where it is not (a solvent
whose residual water nobody measured), the property is reported as skipped.

The output is deterministic: the same document gives byte-identical XML.
"""

from __future__ import annotations

import json
import logging
import math
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional, Union
from xml.etree import ElementTree as ET

from fairfluids.core.identity import is_water

from . import thermoml_names as names

logger = logging.getLogger(__name__)

NS = "http://www.iupac.org/namespaces/ThermoML"
VERSION = (4, 0)
#: Environment variable naming the ThermoML XSD used by :func:`validate`.
XSD_ENV = "FAIRFLUIDS_THERMOML_XSD"
DIRECT_VALUE = "Direct value, X"

__all__ = [
    "ExportReport",
    "to_thermoml",
    "write_thermoml",
    "validate",
    "format_number",
    "significant_digits",
    "main",
]


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


@dataclass
class ExportReport:
    """What the export wrote, could not write, and had to make up."""

    #: Document leaf fields ThermoML has no place for, by normalised path
    #: (``dataset.fittedModel.…``). The reverse direction of the loss budget.
    not_representable: Counter = field(default_factory=Counter)
    #: Document content the exporter *could* have a place for but did not
    #: write, as ``(what, reason)`` — exporter limitations.
    skipped: Counter = field(default_factory=Counter)
    #: XSD-required values with no document source: ``xpath -> count``. A
    #: comparison must not credit these as preserved.
    placeholders: Counter = field(default_factory=Counter)
    n_datasets: int = 0
    n_rows: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "not_representable": dict(sorted(self.not_representable.items())),
            "skipped": {f"{w}|{r}": n for (w, r), n in sorted(self.skipped.items())},
            "placeholders": dict(sorted(self.placeholders.items())),
            "n_datasets": self.n_datasets,
            "n_rows": self.n_rows,
        }


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------


def significant_digits(text: str) -> int:
    """Significant digits of a printed number (``"0.0230"`` -> 3, ``"2300"`` -> 4).

    Trailing zeros of an integer are counted: a printed ``2300`` is read as
    four digits, the reading that loses no stated precision.
    """
    mant = text.strip().lower().split("e", 1)[0].lstrip("+-")
    digits = mant.replace(".", "").lstrip("0")
    return max(len(digits), 1)


def format_number(value: float, digits: Optional[int] = None) -> tuple[str, int]:
    """``(text, nDigits)`` for one value.

    With *digits* (``DimensionValue.reportedDigits``) the value is printed to
    that many significant digits, trailing zeros kept. Without, the shortest
    text that reads back as the same float, and its own digit count — the
    document holds no more precision than that.
    """
    if digits is not None and digits > 0:
        text = f"{value:#.{digits}g}"
        mant, _, exp = text.partition("e")
        mant = mant.rstrip(".")
        text = f"{mant}e{exp}" if exp else mant
        return text, digits
    text = repr(float(value))
    if text.endswith(".0"):
        text = text[:-2]
    return text, significant_digits(text)


# ---------------------------------------------------------------------------
# Vocabulary inverse
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Name:
    name: str
    group: str  # PropertyGroup child, or ConstraintVariableType category
    ucum: Optional[str]
    exact: bool  # base name is the vocabulary's own key for the quantity


def _clean_q(value: Any) -> Optional[str]:
    if value is None:
        return None
    value = getattr(value, "value", value)
    return str(value).split("#", 1)[0].strip()


@lru_cache(maxsize=None)
def _name_index() -> tuple[dict[str, list[_Name]], dict[str, list[_Name]]]:
    """``quantity -> [_Name]`` for properties and for variables, XSD order."""
    from fairfluids.ingest.thermoml import vocab

    vlog = logging.getLogger(vocab.__name__)
    level = vlog.level
    vlog.setLevel(logging.ERROR)  # unmapped XSD names are expected here
    try:

        def index(table: dict[str, list[str]]) -> dict[str, list[_Name]]:
            out: dict[str, list[_Name]] = {}
            for group, entries in table.items():
                for name in entries:
                    q = vocab.quantity_for(name)
                    if q is None:
                        continue
                    unit = vocab.unit_for(name, q)
                    exact = vocab._QUANTITY_MAP.get(vocab.base_name(name)) is q and not (
                        name.lower().startswith("solvent:")
                    )
                    out.setdefault(_clean_q(q), []).append(
                        _Name(name, group, unit.ucumCode, exact)
                    )
            return out

        return index(names.PROPERTY_GROUPS), index(names.VARIABLE_CATEGORIES)
    finally:
        vlog.setLevel(level)


@lru_cache(maxsize=None)
def _category_of(name: str) -> Optional[str]:
    for cat, entries in names.VARIABLE_CATEGORIES.items():
        if name in entries:
            return cat
    return None


def _convert(value: float, src: Optional[str], dst: Optional[str]) -> Optional[float]:
    if src == dst or src is None or dst is None:
        return value if src == dst else None
    from fairfluids.core import units

    try:
        return float(units.convert(value, src, dst))
    except Exception:  # noqa: BLE001 — unknown or incompatible: no conversion
        return None


def _pick(cands: list[_Name], ucum: Optional[str]) -> Optional[_Name]:
    """Same unit first; among those the vocabulary's own name; then XSD order."""
    if not cands:
        return None
    same = [c for c in cands if c.ucum == ucum]
    pool = same or [c for c in cands if _convert(1.0, ucum, c.ucum) is not None]
    if not pool:
        return None
    exact = [c for c in pool if c.exact]
    return (exact or pool)[0]


# ThermoML ePhase for each FF Phase the XSD can say.
_PHASE_OUT = {
    "liquid": "Liquid",
    "gas": "Gas",
    "crystallized": "Crystal",
    "solid": "Crystal of unknown type",
    "glassy": "Glass",
    "supercritical": "Fluid (supercritical or subcritical phases)",
}

# sourceBasis -> ThermoML composition name (variable vocabulary).
_SOURCE_NAME = {
    "mole_fraction": "Mole fraction",
    "mass_fraction": "Mass fraction",
    "volume_fraction": "Volume fraction",
    "molality": "Molality, mol/kg",
    "molar_concentration": "Amount concentration (molarity), mol/dm3",
    "mass_concentration": "Ratio of mass of solute to volume of solution, kg/m3",
    "amount_per_solution_mass": "Ratio of amount of solute to mass of solution, mol/kg",
    "solute_per_solution_mass": "Ratio of amount of solute to mass of solution, mol/kg",
    "amount_per_solvent_mass": "Solvent: Ratio of amount of component to mass of solvent, mol/kg",
    "solute_solvent_amount_ratio": "Amount ratio of solute to solvent",
    "solute_solvent_mass_ratio": "Mass ratio of solute to solvent",
    "binary_solvent_amount_ratio": (
        "Solvent: Amount ratio of component to other component of binary solvent"
    ),
    "binary_solvent_mass_ratio": (
        "Solvent: Mass ratio of component to other component of binary solvent"
    ),
    "solvent_mole_fraction": "Solvent: Mole fraction",
    "solvent_mass_fraction": "Solvent: Mass fraction",
    "solvent_volume_fraction": "Solvent: Volume fraction",
    "solvent_molality": "Solvent: Molality, mol/kg",
    "solvent_molar_concentration": "Solvent: Amount concentration (molarity), mol/dm3",
}
# Unit each ThermoML composition name is stated in (UCUM), for sourceUnit conversion.
_SOURCE_UNIT = {
    "Molality, mol/kg": "mol/kg",
    "Solvent: Molality, mol/kg": "mol/kg",
    "Amount concentration (molarity), mol/dm3": "mol/L",
    "Solvent: Amount concentration (molarity), mol/dm3": "mol/L",
    "Ratio of mass of solute to volume of solution, kg/m3": "kg/m3",
    "Ratio of amount of solute to mass of solution, mol/kg": "mol/kg",
    "Solvent: Ratio of amount of component to mass of solvent, mol/kg": "mol/kg",
}
_PAIR_RATIOS = {
    "binary_solvent_amount_ratio": "amount",
    "binary_solvent_mass_ratio": "mass",
    "solute_solvent_amount_ratio": "amount",
    "solute_solvent_mass_ratio": "mass",
}
_COMPOSITION_QUANTITIES = {
    "mole_fraction",
    "mass_fraction",
    "volume_fraction",
    "molality",
    "molar_concentration",
    "mass_concentration",
    "solute_amount_per_solution_mass",
    "amount_ratio_solute_solvent",
    "mass_ratio_solute_solvent",
}


# ---------------------------------------------------------------------------
# Document → "not representable" accounting
# ---------------------------------------------------------------------------

# Document leaf paths the exporter writes (or that are structure: IDs, refs).
# Every other leaf is content ThermoML has no place for.
_CONSUMED = (
    "@",
    "documentID",
    "version",
    "citation.doi",
    "citation.litType",
    "citation.title",
    "citation.author.givenName",
    "citation.author.familyName",
    "citation.publicationYear",
    "citation.pubName",
    "citation.volume",
    "citation.page",
    "citation.url",
    "compound.compoundID",
    "compound.standardInChIKey",
    "compound.standardInChI",
    "compound.smiles",
    "compound.iupacName",
    "compound.commonName",
    "compound.pubChemID",
    "compound.casNumber",
    "compound.molecularFormula",
    "compound.charge",
    "compound.lot.lotID",
    "compound.lot.source",
    "compound.lot.status",
    "compound.lot.step.step",
    "compound.lot.step.purificationMethod",
    "compound.lot.step.purity",
    "compound.lot.step.purityBasis",
    "compound.lot.step.waterMassPercent",
    "compound.lot.step.waterMolePercent",
    "compound.lot.step.halideMassPercent",
    "compound.lot.step.halideMolePercent",
    "compound.lot.step.analysisMethod",
    "sample.sampleID",
    "sample.preparation.sourceLot",
    "dataset.series.sampleID",
    "system.systemID",
    "system.name",
    "system.component.compoundID",
    "stateSpace.stateSpaceID",
    "stateSpace.name",
    "stateSpace.inputParameter.dimensionID",
    "stateSpace.inputParameter.quantity",
    "stateSpace.inputParameter.unit",
    "stateSpace.inputParameter.axisIndex",
    "stateSpace.inputParameter.appliesTo",
    "stateSpace.inputParameter.phase",
    "stateSpace.outputProperty.dimensionID",
    "stateSpace.outputProperty.quantity",
    "stateSpace.outputProperty.unit",
    "stateSpace.outputProperty.axisIndex",
    "stateSpace.outputProperty.appliesTo",
    "stateSpace.outputProperty.phase",
    "stateSpace.outputProperty.methodID",
    "method.methodID",
    "method.type",
    "method.name",
    "dataset.datasetID",
    "dataset.systemID",
    "dataset.stateSpaceID",
    "dataset.methodID",
    "dataset.name",
    "dataset.series.seriesID",
    "dataset.series.condition.conditionID",
    "dataset.series.condition.dimensionID",
    "dataset.series.condition.quantity",
    "dataset.series.condition.value",
    "dataset.series.condition.unit",
    "dataset.series.condition.appliesTo",
    "dataset.series.condition.phase",
    "dataset.series.condition.uncertainty.value",
    "dataset.series.condition.uncertainty.type",
    "dataset.series.condition.uncertainty.coverageFactor",
    "dataset.series.condition.uncertainty.coverageProbability",
    "dataset.series.condition.composition.type",
    "dataset.series.condition.composition.phase",
    "dataset.series.condition.composition.closure",
    "dataset.series.condition.composition.entry.compoundID",
    "dataset.series.condition.composition.entry.value",
    "dataset.series.condition.composition.entry.dimensionID",
    "dataset.series.condition.composition.entry.sourceBasis",
    "dataset.series.condition.composition.entry.sourceValue",
    "dataset.series.condition.composition.entry.sourceUnit",
    "dataset.series.datapoint.datapointID",
    "dataset.series.datapoint.inputValue.dimensionID",
    "dataset.series.datapoint.inputValue.value",
    "dataset.series.datapoint.inputValue.reportedDigits",
    "dataset.series.datapoint.inputValue.uncertainty.value",
    "dataset.series.datapoint.inputValue.uncertainty.type",
    "dataset.series.datapoint.inputValue.uncertainty.coverageFactor",
    "dataset.series.datapoint.inputValue.uncertainty.coverageProbability",
    "dataset.series.datapoint.outputValue.dimensionID",
    "dataset.series.datapoint.outputValue.value",
    "dataset.series.datapoint.outputValue.limitType",
    "dataset.series.datapoint.outputValue.reportedDigits",
    "dataset.series.datapoint.outputValue.uncertainty.value",
    "dataset.series.datapoint.outputValue.uncertainty.type",
    "dataset.series.datapoint.outputValue.uncertainty.coverageFactor",
    "dataset.series.datapoint.outputValue.uncertainty.coverageProbability",
)


def _leaf_paths(obj: Any, prefix: str = "") -> Iterable[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _leaf_paths(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        for v in obj:
            yield from _leaf_paths(v, prefix)
    elif obj is not None:
        yield prefix


def _consumed(path: str) -> bool:
    # JSON-LD keys (@id, @type, @context and everything under it) are form.
    if any(part.startswith("@") for part in path.split(".")):
        return True
    return any(path == c or path.startswith(c + ".") for c in _CONSUMED)


# ---------------------------------------------------------------------------
# Exporter
# ---------------------------------------------------------------------------


def _t(tag: str) -> str:
    return f"{{{NS}}}{tag}"


def _sub(parent: ET.Element, tag: str, text: Any = None) -> ET.Element:
    el = ET.SubElement(parent, _t(tag))
    if text is not None:
        el.text = str(text)
    return el


def _reg(parent: ET.Element, org: int) -> None:
    _sub(_sub(parent, "RegNum"), "nOrgNum", org)


def _as_dict(doc: Any) -> dict[str, Any]:
    if isinstance(doc, (str, Path)):
        return json.loads(Path(doc).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        return doc
    return doc.model_dump(mode="json", by_alias=True, exclude_none=True)


def _ucum(unit: Any) -> Optional[str]:
    if isinstance(unit, dict):
        return unit.get("ucumCode")
    return None


class _VarSpec:
    """One ThermoML Variable or Constraint being assembled for a dataset."""

    def __init__(self, name: str, org: Optional[int], phase: Optional[str]):
        self.name = name
        self.standard_state: Optional[str] = None
        self.org = org
        self.phase = phase
        self.factor_from: Optional[str] = None  # doc unit, when converting

    @property
    def key(self) -> tuple:
        return (self.name, self.org, self.phase)


class _Exporter:
    def __init__(self, doc: dict[str, Any]):
        self.doc = doc
        self.report = ExportReport()
        self.org: dict[str, int] = {}
        self.compounds: dict[str, dict] = {}
        for i, c in enumerate(doc.get("compound") or [], 1):
            self.org[c["compoundID"]] = i
            self.compounds[c["compoundID"]] = c
        self.systems = {s["systemID"]: s for s in doc.get("system") or []}
        self.spaces = {s["stateSpaceID"]: s for s in doc.get("stateSpace") or []}
        self.methods = {m["methodID"]: m for m in doc.get("method") or []}
        # lotID -> (compoundID, nSampleNm): a lot's number is its position
        # under its compound, so the numbering is the document's own.
        self.lots: dict[str, tuple[str, int]] = {}
        for c in doc.get("compound") or []:
            for n, lot in enumerate(c.get("lot") or [], 1):
                self.lots[lot["lotID"]] = (c["compoundID"], n)
        self.samples = {s["sampleID"]: s for s in doc.get("sample") or []}
        # nOrgNum of water in the dataset being written, if it is a component.
        self.water_org: Optional[int] = None

    # -- top level ----------------------------------------------------------

    def build(self) -> ET.Element:
        for path in _leaf_paths(self.doc):
            if not _consumed(path):
                self.report.not_representable[path] += 1
        root = ET.Element(_t("DataReport"))
        ver = _sub(root, "Version")
        _sub(ver, "nVersionMajor", VERSION[0])
        _sub(ver, "nVersionMinor", VERSION[1])
        self._citation(root)
        for c in self.doc.get("compound") or []:
            self._compound(root, c)
        n = 0
        for ds in self.doc.get("dataset") or []:
            if self._dataset(root, ds, n + 1):
                n += 1
        self.report.n_datasets = n
        return root

    def _citation(self, root: ET.Element) -> None:
        cit = _sub(root, "Citation")
        c = self.doc.get("citation") or {}
        lit = c.get("litType")
        if lit:
            if lit in names.LIT_TYPES:
                _sub(cit, "eType", lit)
            else:
                self.report.skipped[("citation.litType", "no_thermoml_type")] += 1
        for a in c.get("author") or []:
            fam, giv = a.get("familyName"), a.get("givenName")
            text = f"{fam}, {giv}" if fam and giv else (fam or giv)
            if text:
                _sub(cit, "sAuthor", text)
        if c.get("pubName"):
            _sub(cit, "sPubName", c["pubName"])
        year = c.get("publicationYear")
        if year:
            if re.fullmatch(r"-?\d{4,}", str(year).strip()):
                _sub(cit, "yrPubYr", str(year).strip())
            else:
                self.report.skipped[("citation.publicationYear", "not_a_gYear")] += 1
        if c.get("title"):
            _sub(cit, "sTitle", c["title"])
        if c.get("doi"):
            _sub(cit, "sDOI", c["doi"])
        if c.get("url"):
            _sub(cit, "urlCit", c["url"])
        if c.get("volume"):
            _sub(cit, "sVol", c["volume"])
        if c.get("page"):
            _sub(cit, "sPage", c["page"])

    def _compound(self, root: ET.Element, c: dict) -> None:
        el = _sub(root, "Compound")
        reg = _sub(el, "RegNum")
        cas = c.get("casNumber")
        if cas:
            digits = str(cas).replace("-", "").strip()
            if digits.isdigit():
                _sub(reg, "nCASRNum", int(digits))
            else:
                self.report.skipped[("compound.casNumber", "not_a_cas_number")] += 1
        _sub(reg, "nOrgNum", self.org[c["compoundID"]])
        if c.get("pubChemID") is not None:
            _sub(el, "nPubChemID", c["pubChemID"])
        if c.get("standardInChI"):
            _sub(el, "sStandardInChI", c["standardInChI"])
        if c.get("standardInChIKey"):
            _sub(el, "sStandardInChIKey", c["standardInChIKey"])
        if c.get("iupacName"):
            _sub(el, "sIUPACName", c["iupacName"])
        if c.get("commonName"):
            _sub(el, "sCommonName", c["commonName"])
        if c.get("molecularFormula"):
            _sub(el, "sFormulaMolec", c["molecularFormula"])
        if c.get("smiles"):
            _sub(el, "sSmiles", c["smiles"])
        if c.get("charge") is not None:
            _sub(_sub(el, "ion"), "nCharge", int(c["charge"]))
        for n, lot in enumerate(c.get("lot") or [], 1):
            self._lot(el, lot, n)

    def _lot(self, compound_el: ET.Element, lot: dict, number: int) -> None:
        """``ChemicalLot`` -> ``Compound/Sample`` with its purity stages."""
        from fairfluids.ingest.thermoml import vocab

        el = _sub(compound_el, "Sample")
        _sub(el, "nSampleNm", number)
        source = _clean_q(lot.get("source"))
        if source:
            out = {v.value: k for k, v in vocab.SAMPLE_SOURCE.items()}.get(source)
            if out in names.SAMPLE_SOURCES:
                _sub(el, "eSource", out)
            else:
                self.report.skipped[("compound.lot.source", f"no_thermoml_source:{source}")] += 1
        status = _clean_q(lot.get("status"))
        if status:
            out = {v.value: k for k, v in vocab.SAMPLE_STATUS.items()}.get(status)
            if out in names.SAMPLE_STATUSES:
                _sub(el, "eStatus", out)
            else:
                self.report.skipped[("compound.lot.status", f"no_thermoml_status:{status}")] += 1
        for i, step in enumerate(lot.get("step") or [], 1):
            self._purity(el, step, i)

    def _purity(self, sample_el: ET.Element, step: dict, index: int) -> None:
        pur = _sub(sample_el, "purity")
        _sub(pur, "nStep", step.get("step") if step.get("step") is not None else index)
        methods = step.get("purificationMethod") or []
        for m in methods:
            if m in names.PURIF_METHODS:
                _sub(pur, "ePurifMethod", m)
        for m in methods:
            if m not in names.PURIF_METHODS:
                _sub(pur, "sPurifMethod", m)
        tag = {
            "mole_fraction": "nPurityMol",
            "mass_fraction": "nPurityMass",
            "volume_fraction": "nPurityVol",
        }
        values: dict[str, Any] = {}
        if step.get("purity") is not None:
            basis = _clean_q(step.get("purityBasis"))
            values[tag.get(basis, "nUnknownPerCent") if basis else "nUnknownPerCent"] = step["purity"]
            if basis and basis not in tag:
                self.report.skipped[("compound.lot.step.purityBasis", f"no_thermoml_basis:{basis}")] += 1
        values["nWaterMassPerCent"] = step.get("waterMassPercent")
        values["nWaterMolPerCent"] = step.get("waterMolePercent")
        values["nHalideMolPerCent"] = step.get("halideMolePercent")
        values["nHalideMassPerCent"] = step.get("halideMassPercent")
        for xml_tag in (
            "nPurityMol", "nPurityMass", "nPurityVol", "nUnknownPerCent",
            "nWaterMassPerCent", "nWaterMolPerCent", "nHalideMolPerCent", "nHalideMassPerCent",
        ):
            value = values.get(xml_tag)
            if value is None:
                continue
            text, digits = format_number(float(value))
            _sub(pur, xml_tag, text)
            _sub(pur, f"{xml_tag}Digits", digits)
        anal = step.get("analysisMethod") or []
        for m in anal:
            if m in names.PURITY_ANAL_METHODS:
                _sub(pur, "eAnalMeth", m)
        for m in anal:
            if m not in names.PURITY_ANAL_METHODS:
                _sub(pur, "sAnalMeth", m)

    def _component_lots(self, ds: dict, compound_id: str) -> list[int]:
        """The ``nSampleNm`` values the dataset's series used for one compound,
        in first-use order, from ``Series.sampleID`` -> ``Preparation.sourceLot``."""
        numbers: list[int] = []
        for s in ds.get("series") or []:
            sample = self.samples.get(s.get("sampleID")) or {}
            for lot_id in (sample.get("preparation") or {}).get("sourceLot") or []:
                cid, n = self.lots.get(lot_id, (None, None))
                if cid == compound_id and n not in numbers:
                    numbers.append(n)
        return numbers

    # -- datasets -----------------------------------------------------------

    def _phase(self, phase: Optional[str], what: str) -> Optional[str]:
        if phase is None:
            return None
        out = _PHASE_OUT.get(phase)
        if out is None:
            self.report.skipped[(what, f"no_thermoml_phase:{phase}")] += 1
        return out

    def _dataset(self, root: ET.Element, ds: dict, number: int) -> bool:
        system = self.systems.get(ds.get("systemID"), {})
        comp_ids = [
            c["compoundID"]
            for c in system.get("component") or []
            if c.get("compoundID") in self.org
        ]
        comps = [self.org[cid] for cid in comp_ids]
        self.water_org = next(
            (self.org[cid] for cid in comp_ids if is_water(self.compounds[cid])), None
        )
        space = self.spaces.get(ds.get("stateSpaceID"), {})
        series = ds.get("series") or []
        if not comps:
            self.report.skipped[("dataset", "no_components")] += 1
            return False

        props = self._properties(ds, space)
        if not props:
            self.report.skipped[("dataset", "no_exportable_property")] += 1
            return False

        # Input axes the composition entries bind to are written from the
        # entries (in their source basis), not as dimensions.
        comp_dims = {
            e.get("dimensionID")
            for s in series
            for cond in s.get("condition") or []
            for e in ((cond.get("composition") or {}).get("entry") or [])
            if e.get("dimensionID")
        }
        inputs = sorted(
            (d for d in space.get("inputParameter") or [] if d["dimensionID"] not in comp_dims),
            key=lambda d: (d.get("axisIndex", 0), d["dimensionID"]),
        )
        point_dims = {
            v["dimensionID"]
            for s in series
            for p in s.get("datapoint") or []
            for v in p.get("inputValue") or []
        }
        var_dims: list[tuple[dict, _VarSpec]] = []
        for d in inputs:
            if d["dimensionID"] not in point_dims:
                continue
            spec = self._spec_for_dim(d, "input")
            if spec is not None:
                var_dims.append((d, spec))

        # Series-level terms: (spec, value, digits, uncertainty) per series.
        per_series: list[OrderedDict] = []
        for s in series:
            terms: OrderedDict = OrderedDict()
            for cond in s.get("condition") or []:
                for spec, value, unc in self._condition_terms(cond, space):
                    if spec.key in terms:
                        self.report.skipped[("condition", "duplicate_term")] += 1
                        continue
                    terms[spec.key] = (spec, value, unc)
            per_series.append(terms)
        # A term with one value in every series is a Constraint; otherwise it
        # varies by series and becomes a Variable.
        keys: list[tuple] = []
        for terms in per_series:
            for k in terms:
                if k not in keys:
                    keys.append(k)
        constraints, series_vars = [], []
        for k in keys:
            vals = [terms.get(k) for terms in per_series]
            if all(v is not None for v in vals) and len({v[1] for v in vals}) == 1:
                constraints.append(vals[0])
            else:
                series_vars.append(k)

        rows: list[tuple[int, dict]] = []  # (series index, datapoint)
        for si, s in enumerate(series):
            for p in s.get("datapoint") or []:
                rows.append((si, p))

        pom = _sub(root, "PureOrMixtureData")
        _sub(pom, "nPureOrMixtureDataNumber", number)
        for cid in comp_ids:
            comp_el = _sub(pom, "Component")
            _reg(comp_el, self.org[cid])
            lots = self._component_lots(ds, cid)
            if lots:
                # ThermoML names one lot per component and dataset; series that
                # used different lots of one compound cannot all be stated.
                _sub(comp_el, "nSampleNm", lots[0])
                if len(lots) > 1:
                    self.report.skipped[("dataset.component", "series_use_different_lots")] += 1
        purpose = (ds.get("name") or "").strip()
        match = [p for p in names.EXP_PURPOSES if p.lower() == purpose.lower()]
        if match:
            _sub(pom, "eExpPurpose", match[0])

        # Properties (+ their uncertainty declarations).
        prop_unc: dict[str, dict[tuple, int]] = {}
        for i, (dim, spec, method, phase) in enumerate(props, 1):
            prop_unc[dim["dimensionID"]] = self._property(
                pom, i, dim, spec, method, phase, rows
            )

        # PhaseID (required, ≥ 1): the phases the dataset names.
        phases: list[str] = []
        for _, _, _, phase in props:
            if phase and phase not in phases:
                phases.append(phase)
        for d in inputs:
            ph = _PHASE_OUT.get(d.get("phase"))
            if ph and ph not in phases:
                phases.append(ph)
        for terms in per_series:
            for spec, _, _ in terms.values():
                if spec.phase and spec.phase not in phases:
                    phases.append(spec.phase)
        if not phases:
            phases = ["Liquid"]
            self.report.placeholders["PureOrMixtureData/PhaseID/ePhase"] += 1
        for ph in phases:
            _sub(_sub(pom, "PhaseID"), "ePhase", ph)

        for n, (spec, value, unc) in enumerate(constraints, 1):
            self._constraint(pom, n, spec, value, unc)

        # Variables: per-point dimensions, then series-level terms.
        variables: list[tuple[str, Any]] = [("dim", vd) for vd in var_dims]
        variables += [("series", k) for k in series_vars]
        var_unc: dict[int, dict[tuple, int]] = {}
        for n, (kind, item) in enumerate(variables, 1):
            if kind == "dim":
                d, spec = item
                uncs = [
                    v.get("uncertainty")
                    for _, p in rows
                    for v in p.get("inputValue") or []
                    if v["dimensionID"] == d["dimensionID"] and v.get("uncertainty")
                ]
            else:
                spec = next(t[item][0] for t in per_series if item in t)
                uncs = [t[item][2] for t in per_series if item in t and t[item][2]]
            var_unc[n] = self._variable(pom, n, spec, uncs)

        prop_numbers = {dim["dimensionID"]: i for i, (dim, *_r) in enumerate(props, 1)}
        prop_specs = {dim["dimensionID"]: spec for dim, spec, _m, _p in props}
        written = 0
        for si, p in rows:
            outs = [
                v for v in p.get("outputValue") or [] if v["dimensionID"] in prop_numbers
            ]
            if not outs:
                self.report.skipped[("datapoint", "no_exportable_output")] += 1
                continue
            nv = ET.Element(_t("NumValues"))
            ins = {v["dimensionID"]: v for v in p.get("inputValue") or []}
            for n, (kind, item) in enumerate(variables, 1):
                if kind == "dim":
                    d, spec = item
                    v = ins.get(d["dimensionID"])
                    if v is None:
                        continue
                    value = self._in_unit(v["value"], spec)
                    if value is None:
                        continue
                    self._var_value(nv, n, value, v.get("reportedDigits"),
                                    v.get("uncertainty"), var_unc[n], spec)
                else:
                    term = per_series[si].get(item)
                    if term is None:
                        continue
                    spec, value, unc = term
                    self._var_value(nv, n, value, None, unc, var_unc[n], spec)
            for v in sorted(outs, key=lambda v: prop_numbers[v["dimensionID"]]):
                self._prop_value(nv, prop_numbers[v["dimensionID"]], v,
                                 prop_specs[v["dimensionID"]],
                                 prop_unc[v["dimensionID"]])
            if len(nv):
                pom.append(nv)
                written += 1
        self.report.n_rows += written
        return True

    # -- properties ---------------------------------------------------------

    def _spec_for_dim(self, d: dict, role: str) -> Optional[_VarSpec]:
        q = _clean_q(d.get("quantity"))
        ucum = _ucum(d.get("unit"))
        # ThermoML has no name for a water activity: it is the activity of
        # water, relative to the pure compound.
        of_water = q == "water_activity"
        if of_water:
            if self.water_org is None:
                self.report.skipped[(f"{role}Dimension", "water_not_a_component")] += 1
                return None
            q = "activity"
        props_idx, vars_idx = _name_index()
        idx = props_idx if role == "output" else vars_idx
        cand = _pick(idx.get(q, []), ucum)
        if cand is None:
            self.report.skipped[(f"{role}Dimension", f"no_thermoml_name:{q}")] += 1
            return None
        org = self.org.get(d.get("appliesTo")) if d.get("appliesTo") else None
        if of_water:
            org = self.water_org
        phase = self._phase(d.get("phase"), f"{role}Dimension.phase")
        spec = _VarSpec(cand.name, org, phase)
        if of_water:
            spec.standard_state = "Pure compound"
        spec.group = cand.group  # type: ignore[attr-defined]
        if cand.ucum != ucum:
            spec.factor_from = ucum
            spec.factor_to = cand.ucum  # type: ignore[attr-defined]
        return spec

    def _in_unit(self, value: float, spec: _VarSpec) -> Optional[float]:
        if spec.factor_from is None:
            return value
        out = _convert(value, spec.factor_from, getattr(spec, "factor_to", None))
        if out is None:
            self.report.skipped[("value", "unit_conversion_failed")] += 1
        return out

    def _properties(self, ds: dict, space: dict) -> list[tuple[dict, _VarSpec, Optional[dict], Optional[str]]]:
        out = []
        for d in sorted(
            space.get("outputProperty") or [],
            key=lambda d: (d.get("axisIndex", 0), d["dimensionID"]),
        ):
            spec = self._spec_for_dim(d, "output")
            if spec is None:
                continue
            method = self.methods.get(d.get("methodID") or ds.get("methodID"))
            out.append((d, spec, method, spec.phase))
        return out

    def _property(
        self,
        pom: ET.Element,
        number: int,
        dim: dict,
        spec: _VarSpec,
        method: Optional[dict],
        phase: Optional[str],
        rows: list[tuple[int, dict]],
    ) -> dict[tuple, int]:
        prop = _sub(pom, "Property")
        _sub(prop, "nPropNumber", number)
        pmid = _sub(prop, "Property-MethodID")
        grp = _sub(_sub(pmid, "PropertyGroup"), spec.group)  # type: ignore[attr-defined]
        _sub(grp, "ePropName", spec.name)
        mname = (method or {}).get("name")
        if mname and mname in names.GROUP_METHODS.get(spec.group, []):  # type: ignore[attr-defined]
            _sub(grp, "eMethodName", mname)
        elif mname:
            _sub(grp, "sMethodName", mname)
        else:
            # The XSD requires a method; the document names none.
            _sub(grp, "sMethodName", (method or {}).get("type") or "unspecified")
            self.report.placeholders["PureOrMixtureData/Property/Property-MethodID/PropertyGroup/*/sMethodName"] += 1
        if spec.org is not None:
            _reg(pmid, spec.org)
        if phase:
            _sub(_sub(prop, "PropPhaseID"), "ePropPhase", phase)
        _sub(prop, "ePresentation", DIRECT_VALUE)
        if spec.standard_state:
            _sub(prop, "eStandardState", spec.standard_state)

        # Uncertainty declarations: one assessment per distinct statement.
        decls: dict[tuple, int] = {}
        for _, p in rows:
            for v in p.get("outputValue") or []:
                if v["dimensionID"] != dim["dimensionID"] or not v.get("uncertainty"):
                    continue
                key = self._unc_key(v["uncertainty"])
                if key is not None and key not in decls:
                    decls[key] = len(decls) + 1
        for key, n in decls.items():
            kind, k, p_cov = key
            if kind in ("comb_std", "comb_exp"):
                cu = _sub(prop, "CombinedUncertainty")
                _sub(cu, "nCombUncertAssessNum", n)
                # Required by the XSD; the document keeps no evaluation method.
                _sub(cu, "eCombUncertEvalMethod", names.COMB_UNCERT_EVAL_METHODS[0])
                self.report.placeholders[
                    "PureOrMixtureData/Property/CombinedUncertainty/eCombUncertEvalMethod"
                ] += 1
                if k is not None:
                    _sub(cu, "nCombCoverageFactor", format_number(k)[0])
                if p_cov is not None:
                    _sub(cu, "nCombUncertLevOfConfid", format_number(p_cov * 100.0)[0])
        for key, n in decls.items():
            kind, k, p_cov = key
            if kind in ("std", "exp"):
                pu = _sub(prop, "PropUncertainty")
                _sub(pu, "nUncertAssessNum", n)
                if k is not None:
                    _sub(pu, "nCoverageFactor", format_number(k)[0])
                if p_cov is not None:
                    _sub(pu, "nUncertLevOfConfid", format_number(p_cov * 100.0)[0])
        return decls

    def _unc_key(self, u: dict) -> Optional[tuple]:
        """``(kind, coverage factor, coverage probability)`` of an Uncertainty."""
        if u.get("value") is None:
            self.report.skipped[("uncertainty", "no_absolute_value")] += 1
            return None
        t = u.get("type")
        k, p = u.get("coverageFactor"), u.get("coverageProbability")
        if t == "combined_standard_uncertainty":
            return ("comb_std", None, None)
        if t in ("confidence_interval", "expanded_uncertainty"):
            return ("comb_exp", k, p)
        if t in ("standard_uncertainty", None):
            return ("std", None, None)
        self.report.skipped[("uncertainty", f"no_thermoml_type:{t}")] += 1
        return None

    def _prop_value(
        self, nv: ET.Element, number: int, v: dict, spec: _VarSpec, decls: dict[tuple, int]
    ) -> None:
        value = self._in_unit(v["value"], spec)
        if value is None or not math.isfinite(value):
            self.report.skipped[("outputValue", "not_finite")] += 1
            return
        pv = _sub(nv, "PropertyValue")
        _sub(pv, "nPropNumber", number)
        text, digits = format_number(value, v.get("reportedDigits"))
        limit = v.get("limitType")
        if limit in ("upper_bound", "lower_bound"):
            pl = _sub(pv, "PropLimit")
            tag = "nPropUpperLimitValue" if limit == "upper_bound" else "nPropLowerLimitValue"
            _sub(pl, tag, text)
            _sub(pl, "nPropLimitDigits", digits)
        else:
            _sub(pv, "nPropValue", text)
            _sub(pv, "nPropDigits", digits)
        u = v.get("uncertainty")
        if u:
            key = self._unc_key(u) if u.get("value") is not None else None
            n = decls.get(key) if key else None
            if n is not None:
                uval = self._in_unit(u["value"], spec) if spec.factor_from else u["value"]
                if uval is None:
                    return
                utext = format_number(uval)[0]
                if key[0] in ("comb_std", "comb_exp"):
                    cu = _sub(pv, "CombinedUncertainty")
                    _sub(cu, "nCombUncertAssessNum", n)
                    tag = "nCombStdUncertValue" if key[0] == "comb_std" else "nCombExpandUncertValue"
                    _sub(cu, tag, utext)
                else:
                    pu = _sub(pv, "PropUncertainty")
                    _sub(pu, "nUncertAssessNum", n)
                    tag = "nStdUncertValue" if key[0] == "std" else "nExpandUncertValue"
                    _sub(pu, tag, utext)
        # Element order: CombinedUncertainty before PropUncertainty — one of
        # the two at most is written per value, so order holds.

    # -- variables and constraints -------------------------------------------

    def _condition_terms(
        self, cond: dict, space: dict
    ) -> list[tuple[_VarSpec, float, Optional[dict]]]:
        comp = cond.get("composition")
        if comp is not None:
            return self._composition_terms(comp)
        dim_id = cond.get("dimensionID")
        dim = None
        for d in space.get("inputParameter") or []:
            if d["dimensionID"] == dim_id:
                dim = d
        if dim is None:
            # A scalar composition (molarity …) or another undeclared term:
            # name it from the condition itself.
            dim = {
                "dimensionID": dim_id,
                "quantity": cond.get("quantity"),
                "unit": cond.get("unit"),
                "appliesTo": cond.get("appliesTo"),
                "phase": cond.get("phase"),
            }
        else:
            dim = {**dim, "unit": cond.get("unit") or dim.get("unit")}
            if cond.get("appliesTo"):
                dim["appliesTo"] = cond["appliesTo"]
            if cond.get("phase"):
                dim["phase"] = cond["phase"]
        if cond.get("value") is None:
            self.report.skipped[("condition", "no_value")] += 1
            return []
        spec = self._spec_for_dim(dim, "input")
        if spec is None:
            return []
        value = self._in_unit(cond["value"], spec)
        if value is None:
            return []
        return [(spec, value, cond.get("uncertainty"))]

    def _composition_terms(self, comp: dict) -> list[tuple[_VarSpec, float, Optional[dict]]]:
        entries = comp.get("entry") or []
        phase = self._phase(comp.get("phase"), "composition.phase")
        ctype = comp.get("type") or "mole_fraction"
        out: list[tuple[_VarSpec, float, Optional[dict]]] = []
        # Entries sharing one pair-ratio statement: write it once, for the
        # compound the ratio is *of* (the numerator).
        shared: dict[tuple, list[dict]] = {}
        for e in entries:
            basis = e.get("sourceBasis")
            if basis in _PAIR_RATIOS and e.get("sourceValue") is not None:
                shared.setdefault((basis, e["sourceValue"]), []).append(e)
        done: set[int] = set()
        for e in entries:
            if id(e) in done:
                continue
            cid = e.get("compoundID")
            org = self.org.get(cid)
            if org is None:
                continue
            if e.get("uncertainty"):
                self.report.skipped[("composition.entry.uncertainty", "not_written")] += 1
            basis = e.get("sourceBasis")
            if basis is None or e.get("sourceValue") is None:
                name = _SOURCE_NAME.get(ctype)
                if name is None:
                    self.report.skipped[("composition", f"no_thermoml_name:{ctype}")] += 1
                    continue
                out.append((_VarSpec(name, org, phase), e["value"], None))
                continue
            name = _SOURCE_NAME.get(basis)
            if name is None:
                self.report.skipped[("composition.sourceBasis", f"unknown:{basis}")] += 1
                out.append((_VarSpec(_SOURCE_NAME[ctype], org, phase), e["value"], None))
                continue
            value = e["sourceValue"]
            target = _SOURCE_UNIT.get(name)
            src_unit = _ucum(e.get("sourceUnit"))
            if target and src_unit and src_unit != target:
                conv = _convert(value, src_unit, target)
                if conv is None:
                    self.report.skipped[("composition.sourceUnit", "unit_conversion_failed")] += 1
                    continue
                value = conv
            group = shared.get((basis, e["sourceValue"]))
            if group and len(group) > 1:
                done.update(id(g) for g in group)
                num = self._numerator(basis, e["sourceValue"], group)
                org = self.org.get(num["compoundID"], org)
            out.append((_VarSpec(name, org, phase), value, None))
        return out

    def _numerator(self, basis: str, ratio: float, group: list[dict]) -> dict:
        """The entry a pair ratio is *of*: x_A/x_B (or m_A/m_B) equals the ratio."""
        if len(group) == 2:
            mass = _PAIR_RATIOS[basis] == "mass"
            hits = []
            for a, b in ((group[0], group[1]), (group[1], group[0])):
                xa, xb = a.get("value"), b.get("value")
                if not xa or not xb:
                    continue
                r = xa / xb
                if mass:
                    ma = (self.compounds.get(a["compoundID"]) or {}).get("molecularWeight")
                    mb = (self.compounds.get(b["compoundID"]) or {}).get("molecularWeight")
                    if not ma or not mb:
                        continue
                    r *= ma / mb
                if abs(r - ratio) <= 1e-6 * max(abs(ratio), 1e-300):
                    hits.append(a)
            if len(hits) == 1:
                return hits[0]
        self.report.skipped[("composition.ratio", "numerator_ambiguous")] += 1
        return group[0]

    def _constraint(
        self, pom: ET.Element, n: int, spec: _VarSpec, value: float, unc: Optional[dict]
    ) -> None:
        cat = _category_of(spec.name)
        con = _sub(pom, "Constraint")
        _sub(con, "nConstraintNumber", n)
        cid = _sub(con, "ConstraintID")
        _sub(_sub(cid, "ConstraintType"), cat, spec.name)
        if spec.org is not None:
            _reg(cid, spec.org)
        if spec.phase:
            _sub(_sub(con, "ConstraintPhaseID"), "eConstraintPhase", spec.phase)
        text, digits = format_number(value)
        _sub(con, "nConstraintValue", text)
        _sub(con, "nConstrDigits", digits)
        if unc and unc.get("value") is not None:
            cu = _sub(con, "ConstrUncertainty")
            t = unc.get("type")
            utext = format_number(unc["value"])[0]
            if t in ("expanded_uncertainty", "confidence_interval"):
                if unc.get("coverageFactor") is not None:
                    _sub(cu, "nCoverageFactor", format_number(unc["coverageFactor"])[0])
                _sub(cu, "nExpandUncertValue", utext)
                if unc.get("coverageProbability") is not None:
                    _sub(cu, "nUncertLevOfConfid",
                         format_number(unc["coverageProbability"] * 100.0)[0])
            else:
                _sub(cu, "nStdUncertValue", utext)

    def _variable(
        self, pom: ET.Element, n: int, spec: _VarSpec, uncs: list[dict]
    ) -> dict[tuple, int]:
        cat = _category_of(spec.name)
        var = _sub(pom, "Variable")
        _sub(var, "nVarNumber", n)
        vid = _sub(var, "VariableID")
        _sub(_sub(vid, "VariableType"), cat, spec.name)
        if spec.org is not None:
            _reg(vid, spec.org)
        if spec.phase:
            _sub(_sub(var, "VarPhaseID"), "eVarPhase", spec.phase)
        decls: dict[tuple, int] = {}
        for u in uncs:
            key = self._var_unc_key(u)
            if key is not None and key not in decls:
                decls[key] = len(decls) + 1
        for (_kind, k, p), num in decls.items():
            vu = _sub(var, "VarUncertainty")
            _sub(vu, "nUncertAssessNum", num)
            if k is not None:
                _sub(vu, "nCoverageFactor", format_number(k)[0])
            if p is not None:
                _sub(vu, "nUncertLevOfConfid", format_number(p * 100.0)[0])
        return decls

    def _var_unc_key(self, u: dict) -> Optional[tuple]:
        if u.get("value") is None:
            self.report.skipped[("uncertainty", "no_absolute_value")] += 1
            return None
        t = u.get("type")
        if t in ("standard_uncertainty", "combined_standard_uncertainty", None):
            return ("std", None, None)
        if t in ("expanded_uncertainty", "confidence_interval"):
            return ("exp", u.get("coverageFactor"), u.get("coverageProbability"))
        self.report.skipped[("uncertainty", f"no_thermoml_type:{t}")] += 1
        return None

    def _var_value(
        self,
        nv: ET.Element,
        n: int,
        value: float,
        digits: Optional[int],
        unc: Optional[dict],
        decls: dict[tuple, int],
        spec: _VarSpec,
    ) -> None:
        if not math.isfinite(value):
            self.report.skipped[("inputValue", "not_finite")] += 1
            return
        vv = _sub(nv, "VariableValue")
        _sub(vv, "nVarNumber", n)
        text, d = format_number(value, digits)
        _sub(vv, "nVarValue", text)
        _sub(vv, "nVarDigits", d)
        if unc:
            key = self._var_unc_key(unc)
            num = decls.get(key) if key else None
            if num is not None:
                uval = self._in_unit(unc["value"], spec) if spec.factor_from else unc["value"]
                if uval is None:
                    return
                vu = _sub(vv, "VarUncertainty")
                _sub(vu, "nUncertAssessNum", num)
                tag = "nStdUncertValue" if key[0] == "std" else "nExpandUncertValue"
                _sub(vu, tag, format_number(uval)[0])


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def to_thermoml(doc: Any) -> tuple[bytes, ExportReport]:
    """Serialise *doc* (model, dict or JSON path) as ThermoML 4.0 XML bytes."""
    exporter = _Exporter(_as_dict(doc))
    root = exporter.build()
    ET.register_namespace("", NS)
    ET.indent(root, space=" ")
    body = ET.tostring(root, encoding="unicode")
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"
    return xml.encode("utf-8"), exporter.report


def write_thermoml(doc: Any, path: Union[str, Path]) -> ExportReport:
    xml, report = to_thermoml(doc)
    Path(path).write_bytes(xml)
    return report


def _xsd_path(xsd: Union[str, Path, None]) -> Path:
    import os

    if xsd is None:
        xsd = os.environ.get(XSD_ENV)
    if not xsd:
        raise FileNotFoundError(
            f"no ThermoML XSD given; pass xsd= or set ${XSD_ENV} to the ThermoML.xsd path"
        )
    return Path(xsd)


@lru_cache(maxsize=4)
def _lxml_schema(path: str) -> Any:
    from lxml import etree  # type: ignore[import-not-found]

    return etree.XMLSchema(etree.parse(path))


def validate(xml: Union[bytes, str, Path], xsd: Union[str, Path, None] = None) -> list[str]:
    """XSD errors of a ThermoML document (``[]`` = valid).

    Uses lxml when installed (``pip install fairfluids[thermoml]``), else the
    ``xmllint`` program. The XSD comes from *xsd* or ``$FAIRFLUIDS_THERMOML_XSD``.
    """
    path = _xsd_path(xsd)
    if isinstance(xml, Path):
        data = xml.read_bytes()
    elif isinstance(xml, str):
        data = xml.encode("utf-8")
    else:
        data = xml
    try:
        from lxml import etree  # type: ignore[import-not-found]
    except ImportError:
        etree = None
    if etree is not None:
        schema = _lxml_schema(str(path))
        doc = etree.fromstring(data)
        if schema.validate(doc):
            return []
        return [f"line {e.line}: {e.message}" for e in schema.error_log]
    xmllint = shutil.which("xmllint")
    if xmllint is None:
        raise RuntimeError("XSD validation needs lxml (fairfluids[thermoml]) or xmllint")
    with tempfile.NamedTemporaryFile(suffix=".xml") as fh:
        fh.write(data)
        fh.flush()
        res = subprocess.run(
            [xmllint, "--noout", "--schema", str(path), fh.name],
            capture_output=True, text=True, check=False,
        )
    if res.returncode == 0:
        return []
    return [ln for ln in res.stderr.splitlines() if ln and not ln.endswith("validates")]


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    from fairfluids.console import data, error, note, out, wrote

    ap = argparse.ArgumentParser(description="FAIRFluids JSON → ThermoML XML")
    ap.add_argument("input", type=Path, help="FAIRFluids document JSON")
    ap.add_argument("-o", "--out", type=Path, required=True, help="output .xml path")
    ap.add_argument("--validate", action="store_true",
                    help=f"validate against the XSD (${XSD_ENV} or --xsd)")
    ap.add_argument("--xsd", type=Path, default=None)
    ap.add_argument("--report", action="store_true", help="print the export report as JSON")
    args = ap.parse_args(argv)
    if not args.input.exists():
        error(f"file not found: {args.input}")
        return 2
    xml, report = to_thermoml(args.input)
    args.out.write_bytes(xml)
    wrote(args.out)
    if args.report:
        data(json.dumps(report.to_dict(), indent=2))
    if report.placeholders:
        note(f"{sum(report.placeholders.values())} XSD-required value(s) written as "
             "placeholders (not in the document)")
    if args.validate:
        errors = validate(xml, args.xsd)
        for e in errors[:50]:
            error(e, label="invalid:")
        if errors:
            return 1
        out.print("valid ThermoML", style="green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
