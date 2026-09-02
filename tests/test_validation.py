"""Unit tests for the semantic validator (``validation/``).

One positive and one targeted-negative fixture per rule code, plus a corpus
regression guard that the two shipped example documents stay ERROR-free.
"""

from __future__ import annotations

import os

import pytest

from fairfluids.validation import Config, Severity, validate
from fairfluids.validation.model import json_pointer


def codes(report):
    return {i.code for i in report}


def by_code(report, code):
    return [i for i in report if i.code == code]


# ---------------------------------------------------------------------------
# Minimal well-formed document (dict form, as the validator sees it)
# ---------------------------------------------------------------------------


_UCUM = {
    "temperature": "K",
    "pressure": "kPa",
    "density": "kg/m3",
    "viscosity": "mPa.s",
    "molar_concentration": "mol/L",
    "molality": "mol/kg",
    "excess_molar_volume": "cm3/mol",
}


def dim(dimension_id: str, quantity: str, **kw) -> dict:
    """A Dimension with a plausible unit.

    ``unit`` is required by the schema (STR001) but incidental to most rule
    tests, so it is supplied here rather than repeated at every call site.
    """
    return {
        "dimensionID": dimension_id,
        "quantity": quantity,
        "unit": {"ucumCode": _UCUM.get(quantity, "1")},
        **kw,
    }


def base_doc() -> dict:
    return {
        "documentID": "doc1",
        "compound": [{"compoundID": "water"}, {"compoundID": "urea"}],
        "system": [
            {"systemID": "s1", "component": [{"compoundID": "water"}, {"compoundID": "urea"}]}
        ],
        "stateSpace": [
            {
                "stateSpaceID": "ss1",
                "inputDimension": [dim("T", "temperature")],
                "outputDimension": [dim("rho", "density")],
            }
        ],
        "method": [{"methodID": "m1"}],
        "dataset": [
            {
                "datasetID": "d1",
                "systemID": "s1",
                "stateSpaceID": "ss1",
                "methodID": "m1",
                "series": [{"seriesID": "se1", "condition": [], "datapoint": []}],
            }
        ],
    }


def with_composition(doc: dict, entries, *, ctype="mole_fraction", closure=None) -> dict:
    comp = {"compositionID": "comp1", "type": ctype, "entry": entries}
    if closure is not None:
        comp["closure"] = closure
    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "composition": comp}
    ]
    return doc


# ---------------------------------------------------------------------------
# json_pointer
# ---------------------------------------------------------------------------


def test_json_pointer_rfc6901():
    assert json_pointer("dataset", 0, "series", 2) == "/dataset/0/series/2"
    assert json_pointer("a/b", "c~d") == "/a~1b/c~0d"
    assert json_pointer() == ""


# ---------------------------------------------------------------------------
# Positive: a clean document has no findings
# ---------------------------------------------------------------------------


def test_clean_document_ok():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
    )
    report = validate(doc)
    assert report.ok()
    assert len(report) == 0


# ---------------------------------------------------------------------------
# REF00x
# ---------------------------------------------------------------------------


def test_ref001_duplicate_ids():
    doc = base_doc()
    doc["compound"].append({"compoundID": "water"})  # duplicate compoundID
    report = validate(doc)
    assert "REF001" in codes(report)
    assert by_code(report, "REF001")[0].severity is Severity.ERROR


def test_ref002_unresolved_dataset_ref():
    doc = base_doc()
    doc["dataset"][0]["systemID"] = "ghost"
    report = validate(doc)
    assert "REF002" in codes(report)


def test_ref003_bad_dimension_ref():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "outputValue": [{"dimensionID": "nope", "value": 1.0}]}
    ]
    report = validate(doc)
    assert "REF003" in codes(report)


def test_ref004_unknown_compound_in_composition():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "ethanol", "value": 0.4}],
    )
    report = validate(doc)
    assert "REF004" in codes(report)  # ethanol is not a Compound


# ---------------------------------------------------------------------------
# CMP001 — closure-aware, object form
# ---------------------------------------------------------------------------


def test_cmp001_sum_over_one_is_error():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.7}, {"compoundID": "urea", "value": 0.5}],
    )
    report = validate(doc)
    errs = by_code(report, "CMP001")
    assert errs and errs[0].severity is Severity.ERROR


def test_cmp001_incomplete_without_marker_is_error():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.2}],
    )
    report = validate(doc)
    errs = by_code(report, "CMP001")
    assert errs and errs[0].severity is Severity.ERROR


def test_cmp001_incomplete_with_marker_is_info():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.2}],
        closure="under_determined",
    )
    report = validate(doc)
    cmp = by_code(report, "CMP001")
    assert cmp and cmp[0].severity is Severity.INFO
    assert report.ok()  # INFO does not block


def test_cmp001_marker_but_complete_is_warning():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
        closure="needs_density",
    )
    report = validate(doc)
    cmp = by_code(report, "CMP001")
    assert cmp and cmp[0].severity is Severity.WARNING


def test_cmp001_severity_override():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.2}],
    )
    report = validate(doc, config=Config(severity_overrides={"CMP001": Severity.WARNING}))
    cmp = by_code(report, "CMP001")
    assert cmp and cmp[0].severity is Severity.WARNING


# ---------------------------------------------------------------------------
# CMP001 — scalar form, computed per DataPoint
# ---------------------------------------------------------------------------


def scalar_fraction_doc(x_urea_values) -> dict:
    doc = base_doc()
    doc["stateSpace"][0]["inputDimension"].append(
        dim("x_urea", "mole_fraction", appliesTo="urea")
    )
    doc["stateSpace"][0]["inputDimension"].append(
        dim("x_water", "mole_fraction", appliesTo="water")
    )
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {
            "datapointID": f"p{i}",
            "inputValue": [
                {"dimensionID": "x_urea", "value": xu},
                {"dimensionID": "x_water", "value": 1.0 - xu},
            ],
        }
        for i, xu in enumerate(x_urea_values)
    ]
    return doc


def test_cmp001_scalar_closed_ok():
    report = validate(scalar_fraction_doc([0.1, 0.3, 0.5]))
    assert not by_code(report, "CMP001")
    assert report.ok()


def test_cmp001_scalar_underclosed_is_warning():
    doc = base_doc()
    doc["stateSpace"][0]["inputDimension"].append(
        dim("x_urea", "mole_fraction", appliesTo="urea")
    )
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p0", "inputValue": [{"dimensionID": "x_urea", "value": 0.3}]}
    ]
    report = validate(doc)
    cmp = by_code(report, "CMP001")
    assert cmp and cmp[0].severity is Severity.WARNING


def test_cmp001_scalar_over_one_is_error():
    doc = base_doc()
    doc["stateSpace"][0]["inputDimension"].append(
        dim("x_urea", "mole_fraction", appliesTo="urea")
    )
    doc["stateSpace"][0]["inputDimension"].append(
        dim("x_water", "mole_fraction", appliesTo="water")
    )
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {
            "datapointID": "p0",
            "inputValue": [
                {"dimensionID": "x_urea", "value": 0.8},
                {"dimensionID": "x_water", "value": 0.8},
            ],
        }
    ]
    report = validate(doc)
    cmp = by_code(report, "CMP001")
    assert cmp and cmp[0].severity is Severity.ERROR


def test_cmp001_molar_concentration_not_flagged():
    """Non-fraction component quantities must never trigger the simplex rule."""
    doc = base_doc()
    doc["stateSpace"][0]["inputDimension"].append(
        dim("c_urea", "molar_concentration", appliesTo="urea")
    )
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p0", "inputValue": [{"dimensionID": "c_urea", "value": 2.5}]}
    ]
    report = validate(doc)
    assert not by_code(report, "CMP001")


# ---------------------------------------------------------------------------
# CMP002 / CMP003 / CMP004
# ---------------------------------------------------------------------------


def test_cmp002_nonpositive_entry():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 1.0}, {"compoundID": "urea", "value": 0.0}],
    )
    report = validate(doc)
    assert "CMP002" in codes(report)


def test_cmp003_bad_type():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
        ctype="molality",
    )
    report = validate(doc)
    assert "CMP003" in codes(report)


def test_cmp004_compound_outside_system():
    doc = base_doc()
    doc["compound"].append({"compoundID": "ethanol"})  # exists globally...
    with_composition(
        doc,
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "ethanol", "value": 0.4}],
    )
    report = validate(doc)  # ...but not a component of system s1
    assert "CMP004" in codes(report)
    assert "REF004" not in codes(report)  # it does resolve globally


# ---------------------------------------------------------------------------
# CMP005 — one system, one mixture
# ---------------------------------------------------------------------------


def _two_series(doc: dict, first: list[str], second: list[str]) -> dict:
    """Two series of one system, each an equimolar mixture of the named compounds."""
    series = []
    for i, members in enumerate((first, second), start=1):
        value = round(1 / len(members), 6)
        series.append(
            {
                "seriesID": f"s{i}",
                "condition": [
                    {
                        "conditionID": "c1",
                        "composition": {
                            "type": "mole_fraction",
                            "entry": [{"compoundID": c, "value": value} for c in members],
                        },
                    }
                ],
                "datapoint": [
                    {
                        "datapointID": f"p{i}",
                        "outputValue": [{"dimensionID": "rho", "value": 1.0}],
                    }
                ],
            }
        )
    doc["dataset"][0]["series"] = series
    return doc


def test_cmp005_several_mixtures_under_one_system():
    # What a table of three eutectic solvents produces if they share a system:
    # one membership over all their compounds, naming a mixture nobody prepared.
    doc = base_doc()
    doc["compound"].append({"compoundID": "glycerol"})
    doc["system"][0]["component"].append({"compoundID": "glycerol"})
    _two_series(doc, ["water", "urea"], ["water", "glycerol"])

    report = validate(doc)
    assert "CMP005" in codes(report)
    issue = by_code(report, "CMP005")[0]
    assert issue.severity is Severity.WARNING
    assert "neither contained in the other" in issue.message


def test_cmp005_allows_a_component_absent_from_some_samples():
    # Absence encodes zero: a ternary study whose samples are sometimes binary
    # has nested memberships, which is one mixture and not several.
    doc = base_doc()
    doc["compound"].append({"compoundID": "glycerol"})
    doc["system"][0]["component"].append({"compoundID": "glycerol"})
    _two_series(doc, ["water", "urea"], ["water", "urea", "glycerol"])

    assert "CMP005" not in codes(validate(doc))


def test_cmp005_is_silent_without_composition():
    assert "CMP005" not in codes(validate(base_doc()))


# ---------------------------------------------------------------------------
# REF005 — provenance sources
# ---------------------------------------------------------------------------


def test_ref005_unresolved_derivation_source():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {
            "datapointID": "p1",
            "outputValue": [{"dimensionID": "rho", "value": 1.0}],
            "derivation": {"derivationID": "d", "sourceSeries": "ghost_series"},
        }
    ]
    report = validate(doc)
    assert "REF005" in codes(report)


# sourceSeries/sourceDatapoint/sourceFittedModel are Identifier[] in the schema.
# The list form is what the analysis writeback actually emits.


def test_ref005_list_sources_resolve():
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [
        {"modelID": "m_vft", "sourceSeries": ["se1"]}
    ]
    report = validate(doc)
    assert "REF005" not in codes(report)


def test_ref005_list_sources_report_only_the_bad_entry():
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [
        {"modelID": "m_vft", "sourceSeries": ["se1", "ghost_series"]}
    ]
    report = validate(doc)
    found = by_code(report, "REF005")
    assert len(found) == 1
    assert "ghost_series" in found[0].message
    # the pointer identifies which list element failed
    assert found[0].path.endswith("/sourceSeries/1")


def test_ref005_fitted_model_reference_resolves():
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [{"modelID": "m_vft"}]
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {
            "datapointID": "p1",
            "outputValue": [{"dimensionID": "rho", "value": 1.0}],
            "derivation": {"derivationID": "d", "sourceFittedModel": ["m_vft"]},
        }
    ]
    assert "REF005" not in codes(validate(doc))


# ---------------------------------------------------------------------------
# SS00x — state space (L2)
# ---------------------------------------------------------------------------


def test_ss001_fix_and_vary_same_dimension():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "dimensionID": "T"}
    ]
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "inputValue": [{"dimensionID": "T", "value": 300.0}]}
    ]
    report = validate(doc)
    assert "SS001" in codes(report)


def test_ss002_required_appliesto_missing():
    doc = base_doc()
    doc["stateSpace"][0]["inputDimension"].append(
        dim("x_urea", "mole_fraction")  # no appliesTo
    )
    report = validate(doc)
    assert "SS002" in codes(report)


def test_ss002_forbidden_appliesto_present():
    doc = base_doc()
    doc["stateSpace"][0]["inputDimension"][0]["appliesTo"] = "water"  # on temperature
    report = validate(doc)
    assert "SS002" in codes(report)


def test_ss003_axis_index_gap():
    doc = base_doc()
    doc["stateSpace"][0]["inputDimension"][0]["axisIndex"] = 0
    doc["stateSpace"][0]["inputDimension"].append(
        dim("P", "pressure", axisIndex=2)  # gap
    )
    report = validate(doc)
    assert "SS003" in codes(report)


def test_ss004_missing_reference_state():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"].append(
        dim("vE", "excess_molar_volume")  # no referenceState
    )
    report = validate(doc)
    assert "SS004" in codes(report)


def test_ss005_output_value_references_input_dim():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "outputValue": [{"dimensionID": "T", "value": 1.0}]}
    ]
    report = validate(doc)
    assert "SS005" in codes(report)


# ---------------------------------------------------------------------------
# PHS00x — phases (L5)
# ---------------------------------------------------------------------------


def test_phs001_phasegroup_coord_divergence():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "phaseGroup": "g1",
         "inputValue": [{"dimensionID": "T", "value": 300.0}]},
        {"datapointID": "p2", "phaseGroup": "g1",
         "inputValue": [{"dimensionID": "T", "value": 310.0}]},  # differs
    ]
    report = validate(doc)
    assert "PHS001" in codes(report)


def test_phs001_phasegroup_shared_coords_ok():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "phaseGroup": "g1", "observedPhase": "liquid",
         "inputValue": [{"dimensionID": "T", "value": 300.0}]},
        {"datapointID": "p2", "phaseGroup": "g1", "observedPhase": "gas",
         "inputValue": [{"dimensionID": "T", "value": 300.0}]},
    ]
    report = validate(doc)
    assert "PHS001" not in codes(report)


def test_phs002_observed_phase_of_without_phase():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "observedPhaseOf": "water",
         "outputValue": [{"dimensionID": "rho", "value": 1.0}]}
    ]
    report = validate(doc)
    assert "PHS002" in codes(report)


# ---------------------------------------------------------------------------
# UNI00x / UNC00x — units & uncertainty (L4)
# ---------------------------------------------------------------------------


def test_uni001_parentheses_in_ucum():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"][0]["unit"] = {"ucumCode": "J/(mol.K)"}
    report = validate(doc)
    assert "UNI001" in codes(report)


def test_uni002_unmapped_ucum_is_warning():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"][0]["unit"] = {"ucumCode": "zorp"}
    report = validate(doc)
    uni = by_code(report, "UNI002")
    assert uni and uni[0].severity is Severity.WARNING


def test_unc001_expanded_without_coverage_factor():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "outputValue": [
            {"dimensionID": "rho", "value": 1.0,
             "uncertainty": {"value": 0.1, "type": "expanded_uncertainty"}}
        ]}
    ]
    report = validate(doc)
    assert "UNC001" in codes(report)


def test_unc002_negative_value_and_asymmetric():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "outputValue": [
            {"dimensionID": "rho", "value": 1.0, "uncertainty": {"value": -0.1}}
        ]},
        {"datapointID": "p2", "outputValue": [
            {"dimensionID": "rho", "value": 1.0, "uncertainty": {"lowerValue": 0.1}}
        ]},
    ]
    report = validate(doc)
    assert len(by_code(report, "UNC002")) == 2


# ---------------------------------------------------------------------------
# PRV00x / FIT00x — provenance & analysis (L6)
# ---------------------------------------------------------------------------


def test_prv001_derivation_missing_source():
    # operationType present (STR001's job); the defect is the absent source.
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "outputValue": [{"dimensionID": "rho", "value": 1.0}],
         "derivation": {"derivationID": "d1", "operationType": "averaging"}}
    ]
    report = validate(doc)
    assert "PRV001" in codes(report)


def test_str001_owns_missing_operation_type():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "outputValue": [{"dimensionID": "rho", "value": 1.0}],
         "derivation": {"derivationID": "d1", "sourceSeries": ["se1"]}}  # no operationType
    ]
    found = by_code(validate(doc), "STR001")
    assert found and found[0].path.endswith("/derivation/operationType")


# covariance is stored FLAT, row-major over the leading k parameters — a nested
# matrix is not expressible (md-models collapses float[][] to float[]).


def test_fit001_non_square_covariance():
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [
        {"modelID": "m", "parameter": [{"name": "a", "value": 1.0}, {"name": "b", "value": 2.0}],
         "covariance": [1.0, 0.0, 0.0]}  # length 3 is not k² for any k <= 2
    ]
    report = validate(doc)
    assert "FIT001" in codes(report)


def test_fit001_flat_covariance_ok():
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [
        {"modelID": "m", "parameter": [{"name": "a", "value": 1.0}, {"name": "b", "value": 2.0}],
         "covariance": [1.0, 0.1, 0.1, 1.0]}  # 2x2 flattened row-major
    ]
    report = validate(doc)
    assert not by_code(report, "FIT001")


def test_fit001_covariance_may_cover_a_subset_of_parameters():
    # A fit can report more parameters than it has a covariance basis for
    # (k <= n); the basis is the leading k of `parameter`.
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [
        {"modelID": "m",
         "parameter": [{"name": "a", "value": 1.0}, {"name": "b", "value": 2.0}, {"name": "c", "value": 3.0}],
         "covariance": [1.0, 0.1, 0.1, 1.0]}  # k=2, n=3
    ]
    assert not by_code(validate(doc), "FIT001")


def test_fit001_nested_covariance_rejected():
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [
        {"modelID": "m", "parameter": [{"name": "a", "value": 1.0}, {"name": "b", "value": 2.0}],
         "covariance": [[1.0, 0.1], [0.1, 1.0]]}
    ]
    found = by_code(validate(doc), "FIT001")
    assert found and "not nested" in found[0].message


def test_fit002_applies_to_unknown_compound():
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [
        {"modelID": "m", "parameter": [{"name": "a", "value": 1.0}],
         "appliesTo": [{"conditionID": "ac", "appliesTo": "ghost"}]}
    ]
    report = validate(doc)
    assert "FIT002" in codes(report)


# ---------------------------------------------------------------------------
# EXT00x — external / ontology (L7, opt-in)
# ---------------------------------------------------------------------------


def test_l7_off_by_default():
    doc = base_doc()
    doc["compound"][0]["standardInChI"] = "InChI=1S/H2O/h1H2"
    doc["compound"][0]["molecularFormula"] = "CO2"  # wrong on purpose
    report = validate(doc)  # allow_external default False
    assert "EXT001" not in codes(report)


def test_ext001_formula_mismatch_when_enabled():
    doc = base_doc()
    doc["compound"][0]["standardInChI"] = "InChI=1S/H2O/h1H2"
    doc["compound"][0]["molecularFormula"] = "CO2"
    report = validate(doc, config=Config(allow_external=True))
    ext = by_code(report, "EXT001")
    assert ext and ext[0].severity is Severity.WARNING


def test_ext001_formula_match_no_issue():
    doc = base_doc()
    doc["compound"][0]["standardInChI"] = "InChI=1S/H2O/h1H2"
    doc["compound"][0]["molecularFormula"] = "H2O"
    report = validate(doc, config=Config(allow_external=True))
    assert not by_code(report, "EXT001")


def test_ext003_malformed_doi_when_enabled():
    doc = base_doc()
    doc["citation"] = {"doi": "not-a-doi"}
    report = validate(doc, config=Config(allow_external=True))
    assert "EXT003" in codes(report)


# ---------------------------------------------------------------------------
# Short-circuit + corpus regression
# ---------------------------------------------------------------------------


def test_short_circuit_skips_l3_on_l1_error():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.7}, {"compoundID": "urea", "value": 0.5}],
    )
    doc["dataset"][0]["systemID"] = "ghost"  # L1 error
    report = validate(doc)  # short_circuit default on
    assert "REF002" in codes(report)
    assert "CMP001" not in codes(report)  # L3 skipped
    # ...but runs when short-circuit is disabled
    report2 = validate(doc, config=Config(short_circuit=False))
    assert "CMP001" in codes(report2)


@pytest.mark.parametrize("fname", ["ff2.json", "ff.json"])
def test_shipped_docs_error_free(fname):
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "examples", fname)
    if not os.path.exists(path):
        pytest.skip(f"{fname} not present")
    report = validate(path)
    assert report.ok(), [i.to_dict() for i in report.errors()]
