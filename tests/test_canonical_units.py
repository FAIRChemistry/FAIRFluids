"""viz.units.canonicalize_units: one unit per quantity, for documents and frames."""

import copy
import json

import pandas as pd
import pytest

from fairfluids.viz import units as U
from fairfluids.viz.units import (
    CANONICAL_UNITS,
    canonical_unit,
    canonicalize_document,
    canonicalize_units,
    reset_canonical_units,
    set_canonical_units,
)


@pytest.fixture(autouse=True)
def _restore_canonical_table():
    """Never let a table override leak between tests."""
    yield
    reset_canonical_units()


def _doc(pressure_unit="kPa", pressure_value=101.0):
    """A minimal FAIRFluids-shaped doc: one pressure condition + one viscosity point."""
    return {
        "stateSpace": [
            {
                "stateSpaceID": "ss1",
                "inputDimension": [
                    {"dimensionID": "T", "quantity": "temperature",
                     "unit": {"ucumCode": "K", "name": "kelvin"}},
                ],
                "outputDimension": [
                    {"dimensionID": "eta", "quantity": "viscosity",
                     "unit": {"ucumCode": "mPa.s", "name": "millipascal second"}},
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "ds1",
                "stateSpaceID": "ss1",
                "series": [
                    {
                        "seriesID": "s1",
                        "condition": [
                            {"dimensionID": "P", "quantity": "pressure",
                             "value": pressure_value,
                             "unit": {"ucumCode": pressure_unit, "name": pressure_unit}},
                        ],
                        "datapoint": [
                            {
                                "datapointID": "dp1",
                                "inputValue": [{"dimensionID": "T", "value": 298.15}],
                                "outputValue": [
                                    {"dimensionID": "eta", "value": 1.5,
                                     "uncertainty": {"value": 0.1}},
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_canonical_unit_lookup_and_override():
    assert canonical_unit("pressure") == "Pa"
    assert canonical_unit("viscosity") == "Pa.s"
    assert canonical_unit("nonexistent_quantity") is None
    # table override
    assert canonical_unit("viscosity", table={"viscosity": "mPa.s"}) == "mPa.s"


def test_document_values_and_units_are_converted():
    doc = _doc(pressure_unit="kPa", pressure_value=101.0)
    out = canonicalize_document(doc)

    cond = out["dataset"][0]["series"][0]["condition"][0]
    assert cond["unit"]["ucumCode"] == "Pa"
    assert cond["value"] == pytest.approx(101_000.0)

    dv = out["dataset"][0]["series"][0]["datapoint"][0]["outputValue"][0]
    # 1.5 mPa.s -> 0.0015 Pa.s, uncertainty rescaled by the same factor
    assert dv["value"] == pytest.approx(0.0015)
    assert dv["uncertainty"]["value"] == pytest.approx(0.0001)

    dim = out["stateSpace"][0]["outputDimension"][0]
    assert dim["unit"]["ucumCode"] == "Pa.s"


def test_document_input_is_not_mutated():
    doc = _doc()
    snapshot = copy.deepcopy(doc)
    canonicalize_document(doc)
    assert doc == snapshot


def test_document_is_idempotent():
    doc = _doc(pressure_unit="kPa")
    once = canonicalize_document(doc)
    twice = canonicalize_document(once)
    assert once == twice


def test_table_override_keeps_source_unit():
    doc = _doc()
    out = canonicalize_document(doc, table={"viscosity": "mPa.s"})
    dv = out["dataset"][0]["series"][0]["datapoint"][0]["outputValue"][0]
    assert dv["value"] == pytest.approx(1.5)  # unchanged, still mPa.s
    # pressure not in the override table -> left untouched
    cond = out["dataset"][0]["series"][0]["condition"][0]
    assert cond["unit"]["ucumCode"] == "kPa"


def test_dispatch_on_dataframe_columns():
    df = pd.DataFrame(
        {
            "pressure [kPa]": [101.0, 202.0],
            "viscosity [mPa.s]": [1.5, 2.5],
            "viscosity [mPa.s] ±": [0.1, 0.2],
            "source_doi": ["a", "b"],  # non-unit column, untouched
        }
    )
    out = canonicalize_units(df)
    assert "pressure [Pa]" in out.columns
    assert "viscosity [Pa.s]" in out.columns
    assert out["pressure [Pa]"].tolist() == pytest.approx([101_000.0, 202_000.0])
    assert out["viscosity [Pa.s]"].tolist() == pytest.approx([0.0015, 0.0025])
    assert out["viscosity [Pa.s] ±"].tolist() == pytest.approx([0.0001, 0.0002])
    assert "source_doi" in out.columns

    # idempotent second pass
    assert list(canonicalize_units(out).columns) == list(out.columns)


def test_set_canonical_units_global_override_and_reset():
    doc = _doc(pressure_unit="kPa", pressure_value=101.0)

    set_canonical_units(pressure="kPa")  # keep source unit globally
    assert canonical_unit("pressure") == "kPa"
    out = canonicalize_document(doc)  # no table= -> uses the mutated global
    assert out["dataset"][0]["series"][0]["condition"][0]["value"] == pytest.approx(101.0)

    reset_canonical_units()
    assert canonical_unit("pressure") == "Pa"


def test_set_canonical_units_accepts_dict_and_kwargs():
    set_canonical_units({"viscosity": "mPa.s"}, pressure="kPa")
    assert CANONICAL_UNITS["viscosity"] == "mPa.s"
    assert CANONICAL_UNITS["pressure"] == "kPa"


def test_set_canonical_units_rejects_unknown_code():
    with pytest.raises(KeyError):
        set_canonical_units(pressure="NOT_A_UNIT")
    # the bad write must not have landed
    assert CANONICAL_UNITS["pressure"] == "Pa"


def test_two_documents_with_different_units_agree_after_canonicalisation():
    doc_kpa = _doc(pressure_unit="kPa", pressure_value=101.0)
    doc_pa = _doc(pressure_unit="Pa", pressure_value=101_000.0)
    a = canonicalize_units(doc_kpa)
    b = canonicalize_units(doc_pa)
    pa = a["dataset"][0]["series"][0]["condition"][0]["value"]
    pb = b["dataset"][0]["series"][0]["condition"][0]["value"]
    assert pa == pytest.approx(pb)
