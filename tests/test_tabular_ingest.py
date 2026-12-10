"""Declarative table → document ingest.

Numbers are checked against hand-written source tables: the engine's contract is
that it copies cells, so any drift between a cell and the stored value is a bug
worth failing on.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest
from pydantic import ValidationError

from fairfluids import viz
from fairfluids.core.lib import QuantityKind
from fairfluids.ingest.tabular import (
    TabularIngestError,
    build_document,
    dump_spec,
    from_table,
    load_spec,
    scaffold_spec,
)
from fairfluids.validation import validate

WIDE = pd.DataFrame(
    {
        "T [K]": [293.15, 303.15, 313.15, 293.15, 303.15, 313.15],
        "mole_fraction(water)": [0.6, 0.6, 0.6, 0.4, 0.4, 0.4],
        "mole_fraction(glycerol)": [0.4, 0.4, 0.4, 0.6, 0.6, 0.6],
        "density [kg/m3]": [1180.0, 1174.0, 1168.0, 1210.0, 1204.0, 1198.0],
        "viscosity [mPa.s]": [12.4, 8.9, 6.7, 31.7, 21.3, 15.0],
    }
)


def mapping(**overrides) -> dict:
    spec = {
        "document": {"documentID": "demo"},
        "dataset": {"name": "Glycerol/water"},
        "method": {"type": "experimental", "name": "DMA 4500 M"},
        "compounds": {"water": {"commonName": "Water"}, "glycerol": {}},
        "columns": {
            "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
            "mole_fraction(water)": {
                "role": "composition",
                "quantity": "mole_fraction",
                "compound": "water",
            },
            "mole_fraction(glycerol)": {
                "role": "composition",
                "quantity": "mole_fraction",
                "compound": "glycerol",
            },
            "density [kg/m3]": {"role": "output", "quantity": "density", "unit": "kg/m3"},
            "viscosity [mPa.s]": {
                "role": "output",
                "quantity": "viscosity",
                "unit": "mPa.s",
            },
        },
    }
    spec.update(overrides)
    return spec


def as_dict(doc) -> dict:
    return json.loads(doc.model_dump_json(by_alias=True, exclude_none=True))


# ---------------------------------------------------------------------------
# Series grouping — the modelling decision that matters
# ---------------------------------------------------------------------------


def test_each_composition_becomes_its_own_series():
    # Design principle 3: a Series is one physical sample. Rows at a different
    # composition came from a different preparation.
    doc = build_document(WIDE, mapping())
    series = doc.dataset[0].series
    assert len(series) == 2
    assert [len(s.datapoint) for s in series] == [3, 3]

    compositions = [
        {e.compoundID: e.value for e in c.composition.entry}
        for s in series
        for c in s.condition
        if c.composition
    ]
    assert compositions == [
        {"water": 0.6, "glycerol": 0.4},
        {"water": 0.4, "glycerol": 0.6},
    ]


def test_in_situ_keeps_one_series_with_composition_as_an_axis():
    # A titration: one sample, composition changed in place.
    doc = build_document(WIDE, mapping(series={"in_situ": True}))
    assert len(doc.dataset[0].series) == 1
    axes = {d.quantity.value for d in doc.stateSpace[0].inputDimension}
    assert "mole_fraction" in axes
    # ...and then it is not a fixed condition
    assert not [c for c in doc.dataset[0].series[0].condition if c.composition]


def test_series_key_column_splits_samples():
    df = WIDE.copy()
    df["sample"] = ["A", "A", "A", "B", "B", "B"]
    spec = mapping()
    spec["columns"]["sample"] = {"role": "series_key"}
    spec["series"] = {"key": ["sample"]}
    doc = build_document(df, spec)
    assert len(doc.dataset[0].series) == 2
    assert "sample=A" in doc.dataset[0].series[0].description


def test_replicate_preparations_of_one_composition_stay_separate():
    df = pd.DataFrame(
        {
            "T [K]": [293.15, 293.15],
            "mole_fraction(water)": [0.6, 0.6],
            "mole_fraction(glycerol)": [0.4, 0.4],
            "density [kg/m3]": [1180.0, 1181.0],
            "viscosity [mPa.s]": [12.4, 12.5],
            "sample": ["prep1", "prep2"],
        }
    )
    spec = mapping()
    spec["columns"]["sample"] = {"role": "series_key"}
    spec["series"] = {"key": ["sample"]}
    assert len(build_document(df, spec).dataset[0].series) == 2


# ---------------------------------------------------------------------------
# Values are copied, not interpreted
# ---------------------------------------------------------------------------


def test_values_round_trip_through_the_tidy_table():
    doc, report = from_table(WIDE, mapping())
    assert report.ok()
    df = viz.to_dataframe(doc)

    for source, tidy in [
        ("T [K]", "temperature [K]"),
        ("density [kg/m3]", "density [kg/m3]"),
        ("viscosity [mPa.s]", "viscosity [mPa.s]"),
        ("mole_fraction(water)", "mole_fraction(water)"),
    ]:
        assert sorted(df[tidy].tolist()) == sorted(WIDE[source].tolist()), tidy


def test_uncertainty_column_is_attached_to_its_value():
    df = WIDE.copy()
    df["u_rho"] = [0.5, 0.5, 0.5, 0.9, 0.9, 0.9]
    spec = mapping()
    spec["columns"]["density [kg/m3]"]["uncertainty"] = "u_rho"
    spec["columns"]["u_rho"] = {"role": "uncertainty"}

    doc = build_document(df, spec)
    dp = doc.dataset[0].series[0].datapoint[0]
    rho = next(v for v in dp.outputValue if v.dimensionID == "density")
    assert rho.uncertainty.value == 0.5
    # the uncertainty column itself is not a measurement
    assert len(dp.outputValue) == 2


def test_blank_cells_are_sparse_output_not_zero():
    df = WIDE.copy()
    df.loc[1, "viscosity [mPa.s]"] = None
    doc = build_document(df, mapping())
    dp = doc.dataset[0].series[0].datapoint[1]
    assert {v.dimensionID for v in dp.outputValue} == {"density"}


def test_a_non_numeric_cell_names_its_row_and_column():
    # The row number is the spreadsheet's own, so the message points at the cell
    # the user is looking at.
    df = WIDE.astype({"density [kg/m3]": object})
    df.loc[2, "density [kg/m3]"] = "1168 kg/m3"
    with pytest.raises(TabularIngestError, match=r"row 4, column 'density \[kg/m3\]'"):
        build_document(df, mapping())


# ---------------------------------------------------------------------------
# Composition policy: never infer a remainder
# ---------------------------------------------------------------------------


def test_open_composition_is_rejected_rather_than_normalised():
    df = WIDE.copy()
    df["mole_fraction(glycerol)"] = [0.3] * 6  # 0.6 + 0.3 != 1
    with pytest.raises(TabularIngestError, match="sum to 0.9"):
        build_document(df, mapping())


def test_absent_component_is_not_written():
    df = pd.DataFrame(
        {
            "T [K]": [293.15],
            "mole_fraction(water)": [1.0],
            "mole_fraction(glycerol)": [0.0],
            "density [kg/m3]": [998.2],
            "viscosity [mPa.s]": [1.0],
        }
    )
    doc = build_document(df, mapping())
    comp = next(c for c in doc.dataset[0].series[0].condition if c.composition)
    assert [e.compoundID for e in comp.composition.entry] == ["water"]


def _mass_fraction_mapping(**compounds) -> dict:
    spec = mapping()
    for col in ("mole_fraction(water)", "mole_fraction(glycerol)"):
        spec["columns"][col]["quantity"] = "mass_fraction"
    spec["compounds"] = compounds or {
        "water": {"commonName": "Water", "molecularFormula": "H2O"},
        "glycerol": {"molecularFormula": "C3H8O3"},
    }
    return spec


def test_mass_fractions_are_stored_as_mole_fractions_with_their_source():
    """Mole fraction is the only normalisation target; the reported mass
    fraction stays the source of truth in sourceBasis/sourceValue."""
    doc, report = from_table(WIDE, _mass_fraction_mapping())
    assert report.ok(), [i.to_dict() for i in report.errors()]

    comp = next(c for c in doc.dataset[0].series[0].condition if c.composition).composition
    assert comp.type.value == "mole_fraction"
    by_id = {e.compoundID: e for e in comp.entry}
    # hand-computed: w_water 0.6, w_glycerol 0.4, M 18.015 / 92.094 g/mol
    n_water, n_glycerol = 0.6 / 18.015, 0.4 / 92.094
    assert by_id["water"].value == pytest.approx(n_water / (n_water + n_glycerol), rel=1e-3)
    assert sum(e.value for e in comp.entry) == pytest.approx(1.0)
    assert by_id["water"].sourceBasis == "mass_fraction"
    assert by_id["water"].sourceValue == pytest.approx(0.6)


def test_mass_fractions_without_a_molar_mass_are_refused():
    spec = _mass_fraction_mapping(water={"commonName": "Water"}, glycerol={})
    with pytest.raises(TabularIngestError, match="molar mass of \\['glycerol', 'water'\\]"):
        build_document(WIDE, spec)


def test_volume_fractions_are_refused():
    spec = mapping()
    for col in ("mole_fraction(water)", "mole_fraction(glycerol)"):
        spec["columns"][col]["quantity"] = "volume_fraction"
    with pytest.raises(TabularIngestError, match="densities"):
        build_document(WIDE, spec)


def test_mixed_composition_bases_are_refused():
    spec = mapping()
    spec["columns"]["mole_fraction(glycerol)"]["quantity"] = "mass_fraction"
    with pytest.raises(TabularIngestError, match="mix bases"):
        build_document(WIDE, spec)


# ---------------------------------------------------------------------------
# Determinism and validity
# ---------------------------------------------------------------------------


def _dump(doc) -> str:
    return doc.model_dump_json(by_alias=True, exclude_none=True, indent=2)


def test_ingesting_twice_gives_the_same_document():
    # Byte-identical, @ids included: without that, diffing two revisions of a
    # document or hashing one for provenance is impossible.
    assert _dump(build_document(WIDE, mapping())) == _dump(build_document(WIDE, mapping()))


def test_built_document_is_valid_and_carries_provenance():
    doc, report = from_table(WIDE, mapping())
    assert report.ok(), [i.to_dict() for i in report.errors()]
    assert doc.curation.extractionMethod.value == "programmatic"
    assert doc.curation.tool == "fairfluids.ingest.tabular"


def test_strict_refuses_to_return_an_invalid_document():
    spec = mapping()
    spec["columns"]["density [kg/m3]"]["compound"] = "water"  # appliesTo is forbidden here
    with pytest.raises(TabularIngestError, match="not valid"):
        from_table(WIDE, spec)

    doc, report = from_table(WIDE, spec, strict=False)
    assert not report.ok() and doc is not None


# ---------------------------------------------------------------------------
# Mapping errors are caught before any work happens
# ---------------------------------------------------------------------------


def test_mapping_naming_an_absent_column_is_reported():
    spec = mapping()
    spec["columns"]["ghost"] = {"role": "output", "quantity": "density", "unit": "kg/m3"}
    with pytest.raises(TabularIngestError, match=r"\['ghost'\]"):
        build_document(WIDE, spec)


def test_mapping_with_an_undeclared_compound_is_reported():
    spec = mapping()
    spec["compounds"].pop("glycerol")
    with pytest.raises(ValueError, match="not declared in `compounds`"):
        build_document(WIDE, spec)


def test_mapping_without_an_output_is_reported():
    spec = mapping()
    for col in ("density [kg/m3]", "viscosity [mPa.s]"):
        spec["columns"][col]["role"] = "ignore"
    with pytest.raises(ValueError, match="no output column"):
        build_document(WIDE, spec)


# ---------------------------------------------------------------------------
# Scaffolding — a draft that fails loudly rather than guessing wrong
# ---------------------------------------------------------------------------


def test_scaffold_reads_canonical_headers_without_guessing():
    # The canonical form is what the template emits: quantity(compound) [unit].
    df = pd.DataFrame(
        {
            "temperature [K]": [293.15],
            "mole_fraction(water)": [1.0],
            "density [kg/m3]": [998.2],
        }
    )
    spec, notes = scaffold_spec(df)
    assert notes == []  # nothing was guessed
    assert spec.columns["temperature [K]"].quantity == "temperature"
    assert spec.columns["temperature [K]"].unit == "K"
    assert spec.columns["mole_fraction(water)"].role == "composition"
    assert spec.columns["mole_fraction(water)"].compound == "water"
    assert "water" in spec.compounds


def test_scaffold_falls_back_to_guessing_for_shorthand_headers():
    spec, notes = scaffold_spec(WIDE)
    assert spec.columns["T [K]"].quantity == "temperature"
    assert spec.columns["T [K]"].unit == "K"
    assert any("T [K]" in n and "guessed" in n for n in notes)


def test_scaffold_reads_lab_spellings_of_units():
    df = pd.DataFrame(
        {"T (°C)": [20.0], "rho / g cm-3": [1.18], "eta / mPa s": [12.4]}
    )
    spec, _ = scaffold_spec(df)
    assert spec.columns["T (°C)"].unit == "Cel"
    assert spec.columns["rho / g cm-3"].unit == "g/cm3"
    assert spec.columns["eta / mPa s"].unit == "mPa.s"


def test_scaffold_never_invents_a_unit_it_could_not_read():
    # A wrong unit is a silent factor-1000 error, so an unreadable one must
    # leave the column out rather than fall back to a default.
    df = pd.DataFrame({"rho / lb ft-3": [73.7]})
    spec, notes = scaffold_spec(df)
    assert spec.columns["rho / lb ft-3"].role == "ignore"
    assert any("not recognised" in n for n in notes)


def test_scaffold_does_not_mistake_a_unit_for_a_compound():
    spec, _ = scaffold_spec(pd.DataFrame({"T (°C)": [20.0], "density [kg/m3]": [1.0]}))
    assert spec.columns["T (°C)"].compound is None
    assert spec.compounds == {}


def test_scaffold_flags_unknown_columns_instead_of_dropping_them_silently():
    spec, notes = scaffold_spec(pd.DataFrame({"Bemerkung": ["ok"], "density [kg/m3]": [1.0]}))
    assert spec.columns["Bemerkung"].role == "ignore"
    assert any("Bemerkung" in n for n in notes)


def test_scaffolded_mapping_is_usable_as_is():
    df = pd.DataFrame(
        {"T [K]": [293.15, 303.15], "density [kg/m3]": [998.2, 995.7]}
    )
    spec, _ = scaffold_spec(df)
    doc, report = from_table(df, spec)
    assert report.ok()
    assert sum(len(s.datapoint) for s in doc.dataset[0].series) == 2


def test_scaffold_recognises_uncertainty_columns():
    df = pd.DataFrame(
        {"T [K]": [293.15], "density [kg/m3]": [998.2], "u(density [kg/m3])": [0.1]}
    )
    spec, _ = scaffold_spec(df)
    assert spec.columns["u(density [kg/m3])"].role == "uncertainty"
    assert spec.columns["density [kg/m3]"].uncertainty == "u(density [kg/m3])"


# ---------------------------------------------------------------------------
# Loading a spec
# ---------------------------------------------------------------------------


def test_a_spec_round_trips_through_its_yaml_form():
    spec = load_spec(mapping())
    assert load_spec(dump_spec(spec)) == spec


def test_a_long_yaml_string_is_parsed_rather_than_stat_ed():
    # load_spec decides "path or text?" by asking the filesystem whether the
    # string names a file. A YAML document is far longer than a filename is
    # allowed to be, so that question used to raise ENAMETOOLONG instead of
    # answering no. Nothing here may contain a "/": a separator would split the
    # text into short-enough components and hide the bug.
    spec = mapping(dataset={"name": "Glycerol and water, " + "measured twice " * 20})
    text = dump_spec(load_spec(spec))
    assert "/" not in text[:255] and len(text) > 255
    assert load_spec(text).dataset.name == spec["dataset"]["name"]


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


def test_constants_become_fixed_conditions_on_every_series():
    spec = mapping()
    spec["constants"] = [{"quantity": "pressure", "value": 101.325, "unit": "kPa"}]
    doc = build_document(WIDE, spec)
    for series in doc.dataset[0].series:
        pressure = next(c for c in series.condition if c.quantity)
        assert pressure.value == 101.325 and pressure.unit.ucumCode == "kPa"
    assert validate(as_dict(doc)).ok()


# ---------------------------------------------------------------------------
# The hand-authoring path goes through the same engine
# ---------------------------------------------------------------------------


def test_manual_entry_delegates_to_the_engine():
    from fairfluids.ingest.manual import build_document as manual_build

    sample = {
        "sampleID": "GLY-W-60",
        "name": "Glycerin/Wasser 60/40",
        "type": "mole_fraction",
        "components": [
            {"compoundID": "glycerol", "commonName": "Glycerin", "fraction": 0.6},
            {"compoundID": "water", "commonName": "Wasser", "fraction": 0.4},
        ],
    }
    rows = [{"T [K]": 293.15 + 10 * i, "rho [kg/m3]": 1200.0 - 2 * i} for i in range(3)]
    mapping_ = [
        {"column": "T [K]", "quantity": "temperature", "ucum": "K", "role": "input"},
        {"column": "rho [kg/m3]", "quantity": "density", "ucum": "kg/m3", "role": "output"},
    ]
    doc = manual_build(
        sample,
        rows,
        mapping_,
        pressure_kpa=101.325,
        method_type="experimental",
        output_rel_uncertainty_pct=0.05,
    )

    assert validate(as_dict(doc)).ok()
    series = doc.dataset[0].series
    assert len(series) == 1 and len(series[0].datapoint) == 3

    # the sample's composition, stated outside the table, is a fixed condition
    comp = next(c for c in series[0].condition if c.composition)
    assert {e.compoundID: e.value for e in comp.composition.entry} == {
        "glycerol": 0.6,
        "water": 0.4,
    }
    # a relative device uncertainty is expanded per value
    rho = series[0].datapoint[0].outputValue[0]
    assert rho.value == 1200.0
    assert rho.uncertainty.value == pytest.approx(1200.0 * 0.0005)


def test_fixed_composition_in_the_mapping():
    df = pd.DataFrame({"T [K]": [293.15, 303.15], "density [kg/m3]": [1180.0, 1174.0]})
    spec = {
        "compounds": {"water": {}, "glycerol": {}},
        "columns": {
            "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
            "density [kg/m3]": {"role": "output", "quantity": "density", "unit": "kg/m3"},
        },
        "composition": {"type": "mole_fraction", "entry": {"water": 0.6, "glycerol": 0.4}},
    }
    doc = build_document(df, spec)
    comp = next(c for c in doc.dataset[0].series[0].condition if c.composition)
    assert {e.compoundID: e.value for e in comp.composition.entry} == {
        "water": 0.6,
        "glycerol": 0.4,
    }


def test_fixed_composition_and_composition_columns_are_mutually_exclusive():
    spec = mapping()
    spec["composition"] = {"entry": {"water": 1.0}}
    with pytest.raises(ValueError, match="exactly one encoding"):
        build_document(WIDE, spec)


def test_fixed_composition_must_close():
    df = pd.DataFrame({"T [K]": [293.15], "density [kg/m3]": [1180.0]})
    spec = {
        "compounds": {"water": {}, "glycerol": {}},
        "columns": {
            "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
            "density [kg/m3]": {"role": "output", "quantity": "density", "unit": "kg/m3"},
        },
        "composition": {"entry": {"water": 0.6, "glycerol": 0.3}},
    }
    with pytest.raises(TabularIngestError, match="sum to 0.9"):
        build_document(df, spec)


# ---------------------------------------------------------------------------
# n-ary mixtures — nothing here is binary-specific
# ---------------------------------------------------------------------------


def _nary_spec(compounds: list[str]) -> dict:
    columns: dict = {
        "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
        "density [kg/m3]": {"role": "output", "quantity": "density", "unit": "kg/m3"},
    }
    for cid in compounds:
        columns[f"mole_fraction({cid})"] = {
            "role": "composition",
            "quantity": "mole_fraction",
            "compound": cid,
        }
    return {"compounds": {cid: {} for cid in compounds}, "columns": columns}


def _nary_frame(compounds: list[str], mixtures: list[list[float]]) -> pd.DataFrame:
    rows = []
    for fractions in mixtures:
        for t, rho in ((293.15, 1190.0), (303.15, 1184.0)):
            row = {"T [K]": t, "density [kg/m3]": rho}
            row.update(
                {f"mole_fraction({c})": f for c, f in zip(compounds, fractions, strict=True)}
            )
            rows.append(row)
    return pd.DataFrame(rows)


@pytest.mark.parametrize(
    "compounds,mixtures",
    [
        (["water", "glycerol"], [[0.6, 0.4], [0.4, 0.6]]),
        (["chcl", "glycerol", "water"], [[0.25, 0.50, 0.25], [0.20, 0.40, 0.40]]),
        (
            ["chcl", "glycerol", "water", "urea"],
            [[0.2, 0.3, 0.4, 0.1], [0.1, 0.2, 0.4, 0.3]],
        ),
    ],
    ids=["binary", "ternary", "quaternary"],
)
def test_mixtures_of_any_order_ingest(compounds, mixtures):
    doc = build_document(_nary_frame(compounds, mixtures), _nary_spec(compounds))
    series = doc.dataset[0].series
    assert len(series) == len(mixtures)

    for s, expected in zip(series, mixtures, strict=True):
        cond = next(c for c in s.condition if c.composition)
        assert {e.compoundID: e.value for e in cond.composition.entry} == {
            cid: f for cid, f in zip(compounds, expected, strict=True)
        }
    assert validate(as_dict(doc)).ok()


def test_equimolar_ternary_reported_to_four_digits_is_accepted():
    # 0.3333 three times sums to 0.9999. Each value is correctly rounded, so the
    # deviation is explained by precision — a fixed tolerance would reject a
    # perfectly good composition, and only ever for ternary and larger mixtures.
    compounds = ["a", "b", "c"]
    df = _nary_frame(compounds, [[0.3333, 0.3333, 0.3333]])
    doc = build_document(df, _nary_spec(compounds))
    cond = next(c for c in doc.dataset[0].series[0].condition if c.composition)
    assert sum(e.value for e in cond.composition.entry) == pytest.approx(0.9999)
    assert validate(as_dict(doc)).ok()


def test_closure_tolerance_grows_with_the_number_of_components():
    # The rounding budget is per value, so it must scale with how many there are.
    from fairfluids.core.precision import rounding_budget

    assert rounding_budget([0.3333] * 2) == pytest.approx(1e-4)
    assert rounding_budget([0.3333] * 3) == pytest.approx(1.5e-4)
    assert rounding_budget([0.3333] * 4) == pytest.approx(2e-4)


def test_a_ternary_that_is_genuinely_open_is_still_rejected():
    compounds = ["a", "b", "c"]
    df = _nary_frame(compounds, [[0.4000, 0.4000, 0.4000]])  # 1.2, not rounding
    with pytest.raises(TabularIngestError, match="sum to 1.2"):
        build_document(df, _nary_spec(compounds))


def test_ingest_and_validator_agree_on_closure():
    # The engine must never reject what the validator would accept.
    compounds = ["a", "b", "c"]
    for fractions in ([0.3333, 0.3333, 0.3333], [0.25, 0.50, 0.25], [0.3, 0.3, 0.3]):
        doc = build_document(_nary_frame(compounds, [fractions]), _nary_spec(compounds))
        report = validate(as_dict(doc))
        assert not [i for i in report.issues if i.code == "CMP001"], fractions


# ---------------------------------------------------------------------------
# Wide tables — the layout most published (and many lab) tables use
# ---------------------------------------------------------------------------


WIDE_BY_COMPOSITION = pd.DataFrame(
    {
        "T [K]": [293.15, 303.15, 313.15],
        "x1 = 0.25": [1.1902, 1.1841, 1.1780],
        "x1 = 0.20": [1.1703, 1.1642, 1.1581],
    }
)

RESHAPE_SPEC = {
    "reshape": {
        "id_columns": ["T [K]"],
        "value_column": "density",
        "columns": {
            "x1 = 0.25": {"mole_fraction(chcl)": 0.25, "mole_fraction(glycerol)": 0.75},
            "x1 = 0.20": {"mole_fraction(chcl)": 0.20, "mole_fraction(glycerol)": 0.80},
        },
    },
    "compounds": {"chcl": {}, "glycerol": {}},
    "columns": {
        "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
        "density": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        "mole_fraction(chcl)": {
            "role": "composition", "quantity": "mole_fraction", "compound": "chcl",
        },
        "mole_fraction(glycerol)": {
            "role": "composition", "quantity": "mole_fraction", "compound": "glycerol",
        },
    },
}


def test_a_wide_table_melts_into_one_series_per_column():
    doc = build_document(WIDE_BY_COMPOSITION, RESHAPE_SPEC)
    series = doc.dataset[0].series
    assert len(series) == 2
    assert [len(s.datapoint) for s in series] == [3, 3]

    compositions = [
        {e.compoundID: e.value for e in c.composition.entry}
        for s in series
        for c in s.condition
        if c.composition
    ]
    assert compositions == [
        {"chcl": 0.25, "glycerol": 0.75},
        {"chcl": 0.20, "glycerol": 0.80},
    ]
    assert validate(as_dict(doc)).ok()


def test_melted_values_are_the_cells_they_came_from():
    doc = build_document(WIDE_BY_COMPOSITION, RESHAPE_SPEC)
    df = viz.to_dataframe(doc)
    first = df[df["mole_fraction(chcl)"] == 0.25].sort_values("temperature [K]")
    assert first["density [g/cm3]"].tolist() == [1.1902, 1.1841, 1.1780]


def test_a_blank_cell_in_a_wide_table_is_not_a_measurement():
    df = WIDE_BY_COMPOSITION.copy()
    df.loc[1, "x1 = 0.20"] = None
    doc = build_document(df, RESHAPE_SPEC)
    assert [len(s.datapoint) for s in doc.dataset[0].series] == [3, 2]


def test_reshape_naming_an_absent_column_is_reported():
    spec = json.loads(json.dumps(RESHAPE_SPEC))
    spec["reshape"]["columns"]["x1 = 0.10"] = {
        "mole_fraction(chcl)": 0.10, "mole_fraction(glycerol)": 0.90,
    }
    with pytest.raises(TabularIngestError, match=r"x1 = 0.10"):
        build_document(WIDE_BY_COMPOSITION, spec)


def test_wide_columns_must_encode_the_same_coordinates():
    spec = json.loads(json.dumps(RESHAPE_SPEC))
    spec["reshape"]["columns"]["x1 = 0.20"] = {"mole_fraction(chcl)": 0.20}
    with pytest.raises(ValueError, match="same set of coordinates"):
        build_document(WIDE_BY_COMPOSITION, spec)


def test_an_unknown_quantity_suggests_the_right_one():
    spec = json.loads(json.dumps(RESHAPE_SPEC))
    spec["columns"]["density"]["quantity"] = "densty"
    with pytest.raises(TabularIngestError, match="Did you mean density"):
        build_document(WIDE_BY_COMPOSITION, spec)


# ---------------------------------------------------------------------------
# Row bands — a coordinate written on a row of its own
# ---------------------------------------------------------------------------

# The shape a parsed thermophysics table actually has: the temperature heads the
# block of rows it applies to, in the first column, and every other cell of that
# row is empty. Values stay strings because the column holds the label too —
# which is exactly what the CSV coming out of the PDF parser looks like.
BANDED = pd.DataFrame(
    {
        "x _ 1": [
            "T = 293.15 K",
            "0.00000", "0.00091",
            "T = 298.15 K",
            "0.00000", "0.00091",
        ],
        "x _ 2": [None, "1.00000", "0.99909", None, "1.00000", "0.99909"],
        "d": [None, 0.998203, 0.999079, None, 0.997043, 0.998917],
        "u": [None, 1482.66, 1484.11, None, 1496.96, 1498.31],
    }
)

BAND_SPEC = {
    "document": {"documentID": "banded"},
    "dataset": {"name": "Density and speed of sound"},
    "compounds": {"peg": {"commonName": "PEG 400"}, "water": {"commonName": "Water"}},
    "row_band": {
        "column": "x _ 1",
        "pattern": "T = {value} K",
        "quantity": "temperature",
        "unit": "K",
        "into": "T_K",
    },
    "columns": {
        "T_K": {"role": "input", "quantity": "temperature", "unit": "K"},
        "x _ 1": {"role": "composition", "quantity": "mole_fraction", "compound": "peg"},
        "x _ 2": {"role": "composition", "quantity": "mole_fraction", "compound": "water"},
        "d": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        "u": {"role": "output", "quantity": "speed_of_sound", "unit": "m/s"},
    },
}


def band_spec(**overrides) -> dict:
    spec = json.loads(json.dumps(BAND_SPEC))
    spec["row_band"].update(overrides)
    return spec


def test_a_row_band_heads_the_rows_below_it():
    doc = build_document(BANDED, BAND_SPEC)
    series = doc.dataset[0].series if len(doc.dataset) == 1 else None
    points = [p for d in doc.dataset for s in d.series for p in s.datapoint]
    # Four data rows in, four data points out — the two band rows are not data.
    assert len(points) == 4
    assert series is None or len(series) == 2
    assert validate(as_dict(doc)).ok()


def test_the_band_value_reaches_every_row_it_heads():
    doc = build_document(BANDED, BAND_SPEC)
    df = viz.to_dataframe(doc)
    at_x1 = df[df["mole_fraction(peg)"] == 0.00091].sort_values("temperature [K]")
    assert at_x1["temperature [K]"].tolist() == [293.15, 298.15]
    # and the measurements are still the cells they came from
    assert at_x1["density [g/cm3]"].tolist() == [0.999079, 0.998917]
    assert at_x1["speed_of_sound [m/s]"].tolist() == [1484.11, 1498.31]


def test_the_label_row_contributes_no_measurement():
    doc = build_document(BANDED, BAND_SPEC)
    df = viz.to_dataframe(doc)
    assert len(df) == 4
    assert df["temperature [K]"].notna().all()


def test_whitespace_around_the_label_is_matched_loosely():
    # One page prints "T = 293.15 K", the next "T=293.15K". Same table.
    df = BANDED.copy()
    df.loc[0, "x _ 1"] = "T=293.15K"
    df.loc[3, "x _ 1"] = "T  =  298.15  K"
    doc = build_document(df, BAND_SPEC)
    assert sorted(viz.to_dataframe(doc)["temperature [K]"].unique()) == [293.15, 298.15]


def test_a_regex_pattern_may_stand_in_for_the_template():
    doc = build_document(BANDED, band_spec(pattern=r"T\s*=\s*([0-9.]+)\s*K"))
    assert sorted(viz.to_dataframe(doc)["temperature [K]"].unique()) == [293.15, 298.15]


def test_a_band_row_carrying_stray_values_is_refused():
    # MinerU emits this when a page break merges the label row into a data row.
    # Dropping it silently would drop the measurements sitting on it.
    df = BANDED.copy()
    df.loc[3, "d"] = 0.997043
    df.loc[3, "u"] = 1496.96
    with pytest.raises(TabularIngestError, match=r"row 5 is the band label") as caught:
        build_document(df, BAND_SPEC)
    assert "d=0.997043" in str(caught.value)
    assert "u=1496.96" in str(caught.value)
    assert "two rows merged" in str(caught.value)


def test_data_before_the_first_band_is_refused():
    # The usual cause is a table split across a page break, its label overleaf.
    with pytest.raises(TabularIngestError, match="no band label has been seen yet") as caught:
        build_document(BANDED.iloc[1:].reset_index(drop=True), BAND_SPEC)
    message = str(caught.value)
    assert "row 2" in message  # the row is named, so it can be looked up
    assert "0.998203" in message
    assert "page break" in message


def test_a_label_that_does_not_match_the_pattern_is_refused():
    # Left as data it would inherit the band above it — a wrong temperature,
    # silently, which is worse than no temperature at all.
    df = BANDED.copy()
    df.loc[3, "x _ 1"] = "T 298.15 K"  # the '=' dropped in extraction
    with pytest.raises(TabularIngestError, match="does not match the row_band pattern"):
        build_document(df, BAND_SPEC)


def test_a_blank_row_between_bands_states_nothing():
    # Parsers emit these at page boundaries. A row with no cells in it is not a
    # data row, so it is neither an error nor a data point.
    df = pd.concat([BANDED.iloc[:3], BANDED.iloc[[0]] * 0, BANDED.iloc[3:]])
    df.iloc[3] = None
    doc = build_document(df.reset_index(drop=True), BAND_SPEC)
    assert len(viz.to_dataframe(doc)) == 4


def test_a_pattern_that_matches_nothing_says_which_row_it_expected_to_match():
    # A mistyped pattern shows up on the label it failed to read, not four rows
    # later on a number that then looks unexplained.
    with pytest.raises(TabularIngestError, match=r"p = \{value\} kPa"):
        build_document(BANDED, band_spec(pattern="p = {value} kPa"))


def test_row_numbers_still_point_at_the_source_file():
    # Band rows are removed, not renumbered: row 6 of the file stays row 6.
    df = BANDED.copy()
    df["d"] = df["d"].astype(object)
    df.loc[4, "d"] = "n.d."
    with pytest.raises(TabularIngestError, match=r"row 6, column 'd'"):
        build_document(df, BAND_SPEC)


def test_the_band_column_must_exist():
    with pytest.raises(TabularIngestError, match="which the table does not have"):
        build_document(BANDED, band_spec(column="T / K"))


def test_the_band_cannot_overwrite_an_existing_column():
    # `into` names a new column; landing on one the table already has would
    # overwrite measurements with a coordinate.
    spec = band_spec(into="x _ 2", quantity=None, unit=None)
    with pytest.raises(TabularIngestError, match="already a column of the table"):
        build_document(BANDED, spec)


def test_a_band_read_into_an_undescribed_column_is_refused():
    spec = json.loads(json.dumps(BAND_SPEC))
    del spec["columns"]["T_K"]
    with pytest.raises(ValueError, match="`columns` does not describe"):
        build_document(BANDED, spec)


def test_the_band_and_the_column_must_say_the_same_thing():
    with pytest.raises(ValueError, match="says 'K'"):
        build_document(BANDED, band_spec(unit="Cel"))
    with pytest.raises(ValueError, match="says 'temperature'"):
        build_document(BANDED, band_spec(quantity="pressure"))


def test_a_pattern_must_mark_exactly_one_value():
    with pytest.raises(ValueError, match="writes .value. 2 times"):
        build_document(BANDED, band_spec(pattern="T = {value} K, p = {value} kPa"))
    with pytest.raises(ValueError, match="exactly one, around the value"):
        build_document(BANDED, band_spec(pattern=r"T\s*=\s*[0-9.]+\s*K"))


# ---------------------------------------------------------------------------
# Uncertainty printed inside the cell
# ---------------------------------------------------------------------------

# How real papers print it. Splitting this in code keeps the rule that no
# measured number is retyped: the mapping only says the column is written this
# way, and both parts come out of the cell.
PUBLISHED = pd.DataFrame(
    {
        "sample": ["BETCl:GA", "BETCl:MEG", "BETCl:GLY"],
        "rho": ["1.3486 ± 0.0003", "1.1371 ± 0.0005", "1.2533 ± 0.0005"],
        "eta": ["416.0 ± 2.4", "24.0 ± 0.5", "662.0 ± 9.9"],
    }
)

INLINE_SPEC = {
    "compounds": {"betcl": {}},
    "series": {"key": ["sample"]},
    "columns": {
        "sample": {"role": "series_key"},
        "rho": {"role": "output", "quantity": "density", "unit": "g/cm3",
                "inline_uncertainty": True},
        "eta": {"role": "output", "quantity": "viscosity", "unit": "mPa.s",
                "inline_uncertainty": True},
    },
}


def test_a_value_and_its_uncertainty_are_split_out_of_one_cell():
    doc = build_document(PUBLISHED, INLINE_SPEC)
    values = {
        s.description: {v.dimensionID: (v.value, v.uncertainty.value) for v in
                        s.datapoint[0].outputValue}
        for s in doc.dataset[0].series
    }
    assert values["sample=BETCl:GA"]["density"] == (1.3486, 0.0003)
    assert values["sample=BETCl:GA"]["viscosity"] == (416.0, 2.4)
    assert values["sample=BETCl:GLY"]["viscosity"] == (662.0, 9.9)


def test_the_uncertainty_kind_defaults_to_standard_and_can_be_stated():
    doc = build_document(PUBLISHED, INLINE_SPEC)
    assert doc.dataset[0].series[0].datapoint[0].outputValue[0].uncertainty.type.value == (
        "standard_uncertainty"
    )

    spec = json.loads(json.dumps(INLINE_SPEC))
    spec["columns"]["rho"]["uncertainty_type"] = "expanded"
    doc = build_document(PUBLISHED, spec)
    assert doc.dataset[0].series[0].datapoint[0].outputValue[0].uncertainty.type.value == (
        "expanded_uncertainty"
    )


def test_an_unknown_uncertainty_kind_is_refused():
    spec = json.loads(json.dumps(INLINE_SPEC))
    spec["columns"]["rho"]["uncertainty_type"] = "vibes"
    with pytest.raises(TabularIngestError, match="unknown uncertainty_type"):
        build_document(PUBLISHED, spec)


def test_a_cell_without_a_pm_is_still_read_as_a_plain_value():
    df = PUBLISHED.copy()
    df.loc[0, "rho"] = "1.3486"
    doc = build_document(df, INLINE_SPEC)
    density = doc.dataset[0].series[0].datapoint[0].outputValue[0]
    assert density.value == 1.3486 and density.uncertainty is None


def test_declaring_both_uncertainty_forms_is_refused():
    spec = json.loads(json.dumps(INLINE_SPEC))
    spec["columns"]["rho"]["uncertainty"] = "eta"
    with pytest.raises(ValueError, match="not both"):
        build_document(PUBLISHED, spec)


# ---------------------------------------------------------------------------
# Molar ratios, and the formulation table that states them
# ---------------------------------------------------------------------------

# How a DES paper actually reports composition: the ratio it was prepared at,
# in a formulation table, while the measurements sit in another one.
FORMULATION = pd.DataFrame(
    {
        "NADES": ["BETCl⁻: GA", "BETCl⁻: MEG", "BETCl⁻: GLY"],
        "HBA": ["Betaine hydrochloride"] * 3,
        "HBD": [
            "Glycolic acid (hydroxyacetic acid)",
            "Ethylene glycol (ethane-1,2- diol)",
            "Glycerol (propane-1,2,3- triol)",
        ],
        "Molar ratio (HBA: HBD)": ["1:8", "1:8", "1:8"],
    }
)

MEASUREMENTS = pd.DataFrame(
    {
        "NADES": ["BETCl⁻:GA", "BETCl⁻:MEG", "BETCl⁻:GLY"],
        "rho": [1.3486, 1.1371, 1.2533],
    }
)

RATIO_SPEC = {
    "lookup": {"table": "t1", "on": "NADES",
               "columns": ["HBA", "HBD", "Molar ratio (HBA: HBD)"]},
    "compounds": {"betcl": {}, "ga": {}, "meg": {}, "gly": {}},
    "compound_names": {
        "Betaine hydrochloride": "betcl",
        "Glycolic acid (hydroxyacetic acid)": "ga",
        "Ethylene glycol (ethane-1,2- diol)": "meg",
        "Glycerol (propane-1,2,3- triol)": "gly",
    },
    "series": {"key": ["NADES"]},
    "columns": {
        "NADES": {"role": "series_key"},
        "HBA": {"role": "ignore"},
        "HBD": {"role": "ignore"},
        "Molar ratio (HBA: HBD)": {"role": "composition_ratio",
                                   "component_columns": ["HBA", "HBD"]},
        "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
    },
}


def _compositions(doc):
    out = {}
    for ds in doc.dataset:
        for s in ds.series:
            comp = next((c.composition for c in s.condition if c.composition), None)
            out[s.datapoint[0].outputValue[0].value] = (
                {e.compoundID: round(e.value, 6) for e in comp.entry} if comp else None
            )
    return out


def test_a_molar_ratio_becomes_mole_fractions():
    doc = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})
    assert _compositions(doc) == {
        1.3486: {"betcl": 0.111111, "ga": 0.888889},
        1.1371: {"betcl": 0.111111, "meg": 0.888889},
        1.2533: {"betcl": 0.111111, "gly": 0.888889},
    }
    assert validate(as_dict(doc)).ok()


def test_a_ratio_of_more_than_two_components():
    from fairfluids.ingest.tabular.ratio import mole_fractions_from_ratio

    fracs = mole_fractions_from_ratio([1.0, 4.0, 2.5], ["betcl", "urea", "meg"])
    assert sum(fracs.values()) == pytest.approx(1.0)
    assert fracs["betcl"] == pytest.approx(1 / 7.5)
    assert fracs["urea"] == pytest.approx(4 / 7.5)


def test_the_ratio_and_the_components_must_line_up():
    from fairfluids.ingest.tabular.ratio import RatioError, mole_fractions_from_ratio

    with pytest.raises(RatioError, match="2 part.*3 component"):
        mole_fractions_from_ratio([1.0, 8.0], ["a", "b", "c"])


def test_an_unreadable_ratio_names_the_cell():
    df = MEASUREMENTS.copy()
    formulation = FORMULATION.copy()
    formulation.loc[0, "Molar ratio (HBA: HBD)"] = "eutectic"
    with pytest.raises(TabularIngestError, match="not a molar ratio"):
        build_document(df, RATIO_SPEC, related={"t1": formulation})


def test_a_component_name_with_no_compoundID_is_refused():
    spec = json.loads(json.dumps(RATIO_SPEC))
    del spec["compound_names"]["Glycerol (propane-1,2,3- triol)"]
    with pytest.raises(TabularIngestError, match="no compoundID declared"):
        build_document(MEASUREMENTS, spec, related={"t1": FORMULATION})


# --- the join itself --------------------------------------------------------


def test_the_join_tolerates_a_stray_space_in_the_label():
    # The measurement table writes "BETCl⁻:GA", the formulation "BETCl⁻: GA".
    doc = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})
    assert sum(len(ds.series) for ds in doc.dataset) == 3


def test_a_sample_missing_from_the_formulation_table_is_refused():
    # Silently dropping the composition is the failure worth preventing.
    df = MEASUREMENTS.copy()
    df.loc[0, "NADES"] = "BETCl⁻:XYZ"
    with pytest.raises(TabularIngestError, match="BETCl⁻:XYZ"):
        build_document(df, RATIO_SPEC, related={"t1": FORMULATION})


def test_a_duplicated_label_in_the_formulation_table_is_refused():
    formulation = pd.concat([FORMULATION, FORMULATION.iloc[[0]]], ignore_index=True)
    with pytest.raises(TabularIngestError, match="more than once"):
        build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": formulation})


def test_a_lookup_may_not_overwrite_a_measurement_column():
    spec = json.loads(json.dumps(RATIO_SPEC))
    spec["lookup"]["columns"] = ["HBA", "HBD", "Molar ratio (HBA: HBD)"]
    formulation = FORMULATION.rename(columns={"HBA": "rho"})
    spec["lookup"]["columns"] = ["rho"]
    with pytest.raises(TabularIngestError, match="would overwrite"):
        build_document(MEASUREMENTS, spec, related={"t1": formulation})


def test_a_compound_in_the_ratio_and_a_fraction_column_is_refused():
    # betcl is a position of the ratio in every row: stated twice.
    spec = json.loads(json.dumps(RATIO_SPEC))
    spec["columns"]["x_betcl"] = {"role": "composition", "compound": "betcl"}
    measurements = MEASUREMENTS.assign(x_betcl=[0.1, 0.1, 0.1])
    with pytest.raises(TabularIngestError, match="belongs to one of them"):
        build_document(measurements, spec, related={"t1": FORMULATION})


def test_a_compound_in_the_ratio_and_the_fixed_composition_is_refused():
    # Used to pass, and the fixed composition silently won: the ratio column
    # was never read.
    spec = json.loads(json.dumps(RATIO_SPEC))
    spec["composition"] = {"entry": {"betcl": 0.5, "ga": 0.5}}
    with pytest.raises(TabularIngestError, match="belongs to one of them"):
        build_document(MEASUREMENTS, spec, related={"t1": FORMULATION})


def test_a_ratio_naming_a_fraction_column_compound_is_refused_in_the_mapping():
    with pytest.raises(ValueError, match="belongs to one of them"):
        load_spec({
            "compounds": {"chcl": {}, "urea": {}},
            "columns": {
                "ratio": {"role": "composition_ratio", "components": ["chcl", "urea"]},
                "x_urea": {"role": "composition", "compound": "urea"},
                "rho": {"role": "output", "quantity": "density", "unit": "kg/m3"},
            },
        })


# --- a ratio together with shares of the whole (a DES and its water) ---------

DES_WATER = {
    "compounds": {
        "chcl": {"molecularFormula": "C5H14ClNO"},
        "urea": {"molecularFormula": "CH4N2O"},
        "water": {"molecularFormula": "H2O"},
    },
    "columns": {
        "ratio": {"role": "composition_ratio", "components": ["chcl", "urea"]},
        "w_water": {"role": "composition", "quantity": "mass_fraction", "compound": "water"},
        "rho": {"role": "output", "quantity": "density", "unit": "kg/m3"},
    },
    "constants": [{"quantity": "temperature", "value": 298.15, "unit": "K"}],
}


def _des_water(rows):
    df = pd.DataFrame(rows, columns=["ratio", "w_water", "rho"])
    doc = build_document(df, DES_WATER)
    out = []
    for ds in doc.dataset:
        for s in ds.series:
            comp = next(c.composition for c in s.condition if c.composition)
            out.append((s.datapoint[0].outputValue[0].value, comp))
    return doc, dict(out)


def test_a_ratio_and_a_water_mass_fraction_resolve_together():
    # 1 mol of DES at 1:2: M = (139.623 + 2·60.056)/3 = 86.5783 g/mol.
    # w_water = 0.01 -> m = 86.5783/0.99 = 87.4529 g, n_w = 0.874529/18.015 = 0.048542
    # x_w = 0.048542/1.048542 = 0.046297; x_chcl = (1/3)/1.048542 = 0.317901
    doc, comps = _des_water([["1:2", 0.01, 1150.0]])
    comp = comps[1150.0]
    x = {e.compoundID: e.value for e in comp.entry}
    assert x == pytest.approx({"chcl": 0.317901, "urea": 0.635802, "water": 0.046297}, abs=1e-6)
    source = {e.compoundID: (e.sourceBasis, e.sourceValue) for e in comp.entry}
    assert source == {
        "water": ("mass_fraction", 0.01),
        "chcl": ("amount_ratio", 1.0),
        "urea": ("amount_ratio", 2.0),
    }
    assert comp.closure is None
    assert validate(as_dict(doc)).ok()


def test_a_ratio_and_a_fixed_water_mole_fraction():
    # x_water = 0.2; the DES holds 0.8 at 1:2 -> 0.8/3 and 1.6/3
    spec = json.loads(json.dumps(DES_WATER))
    del spec["columns"]["w_water"]
    spec["composition"] = {"type": "mole_fraction", "entry": {"water": 0.2}}
    df = pd.DataFrame({"ratio": ["1:2"], "rho": [1180.0]})
    doc = build_document(df, spec)
    comp = next(c.composition for c in doc.dataset[0].series[0].condition if c.composition)
    assert {e.compoundID: e.value for e in comp.entry} == pytest.approx(
        {"chcl": 0.8 / 3, "urea": 1.6 / 3, "water": 0.2}
    )


def test_water_at_a_mass_fraction_of_one_is_pure_water():
    # The end of a dilution series: the DES is absent, whatever its ratio.
    _, comps = _des_water([["1:2", 0.5, 1100.0], ["1:2", 1.0, 997.0]])
    assert {e.compoundID: e.value for e in comps[997.0].entry} == {"water": 1.0}
    assert {e.compoundID for e in comps[1100.0].entry} == {"chcl", "urea", "water"}


def test_a_blank_water_cell_leaves_the_ratio_alone():
    _, comps = _des_water([["1:2", None, 1210.0]])
    assert {e.compoundID: e.value for e in comps[1210.0].entry} == pytest.approx(
        {"chcl": 1 / 3, "urea": 2 / 3}
    )


def test_shares_above_one_next_to_a_ratio_are_refused():
    with pytest.raises(TabularIngestError, match="leaves nothing"):
        _des_water([["1:2", 1.2, 1000.0]])


def test_a_mass_fraction_next_to_a_ratio_needs_every_molar_mass():
    spec = json.loads(json.dumps(DES_WATER))
    spec["compounds"]["chcl"] = {}
    df = pd.DataFrame({"ratio": ["1:2"], "w_water": [0.01], "rho": [1150.0]})
    with pytest.raises(TabularIngestError, match=r"molar mass of \['chcl'\]"):
        build_document(df, spec)


def test_a_ratio_keeps_its_printed_parts_as_provenance():
    # "1:8" is stored as 1/9 and 8/9, and the entries say where that came
    # from: the printed parts, not a computed 0.1111.
    doc = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})
    comp = next(c.composition for c in doc.dataset[0].series[0].condition if c.composition)
    assert {e.compoundID: (e.sourceBasis, e.sourceValue) for e in comp.entry} == {
        "betcl": ("amount_ratio", 1.0),
        "ga": ("amount_ratio", 8.0),
    }


# --- molality: per kg of solvent, converted with molar masses alone -----------

SALT_WATER = {
    "compounds": {
        "water": {"molecularFormula": "H2O"},
        "nacl": {"molecularFormula": "NaCl"},
    },
    "columns": {
        "m_nacl": {"role": "composition", "quantity": "molality", "unit": "mol/kg",
                   "compound": "nacl"},
        "rho": {"role": "output", "quantity": "density", "unit": "kg/m3"},
    },
    "constants": [{"quantity": "temperature", "value": 298.15, "unit": "K"}],
}


def _comps_by_output(doc):
    return {
        s.datapoint[0].outputValue[0].value: next(
            c.composition for c in s.condition if c.composition
        )
        for ds in doc.dataset for s in ds.series
    }


def test_a_molality_column_becomes_mole_fractions_without_a_density():
    # 1 kg water = 1000/18.015 = 55.5093 mol; x_NaCl = 1/56.5093 = 0.0176962.
    # b = 0 is the pure solvent, not an absent composition.
    df = pd.DataFrame({"m_nacl": [1.0, 0.0], "rho": [1036.0, 997.0]})
    doc = build_document(df, SALT_WATER)
    comps = _comps_by_output(doc)
    salt = {e.compoundID: e for e in comps[1036.0].entry}
    assert salt["nacl"].value == pytest.approx(0.0176962, abs=1e-7)
    assert salt["water"].value == pytest.approx(1 - 0.0176962, abs=1e-7)
    assert (salt["nacl"].sourceBasis, salt["nacl"].sourceValue) == ("molality", 1.0)
    assert salt["nacl"].sourceUnit.ucumCode == "mol/kg"
    assert salt["water"].sourceBasis is None
    assert {e.compoundID: e.value for e in comps[997.0].entry} == {"water": 1.0}
    assert validate(as_dict(doc)).ok()


def test_a_molality_in_mmol_per_kg_is_converted_first():
    # 500 mmol/kg = 0.5 mol/kg; x_NaCl = 0.5/(0.5 + 55.5093) = 0.0089271
    spec = json.loads(json.dumps(SALT_WATER))
    spec["columns"]["m_nacl"]["unit"] = "mmol/kg"
    doc = build_document(pd.DataFrame({"m_nacl": [500.0], "rho": [1017.0]}), spec)
    comp = _comps_by_output(doc)[1017.0]
    assert {e.compoundID: e.value for e in comp.entry}["nacl"] == pytest.approx(
        0.0089271, abs=1e-7
    )


def test_a_fixed_molality_in_the_mapping():
    spec = json.loads(json.dumps(SALT_WATER))
    del spec["columns"]["m_nacl"]
    spec["composition"] = {"type": "molality", "entry": {"nacl": 1.0}}
    doc = build_document(pd.DataFrame({"rho": [1036.0]}), spec)
    comp = _comps_by_output(doc)[1036.0]
    assert {e.compoundID: e.value for e in comp.entry}["nacl"] == pytest.approx(
        0.0176962, abs=1e-7
    )


def test_a_salt_in_a_eutectic_solvent_is_per_kg_of_the_solvent():
    # NaCl 0.5 mol/kg in ChCl:urea 1:2. M_DES = (139.623 + 2·60.056)/3 =
    # 86.5783 g/mol, so 1 kg of DES is 11.55023 mol: x_NaCl = 0.5/12.05023 =
    # 0.041493, x_chcl = (11.55023/3)/12.05023 = 0.319502, x_urea = 0.639005
    spec = {
        "compounds": {
            "chcl": {"molecularFormula": "C5H14ClNO"},
            "urea": {"molecularFormula": "CH4N2O"},
            "nacl": {"molecularFormula": "NaCl"},
        },
        "columns": {
            "ratio": {"role": "composition_ratio", "components": ["chcl", "urea"]},
            "m_nacl": {"role": "composition", "quantity": "molality", "unit": "mol/kg",
                       "compound": "nacl"},
            "rho": {"role": "output", "quantity": "density", "unit": "kg/m3"},
        },
    }
    df = pd.DataFrame({"ratio": ["1:2"], "m_nacl": [0.5], "rho": [1210.0]})
    comp = _comps_by_output(build_document(df, spec))[1210.0]
    assert {e.compoundID: e.value for e in comp.entry} == pytest.approx(
        {"nacl": 0.041493, "chcl": 0.319502, "urea": 0.639005}, abs=1e-6
    )
    assert {e.compoundID: e.sourceBasis for e in comp.entry} == {
        "nacl": "molality", "chcl": "amount_ratio", "urea": "amount_ratio",
    }


def test_the_solvent_of_a_molality_must_be_unambiguous():
    spec = json.loads(json.dumps(SALT_WATER))
    spec["compounds"]["ethanol"] = {"molecularFormula": "C2H6O"}
    df = pd.DataFrame({"m_nacl": [1.0], "rho": [1000.0]})
    with pytest.raises(TabularIngestError, match="Name it under `solvent:`"):
        build_document(df, spec)
    spec["solvent"] = ["water"]
    comp = _comps_by_output(build_document(df, spec))[1000.0]
    assert {e.compoundID for e in comp.entry} == {"nacl", "water"}


def test_a_solvent_of_several_compounds_needs_their_proportions():
    spec = json.loads(json.dumps(SALT_WATER))
    spec["compounds"]["ethanol"] = {"molecularFormula": "C2H6O"}
    spec["solvent"] = ["water", "ethanol"]
    with pytest.raises(TabularIngestError, match="composition_ratio"):
        build_document(pd.DataFrame({"m_nacl": [1.0], "rho": [1000.0]}), spec)


def test_a_molality_needs_the_molar_mass_of_its_solvent_only():
    spec = json.loads(json.dumps(SALT_WATER))
    spec["compounds"]["nacl"] = {}  # the solute's is not needed
    comp = _comps_by_output(build_document(pd.DataFrame({"m_nacl": [1.0], "rho": [1036.0]}), spec))
    assert {e.compoundID: e.value for e in comp[1036.0].entry}["nacl"] == pytest.approx(
        0.0176962, abs=1e-7
    )
    spec["compounds"]["water"] = {}
    with pytest.raises(TabularIngestError, match=r"molar mass of the solvent \['water'\]"):
        build_document(pd.DataFrame({"m_nacl": [1.0], "rho": [1036.0]}), spec)


def test_a_stated_molality_uncertainty_is_not_passed_to_the_mole_fraction():
    spec = json.loads(json.dumps(SALT_WATER))
    spec["uncertainties"] = {"m_nacl": {"value": 0.002, "unit": "mol/kg"}}
    with pytest.warns(UserWarning, match="molality uncertainty"):
        doc = build_document(pd.DataFrame({"m_nacl": [1.0], "rho": [1036.0]}), spec)
    comp = _comps_by_output(doc)[1036.0]
    assert all(e.uncertainty is None for e in comp.entry)


def test_a_molality_input_axis_is_only_for_a_titration():
    columns = {
        "m": {"role": "input", "quantity": "molality", "unit": "mol/kg", "compound": "nacl"},
        "rho": {"role": "output", "quantity": "density", "unit": "kg/m3"},
    }
    with pytest.raises(ValueError, match="role: composition"):
        load_spec({"compounds": {"nacl": {}, "water": {}}, "columns": columns})
    load_spec({"compounds": {"nacl": {}, "water": {}}, "columns": columns,
               "series": {"in_situ": True}})


def test_a_molality_must_be_per_kg():
    spec = json.loads(json.dumps(SALT_WATER))
    spec["columns"]["m_nacl"]["unit"] = "mol/L"
    with pytest.raises(ValueError, match="per kg of solvent"):
        load_spec(spec)


def test_a_fraction_column_is_dimensionless():
    with pytest.raises(ValueError, match="dimensionless"):
        load_spec({
            "compounds": {"water": {}},
            "columns": {"w": {"role": "composition", "quantity": "mass_fraction",
                              "unit": "%", "compound": "water"}},
        })


def test_a_solvent_without_a_molality_is_refused():
    spec = mapping()
    spec["solvent"] = ["water"]
    with pytest.raises(ValueError, match="molalities only"):
        load_spec(spec)


# --- a molality held for the whole table is a composition too -----------------

SALT_CONSTANT = {
    "compounds": {
        "water": {"molecularFormula": "H2O"},
        "nacl": {"molecularFormula": "NaCl"},
    },
    "columns": {
        "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
        "rho": {"role": "output", "quantity": "density", "unit": "kg/m3"},
    },
    "constants": [
        {"quantity": "molality", "value": 1.0, "unit": "mol/kg", "compound": "nacl"},
    ],
}


def test_a_molality_constant_becomes_the_composition():
    # Same arithmetic as the column: x_NaCl = 1/(1 + 1000/18.015) = 0.0176962.
    # It is no longer a fixed condition with an axis of its own.
    df = pd.DataFrame({"T [K]": [298.15, 308.15], "rho": [1036.0, 1032.0]})
    doc = build_document(df, SALT_CONSTANT)
    series = doc.dataset[0].series
    assert len(series) == 1
    comp = next(c.composition for c in series[0].condition if c.composition)
    assert {e.compoundID: e.value for e in comp.entry}["nacl"] == pytest.approx(
        0.0176962, abs=1e-7
    )
    assert not any(c.quantity == QuantityKind.MOLALITY for c in series[0].condition)
    axes = [d.quantity for d in doc.stateSpace[0].inputDimension]
    assert QuantityKind.MOLALITY not in axes
    assert QuantityKind.MOLE_FRACTION in axes
    assert validate(as_dict(doc)).ok()


def test_a_molality_constant_next_to_salt_free_solvent_fractions():
    # NaCl 0.5 mol/kg in water/ethanol given salt free, x' = 0.7/0.3: the
    # fractions close to 1 without the salt, so they are the solvent.
    # M_solv = 0.7·18.015 + 0.3·46.069 = 26.4312 g/mol, 1 kg = 37.83407 mol;
    # x_NaCl = 0.5/38.33407 = 0.013043, x_w = 0.7·37.83407/38.33407 = 0.690870,
    # x_et = 0.296087
    spec = json.loads(json.dumps(SALT_CONSTANT))
    spec["compounds"]["ethanol"] = {"molecularFormula": "C2H6O"}
    spec["constants"][0]["value"] = 0.5
    spec["columns"]["x_w"] = {"role": "composition", "quantity": "mole_fraction",
                              "compound": "water"}
    spec["columns"]["x_et"] = {"role": "composition", "quantity": "mole_fraction",
                               "compound": "ethanol"}
    df = pd.DataFrame({"T [K]": [298.15], "x_w": [0.7], "x_et": [0.3], "rho": [950.0]})
    comp = next(
        c.composition for c in build_document(df, spec).dataset[0].series[0].condition
        if c.composition
    )
    assert {e.compoundID: e.value for e in comp.entry} == pytest.approx(
        {"nacl": 0.013043, "water": 0.690870, "ethanol": 0.296087}, abs=1e-6
    )
    assert {e.compoundID: (e.sourceBasis, e.sourceValue) for e in comp.entry} == {
        "nacl": ("molality", 0.5),
        "water": ("solvent_mole_fraction", 0.7),
        "ethanol": ("solvent_mole_fraction", 0.3),
    }


def test_solvent_fractions_next_to_a_molality_must_still_close():
    spec = json.loads(json.dumps(SALT_CONSTANT))
    spec["compounds"]["ethanol"] = {"molecularFormula": "C2H6O"}
    spec["columns"]["x_w"] = {"role": "composition", "quantity": "mole_fraction",
                              "compound": "water"}
    spec["columns"]["x_et"] = {"role": "composition", "quantity": "mole_fraction",
                               "compound": "ethanol"}
    df = pd.DataFrame({"T [K]": [298.15], "x_w": [0.6], "x_et": [0.3], "rho": [950.0]})
    with pytest.raises(TabularIngestError, match="not 1"):
        build_document(df, spec)


def test_a_molality_constant_joins_a_molality_column():
    # per kg water: 55.5093 + 0.5 NaCl + 0.1 KCl = 56.1093 mol;
    # x_NaCl = 0.0089112, x_KCl = 0.0017822
    spec = json.loads(json.dumps(SALT_WATER))
    spec["compounds"]["kcl"] = {"molecularFormula": "KCl"}
    spec["constants"] = [
        {"quantity": "molality", "value": 0.1, "unit": "mol/kg", "compound": "kcl"},
    ]
    spec["solvent"] = ["water"]
    doc = build_document(pd.DataFrame({"m_nacl": [0.5], "rho": [1020.0]}), spec)
    comp = _comps_by_output(doc)[1020.0]
    assert {e.compoundID: e.value for e in comp.entry} == pytest.approx(
        {"nacl": 0.0089112, "kcl": 0.0017822, "water": 1 - 0.0089112 - 0.0017822}, abs=1e-7
    )


def test_a_molality_given_as_a_constant_and_a_column_is_refused():
    spec = json.loads(json.dumps(SALT_WATER))
    spec["constants"] = [
        {"quantity": "molality", "value": 0.1, "unit": "mol/kg", "compound": "nacl"},
    ]
    with pytest.raises(ValueError, match="molality twice"):
        load_spec(spec)


def test_a_molality_constant_needs_its_compound_and_a_per_kg_unit():
    spec = json.loads(json.dumps(SALT_CONSTANT))
    del spec["constants"][0]["compound"]
    with pytest.raises(ValueError, match="needs its `compound`"):
        load_spec(spec)
    spec = json.loads(json.dumps(SALT_CONSTANT))
    spec["constants"][0]["unit"] = "mol/L"
    with pytest.raises(ValueError, match="per kg of solvent"):
        load_spec(spec)


def test_a_molality_constant_uncertainty_is_not_passed_to_the_mole_fraction():
    spec = json.loads(json.dumps(SALT_CONSTANT))
    spec["constants"][0]["uncertainty"] = {"value": 0.002, "unit": "mol/kg"}
    with pytest.warns(UserWarning, match="molality uncertainty"):
        build_document(pd.DataFrame({"T [K]": [298.15], "rho": [1036.0]}), spec)


def test_in_a_titration_a_molality_constant_stays_a_fixed_condition():
    spec = json.loads(json.dumps(SALT_CONSTANT))
    spec["compounds"]["ethanol"] = {"molecularFormula": "C2H6O"}
    spec["series"] = {"in_situ": True}
    spec["columns"]["x_et"] = {"role": "composition", "quantity": "mole_fraction",
                               "compound": "ethanol"}
    df = pd.DataFrame({"T [K]": [298.15, 298.15], "x_et": [0.1, 0.2], "rho": [1030.0, 1020.0]})
    doc = build_document(df, spec)
    held = [c for c in doc.dataset[0].series[0].condition if c.quantity == QuantityKind.MOLALITY]
    assert len(held) == 1 and held[0].value == 1.0


def test_the_scaffold_proposes_a_molality_as_composition_and_says_what_to_check():
    df = pd.DataFrame({"molality(nacl) [mol/kg]": [0.5], "density [kg/m3]": [1017.0]})
    spec, notes = scaffold_spec(df)
    col = spec.columns["molality(nacl) [mol/kg]"]
    assert (col.role, col.quantity, col.compound, col.unit) == (
        "composition", "molality", "nacl", "mol/kg"
    )
    assert any("per kg of *solution*" in n for n in notes)


# ---------------------------------------------------------------------------
# One table, several systems
# ---------------------------------------------------------------------------


def test_a_table_of_several_mixtures_gets_one_system_each():
    # A System declares membership, and systemID sits on the DataSet. One system
    # over all four compounds would name a fluid that was never prepared.
    doc = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})

    members = {s.systemID: {c.compoundID for c in s.component} for s in doc.system}
    assert members == {
        "sys_betcl_ga": {"betcl", "ga"},
        "sys_betcl_meg": {"betcl", "meg"},
        "sys_betcl_gly": {"betcl", "gly"},
    }
    assert {ds.systemID for ds in doc.dataset} == set(members)
    assert validate(as_dict(doc)).ok()


def test_every_component_of_a_system_is_actually_in_its_samples():
    # The failure this prevents: a system listing compounds no sample contains.
    doc = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})
    systems = {s.systemID: {c.compoundID for c in s.component} for s in doc.system}

    for ds in doc.dataset:
        for series in ds.series:
            comp = next(c.composition for c in series.condition if c.composition)
            assert {e.compoundID for e in comp.entry} == systems[ds.systemID]


def test_the_compounds_stay_shared_across_the_systems():
    # Splitting systems must not split the paper: one citation, one compound
    # list, one document. betcl belongs to all three mixtures.
    doc = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})
    assert {c.compoundID for c in doc.compound} == {"betcl", "ga", "meg", "gly"}
    assert len(doc.stateSpace) == 1
    assert {ds.stateSpaceID for ds in doc.dataset} == {"ss"}


def test_one_mixture_at_many_states_stays_one_system():
    # The ordinary case: same components, different amounts — one system.
    doc = build_document(WIDE_BY_COMPOSITION, RESHAPE_SPEC)
    assert [s.systemID for s in doc.system] == ["sys_chcl_glycerol"]
    assert len(doc.dataset) == 1
    assert len(doc.dataset[0].series) == 2


def test_the_system_identifier_says_what_the_system_is():
    # Two tables of one paper on the same mixture must merge onto one system,
    # and two on different mixtures must not. A constant id did neither.
    from fairfluids.export.roundtrip import merge_documents

    same = build_document(WIDE_BY_COMPOSITION, RESHAPE_SPEC)
    other = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})
    merged = merge_documents([as_dict(same), as_dict(other)])

    ids = {s["systemID"] for s in merged["system"]}
    assert ids == {"sys_chcl_glycerol", "sys_betcl_ga", "sys_betcl_meg", "sys_betcl_gly"}
    assert len(merge_documents([as_dict(same), as_dict(same)])["system"]) == 1


def test_a_table_without_composition_keeps_the_declared_system():
    # Nothing distinguishes the samples, so nothing may be invented.
    df = pd.DataFrame({"T [K]": [293.15, 303.15], "rho": [1.05, 1.04]})
    spec = {
        "compounds": {"water": {}, "glycerol": {}},
        "columns": {
            "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
            "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        },
    }
    doc = build_document(df, spec)
    assert [s.systemID for s in doc.system] == ["sys_water_glycerol"]
    assert {c.compoundID for c in doc.system[0].component} == {"water", "glycerol"}


def test_system_identifiers_do_not_depend_on_row_order():
    reversed_rows = MEASUREMENTS.iloc[::-1].reset_index(drop=True)
    a = build_document(MEASUREMENTS, RATIO_SPEC, related={"t1": FORMULATION})
    b = build_document(reversed_rows, RATIO_SPEC, related={"t1": FORMULATION})
    assert sorted(s.systemID for s in a.system) == sorted(s.systemID for s in b.system)


# ---------------------------------------------------------------------------
# How the sample was made, when the table says so
# ---------------------------------------------------------------------------


def test_a_synthesis_temperature_lands_in_the_preparation():
    """Found on a real paper: a formulation table's "forming temperature".

    The paper stirred the mixture at that temperature until it turned liquid.
    It is not measured on the sample, so it is not a datapoint — and calling it
    a melting point would be a reading the paper never made.
    """
    df = pd.DataFrame(
        {
            "sample": ["A", "A", "B", "B"],
            "T_F / Cel": [85, 85, 90, 90],
            "T [K]": [293.15, 303.15, 293.15, 303.15],
            "rho": [1.34, 1.33, 1.13, 1.12],
        }
    )
    spec = {
        "series": {"key": ["sample"]},
        "compounds": {"betcl": {}, "ga": {}},
        "columns": {
            "sample": {"role": "series_key"},
            "T_F / Cel": {"role": "preparation", "field": "temperature", "unit": "Cel"},
            "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
            "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        },
    }
    doc = build_document(df, spec)

    samples = {s.sampleID: s for s in doc.sample}
    preparations = [samples[s.sampleID].preparation for s in doc.dataset[0].series]
    assert [p.temperature for p in preparations] == [85.0, 90.0]
    assert preparations[0].temperatureUnit.ucumCode == "Cel"
    # and it stayed out of the measured axes
    assert [d.quantity.value for d in doc.stateSpace[0].outputDimension] == ["density"]
    assert validate(as_dict(doc)).ok()


def test_rows_prepared_differently_within_one_series_are_refused():
    """Disagreement means the grouping is wrong, not that one row wins."""
    df = pd.DataFrame(
        {
            "T_F / Cel": [85, 90],
            "T [K]": [293.15, 303.15],
            "rho": [1.34, 1.33],
        }
    )
    spec = {
        "compounds": {"betcl": {}},
        "columns": {
            "T_F / Cel": {"role": "preparation", "field": "temperature", "unit": "Cel"},
            "T [K]": {"role": "input", "quantity": "temperature", "unit": "K"},
            "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        },
    }
    with pytest.raises(TabularIngestError, match="disagree within one series"):
        build_document(df, spec)


def test_a_preparation_column_must_name_a_field_that_exists():
    df = pd.DataFrame({"x": ["stirred"], "rho": [1.0]})
    spec = {
        "compounds": {"water": {}},
        "columns": {
            "x": {"role": "preparation", "field": "colour"},
            "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        },
    }
    with pytest.raises(ValueError, match="role='preparation' needs a `field`"):
        build_document(df, spec)


def test_a_numeric_preparation_field_needs_its_unit():
    df = pd.DataFrame({"T_F": [85], "rho": [1.0]})
    spec = {
        "compounds": {"water": {}},
        "columns": {
            "T_F": {"role": "preparation", "field": "temperature"},
            "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        },
    }
    with pytest.raises(ValueError, match="needs a `unit`"):
        build_document(df, spec)


# ---------------------------------------------------------------------------
# Undoing what the printed page did to a table
# ---------------------------------------------------------------------------

#: A published table as a PDF parser hands it back: the caption occupies the
#: first row, the HBD cell is merged down the page, and footnote markers ride
#: along inside the values. All three seen on one real table.
#:
#: Footnote (b) of that table read "Data were taken from our previous study for
#: comparison" — the marker is provenance, not decoration.
PRINTED = pd.DataFrame(
    {
        "Table 1. Properties of the pure DESs.": ["DES", "ChCl-Gly", "ChCl-Gly", "Bet-Gly"],
        "Unnamed: 1": ["HBD", "Gly", "", ""],
        "Unnamed: 2": ["Molar Ratio", "1:2", "1:8", "1 : 1 ^ a )"],
        "Unnamed: 3": ["rho", "1.185 ± 0.018", "1.239 ± 0.003", "1.153 ^ b )"],
    }
)

PRINTED_SPEC = {
    "layout": {"header_row": 1, "fill_down": ["DES", "HBD"]},
    "footnotes": {"a": "keep", "b": "drop"},
    "series": {"key": ["DES", "Molar Ratio"]},
    "compounds": {"chcl": {}, "bet": {}, "gly": {}},
    "compound_names": {"ChCl-Gly": "chcl", "Bet-Gly": "bet", "Gly": "gly"},
    "columns": {
        "DES": {"role": "ignore"},
        "HBD": {"role": "ignore"},
        "Molar Ratio": {
            "role": "composition_ratio",
            "component_columns": ["DES", "HBD"],
        },
        "rho": {
            "role": "output", "quantity": "density", "unit": "g/mL",
            "inline_uncertainty": True,
        },
    },
}


def all_series(doc):
    """Every series of the document — the samples split across DataSets by system."""
    return [s for ds in doc.dataset for s in ds.series]


def test_a_caption_in_the_first_row_does_not_become_the_header():
    doc = build_document(PRINTED, PRINTED_SPEC)
    assert len(all_series(doc)) == 2
    assert validate(as_dict(doc)).ok()


def test_a_cell_merged_down_the_page_is_carried_down():
    doc = build_document(PRINTED, PRINTED_SPEC)
    compositions = [
        {e.compoundID: round(e.value, 4) for e in s.condition[0].composition.entry}
        for s in all_series(doc)
    ]
    # the blank HBD cells continue "Gly", so every sample keeps its partner
    assert all("gly" in c for c in compositions)
    assert compositions[1] == {"chcl": 0.1111, "gly": 0.8889}


def test_a_value_the_paper_marks_as_someone_elses_is_not_ingested():
    """The failure the round trip cannot see.

    "1.153" really does occur in a parsed cell, so every numeric check would
    confirm it. Only the footnote says it was measured in another study.
    """
    doc = build_document(PRINTED, PRINTED_SPEC)
    values = [d.outputValue[0].value for s in all_series(doc) for d in s.datapoint]
    assert values == [1.185, 1.239]


def test_a_harmless_marker_leaves_the_value_readable():
    doc = build_document(PRINTED, PRINTED_SPEC)
    # "1 : 1 ^ a )" is still the ratio 1:1 — the footnote only adds context
    first = all_series(doc)[0]
    assert first.datapoint[0].outputValue[0].uncertainty.value == 0.018


def test_an_undeclared_footnote_marker_stops_the_ingest():
    spec = json.loads(json.dumps(PRINTED_SPEC))
    del spec["footnotes"]["b"]
    with pytest.raises(TabularIngestError, match="carries footnote marker 'b'"):
        build_document(PRINTED, spec)


def test_an_exponent_is_not_mistaken_for_a_footnote_marker():
    from fairfluids.ingest.tabular.layout import split_footnote_markers

    assert split_footnote_markers("1.24 ^ b )") == ("1.24", ["b"])
    assert split_footnote_markers("1.24 ^ 2") == ("1.24 ^ 2", [])
    assert split_footnote_markers("5e-3") == ("5e-3", [])
    # a name's last letter is not a marker: no digit before it, no bracket
    assert split_footnote_markers("ChCl") == ("ChCl", [])


def test_filling_a_measurement_column_down_is_refused():
    """A blank measurement cell means the paper reports nothing there.

    Repeating the value above would fabricate a number that the round trip
    would then happily confirm, since it does occur in a parsed cell.
    """
    spec = json.loads(json.dumps(mapping()))
    spec["layout"] = {"fill_down": ["density [kg/m3]"]}
    with pytest.raises(ValueError, match="would invent a measurement"):
        build_document(WIDE, spec)


def test_filling_a_column_the_table_does_not_have_is_refused():
    spec = json.loads(json.dumps(mapping()))
    spec["layout"] = {"fill_down": ["HBD"]}
    with pytest.raises(TabularIngestError, match="does not have"):
        build_document(WIDE, spec)


def test_a_header_row_past_the_end_of_the_table_is_refused():
    spec = json.loads(json.dumps(mapping()))
    spec["layout"] = {"header_row": 99}
    with pytest.raises(TabularIngestError, match="past the end"):
        build_document(WIDE, spec)


# ---------------------------------------------------------------------------
# Uncertainties the table states once, in a footnote
# ---------------------------------------------------------------------------

#: A thermophysical table as it is actually printed: no uncertainty column,
#: because they are all stated once underneath.
FOOTED = pd.DataFrame(
    {
        "T/K": ["293.15", "303.15"],
        "x1": ["0.25", "0.25"],
        "x2": ["0.75", "0.75"],
        "rho": ["1.1902", "1.1703"],
    }
)

FOOTED_SPEC = {
    "compounds": {"chcl": {}, "gly": {}},
    "columns": {
        "T/K": {"role": "input", "quantity": "temperature", "unit": "K"},
        "x1": {"role": "composition", "quantity": "mole_fraction", "compound": "chcl"},
        "x2": {"role": "composition", "quantity": "mole_fraction", "compound": "gly"},
        "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
    },
    "constants": [
        {"quantity": "pressure", "value": 101.325, "unit": "kPa",
         "uncertainty": {"value": 0.5, "unit": "kPa", "quote": "u(P) = 0.5 kPa"}}
    ],
    "uncertainties": {
        "T/K": {"value": 0.05, "unit": "K",
                "quote": "Standard uncertainties are u(T) = 0.05 K"},
        "rho": {"value": 0.05, "unit": "g/cm3", "quote": "u(rho) = 0.05 g cm-3"},
        "x1": {"value": 0.0001, "quote": "u(x) = 1e-4"},
    },
}


def test_an_uncertainty_stated_under_the_table_reaches_every_row():
    doc = build_document(FOOTED, FOOTED_SPEC)
    values = [
        v for s in all_series(doc) for d in s.datapoint for v in d.inputValue + d.outputValue
    ]
    assert len(values) == 4
    assert all(v.uncertainty and v.uncertainty.value == 0.05 for v in values)


def test_the_footnote_itself_is_kept_as_the_source():
    """The number is the one part of the uncertainty that is in no cell."""
    doc = build_document(FOOTED, FOOTED_SPEC)
    point = all_series(doc)[0].datapoint[0]
    assert point.outputValue[0].uncertainty.source == "u(rho) = 0.05 g cm-3"


def test_a_fixed_condition_carries_its_uncertainty_too():
    doc = build_document(FOOTED, FOOTED_SPEC)
    pressure = next(
        c for c in all_series(doc)[0].condition if c.quantity == QuantityKind.PRESSURE
    )
    assert pressure.uncertainty.value == 0.5


def test_the_composition_carries_u_of_x():
    doc = build_document(FOOTED, FOOTED_SPEC)
    composition = next(c for c in all_series(doc)[0].condition if c.composition)
    chcl = next(e for e in composition.composition.entry if e.compoundID == "chcl")
    assert chcl.uncertainty.value == 0.0001


def test_a_column_that_reports_its_own_uncertainty_refuses_the_footnote():
    """Two uncertainties for one value, and no way to tell which was meant."""
    spec = json.loads(json.dumps(FOOTED_SPEC))
    spec["columns"]["u_rho"] = {"role": "uncertainty"}
    spec["columns"]["rho"]["uncertainty"] = "u_rho"
    with pytest.raises(ValidationError, match="already reports its own uncertainty"):
        build_document(FOOTED, spec)


def test_an_uncertainty_in_another_unit_is_refused():
    """0.05 K and 0.05 °C are not the same error bar."""
    spec = json.loads(json.dumps(FOOTED_SPEC))
    spec["uncertainties"]["T/K"]["unit"] = "Cel"
    with pytest.raises(ValidationError, match="does not convert an uncertainty"):
        build_document(FOOTED, spec)


def test_an_uncertainty_for_a_column_the_table_lacks_is_refused():
    spec = json.loads(json.dumps(FOOTED_SPEC))
    spec["uncertainties"]["viscosity"] = {"value": 1.0, "unit": "mPa.s"}
    with pytest.raises(ValidationError, match="not in `columns`"):
        build_document(FOOTED, spec)


def test_a_negative_uncertainty_is_refused():
    spec = json.loads(json.dumps(FOOTED_SPEC))
    spec["uncertainties"]["rho"]["value"] = -0.05
    with pytest.raises(ValidationError, match="must be positive"):
        build_document(FOOTED, spec)


# ---------------------------------------------------------------------------
# A label written across a row of the body
# ---------------------------------------------------------------------------

#: The normal shape of a thermophysical table: the system is named once, in a
#: row of its own, and the rows beneath belong to it.
GROUPED = pd.DataFrame(
    {
        "x1": ["TB: P2 (x1) + Water (x2)", "0.2000", "0.4000",
               "TB: P4 (x1) + Water (x2)", "0.2000", "0.4000"],
        "x2": ["", "0.8000", "0.6000", "", "0.8000", "0.6000"],
        "rho": ["", "1.0976", "1.1234", "", "1.0856", "1.1102"],
    }
)

GROUPED_SPEC = {
    "layout": {"group_from_rows": {"column": "system", "when": r"^TB:"}},
    "series": {"key": ["system"]},
    "compounds": {"tb": {}, "water": {}},
    "columns": {
        "system": {"role": "series_key"},
        "x1": {"role": "composition", "quantity": "mole_fraction", "compound": "tb"},
        "x2": {"role": "composition", "quantity": "mole_fraction", "compound": "water"},
        "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
    },
}


def test_a_heading_row_tells_the_groups_apart():
    """Without it both blocks collapse: the rows that distinguish them read as data."""
    doc = build_document(GROUPED, GROUPED_SPEC)
    labels = {s.description.split(",")[0] for s in all_series(doc)}
    assert labels == {"system=TB: P2 (x1) + Water (x2)",
                      "system=TB: P4 (x1) + Water (x2)"}


def test_the_heading_row_itself_is_not_a_measurement():
    doc = build_document(GROUPED, GROUPED_SPEC)
    values = [d.outputValue[0].value for s in all_series(doc) for d in s.datapoint]
    assert sorted(values) == [1.0856, 1.0976, 1.1102, 1.1234]


def test_data_before_the_first_heading_is_refused():
    """Assigning it to no group would quietly make a nameless seventh sample."""
    df = pd.concat([GROUPED.iloc[[1]], GROUPED], ignore_index=True)
    with pytest.raises(TabularIngestError, match="no group heading has appeared yet"):
        build_document(df, GROUPED_SPEC)


def test_an_expression_matching_every_row_is_refused():
    spec = json.loads(json.dumps(GROUPED_SPEC))
    spec["layout"]["group_from_rows"]["when"] = "."
    with pytest.raises(TabularIngestError, match="nothing is left as data"):
        build_document(GROUPED, spec)


def test_a_group_column_the_table_already_has_is_refused():
    spec = json.loads(json.dumps(GROUPED_SPEC))
    spec["layout"]["group_from_rows"]["column"] = "rho"
    with pytest.raises(TabularIngestError, match="already has one"):
        build_document(GROUPED, spec)


# ---------------------------------------------------------------------------
# A factor in the header
# ---------------------------------------------------------------------------

SCALED = pd.DataFrame(
    {
        "x1": ["0.25", "0.25"],
        "x2": ["0.75", "0.75"],
        "VmE": ["-0.1234", "-0.2468"],
        "u": ["0.0010", "0.0012"],
    }
)

SCALED_SPEC = {
    "compounds": {"a": {}, "b": {}},
    "columns": {
        "x1": {"role": "composition", "quantity": "mole_fraction", "compound": "a"},
        "x2": {"role": "composition", "quantity": "mole_fraction", "compound": "b"},
        # header: "V_m^E (x 10^6 m3 mol-1)"
        "VmE": {"role": "output", "quantity": "excess_molar_volume",
                "unit": "m3/mol", "scale": 1e-6, "uncertainty": "u"},
        "u": {"role": "uncertainty"},
    },
}


def test_a_factor_in_the_header_is_applied_not_retyped():
    doc = build_document(SCALED, SCALED_SPEC)
    values = [d.outputValue[0].value for s in all_series(doc) for d in s.datapoint]
    assert values == [-1.234e-07, -2.468e-07]


def test_scaling_keeps_the_precision_the_paper_reported():
    """In binary -0.1234 * 1e-6 is -1.2339999999999998e-07: sixteen digits for four."""
    doc = build_document(SCALED, SCALED_SPEC)
    assert repr(all_series(doc)[0].datapoint[0].outputValue[0].value) == "-1.234e-07"


def test_the_uncertainty_column_is_scaled_with_its_value():
    """It is printed at the header's scale too, not in the declared unit."""
    doc = build_document(SCALED, SCALED_SPEC)
    assert all_series(doc)[0].datapoint[0].outputValue[0].uncertainty.value == 1e-09


def test_scaling_a_composition_is_refused():
    spec = json.loads(json.dumps(SCALED_SPEC))
    spec["columns"]["x1"]["scale"] = 0.01
    with pytest.raises(ValidationError, match="`scale` applies to a measured"):
        build_document(SCALED, spec)
