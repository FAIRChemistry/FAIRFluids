"""Unit tests for the composition → mole-fraction converters."""

import pytest

# fairfluids.analysis pulls in scipy/sympy via its regression subpackage.
pytest.importorskip("scipy")
pytest.importorskip("sympy")

from fairfluids.analysis.composition import (
    complete_mole_fractions,
    mole_fractions_from_binary_solvent_amount_ratio,
    mole_fractions_from_solute_solvent_amount_ratios,
    mole_fractions_from_solute_solvent_mass_ratios,
    to_mole_fractions,
)


# --- to_mole_fractions --------------------------------------------------------


def test_mole_fraction_one_missing_completion():
    fracs, status = to_mole_fractions(
        ["a", "b", "c"], {"a": (0.2, "mole_fraction"), "b": (0.3, "mole_fraction")}, {}
    )
    assert status == "mole_fraction"
    assert fracs["c"] == pytest.approx(0.5)
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_mass_fraction_needs_and_uses_molar_mass():
    # Water/ethanol 50:50 by mass.
    mm = {"water": 18.015, "ethanol": 46.07}
    none_res, status = to_mole_fractions(
        ["water", "ethanol"],
        {"water": (0.5, "mass_fraction"), "ethanol": (0.5, "mass_fraction")},
        {"water": None, "ethanol": 46.07},
    )
    assert none_res is None and status == "missing_molar_mass"

    fracs, status = to_mole_fractions(
        ["water", "ethanol"],
        {"water": (0.5, "mass_fraction"), "ethanol": (0.5, "mass_fraction")},
        mm,
    )
    assert status == "mass_fraction"
    assert fracs["water"] == pytest.approx((0.5 / 18.015) / (0.5 / 18.015 + 0.5 / 46.07))
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_mass_fraction_one_missing_completes():
    # Ternary, two of three mass fractions reported → the third completes.
    mm = {"a": 100.0, "b": 50.0, "c": 200.0}
    fracs, status = to_mole_fractions(
        ["a", "b", "c"], {"a": (0.5, "mass_fraction"), "b": (0.3, "mass_fraction")}, mm
    )
    assert status == "mass_fraction"
    wa, wb, wc = 0.5, 0.3, 0.2  # c completes to 1 − Σw
    den = wa / 100 + wb / 50 + wc / 200
    assert fracs["a"] == pytest.approx((wa / 100) / den)
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_mass_fraction_two_missing_is_under_determined():
    # Bug 1: only one of three mass fractions reported. Old code normalised to a
    # fabricated {a: 1.0} marked complete; now it is honestly under-determined.
    mm = {"a": 100.0, "b": 50.0, "c": 200.0}
    fracs, status = to_mole_fractions(["a", "b", "c"], {"a": (0.4, "mass_fraction")}, mm)
    assert fracs is None
    assert status == "under_determined"


def test_mixed_mole_and_mass_fraction_one_unknown_handcomputed():
    # Mixed basis: A by mole fraction, B by mass fraction, C unreported.
    # M_A=100, M_B=50, M_C=200; x_A=0.2, w_B=0.3.  Hand-solved (|U|=1):
    #   M̄ = (0.2·100 + 200·0.8) / (1 − 0.3 + 200·0.3/50) = 180/1.9 = 94.7368
    #   x_B = 0.3·M̄/50 = 0.568421,  x_C = 1 − 0.2 − M̄·(0.3/50) = 0.231579
    mm = {"a": 100.0, "b": 50.0, "c": 200.0}
    fracs, status = to_mole_fractions(
        ["a", "b", "c"], {"a": (0.2, "mole_fraction"), "b": (0.3, "mass_fraction")}, mm
    )
    assert status == "mole_mass_fraction"
    assert fracs["a"] == pytest.approx(0.2)
    assert fracs["b"] == pytest.approx(0.568421, rel=1e-5)
    assert fracs["c"] == pytest.approx(0.231579, rel=1e-5)
    assert sum(fracs.values()) == pytest.approx(1.0)
    # Cross-check: the recovered mass fraction of B round-trips.
    mbar = sum(fracs[c] * mm[c] for c in mm)
    assert fracs["b"] * mm["b"] / mbar == pytest.approx(0.3, rel=1e-6)


def test_mixed_mole_and_mass_fraction_fully_covered():
    # Binary, both components reported but in different bases (|U|=0). The mole
    # fraction alone determines the binary; the mass fraction round-trips.
    mm = {"a": 40.0, "b": 80.0}
    fracs, status = to_mole_fractions(
        ["a", "b"], {"a": (0.25, "mole_fraction"), "b": (0.857142857, "mass_fraction")}, mm
    )
    assert status == "mole_mass_fraction"
    assert fracs["a"] == pytest.approx(0.25, rel=1e-6)
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_mixed_mole_and_mass_fraction_missing_molar_mass_bails():
    fracs, status = to_mole_fractions(
        ["a", "b", "c"],
        {"a": (0.2, "mole_fraction"), "b": (0.3, "mass_fraction")},
        {"a": 100.0, "b": None, "c": 200.0},
    )
    assert fracs is None and status == "missing_molar_mass"


def test_molality_single_solvent():
    # 1 mol solute per kg water.
    fracs, status = to_mole_fractions(
        ["solute", "water"], {"solute": (1.0, "molality")}, {"water": 18.015, "solute": 100.0}
    )
    n_water = 1000.0 / 18.015
    assert status == "molality"
    assert fracs["solute"] == pytest.approx(1.0 / (1.0 + n_water))
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_molality_multi_solvent_is_flagged():
    fracs, status = to_mole_fractions(
        ["s", "w1", "w2"], {"s": (1.0, "molality")}, {"w1": 18.0, "w2": 32.0, "s": 100.0}
    )
    assert fracs is None and status == "molality_multi_solvent"


def test_volume_fraction_needs_density():
    fracs, status = to_mole_fractions(
        ["a", "b"], {"a": (0.5, "volume_fraction"), "b": (0.5, "volume_fraction")}, {}
    )
    assert fracs is None and status == "needs_density"


# --- binary-solvent amount ratio ---------------------------------------------


def test_binary_solvent_ratio_with_known_partner():
    # urea:ChCl = 2, ChCl known at 0.031 (total basis); water completes.
    derived = mole_fractions_from_binary_solvent_amount_ratio(
        2.0, "urea", "chcl", {"chcl": 0.031}
    )
    assert derived == {"urea": pytest.approx(0.062)}  # only the unknown partner


def test_binary_solvent_ratio_with_diluent():
    # water (diluent) known at 0.152; solvent pair shares the remainder 0.848.
    derived = mole_fractions_from_binary_solvent_amount_ratio(
        2.0, "urea", "chcl", {"water": 0.152}, diluent_mole_fraction=0.152
    )
    assert derived["chcl"] == pytest.approx(0.848 / 3)
    assert derived["urea"] == pytest.approx(2 * 0.848 / 3)


def test_binary_solvent_ratio_pure():
    derived = mole_fractions_from_binary_solvent_amount_ratio(2.0, "urea", "chcl", {})
    assert derived["urea"] == pytest.approx(2 / 3)
    assert derived["chcl"] == pytest.approx(1 / 3)


def test_binary_solvent_ratio_negative_raises():
    with pytest.raises(ValueError):
        mole_fractions_from_binary_solvent_amount_ratio(-1.0, "a", "b", {})


# --- solute/solvent ratios ----------------------------------------------------


def test_solute_solvent_amount_ratio():
    # n_solute/n_solvent = 4  ->  x_solute = 4/5, x_solvent = 1/5
    fracs = mole_fractions_from_solute_solvent_amount_ratios(
        {"glycerol": 4.0}, "chcl", ["glycerol", "chcl"]
    )
    assert fracs["glycerol"] == pytest.approx(0.8)
    assert fracs["chcl"] == pytest.approx(0.2)


def test_solute_solvent_mass_ratio_uses_molar_masses():
    fracs = mole_fractions_from_solute_solvent_mass_ratios(
        {"glycerol": 4.0}, "tmacl", {"glycerol": 92.09, "tmacl": 109.6}, ["glycerol", "tmacl"]
    )
    n_g, n_s = 4.0 / 92.09, 1.0 / 109.6
    assert fracs["glycerol"] == pytest.approx(n_g / (n_g + n_s))
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_solute_solvent_mass_ratio_missing_molar_mass_returns_none():
    assert (
        mole_fractions_from_solute_solvent_mass_ratios(
            {"g": 4.0}, "s", {"g": None, "s": 100.0}, ["g", "s"]
        )
        is None
    )


def test_complete_mole_fractions():
    assert complete_mole_fractions(["a", "b"], {"a": 0.3})["b"] == pytest.approx(0.7)


# --- mixed basis: molality solute + solvent-side fractions -------------------

_MM = {"nacl": 58.44, "water": 18.015, "ethanol": 46.07}


def test_mixed_molality_plus_solvent_mass_fractions():
    """1 kg solvent = 0.6 water + 0.4 ethanol; 2 mol/kg NaCl. Hand-computed."""
    fracs, status = to_mole_fractions(
        ["nacl", "water", "ethanol"],
        {"nacl": (2.0, "molality"), "water": (0.6, "mass_fraction"),
         "ethanol": (0.4, "mass_fraction")},
        _MM, solvent_ids=["water", "ethanol"],
    )
    assert status == "molality_solvent_composition"
    w, e, n = 600 / 18.015, 400 / 46.07, 2.0
    t = w + e + n
    assert fracs["water"] == pytest.approx(w / t, rel=1e-9)
    assert fracs["ethanol"] == pytest.approx(e / t, rel=1e-9)
    assert fracs["nacl"] == pytest.approx(n / t, rel=1e-9)
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_mixed_molality_plus_solvent_mole_fractions():
    fracs, status = to_mole_fractions(
        ["nacl", "water", "ethanol"],
        {"nacl": (1.0, "molality"), "water": (0.7, "mole_fraction"),
         "ethanol": (0.3, "mole_fraction")},
        _MM, solvent_ids=["water", "ethanol"],
    )
    assert status == "molality_solvent_composition"
    mean_m = 0.7 * 18.015 + 0.3 * 46.07
    n_tot = 1000.0 / mean_m
    w, e, n = 0.7 * n_tot, 0.3 * n_tot, 1.0
    t = w + e + n
    assert fracs["water"] == pytest.approx(w / t, rel=1e-9)
    assert fracs["nacl"] == pytest.approx(n / t, rel=1e-9)
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_mixed_molality_infers_solvents_without_ids():
    """Absent <Solvent> membership, the fraction-reported compounds are the solvents."""
    fracs, status = to_mole_fractions(
        ["nacl", "water", "ethanol"],
        {"nacl": (2.0, "molality"), "water": (0.6, "mass_fraction"),
         "ethanol": (0.4, "mass_fraction")},
        _MM,  # no solvent_ids
    )
    assert status == "molality_solvent_composition"
    assert sum(fracs.values()) == pytest.approx(1.0)


def test_mixed_molality_plus_concentration_still_needs_density():
    """A density-based basis in the mix stays unresolvable (no densities)."""
    fracs, status = to_mole_fractions(
        ["nacl", "water"],
        {"nacl": (1.0, "molality"), "water": (5.0, "molar_concentration")},
        _MM, solvent_ids=["water"],
    )
    assert fracs is None
    assert status == "needs_density"


def test_mixed_molality_missing_solvent_molar_mass_bails():
    fracs, status = to_mole_fractions(
        ["nacl", "water", "unknown"],
        {"nacl": (1.0, "molality"), "water": (0.5, "mass_fraction"),
         "unknown": (0.5, "mass_fraction")},
        {"nacl": 58.44, "water": 18.015, "unknown": None},
        solvent_ids=["water", "unknown"],
    )
    assert fracs is None  # cannot apportion without the solvent molar mass


def test_mixed_molality_with_fraction_solute_bails():
    """A solute reported by mass fraction (non-solvent) mixed with a molality
    solute has no common reference frame -> not resolved (dropped upstream)."""
    fracs, status = to_mole_fractions(
        ["urea", "nacl", "water"],
        {"urea": (0.2, "mass_fraction"), "nacl": (1.5, "molality")},
        {"urea": 60.06, "nacl": 58.44, "water": 18.015},
        solvent_ids=["water"],  # only water is a solvent; urea fraction is a solute
    )
    assert fracs is None
    assert status == "mixed_basis"


# --- solvent-basis composition + total-basis solute (eSolventComposition) -----

_MM2 = {"water": 18.015, "ethanol": 46.07, "salt": 58.44, "il": 130.0}


def test_solvent_solute_mole_basis():
    """Solvent mole fractions + solute mole fraction — pure mole accounting."""
    from fairfluids.analysis.composition import solvent_solute_to_mole_fractions
    r = solvent_solute_to_mole_fractions(
        ["water", "ethanol", "il"],
        {"water": (0.7, "mole_fraction"), "ethanol": (0.3, "mole_fraction")},
        {"il": (0.2, "mole_fraction")}, {}, ["water", "ethanol"],
    )
    assert r["water"] == pytest.approx(0.56) and r["ethanol"] == pytest.approx(0.24)
    assert r["il"] == pytest.approx(0.2) and sum(r.values()) == pytest.approx(1.0)


def test_solvent_solute_mass_basis_handcomputed():
    """Solvent mass fractions + solute mass fraction — 1 kg total mass frame."""
    from fairfluids.analysis.composition import solvent_solute_to_mole_fractions
    r = solvent_solute_to_mole_fractions(
        ["water", "ethanol", "salt"],
        {"water": (0.6, "mass_fraction"), "ethanol": (0.4, "mass_fraction")},
        {"salt": (0.1, "mass_fraction")}, _MM2, ["water", "ethanol"],
    )
    yw = (0.6 / 18.015) / (0.6 / 18.015 + 0.4 / 46.07)
    ye = 1 - yw
    nsol = 0.9 / (yw * 18.015 + ye * 46.07)
    mw, me, ms = yw * nsol, ye * nsol, 0.1 / 58.44
    t = mw + me + ms
    assert r["water"] == pytest.approx(mw / t, rel=1e-9)
    assert r["salt"] == pytest.approx(ms / t, rel=1e-9)
    assert sum(r.values()) == pytest.approx(1.0)


def test_solvent_mass_solute_mole_basis():
    from fairfluids.analysis.composition import solvent_solute_to_mole_fractions
    r = solvent_solute_to_mole_fractions(
        ["water", "ethanol", "il"],
        {"water": (0.6, "mass_fraction"), "ethanol": (0.4, "mass_fraction")},
        {"il": (0.15, "mole_fraction")}, _MM2, ["water", "ethanol"],
    )
    assert r["il"] == pytest.approx(0.15) and sum(r.values()) == pytest.approx(1.0)


def test_solvent_solute_volume_basis_bails():
    """Volume-basis solvent needs densities → not converted."""
    from fairfluids.analysis.composition import solvent_solute_to_mole_fractions
    r = solvent_solute_to_mole_fractions(
        ["water", "ethanol", "il"],
        {"water": (0.6, "volume_fraction"), "ethanol": (0.4, "volume_fraction")},
        {"il": (0.2, "mole_fraction")}, _MM2, ["water", "ethanol"],
    )
    assert r is None


def test_solution_molality_binary_handcomputed():
    """`Ratio of amount of solute to mass of solution` (mol/kg solution) → x, one
    implied solvent, molar masses only (no density)."""
    from fairfluids.analysis.composition import solution_molality_to_mole_fractions
    # 2 mol NaCl per kg of solution; water is the implied solvent.
    r = solution_molality_to_mole_fractions(
        ["nacl", "water"], {"nacl": 2.0}, {"nacl": 58.44, "water": 18.015}
    )
    n_s = 2.0
    n_w = (1000.0 - 2.0 * 58.44) / 18.015
    assert r["nacl"] == pytest.approx(n_s / (n_s + n_w), rel=1e-9)
    assert sum(r.values()) == pytest.approx(1.0)


def test_solution_molality_guards():
    from fairfluids.analysis.composition import solution_molality_to_mole_fractions
    # Multiple non-solute components → cannot apportion.
    assert solution_molality_to_mole_fractions(
        ["a", "w1", "w2"], {"a": 1.0}, {"a": 50.0, "w1": 18.0, "w2": 32.0}
    ) is None
    # Solute mass exceeds 1 kg of solution → inconsistent.
    assert solution_molality_to_mole_fractions(
        ["a", "w"], {"a": 20.0}, {"a": 100.0, "w": 18.015}
    ) is None
    # Missing molar mass.
    assert solution_molality_to_mole_fractions(
        ["a", "w"], {"a": 1.0}, {"a": None, "w": 18.015}
    ) is None


def test_solution_mass_with_mole_fractions_ternary_handcomputed():
    """b_soln solute + a total-basis mole fraction + one unknown (|U|=1)."""
    from fairfluids.analysis.composition import solution_mass_with_mole_fractions
    mm = {"a": 100.0, "water": 18.015, "c": 76.09}
    r = solution_mass_with_mole_fractions(
        ["a", "water", "c"], {"a": 1.0}, {"water": 0.5}, mm
    )
    denom = 1.0 + 1.0 * (76.09 - 100.0) / 1000.0
    mbar = (0.5 * 18.015 + 76.09 * 0.5) / denom
    n_a = 1.0 * mbar / 1000.0
    n_c = 1.0 - 0.5 - mbar * 1.0 / 1000.0
    assert r["a"] == pytest.approx(n_a, rel=1e-9)
    assert r["water"] == pytest.approx(0.5, rel=1e-9)
    assert r["c"] == pytest.approx(n_c, rel=1e-9)
    assert sum(r.values()) == pytest.approx(1.0)
    # round-trip: β = 1000·x_a / mean molar mass
    mbar2 = sum(r[c] * mm[c] for c in mm)
    assert 1000.0 * r["a"] / mbar2 == pytest.approx(1.0, rel=1e-6)


def test_solution_mass_with_mole_fractions_two_unknown_bails():
    from fairfluids.analysis.composition import solution_mass_with_mole_fractions
    # b_soln solute only, two components with no term → under-determined.
    assert solution_mass_with_mole_fractions(
        ["a", "b", "c"], {"a": 1.0}, {}, {"a": 100.0, "b": 50.0, "c": 76.0}
    ) is None


def test_solvent_amount_per_mass_mole_basis_handcomputed():
    """`Solvent: Ratio of amount of component to mass of solvent` (mol/kg solvent)
    → solvent-internal mole fractions; binary solvent, one implied co-solvent."""
    from fairfluids.analysis.composition import solvent_amount_per_mass_mole_basis
    # 3 mol urea per kg of solvent; water is the co-solvent.
    y = solvent_amount_per_mass_mole_basis(
        {"urea": 3.0}, ["urea", "water"], {"urea": 60.06, "water": 18.015}
    )
    n_u = 3.0
    n_w = (1000.0 - 3.0 * 60.06) / 18.015
    assert y["urea"] == pytest.approx(n_u / (n_u + n_w), rel=1e-9)
    assert sum(y.values()) == pytest.approx(1.0)
    # Non-binary (two implied co-solvents) → not handled.
    assert solvent_amount_per_mass_mole_basis(
        {"u": 3.0}, ["u", "w", "x"], {"u": 60.06, "w": 18.015, "x": 46.07}
    ) is None


def test_solvent_molality_mole_basis_handcomputed():
    """Solvent: Molality (binary) → solvent-internal mole fractions."""
    from fairfluids.analysis.composition import solvent_molality_mole_basis
    MM = {"water": 18.015, "ethanol": 46.07}
    y = solvent_molality_mole_basis({"water": 5.0}, ["water", "ethanol"], MM)
    n_co = 1000.0 / 46.07
    tot = 5.0 + n_co
    assert y["water"] == pytest.approx(5.0 / tot, rel=1e-9)
    assert y["ethanol"] == pytest.approx(n_co / tot, rel=1e-9)
    assert sum(y.values()) == pytest.approx(1.0)
    # non-binary solvent → not handled
    assert solvent_molality_mole_basis({"water": 5.0}, ["water", "ethanol", "acetone"], MM) is None
