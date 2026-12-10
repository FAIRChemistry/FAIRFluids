"""
Layer 1 — ThermoML XML parser.

Parses a ThermoML XML file (namespace ``http://www.iupac.org/namespaces/ThermoML``)
into raw, un-normalised Pydantic models. No enum mapping or unit normalisation
happens here — property/variable/constraint type strings are kept verbatim so
that the semantic crosswalk in :mod:`.vocab` can resolve them later.

This is a self-contained port of the parser from the ``FAIRFluids`` project's
``thermoml_to_fairfluids`` package; the raw models are inlined here so the
ingest has no dependency on that repository.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional
from xml.etree import ElementTree as ET

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

NS = "http://www.iupac.org/namespaces/ThermoML"


# ---------------------------------------------------------------------------
# Raw models (faithful structural projection of the ThermoML XML)
# ---------------------------------------------------------------------------


class RawVariableValue(BaseModel):
    var_number: int
    value: float
    uncertainty: Optional[float] = None


class RawUncertaintyDeclaration(BaseModel):
    """A Property-level ``CombinedUncertainty`` block.

    ThermoML splits an uncertainty statement in two: the *declaration* sits on
    the Property (evaluator, evaluation method, level of confidence) and the
    *magnitudes* sit on each PropertyValue, linked by ``nCombUncertAssessNum``.
    Reading only the magnitude loses the coverage statement — and silently
    turns an expanded uncertainty into a standard one.
    """

    assess_num: Optional[int] = None
    level_of_confidence: Optional[float] = None  # percent, as reported
    eval_method: Optional[str] = None
    evaluator: Optional[str] = None


class RawPropertyValue(BaseModel):
    prop_number: int
    value: float
    uncertainty: Optional[float] = None
    #: Which ThermoML uncertainty the magnitude came from: ``combined_standard``,
    #: ``combined_expanded`` or ``standard``. Decides the GUM type downstream.
    uncertainty_kind: Optional[str] = None
    #: ``nCombUncertAssessNum`` linking to the Property-level declaration.
    uncertainty_assess_num: Optional[int] = None


class RawNumValue(BaseModel):
    variable_values: List[RawVariableValue] = Field(default_factory=list)
    property_values: List[RawPropertyValue] = Field(default_factory=list)


class RawVariable(BaseModel):
    var_number: int
    type_string: str
    reg_num: Optional[int] = None
    # ThermoML eVarPhase (e.g. "Liquid", "Gas").
    phase: Optional[str] = None
    solvent_refs: List[int] = Field(default_factory=list)


class RawProperty(BaseModel):
    prop_number: int
    prop_name: str
    #: ThermoML sMethodName: the method as free text (often a TRC code such as
    #: "VIBTUB:UFactor:4").
    method_name: Optional[str] = None
    #: ThermoML eMethodName: the method from ThermoML's controlled list
    #: ("Vibrating tube method", …). A property carries one of the two.
    method_enum: Optional[str] = None
    reg_num: Optional[int] = None
    # Namespace-stripped ThermoML PropertyGroup tag (e.g. "VolumetricProp").
    group_name: Optional[str] = None
    # ThermoML ePropPhase (e.g. "Liquid", "Gas").
    phase: Optional[str] = None
    solvent_refs: List[int] = Field(default_factory=list)
    #: Property-level CombinedUncertainty declarations, by assessment number.
    uncertainty_declaration: List[RawUncertaintyDeclaration] = Field(
        default_factory=list
    )


class RawConstraint(BaseModel):
    constraint_number: int
    type_string: str
    value: float
    reg_num: Optional[int] = None
    # ThermoML eConstraintPhase (e.g. "Liquid", "Gas").
    phase: Optional[str] = None
    solvent_refs: List[int] = Field(default_factory=list)


class RawComponent(BaseModel):
    org_num: int
    sample_num: Optional[int] = None


class RawDataset(BaseModel):
    dataset_number: int
    components: List[RawComponent] = Field(default_factory=list)
    properties: List[RawProperty] = Field(default_factory=list)
    variables: List[RawVariable] = Field(default_factory=list)
    constraints: List[RawConstraint] = Field(default_factory=list)
    num_values: List[RawNumValue] = Field(default_factory=list)
    exp_purpose: Optional[str] = None
    solvent_refs: List[int] = Field(default_factory=list)


class RawPurityStep(BaseModel):
    """One ``Sample/purity`` stage. Values in percent, as printed."""

    step: Optional[int] = None
    purif_methods: List[str] = Field(default_factory=list)  # ePurifMethod + sPurifMethod
    purity_mol: Optional[float] = None
    purity_mass: Optional[float] = None
    purity_vol: Optional[float] = None
    unknown_percent: Optional[float] = None
    water_mass_percent: Optional[float] = None
    water_mol_percent: Optional[float] = None
    halide_mass_percent: Optional[float] = None
    halide_mol_percent: Optional[float] = None
    anal_methods: List[str] = Field(default_factory=list)  # eAnalMeth + sAnalMeth


class RawSample(BaseModel):
    """One ``Compound/Sample``: a lot of the compound and its purification."""

    sample_num: int
    source: Optional[str] = None  # eSource
    status: Optional[str] = None  # eStatus
    steps: List[RawPurityStep] = Field(default_factory=list)


class RawCompound(BaseModel):
    org_num: int
    common_name: Optional[str] = None
    pubchem_cid: Optional[int] = None
    standard_inchi: Optional[str] = None
    standard_inchi_key: Optional[str] = None
    formula: Optional[str] = None
    cas_number: Optional[str] = None
    samples: List[RawSample] = Field(default_factory=list)


class RawCitation(BaseModel):
    title: Optional[str] = None
    doi: Optional[str] = None
    pub_name: Optional[str] = None
    pub_year: Optional[str] = None
    volume: Optional[str] = None
    page: Optional[str] = None
    lit_type: Optional[str] = None
    authors: List[str] = Field(default_factory=list)


class RawThermoML(BaseModel):
    citation: RawCitation = Field(default_factory=RawCitation)
    compounds: List[RawCompound] = Field(default_factory=list)
    datasets: List[RawDataset] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# XML helpers
# ---------------------------------------------------------------------------


def _t(tag: str) -> str:
    """Qualify *tag* with the ThermoML namespace."""
    return f"{{{NS}}}{tag}"


def _text(el: Optional[ET.Element]) -> Optional[str]:
    if el is not None and el.text:
        return el.text.strip()
    return None


def _float(el: Optional[ET.Element]) -> Optional[float]:
    txt = _text(el)
    if txt:
        try:
            return float(txt)
        except ValueError:
            return None
    return None


def _int(el: Optional[ET.Element]) -> Optional[int]:
    txt = _text(el)
    if txt:
        try:
            return int(txt)
        except ValueError:
            return None
    return None


def _local_tag(el: ET.Element) -> str:
    """Return the namespace-stripped local tag name of *el*."""
    tag = el.tag
    return tag.split("}", 1)[1] if "}" in tag else tag


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse(xml_path: str | Path) -> RawThermoML:
    """Parse a ThermoML XML file and return a :class:`RawThermoML` object."""
    tree = ET.parse(str(xml_path))
    root = tree.getroot()

    return RawThermoML(
        citation=_parse_citation(root),
        compounds=_parse_compounds(root),
        datasets=_parse_datasets(root),
    )


# ---------------------------------------------------------------------------
# Citation
# ---------------------------------------------------------------------------


def _parse_citation(root: ET.Element) -> RawCitation:
    cit = root.find(_t("Citation"))
    if cit is None:
        return RawCitation()

    authors: List[str] = [
        sa.text.strip() for sa in cit.findall(_t("sAuthor")) if sa.text
    ]

    return RawCitation(
        title=_text(cit.find(_t("sTitle"))),
        doi=_text(cit.find(_t("sDOI"))),
        pub_name=_text(cit.find(_t("sPubName"))),
        pub_year=_text(cit.find(_t("yrPubYr"))),
        volume=_text(cit.find(_t("sVol"))),
        page=_text(cit.find(_t("sPage"))),
        lit_type=_text(cit.find(_t("eType"))),
        authors=authors,
    )


# ---------------------------------------------------------------------------
# Compounds
# ---------------------------------------------------------------------------


def _parse_compounds(root: ET.Element) -> List[RawCompound]:
    compounds: List[RawCompound] = []
    for comp_el in root.findall(_t("Compound")):
        org_num = _int(comp_el.find(f"{_t('RegNum')}/{_t('nOrgNum')}"))
        if org_num is None:
            continue

        names = comp_el.findall(_t("sCommonName"))
        common_name = _text(names[0]) if names else None

        compounds.append(
            RawCompound(
                org_num=org_num,
                common_name=common_name,
                pubchem_cid=_int(comp_el.find(_t("nPubChemCID"))),
                standard_inchi=_text(comp_el.find(_t("sStandardInChI"))),
                standard_inchi_key=_text(comp_el.find(_t("sStandardInChIKey"))),
                formula=_text(comp_el.find(_t("sFormulaMolec"))),
                cas_number=_text(comp_el.find(f"{_t('RegNum')}/{_t('sCASRegNum')}")),
                samples=_parse_samples(comp_el),
            )
        )
    return compounds


def _parse_samples(comp_el: ET.Element) -> List[RawSample]:
    """``Compound/Sample`` elements: lots with their purification history."""
    samples: List[RawSample] = []
    for s in comp_el.findall(_t("Sample")):
        num = _int(s.find(_t("nSampleNm")))
        if num is None:
            continue
        steps = [
            RawPurityStep(
                step=_int(p.find(_t("nStep"))),
                purif_methods=_texts(p, "ePurifMethod") + _texts(p, "sPurifMethod"),
                purity_mol=_float(p.find(_t("nPurityMol"))),
                purity_mass=_float(p.find(_t("nPurityMass"))),
                purity_vol=_float(p.find(_t("nPurityVol"))),
                unknown_percent=_float(p.find(_t("nUnknownPerCent"))),
                water_mass_percent=_float(p.find(_t("nWaterMassPerCent"))),
                water_mol_percent=_float(p.find(_t("nWaterMolPerCent"))),
                halide_mass_percent=_float(p.find(_t("nHalideMassPerCent"))),
                halide_mol_percent=_float(p.find(_t("nHalideMolPerCent"))),
                anal_methods=_texts(p, "eAnalMeth") + _texts(p, "sAnalMeth"),
            )
            for p in s.findall(_t("purity"))
        ]
        samples.append(
            RawSample(
                sample_num=num,
                source=_text(s.find(_t("eSource"))),
                status=_text(s.find(_t("eStatus"))),
                steps=steps,
            )
        )
    return samples


def _texts(el: ET.Element, tag: str) -> List[str]:
    return [txt for c in el.findall(_t(tag)) if (txt := _text(c))]


# ---------------------------------------------------------------------------
# Datasets (PureOrMixtureData blocks)
# ---------------------------------------------------------------------------


def _parse_solvent_refs(el: ET.Element) -> List[int]:
    """Return nOrgNum values listed under *el*'s ``<Solvent>`` children."""
    refs: List[int] = []
    for solvent in el.findall(_t("Solvent")):
        for reg in solvent.findall(_t("RegNum")):
            org = _int(reg.find(_t("nOrgNum")))
            if org is not None:
                refs.append(org)
    return refs


def _dataset_solvent_refs(pom: ET.Element) -> List[int]:
    """Union of every ``<Solvent>`` RegNum declared in a PureOrMixtureData block."""
    seen: set[int] = set()
    ordered: List[int] = []
    for el in pom.iter():
        if _local_tag(el) != "Solvent":
            continue
        for reg in el.findall(_t("RegNum")):
            org = _int(reg.find(_t("nOrgNum")))
            if org is not None and org not in seen:
                seen.add(org)
                ordered.append(org)
    return ordered


def _parse_datasets(root: ET.Element) -> List[RawDataset]:
    datasets: List[RawDataset] = []
    for pom in root.findall(_t("PureOrMixtureData")):
        ds_num = _int(pom.find(_t("nPureOrMixtureDataNumber"))) or 0
        datasets.append(
            RawDataset(
                dataset_number=ds_num,
                components=_parse_components(pom),
                properties=_parse_properties(pom),
                variables=_parse_variables(pom),
                constraints=_parse_constraints(pom),
                num_values=_parse_num_values(pom),
                exp_purpose=_text(pom.find(_t("eExpPurpose"))),
                solvent_refs=_dataset_solvent_refs(pom),
            )
        )
    return datasets


def _parse_components(pom: ET.Element) -> List[RawComponent]:
    result: List[RawComponent] = []
    for comp in pom.findall(_t("Component")):
        org_num = _int(comp.find(f"{_t('RegNum')}/{_t('nOrgNum')}"))
        sample_num = _int(comp.find(_t("nSampleNm")))
        if org_num is not None:
            result.append(RawComponent(org_num=org_num, sample_num=sample_num))
    return result


def _parse_properties(pom: ET.Element) -> List[RawProperty]:
    result: List[RawProperty] = []
    for prop in pom.findall(_t("Property")):
        prop_num = _int(prop.find(_t("nPropNumber")))
        if prop_num is None:
            continue

        prop_name, method_name, method_enum, reg_num, group_name = (
            _extract_property_method_id(prop)
        )
        phase = _text(prop.find(f"{_t('PropPhaseID')}/{_t('ePropPhase')}"))

        result.append(
            RawProperty(
                prop_number=prop_num,
                prop_name=prop_name or "unknown",
                method_name=method_name,
                method_enum=method_enum,
                reg_num=reg_num,
                group_name=group_name,
                phase=phase,
                solvent_refs=_parse_solvent_refs(prop),
                uncertainty_declaration=_parse_uncertainty_declarations(prop),
            )
        )
    return result


def _parse_uncertainty_declarations(
    prop: ET.Element,
) -> List[RawUncertaintyDeclaration]:
    """Property-level ``CombinedUncertainty`` blocks (coverage statement)."""
    out: List[RawUncertaintyDeclaration] = []
    for cu in prop.findall(_t("CombinedUncertainty")):
        out.append(
            RawUncertaintyDeclaration(
                assess_num=_int(cu.find(_t("nCombUncertAssessNum"))),
                level_of_confidence=_float(cu.find(_t("nCombUncertLevOfConfid"))),
                eval_method=_text(cu.find(_t("eCombUncertEvalMethod"))),
                evaluator=_text(cu.find(_t("sCombUncertEvaluator"))),
            )
        )
    return out


def _extract_property_method_id(
    prop: ET.Element,
) -> tuple[Optional[str], Optional[str], Optional[str], Optional[int], Optional[str]]:
    """Extract ePropName, sMethodName, eMethodName, RegNum and PropertyGroup tag."""
    pmid = prop.find(_t("Property-MethodID"))
    if pmid is None:
        return None, None, None, None, None

    prop_name: Optional[str] = None
    method_name: Optional[str] = None
    method_enum: Optional[str] = None
    group_name: Optional[str] = None

    pg = pmid.find(_t("PropertyGroup"))
    if pg is not None:
        for group_child in pg:
            group_name = _local_tag(group_child)
            name_el = group_child.find(_t("ePropName"))
            if name_el is not None:
                prop_name = _text(name_el)
            meth_el = group_child.find(_t("sMethodName"))
            if meth_el is not None:
                method_name = _text(meth_el)
            enum_el = group_child.find(_t("eMethodName"))
            if enum_el is not None:
                method_enum = _text(enum_el)

    reg_num = _int(pmid.find(f"{_t('RegNum')}/{_t('nOrgNum')}"))
    return prop_name, method_name, method_enum, reg_num, group_name


def _parse_variables(pom: ET.Element) -> List[RawVariable]:
    result: List[RawVariable] = []
    for var in pom.findall(_t("Variable")):
        var_num = _int(var.find(_t("nVarNumber")))
        if var_num is None:
            continue

        result.append(
            RawVariable(
                var_number=var_num,
                type_string=_extract_variable_type(var) or "unknown",
                reg_num=_extract_variable_reg_num(var),
                phase=_text(var.find(f"{_t('VarPhaseID')}/{_t('eVarPhase')}")),
                solvent_refs=_parse_solvent_refs(var),
            )
        )
    return result


def _extract_variable_type(var: ET.Element) -> Optional[str]:
    """Walk VariableID → VariableType and return the first text child."""
    vid = var.find(_t("VariableID"))
    if vid is None:
        return None
    vtype = vid.find(_t("VariableType"))
    if vtype is None:
        return None
    for child in vtype:
        if child.text:
            return child.text.strip()
    return None


def _extract_variable_reg_num(var: ET.Element) -> Optional[int]:
    vid = var.find(_t("VariableID"))
    if vid is None:
        return None
    return _int(vid.find(f"{_t('RegNum')}/{_t('nOrgNum')}"))


def _parse_constraints(pom: ET.Element) -> List[RawConstraint]:
    result: List[RawConstraint] = []
    for con in pom.findall(_t("Constraint")):
        con_num = _int(con.find(_t("nConstraintNumber")))
        if con_num is None:
            continue

        type_str = _extract_constraint_type(con)
        value = _float(con.find(_t("nConstraintValue")))
        phase = _text(con.find(f"{_t('ConstraintPhaseID')}/{_t('eConstraintPhase')}"))

        if type_str and value is not None:
            result.append(
                RawConstraint(
                    constraint_number=con_num,
                    type_string=type_str,
                    value=value,
                    reg_num=_extract_constraint_reg_num(con),
                    phase=phase,
                    solvent_refs=_parse_solvent_refs(con),
                )
            )
    return result


def _extract_constraint_type(con: ET.Element) -> Optional[str]:
    cid = con.find(_t("ConstraintID"))
    if cid is None:
        return None
    ctype = cid.find(_t("ConstraintType"))
    if ctype is None:
        return None
    for child in ctype:
        if child.text:
            return child.text.strip()
    return None


def _extract_constraint_reg_num(con: ET.Element) -> Optional[int]:
    cid = con.find(_t("ConstraintID"))
    if cid is None:
        return None
    return _int(cid.find(f"{_t('RegNum')}/{_t('nOrgNum')}"))


def _parse_num_values(pom: ET.Element) -> List[RawNumValue]:
    result: List[RawNumValue] = []
    for nv in pom.findall(_t("NumValues")):
        var_vals: List[RawVariableValue] = []
        for vv in nv.findall(_t("VariableValue")):
            vn = _int(vv.find(_t("nVarNumber")))
            val = _float(vv.find(_t("nVarValue")))
            if vn is not None and val is not None:
                var_vals.append(
                    RawVariableValue(
                        var_number=vn,
                        value=val,
                        uncertainty=_extract_var_uncertainty(vv),
                    )
                )

        prop_vals: List[RawPropertyValue] = []
        for pv in nv.findall(_t("PropertyValue")):
            pn = _int(pv.find(_t("nPropNumber")))
            val = _float(pv.find(_t("nPropValue")))
            if pn is not None and val is not None:
                unc, kind, assess = _extract_prop_uncertainty(pv)
                prop_vals.append(
                    RawPropertyValue(
                        prop_number=pn,
                        value=val,
                        uncertainty=unc,
                        uncertainty_kind=kind,
                        uncertainty_assess_num=assess,
                    )
                )

        result.append(RawNumValue(variable_values=var_vals, property_values=prop_vals))
    return result


def _extract_prop_uncertainty(
    pv: ET.Element,
) -> tuple[Optional[float], Optional[str], Optional[int]]:
    """``(magnitude, kind, assessment number)`` of a PropertyValue uncertainty.

    The *kind* is kept because the magnitudes are not interchangeable: a
    combined **standard** uncertainty is k = 1, a combined **expanded** one is
    k·u_c with the coverage stated on the Property. The standard value is
    preferred when both are given — it is what an unqualified GUM uncertainty
    means.
    """
    cu = pv.find(_t("CombinedUncertainty"))
    if cu is not None:
        assess = _int(cu.find(_t("nCombUncertAssessNum")))
        std = _float(cu.find(_t("nCombStdUncertValue")))
        if std is not None:
            return std, "combined_standard", assess
        expand = _float(cu.find(_t("nCombExpandUncertValue")))
        if expand is not None:
            return expand, "combined_expanded", assess

    pu = pv.find(_t("PropUncertainty"))
    if pu is not None:
        std = _float(pu.find(_t("nStdUncertValue")))
        if std is not None:
            return std, "standard", _int(pu.find(_t("nUncertAssessNum")))
    return None, None, None


def _extract_var_uncertainty(vv: ET.Element) -> Optional[float]:
    vu = vv.find(_t("VarUncertainty"))
    if vu is not None:
        return _float(vu.find(_t("nStdUncertValue")))
    return None
