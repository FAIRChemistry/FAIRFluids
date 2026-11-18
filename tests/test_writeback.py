"""Writeback: routing fitted models into their respective datasets/documents."""

import pytest

# fairfluids.analysis pulls in scipy/sympy via its regression subpackage.
pytest.importorskip("scipy")
pytest.importorskip("sympy")

from fairfluids.analysis.regression.result import (
    FitResult,
    FittedParameter,
    GroupKey,
    ParameterStack,
    WritebackReport,
)
from fairfluids.ingest.thermoml import from_thermoml
from fixtures_thermoml import Dataset, Term, write_thermoml

WATER = (1, "water", "H2O")
ETHANOL = (2, "ethanol", "C2H6O")


def _tscan_dataset(x_ethanol: float, densities):
    """A binary water/ethanol T-scan at a fixed composition (one series)."""
    return Dataset(
        components=[1, 2],
        constraints=[("Pressure, kPa", None, 101.0), ("Mole fraction", 2, x_ethanol)],
        variables=[Term("Temperature, K")],
        rows=[([290.0 + 10 * i], d) for i, d in enumerate(densities)],
    )


def _doc(tmp_path, name, *, doi="10.0000/test", xs=(0.3, 0.7)):
    path = write_thermoml(
        tmp_path / name,
        [WATER, ETHANOL],
        [_tscan_dataset(x, [1000.0, 990.0, 980.0]) for x in xs],
        doi=doi,
    )
    return from_thermoml(path)


def _datapoints(dataset):
    return [dp.datapointID for s in dataset.series for dp in s.datapoint]


def _fit(doi, measurement_ids, model_name="vft"):
    return FitResult(
        model_name=model_name,
        group_key=GroupKey(source_doi=doi, fluid_compounds=("water",), mole_fractions=(0.5,)),
        parameters={"B": FittedParameter("B", 100.0, std=1.0)},
        n_points=len(measurement_ids),
        r_squared=0.99,
        measurement_ids=tuple(measurement_ids),
    )


def test_routes_each_fit_to_its_own_dataset(tmp_path):
    doc = _doc(tmp_path, "d.xml")
    ds0_dps, ds1_dps = _datapoints(doc.dataset[0]), _datapoints(doc.dataset[1])

    stack = ParameterStack([_fit(doc.citation.doi, ds0_dps), _fit(doc.citation.doi, ds1_dps)])
    report = stack.to_datasets(doc)

    assert isinstance(report, WritebackReport)
    assert report.n_written == 2 and not report.unrouted
    assert len(doc.dataset[0].fittedModel) == 1
    assert len(doc.dataset[1].fittedModel) == 1
    # the right fit landed in the right dataset
    assert doc.dataset[0].fittedModel[0].sourceDatapoint[0] in ds0_dps
    assert doc.dataset[1].fittedModel[0].sourceDatapoint[0] in ds1_dps


def test_routes_across_documents_by_doi(tmp_path):
    # Datapoint IDs collide across documents ("1_dp_1" in both) — the source_doi
    # must disambiguate so a docA fit never lands in docB.
    docA = _doc(tmp_path, "a.xml", doi="10.0000/a", xs=(0.3,))
    docB = _doc(tmp_path, "b.xml", doi="10.0000/b", xs=(0.3,))
    assert _datapoints(docA.dataset[0]) == _datapoints(docB.dataset[0])  # collision

    stack = ParameterStack(
        [
            _fit("10.0000/a", _datapoints(docA.dataset[0])),
            _fit("10.0000/b", _datapoints(docB.dataset[0])),
        ]
    )
    report = stack.to_datasets([docA, docB])

    assert report.n_written == 2 and not report.unrouted
    assert len(docA.dataset[0].fittedModel) == 1
    assert len(docB.dataset[0].fittedModel) == 1
    assert report.placed[("10.0000/a", "dataset_1")] == 1
    assert report.placed[("10.0000/b", "dataset_1")] == 1


def test_unrouted_fit_collected_and_strict_raises(tmp_path):
    doc = _doc(tmp_path, "d.xml", xs=(0.3,))
    stack = ParameterStack([_fit(doc.citation.doi, ["does_not_exist_dp"])])

    with pytest.warns(UserWarning, match="could not be routed"):
        report = stack.to_datasets(doc)
    assert report.n_written == 0 and len(report.unrouted) == 1

    with pytest.raises(ValueError):
        stack.to_datasets(doc, strict=True)


def test_fit_documents_writes_back_to_the_dataset_it_came_from(tmp_path):
    """fit_documents never passed the DataPoint IDs on, so its fits carried an
    empty sourceDatapoint and to_datasets wrote nothing — silently."""
    import math

    from fairfluids.analysis import fit_documents

    path = write_thermoml(
        tmp_path / "visc.xml",
        [WATER, ETHANOL],
        [
            Dataset(
                components=[1, 2],
                property_name="Viscosity, Pa*s",
                property_group="TransportProp",
                constraints=[("Pressure, kPa", None, 101.0), ("Mole fraction", 2, 0.3)],
                variables=[Term("Temperature, K")],
                rows=[([T], 1e-4 * math.exp(600.0 / (T - 150.0))) for T in range(290, 350, 10)],
            )
        ],
    )
    doc = from_thermoml(path)
    stack = fit_documents("vft", doc, property_type="viscosity")
    assert stack.results, "no fit to write back"
    assert all(r.measurement_ids for r in stack.results)

    report = stack.to_datasets(doc, strict=True)
    assert report.n_written == len(stack.results)
    assert not report.unrouted


def test_to_datasets_appends_not_replaces(tmp_path):
    doc = _doc(tmp_path, "d.xml", xs=(0.3,))
    dps = _datapoints(doc.dataset[0])
    stack = ParameterStack([_fit(doc.citation.doi, dps)])

    stack.to_datasets(doc)
    stack.to_datasets(doc)  # second write appends (does not clear)
    assert len(doc.dataset[0].fittedModel) == 2


def test_replace_is_idempotent_per_model(tmp_path):
    doc = _doc(tmp_path, "d.xml", xs=(0.3,))
    dps = _datapoints(doc.dataset[0])
    stack = ParameterStack([_fit(doc.citation.doi, dps, model_name="vft")])

    stack.to_datasets(doc)
    stack.to_datasets(doc, replace=True)  # supersede the prior vft fit
    assert [fm.name for fm in doc.dataset[0].fittedModel] == ["vft"]


def test_replace_keeps_other_models(tmp_path):
    doc = _doc(tmp_path, "d.xml", xs=(0.3,))
    dps = _datapoints(doc.dataset[0])
    ParameterStack([_fit(doc.citation.doi, dps, model_name="arrhenius")]).to_datasets(doc)
    ParameterStack([_fit(doc.citation.doi, dps, model_name="vft")]).to_datasets(doc, replace=True)
    assert sorted(fm.name for fm in doc.dataset[0].fittedModel) == ["arrhenius", "vft"]


def test_clear_fitted_models(tmp_path):
    from fairfluids.analysis.regression.result import clear_fitted_models

    doc = _doc(tmp_path, "d.xml", xs=(0.3,))
    dps = _datapoints(doc.dataset[0])
    ParameterStack([_fit(doc.citation.doi, dps, model_name="vft")]).to_datasets(doc)
    ParameterStack([_fit(doc.citation.doi, dps, model_name="arrhenius")]).to_datasets(doc)
    assert len(doc.dataset[0].fittedModel) == 2

    assert clear_fitted_models(doc, model_name="vft") == 1  # drop only vft
    assert [fm.name for fm in doc.dataset[0].fittedModel] == ["arrhenius"]
    assert clear_fitted_models(doc) == 1  # drop the rest
    assert doc.dataset[0].fittedModel == []


def test_written_fit_passes_the_validator(tmp_path):
    """A document that has been through the fitting stack must still validate.

    Regression guard: REF005 used to crash on the Identifier[] source lists the
    writeback emits, and FIT001 rejected the flat (row-major) covariance that is
    the only form the schema can store.
    """
    import json
    from dataclasses import replace

    from fairfluids.validation import validate

    doc = _doc(tmp_path, "d.xml", xs=(0.3, 0.5))
    dps = _datapoints(doc.dataset[0])
    fit = _fit(doc.citation.doi, dps, model_name="vft")
    # Two correlated parameters, so the covariance is actually written out.
    fit = replace(
        fit,
        parameters={
            "B": FittedParameter("B", 100.0, std=1.0),
            "T0": FittedParameter("T0", 150.0, std=2.0),
        },
        covariance=((1.0, 0.5), (0.5, 4.0)),
        covariance_params=("B", "T0"),
    )
    ParameterStack([fit]).to_datasets(doc)

    written = doc.dataset[0].fittedModel
    assert written, "fixture produced no fitted model"
    assert len(written[0].covariance) == 4, "covariance must be flattened 2x2"

    report = validate(json.loads(doc.model_dump_json(by_alias=True, exclude_none=True)))
    assert report.ok(), [i.to_dict() for i in report.errors()]
