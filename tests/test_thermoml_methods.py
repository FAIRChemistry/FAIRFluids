"""ThermoML methods reach the document, per property (C10, 2026-11-20).

The parser read only ``sMethodName`` (free text) and ignored ``eMethodName``,
ThermoML's controlled list — 59 % of the method statements in the NIST archive.
A dataset without a name then fell back to ``literature``, so a vibrating-tube
density measurement came out as a nameless literature value. And only the
first property's method was kept, though ThermoML names one per property and
the spec has ``Dimension.methodID`` for exactly that.
"""

from __future__ import annotations

from fairfluids.ingest.thermoml import ingest_thermoml
from fixtures_thermoml import Dataset, Prop, Term, write_thermoml

WATER = (3, "water", "H2O")
ETHANOL = (5, "ethanol", "C2H6O")
OWN_WORK = "Principal objective of the work"
VISCOSITY = ("Viscosity, Pa*s", "TransportProp")


def _dataset(**kw) -> Dataset:
    base = dict(
        components=[3, 5],
        constraints=[("Pressure, kPa", None, 101.325), ("Mole fraction", 3, 0.5)],
        variables=[Term("Temperature, K")],
        rows=[([298.15], 990.0), ([308.15], 985.0)],
        exp_purpose=OWN_WORK,
    )
    base.update(kw)
    return Dataset(**base)


def _ingest(tmp_path, ds: Dataset) -> dict:
    doc, report = ingest_thermoml(write_thermoml(tmp_path / "t.xml", [WATER, ETHANOL], [ds]))
    assert report.ok(), report.summary()
    return doc.model_dump(mode="json", by_alias=True, exclude_none=True)


def _methods(doc: dict) -> dict[str, tuple]:
    return {m["methodID"]: (m["type"], m.get("name")) for m in doc["method"]}


def _effective(doc: dict) -> dict[str, tuple]:
    """Quantity -> (type, name) of its effective method."""
    methods = _methods(doc)
    (ds,) = doc["dataset"]
    (ss,) = doc["stateSpace"]
    return {
        dim["quantity"]: methods[dim.get("methodID") or ds["methodID"]]
        for dim in ss["outputDimension"]
    }


def test_the_controlled_method_name_is_read(tmp_path):
    doc = _ingest(tmp_path, _dataset(method=("eMethodName", "Vibrating tube method")))
    assert _effective(doc) == {"density": ("experimental", "Vibrating tube method")}


def test_a_free_text_method_of_the_authors_own_work_is_experimental(tmp_path):
    doc = _ingest(tmp_path, _dataset(method=("sMethodName", "VIBTUB:UFactor:4")))
    assert _effective(doc) == {"density": ("experimental", "VIBTUB:UFactor:4")}


def test_free_text_keywords_still_type_the_method(tmp_path):
    doc = _ingest(tmp_path, _dataset(method=("sMethodName", "Group contribution estimate")))
    assert _effective(doc) == {"density": ("correlation", "Group contribution estimate")}


def test_no_method_named(tmp_path):
    """Own work without a method is experimental; with no purpose stated the
    old literature fallback stays."""
    own = _ingest(tmp_path, _dataset(method=None))
    assert _effective(own) == {"density": ("experimental", None)}
    unknown = _ingest(tmp_path, _dataset(method=None, exp_purpose=None))
    assert _effective(unknown) == {"density": ("literature", None)}


def test_properties_measured_differently_get_their_own_axis_method(tmp_path):
    doc = _ingest(tmp_path, _dataset(
        method=("eMethodName", "Vibrating tube method"),
        more_properties=[Prop(*VISCOSITY, ("eMethodName", "Falling or rolling sphere viscometry"))],
        rows=[([298.15], [990.0, 0.001]), ([308.15], [985.0, 0.0009])],
    ))
    assert _effective(doc) == {
        "density": ("experimental", "Vibrating tube method"),
        "viscosity": ("experimental", "Falling or rolling sphere viscometry"),
    }
    (ss,) = doc["stateSpace"]
    assert sum("methodID" in d for d in ss["outputDimension"]) == 1  # only the override


def test_a_property_without_a_method_does_not_inherit_its_neighbours(tmp_path):
    doc = _ingest(tmp_path, _dataset(
        method=("eMethodName", "Vibrating tube method"),
        more_properties=[Prop(*VISCOSITY, None)],
        rows=[([298.15], [990.0, 0.001])],
    ))
    assert _effective(doc)["viscosity"] == ("experimental", None)


def test_one_method_for_all_properties_is_one_dataset_method(tmp_path):
    doc = _ingest(tmp_path, _dataset(
        method=("sMethodName", "Test"),
        more_properties=[Prop(*VISCOSITY, ("sMethodName", "Test"))],
        rows=[([298.15], [990.0, 0.001])],
    ))
    assert len(doc["method"]) == 1
    (ss,) = doc["stateSpace"]
    assert not any("methodID" in d for d in ss["outputDimension"])
