"""``core.quantity_rules.RULES`` has a row — a decision — for every QuantityKind.

The table used to be six frozensets with a fallback: a kind in none of them was
treated as a global property with no appliesTo, no molar basis and no
reference state. That is the right answer for most kinds and the wrong one for
some, and nothing told the difference — v3.3.1 and v3.3.2 added 39 kinds, and
each one either got classified or silently defaulted. Now a new kind without a
row fails here, before it can reach a document.
"""

from __future__ import annotations

import pytest

from fairfluids.core import quantity_rules as R
from fairfluids.core.lib import QuantityKind


def test_every_quantity_kind_has_a_row():
    missing = sorted(q.value for q in set(QuantityKind) - set(R.RULES))
    assert not missing, f"QuantityKinds without a quantity_rules row: {missing}"


def test_a_kind_without_a_row_fails_loudly(monkeypatch):
    monkeypatch.delitem(R.RULES, QuantityKind.DENSITY)
    with pytest.raises(LookupError, match="no row"):
        R.applies_to_rule("density")


def test_a_string_that_is_no_quantity_kind_gets_the_safe_defaults():
    assert R.applies_to_rule("densty") is R.AppliesTo.FORBIDDEN
    assert R.quantity_group("densty") is None
    assert not R.may_carry_molar_basis("densty")
    assert R.default_reference_state(None) is None


def test_a_reference_state_is_required_exactly_where_a_default_is_stated():
    for quantity, rule in R.RULES.items():
        assert R.requires_reference_state(quantity) == (rule.reference is not None)


@pytest.mark.parametrize("quantity,expected", [
    ("mole_fraction", R.AppliesTo.REQUIRED),
    ("temperature", R.AppliesTo.FORBIDDEN),
    ("apparent_molar_volume", R.AppliesTo.OPTIONAL),
    ("partial_molar_volume", R.AppliesTo.REQUIRED),
])
def test_recorded_decisions(quantity, expected):
    assert R.applies_to_rule(quantity) is expected


def test_measurement_parameters():
    params = {q.value for q, r in R.RULES.items() if r.group is R.QuantityGroup.MEASUREMENT_PARAMETER}
    assert params == {"wavelength", "frequency", "shear_rate"}
