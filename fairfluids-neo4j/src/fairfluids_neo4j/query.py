"""Python query API over the FAIRFluids graph.

Consumers get tidy DataFrames without writing Cypher. Column labels follow
``viz.to_dataframe`` (``quantity [ucum]``, ``mole_fraction(compound)``) so
existing plotting works on the result.
"""

from __future__ import annotations

import re
from statistics import NormalDist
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

    def resolve_compounds(self, compounds: Sequence[str]) -> list[dict[str, str]]:
        """Map names, InChIKeys or CAS numbers to one graph compound each.

        Returns ``[{"query", "inchikey", "name"}]`` in the order asked. A name
        that matches no compound, or several different InChIKeys, raises: a
        mixture query must not silently pick one of two candidates.
        """

        resolved = []
        for name in compounds:
            rows = self.connection.query(
                f"""
                MATCH (c:Compound) WHERE {_compound_match("c")}
                RETURN DISTINCT c.inchikey AS inchikey, c.commonName AS name
                """,
                {"compound": name},
            )
            keys = {row["inchikey"] for row in rows if row["inchikey"]}
            if not keys:
                raise LookupError(f"no compound in the graph matches {name!r}")
            if len(keys) > 1:
                raise LookupError(
                    f"{name!r} matches {len(keys)} compounds ({sorted(keys)}); "
                    "pass an InChIKey"
                )
            key = keys.pop()
            label = next((r["name"] for r in rows if r["inchikey"] == key and r["name"]), name)
            resolved.append({"query": name, "inchikey": key, "name": label})
        return resolved

    def mixture_table(
        self,
        property: str,
        compounds: Sequence[str],
        *,
        include_unreviewed: bool = False,
        max_pressure_kpa: float | None = 200.0,
        phases: Sequence[str] | None = ("liquid",),
    ) -> pd.DataFrame:
        """Every point of *property* measured in a sub-system of *compounds*.

        *phases*: keep only values whose column describes one of these phases
        (``Dimension.phase``, projection v5). A value of unknown phase (a
        document loaded before v5, or one that does not say) is kept and
        counted in ``attrs["unknown_phase"]``. ``None`` keeps every phase.

        One row per DataPoint with temperature, the property, its standard
        uncertainty and one ``mole_fraction(<name>)`` column per requested
        compound, in the order given. Pure components and binaries of a
        ternary come along, with the absent members at 0, so a model over the
        whole composition space sees its edges and corners.

        A composition is completed only when that is safe: a single missing
        member is ``1 - Σ`` unless the series says its composition is
        ``under_determined``. Rows that cannot be completed are dropped and
        counted in ``frame.attrs["dropped"]``. ``frame.attrs["components"]``
        lists the mole-fraction columns.
        """

        if len(compounds) < 1:
            raise ValueError("compounds must not be empty")
        resolved = self.resolve_compounds(compounds)
        review_clause = (
            ""
            if include_unreviewed
            else "AND coalesce(doc.reviewStatus, 'unreviewed') <> 'unreviewed'"
        )
        query = f"""
        MATCH (sys:System)-[:HAS_COMPONENT]->(c:Compound)
        WITH sys, collect(DISTINCT c.inchikey) AS members
        WHERE all(k IN members WHERE k IN $keys)
        MATCH (doc:Document)-[:HAS_DATASET]->(ds:DataSet)-[:OF_SYSTEM]->(sys)
        WHERE coalesce(doc.loadState, 'complete') = 'complete' {review_clause}
        MATCH (ds)-[:HAS_SERIES]->(s:Series)-[:HAS_POINT]->(dp:DataPoint)
              -[:MEASURED]->(v:PropValue {{quantity: $quantity}})
        OPTIONAL MATCH (v)-[:EFFECTIVE_METHOD]->(m:Method)
        RETURN members,
               [(ds)-[:USES_STATE_SPACE]->(:StateSpace)-[:HAS_OUTPUT_DIM]->
                    (dim:Dimension {{dimensionId: v.dimensionId}}) | dim.phase][0] AS phase,
               [(dp)-[:AT]->(t:StateValue {{quantity: 'temperature'}}) | [t.value, t.ucum]] AS T,
               [(dp)-[:AT]->(p:StateValue {{quantity: 'pressure'}}) | [p.value, p.ucum]] AS p,
               [(dp)-[:AT]->(x:StateValue {{quantity: 'mole_fraction'}})
                    -[:OF_COMPOUND]->(xc:Compound) | {{key: xc.inchikey, x: x.value}}] AS fractions,
               [(s)-[h:HAS_COMPOSITION]->() | h.closure] AS closures,
               v.value AS value, v.ucum AS ucum,
               v.uncertainty AS uncertainty,
               v.uncertaintyLower AS uncertaintyLower,
               v.uncertaintyUpper AS uncertaintyUpper,
               v.uncertaintyType AS uncertaintyType,
               v.coverageProbability AS coverageProbability,
               v.coverageFactor AS coverageFactor,
               doc.documentId AS documentID, doc.doi AS doi,
               doc.reviewStatus AS reviewStatus,
               ds.datasetId AS datasetID, s.seriesId AS seriesID,
               dp.datapointId AS datapointID,
               coalesce(m.name, m.type) AS method
        ORDER BY documentID, datasetID, seriesID, datapointID
        """
        raw = self.connection.query(
            query,
            {"keys": [c["inchikey"] for c in resolved], "quantity": property.strip().lower()},
        )
        return assemble_mixture_rows(
            raw, resolved, property.strip().lower(), max_pressure_kpa=max_pressure_kpa,
            phases=phases,
        )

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


#: A composition may miss Σ = 1 by this much before the row is dropped; the
#: same order as the projection's rounding tolerance for printed fractions.
_MIXTURE_SUM_TOLERANCE = 0.02


def _coverage_factor(row: dict[str, Any]) -> float:
    """Divisor turning a stored uncertainty into a standard uncertainty."""

    if row.get("coverageFactor"):
        return float(row["coverageFactor"])
    probability = row.get("coverageProbability")
    if probability and 0 < probability < 1:
        return NormalDist().inv_cdf((1 + float(probability)) / 2)
    return 1.0


def _standard_uncertainty(row: dict[str, Any]) -> float | None:
    if row.get("uncertainty") is not None:
        half_width = float(row["uncertainty"])
    elif row.get("uncertaintyLower") is not None and row.get("uncertaintyUpper") is not None:
        half_width = (float(row["uncertaintyLower"]) + float(row["uncertaintyUpper"])) / 2
    else:
        return None
    return abs(half_width) / _coverage_factor(row)


def _first_value(pairs: list, expected_unit: str) -> float | None:
    """The first ``[value, ucum]`` pair, refusing a unit the graph should not hold."""

    for value, ucum in pairs or []:
        if value is None:
            continue
        if ucum not in (None, "", expected_unit):
            raise ValueError(f"expected {expected_unit}, the graph holds {ucum!r}")
        return float(value)
    return None


def assemble_mixture_rows(
    raw: Sequence[dict[str, Any]],
    resolved: Sequence[dict[str, str]],
    quantity: str,
    *,
    max_pressure_kpa: float | None = 200.0,
    phases: Sequence[str] | None = ("liquid",),
) -> pd.DataFrame:
    """Turn :meth:`GraphQuery.mixture_table` records into the tidy frame.

    Separate from the query so the composition rules can be tested without a
    database.
    """

    from collections import Counter

    keys = [c["inchikey"] for c in resolved]
    columns = [f"mole_fraction({c['name']})" for c in resolved]
    dropped: Counter[str] = Counter()
    wanted = None if phases is None else {p.lower() for p in phases}
    unknown_phase = 0
    rows = []
    prop_label = None
    for item in raw:
        if item.get("value") is None:
            dropped["no_value"] += 1
            continue
        phase = item.get("phase")
        if phase is None:
            unknown_phase += 1
        elif wanted is not None and str(phase).lower() not in wanted:
            dropped[f"phase:{phase}"] += 1
            continue
        temperature = _first_value(item.get("T"), "K")
        if temperature is None:
            dropped["no_temperature"] += 1
            continue
        pressure = _first_value(item.get("p"), "kPa")
        if max_pressure_kpa is not None and pressure is not None and pressure > max_pressure_kpa:
            dropped["pressure"] += 1
            continue

        members = set(item.get("members") or [])
        given = {f["key"]: float(f["x"]) for f in item.get("fractions") or []
                 if f.get("key") in members and f.get("x") is not None}
        missing = members - set(given)
        if len(members) == 1:
            fractions = {next(iter(members)): 1.0}
        elif not missing:
            fractions = given
        elif len(missing) == 1 and "under_determined" not in (item.get("closures") or []):
            rest = 1.0 - sum(given.values())
            if rest < -_MIXTURE_SUM_TOLERANCE:
                dropped["sum_exceeds_one"] += 1
                continue
            fractions = {**given, next(iter(missing)): max(rest, 0.0)}
        else:
            dropped["incomplete_composition"] += 1
            continue
        if abs(sum(fractions.values()) - 1.0) > _MIXTURE_SUM_TOLERANCE:
            dropped["sum_not_one"] += 1
            continue

        prop_label = prop_label or _col_name(quantity, item.get("ucum"))
        if _col_name(quantity, item.get("ucum")) != prop_label:
            raise ValueError(
                f"{quantity} arrives in two units ({prop_label}, {item.get('ucum')}); "
                "the graph should hold one canonical unit"
            )
        row = {
            "temperature [K]": temperature,
            "pressure [kPa]": pressure,
            "phase": phase,
            prop_label: float(item["value"]),
            f"{prop_label} ±": _standard_uncertainty(item),
        }
        row.update({col: fractions.get(key, 0.0) for col, key in zip(columns, keys, strict=True)})
        row.update({
            "system": "+".join(c["name"] for c, k in zip(resolved, keys, strict=True) if k in members),
            "documentID": item.get("documentID"),
            "doi": item.get("doi"),
            "reviewStatus": item.get("reviewStatus"),
            "datasetID": item.get("datasetID"),
            "seriesID": item.get("seriesID"),
            "datapointID": item.get("datapointID"),
            "method": item.get("method"),
        })
        rows.append(row)

    frame = pd.DataFrame(rows)
    frame.attrs["components"] = columns
    frame.attrs["property"] = prop_label
    frame.attrs["dropped"] = dict(dropped)
    frame.attrs["unknown_phase"] = unknown_phase
    return frame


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


__all__ = ["GraphQuery", "assemble_mixture_rows"]
