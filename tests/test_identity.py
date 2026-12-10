"""core.identity: @ids that address the object instead of a random UUID.

The property under test is reproducibility — the same data must serialise to
the same bytes — plus the two things that buys: a document can be hashed for
provenance, and two revisions of one can be diffed without UUID noise.
"""

import json
import re

import pandas as pd
import pytest
from pydantic import BaseModel

from fairfluids.core import lib
from fairfluids.core.identity import IDENTIFIER_FIELDS, assign_ids, canonical_ids
from fairfluids.ingest.tabular import build_document

TABLE = pd.DataFrame(
    {
        "T [K]": [293.15, 303.15, 293.15],
        "mole_fraction(water)": [0.6, 0.6, 0.4],
        "mole_fraction(glycerol)": [0.4, 0.4, 0.6],
        "density [kg/m3]": [1180.0, 1174.0, 1210.0],
    }
)

SPEC = {
    "document": {"documentID": "demo"},
    "dataset": {"name": "Glycerol/water"},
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
    },
}


@pytest.fixture
def doc():
    return build_document(TABLE, SPEC)


def as_dict(document) -> dict:
    return json.loads(document.model_dump_json(by_alias=True, exclude_none=True))


def ids(obj) -> list[str]:
    """Every @id in *obj*, in document order (skipping the @context blocks)."""
    found: list[str] = []
    if isinstance(obj, dict):
        if "@id" in obj:
            found.append(obj["@id"])
        for key, value in obj.items():
            if key != "@context":
                found.extend(ids(value))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(ids(item))
    return found


# ---------------------------------------------------------------------------
# What an id says
# ---------------------------------------------------------------------------


UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def test_an_id_is_the_objects_address_in_the_document(doc):
    minted = ids(as_dict(doc))
    assert "fairfluids:FAIRFluidsDocument/demo" in minted
    assert "fairfluids:Compound/water" in minted
    assert "fairfluids:DataSet/dataset_water_glycerol" in minted
    # ...and a nested object carries the identifiers of its containers.
    assert "fairfluids:DataPoint/dataset_water_glycerol/series_1/s1_p1" in minted
    assert not [i for i in minted if UUID.search(i)]


def test_an_object_the_schema_does_not_identify_gets_a_content_hash(doc):
    # Curation has no identifier field, so it is addressed by what it says.
    curation = as_dict(doc)["curation"]
    prefix, _, digest = curation["@id"].rpartition("/")
    assert prefix == "fairfluids:Curation"
    assert len(digest) == 16 and all(c in "0123456789abcdef" for c in digest)


def test_every_id_is_unique(doc):
    minted = ids(as_dict(doc))
    assert len(minted) == len(set(minted))


def test_identifiers_are_escaped_not_pasted(doc):
    # "kg/m3" as a local part would look like two path segments.
    assert "fairfluids:UnitDefinition/ss/density/kg%2Fm3" in ids(as_dict(doc))


# ---------------------------------------------------------------------------
# Reproducibility
# ---------------------------------------------------------------------------


def test_the_same_input_serialises_to_the_same_bytes():
    a = build_document(TABLE, SPEC).model_dump_json(by_alias=True, exclude_none=True)
    b = build_document(TABLE, SPEC).model_dump_json(by_alias=True, exclude_none=True)
    assert a == b


def test_assigning_twice_changes_nothing(doc):
    once = as_dict(doc)
    assert as_dict(assign_ids(doc)) == once


def test_the_dict_pass_is_idempotent_and_agrees_with_the_model_pass(doc):
    dumped = as_dict(doc)
    assert canonical_ids(dumped) == dumped
    assert canonical_ids(canonical_ids(dumped)) == dumped


def test_the_dict_pass_re_addresses_a_renamed_object(doc):
    dumped = as_dict(doc)
    dumped["dataset"][0]["datasetID"] = "table2_dataset"
    restamped = canonical_ids(dumped)

    assert restamped["dataset"][0]["@id"] == "fairfluids:DataSet/table2_dataset"
    point = restamped["dataset"][0]["series"][0]["datapoint"][0]
    assert point["@id"].startswith("fairfluids:DataPoint/table2_dataset/")


def test_only_the_ids_change(doc):
    dumped = as_dict(doc)
    scrambled = json.loads(json.dumps(dumped))
    for node in [scrambled, *scrambled["compound"], *scrambled["dataset"]]:
        node["@id"] = "fairfluids:whatever/xyz"

    assert _without_ids(canonical_ids(scrambled)) == _without_ids(dumped)


def _without_ids(obj):
    if isinstance(obj, dict):
        return {k: _without_ids(v) for k, v in obj.items() if k != "@id"}
    if isinstance(obj, list):
        return [_without_ids(v) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# What the ids are derived from
# ---------------------------------------------------------------------------


def test_editing_a_measured_value_renames_nothing(doc):
    """The point of the exercise: a diff shows the change, not the noise."""
    before = as_dict(doc)
    changed = json.loads(json.dumps(before))
    changed["dataset"][0]["series"][0]["datapoint"][1]["outputValue"][0]["value"] = 999.0

    assert ids(canonical_ids(changed)) == ids(before)


def test_a_hash_addressed_object_moves_with_its_content(doc):
    before = as_dict(doc)
    changed = json.loads(json.dumps(before))
    changed["curation"]["curator"] = "A. Curator"
    after = canonical_ids(changed)

    was, now = before["curation"]["@id"], after["curation"]["@id"]
    assert now != was
    # ...and it takes nothing else with it.
    assert [i for i in ids(after) if i != now] == [i for i in ids(before) if i != was]


def test_an_object_used_in_two_places_is_addressed_in_both():
    """The ThermoML ingest gives every series of a dataset the same Condition."""
    shared = lib.Condition(conditionID="p", quantity="pressure", value=101.325)
    document = lib.FAIRFluidsDocument(
        documentID="demo",
        dataset=[
            lib.DataSet(
                datasetID="ds",
                systemID="sys",
                stateSpaceID="ss",
                series=[
                    lib.Series(seriesID="s1", condition=[shared]),
                    lib.Series(seriesID="s2", condition=[shared]),
                ],
            )
        ],
    )
    assign_ids(document)

    minted = ids(as_dict(document))
    assert len(minted) == len(set(minted))
    assert "fairfluids:Condition/ds/s1/p" in minted
    assert "fairfluids:Condition/ds/s2/p" in minted


def test_an_absolute_iri_is_left_alone(doc):
    """`semantics.qudt` stamps QUDT and PubChem IRIs; those are not ours to mint."""
    dumped = as_dict(doc)
    dumped["compound"][0]["@id"] = "https://pubchem.ncbi.nlm.nih.gov/compound/962"
    restamped = canonical_ids(dumped)

    assert restamped["compound"][0]["@id"] == "https://pubchem.ncbi.nlm.nih.gov/compound/962"
    assert restamped["compound"][1]["@id"] == "fairfluids:Compound/glycerol"


def test_identical_unidentified_siblings_stay_separate_nodes():
    citation = lib.Citation(
        title="Densities of aqueous glycerol",
        author=[lib.Author(familyName="Doe"), lib.Author(familyName="Doe")],
    )
    assign_ids(citation)
    first, second = (a.ld_id for a in citation.author)
    assert first != second
    assert second == f"{first}~2"


# ---------------------------------------------------------------------------
# The table against the generated schema
# ---------------------------------------------------------------------------


def test_identifier_fields_exist_in_the_generated_schema():
    """lib.py is regenerated from the spec; this table must follow it."""
    for class_name, field in IDENTIFIER_FIELDS.items():
        cls = getattr(lib, class_name, None)
        assert cls is not None, f"{class_name} is no longer in the schema"
        assert field in cls.model_fields, f"{class_name}.{field} is no longer in the schema"


#: Classes whose only *ID fields point at other objects: they have no
#: identifier of their own and are addressed by a content hash on purpose.
_REFERENCE_ONLY = {
    "Preparation": {"waterContentMethodID"},
    "SampleStorage": {"waterContentMethodID"},
}


def test_every_class_with_an_id_field_is_accounted_for():
    """A new *ID field in the spec should not silently fall back to a hash."""
    unmapped = {
        name: [
            f for f in cls.model_fields
            if f.endswith("ID") and f not in _REFERENCE_ONLY.get(name, set())
        ]
        for name, cls in vars(lib).items()
        if isinstance(cls, type)
        and issubclass(cls, BaseModel)
        and cls is not BaseModel
        and name not in IDENTIFIER_FIELDS
        and any(
            f.endswith("ID") and f not in _REFERENCE_ONLY.get(name, set())
            for f in cls.model_fields
        )
    }
    assert unmapped == {}


def test_the_ingest_date_does_not_change_an_id():
    """Re-ingesting the same file on another day gave the curation record a
    new @id (audit L2): the date fed the content hash. It is volatile now."""
    from fairfluids.core.identity import assign_ids
    from fairfluids.core.lib import Curation, FAIRFluidsDocument

    def curation_id(day: str) -> str:
        doc = FAIRFluidsDocument(documentID="d", curation=Curation(date=day, tool="t"))
        return assign_ids(doc).curation.ld_id

    assert curation_id("2026-11-19") == curation_id("2030-01-01")
