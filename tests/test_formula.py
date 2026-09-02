"""Offline molar mass from molecular formula."""

import pytest

from fairfluids.enrichment.formula import molar_mass_from_formula as mm


@pytest.mark.parametrize(
    "formula, expected",
    [
        ("H2O", 18.015),
        ("CH4O", 32.04),          # methanol
        ("C2H6O", 46.07),         # ethanol
        ("CH4N2O", 60.06),        # urea
        ("C5H14ClNO", 139.62),    # choline chloride
        ("C3H8O3", 92.09),        # glycerol
        ("NaCl", 58.44),
        ("Ca(NO3)2", 164.09),     # nested group multiplier
        ("C6H12O6", 180.16),      # glucose
    ],
)
def test_known_molar_masses(formula, expected):
    got = mm(formula)
    assert got == pytest.approx(expected, abs=0.05)


@pytest.mark.parametrize("formula", ["C5H14NO+", "Cl-", "SO4-2", "Ca+2"])
def test_ionic_charge_is_stripped(formula):
    # A trailing charge must not break parsing (electron mass is negligible).
    assert mm(formula) is not None
    assert mm(formula) > 0


def test_charge_matches_neutral_mass():
    assert mm("Cl-") == pytest.approx(mm("Cl"), abs=1e-6)


@pytest.mark.parametrize("bad", ["", None, "H2O.2H2O", "Xz2", "C2H6O(", "))", "foo"])
def test_unparseable_returns_none(bad):
    assert mm(bad) is None


def test_parentheses_group_multiplier():
    # (NH4)2SO4 = 2*(14.007+4*1.008) + 32.06 + 4*15.999
    assert mm("(NH4)2SO4") == pytest.approx(132.14, abs=0.1)
