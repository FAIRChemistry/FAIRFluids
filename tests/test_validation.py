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
    """Fixed composition in v3.3 form (D1): one declared input axis per entry
    compound, each entry bound to its axis via ``dimensionID``."""
    comp = {"compositionID": "comp1", "type": ctype, "entry": entries}
    if closure is not None:
        comp["closure"] = closure
    dims = doc["stateSpace"][0]["inputDimension"]
    declared = {d.get("appliesTo") for d in dims}
    for entry in entries:
        cpid = entry.get("compoundID")
        if cpid is None:
            continue
        entry.setdefault("dimensionID", f"x_{cpid}")
        if cpid not in declared:
            dims.append(dim(f"x_{cpid}", ctype, appliesTo=cpid))
            declared.add(cpid)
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
    # The fixture uses the spec's own example dimensionID 'T', which the spec's
    # lowercase Identifier pattern rejects — open decision, audit §7.7. Until
    # it is taken, that one STR004 warning is not a defect of this document.
    assert [i for i in report.issues if i.code != "STR004"] == []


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


@pytest.mark.parametrize("ctype", ["mass_fraction", "volume_fraction"])
def test_cmp008_stored_non_mole_fraction_is_error(ctype):
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
        ctype=ctype,
    )
    errs = by_code(validate(doc), "CMP008")
    assert errs and errs[0].severity is Severity.ERROR
    assert errs[0].path.endswith("/composition/type")


def test_cmp008_mole_fraction_with_source_basis_is_fine():
    doc = with_composition(
        base_doc(),
        [
            {"compoundID": "water", "value": 0.88, "sourceBasis": "mass_fraction",
             "sourceValue": 0.6},
            {"compoundID": "urea", "value": 0.12, "sourceBasis": "mass_fraction",
             "sourceValue": 0.4},
        ],
    )
    assert not by_code(validate(doc), "CMP008")


def test_cmp008_leaves_an_invalid_type_to_cmp003():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
        ctype="molality",
    )
    report = validate(doc)
    assert "CMP003" in codes(report) and "CMP008" not in codes(report)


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


def _add_series(doc: dict, members: list[str]) -> dict:
    """Append one more equimolar sample to the dataset's series."""
    series = doc["dataset"][0]["series"]
    value = round(1 / len(members), 6)
    n = len(series) + 1
    series.append(
        {
            "seriesID": f"s{n}",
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
                    "datapointID": f"p{n}",
                    "outputValue": [{"dimensionID": "rho", "value": 1.0}],
                }
            ],
        }
    )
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
    assert "no measured mixture contains all the others" in issue.message


def test_cmp005_allows_a_component_absent_from_some_samples():
    # Absence encodes zero: a ternary study whose samples are sometimes binary
    # has nested memberships, which is one mixture and not several.
    doc = base_doc()
    doc["compound"].append({"compoundID": "glycerol"})
    doc["system"][0]["component"].append({"compoundID": "glycerol"})
    _two_series(doc, ["water", "urea"], ["water", "urea", "glycerol"])

    assert "CMP005" not in codes(validate(doc))


def test_cmp005_allows_a_mixture_measured_with_its_edges():
    """A ternary study that also measures its binary edges: the memberships are
    pairwise incomparable, but the ternary contains them all, so it is one
    mixture sampled across its simplex (found by a corpus sweep — LiCl/ZnCl2/
    water, J. Fluid Phase Equilib.)."""
    doc = base_doc()
    doc["compound"].append({"compoundID": "glycerol"})
    doc["system"][0]["component"].append({"compoundID": "glycerol"})
    _two_series(doc, ["water", "urea"], ["water", "glycerol"])
    # add the full ternary, which contains both binaries
    _add_series(doc, ["water", "urea", "glycerol"])

    assert "CMP005" not in codes(validate(doc))


def test_cmp005_is_silent_without_composition():
    assert "CMP005" not in codes(validate(base_doc()))


# ---------------------------------------------------------------------------
# REF005 — provenance sources
# ---------------------------------------------------------------------------


def test_ref005_unresolved_derivation_source():
    doc = base_doc()
    doc["derivation"] = [{"derivationID": "d", "sourceSeries": "ghost_series"}]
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
    doc["derivation"] = [{"derivationID": "d", "sourceFittedModel": ["m_vft"]}]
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


def _with_uncertainty(doc: dict, unc: dict) -> dict:
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "outputValue": [
            {"dimensionID": "rho", "value": 1.0, "uncertainty": unc}
        ]}
    ]
    return doc


def test_unc001_expanded_without_any_coverage_is_a_warning():
    """U = k*u_c with neither k nor p stated is an *incomplete* report, not an
    inconsistent one — and every alternative encoding an ingest could choose
    (relabel as standard, invent k = 2, drop it) loses more."""
    report = validate(_with_uncertainty(
        base_doc(), {"value": 0.1, "type": "expanded_uncertainty"}))
    found = by_code(report, "UNC001")
    assert found and found[0].severity is Severity.WARNING


@pytest.mark.parametrize("pin", [{"coverageFactor": 2.0}, {"coverageProbability": 0.95}])
def test_unc001_expanded_pinned_by_either_field(pin):
    """Both k and p pin the interval; GUM allows reporting U with either."""
    doc = _with_uncertainty(
        base_doc(), {"value": 0.1, "type": "expanded_uncertainty", **pin})
    assert "UNC001" not in codes(validate(doc))


def test_unc001_interval_without_probability_stays_an_error():
    report = validate(_with_uncertainty(
        base_doc(), {"value": 0.1, "type": "confidence_interval"}))
    found = by_code(report, "UNC001")
    assert found and found[0].severity is Severity.ERROR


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
    doc["derivation"] = [{"derivationID": "d1", "operationType": "averaging"}]
    report = validate(doc)
    assert "PRV001" in codes(report)


def test_str001_owns_missing_operation_type():
    doc = base_doc()
    doc["derivation"] = [{"derivationID": "d1", "sourceSeries": ["se1"]}]  # no operationType
    found = by_code(validate(doc), "STR001")
    assert found and found[0].path.endswith("/derivation/0/operationType")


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


def test_short_circuit_is_scoped_to_the_broken_dataset():
    """A dangling reference in d2 must not hide a Σ>1 composition in d1."""
    import copy

    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.7}, {"compoundID": "urea", "value": 0.5}],
    )
    second = copy.deepcopy(doc["dataset"][0])
    second["datasetID"] = "d2"
    second["systemID"] = "ghost"
    for series in second["series"]:
        series["seriesID"] = "se2"
    doc["dataset"].append(second)

    report = validate(doc)
    assert any(i.path.startswith("/dataset/1") for i in by_code(report, "REF002"))
    cmp001 = by_code(report, "CMP001")
    assert any(i.path.startswith("/dataset/0") for i in cmp001), "d1's error was hidden"
    assert not any(i.path.startswith("/dataset/1") for i in cmp001), "d2 not short-circuited"


def test_a_missing_required_field_does_not_short_circuit():
    """STR001 is the normal state of a half-written document; the rules that
    say what else is wrong must keep running."""
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.7}, {"compoundID": "urea", "value": 0.5}],
    )
    del doc["stateSpace"][0]["outputDimension"][0]["unit"]
    report = validate(doc)
    assert "STR001" in codes(report)
    assert "CMP001" in codes(report)


def test_a_malformed_document_is_reported_not_raised():
    doc = base_doc()
    doc["compound"] = {"water": {}}  # a dict where the schema has a list
    report = validate(doc)
    assert "INT001" in codes(report)
    assert not report.ok()
    with pytest.raises((AttributeError, TypeError)):
        validate(doc, config=Config(raise_rule_errors=True))


def test_level_does_not_mutate_the_callers_config():
    cfg = Config()
    validate(base_doc(), level=1, config=cfg)
    assert cfg.max_level == 7


def _two_datasets() -> dict:
    import copy

    doc = base_doc()
    second = copy.deepcopy(doc["dataset"][0])
    second["datasetID"] = "d2"
    doc["dataset"].append(second)
    return doc


def test_ref001_series_id_is_document_unique():
    doc = _two_datasets()  # both datasets carry seriesID "se1"
    dupes = [i for i in by_code(validate(doc), "REF001") if i.context["scope"] == "series"]
    assert dupes and dupes[0].context["id"] == "se1"


def test_ref001_model_id_is_document_unique():
    doc = _two_datasets()
    doc["dataset"][1]["series"][0]["seriesID"] = "se2"
    for ds in doc["dataset"]:
        ds["fittedModel"] = [{"modelID": "vft", "name": "vft"}]
    dupes = [i for i in by_code(validate(doc), "REF001") if i.context["scope"] == "fittedModel"]
    assert dupes and dupes[0].context["id"] == "vft"


def test_ref001_reference_id_is_document_unique():
    doc = base_doc()
    doc["externalReference"] = [
        {"referenceID": "r1", "identifier": "https://example.org/a"},
        {"referenceID": "r1", "identifier": "https://example.org/b"},
    ]
    assert any(
        i.context["scope"] == "externalReference" for i in by_code(validate(doc), "REF001")
    )


def test_a_fitted_models_conditions_are_checked_like_a_series():
    """FittedModel.appliesTo holds Conditions too. Every rule used to walk only
    Series.condition, so one with no conditionID, three forms at once and a
    forbidden appliesTo passed with zero issues."""
    doc = base_doc()
    doc["dataset"][0]["fittedModel"] = [{
        "modelID": "m1",
        "name": "vft",
        "appliesTo": [{
            "quantity": "temperature",
            "appliesTo": "water",
            "value": 298.15,
            "unit": {"ucumCode": "K"},
            "constraint": "saturation",
            "composition": {"type": "mole_fraction",
                            "entry": [{"compoundID": "water", "value": -3}]},
        }],
    }]
    report = validate(doc)
    base = "/dataset/0/fittedModel/0/appliesTo/0"
    found = {(i.code, i.path.startswith(base)) for i in report.issues}
    for code in ("STR001", "CND001", "CMP002"):
        assert (code, True) in found, f"{code} did not look under FittedModel.appliesTo"


def test_str000_reports_types_and_enums_a_dict_gets_wrong():
    """Enum membership and types lived only in Pydantic; a foreign dict with a
    misspelt quantity or a text value passed with zero issues."""
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
    )
    doc["stateSpace"][0]["inputDimension"][0]["quantity"] = "densty"
    doc["dataset"][0]["series"][0]["datapoint"] = [{
        "datapointID": "p1",
        "inputValue": [{"dimensionID": "T", "value": "abc"}],
    }]
    paths = {i.path for i in by_code(validate(doc), "STR000")}
    assert "/stateSpace/0/inputDimension/0/quantity" in paths
    assert "/dataset/0/series/0/datapoint/0/inputValue/0/value" in paths


def test_str000_does_not_recheck_a_model_instance():
    from fairfluids.core.lib import FAIRFluidsDocument

    model = FAIRFluidsDocument.model_validate(base_doc())
    assert not by_code(validate(model), "STR000")


def test_str003_names_a_key_the_schema_does_not_have():
    doc = base_doc()
    doc["datasets"] = doc.pop("dataset")  # every reader ignores it
    warnings = by_code(validate(doc), "STR003")
    assert any(i.path == "/datasets" and i.severity is Severity.WARNING for i in warnings)


@pytest.mark.parametrize("cls,field,where", [
    ("Composition", "entry", lambda d: with_composition(d, [])),
    ("StateSpace", "outputDimension",
     lambda d: d["stateSpace"][0].update(outputDimension=[]) or d),
])
def test_str002_required_lists_must_not_be_empty(cls, field, where):
    doc = where(base_doc())
    found = [i for i in by_code(validate(doc), "STR002") if i.context == {"class": cls, "field": field}]
    assert found and found[0].severity is Severity.ERROR


def test_str002_list_matches_the_spec():
    """md-models drops 'required' on lists, so the table is held to the spec."""
    import re
    from pathlib import Path

    from fairfluids.validation.rules.structure import NOT_ENFORCED, REQUIRED_LISTS

    spec = Path(__file__).resolve().parents[1] / "specifications" / "model3.3.md"
    if not spec.exists():
        pytest.skip("spec not present")
    declared: dict[str, set[str]] = {}
    cls = field = None
    for line in spec.read_text().splitlines():
        if m := re.match(r"^### (\w+)\s*$", line):
            cls, field = m.group(1), None
        elif m := re.match(r"^- __(\w+)__\s*$", line):
            field = m.group(1)
        elif re.match(r"^- \w+\s*$", line):
            field = None
        elif (m := re.match(r"^\s+- Type: (\S+)\[\]\s*$", line)) and cls and field:
            declared.setdefault(cls, set()).add(field)
    assert {c: set(f) for c, f in REQUIRED_LISTS.items()} == declared
    assert all(field in REQUIRED_LISTS[c] for c, field in NOT_ENFORCED)


def test_every_id_scope_names_a_real_field():
    from fairfluids.core import lib
    from fairfluids.core.identity import ID_SCOPES

    for cls_name, (id_field, scope) in ID_SCOPES.items():
        assert id_field in getattr(lib, cls_name).model_fields, (cls_name, id_field)
        assert hasattr(lib, scope), scope


@pytest.mark.parametrize(
    "fname",
    ["synthetic_water_urea_density.json", "synthetic_water_urea_sound_speed.json"],
)
def test_shipped_docs_error_free(fname):
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "examples", fname)
    if not os.path.exists(path):
        pytest.skip(f"{fname} not present")
    report = validate(path)
    assert report.ok(), [i.to_dict() for i in report.errors()]


# ---------------------------------------------------------------------------
# v3.3 rules (Project 10, Phase 2) — one positive and one targeted negative
# per rule; the scenario gate (test_v33_scenarios) covers the integrated case.
# ---------------------------------------------------------------------------


def test_ref001_datapoint_ids_document_unique():
    doc = base_doc()
    doc["dataset"][0]["series"] = [
        {"seriesID": "se1", "datapoint": [{"datapointID": "p1"}]},
        {"seriesID": "se2", "datapoint": [{"datapointID": "p1"}]},  # collides doc-wide
    ]
    found = by_code(validate(doc), "REF001")
    assert any(i.context["id"] == "p1" and i.context["scope"] == "datapoint" for i in found)

    doc["dataset"][0]["series"][1]["datapoint"][0]["datapointID"] = "p2"
    assert "REF001" not in codes(validate(doc))


def test_ref004_molar_basis_constituent_resolves():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"][0]["molarBasis"] = {
        "constituent": [{"compoundID": "ghost", "stoichiometricCoefficient": 1.0}]
    }
    found = by_code(validate(doc), "REF004")
    assert any("MolarBasisConstituent" in i.message for i in found)


def test_ref006_derivation_refs():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"][0]["derivationID"] = "ghost"
    assert "REF006" in codes(validate(doc))

    doc = base_doc()
    doc["derivation"] = [
        {"derivationID": "d1", "operationType": "other", "sourceDimension": ["nope"]}
    ]
    doc["stateSpace"][0]["outputDimension"][0]["derivationID"] = "d1"
    found = by_code(validate(doc), "REF006")
    assert any(i.context.get("value") == "nope" for i in found)

    doc["derivation"][0]["sourceDimension"] = ["T"]  # resolves in ss1
    assert "REF006" not in codes(validate(doc))


def test_ss006_atypical_role_is_advisory():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"].append(
        dim("x_out", "mole_fraction", appliesTo="water", phase="liquid")
    )
    found = by_code(validate(doc), "SS006")
    assert found and all(i.severity is Severity.INFO for i in found)

    doc["stateSpace"][0]["outputDimension"].append(dim("lam", "wavelength"))
    found = by_code(validate(doc), "SS006")
    assert any(i.severity is Severity.WARNING for i in found)  # param as output

    assert "SS006" not in codes(validate(base_doc()))  # typical roles are silent


def test_ss007_measurement_parameter_condition_must_bind():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "quantity": "shear_rate", "value": 100.0,
         "unit": {"ucumCode": "1/s"}}
    ]
    assert "SS007" in codes(validate(doc))

    doc["stateSpace"][0]["inputDimension"].append(
        {"dimensionID": "gdot", "quantity": "shear_rate", "unit": {"ucumCode": "1/s"}}
    )
    doc["dataset"][0]["series"][0]["condition"][0]["dimensionID"] = "gdot"
    assert "SS007" not in codes(validate(doc))


def test_ss008_molar_basis_placement():
    basis = {"constituent": [{"compoundID": "water", "stoichiometricCoefficient": 2.0}]}
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"][0]["molarBasis"] = basis  # on density
    found = by_code(validate(doc), "SS008")
    assert found and found[0].severity is Severity.WARNING

    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"].append(
        dim("vexc", "excess_molar_volume", molarBasis=basis,
            referenceState={"standardState": "pure liquids"})
    )
    assert "SS008" not in codes(validate(doc))

    bad = {"constituent": [{"compoundID": "water", "stoichiometricCoefficient": 0}]}
    doc["stateSpace"][0]["outputDimension"][1]["molarBasis"] = bad
    found = by_code(validate(doc), "SS008")
    assert found and found[0].severity is Severity.ERROR


def test_cnd001_condition_forms():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "quantity": "pressure", "value": 100.0,
         "unit": {"ucumCode": "kPa"},
         "composition": {"type": "mole_fraction",
                         "entry": [{"compoundID": "water", "value": 1.0}]}}
    ]
    assert "CND001" in codes(validate(doc))

    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "quantity": "pressure", "constraint": "saturation",
         "value": 100.0, "unit": {"ucumCode": "kPa"}}
    ]
    assert "CND001" in codes(validate(doc))

    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "quantity": "pressure", "value": 100.0}  # no unit
    ]
    assert "CND001" in codes(validate(doc))

    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "quantity": "pressure", "constraint": "saturation"}
    ]
    assert "CND001" not in codes(validate(doc))


def test_cnd002_phase_guard():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1", "dimensionID": "T", "quantity": "temperature",
         "value": 300.0, "unit": {"ucumCode": "K"}, "phase": "liquid"}
    ]
    assert "CND002" in codes(validate(doc))

    doc["dataset"][0]["series"][0]["condition"][0].pop("dimensionID")
    # SS001 no longer involved; phase on a plain scalar metadata condition is fine
    assert "CND002" not in codes(validate(doc))


def test_phs003_mixed_coexistence_encoding():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"] = [
        dim("x_l", "mole_fraction", appliesTo="water", phase="liquid"),
        dim("y_v", "mole_fraction", appliesTo="water", phase="gas"),
    ]
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "phaseGroup": "eq1",
         "outputValue": [{"dimensionID": "x_l", "value": 0.3},
                         {"dimensionID": "y_v", "value": 0.6}]},
    ]
    assert "PHS003" in codes(validate(doc))

    # single-phase members in a group are the legitimate phaseGroup encoding
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1", "phaseGroup": "eq1",
         "outputValue": [{"dimensionID": "x_l", "value": 0.3}]},
        {"datapointID": "p2", "phaseGroup": "eq1",
         "outputValue": [{"dimensionID": "y_v", "value": 0.6}]},
    ]
    assert "PHS003" not in codes(validate(doc))


def test_cmp006_entry_binding():
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
    )
    entry = doc["dataset"][0]["series"][0]["condition"][0]["composition"]["entry"][0]
    entry["dimensionID"] = "ghost_axis"
    assert "CMP006" in codes(validate(doc))

    entry["dimensionID"] = "x_urea"  # wrong compound's axis
    found = by_code(validate(doc), "CMP006")
    assert any("bound to axis of" in i.message for i in found)


def test_cmp007_signature_coverage():
    # unbound although the axis is declared -> ERROR
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
    )
    doc["dataset"][0]["series"][0]["condition"][0]["composition"]["entry"][0].pop(
        "dimensionID"
    )
    found = by_code(validate(doc), "CMP007")
    assert found and found[0].severity is Severity.ERROR

    # no axis declared at all -> one aggregated finding on the dataset
    doc = base_doc()
    doc["dataset"][0]["series"][0]["condition"] = [
        {"conditionID": "c1",
         "composition": {"type": "mole_fraction",
                         "entry": [{"compoundID": "water", "value": 0.6},
                                   {"compoundID": "urea", "value": 0.4}]}}
    ]
    found = by_code(validate(doc), "CMP007")
    assert len(found) == 1
    assert found[0].severity is Severity.ERROR
    assert found[0].path == "/dataset/0"

    # ... relaxable per call, for reading a 3.2 document before migrating it
    relaxed = validate(doc, config=Config(severity_overrides={"CMP007": Severity.WARNING}))
    assert by_code(relaxed, "CMP007")[0].severity is Severity.WARNING
    assert relaxed.ok()

    # fully bound -> silent
    doc = with_composition(
        base_doc(),
        [{"compoundID": "water", "value": 0.6}, {"compoundID": "urea", "value": 0.4}],
    )
    assert "CMP007" not in codes(validate(doc))


def test_unc002_one_magnitude_form():
    doc = base_doc()
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1",
         "outputValue": [{"dimensionID": "rho", "value": 1000.0,
                          "uncertainty": {"value": 0.1, "relativeValue": 0.01}}]}
    ]
    found = by_code(validate(doc), "UNC002")
    assert any("several magnitude forms" in i.message for i in found)

    doc["dataset"][0]["series"][0]["datapoint"][0]["outputValue"][0]["uncertainty"] = {
        "relativeValue": 0.01
    }
    assert "UNC002" not in codes(validate(doc))


def test_unc003_component_magnitude():
    doc = base_doc()
    comp = {"name": "calibration", "correlationScope": "dataset"}
    doc["stateSpace"][0]["outputDimension"][0]["uncertaintyComponent"] = [comp]
    assert "UNC003" in codes(validate(doc))  # neither value nor relativeValue

    comp["value"] = 0.05
    comp["relativeValue"] = 0.001
    assert "UNC003" in codes(validate(doc))  # both

    del comp["relativeValue"]
    assert "UNC003" not in codes(validate(doc))


def test_unc004_budget_consistency_info():
    doc = base_doc()
    doc["stateSpace"][0]["outputDimension"][0]["uncertaintyComponent"] = [
        {"name": "calibration", "correlationScope": "dataset", "value": 0.5},
    ]
    doc["dataset"][0]["series"][0]["datapoint"] = [
        {"datapointID": "p1",
         "outputValue": [{"dimensionID": "rho", "value": 1000.0,
                          "uncertainty": {"value": 0.1}}]}  # < budget 0.5
    ]
    found = by_code(validate(doc), "UNC004")
    assert found and found[0].severity is Severity.INFO

    doc["dataset"][0]["series"][0]["datapoint"][0]["outputValue"][0]["uncertainty"] = {
        "value": 0.6
    }
    assert "UNC004" not in codes(validate(doc))


def test_mth001_method_parameter_collision():
    doc = base_doc()
    doc["method"][0]["parameter"] = [{"name": "Shear rate", "value": "100"}]
    doc["stateSpace"][0]["inputDimension"].append(
        {"dimensionID": "gdot", "quantity": "shear_rate", "unit": {"ucumCode": "1/s"}}
    )
    found = by_code(validate(doc), "MTH001")
    assert found and found[0].severity is Severity.WARNING
    assert found[0].path == "/method/0/parameter/0"

    doc["method"][0]["parameter"] = [{"name": "wavelength", "value": "589.3"}]
    assert "MTH001" not in codes(validate(doc))  # wavelength is not a declared axis


def test_str004_flags_an_identifier_that_breaks_the_pattern():
    doc = base_doc()
    doc["compound"].append({"compoundID": "1_butanol"})
    found = [i for i in by_code(validate(doc), "STR004") if i.context["value"] == "1_butanol"]
    assert found and found[0].severity is Severity.WARNING


def test_the_thermoml_ingest_mints_pattern_conforming_compound_ids(tmp_path):
    from fairfluids.ingest.thermoml import from_thermoml
    from fixtures_thermoml import Dataset, Term, write_thermoml

    path = write_thermoml(
        tmp_path / "il.xml",
        [(1, "1-hexyl-3-methylimidazolium chloride", None), (2, "water", "H2O")],
        [Dataset(components=[1, 2], constraints=[("Temperature, K", None, 298.15)],
                 variables=[Term("Mole fraction", 1)], rows=[([0.2], 1100.0)])],
    )
    doc = from_thermoml(path)
    ids = [c.compoundID for c in doc.compound]
    assert ids == ["c_1_hexyl_3_methylimidazolium_chloride", "water"]
    assert not by_code(validate(doc), "STR004")
