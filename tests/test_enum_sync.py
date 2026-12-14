"""Sets of enum values are read from the generated enums, not retyped.

The validator, the resolver and the table ingest each kept a literal copy of
the CompositionType and UncertaintyType values. A rename in the spec would
have left every copy silently matching nothing — the check it guards switched
off without a failure. They are derived from ``core.lib`` now; the one place
that has to stay a literal (a pydantic ``Literal`` in the table mapping spec)
is held to the enum here.
"""

from __future__ import annotations

from typing import get_args

import pandas as pd

from fairfluids.core.lib import CompositionClosure, CompositionType, UncertaintyType


def test_the_mapping_spec_offers_exactly_the_composition_types():
    # Every fraction type, plus molality: a basis a mapping may *state*, which
    # is converted and never stored as a Composition type (audit §7.17).
    from fairfluids.ingest.tabular.spec import MOLALITY, CompositionSpec

    literal = CompositionSpec.model_fields["type"].annotation
    assert set(get_args(literal)) == {t.value for t in CompositionType} | {MOLALITY}


def test_the_validator_reads_the_enums():
    from fairfluids.validation.rules import composition, units

    assert composition._FRACTIONS == {t.value for t in CompositionType}
    assert CompositionClosure.COMPLETE.value in composition._COMPLETE
    assert units._EXPANDED == UncertaintyType.EXPANDED_UNCERTAINTY.value
    assert units._INTERVAL_TYPES <= {t.value for t in UncertaintyType}


def test_a_unitless_et30_column_is_not_taken_as_dimensionless():
    """ET(30) is an energy per mole (kcal/mol). The scaffold used to fill in
    unit 1 for a header without a unit; it must leave the column for a human."""
    from fairfluids.ingest.tabular.scaffold import scaffold_spec

    df = pd.DataFrame({"T [K]": [298.15], "et30": [52.0], "refractive_index": [1.47]})
    spec, notes = scaffold_spec(df)
    assert spec.columns["et30"].role == "ignore"
    assert any("et30" in n and "no unit" in n for n in notes)
    assert spec.columns["refractive_index"].unit == "1"


def test_the_nile_red_scale_is_an_energy_of_its_own():
    """E_NR and ET(30) are both kcal/mol and run in opposite directions, so a
    value must never move from one to the other."""
    from fairfluids.core.lib import QuantityKind
    from fairfluids.ingest.tabular import build_document

    df = pd.DataFrame({"T": [298.15], "p": [49.29]})
    doc = build_document(df, {
        "compounds": {"chcl": {}, "gly": {}},
        "composition": {"type": "mole_fraction", "entry": {"chcl": 0.33, "gly": 0.67}},
        "columns": {"T": {"role": "input", "quantity": "temperature", "unit": "K"},
                    "p": {"role": "output", "quantity": "nile_red_polarity", "unit": "kcal/mol"}},
    })
    out = doc.stateSpace[0].outputProperty[0]
    assert out.quantity == QuantityKind.NILE_RED_POLARITY != QuantityKind.ET30
    assert out.unit.ucumCode == "kcal/mol"
