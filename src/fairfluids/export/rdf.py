"""Lossless JSON-LD / RDF export of a FAIRFluids document.

A FAIRFluids document is JSON-LD only in form. Read as RDF as it is written,
it yields a single triple (the root's ``@type``): the generated ``@context``
defines only the attributes with a ``Term:`` annotation and the identifier
fields, so a JSON-LD processor drops ``compound``, ``stateSpace``,
``dataset`` — and everything under them. This module writes the same
document so that every value survives, with its meaning:

* **Every attribute gets an IRI.** ``@vocab`` is the schema namespace, so
  ``value`` becomes ``fairfluids:value``; the ``Term:`` annotations of the
  spec (``schema:name``, ``qudt:ucumCode`` …) still win.
* **Node IRIs are per document.** :mod:`fairfluids.core.identity` mints
  addresses relative to the document (``fairfluids:DataSet/dataset_1``);
  here they are put under the document's own base IRI, so two documents in
  one graph do not merge their ``dataset_1``.
* **References point at their node.** ``"compoundID": "water"`` on a
  Component becomes the IRI of the Compound ``water`` of the same document;
  a ``dimensionID`` is resolved in the state space of the enclosing dataset.
  An object's *own* identifier stays a literal. A reference that resolves to
  nothing stays a literal too — it never becomes a made-up IRI.
* **The quantity keeps its exact meaning.** ``fairfluids:quantity`` holds
  the spec's QuantityKind value (``"excess_molar_enthalpy"``);
  ``qudt:hasQuantityKind`` adds the QUDT kind where the crosswalk has one —
  which for 26 kinds is a broader concept (``MolarEnergy``), see
  :data:`fairfluids.semantics.qudt.APPROXIMATE`. Unmapped kinds get no QUDT
  triple at all.
* **Units and compounds link out without being replaced:** a UnitDefinition
  keeps its own IRI and gains ``skos:exactMatch`` to its QUDT unit; a
  Compound gains ``schema:sameAs`` to its PubChem record.

``to_jsonld`` is stdlib-only; ``to_graph`` / ``to_rdf`` need rdflib (the
``[semantics]`` extra).
"""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any, Optional
from urllib.parse import quote

from fairfluids.core.identity import ID_SCOPES, IDENTIFIER_FIELDS, PREFIX, assign_ids
from fairfluids.semantics import qudt

__all__ = ["NAMESPACE", "document_base", "to_jsonld", "to_graph", "to_rdf"]


def _schema_namespace() -> str:
    from fairfluids.core.lib import FAIRFluidsDocument

    ctx = FAIRFluidsDocument.model_fields["ld_context"].default_factory()
    return ctx[PREFIX]


#: The schema's own namespace, as the generated ``@context`` declares it.
NAMESPACE: str = _schema_namespace()

#: Reference field -> the class whose identifier it names.
_TARGET: dict[str, str] = {
    **{field: cls for cls, (field, _) in ID_SCOPES.items() if cls != "CompositionEntry"},
    "documentID": "FAIRFluidsDocument",
    "appliesTo": "Compound",
    "phaseOf": "Compound",
    "observedPhaseOf": "Compound",
    "appliesToSeries": "Series",
    "sourceDatapoint": "DataPoint",
    "sourceSeries": "Series",
    "sourceDimension": "Dimension",
    "sourceFittedModel": "FittedModel",
}

#: Quantity fields: the FAIRFluids value stays, the QUDT kind is added.
_QUANTITY_FIELDS = ("quantity", "fittedQuantity")

# Keys this module adds to nodes, and the context entries that give them (and
# the fields whose generated meaning changes here) their IRIs.
_QK, _UNIT_LINK, _SAME_AS = "qudtQuantityKind", "qudtUnit", "pubChem"
_CONTEXT: dict[str, Any] = {
    "skos": "http://www.w3.org/2004/02/skos/core#",
    # The generated context declares "unit" (and "quantitykind") as QUDT
    # prefixes, which also makes them terms: the attribute "unit" became the
    # predicate <http://qudt.org/vocab/unit/>. Every QUDT IRI this module
    # writes is expanded, so the attribute takes the name back.
    "unit": {"@id": f"{PREFIX}:unit"},
    "quantitykind": {"@id": f"{PREFIX}:quantitykind"},
    "quantity": {"@id": f"{PREFIX}:quantity"},
    "fittedQuantity": {"@id": f"{PREFIX}:fittedQuantity"},
    _QK: {"@id": "qudt:hasQuantityKind", "@type": "@id"},
    _UNIT_LINK: {"@id": "skos:exactMatch", "@type": "@id"},
    _SAME_AS: {"@id": "schema:sameAs", "@type": "@id"},
}


def _as_dict(doc: Any) -> dict:
    """A dumped document with deterministic ``@id``s and ``@type`` on every node."""
    from fairfluids.core.lib import FAIRFluidsDocument

    if isinstance(doc, FAIRFluidsDocument):
        model = doc.model_copy(deep=True)
    else:
        model = FAIRFluidsDocument.model_validate(deepcopy(doc))
    model = assign_ids(model)
    return json.loads(model.model_dump_json(by_alias=True, exclude_none=True))


def document_base(doc: dict) -> str:
    """The default base IRI of a document's nodes: the schema namespace, then
    ``document/`` and the percent-encoded documentID."""
    return f"{NAMESPACE}document/{quote(str(doc.get('documentID', 'unnamed')), safe='')}/"


def _class(node: dict) -> Optional[str]:
    types = node.get("@type")
    for term in [types] if isinstance(types, str) else types or []:
        if isinstance(term, str) and term.startswith(f"{PREFIX}:"):
            return term.split(":", 1)[1]
    return None


def _walk(node: Any, visit, scope: Optional[str] = None) -> None:
    """Call ``visit(node, state_space_scope)`` on every typed node, depth first.
    The scope is the stateSpaceID in effect: a StateSpace's own, or the one a
    DataSet names."""
    if isinstance(node, list):
        for item in node:
            _walk(item, visit, scope)
        return
    if not isinstance(node, dict):
        return
    cls = _class(node)
    if cls == "StateSpace":
        scope = node.get("stateSpaceID", scope)
    elif cls == "DataSet":
        scope = node.get("stateSpaceID", scope)
    if cls is not None:
        visit(node, cls, scope)
    for key, value in node.items():
        if key != "@context":
            _walk(value, visit, scope)


def to_jsonld(doc: Any, *, base: Optional[str] = None) -> dict:
    """The document as self-contained, lossless JSON-LD (one root ``@context``).

    *doc* is a document model or its dict. *base* is the IRI the document's
    nodes are placed under (default :func:`document_base`); it should end in
    ``/`` or ``#``.
    """
    data = _as_dict(doc)
    base = base or document_base(data)
    data = qudt._hoist_context(data)

    # 1. Own identifiers: put each node under the base, index it for lookup.
    index: dict[tuple[str, str], list[tuple[Optional[str], str]]] = {}

    def place(node: dict, cls: str, scope: Optional[str]) -> None:
        ld_id = node.get("@id")
        if isinstance(ld_id, str) and ld_id.startswith(f"{PREFIX}:"):
            node["@id"] = base + ld_id.split(":", 1)[1]
        id_field = IDENTIFIER_FIELDS.get(cls)
        if id_field and isinstance(node.get(id_field), str) and _TARGET.get(id_field) == cls:
            index.setdefault((cls, node[id_field]), []).append((scope, node["@id"]))

    _walk(data, place)

    def resolve(target: str, value: str, scope: Optional[str]) -> Any:
        hits = index.get((target, value), [])
        if target == "Dimension" and len(hits) > 1:
            hits = [h for h in hits if h[0] == scope]
        return hits[0][1] if len(hits) == 1 else {"@value": value}

    # 2. References, quantities, unit and compound links.
    def link(node: dict, cls: str, scope: Optional[str]) -> None:
        for key in list(node):
            target = _TARGET.get(key)
            if target is None:
                continue
            value = node[key]
            if target == cls and IDENTIFIER_FIELDS.get(cls) == key:
                node[key] = {"@value": value}  # an object's own identifier
            elif isinstance(value, str):
                node[key] = resolve(target, value, scope)
            elif isinstance(value, list):
                node[key] = [resolve(target, v, scope) if isinstance(v, str) else v for v in value]
        for key in _QUANTITY_FIELDS:
            value = node.get(key)
            if isinstance(value, str):
                iri = qudt.quantity_iri(value, expanded=True)
                if iri is not None:
                    node[_QK] = iri
        if cls == "UnitDefinition" and isinstance(node.get("ucumCode"), str):
            iri = qudt.unit_iri(node["ucumCode"], expanded=True)
            if iri is not None:
                node[_UNIT_LINK] = iri
        if cls == "Compound" and node.get("pubChemID"):
            node[_SAME_AS] = f"https://pubchem.ncbi.nlm.nih.gov/compound/{node['pubChemID']}"

    _walk(data, link)

    ctx = dict(data.get("@context") or {})
    ctx.update(qudt.PREFIXES)
    ctx.update(_CONTEXT)
    ctx["@vocab"] = NAMESPACE
    data["@context"] = ctx
    return data


def to_graph(doc: Any, *, base: Optional[str] = None):
    """The document as an :class:`rdflib.Graph` (needs rdflib)."""
    from rdflib import Graph

    return Graph().parse(data=json.dumps(to_jsonld(doc, base=base)), format="json-ld")


def to_rdf(doc: Any, *, base: Optional[str] = None, format: str = "turtle") -> str:
    """The document serialised as RDF (``turtle``, ``nt``, ``xml`` …; needs rdflib)."""
    return to_graph(doc, base=base).serialize(format=format)
