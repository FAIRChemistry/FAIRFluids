"""The round-trip comparator (Project 14): it must see exactly what changed.

Each mutation below is applied to a known ThermoML file, and the diff must
report that mutation — every fact it touched — and nothing else. Without this
the loss budget is not credible: a comparator that cascades one change into
a hundred findings, or misses a change in the last printed digit, measures
itself, not the pipeline. Expected outcomes are written out by hand.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import fixtures_thermoml_v4 as v4
from fairfluids.export.thermoml_diff import diff, facts, read

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").glob("synthetic_*.xml"))

T = "ds1:Temperature, K[None]"
X = f"ds1:Mole fraction[{v4.ETHANOL_KEY}]"
RHO = "ds1:Mass density, kg/m3[None]"
NV = "PureOrMixtureData/NumValues"


def findings(t1: bytes) -> set[tuple]:
    """Every non-``ok`` outcome of base vs *t1*, as (kind, status, key, t0, t1)."""
    out = diff(read(v4.BASE_XML.encode()), read(t1))
    return {(o.kind, o.status, o.key, o.t0, o.t1) for o in out if o.status != "ok"}


def test_identical_files_have_no_findings():
    assert findings(v4.BASE_XML.encode()) == set()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_synthetic_examples_diff_clean_against_themselves(path):
    a = read(path)
    assert all(o.status == "ok" for o in diff(a, a))


def test_facts_are_plain_tuples():
    f = facts(read(v4.BASE_XML.encode()))
    assert ("core", "prop_value", "ds1:prop1#2", "965.40") in f
    assert ("core", "state_value", "ds1:con1", "101.325") in f
    assert all(isinstance(x, tuple) and len(x) == 4 for x in f)


# --- the mutations ----------------------------------------------------------


def test_deleted_row_is_exactly_its_facts():
    root = v4.tree()
    pom = root.find(v4.q("PureOrMixtureData"))
    pom.remove(v4.rows(root)[1])  # 308.15 K, x = 0.1000, 965.40
    assert findings(v4.dump(root)) == {
        ("state_value", "missing", f"{T}#2", "308.15", None),
        ("digits", "missing", f"{T}#2", "5", None),
        ("state_value", "missing", f"{X}#2", "0.1000", None),
        ("digits", "missing", f"{X}#2", "4", None),
        ("prop_value", "missing", f"{RHO}#2", "965.40", None),
        ("digits", "missing", f"{RHO}#2", "5", None),
        ("value_unc", "missing", f"{RHO}#2", "0.05", None),
    }


def test_last_printed_digit_is_a_change():
    root = v4.tree()
    v4.rows(root)[3].find(f"{v4.q('PropertyValue')}/{v4.q('nPropValue')}").text = "939.88"
    assert findings(v4.dump(root)) == {
        ("prop_value", "changed", f"{RHO}#4", "939.87", "939.88"),
    }


def test_change_below_printed_precision_is_not():
    root = v4.tree()
    v4.rows(root)[0].find(f"{v4.q('PropertyValue')}/{v4.q('nPropValue')}").text = "970.1249"
    assert findings(v4.dump(root)) == set()


def test_trailing_zero_counts_through_the_digit_count():
    # 965.40 printed as 965.4 is the same number — but with nPropDigits 4 the
    # file now claims one digit less: that is a precision fact, not a value.
    root = v4.tree()
    pv = v4.rows(root)[1].find(v4.q("PropertyValue"))
    pv.find(v4.q("nPropValue")).text = "965.4"
    pv.find(v4.q("nPropDigits")).text = "4"
    assert findings(v4.dump(root)) == {("digits", "changed", f"{RHO}#2", "5", "4")}


def test_relabelled_unit_is_one_finding():
    root = v4.tree()
    for el in root.iter(v4.q("ePropName")):
        el.text = "Mass density, g/cm3"  # the numbers did not follow
    assert findings(v4.dump(root)) == {
        ("property_name", "changed", RHO, "Mass density, kg/m3", "Mass density, g/cm3"),
    }


def test_converted_unit_keeps_the_values():
    root = v4.tree()
    for el in root.iter(v4.q("ePropName")):
        el.text = "Mass density, g/cm3"
    for r in v4.rows(root):
        pv = r.find(v4.q("PropertyValue"))
        pv.find(v4.q("nPropValue")).text = repr(float(pv.find(v4.q("nPropValue")).text) / 1000)
        unc = pv.find(f"{v4.q('CombinedUncertainty')}/{v4.q('nCombExpandUncertValue')}")
        unc.text = "5e-05"
    out = findings(v4.dump(root))
    # The name changed; the densities, converted, did not. (The uncertainty is
    # compared as printed — it carries no unit of its own in ThermoML.)
    assert ("property_name", "changed", RHO, "Mass density, kg/m3", "Mass density, g/cm3") in out
    assert not [f for f in out if f[0] == "prop_value"]


def test_removed_uncertainty_is_one_finding():
    root = v4.tree()
    pv = v4.rows(root)[2].find(v4.q("PropertyValue"))
    pv.remove(pv.find(v4.q("CombinedUncertainty")))
    assert findings(v4.dump(root)) == {("value_unc", "missing", f"{RHO}#3", "0.05", None)}


def test_swapped_compound_identity_does_not_cascade():
    root = v4.tree()
    eth = root.findall(v4.q("Compound"))[1]
    eth.find(v4.q("sStandardInChIKey")).text = "OKKJLVBELUTLKV-UHFFFAOYSA-N"
    eth.find(v4.q("sCommonName")).text = "methanol"
    eth.find(v4.q("sFormulaMolec")).text = "CH4O"
    key = v4.ETHANOL_KEY
    assert findings(v4.dump(root)) == {
        ("compound_id", "changed", key, key, "OKKJLVBELUTLKV-UHFFFAOYSA-N"),
        ("compound_id", "changed", key, "ethanol", "methanol"),
        ("compound_id", "changed", key, "C2H6O", "CH4O"),
    }


def test_swapped_compound_reference_is_one_finding():
    root = v4.tree()
    var = root.find(v4.q("PureOrMixtureData")).findall(v4.q("Variable"))[1]
    var.find(f"{v4.q('VariableID')}/{v4.q('RegNum')}/{v4.q('nOrgNum')}").text = "1"
    assert findings(v4.dump(root)) == {
        ("state_compound", "changed", X, v4.ETHANOL_KEY, v4.WATER_KEY),
    }


def test_reordered_rows_and_constraint_as_variable_are_layout():
    # Rows in another order, and the fixed pressure written as a constant
    # Variable: the same content.
    root = v4.tree()
    pom = root.find(v4.q("PureOrMixtureData"))
    rs = v4.rows(root)
    for r in rs:
        pom.remove(r)
    for r in reversed(rs):
        vv = v4.ET.SubElement(r, v4.q("VariableValue"))
        v4.ET.SubElement(vv, v4.q("nVarNumber")).text = "3"
        v4.ET.SubElement(vv, v4.q("nVarValue")).text = "101.325"
        v4.ET.SubElement(vv, v4.q("nVarDigits")).text = "6"
        pom.append(r)
    con = pom.find(v4.q("Constraint"))
    pom.remove(con)
    var = v4.ET.fromstring(
        f'<Variable xmlns="{v4.NS}"><nVarNumber>3</nVarNumber><VariableID><VariableType>'
        "<ePressure>Pressure, kPa</ePressure></VariableType></VariableID>"
        "<VarPhaseID><eVarPhase>Liquid</eVarPhase></VarPhaseID></Variable>"
    )
    pom.insert(list(pom).index(pom.findall(v4.q("Variable"))[-1]) + 1, var)
    assert findings(v4.dump(root)) == set()


# --- independence ---------------------------------------------------------------


def test_comparator_does_not_import_the_ingest():
    src = (ROOT / "src/fairfluids/export/thermoml_diff.py").read_text()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom):
            assert node.module is None or "ingest" not in node.module
            assert node.level == 0 or not node.module  # no relative imports at all
        if isinstance(node, ast.Import):
            assert all("fairfluids" not in a.name for a in node.names)
    code = (
        "import sys, fairfluids.export.thermoml_diff as d; "
        "d.diff(d.read(sys.argv[1]), d.read(sys.argv[1])); "
        "print(sorted(m for m in sys.modules if m.startswith('fairfluids.ingest')))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, str(EXAMPLES[0])],
        capture_output=True, text=True, check=True,
        env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"},
    )
    assert out.stdout.strip() == "[]"


def test_a_bare_zero_has_no_tolerance():
    # "0" states no precision; within ±0.5 it would equal a mole fraction 0.5.
    from fairfluids.export.thermoml_diff import _close

    assert _close("0", None, 0.0)
    assert not _close("0", None, 0.5)
    assert _close("0.000", None, 0.0004)
    assert not _close("0.000", None, 0.0006)


# --- structure numbers --------------------------------------------------------


def _with_samples(water: int = 1, ethanol: int = 2, numbers=(1, 2)) -> bytes:
    """Base file with purity samples: one for water, two for ethanol.

    *numbers* are the nSampleNm the two ethanol samples carry (99.5 % first,
    99.9 % second); *ethanol* is the number the dataset's ethanol component
    cites.
    """
    def sample(n, purity):
        return (f"<Sample><nSampleNm>{n}</nSampleNm><eSource>Commercial source</eSource>"
                f"<purity><nStep>1</nStep><nPurityMass>{purity}</nPurityMass>"
                f"<nPurityMassDigits>3</nPurityMassDigits></purity></Sample>")

    xml = v4.BASE_XML.replace(
        "<sFormulaMolec>H2O</sFormulaMolec></Compound>",
        f"<sFormulaMolec>H2O</sFormulaMolec>{sample(1, '99.8')}</Compound>",
    ).replace(
        "<sFormulaMolec>C2H6O</sFormulaMolec></Compound>",
        f"<sFormulaMolec>C2H6O</sFormulaMolec>{sample(numbers[0], '99.5')}"
        f"{sample(numbers[1], '99.9')}</Compound>",
    ).replace(
        "<Component><RegNum><nOrgNum>1</nOrgNum></RegNum></Component>",
        f"<Component><RegNum><nOrgNum>1</nOrgNum></RegNum><nSampleNm>{water}</nSampleNm></Component>",
    ).replace(
        "<Component><RegNum><nOrgNum>2</nOrgNum></RegNum></Component>",
        f"<Component><RegNum><nOrgNum>2</nOrgNum></RegNum><nSampleNm>{ethanol}</nSampleNm></Component>",
    )
    return xml.encode()


def _findings(a: bytes, b: bytes) -> set[tuple]:
    return {(o.kind, o.status, o.key, o.t0, o.t1) for o in diff(read(a), read(b)) if o.status != "ok"}


def test_sample_numbers_are_structure():
    # The ethanol samples numbered 1, 2 or 7, 3: the same file. Only the
    # reference to the 99.9 % sample is a fact, whatever its number.
    a = _with_samples(ethanol=2, numbers=(1, 2))
    b = _with_samples(ethanol=3, numbers=(7, 3))
    assert _findings(a, b) == set()
    links = [o for o in diff(read(a), read(a)) if o.kind == "sample_link"]
    # water has one sample: its reference is not a fact
    assert [(o.key, o.status) for o in links] == [(f"ds1:{v4.ETHANOL_KEY}", "ok")]
    xs = {o.xpath for o in diff(read(a), read(a))}
    assert not {x for x in xs if x.endswith("/nSampleNm") and x.startswith("Compound")}
    assert "Compound/Sample/purity/nStep" not in xs


def test_relinked_sample_is_one_finding():
    a = _with_samples(ethanol=2)  # the 99.9 % sample
    b = _with_samples(ethanol=1)  # the 99.5 % sample
    (f,) = _findings(a, b)
    assert f[:3] == ("sample_link", "changed", f"ds1:{v4.ETHANOL_KEY}")
    assert "nPurityMass=99.9" in f[3] and "nPurityMass=99.5" in f[4]
