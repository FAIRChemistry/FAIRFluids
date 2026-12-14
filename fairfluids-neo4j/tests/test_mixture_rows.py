"""assemble_mixture_rows: the composition rules behind GraphQuery.mixture_table."""

import pytest
from fairfluids_neo4j.query import assemble_mixture_rows

CHCL, GLY, WATER = "CHCL-KEY", "GLY-KEY", "WATER-KEY"
RESOLVED = [
    {"query": "choline chloride", "inchikey": CHCL, "name": "choline chloride"},
    {"query": "glycerol", "inchikey": GLY, "name": "glycerol"},
    {"query": "water", "inchikey": WATER, "name": "water"},
]
X = ["mole_fraction(choline chloride)", "mole_fraction(glycerol)", "mole_fraction(water)"]


def record(members, fractions=(), *, T=303.15, p=101.325, value=0.1, closures=(), **extra):
    row = {
        "members": list(members),
        "T": [[T, "K"]],
        "p": [] if p is None else [[p, "kPa"]],
        "fractions": [{"key": k, "x": x} for k, x in fractions],
        "closures": list(closures),
        "value": value,
        "ucum": "Pa.s",
        "documentID": "doc",
        "doi": "10.x/doc",
    }
    row.update(extra)
    return row


def test_pure_component_is_its_own_corner():
    frame = assemble_mixture_rows([record([GLY])], RESOLVED, "viscosity")
    assert frame.loc[0, X].tolist() == [0.0, 1.0, 0.0]
    assert frame.loc[0, "system"] == "glycerol"
    assert frame.attrs["components"] == X


def test_one_missing_member_is_completed():
    frame = assemble_mixture_rows(
        [record([CHCL, GLY, WATER], [(CHCL, 0.2), (GLY, 0.4)])], RESOLVED, "viscosity"
    )
    assert frame.loc[0, X].tolist() == pytest.approx([0.2, 0.4, 0.4])


def test_under_determined_series_is_not_completed():
    frame = assemble_mixture_rows(
        [record([CHCL, GLY, WATER], [(CHCL, 0.2), (GLY, 0.4)], closures=["under_determined"])],
        RESOLVED, "viscosity",
    )
    assert frame.empty
    assert frame.attrs["dropped"] == {"incomplete_composition": 1}


def test_two_missing_members_are_dropped():
    frame = assemble_mixture_rows(
        [record([CHCL, GLY, WATER], [(CHCL, 0.2)])], RESOLVED, "viscosity"
    )
    assert frame.attrs["dropped"] == {"incomplete_composition": 1}


def test_high_pressure_points_are_left_out_by_default():
    rows = [record([GLY], p=5000.0), record([GLY], p=None)]
    frame = assemble_mixture_rows(rows, RESOLVED, "viscosity")
    assert len(frame) == 1
    assert frame.attrs["dropped"] == {"pressure": 1}
    assert len(assemble_mixture_rows(rows, RESOLVED, "viscosity", max_pressure_kpa=None)) == 2


def test_a_95_percent_interval_becomes_a_standard_uncertainty():
    frame = assemble_mixture_rows(
        [record([GLY], uncertainty=0.0196, coverageProbability=0.95,
                uncertaintyType="confidence_interval")],
        RESOLVED, "viscosity",
    )
    assert frame.loc[0, "viscosity [Pa.s] ±"] == pytest.approx(0.01, rel=1e-3)


def test_coverage_factor_wins_over_probability():
    frame = assemble_mixture_rows(
        [record([GLY], uncertainty=0.03, coverageFactor=3.0, coverageProbability=0.95)],
        RESOLVED, "viscosity",
    )
    assert frame.loc[0, "viscosity [Pa.s] ±"] == pytest.approx(0.01)


def test_a_composition_above_one_is_dropped():
    frame = assemble_mixture_rows(
        [record([GLY, WATER], [(GLY, 0.7), (WATER, 0.6)])], RESOLVED, "viscosity"
    )
    assert frame.attrs["dropped"] == {"sum_not_one": 1}


def test_a_non_canonical_unit_is_refused():
    row = record([GLY])
    row["T"] = [[30.0, "Cel"]]
    with pytest.raises(ValueError, match="expected K"):
        assemble_mixture_rows([row], RESOLVED, "viscosity")


def test_a_vapour_value_is_not_mixed_with_liquids():
    rows = [record([WATER], value=1e-5, phase="gas"), record([WATER], value=8e-4, phase="liquid"),
            record([WATER], value=8e-4)]
    frame = assemble_mixture_rows(rows, RESOLVED, "viscosity")
    assert len(frame) == 2
    assert frame.attrs["dropped"] == {"phase:gas": 1}
    assert frame.attrs["unknown_phase"] == 1
    assert frame["phase"].iloc[0] == "liquid"
    assert frame["phase"].isna().iloc[1]
    assert len(assemble_mixture_rows(rows, RESOLVED, "viscosity", phases=None)) == 3
