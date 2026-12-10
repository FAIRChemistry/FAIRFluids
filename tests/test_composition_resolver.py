"""The composition resolver, route by route, against hand-computed values.

Every expected number below is worked out in the comment next to it from the
stated terms and the molar masses — not read back from the code. The cases
are the corpus patterns the M10 corpus diff surfaced (audit §7.14), reduced to
their terms.
"""

from __future__ import annotations

import pytest

from fairfluids.core.composition_resolver import (
    AMOUNT_PER_SOLUTION_MASS,
    ROUTES,
    Dropped,
    MoleFractions,
    NoComposition,
    Phased,
    Sample,
    Scalars,
    Scope,
    Term,
    resolve_composition,
)
from fairfluids.ingest.thermoml import ingest_thermoml
from fixtures_thermoml import Dataset, write_thermoml
from fixtures_thermoml import Term as XTerm

M = {
    "water": 18.015,
    "ethanol": 46.069,
    "methanol": 32.042,
    "nacl": 58.44,
    "urea": 60.056,
    "chcl": 139.62,
    "caso4": 136.134,
    "eal": 135.163,
    "teap": 199.187,
    "glycine": 75.067,
}


def _sample(*components, solvents=()):
    return Sample(tuple(components), tuple(solvents), {c: M.get(c) for c in components})


def _fractions(result):
    assert isinstance(result, MoleFractions), result
    return result.fractions


def test_routes_are_tried_in_the_documented_order():
    assert [name for name, _ in ROUTES] == [
        "ratio", "frame", "solvent_basis", "per_solution_mass", "total_basis",
    ]


# --- total basis --------------------------------------------------------------


def test_one_mole_fraction_completes_a_binary():
    r = resolve_composition([Term("water", 0.3, "mole_fraction")], _sample("water", "ethanol"))
    assert _fractions(r) == pytest.approx({"water": 0.3, "ethanol": 0.7})
    assert r.closure is None and r.route == "total_basis"


def test_a_stated_zero_completes_the_binary_to_the_other_component():
    r = resolve_composition([Term("water", 0.0, "mole_fraction")], _sample("water", "ethanol"))
    assert _fractions(r) == {"ethanol": 1.0}  # zero fractions are absent


def test_a_stated_zero_in_a_ternary_is_absence_not_a_drop():
    # x_water = 0 at the edge of a ternary scan: nothing positive is fixed, and
    # the series stands without a composition (820 series in the corpus).
    r = resolve_composition(
        [Term("water", 0.0, "mole_fraction")], _sample("water", "ethanol", "methanol")
    )
    assert isinstance(r, NoComposition)


def test_one_mole_fraction_in_a_ternary_is_kept_partial():
    r = resolve_composition(
        [Term("water", 0.3, "mole_fraction")], _sample("water", "ethanol", "methanol")
    )
    assert _fractions(r) == {"water": 0.3}
    assert r.closure == "under_determined"


def test_a_composition_closed_to_its_reported_precision_is_complete():
    # 0.3333 three times sums to 0.9999: closed within the rounding budget
    # (3 x 0.5e-4), as the validator's CMP001 counts it — not partial.
    r = resolve_composition(
        [Term(c, 0.3333, "mole_fraction") for c in ("water", "ethanol", "methanol")],
        _sample("water", "ethanol", "methanol"),
    )
    assert r.closure is None


def test_mole_fractions_over_one_are_dropped():
    r = resolve_composition(
        [Term("water", 0.7, "mole_fraction"), Term("ethanol", 0.5, "mole_fraction")],
        _sample("water", "ethanol", "methanol"),
    )
    assert r == Dropped("sum_exceeds_one")


def test_mass_fraction_binary():
    # n_w = 0.5/18.015 = 0.0277546, n_e = 0.5/46.069 = 0.0108533
    # x_w = 0.0277546 / 0.0386079 = 0.718884
    r = resolve_composition([Term("water", 0.5, "mass_fraction")], _sample("water", "ethanol"))
    assert _fractions(r)["water"] == pytest.approx(0.718884, abs=1e-6)
    assert r.sources["water"].basis == "mass_fraction"


def test_molality_in_a_single_solvent():
    # 1 mol NaCl per kg water: n_w = 1000/18.015 = 55.5093; x = 1/56.5093
    r = resolve_composition([Term("nacl", 1.0, "molality")], _sample("nacl", "water"))
    assert _fractions(r)["nacl"] == pytest.approx(1 / 56.5093, abs=1e-6)


def test_a_concentration_alone_is_kept_as_a_scalar():
    r = resolve_composition([Term("nacl", 0.5, "molar_concentration")], _sample("nacl", "water"))
    assert isinstance(r, Scalars) and r.terms[0].kind == "molar_concentration"


def test_no_terms_is_no_composition():
    assert isinstance(resolve_composition([], _sample("water", "ethanol")), NoComposition)


# --- term bookkeeping ---------------------------------------------------------


def test_two_values_for_one_component_conflict():
    r = resolve_composition(
        [Term("water", 0.379, "mole_fraction"), Term("water", 0.446, "mole_fraction")],
        _sample("water", "ethanol"),
    )
    assert r == Dropped("conflicting_terms")


def test_a_term_restated_with_the_same_value_is_one_term():
    r = resolve_composition(
        [Term("water", 0.3, "mole_fraction"), Term("water", 0.3, "mole_fraction")],
        _sample("water", "ethanol"),
    )
    assert _fractions(r) == pytest.approx({"water": 0.3, "ethanol": 0.7})


def test_a_term_naming_no_component_drops():
    r = resolve_composition(
        [Term(None, 0.3, "mole_fraction"), Term("water", 0.2, "mole_fraction")],
        _sample("water", "ethanol", "methanol"),
    )
    assert r == Dropped("term_without_component")


def test_a_term_no_route_can_use_drops_the_composition():
    # The amount per solution mass resolves the binary on its own; the ratio
    # cannot be combined with it, and storing the result would ignore it.
    r = resolve_composition(
        [
            Term("water", 3.0, "binary_solvent_amount_ratio"),
            Term("nacl", 1.0, AMOUNT_PER_SOLUTION_MASS),
        ],
        _sample("nacl", "water"),
    )
    assert r == Dropped("unused_terms")


# --- ratio route (exact pair) --------------------------------------------------


def test_binary_solvent_amount_ratio_alone():
    # n_urea/n_chcl = 2 -> 2/3, 1/3
    r = resolve_composition(
        [Term("urea", 2.0, "binary_solvent_amount_ratio")], _sample("urea", "chcl")
    )
    assert _fractions(r) == pytest.approx({"urea": 2 / 3, "chcl": 1 / 3})
    assert r.route == "ratio"


def test_binary_solvent_ratio_next_to_a_diluent_mole_fraction():
    # x_water = 0.1; the pair shares 0.9 at 2:1 -> urea 0.6, chcl 0.3
    r = resolve_composition(
        [Term("urea", 2.0, "binary_solvent_amount_ratio"), Term("water", 0.1, "mole_fraction")],
        _sample("urea", "chcl", "water", solvents=("urea", "chcl")),
    )
    assert _fractions(r) == pytest.approx({"urea": 0.6, "chcl": 0.3, "water": 0.1})
    assert r.route == "ratio"


# --- frame route (a ratio combined with other terms) ----------------------------


def test_binary_solvent_mass_ratio_with_a_total_mass_fraction():
    # w_water = 0.8; methanol:NaCl = 15:1 by mass share the other 0.2:
    # w = 0.8, 0.1875, 0.0125 -> n = 0.044407, 0.0058517, 0.00021389
    # x_water = 0.044407/0.050472 = 0.879825 (tca.2010.10.012, which used to
    # store methanol 0.96 / NaCl 0.035 and no water at all)
    r = resolve_composition(
        [Term("water", 0.8, "mass_fraction"), Term("methanol", 15.0, "binary_solvent_mass_ratio")],
        _sample("methanol", "nacl", "water", solvents=("methanol", "nacl")),
    )
    assert r.route == "frame"
    assert _fractions(r) == pytest.approx(
        {"water": 0.879825, "methanol": 0.115937, "nacl": 0.004238}, abs=1e-6
    )


def test_solute_solvent_mass_ratio_with_a_molality_share_one_kg_of_solvent():
    # per kg water: n_w = 55.5093, n_CaSO4 = 0.055, n_EAL = 52.6/135.163 = 0.389160
    # x_water = 55.5093 / 55.9535 = 0.992062 (jced.8b00093)
    r = resolve_composition(
        [Term("caso4", 0.055, "molality"), Term("eal", 0.0526, "solute_solvent_mass_ratio")],
        _sample("water", "caso4", "eal", solvents=("water",)),
    )
    assert _fractions(r) == pytest.approx(
        {"water": 0.992062, "caso4": 0.000983, "eal": 0.006955}, abs=1e-6
    )


def test_two_solute_solvent_amount_ratios():
    # per mol water: 1.0 + 0.4286 -> x_water = 1/2.4286
    r = resolve_composition(
        [
            Term("urea", 1.0, "solute_solvent_amount_ratio"),
            Term("chcl", 0.4286, "solute_solvent_amount_ratio"),
        ],
        _sample("urea", "chcl", "water", solvents=("water",)),
    )
    assert _fractions(r) == pytest.approx(
        {"water": 1 / 2.4286, "urea": 1 / 2.4286, "chcl": 0.4286 / 2.4286}
    )


def test_solute_solvent_mass_ratio_in_a_mixed_solvent():
    # solvent: w_TEAP = 0.123 within {TEAP, water}; glycine 0.085 kg per kg solvent
    # per kg solvent: n_TEAP = 123/199.187 = 0.617510, n_w = 877/18.015 = 48.6817,
    # n_gly = 85/75.067 = 1.132322 -> Σ = 50.4315, x_gly = 0.022453 (jct.2012.07.009)
    r = resolve_composition(
        [
            Term("teap", 0.123, "mass_fraction", Scope.SOLVENT),
            Term("glycine", 0.085, "solute_solvent_mass_ratio"),
        ],
        _sample("glycine", "water", "teap", solvents=("water", "teap")),
    )
    assert _fractions(r) == pytest.approx(
        {"glycine": 0.022453, "water": 0.965303, "teap": 0.012245}, abs=1e-6
    )


def test_a_lone_solute_solvent_ratio_next_to_a_share_of_the_whole():
    # DES lactic-acid:ChCl 2:1 by amount, water w = 0.0051 (fluid.2012.12.001
    # pattern, here with urea for the acid): the pair is 2/3 : 1/3 by amount,
    # M_pair = (2*60.056 + 139.62)/3 = 86.5773 g/mol; the shares fix water:
    # m = 86.5773/(1-0.0051) = 87.0211, n_w = 0.0051*87.0211/18.015 = 0.024635
    # x_w = 0.024635/1.024635 = 0.024043
    r = resolve_composition(
        [Term("water", 0.0051, "mass_fraction"), Term("urea", 2.0, "solute_solvent_amount_ratio")],
        _sample("urea", "chcl", "water", solvents=("chcl",)),
    )
    x = _fractions(r)
    assert x["water"] == pytest.approx(0.024043, abs=1e-6)
    assert x["urea"] / x["chcl"] == pytest.approx(2.0)


def test_a_share_of_one_is_the_whole_sample():
    # water at w = 1 next to a DES ratio: the DES is absent (jced.9b00436)
    r = resolve_composition(
        [Term("water", 1.0, "mass_fraction"), Term("urea", 2.0, "binary_solvent_amount_ratio")],
        _sample("chcl", "urea", "water", solvents=("chcl", "urea")),
    )
    assert _fractions(r) == {"water": 1.0}


def test_a_ratio_next_to_a_concentration_needs_the_density():
    r = resolve_composition(
        [Term("nacl", 0.3, "molar_concentration"), Term("urea", 1.09, "solute_solvent_amount_ratio")],
        _sample("urea", "nacl", "water", solvents=("water",)),
    )
    assert r == Dropped("needs_density")


def test_a_frame_without_molar_mass_says_so():
    sample = Sample(("water", "x", "y"), ("water",), {"water": 18.015, "x": None, "y": 50.0})
    r = resolve_composition(
        [Term("x", 0.1, "solute_solvent_mass_ratio"), Term("y", 0.2, "molality")], sample
    )
    assert r == Dropped("missing_molar_mass")


# --- solvent basis --------------------------------------------------------------


def test_solvent_mole_fraction_with_a_solute_mole_fraction():
    # y_methanol = 0.4 within {methanol, water}; x_NaCl = 0.2 of the whole
    # -> the solvent has 0.8: methanol 0.32, water 0.48
    r = resolve_composition(
        [Term("methanol", 0.4, "mole_fraction", Scope.SOLVENT), Term("nacl", 0.2, "mole_fraction")],
        _sample("methanol", "water", "nacl", solvents=("methanol", "water")),
    )
    assert _fractions(r) == pytest.approx({"methanol": 0.32, "water": 0.48, "nacl": 0.2})
    assert r.route == "solvent_basis"


# --- phases ----------------------------------------------------------------------


def test_liquid_x_and_vapour_y_are_two_compositions():
    r = resolve_composition(
        [
            Term("methanol", 0.04, "mole_fraction", phase="liquid"),
            Term("methanol", 0.352, "mole_fraction", phase="gas"),
        ],
        _sample("methanol", "water"),
    )
    assert isinstance(r, Phased)
    by_phase = {c.phase: c.fractions for c in r.compositions}
    assert by_phase["liquid"] == pytest.approx({"methanol": 0.04, "water": 0.96})
    assert by_phase["gas"] == pytest.approx({"methanol": 0.352, "water": 0.648})


def test_phase_tagged_and_untagged_terms_together_are_ambiguous():
    r = resolve_composition(
        [Term("methanol", 0.04, "mole_fraction", phase="liquid"), Term("water", 0.5, "mole_fraction")],
        _sample("methanol", "water", "ethanol"),
    )
    assert r == Dropped("phase_ambiguous")


# --- ThermoML end to end: when are phases kept? -----------------------------------

_METHANOL = (1, "methanol", "CH4O")
_BENZENE = (2, "benzene", "C6H6")
_HEXANE = (3, "hexane", "C6H14")


def _vle(tmp_path, variables, rows, components=(1, 2)):
    path = write_thermoml(
        tmp_path / "vle.xml",
        [_METHANOL, _BENZENE, _HEXANE],
        [
            Dataset(
                components=list(components),
                property_name="Boiling temperature at pressure P, K",
                property_group="PhaseTransition",
                constraints=[("Pressure, kPa", None, 101.325)],
                variables=variables,
                rows=rows,
            )
        ],
    )
    return ingest_thermoml(path, validate=True)


def test_thermoml_x_and_y_of_one_compound_become_phase_resolved_compositions(tmp_path):
    doc, report = _vle(
        tmp_path,
        [XTerm("Mole fraction", 1, "Liquid"), XTerm("Mole fraction", 1, "Gas")],
        [([0.04, 0.352], 340.0)],
    )
    d = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    series = d["dataset"][0]["series"][0]
    comps = {c["composition"]["phase"]: c["composition"] for c in series["condition"] if "composition" in c}
    assert set(comps) == {"liquid", "gas"}
    assert {e["compoundID"]: e["value"] for e in comps["gas"]["entry"]} == pytest.approx(
        {"methanol": 0.352, "benzene": 0.648}
    )
    axes = {x["dimensionID"]: x.get("phase") for x in d["stateSpace"][0]["inputParameter"]}
    assert axes["x_methanol_liquid"] == "liquid" and axes["x_methanol_gas"] == "gas"
    assert not report.series_dropped and not report.notes
    assert report.ok(), report.validation.errors()


def test_thermoml_phase_tags_on_different_compounds_stay_one_composition(tmp_path):
    # x of methanol "Liquid" and of hexane "Gas", output a boiling T: in the
    # corpus this is a compiler slip (an ionic liquid "in the gas"), not a
    # mixed x/y specification — one overall composition, and a note.
    doc, report = _vle(
        tmp_path,
        [XTerm("Mole fraction", 1, "Liquid"), XTerm("Mole fraction", 3, "Gas")],
        [([0.3, 0.2], 340.0)],
        components=(1, 2, 3),
    )
    d = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    series = d["dataset"][0]["series"][0]
    (comp,) = [c["composition"] for c in series["condition"] if "composition" in c]
    assert "phase" not in comp
    assert {e["compoundID"]: e["value"] for e in comp["entry"]} == pytest.approx(
        {"methanol": 0.3, "hexane": 0.2, "benzene": 0.5}
    )
    assert [n.reason for n in report.notes] == ["phase_tags_merged"]
