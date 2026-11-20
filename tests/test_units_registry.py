"""``core.units`` is the one unit registry; every other unit table is held to it.

The repo had the same "two tables" fault four times over: a hand UCUM→QUDT list
next to the generated, verified one (S.m2.mol-1 verified there, "unmapped"
154 times here); a graph-side canonical table that never got D6's quantities;
canonical tables with keys that are not QuantityKinds; and eight units the
ThermoML ingest emits that the converter rejected. The hand QUDT list is gone.
The remaining tables are each a *choice* (which unit to display, store,
pre-fill or plausibility-check a quantity in), so they stay where they are
used — and these tests make sure every choice is a unit the registry knows,
of the dimension its quantity has.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fairfluids.core import units as U
from fairfluids.core.lib import QuantityKind

QUANTITIES = {q.value for q in QuantityKind}
REPO = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# The registry itself
# ---------------------------------------------------------------------------


def test_every_quantity_kind_has_an_si_unit():
    assert set(U.SI_UNIT) == QUANTITIES


@pytest.mark.parametrize("quantity,unit", sorted(U.SI_UNIT.items()))
def test_every_si_unit_resolves_and_is_coherent(quantity, unit):
    resolved = U.resolve(unit)
    assert resolved.m == pytest.approx(1.0), f"{quantity}: {unit} is not coherent SI"
    assert resolved.o == 0.0


@pytest.mark.parametrize("ucum,local", [
    # The hand table semantics.qudt kept until 2026-11; the registry must give
    # every one of these the same individual.
    ("S.m2.mol-1", "S-M2-PER-MOL"), ("kPa/K", "KiloPA-PER-K"), ("J/g", "J-PER-GM"),
    ("K", "K"), ("Pa", "PA"), ("kPa", "KiloPA"), ("MPa", "MegaPA"), ("bar", "BAR"),
    ("Pa.s", "PA-SEC"), ("mPa.s", "MilliPA-SEC"), ("m2/s", "M2-PER-SEC"),
    ("kg/m3", "KiloGM-PER-M3"), ("g/cm3", "GM-PER-CentiM3"),
    ("mol/kg", "MOL-PER-KiloGM"), ("mol/L", "MOL-PER-L"), ("mol/m3", "MOL-PER-M3"),
    ("m3/mol", "M3-PER-MOL"), ("cm3/mol", "CentiM3-PER-MOL"), ("J/mol", "J-PER-MOL"),
    ("kJ/mol", "KiloJ-PER-MOL"), ("J.mol-1.K-1", "J-PER-MOL-K"),
    ("J.kg-1.K-1", "J-PER-KiloGM-K"), ("S/m", "S-PER-M"), ("mS/cm", "MilliS-PER-CentiM"),
    ("W.m-1.K-1", "W-PER-M-K"), ("N/m", "N-PER-M"), ("mN/m", "MilliN-PER-M"),
    ("m/s", "M-PER-SEC"), ("/K", "PER-K"), ("/Pa", "PER-PA"), ("1", "UNITLESS"),
    ("nm", "NanoM"), ("MHz", "MegaHZ"),
])
def test_the_old_hand_crosswalk_is_reproduced(ucum, local):
    assert U.qudt_iri(ucum) == f"unit:{local}"


def test_a_spelling_difference_is_not_a_gap():
    """QUDT spells volumetric heat capacity J.m-3.K-1; the ingest writes
    J.K-1.m-3. Same unit — it was listed as a QUDT gap and warned 71 times."""
    assert U.qudt_iri("J.K-1.m-3") == "unit:J-PER-M3-K"


@pytest.mark.parametrize("ucum,to,factor", [
    # hand-computed: 1 kPa·dm³ = 10³ Pa · 10⁻³ m³ = 1 J
    ("kPa.dm3/mol", "J/mol", 1.0),
    ("/kPa", "/Pa", 1e-3),
    ("K/kPa", "K/Pa", 1e-3),
    ("kPa.kg/mol", "Pa.kg/mol", 1e3),
    ("kPa.m3/mol", "Pa.m3/mol", 1e3),
])
def test_composed_units_convert_and_carry_no_iri(ucum, to, factor):
    """QUDT (3.5.3) has no individual for these; they convert (factor computed
    from table units, never typed) but get no IRI — inventing one would assert
    semantics no vocabulary backs."""
    assert U.qudt_iri(ucum) is None
    assert U.convert(1.0, ucum, to) == pytest.approx(factor)


@pytest.mark.parametrize("a,b", [
    ("kg/m3", "kg.m-3"), ("kg/m3", "m-3.kg"), ("J/(mol.K)", "J.mol-1.K-1"),
    ("/K", "K-1"), ("kPa/K", "kPa.K-1"), ("mol/l", "mol/L"), ("ml", "mL"),
])
def test_spellings_of_one_unit_share_a_normal_form(a, b):
    """QUDT 3.x lists one ucumCode per unit; a code is matched on its meaning."""
    assert U.ucum_key(a) == U.ucum_key(b)
    assert U.qudt_iri(a) == U.qudt_iri(b) is not None


def test_ucum_division_is_left_to_right():
    """UCUM reads J/mol.K as (J/mol).K — not J/(mol.K). The normal form must
    not quietly turn a malformed code into the unit the writer meant."""
    assert U.ucum_key("J/mol.K") != U.ucum_key("J.mol-1.K-1")
    assert not U.known("J/mol.K")


def test_cancelled_exponents_are_not_the_unity():
    assert U.ucum_key("%.%-1") != U.ucum_key("1")
    assert U.qudt_iri("%.%-1") == "unit:PERCENT-PER-PERCENT"


def test_unity_is_unitless_with_no_override():
    """QUDT 3.x gives no unit the ucumCode "1" (2.1 gave it to unit:NUM, a
    count); gen_units binds it to unit:UNITLESS in the table itself."""
    unit = U.resolve("1")
    assert (unit.iri, unit.m, unit.o) == ("unit:UNITLESS", 1.0, 0.0)


def test_the_table_is_generated_from_the_pinned_qudt_release():
    import json

    pytest.importorskip("rdflib")
    from fairfluids.semantics.verify_qudt import QUDT_VERSION

    source = json.loads(U._TABLE_PATH.read_text(encoding="utf-8"))["_source"]
    assert source == f"http://qudt.org/{QUDT_VERSION}/vocab/unit"


def test_third_virial_coefficient_has_its_own_dimension():
    assert U.compatible("m6.mol-2", U.SI_UNIT["third_virial_coefficient"])
    assert not U.compatible("m6.mol-2", "m3/mol")


def test_incompatible_units_refuse_to_convert():
    with pytest.raises(U.IncompatibleUnitsError):
        U.convert(1.0, "K", "Pa")


# ---------------------------------------------------------------------------
# Every unit table in the repo, held to the registry
# ---------------------------------------------------------------------------


def _neo4j_canonical_units() -> dict[str, str]:
    path = REPO / "fairfluids-neo4j" / "src" / "fairfluids_neo4j" / "canonicalize.py"
    if not path.exists():
        pytest.skip("fairfluids-neo4j/ not present")
    for node in ast.walk(ast.parse(path.read_text())):
        target = getattr(node, "target", None)
        if isinstance(node, ast.AnnAssign) and getattr(target, "id", "") == "CANONICAL_UNITS":
            return {
                k.value: v.value
                for k, v in zip(node.value.keys, node.value.values, strict=True)
            }
    raise AssertionError("CANONICAL_UNITS not found")


def _quantity_tables() -> dict[str, dict[str, str]]:
    """Every QuantityKind -> unit choice in the repo."""
    from fairfluids.ingest.tabular.template import DEFAULT_UNITS
    from fairfluids.mcp.checks import _PLAUSIBLE
    from fairfluids.viz.units import CANONICAL_UNITS

    return {
        "viz.units.CANONICAL_UNITS": dict(CANONICAL_UNITS),
        "ingest.tabular.template.DEFAULT_UNITS": dict(DEFAULT_UNITS),
        "mcp.checks._PLAUSIBLE": {q: unit for q, (_, _, unit) in _PLAUSIBLE.items()},
        "fairfluids-neo4j CANONICAL_UNITS": {
            # a spelling the loader tolerates from foreign documents
            q: u for q, u in _neo4j_canonical_units().items() if q != "dynamic_viscosity"
        },
    }


@pytest.mark.parametrize("name", sorted(_quantity_tables()))
def test_quantity_tables_name_real_quantities_in_units_of_their_dimension(name):
    table = _quantity_tables()[name]
    not_quantities = sorted(set(table) - QUANTITIES)
    assert not not_quantities, f"{name}: keys that are not QuantityKinds: {not_quantities}"
    wrong = {
        q: (unit, U.SI_UNIT[q])
        for q, unit in table.items()
        if not U.compatible(unit, U.SI_UNIT[q])
    }
    assert not wrong, f"{name}: unit of the wrong dimension (or unknown): {wrong}"


def _emitted_units() -> dict[str, set[str]]:
    """Every UCUM code a writer can put into a document."""
    from fairfluids.ingest.manual import UNIT_NAMES
    from fairfluids.ingest.tabular.scaffold import UNIT_ALIASES
    from fairfluids.ingest.thermoml.vocab import _UNIT_MAP

    return {
        "ingest.thermoml.vocab._UNIT_MAP": {code for code, _ in _UNIT_MAP.values()},
        "ingest.tabular.scaffold.UNIT_ALIASES": set(UNIT_ALIASES.values()),
        "ingest.manual.UNIT_NAMES": set(UNIT_NAMES),
    }


@pytest.mark.parametrize("name", sorted(_emitted_units()))
def test_every_unit_a_writer_emits_is_known(name):
    unknown = sorted(u for u in _emitted_units()[name] if not U.known(u))
    assert not unknown, f"{name} emits units the registry cannot convert: {unknown}"


def test_viz_and_semantics_read_the_registry():
    """The converter and the IRI lookup are the registry's, not copies."""
    from fairfluids.semantics import qudt
    from fairfluids.viz import units as viz_units

    assert viz_units.convert is U.convert
    assert not hasattr(qudt, "_UNIT_LOCAL")
    assert qudt.unit_iri("kPa/K") == U.qudt_iri("kPa/K")


def test_every_quantity_kind_is_mapped_or_says_why_not():
    """QUDT 3.5.3 crosswalk: each kind has a QUDT kind or a one-line reason,
    and every approximate mapping says what the broader IRI loses."""
    from fairfluids.semantics import qudt

    names = {m.name for m in QuantityKind}
    mapped, unmapped = set(qudt._QUANTITYKIND_LOCAL), set(qudt.UNMAPPED)
    assert mapped | unmapped == names
    assert not mapped & unmapped
    assert set(qudt.APPROXIMATE) <= mapped
    assert all(qudt.APPROXIMATE.values()) and all(qudt.UNMAPPED.values())
