"""The fillable template, and reading one back without a mapping file.

The template exists to prevent entry errors, so the tests are mostly about the
guard rails: units in the headers, compounds fixed up front, metadata named, and
a filled workbook that reconstructs its own mapping.
"""

from __future__ import annotations

import pytest

openpyxl = pytest.importorskip("openpyxl")

from fairfluids.ingest.tabular import (  # noqa: E402
    build_template_spec,
    from_table,
    read_filled,
    write_template,
)
from fairfluids.ingest.tabular.template import (  # noqa: E402
    DATA_SHEET,
    TemplateError,
    header_for,
)


@pytest.fixture
def template(tmp_path):
    spec = build_template_spec(
        properties=["density", "viscosity"],
        inputs=["temperature"],
        compounds=["water", "glycerol"],
        document_id="glyceline_2026",
    )
    return write_template(spec, tmp_path / "template.xlsx")


# ---------------------------------------------------------------------------
# What the template contains
# ---------------------------------------------------------------------------


def test_headers_carry_the_unit_and_the_compound(template):
    wb = openpyxl.load_workbook(template)
    headers = [c.value for c in wb[DATA_SHEET][1]]
    assert headers == [
        "mole_fraction(water)",
        "mole_fraction(glycerol)",
        "temperature [K]",
        "density [kg/m3]",
        "u(density [kg/m3])",
        "viscosity [mPa.s]",
        "u(viscosity [mPa.s])",
    ]


def test_every_data_column_rejects_non_numeric_entry(template):
    wb = openpyxl.load_workbook(template)
    validations = wb[DATA_SHEET].data_validations.dataValidation
    assert len(validations) == len(list(wb[DATA_SHEET][1]))
    assert {v.type for v in validations} == {"decimal"}


def test_method_type_is_a_dropdown_of_the_vocabulary(template):
    wb = openpyxl.load_workbook(template)
    dv = wb["metadata"].data_validations.dataValidation
    assert len(dv) == 1 and dv[0].type == "list"
    assert "experimental" in dv[0].formula1 and "simulation" in dv[0].formula1


def test_compounds_are_seeded_so_ids_match_the_data_headers(template):
    wb = openpyxl.load_workbook(template)
    ids = [wb["compounds"].cell(row=r, column=1).value for r in (2, 3)]
    assert ids == ["water", "glycerol"]


def test_readme_sheet_comes_first(template):
    assert openpyxl.load_workbook(template).sheetnames[0] == "README"


def test_unit_override_reaches_the_header(tmp_path):
    spec = build_template_spec(
        properties=["density"], units={"temperature": "Cel", "density": "g/cm3"}
    )
    assert "temperature [Cel]" in spec.columns
    assert "density [g/cm3]" in spec.columns


def test_uncertainty_columns_can_be_left_out(tmp_path):
    spec = build_template_spec(properties=["density"], uncertainty=False)
    assert not [c for c in spec.columns if c.startswith("u(")]


def test_unknown_quantity_is_refused_with_a_pointer_to_the_vocabulary():
    with pytest.raises(TemplateError, match="unknown quantity 'dichte'"):
        build_template_spec(properties=["dichte"])


def test_a_template_must_measure_something():
    with pytest.raises(TemplateError, match="at least one measured property"):
        build_template_spec(properties=[])


def test_csv_template_is_just_the_header_row(tmp_path):
    spec = build_template_spec(properties=["density"], compounds=["water"])
    path = write_template(spec, tmp_path / "t.csv")
    assert path.read_text().strip() == ",".join(spec.columns)


def test_header_for_matches_what_the_scaffold_parses():
    from fairfluids.ingest.tabular import parse_header

    assert parse_header(header_for("density", unit="kg/m3")) == ("density", None, "kg/m3")
    assert parse_header(header_for("mole_fraction", unit="1", compound="water")) == (
        "mole_fraction",
        "water",
        None,
    )


# ---------------------------------------------------------------------------
# Filling it in and reading it back
# ---------------------------------------------------------------------------


def _fill(path, rows, metadata=None, compounds=None):
    wb = openpyxl.load_workbook(path)
    ws = wb[DATA_SHEET]
    for r, row in enumerate(rows, start=2):
        for c, value in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=value)

    if metadata:
        md = wb["metadata"]
        for r in range(2, md.max_row + 1):
            field = md.cell(row=r, column=1).value
            if field in metadata:
                md.cell(row=r, column=2, value=metadata[field])
    if compounds:
        cs = wb["compounds"]
        for r in range(2, cs.max_row + 1):
            cid = cs.cell(row=r, column=1).value
            if cid in compounds:
                for col, value in compounds[cid].items():
                    cs.cell(row=r, column=_COMPOUND_COL[col], value=value)
    wb.save(path)
    return path


_COMPOUND_COL = {"commonName": 2, "casNumber": 3, "standardInChIKey": 4}

ROWS = [
    (0.6, 0.4, 293.15, 1180.0, 0.5, 12.4, 0.1),
    (0.6, 0.4, 303.15, 1174.0, 0.5, 8.9, 0.1),
    (0.4, 0.6, 293.15, 1210.0, 0.5, 31.7, 0.2),
    (0.4, 0.6, 303.15, 1204.0, 0.5, 21.3, 0.2),
]


def test_a_filled_template_needs_no_mapping_file(template):
    _fill(
        template,
        ROWS,
        metadata={
            "dataset.name": "Glyceline densities",
            "method.name": "Anton Paar DMA 4500 M",
            "method.type": "experimental",
            "citation.doi": "10.1000/demo",
            "system.name": "Glycerol/water",
        },
        compounds={
            "water": {"commonName": "Water", "casNumber": "7732-18-5"},
            "glycerol": {"commonName": "Glycerol", "casNumber": "56-81-5"},
        },
    )

    doc, report = from_table(template)  # <- no spec argument
    assert report.ok(), [i.to_dict() for i in report.errors()]

    assert doc.documentID == "glyceline_2026"
    assert doc.citation.doi == "10.1000/demo"
    assert doc.method[0].name == "Anton Paar DMA 4500 M"
    assert doc.system[0].name == "Glycerol/water"
    assert {(c.compoundID, c.casNumber) for c in doc.compound} == {
        ("water", "7732-18-5"),
        ("glycerol", "56-81-5"),
    }

    # two mixtures -> two samples, two temperatures each
    series = doc.dataset[0].series
    assert len(series) == 2 and all(len(s.datapoint) == 2 for s in series)

    dp = series[0].datapoint[0]
    assert {(v.dimensionID, v.value) for v in dp.outputValue} == {
        ("density", 1180.0),
        ("viscosity", 12.4),
    }
    assert next(v for v in dp.outputValue if v.dimensionID == "density").uncertainty.value == 0.5


def test_values_survive_the_template_round_trip(template):
    from fairfluids import viz

    _fill(template, ROWS)
    doc, _ = from_table(template)
    df = viz.to_dataframe(doc)

    assert sorted(df["density [kg/m3]"].tolist()) == sorted(r[3] for r in ROWS)
    assert sorted(df["viscosity [mPa.s]"].tolist()) == sorted(r[5] for r in ROWS)
    assert sorted(df["temperature [K]"].tolist()) == sorted(r[2] for r in ROWS)
    assert sorted(df["mole_fraction(water)"].tolist()) == sorted(r[0] for r in ROWS)


def test_trailing_blank_rows_are_ignored(template):
    # The template ships 24 pre-validated rows; a user fills four of them.
    _fill(template, ROWS)
    data, _spec = read_filled(template)
    assert len(data) == len(ROWS)


def test_an_unfilled_template_says_so(template):
    from fairfluids.ingest.tabular import TabularIngestError

    with pytest.raises(TabularIngestError, match="no data points"):
        from_table(template)


def test_reading_a_foreign_workbook_is_refused(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "Tabelle1"
    path = tmp_path / "foreign.xlsx"
    wb.save(path)
    with pytest.raises(TemplateError, match="no 'data' sheet"):
        read_filled(path)


def test_template_for_a_ternary_mixture(tmp_path):
    spec = build_template_spec(
        properties=["density"], compounds=["chcl", "glycerol", "water"]
    )
    path = write_template(spec, tmp_path / "ternary.xlsx")
    wb = openpyxl.load_workbook(path)
    headers = [c.value for c in wb[DATA_SHEET][1]]
    assert headers[:3] == [
        "mole_fraction(chcl)",
        "mole_fraction(glycerol)",
        "mole_fraction(water)",
    ]
    assert [wb["compounds"].cell(row=r, column=1).value for r in (2, 3, 4)] == [
        "chcl",
        "glycerol",
        "water",
    ]

    _fill(
        path,
        [
            (0.25, 0.50, 0.25, 293.15, 1190.0, 0.5),
            (0.25, 0.50, 0.25, 303.15, 1184.0, 0.5),
            (0.20, 0.40, 0.40, 293.15, 1170.0, 0.5),
        ],
    )
    doc, report = from_table(path)
    assert report.ok(), [i.to_dict() for i in report.errors()]

    series = doc.dataset[0].series
    assert len(series) == 2  # two mixtures
    first = next(c for c in series[0].condition if c.composition)
    assert {e.compoundID: e.value for e in first.composition.entry} == {
        "chcl": 0.25,
        "glycerol": 0.50,
        "water": 0.25,
    }


def test_a_template_refuses_molality_as_an_input_axis():
    from fairfluids.ingest.tabular.template import TemplateError, build_template_spec

    with pytest.raises(TemplateError, match="composition"):
        build_template_spec(
            properties=["density"], inputs=["temperature", "molality"], compounds=["nacl"]
        )
