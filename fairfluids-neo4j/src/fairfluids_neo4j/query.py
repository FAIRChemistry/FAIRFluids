"""Python query API over the FAIRFluids graph.

Consumers get tidy DataFrames without writing Cypher. Column labels follow
``viz.to_dataframe`` (``quantity [ucum]``, ``mole_fraction(compound)``) so
existing plotting works on the result.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from .driver import Neo4jConfig, Neo4jConnection

try:
    import pandas as pd
except ImportError as exc:  # pragma: no cover - optional until query is used
    raise ImportError(
        "fairfluids_neo4j.query needs pandas. Install with: pip install pandas"
    ) from exc


_AGAINST_RE = re.compile(
    r"^(?P<quantity>[a-z_]+)(?:\((?P<applies>[^)]+)\))?$",
    re.IGNORECASE,
)


def _col_name(quantity: str, unit: str | None, applies_to: str | None = None) -> str:
    label = quantity
    if applies_to:
        label = f"{quantity}({applies_to})"
    if unit and unit not in {"", "1"}:
        return f"{label} [{unit}]"
    return label


def _parse_against(against: str) -> tuple[str, str | None]:
    match = _AGAINST_RE.match(against.strip())
    if not match:
        raise ValueError(
            f"against must look like 'temperature' or 'mole_fraction(water)', "
            f"got {against!r}"
        )
    return match.group("quantity").lower(), match.group("applies")


def _compound_match(alias: str = "c") -> str:
    return (
        f"toLower({alias}.commonName) = toLower($compound) OR "
        f"toLower(coalesce({alias}.iupacName, '')) = toLower($compound) OR "
        f"{alias}.inchikey = toUpper($compound) OR "
        f"coalesce({alias}.cas, '') = $compound"
    )


class GraphQuery:
    """Read-side API over a running Neo4j projection."""

    def __init__(
        self,
        config: Neo4jConfig | None = None,
        connection: Neo4jConnection | None = None,
    ):
        self.config = config or Neo4jConfig.from_env()
        self._connection = connection
        self._owns_connection = connection is None

    def __enter__(self) -> "GraphQuery":
        if self._connection is None:
            self._connection = Neo4jConnection(self.config)
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def connection(self) -> Neo4jConnection:
        if self._connection is None:
            self._connection = Neo4jConnection(self.config)
        return self._connection

    def close(self) -> None:
        if self._connection is not None and self._owns_connection:
            self._connection.close()
            self._connection = None

    def find_systems(
        self,
        compounds: Sequence[str],
        *,
        require_all: bool = True,
    ) -> pd.DataFrame:
        """Systems whose membership covers *compounds* (names, InChIKeys or CAS)."""

        if not compounds:
            raise ValueError("compounds must not be empty")

        predicate = "ALL" if require_all else "ANY"
        query = f"""
        MATCH (sys:System)
        WHERE {predicate}(name IN $compounds WHERE EXISTS {{
          MATCH (sys)-[:HAS_COMPONENT]->(c:Compound)
          WHERE toLower(c.commonName) = toLower(name)
             OR toLower(coalesce(c.iupacName, '')) = toLower(name)
             OR c.inchikey = toUpper(name)
             OR coalesce(c.cas, '') = name
        }})
        OPTIONAL MATCH (sys)-[:HAS_COMPONENT]->(all:Compound)
        OPTIONAL MATCH (sys)<-[:OF_SYSTEM]-(:DataSet)-[:HAS_SERIES]->
                       (:Series)-[:HAS_POINT]->(dp:DataPoint)
        OPTIONAL MATCH (doc:Document)-[:DECLARES_SYSTEM]->(sys)
        WITH sys, collect(DISTINCT all) AS members,
             count(DISTINCT dp) AS nPoints,
             collect(DISTINCT doc.documentId) AS documents
        RETURN sys.systemKey AS systemKey,
               sys.name AS name,
               [m IN members | coalesce(m.commonName, m.inchikey, m.fallbackKey)]
                 AS compounds,
               nPoints,
               documents
        ORDER BY name, systemKey
        """
        return pd.DataFrame(
            self.connection.query(query, {"compounds": list(compounds)})
        )

    def property_table(
        self,
        property: str,
        *,
        system: str | None = None,
        against: str = "temperature",
        units: dict[str, str] | None = None,
        include_unreviewed: bool = False,
    ) -> pd.DataFrame:
        """Tidy table of one property against one state axis, with provenance."""

        quantity = property.strip().lower()
        against_q, applies = _parse_against(against)
        params: dict[str, Any] = {
            "quantity": quantity,
            "against": against_q,
            "applies": applies,
            "system": system,
        }

        review_clause = (
            ""
            if include_unreviewed
            else "AND coalesce(doc.reviewStatus, 'unreviewed') <> 'unreviewed'"
        )
        system_clause = (
            "AND (sys.systemKey = $system OR sys.name = $system "
            "OR doc.documentId = $system)"
            if system
            else ""
        )

        if against_q == "mole_fraction" and applies:
            against_match = f"""
            MATCH (dp)-[:AT]->(x:StateValue {{quantity: 'mole_fraction'}})
                  -[:OF_COMPOUND]->(xc:Compound)
            WHERE {_compound_match("xc").replace("$compound", "$applies")}
            WITH dp, v, m, sys, ds, s, doc, x AS againstVal, xc
            """
            against_return = (
                "againstVal.value AS against_value, againstVal.ucum AS against_ucum, "
                "coalesce(xc.commonName, $applies) AS against_applies"
            )
        else:
            against_match = """
            MATCH (dp)-[:AT]->(againstVal:StateValue {quantity: $against})
            WITH dp, v, m, sys, ds, s, doc, againstVal
            """
            against_return = (
                "againstVal.value AS against_value, againstVal.ucum AS against_ucum, "
                "againstVal.appliesTo AS against_applies"
            )

        query = f"""
        MATCH (doc:Document)-[:HAS_DATASET]->(ds:DataSet)-[:OF_SYSTEM]->(sys:System)
        MATCH (ds)-[:HAS_SERIES]->(s:Series)-[:HAS_POINT]->(dp:DataPoint)
              -[:MEASURED]->(v:PropValue {{quantity: $quantity}})
        WHERE true {review_clause} {system_clause}
        OPTIONAL MATCH (v)-[:EFFECTIVE_METHOD]->(m:Method)
        {against_match}
        RETURN v.value AS value,
               v.ucum AS ucum,
               {against_return},
               doc.documentId AS documentID,
               doc.doi AS doi,
               doc.reviewStatus AS reviewStatus,
               ds.datasetId AS datasetID,
               s.seriesId AS seriesID,
               sys.systemKey AS systemID,
               sys.name AS system,
               dp.datapointId AS datapointID,
               coalesce(m.name, m.type) AS method
        ORDER BY documentID, datasetID, seriesID, against_value
        """
        raw = self.connection.query(query, params)
        if not raw:
            return pd.DataFrame()

        rows = []
        for item in raw:
            against_label = _col_name(
                against_q,
                item.get("against_ucum"),
                item.get("against_applies") if against_q == "mole_fraction" else None,
            )
            prop_label = _col_name(quantity, item.get("ucum"))
            rows.append(
                {
                    prop_label: item["value"],
                    against_label: item["against_value"],
                    "documentID": item["documentID"],
                    "doi": item["doi"],
                    "reviewStatus": item["reviewStatus"],
                    "datasetID": item["datasetID"],
                    "seriesID": item["seriesID"],
                    "systemID": item["systemID"],
                    "system": item["system"],
                    "datapointID": item["datapointID"],
                    "method": item["method"],
                }
            )
        frame = pd.DataFrame(rows)
        if units:
            frame = _convert_columns(frame, units)
        return frame

    def sources(self, system: str | None = None) -> pd.DataFrame:
        """Citations covering a system (or the whole store)."""

        clause = (
            "AND (sys.systemKey = $system OR sys.name = $system)" if system else ""
        )
        query = f"""
        MATCH (doc:Document)-[:DECLARES_SYSTEM]->(sys:System)
        WHERE true {clause}
        OPTIONAL MATCH (sys)<-[:OF_SYSTEM]-(:DataSet)-[:HAS_SERIES]->
                       (:Series)-[:HAS_POINT]->(dp:DataPoint)
        WITH doc, sys, count(DISTINCT dp) AS nPoints
        RETURN DISTINCT
               doc.documentId AS documentID,
               doc.doi AS doi,
               doc.title AS title,
               doc.publicationYear AS publicationYear,
               doc.reviewStatus AS reviewStatus,
               sys.systemKey AS systemKey,
               sys.name AS system,
               nPoints
        ORDER BY doi, documentID
        """
        return pd.DataFrame(self.connection.query(query, {"system": system}))

    def fluids(
        self,
        *,
        compounds: Sequence[str] | None = None,
        min_documents: int = 1,
    ) -> pd.DataFrame:
        """Fluid-identity nodes, optionally those seen in more than one paper."""

        compound_clause = ""
        params: dict[str, Any] = {"minDocuments": min_documents}
        if compounds:
            matches = []
            for index, name in enumerate(compounds):
                key = f"c{index}"
                matches.append(
                    f"MATCH (f)-[:HAS_COMPOSITION]->(x{index}:Compound) "
                    f"WHERE {_compound_match(f'x{index}').replace('$compound', f'${key}')}"
                )
                params[key] = name
            compound_clause = " ".join(matches)
        query = f"""
        MATCH (f:FluidIdentity)
        {compound_clause}
        OPTIONAL MATCH (doc:Document)-[:HAS_DATASET]->(:DataSet)-[:HAS_SERIES]->
                       (:Series)-[:OF_FLUID]->(f)
        WITH f, collect(DISTINCT doc.documentId) AS documents
        WHERE size(documents) >= $minDocuments
        OPTIONAL MATCH (f)-[hc:HAS_COMPOSITION]->(c:Compound)
        WITH f, documents,
             collect({{compound: coalesce(c.commonName, c.inchikey),
                       x: hc.fraction}}) AS composition
        RETURN f.fluidKey AS fluidKey,
               f.systemKey AS systemKey,
               f.phase AS phase,
               f.compositionSignature AS compositionSignature,
               composition,
               documents,
               size(documents) AS nDocuments
        ORDER BY nDocuments DESC, fluidKey
        """
        return pd.DataFrame(self.connection.query(query, params))


def _convert_columns(frame: "pd.DataFrame", units: dict[str, str]) -> "pd.DataFrame":
    """Convert columns with ``fairfluids.viz.convert_units``.

    Only called when the caller asked for units. Without ``fairfluids`` that
    request cannot be honoured, and returning the frame unconverted — what this
    used to do — hands back numbers in a unit the caller did not ask for.
    """
    try:
        from fairfluids.viz import convert_units
    except ImportError as exc:
        raise ImportError(
            "unit conversion needs fairfluids (pip install 'fairfluids-neo4j[ff2]')"
        ) from exc
    return convert_units(frame, units)


__all__ = ["GraphQuery"]
