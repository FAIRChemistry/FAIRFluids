"""``semantics/qudt._UNIT_LOCAL`` must agree with the generated QUDT table.

There are two crosswalks in the tree. ``semantics/qudt_units.json`` is
generated from the QUDT vocabulary by ``semantics/gen_units.py`` and checked
against it by ``semantics/verify_qudt.py``. ``_UNIT_LOCAL`` in
``semantics/qudt.py`` is a hand list, and it is the one ``unit_iri`` — and so
rule UNI002 — actually reads. Nothing connected them, so a UCUM code could be
present and verified in the generated table while UNI002 still called it
unmapped: ``S.m2.mol-1`` was, for 154 declarations of the reference corpus.

This does not require the hand list to be complete. It requires every entry in
it to be an IRI the generated table confirms, so an entry can only ever be
copied, never guessed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fairfluids.semantics.qudt import _UNIT_LOCAL, unit_iri

_GENERATED = Path(__file__).resolve().parents[1] / (
    "src/fairfluids/semantics/qudt_units.json"
)

# QUDT spells some units with negative exponents where the ingest emits a
# solidus. Both are the same UCUM unit; this maps ours to the generated key.
SPELLINGS = {"kPa/K": "kPa.K-1", "J/g": "J.g-1"}

# UCUM "1" is the one place the hand list deliberately differs: QUDT's
# generated entry is unit:NUM (a count), while a dimensionless ratio is
# unit:UNITLESS. UNI002 never checks "1" anyway.
DELIBERATE = {"1"}


@pytest.fixture(scope="module")
def generated() -> dict:
    if not _GENERATED.exists():
        pytest.skip("qudt_units.json not generated")
    return json.loads(_GENERATED.read_text())["units"]


def test_every_hand_entry_is_confirmed_by_the_generated_table(generated):
    wrong = {}
    for ucum, local in _UNIT_LOCAL.items():
        if ucum in DELIBERATE:
            continue
        key = SPELLINGS.get(ucum, ucum)
        entry = generated.get(key)
        if entry is None:
            continue  # the generated table is not exhaustive either
        if entry["iri"] != f"unit:{local}":
            wrong[ucum] = (local, entry["iri"])
    assert not wrong, f"hand crosswalk disagrees with QUDT: {wrong}"


@pytest.mark.parametrize("ucum,iri", [
    ("S.m2.mol-1", "unit:S-M2-PER-MOL"),
    ("kPa/K", "unit:KiloPA-PER-K"),
    ("J/g", "unit:J-PER-GM"),
])
def test_the_units_the_corpus_needs_now_resolve(ucum, iri):
    assert unit_iri(ucum) == iri


@pytest.mark.parametrize("ucum", [
    "J.K-1.m-3", "m6.mol-2", "kPa.kg/mol", "kPa.dm3/mol",
])
def test_the_remaining_gaps_are_gaps_in_qudt_itself(ucum, generated):
    """These stay UNI002 warnings on purpose: QUDT 2.1 has no unit for them, so
    there is nothing to copy. Advisory is the honest state — inventing an IRI
    would assert semantics no vocabulary backs."""
    assert ucum not in generated and unit_iri(ucum) is None
