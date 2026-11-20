"""A small, schema-valid ThermoML 4.0 file for the export and round-trip tests.

Unlike :mod:`fixtures_thermoml` (just enough XML for the ingest), this one is
written the way the NIST archive writes files — Version, digit counts, a
Property-level uncertainty declaration, per-value expanded uncertainties —
so it validates against the XSD and exercises the precision rules.

Water + ethanol, mass density at 101.325 kPa, T × x(ethanol)::

    row  T / K    x(ethanol)  rho / kg m-3   U(rho)
    1    298.15   0.1000      970.12         0.05
    2    308.15   0.1000      965.40         0.05
    3    298.15   0.2000      945.33         0.05
    4    308.15   0.2000      939.87         0.05

The trailing zeros (0.1000, 965.40) are deliberate: the document stores a
float, so their printed precision is what the round trip can lose.
"""

from __future__ import annotations

from xml.etree import ElementTree as ET

NS = "http://www.iupac.org/namespaces/ThermoML"
WATER_KEY = "XLYOFNOQVPJJNP-UHFFFAOYSA-N"
ETHANOL_KEY = "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"
ROWS = [
    ("298.15", "0.1000", "970.12"),
    ("308.15", "0.1000", "965.40"),
    ("298.15", "0.2000", "945.33"),
    ("308.15", "0.2000", "939.87"),
]


def _row(t: str, x: str, rho: str) -> str:
    def digits(s: str) -> int:
        return len(s.replace(".", "").lstrip("0"))

    return (
        "<NumValues>"
        f"<VariableValue><nVarNumber>1</nVarNumber><nVarValue>{t}</nVarValue>"
        f"<nVarDigits>{digits(t)}</nVarDigits></VariableValue>"
        f"<VariableValue><nVarNumber>2</nVarNumber><nVarValue>{x}</nVarValue>"
        f"<nVarDigits>{digits(x)}</nVarDigits></VariableValue>"
        f"<PropertyValue><nPropNumber>1</nPropNumber><nPropValue>{rho}</nPropValue>"
        f"<nPropDigits>{digits(rho)}</nPropDigits>"
        "<CombinedUncertainty><nCombUncertAssessNum>1</nCombUncertAssessNum>"
        "<nCombExpandUncertValue>0.05</nCombExpandUncertValue></CombinedUncertainty>"
        "</PropertyValue></NumValues>"
    )


BASE_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    f'<DataReport xmlns="{NS}">'
    "<Version><nVersionMajor>4</nVersionMajor><nVersionMinor>0</nVersionMinor></Version>"
    "<Citation><eType>journal</eType><sAuthor>Doe, J.</sAuthor><sPubName>J. Test</sPubName>"
    "<yrPubYr>2020</yrPubYr><sTitle>Round-trip base (synthetic, not measured)</sTitle>"
    "<sDOI>10.0000/fairfluids-roundtrip-base</sDOI></Citation>"
    "<Compound><RegNum><nOrgNum>1</nOrgNum></RegNum>"
    f"<sStandardInChIKey>{WATER_KEY}</sStandardInChIKey>"
    "<sCommonName>water</sCommonName><sFormulaMolec>H2O</sFormulaMolec></Compound>"
    "<Compound><RegNum><nOrgNum>2</nOrgNum></RegNum>"
    f"<sStandardInChIKey>{ETHANOL_KEY}</sStandardInChIKey>"
    "<sCommonName>ethanol</sCommonName><sFormulaMolec>C2H6O</sFormulaMolec></Compound>"
    "<PureOrMixtureData><nPureOrMixtureDataNumber>1</nPureOrMixtureDataNumber>"
    "<Component><RegNum><nOrgNum>1</nOrgNum></RegNum></Component>"
    "<Component><RegNum><nOrgNum>2</nOrgNum></RegNum></Component>"
    "<eExpPurpose>Principal objective of the work</eExpPurpose>"
    "<Property><nPropNumber>1</nPropNumber><Property-MethodID><PropertyGroup><VolumetricProp>"
    "<ePropName>Mass density, kg/m3</ePropName><eMethodName>Vibrating tube method</eMethodName>"
    "</VolumetricProp></PropertyGroup></Property-MethodID>"
    "<PropPhaseID><ePropPhase>Liquid</ePropPhase></PropPhaseID>"
    "<ePresentation>Direct value, X</ePresentation>"
    "<CombinedUncertainty><nCombUncertAssessNum>1</nCombUncertAssessNum>"
    "<eCombUncertEvalMethod>Propagation of evaluated standard uncertainties</eCombUncertEvalMethod>"
    "<nCombUncertLevOfConfid>95</nCombUncertLevOfConfid></CombinedUncertainty></Property>"
    "<PhaseID><ePhase>Liquid</ePhase></PhaseID>"
    "<Constraint><nConstraintNumber>1</nConstraintNumber><ConstraintID><ConstraintType>"
    "<ePressure>Pressure, kPa</ePressure></ConstraintType></ConstraintID>"
    "<ConstraintPhaseID><eConstraintPhase>Liquid</eConstraintPhase></ConstraintPhaseID>"
    "<nConstraintValue>101.325</nConstraintValue><nConstrDigits>6</nConstrDigits></Constraint>"
    "<Variable><nVarNumber>1</nVarNumber><VariableID><VariableType>"
    "<eTemperature>Temperature, K</eTemperature></VariableType></VariableID>"
    "<VarPhaseID><eVarPhase>Liquid</eVarPhase></VarPhaseID></Variable>"
    "<Variable><nVarNumber>2</nVarNumber><VariableID><VariableType>"
    "<eComponentComposition>Mole fraction</eComponentComposition></VariableType>"
    "<RegNum><nOrgNum>2</nOrgNum></RegNum></VariableID>"
    "<VarPhaseID><eVarPhase>Liquid</eVarPhase></VarPhaseID></Variable>"
    + "".join(_row(*r) for r in ROWS)
    + "</PureOrMixtureData></DataReport>"
)


def q(tag: str) -> str:
    return f"{{{NS}}}{tag}"


def tree() -> ET.Element:
    return ET.fromstring(BASE_XML.encode())


def dump(root: ET.Element) -> bytes:
    ET.register_namespace("", NS)
    return ET.tostring(root, encoding="utf-8")


def rows(root: ET.Element) -> list[ET.Element]:
    return root.find(q("PureOrMixtureData")).findall(q("NumValues"))
