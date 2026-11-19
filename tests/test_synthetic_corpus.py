"""A synthetic corpus that runs in CI: every composition path, every invariant.

The real guard (``test_corpus_coverage.py``) sweeps the ThermoML reference
corpus — which stays out of git (audit decision 7.4), so in CI it skips and
the invariants it protects went unchecked there. This file is its stand-in:
one synthetic ThermoML case per composition path the ingest resolves, drops or
disregards, each held to the same invariants as the corpus sweep:

* the document validates without ERROR (writers produce valid documents);
* every stored composition is a mole fraction (decision 7.2) with Σ ≤ 1
  within the reported precision (never Σ > 1);
* the outcome is the documented one — complete, kept partial with its
  closure marker, or dropped with its reason in the IngestReport.

A new composition path in the builder gets a case here.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from fairfluids.core.precision import rounding_budget
from fairfluids.ingest.thermoml import ingest_thermoml
from fixtures_thermoml import Dataset, Term, write_thermoml

UREA = (1, "urea", "CH4N2O")
CHCL = (2, "choline chloride", "C5H14ClNO")
WATER = (3, "water", "H2O")
GLYCEROL = (4, "glycerol", "C3H8O3")
ETHANOL = (5, "ethanol", "C2H6O")
NACL = (6, "sodium chloride", "ClNa")


@dataclass(frozen=True)
class Case:
    name: str
    compounds: tuple
    dataset: Dataset
    outcome: str  # "complete" | "partial:<closure>" | "dropped:<reason>" | "disregarded"


def _t(*terms: Term) -> list[Term]:
    return [Term("Temperature, K"), *terms]


CASES = [
    Case("mole fraction, one implied", (WATER, ETHANOL),
         Dataset(components=[3, 5], variables=_t(Term("Mole fraction", 5)),
                 rows=[([298.15, 0.2], 1.0)]), "complete"),
    Case("mass fraction ternary", (WATER, ETHANOL, GLYCEROL),
         Dataset(components=[3, 5, 4], constraints=[("Temperature, K", None, 298.15)],
                 variables=[Term("Mass fraction", 3), Term("Mass fraction", 5)],
                 rows=[([0.4, 0.3], 1.0)]), "complete"),
    Case("molality binary", (UREA, WATER),
         Dataset(components=[1, 3], solvents=[3],
                 constraints=[("Molality, mol/kg", 1, 1.5)],
                 variables=_t(), rows=[([298.15], 1.0)]), "complete"),
    Case("solvent-basis mole fraction + diluent", (UREA, CHCL, WATER),
         Dataset(components=[1, 2, 3], solvents=[1, 2],
                 constraints=[("Solvent: Mole fraction", 2, 0.3333)],
                 variables=_t(Term("Mole fraction", 3)),
                 rows=[([298.15, 0.1], 1.0)]), "complete"),
    Case("binary solvent amount ratio", (UREA, CHCL),
         Dataset(components=[1, 2], solvents=[1, 2],
                 constraints=[("Solvent: Amount ratio of component to other component "
                               "of binary solvent", 1, 2.0)],
                 variables=_t(), rows=[([298.15], 1.0)]), "complete"),
    Case("solute/solvent amount ratio", (GLYCEROL, CHCL),
         Dataset(components=[4, 2], solvents=[2],
                 constraints=[("Amount ratio of solute to solvent", 4, 2.0)],
                 variables=_t(), rows=[([298.15], 1.0)]), "complete"),
    Case("solute/solvent mass ratio", (GLYCEROL, CHCL),
         Dataset(components=[4, 2], solvents=[2],
                 constraints=[("Mass ratio of solute to solvent", 4, 2.0)],
                 variables=_t(), rows=[([298.15], 1.0)]), "complete"),
    Case("solute per solution mass", (NACL, WATER),
         Dataset(components=[6, 3],
                 variables=_t(Term("Ratio of amount of solute to mass of solution, "
                                   "mol/kg", 6)),
                 rows=[([298.15, 2.0], 1.0)]), "complete"),
    Case("solvent amount per solvent mass + molality", (UREA, WATER, NACL),
         Dataset(components=[1, 3, 6], solvents=[1, 3],
                 variables=_t(Term("Solvent: Ratio of amount of component to mass of "
                                   "solvent, mol/kg", 1), Term("Molality, mol/kg", 6)),
                 rows=[([298.15, 3.0, 2.0], 1.0)]), "complete"),
    Case("under-determined ternary", (WATER, ETHANOL, GLYCEROL),
         Dataset(components=[3, 5, 4], variables=_t(Term("Mole fraction", 3)),
                 rows=[([298.15, 0.3], 1.0)]), "partial:under_determined"),
    Case("mixed basis", (UREA, NACL, WATER),
         Dataset(components=[1, 6, 3], solvents=[3],
                 constraints=[("Mass fraction", 1, 0.2), ("Molality, mol/kg", 6, 1.5)],
                 variables=_t(), rows=[([298.15], 1.0)]), "dropped:mixed_basis"),
    Case("sum exceeds one", ((6, "tetrahydrofuran", "C4H8O"), (1, "emim bf4", "C6H11BF4N2"),
                             WATER),
         Dataset(components=[6, 1, 3],
                 constraints=[("Mole fraction", 6, 0.887), ("Mole fraction", 1, 0.3)],
                 variables=_t(), rows=[([298.15], 1.0)]), "dropped:*"),
    Case("final mole fraction of solute", (UREA, WATER),
         Dataset(components=[1, 3], solvents=[3],
                 variables=_t(Term("Final mole fraction of solute", 1)),
                 rows=[([298.15, 0.2], 1.0)]), "disregarded"),
]


@pytest.fixture(scope="module")
def ingested(tmp_path_factory):
    out = {}
    root = tmp_path_factory.mktemp("synthetic_corpus")
    for i, case in enumerate(CASES):
        path = write_thermoml(
            root / f"case_{i}.xml", list(case.compounds), [case.dataset],
            doi=f"10.0000/synthetic-{i}",
        )
        out[case.name] = ingest_thermoml(path)
    return out


def _compositions(doc):
    for ds in doc.dataset:
        for series in ds.series:
            for cond in series.condition or []:
                if cond.composition is not None:
                    yield cond.composition


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_every_composition_path_keeps_the_corpus_invariants(case, ingested):
    doc, report = ingested[case.name]
    assert report.ok(), [str(i) for i in report.validation.errors()]

    for comp in _compositions(doc):
        assert comp.type.value == "mole_fraction"
        values = [e.value for e in comp.entry]
        assert sum(values) <= 1.0 + rounding_budget(values), (case.name, values)

    kind, _, detail = case.outcome.partition(":")
    compositions = list(_compositions(doc))
    if kind == "complete":
        assert compositions and all(
            c.closure is None or c.closure.value == "complete" for c in compositions
        )
        assert not report.lost_anything
    elif kind == "partial":
        assert compositions and {c.closure.value for c in compositions if c.closure} == {detail}
    elif kind == "dropped":
        assert not compositions and report.series_dropped
        if detail != "*":
            assert {d.reason for d in report.series_dropped} == {detail}
    elif kind == "disregarded":
        assert doc.dataset == []
        assert [d.reason for d in report.datasets_dropped] == ["out_of_scope_composition"]


def test_the_synthetic_corpus_covers_every_outcome():
    kinds = {c.outcome.partition(":")[0] for c in CASES}
    assert kinds == {"complete", "partial", "dropped", "disregarded"}
