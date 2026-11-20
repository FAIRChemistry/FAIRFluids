"""A document read as RDF keeps every value and its meaning.

Read as the generated JSON-LD writes it, a FAIRFluids document was one triple:
the context named only ``Term:``-annotated attributes, so a JSON-LD processor
dropped ``compound``, ``stateSpace`` and ``dataset`` with everything under
them. ``qudt.apply`` made ``quantity`` a ``@vocab`` IRI, which replaced
``"excess_molar_enthalpy"`` by the broader ``MolarEnergy`` and turned an
unmapped kind into a relative IRI against the file path.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

rdflib = pytest.importorskip("rdflib")

from rdflib import RDF, Literal, URIRef  # noqa: E402

from fairfluids.export.rdf import NAMESPACE, to_graph, to_jsonld  # noqa: E402
from fairfluids.semantics import qudt  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "synthetic_water_urea_density.json"
FF = rdflib.Namespace(NAMESPACE)
QK = URIRef("http://qudt.org/schema/qudt/hasQuantityKind")
QUANTITYKIND = rdflib.Namespace("http://qudt.org/vocab/quantitykind/")


@pytest.fixture()
def doc() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _with_output_quantity(doc: dict, quantity: str, document_id: str) -> dict:
    out = copy.deepcopy(doc)
    out["documentID"] = document_id
    for ss in out["stateSpace"]:
        for dim in ss["outputDimension"]:
            dim["quantity"] = quantity
    return out


def _predicate(ctx: dict, key: str) -> URIRef:
    term = ctx.get(key)
    iri = term.get("@id") if isinstance(term, dict) else term
    if iri is None:
        return URIRef(NAMESPACE + key)
    prefix, _, local = iri.partition(":")
    return URIRef(ctx[prefix] + local) if prefix in ctx else URIRef(iri)


def test_every_json_value_is_a_triple(doc):
    ld, graph = to_jsonld(doc), to_graph(doc)
    ctx, missing, seen = ld["@context"], [], 0

    def walk(node):
        nonlocal seen
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            if key.startswith("@"):
                continue
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, dict) and "@value" not in item:
                    walk(item)
                    continue
                item = item["@value"] if isinstance(item, dict) else item
                seen += 1
                objects = graph.objects(URIRef(node["@id"]), _predicate(ctx, key))
                if not any(str(o) == str(item) or o == Literal(item) for o in objects):
                    missing.append((node["@id"], key, item))

    walk(ld)
    assert seen > 300
    assert not missing, missing[:5]
    assert not [t for t in graph if any(str(x).startswith("file:") for x in t)]


def test_references_point_at_typed_nodes(doc):
    graph = to_graph(doc)
    for subject, target in graph.subject_objects(FF.compoundID):
        if (subject, RDF.type, FF.Compound) in graph:
            assert isinstance(target, Literal)  # a Compound's own identifier
        else:
            assert (target, RDF.type, FF.Compound) in graph
    values = list(graph.subjects(RDF.type, FF.DimensionValue))
    assert values
    for value in values:
        (dimension,) = graph.objects(value, FF.dimensionID)
        assert (dimension, RDF.type, FF.Dimension) in graph


def test_the_quantity_keeps_its_name_next_to_its_qudt_kind(doc):
    """Both kinds map to the broader QUDT MolarEnergy; RDF still tells them apart."""
    graph = to_graph(_with_output_quantity(doc, "excess_molar_enthalpy", "10.0000/a"))
    graph += to_graph(_with_output_quantity(doc, "molar_enthalpy_of_solution", "10.0000/b"))
    names = {
        str(name)
        for dim in graph.subjects(QK, QUANTITYKIND.MolarEnergy)
        for name in graph.objects(dim, FF.quantity)
    }
    assert names == {"excess_molar_enthalpy", "molar_enthalpy_of_solution"}


def test_an_unmapped_quantity_gets_no_qudt_triple_and_no_made_up_iri(doc):
    graph = to_graph(_with_output_quantity(doc, "ph", "10.0000/ph"))
    dims = list(graph.subjects(FF.quantity, Literal("ph")))
    assert dims
    assert not any((dim, QK, None) in graph for dim in dims)
    assert not [t for t in graph if any(str(x).startswith("file:") for x in t)]


def test_two_documents_do_not_merge_their_nodes(doc):
    """identity.py's ids are relative to the document; the export puts them
    under the document's base, so dataset_1 of A is not dataset_1 of B."""
    graph = to_graph(_with_output_quantity(doc, "density", "10.0000/a"))
    graph += to_graph(_with_output_quantity(doc, "density", "10.0000/b"))
    datasets = set(graph.subjects(RDF.type, FF.DataSet))
    assert len(datasets) == 2 * len(doc["dataset"])


def test_units_link_to_qudt_without_losing_their_own_node(doc):
    graph = to_graph(doc)
    skos = URIRef("http://www.w3.org/2004/02/skos/core#exactMatch")
    units = set(graph.subjects(RDF.type, FF.UnitDefinition))
    assert units and all(str(u).startswith(NAMESPACE) for u in units)
    assert URIRef("http://qudt.org/vocab/unit/KiloGM-PER-M3") in set(graph.objects(None, skos))


def test_qudt_apply_is_the_lossless_export(doc):
    assert qudt.apply(doc) == to_jsonld(doc)
    assert qudt.context()["quantity"] == {"@id": "fairfluids:quantity"}
