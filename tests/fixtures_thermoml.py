"""Minimal synthetic ThermoML builders for ingest tests.

Hand-written ThermoML is verbose; these helpers emit just enough well-formed XML
(default ThermoML namespace) to exercise the parser/builder composition paths
deterministically, without shipping large real corpus files as fixtures.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

NS = "http://www.iupac.org/namespaces/ThermoML"


@dataclass
class Term:
    """A Constraint or Variable composition/state term."""

    type_string: str
    reg: Optional[int] = None
    phase: Optional[str] = None  # VarPhaseID (variables only)


@dataclass
class Prop:
    """One more Property of a dataset, after the one ``Dataset`` names itself."""

    name: str
    group: str
    method: Optional[tuple[str, str]] = None  # ("eMethodName"|"sMethodName", text)


@dataclass
class Dataset:
    components: list[int]
    variables: list[Term]                    # varying terms (T, composition, ratio …)
    property_name: str = "Mass density, kg/m3"
    property_group: str = "VolumetricProp"
    constraints: list[tuple[str, Optional[int], float]] = field(default_factory=list)
    solvents: list[int] = field(default_factory=list)
    # rows: each is (list of variable values parallel to ``variables``, property
    # value — or one value per property when ``more_properties`` is set)
    rows: list[tuple[list[float], float | list[float]]] = field(default_factory=list)
    # The first property's method element; None writes none.
    method: Optional[tuple[str, str]] = ("sMethodName", "Test")
    more_properties: list[Prop] = field(default_factory=list)
    exp_purpose: Optional[str] = None


def _constraint_xml(n: int, type_string: str, reg: Optional[int], value: float) -> str:
    reg_xml = f"<RegNum><nOrgNum>{reg}</nOrgNum></RegNum>" if reg is not None else ""
    return (
        f"<Constraint><nConstraintNumber>{n}</nConstraintNumber>"
        f"<ConstraintID><ConstraintType><e>{type_string}</e></ConstraintType>{reg_xml}"
        f"</ConstraintID><nConstraintValue>{value}</nConstraintValue></Constraint>"
    )


def _variable_xml(n: int, term: Term) -> str:
    reg_xml = f"<RegNum><nOrgNum>{term.reg}</nOrgNum></RegNum>" if term.reg is not None else ""
    phase_xml = (
        f"<VarPhaseID><eVarPhase>{term.phase}</eVarPhase></VarPhaseID>" if term.phase else ""
    )
    return (
        f"<Variable><nVarNumber>{n}</nVarNumber>"
        f"<VariableID><VariableType><e>{term.type_string}</e></VariableType>{reg_xml}"
        f"</VariableID>{phase_xml}</Variable>"
    )


def _numvalues_xml(var_values: list[float], prop_value: float | list[float]) -> str:
    vv = "".join(
        f"<VariableValue><nVarNumber>{i}</nVarNumber><nVarValue>{v}</nVarValue></VariableValue>"
        for i, v in enumerate(var_values, 1)
    )
    values = prop_value if isinstance(prop_value, list) else [prop_value]
    pv = "".join(
        f"<PropertyValue><nPropNumber>{i}</nPropNumber><nPropValue>{v}</nPropValue></PropertyValue>"
        for i, v in enumerate(values, 1)
    )
    return f"<NumValues>{vv}{pv}</NumValues>"


def _property_xml(n: int, name: str, group: str, method: Optional[tuple[str, str]]) -> str:
    method_xml = f"<{method[0]}>{method[1]}</{method[0]}>" if method else ""
    return (
        f"<Property><nPropNumber>{n}</nPropNumber><Property-MethodID><PropertyGroup>"
        f"<{group}><ePropName>{name}</ePropName>{method_xml}</{group}>"
        f"</PropertyGroup></Property-MethodID>"
        f"<PropPhaseID><ePropPhase>Liquid</ePropPhase></PropPhaseID></Property>"
    )


def _dataset_xml(n: int, ds: Dataset) -> str:
    comps = "".join(
        f"<Component><RegNum><nOrgNum>{c}</nOrgNum></RegNum></Component>" for c in ds.components
    )
    solvent = (
        "<Solvent>" + "".join(f"<RegNum><nOrgNum>{s}</nOrgNum></RegNum>" for s in ds.solvents) + "</Solvent>"
        if ds.solvents
        else ""
    )
    prop = _property_xml(1, ds.property_name, ds.property_group, ds.method) + "".join(
        _property_xml(i, p.name, p.group, p.method) for i, p in enumerate(ds.more_properties, 2)
    )
    purpose = f"<eExpPurpose>{ds.exp_purpose}</eExpPurpose>" if ds.exp_purpose else ""
    cons = "".join(
        _constraint_xml(i, ts, reg, val) for i, (ts, reg, val) in enumerate(ds.constraints, 1)
    )
    vars_ = "".join(_variable_xml(i, t) for i, t in enumerate(ds.variables, 1))
    rows = "".join(_numvalues_xml(vv, pv) for vv, pv in ds.rows)
    return (
        f"<PureOrMixtureData><nPureOrMixtureDataNumber>{n}</nPureOrMixtureDataNumber>"
        f"{comps}{solvent}{purpose}{prop}{cons}{vars_}{rows}</PureOrMixtureData>"
    )


def build_thermoml(
    compounds: list[tuple[int, str, Optional[str]]],
    datasets: list[Dataset],
    *,
    doi: str = "10.0000/test",
    title: str = "Test",
) -> str:
    """Return a ThermoML XML string.

    ``compounds``: ``(nOrgNum, common_name, molecular_formula|None)``.
    """
    comp_xml = ""
    for org, name, formula in compounds:
        f_xml = f"<sFormulaMolec>{formula}</sFormulaMolec>" if formula else ""
        comp_xml += (
            f"<Compound><RegNum><nOrgNum>{org}</nOrgNum></RegNum>"
            f"<sCommonName>{name}</sCommonName>{f_xml}</Compound>"
        )
    ds_xml = "".join(_dataset_xml(i, ds) for i, ds in enumerate(datasets, 1))
    return (
        f'<?xml version="1.0"?><DataReport xmlns="{NS}">'
        f"<Citation><sTitle>{title}</sTitle><sDOI>{doi}</sDOI></Citation>"
        f"{comp_xml}{ds_xml}</DataReport>"
    )


def write_thermoml(
    path, compounds, datasets, *, doi: str = "10.0000/test", title: str = "Test"
) -> str:
    """Write a ThermoML fixture to *path* and return the path as a string."""
    path.write_text(build_thermoml(compounds, datasets, doi=doi, title=title), encoding="utf-8")
    return str(path)
