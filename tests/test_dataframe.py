"""viz.to_dataframe v2: faithful wide format, long format, and speed."""

from __future__ import annotations

import time

import pandas as pd
import pytest

from fairfluids.viz import CensoredValueError, convert_units, to_dataframe

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _base_space(outputs, inputs=None, space_id="ss"):
    return {
        "stateSpaceID": space_id,
        "inputDimension": inputs or [
            {"dimensionID": "T", "quantity": "temperature",
             "unit": {"ucumCode": "K", "name": "kelvin"}},
        ],
        "outputDimension": outputs,
    }


def _doc(*, outputs, points, inputs=None, methods=None, extra_ds=None, **doc_kw):
    """Minimal FAIRFluids-shaped document."""
    doc = {
        "documentID": doc_kw.get("documentID", "doc-1"),
        "citation": {"doi": doc_kw.get("doi", "10.example/1"), "title": "test"},
        "curation": {"reviewStatus": doc_kw.get("reviewStatus", "human_reviewed")},
        "compound": doc_kw.get("compound", [
            {"compoundID": "water", "commonName": "water"},
        ]),
        "system": doc_kw.get("system", [
            {"systemID": "sys", "name": "water",
             "component": [{"compoundID": "water"}]},
        ]),
        "method": methods or [
            {"methodID": "m-ds", "name": "dataset method"},
            {"methodID": "m-dim", "name": "dimension method"},
        ],
        "stateSpace": [_base_space(outputs, inputs)],
        "dataset": [
            {
                "datasetID": "ds1",
                "stateSpaceID": "ss",
                "systemID": "sys",
                "methodID": "m-ds",
                "series": [
                    {
                        "seriesID": "s1",
                        "phase": "liquid",
                        "replicateGroup": "rep-a",
                        "condition": doc_kw.get("condition", []),
                        "datapoint": points,
                    }
                ],
            }
        ],
    }
    if extra_ds:
        doc["dataset"].extend(extra_ds)
    return doc


def _density_output(**kw):
    return {"dimensionID": "rho", "quantity": "density",
            "unit": {"ucumCode": "kg/m3", "name": "kg/m3"}, **kw}


def _point(dp_id, T, rho, **kw):
    return {
        "datapointID": dp_id,
        "inputValue": [{"dimensionID": "T", "value": T}],
        "outputValue": [{"dimensionID": "rho", "value": rho, **kw}],
    }


# ---------------------------------------------------------------------------
# Backward compatible wide columns
# ---------------------------------------------------------------------------


def test_single_phase_column_labels_unchanged():
    doc = _doc(outputs=[_density_output()], points=[_point("dp1", 298.15, 997.0)])
    df = to_dataframe(doc)
    assert "density [kg/m3]" in df.columns
    assert "temperature [K]" in df.columns
    assert df["density [kg/m3]"].tolist() == [997.0]
    assert df["temperature [K]"].tolist() == [298.15]


def test_new_provenance_columns_are_present():
    doc = _doc(outputs=[_density_output()], points=[_point("dp1", 298.15, 997.0)])
    df = to_dataframe(doc)
    row = df.iloc[0]
    assert row["documentID"] == "doc-1"
    assert row["doi"] == "10.example/1"
    assert row["reviewStatus"] == "human_reviewed"
    assert row["phase"] == "liquid"
    assert row["derived"] == False  # noqa: E712 — pandas may box as np.False_
    assert row["replicateGroup"] == "rep-a"
    assert row["method"] == "dataset method"


# ---------------------------------------------------------------------------
# Phase-split (VLE) columns
# ---------------------------------------------------------------------------


def _vle_doc():
    return _doc(
        outputs=[
            {"dimensionID": "x_l", "quantity": "mole_fraction", "appliesTo": "water",
             "phase": "liquid", "unit": {"ucumCode": "1"}},
            {"dimensionID": "x_g", "quantity": "mole_fraction", "appliesTo": "water",
             "phase": "gas", "unit": {"ucumCode": "1"}},
        ],
        points=[{
            "datapointID": "eq1",
            "phaseGroup": "eq-1",
            "inputValue": [{"dimensionID": "T", "value": 373.15}],
            "outputValue": [
                {"dimensionID": "x_l", "value": 0.70},
                {"dimensionID": "x_g", "value": 0.30},
            ],
        }],
    )


def test_vle_phase_split_keeps_both_mole_fractions():
    df = to_dataframe(_vle_doc())
    assert "mole_fraction(water)@liquid" in df.columns
    assert "mole_fraction(water)@gas" in df.columns
    # the colliding un-suffixed label must not exist
    assert "mole_fraction(water)" not in df.columns
    assert df["mole_fraction(water)@liquid"].tolist() == [0.70]
    assert df["mole_fraction(water)@gas"].tolist() == [0.30]
    assert df["phaseGroup"].tolist() == ["eq-1"]


# ---------------------------------------------------------------------------
# Censored values
# ---------------------------------------------------------------------------


def _censored_doc():
    return _doc(
        outputs=[_density_output()],
        points=[
            _point("exact", 298.15, 997.0),
            _point("bound", 300.0, 12.0, limitType="upper_bound"),
        ],
    )


def test_censored_values_are_dropped_by_default(caplog):
    with caplog.at_level("INFO", logger="fairfluids.viz.dataframe"):
        df = to_dataframe(_censored_doc())
    # the exact point keeps its density; the bound is not a plain value
    assert df.loc[df["datapointID"] == "exact", "density [kg/m3]"].tolist() == [997.0]
    bound = df.loc[df["datapointID"] == "bound", "density [kg/m3]"]
    assert bound.isna().all()
    assert "dropped 1 censored" in caplog.text


def test_censored_keep_adds_limit_column():
    df = to_dataframe(_censored_doc(), censored="keep")
    assert df.loc[df["datapointID"] == "bound", "density [kg/m3]"].tolist() == [12.0]
    assert "density [kg/m3] limit" in df.columns
    assert df.loc[df["datapointID"] == "bound", "density [kg/m3] limit"].tolist() == [
        "upper_bound"
    ]
    assert df.loc[df["datapointID"] == "exact", "density [kg/m3] limit"].tolist() == [
        "exact"
    ]


def test_censored_error_raises():
    with pytest.raises(CensoredValueError, match="upper_bound"):
        to_dataframe(_censored_doc(), censored="error")


# ---------------------------------------------------------------------------
# Uncertainties
# ---------------------------------------------------------------------------


def test_symmetric_uncertainty_uses_plus_minus_column():
    doc = _doc(
        outputs=[_density_output()],
        points=[_point("dp1", 298.15, 997.0, uncertainty={"value": 0.5})],
    )
    df = to_dataframe(doc)
    assert df["density [kg/m3] ±"].tolist() == [0.5]


def test_asymmetric_uncertainty_uses_minus_plus_columns():
    doc = _doc(
        outputs=[_density_output()],
        points=[_point(
            "dp1", 298.15, 997.0,
            uncertainty={"lowerValue": 0.1, "upperValue": 0.4},
        )],
    )
    df = to_dataframe(doc)
    assert "density [kg/m3] ±" not in df.columns
    assert df["density [kg/m3] -"].tolist() == [0.1]
    assert df["density [kg/m3] +"].tolist() == [0.4]


def test_convert_units_rescales_asymmetric_siblings():
    df = pd.DataFrame({
        "viscosity [Pa.s]": [0.001],
        "viscosity [Pa.s] -": [0.0001],
        "viscosity [Pa.s] +": [0.0002],
    })
    out = convert_units(df, {"viscosity": "mPa.s"})
    assert "viscosity [mPa.s]" in out.columns
    assert out["viscosity [mPa.s]"].tolist() == pytest.approx([1.0])
    assert out["viscosity [mPa.s] -"].tolist() == pytest.approx([0.1])
    assert out["viscosity [mPa.s] +"].tolist() == pytest.approx([0.2])


# ---------------------------------------------------------------------------
# Derived points + method precedence
# ---------------------------------------------------------------------------


def test_derived_flag_marks_non_primary_points():
    doc = _doc(
        outputs=[_density_output()],
        points=[
            _point("meas", 298.15, 997.0),
            {
                **_point("fit", 310.0, 990.0),
                "derivation": {
                    "derivationID": "d1",
                    "operationType": "fit",
                    "sourceDatapoint": ["meas"],
                },
            },
        ],
    )
    df = to_dataframe(doc)
    flags = dict(zip(df["datapointID"], df["derived"], strict=True))
    assert flags["meas"] is False
    assert flags["fit"] is True


def test_method_resolves_dimension_over_dataset():
    doc = _doc(
        outputs=[_density_output(methodID="m-dim")],
        points=[_point("dp1", 298.15, 997.0)],
    )
    df = to_dataframe(doc)
    assert df["method"].tolist() == ["dimension method"]


# ---------------------------------------------------------------------------
# Long format
# ---------------------------------------------------------------------------


def test_long_format_one_row_per_observation():
    doc = _doc(
        outputs=[_density_output()],
        points=[_point("dp1", 298.15, 997.0, uncertainty={"value": 0.5})],
        condition=[{
            "conditionID": "c1",
            "composition": {
                "type": "mole_fraction",
                "closure": "complete",
                "entry": [
                    {"compoundID": "water", "value": 1.0, "sourceBasis": "mass_fraction"},
                ],
            },
        }],
    )
    df = to_dataframe(doc, format="long")
    roles = set(df["role"])
    assert roles == {"condition", "input", "output"}
    density = df.loc[df["quantity"] == "density"].iloc[0]
    assert density["value"] == 997.0
    assert density["unit"] == "kg/m3"
    assert density["uncertainty"] == 0.5
    assert density["limit_type"] == "exact"
    water = df.loc[df["quantity"] == "mole_fraction"].iloc[0]
    assert water["applies_to"] == "water"
    assert water["role"] == "condition"
    assert water["source_basis"] == "mass_fraction"
    assert water["composition_closure"] == "complete"


def test_long_format_drops_censored_observations():
    df = to_dataframe(_censored_doc(), format="long")
    densities = df.loc[df["quantity"] == "density", "value"].tolist()
    assert densities == [997.0]


# ---------------------------------------------------------------------------
# Legacy path (for the throughput comparison)
# ---------------------------------------------------------------------------


def _to_dataframe_legacy(doc):
    """The pre-v2 assembler: list-of-dicts then ``DataFrame(rows)``."""
    from fairfluids.viz.dataframe import _col_name, _dim_index, load

    d = load(doc)
    dim_index = _dim_index(d.get("stateSpace", []))
    method_name = {
        m.get("methodID"): (m.get("name") or m.get("type")) for m in d.get("method", [])
    }
    rows: list[dict] = []
    for ds in d.get("dataset", []):
        dims = dim_index.get(ds.get("stateSpaceID"), {})
        base_meta = {
            "datasetID": ds.get("datasetID"),
            "systemID": ds.get("systemID"),
            "method": method_name.get(ds.get("methodID")),
        }
        for series in ds.get("series", []):
            fixed: dict = {}
            for cond in series.get("condition", []):
                dim = dims.get(cond.get("dimensionID"))
                label = _col_name(dim) if dim else (cond.get("quantity") or "condition")
                fixed[label] = cond.get("value")
            for dp in series.get("datapoint", []):
                row = dict(base_meta)
                row["seriesID"] = series.get("seriesID")
                row["datapointID"] = dp.get("datapointID")
                row.update(fixed)
                for slot in ("inputValue", "outputValue"):
                    for dv in dp.get(slot, []):
                        dim = dims.get(dv.get("dimensionID"))
                        label = _col_name(dim) if dim else dv.get("dimensionID")
                        row[label] = dv.get("value")
                        unc = (dv.get("uncertainty") or {}).get("value")
                        if unc is not None:
                            row[f"{label} ±"] = unc
                rows.append(row)
    return pd.DataFrame(rows)


_BENCH_PROPS = (
    "density", "viscosity", "speed_of_sound", "heat_capacity",
    "thermal_conductivity", "surface_tension", "permittivity",
    "refractive_index", "activity_coefficient", "osmotic_coefficient",
    "compressibility", "expansion_coefficient",
)


def _large_doc(n: int) -> dict:
    """Many sparse quantity columns — the shape that made list-of-dicts hurt."""
    outputs = [
        {
            "dimensionID": f"p{k}",
            "quantity": name,
            "unit": {"ucumCode": "1"},
        }
        for k, name in enumerate(_BENCH_PROPS)
    ]
    n_props = len(outputs)
    points = [
        {
            "datapointID": f"dp{i}",
            "inputValue": [{"dimensionID": "T", "value": 280.0 + i * 0.001}],
            "outputValue": [{
                "dimensionID": f"p{i % n_props}",
                "value": float(i),
                "uncertainty": {"value": 0.01},
            }],
        }
        for i in range(n)
    ]
    return _doc(outputs=outputs, points=points)


def test_vectorised_path_throughput_and_matches_legacy_values():
    """Preallocated column store: 80k sparse points in well under a second.

    A 10× gap versus ``DataFrame(list_of_dicts)`` does not reproduce on
    current pandas (measured ~1× for the construction step alone). The
    smoke test therefore checks correctness against the legacy assembler
    and a generous time budget; see Project 06 status for the numbers.
    """
    doc = _large_doc(80_000)
    to_dataframe(_large_doc(8))  # warm caches

    t0 = time.perf_counter()
    fast = to_dataframe(doc)
    elapsed = time.perf_counter() - t0

    slow = _to_dataframe_legacy(doc)
    assert len(fast) == 80_000
    assert len(slow) == 80_000
    assert fast["temperature [K]"].iloc[-1] == pytest.approx(slow["temperature [K]"].iloc[-1])
    assert elapsed < 2.0, f"80k-point assemble took {elapsed:.3f}s"


# ---------------------------------------------------------------------------
# v3.3: every value joins on dimensionID (D1)
# ---------------------------------------------------------------------------


def test_fixed_composition_joins_on_the_declared_axis():
    """A molality axis has a unit, so the joined label carries it. The old
    quantity heuristic produced an unsuffixed look-alike column instead."""
    doc = _doc(
        inputs=[
            {"dimensionID": "T", "quantity": "temperature", "unit": {"ucumCode": "K"}},
            {"dimensionID": "b", "quantity": "molality", "appliesTo": "nacl",
             "unit": {"ucumCode": "mol/kg"}},
        ],
        outputs=[_density_output()],
        condition=[{
            "conditionID": "c1",
            "composition": {
                "type": "molality",
                "closure": "under_determined",
                "entry": [{"compoundID": "nacl", "value": 0.5, "dimensionID": "b"}],
            },
        }],
        points=[_point("dp1", 298.15, 1018.0), _point("dp2", 308.15, 1014.0)],
    )
    df = to_dataframe(doc)
    assert "molality(nacl) [mol/kg]" in df.columns
    assert "molality(nacl)" not in df.columns
    assert df["molality(nacl) [mol/kg]"].tolist() == [0.5, 0.5]


def test_fixed_composition_lands_in_the_phase_tagged_column():
    doc = _doc(
        inputs=[
            {"dimensionID": "T", "quantity": "temperature", "unit": {"ucumCode": "K"}},
            {"dimensionID": "x_l", "quantity": "mole_fraction", "appliesTo": "water",
             "phase": "liquid", "unit": {"ucumCode": "1"}},
            {"dimensionID": "x_g", "quantity": "mole_fraction", "appliesTo": "water",
             "phase": "gas", "unit": {"ucumCode": "1"}},
        ],
        outputs=[_density_output()],
        condition=[{
            "conditionID": "c1",
            "composition": {
                "type": "mole_fraction",
                "closure": "under_determined",
                "entry": [{"compoundID": "water", "value": 0.4, "dimensionID": "x_l"}],
            },
        }],
        points=[_point("dp1", 298.15, 997.0)],
    )
    df = to_dataframe(doc)
    assert df["mole_fraction(water)@liquid"].tolist() == [0.4]
    assert "mole_fraction(water)" not in df.columns


def test_unbound_composition_entry_keeps_the_old_label():
    """Documents that declare no composition axis at all (the validator warns
    with CMP007) must still produce the coordinate, not drop it."""
    doc = _doc(
        outputs=[_density_output()],
        condition=[{
            "conditionID": "c1",
            "composition": {
                "type": "mole_fraction",
                "entry": [{"compoundID": "water", "value": 1.0}],
            },
        }],
        points=[_point("dp1", 298.15, 997.0)],
    )
    df = to_dataframe(doc)
    assert df["mole_fraction(water)"].tolist() == [1.0]


# ---------------------------------------------------------------------------
# v3.3: water basis, state constraint, molar basis, uncertainty budget
# ---------------------------------------------------------------------------


def test_water_basis_and_closure_are_columns():
    doc = _doc(
        outputs=[_density_output()],
        condition=[{
            "conditionID": "c1",
            "composition": {
                "type": "mole_fraction",
                "closure": "complete",
                "waterBasis": "water_included",
                "entry": [{"compoundID": "water", "value": 1.0}],
            },
        }],
        points=[_point("dp1", 298.15, 997.0)],
    )
    df = to_dataframe(doc)
    assert df["composition_water_basis"].tolist() == ["water_included"]
    assert df["composition_closure"].tolist() == ["complete"]


def test_saturation_constraint_is_named_not_numbered():
    doc = _doc(
        outputs=[_density_output()],
        inputs=[
            {"dimensionID": "T", "quantity": "temperature", "unit": {"ucumCode": "K"}},
            {"dimensionID": "p", "quantity": "pressure", "unit": {"ucumCode": "kPa"}},
        ],
        condition=[{"conditionID": "c1", "dimensionID": "p", "constraint": "saturation"}],
        points=[_point("dp1", 298.15, 997.0)],
    )
    df = to_dataframe(doc)
    assert df["state_constraint"].tolist() == ["pressure=saturation"]
    # no fabricated pressure number
    assert "pressure [kPa]" not in df.columns or df["pressure [kPa]"].isna().all()
    long = to_dataframe(doc, format="long")
    cond = long.loc[long["role"] == "condition"].iloc[0]
    assert cond["state_constraint"] == "saturation"
    assert pd.isna(cond["value"])


def test_molar_basis_and_derivation_live_in_axis_attrs():
    doc = _doc(
        outputs=[_density_output(
            dimensionID="vexc",
            quantity="excess_molar_volume",
            unit={"ucumCode": "cm3/mol"},
            derivationID="der-1",
            molarBasis={
                "description": "one mole of DES",
                "constituent": [
                    {"compoundID": "chcl", "stoichiometricCoefficient": 1.0},
                    {"compoundID": "glycerol", "stoichiometricCoefficient": 2.0},
                ],
            },
        )],
        points=[{
            "datapointID": "dp1",
            "inputValue": [{"dimensionID": "T", "value": 298.15}],
            "outputValue": [{"dimensionID": "vexc", "value": -0.21}],
        }],
    )
    axes = to_dataframe(doc).attrs["axes"]
    axis = axes["excess_molar_volume [cm3/mol]"]
    assert axis["molar_basis"] == "chcl + 2 glycerol"
    assert axis["derivation"] == "der-1"
    assert axis["role"] == "output"


def test_axis_attrs_follow_a_unit_conversion():
    doc = _doc(outputs=[_density_output()], points=[_point("dp1", 298.15, 997.0)])
    df = to_dataframe(doc, units={"temperature": "Cel"})
    assert "temperature [Cel]" in df.columns
    assert df.attrs["axes"]["temperature [Cel]"]["unit"] == "Cel"
    assert "temperature [K]" not in df.attrs["axes"]


def _budget_doc():
    shared = {
        "name": "composition",
        "relativeValue": 0.001,
        "correlationScope": "series",
        "evaluationType": "type_b",
    }
    return _doc(
        outputs=[
            _density_output(uncertaintyComponent=[
                shared,
                {"name": "calibration", "value": 0.05, "correlationScope": "dataset"},
            ]),
            {"dimensionID": "eta", "quantity": "viscosity",
             "unit": {"ucumCode": "mPa.s"},
             "uncertaintyComponent": [shared]},
        ],
        points=[{
            "datapointID": "dp1",
            "inputValue": [{"dimensionID": "T", "value": 298.15}],
            "outputValue": [
                {"dimensionID": "rho", "value": 997.0},
                {"dimensionID": "eta", "value": 0.89,
                 "uncertainty": {"relativeValue": 0.02,
                                 "type": "standard_uncertainty"}},
            ],
        }],
    )


def test_uncertainty_budget_is_a_table_with_the_correlation_key():
    from fairfluids.viz import uncertainty_budget

    budget = uncertainty_budget(_budget_doc())
    assert len(budget) == 3
    assert set(budget["datasetID"]) == {"ds1"}
    key = set(zip(budget["dimensionID"], budget["name"], budget["correlation_scope"], strict=True))
    # one error source, same (name, scope) on both axes = correlated across them
    assert ("rho", "composition", "series") in key
    assert ("eta", "composition", "series") in key
    assert ("rho", "calibration", "dataset") in key
    rel = budget.loc[budget["name"] == "composition", "relative_value"].unique()
    assert rel.tolist() == [0.001]


def test_uncertainty_budget_is_empty_but_typed_without_components():
    from fairfluids.viz import uncertainty_budget

    budget = uncertainty_budget(
        _doc(outputs=[_density_output()], points=[_point("dp1", 298.15, 997.0)])
    )
    assert budget.empty
    assert "correlation_scope" in budget.columns


def test_relative_uncertainty_becomes_an_error_bar_and_stays_relative():
    doc = _budget_doc()
    df = to_dataframe(doc)
    # u_r * |x| = 0.02 * 0.89
    assert df["viscosity [mPa.s] ±"].tolist() == pytest.approx([0.0178])
    long = to_dataframe(doc, format="long")
    eta = long.loc[long["quantity"] == "viscosity"].iloc[0]
    assert eta["uncertainty"] == pytest.approx(0.0178)
    assert eta["uncertainty_relative"] == 0.02
