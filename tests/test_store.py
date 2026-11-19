"""DocumentStore: offline query API mirroring fairfluids_neo4j.query."""

from __future__ import annotations

from pathlib import Path

import pytest

from fairfluids.ingest.thermoml import from_thermoml
from fairfluids.store import DocumentStore
from fixtures_thermoml import Dataset, Term, write_thermoml

REPO = Path(__file__).resolve().parents[1]
EXAMPLES = REPO / "examples"

WATER = (1, "water", "H2O")
UREA = (2, "urea", "CH4N2O")


def _doc(doc_id, *, compounds, system, T, density, extra_output=None):
    outputs = [
        {"dimensionID": "rho", "quantity": "density",
         "unit": {"ucumCode": "kg/m3"}},
    ]
    if extra_output:
        outputs.append(extra_output)
    return {
        "documentID": doc_id,
        "citation": {"doi": doc_id, "title": doc_id, "publicationYear": "2020"},
        "curation": {"reviewStatus": "human_reviewed"},
        "compound": [
            {"compoundID": c, "commonName": c} for c in compounds
        ],
        "system": [{
            "systemID": system,
            "name": system,
            "component": [{"compoundID": c} for c in compounds],
        }],
        "stateSpace": [{
            "stateSpaceID": "ss",
            "inputDimension": [
                {"dimensionID": "T", "quantity": "temperature",
                 "unit": {"ucumCode": "K"}},
            ],
            "outputDimension": outputs,
        }],
        "dataset": [{
            "datasetID": "ds",
            "stateSpaceID": "ss",
            "systemID": system,
            "series": [{
                "seriesID": "s",
                "datapoint": [
                    {
                        "datapointID": "dp1",
                        "inputValue": [{"dimensionID": "T", "value": T}],
                        "outputValue": [{"dimensionID": "rho", "value": density}],
                    }
                ],
            }],
        }],
    }


WATER_DOC = _doc(
    "10.example/water",
    compounds=["water"],
    system="pure-water",
    T=298.15,
    density=997.0,
)
MIX_DOC = _doc(
    "10.example/mix",
    compounds=["water", "urea"],
    system="urea-water",
    T=310.0,
    density=1010.0,
    extra_output={"dimensionID": "eta", "quantity": "viscosity",
                  "unit": {"ucumCode": "Pa.s"}},
)
HOT_DOC = _doc(
    "10.example/hot",
    compounds=["ethanol"],
    system="pure-ethanol",
    T=350.0,
    density=750.0,
)


def test_filter_by_compound_is_chainable():
    store = DocumentStore([WATER_DOC, MIX_DOC, HOT_DOC])
    water = store.filter(compounds=["water"])
    assert len(water) == 2
    ids = {d["documentID"] for d in water}
    assert ids == {"10.example/water", "10.example/mix"}
    both = store.filter(compounds=["water", "urea"], require_all=True)
    assert len(both) == 1
    assert both._docs[0]["documentID"] == "10.example/mix"


def test_filter_by_property_and_temperature():
    store = DocumentStore([WATER_DOC, MIX_DOC, HOT_DOC])
    visc = store.filter(property="viscosity")
    assert len(visc) == 1
    assert visc._docs[0]["documentID"] == "10.example/mix"

    mid = store.filter(T_range=(290.0, 320.0))
    ids = {d["documentID"] for d in mid}
    assert ids == {"10.example/water", "10.example/mix"}


def test_dataframe_concatenates_and_canonicalises_units():
    kpa = {
        **WATER_DOC,
        "documentID": "kpa-doc",
        "stateSpace": [{
            "stateSpaceID": "ss",
            "inputDimension": [
                {"dimensionID": "P", "quantity": "pressure",
                 "unit": {"ucumCode": "kPa"}},
            ],
            "outputDimension": [
                {"dimensionID": "rho", "quantity": "density",
                 "unit": {"ucumCode": "kg/m3"}},
            ],
        }],
        "dataset": [{
            "datasetID": "ds",
            "stateSpaceID": "ss",
            "systemID": "pure-water",
            "series": [{
                "seriesID": "s",
                "condition": [
                    {"conditionID": "cP", "dimensionID": "P", "value": 101.325},
                ],
                "datapoint": [{
                    "datapointID": "dp1",
                    "outputValue": [{"dimensionID": "rho", "value": 997.0}],
                }],
            }],
        }],
    }
    store = DocumentStore([WATER_DOC, kpa])
    df = store.dataframe()
    assert set(df["documentID"]) == {"10.example/water", "kpa-doc"}
    # pressure from the kPa doc is canonicalised to Pa
    assert "pressure [Pa]" in df.columns
    assert df.loc[df["documentID"] == "kpa-doc", "pressure [Pa]"].iloc[0] == pytest.approx(
        101325.0
    )


def test_find_systems_and_sources_mirror_graph_names():
    store = DocumentStore([WATER_DOC, MIX_DOC, HOT_DOC])
    systems = store.find_systems(["water"])
    assert set(systems["systemKey"]) == {"pure-water", "urea-water"}
    sources = store.sources(system="urea-water")
    assert sources["doi"].tolist() == ["10.example/mix"]
    overview = store.properties()
    assert "density" in set(overview["quantity"])
    assert "viscosity" in set(overview["quantity"])


def test_property_table_density_vs_temperature():
    store = DocumentStore([WATER_DOC, MIX_DOC, HOT_DOC])
    table = store.filter(compounds=["water"]).property_table(
        "density", against="temperature"
    )
    assert "density [kg/m3]" in table.columns
    assert "temperature [K]" in table.columns
    assert set(table["documentID"]) == {"10.example/water", "10.example/mix"}
    assert table["density [kg/m3]"].tolist() == pytest.approx([997.0, 1010.0])


def test_property_table_merges_one_quantity_reported_in_two_units():
    """Two documents give density in kg/m3 and g/cm3. Canonicalising the
    concatenated frame used to rename the g/cm3 column onto the existing
    kg/m3 label, leave two columns with one name, and return an empty table."""
    gcm3 = _doc("10.example/gcm3", compounds=["water"], system="pure-water",
                T=320.0, density=0.989)
    gcm3["stateSpace"][0]["outputDimension"][0]["unit"] = {"ucumCode": "g/cm3"}

    table = DocumentStore([WATER_DOC, gcm3]).property_table("density", against="temperature")

    assert list(table.columns).count("density [kg/m3]") == 1
    by_doc = dict(zip(table["documentID"], table["density [kg/m3]"], strict=True))
    assert by_doc == pytest.approx({"10.example/water": 997.0, "10.example/gcm3": 989.0})


def test_acceptance_examples_plus_thermoml(tmp_path):
    """≤5 lines: all density vs T for systems containing water."""
    example = EXAMPLES / "synthetic_water_urea_density.json"
    if not example.exists():
        pytest.skip("examples/ not present")
    path = write_thermoml(
        tmp_path / "density.xml",
        [WATER, UREA],
        [
            Dataset(
                components=[1, 2],
                property_name="Mass density, kg/m3",
                property_group="VolumetricProp",
                constraints=[("Pressure, kPa", None, 101.0)],
                variables=[Term("Temperature, k")],
                rows=[([298.15], 1012.0), ([308.15], 1008.0)],
            )
        ],
    )
    ingested = from_thermoml(path)

    # the shipped (synthetic) example only: real corpus files may sit in
    # examples/ locally (gitignored) and must not change what this asserts
    store = DocumentStore.from_paths([example])
    store = store.extend([ingested])
    table = store.filter(compounds=["water"]).property_table(
        "density", against="temperature"
    )

    assert not table.empty
    assert "density" in table.columns[1] or any("density" in c for c in table.columns)
    assert any("temperature" in c for c in table.columns)
    assert any("density" in c for c in table.columns)
    assert len(table) >= 2
