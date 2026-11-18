from pathlib import Path

import pytest
from fairfluids_neo4j.cypher import WORKED_QUERY
from fairfluids_neo4j.driver import Neo4jConfig, Neo4jConnection
from fairfluids_neo4j.loader import Neo4jLoader
from fairfluids_neo4j.query import GraphQuery
from fairfluids_neo4j.review import ReviewGateError
from test_projection import _composed_document

pytestmark = pytest.mark.integration


def integration_document() -> dict:
    return {
        "documentID": "fairfluids-neo4j-integration-test",
        "version": "3.1",
        "compound": [
            {
                "compoundID": "xy",
                "standardInChIKey": "INTEGRATIONTEST-NEOFOURJXX-X",
                "commonName": "Fluid XY",
                "molecularWeight": 100.0,
            }
        ],
        "system": [
            {
                "systemID": "xy",
                "component": [{"compoundID": "xy"}],
            }
        ],
        "method": [
            {
                "methodID": "viscometer",
                "type": "experimental",
                "name": "Integration viscometer",
            }
        ],
        "stateSpace": [
            {
                "stateSpaceID": "tp-viscosity",
                "inputDimension": [
                    {
                        "dimensionID": "T",
                        "axisIndex": 0,
                        "quantity": "temperature",
                        "unit": {"ucumCode": "K"},
                    },
                    {
                        "dimensionID": "P",
                        "axisIndex": 1,
                        "quantity": "pressure",
                        "unit": {"ucumCode": "bar"},
                    },
                ],
                "outputDimension": [
                    {
                        "dimensionID": "eta",
                        "axisIndex": 0,
                        "quantity": "viscosity",
                        "unit": {"ucumCode": "mPa.s"},
                    }
                ],
            }
        ],
        "dataset": [
            {
                "datasetID": "viscosity",
                "systemID": "xy",
                "stateSpaceID": "tp-viscosity",
                "methodID": "viscometer",
                "series": [
                    {
                        "seriesID": "isobar",
                        "condition": [
                            {
                                "conditionID": "p-fixed",
                                "dimensionID": "P",
                                "quantity": "pressure",
                                "value": 1.0,
                                "unit": {"ucumCode": "bar"},
                            }
                        ],
                        "datapoint": [
                            {
                                "datapointID": "i-280",
                                "inputValue": [{"dimensionID": "T", "value": 280.0}],
                                "outputValue": [
                                    {"dimensionID": "eta", "value": 1000.0}
                                ],
                            },
                            {
                                "datapointID": "i-300",
                                "inputValue": [{"dimensionID": "T", "value": 300.0}],
                                "outputValue": [
                                    {"dimensionID": "eta", "value": 1100.0}
                                ],
                            },
                        ],
                    },
                    {
                        "seriesID": "isotherm",
                        "condition": [
                            {
                                "conditionID": "t-fixed",
                                "dimensionID": "T",
                                "quantity": "temperature",
                                "value": 290.0,
                                "unit": {"ucumCode": "K"},
                            }
                        ],
                        "datapoint": [
                            {
                                "datapointID": "t-1bar",
                                "inputValue": [{"dimensionID": "P", "value": 1.0}],
                                "outputValue": [
                                    {"dimensionID": "eta", "value": 1200.0}
                                ],
                            },
                            {
                                "datapointID": "t-2bar",
                                "inputValue": [{"dimensionID": "P", "value": 2.0}],
                                "outputValue": [
                                    {"dimensionID": "eta", "value": 1300.0}
                                ],
                            },
                        ],
                    },
                ],
            }
        ],
    }


def _config_or_skip() -> Neo4jConfig:
    env_file = Path(__file__).parents[1] / ".env"
    try:
        config = Neo4jConfig.from_env(env_file if env_file.exists() else None)
        with Neo4jConnection(config) as connection:
            connection.verify_connectivity()
        return config
    except Exception as exc:
        pytest.skip(f"Neo4j integration instance is unavailable: {exc}")


def test_idempotent_load_and_worked_query():
    config = _config_or_skip()
    document = integration_document()

    with Neo4jConnection(config) as connection:
        loader = Neo4jLoader(config, connection)
        try:
            first = loader.load(document, include_unreviewed=True)
            second = loader.load(document, include_unreviewed=True)
            assert first.system_keys == second.system_keys

            counts = connection.query(
                """
                MATCH (:Document {documentId: $docId})-[:HAS_DATASET]->(ds:DataSet)
                      -[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(dp:DataPoint)
                OPTIONAL MATCH (dp)-[:AT]->(sv:StateValue)
                OPTIONAL MATCH (dp)-[:MEASURED]->(pv:PropValue)
                RETURN count(DISTINCT dp) AS points,
                       count(DISTINCT sv) AS states,
                       count(DISTINCT pv) AS properties
                """,
                {"docId": document["documentID"]},
            )[0]
            assert counts == {"points": 4, "states": 8, "properties": 4}

            rows = connection.query(
                WORKED_QUERY,
                {"xy": first.system_keys["xy"]},
            )
        finally:
            # The suite runs against a live instance that holds a real corpus,
            # so each test takes its own documents back out again.
            loader.unload(document["documentID"])

    assert [row["T_K"] for row in rows] == [280.0, 290.0, 300.0]
    assert [row["eta"] for row in rows] == pytest.approx([1.0, 1.2, 1.1])
    assert {row["method"] for row in rows} == {"Integration viscometer"}


def test_review_gate_blocks_unreviewed_documents():
    config = _config_or_skip()
    with Neo4jLoader(config) as loader:
        with pytest.raises(ReviewGateError):
            loader.load(integration_document())


def test_reload_of_a_changed_document_drops_removed_points():
    config = _config_or_skip()
    document = integration_document()
    document["curation"] = {"reviewStatus": "auto_validated"}
    with Neo4jConnection(config) as connection:
        loader = Neo4jLoader(config, connection)
        try:
            loader.load(document)
            document["dataset"][0]["series"][1]["datapoint"] = [
                document["dataset"][0]["series"][1]["datapoint"][0]
            ]
            loader.load(document)
            counts = connection.query(
                """
                MATCH (:Document {documentId: $docId})-[:HAS_DATASET]->(:DataSet)
                      -[:HAS_SERIES]->(:Series)-[:HAS_POINT]->(dp:DataPoint)
                RETURN count(DISTINCT dp) AS points
                """,
                {"docId": document["documentID"]},
            )[0]
            assert counts == {"points": 3}
        finally:
            loader.unload(document["documentID"])


def test_fluid_identity_and_property_table_across_two_documents():
    config = _config_or_skip()
    first = _composed_document("paper-a", 0.30)
    second = _composed_document("paper-b", 0.30004)
    # The instance under test may already hold a corpus, so the queries below
    # are restricted to this test's own documents and the loads are undone.
    loaded = {"paper-a", "paper-b"}

    def covers_loaded(documents: list[str] | None) -> bool:
        return loaded <= set(documents or [])

    with Neo4jConnection(config) as connection:
        loader = Neo4jLoader(config, connection)
        try:
            loader.load(first)
            loader.load(second)
            fluids = connection.query(
                """
                MATCH (f:FluidIdentity)<-[:OF_FLUID]-(dp:DataPoint)
                MATCH (dp)<-[:HAS_POINT]-(:Series)<-[:HAS_SERIES]-(:DataSet)
                      <-[:HAS_DATASET]-(doc:Document)
                WHERE doc.documentId IN $documents
                WITH f, collect(DISTINCT doc.documentId) AS documents
                WHERE size(documents) = 2
                RETURN f.fluidKey AS fluidKey, documents
                """,
                {"documents": sorted(loaded)},
            )
            assert len(fluids) == 1
            assert set(fluids[0]["documents"]) == loaded

            query = GraphQuery(config, connection)
            table = query.property_table("viscosity", against="temperature")
            assert not table.empty
            mine = table[table["documentID"].isin(loaded)].dropna(
                axis="columns", how="all"
            )
            assert len(mine) == 2
            visc_col = [col for col in mine.columns if col.startswith("viscosity")][0]
            temp_col = [col for col in mine.columns if col.startswith("temperature")][0]
            assert set(mine["documentID"]) == loaded
            assert set(mine["doi"]) == {"10.example/paper-a", "10.example/paper-b"}
            assert set(mine["reviewStatus"]) == {"auto_validated"}
            assert mine[visc_col].tolist() == pytest.approx([0.0015, 0.0015])
            assert mine[temp_col].tolist() == pytest.approx([298.15, 298.15])

            systems = query.find_systems(["glycerol", "water"])
            shared = systems[systems["documents"].apply(covers_loaded)]
            assert len(shared) == 1
            sources = query.sources(system=shared.iloc[0]["systemKey"])
            assert loaded <= set(sources["documentID"])
            cross = query.fluids(min_documents=2)
            assert len(cross[cross["documents"].apply(covers_loaded)]) == 1

            cookbook_fluids = connection.query(
                """
                MATCH (f:FluidIdentity)<-[:OF_FLUID]-(:DataPoint)
                      <-[:HAS_POINT]-(:Series)<-[:HAS_SERIES]-(:DataSet)
                      <-[:HAS_DATASET]-(doc:Document)
                WHERE doc.documentId IN $documents
                WITH f, collect(DISTINCT doc.documentId) AS documents
                WHERE size(documents) > 1
                RETURN f.fluidKey AS fluid, documents
                """,
                {"documents": sorted(loaded)},
            )
            assert len(cookbook_fluids) == 1
            cookbook_review = connection.query(
                """
                MATCH (doc:Document)-[:HAS_DATASET]->(:DataSet)-[:HAS_SERIES]->(:Series)
                      -[:HAS_POINT]->(:DataPoint)-[:MEASURED]->(v:PropValue)
                WHERE doc.documentId IN $documents
                  AND doc.reviewStatus IN ['auto_validated', 'human_reviewed', 'published']
                RETURN doc.reviewStatus AS status, v.quantity AS property, count(*) AS n
                """,
                {"documents": sorted(loaded)},
            )
            assert {row["status"] for row in cookbook_review} == {"auto_validated"}
        finally:
            for document_id in sorted(loaded):
                loader.unload(document_id)


def test_v33_document_loads_with_its_composition_and_derivation():
    """Smoke load of a v3.3 document: the declared-and-bound composition axes
    reach the graph as :AT edges, and the hoisted Derivation keeps one node
    with an edge from the column, the point and the single value."""
    from test_projection_v33 import v33_document

    config = _config_or_skip()
    document = v33_document("v33-integration-test")
    document["curation"] = {"reviewStatus": "auto_validated"}
    with Neo4jConnection(config) as connection:
        loader = Neo4jLoader(config, connection)
        loader.load(document)

        counts = connection.query(
            """
            MATCH (:Document {documentId: $docId})-[:HAS_DATASET]->(:DataSet)
                  -[:HAS_SERIES]->(s:Series)-[:HAS_POINT]->(dp:DataPoint)
            OPTIONAL MATCH (dp)-[:AT]->(sv:StateValue {quantity: 'mole_fraction'})
            OPTIONAL MATCH (s)-[comp:HAS_COMPOSITION]->(:Compound)
            RETURN count(DISTINCT dp) AS points,
                   count(DISTINCT sv) AS fractions,
                   count(DISTINCT comp) AS compositionEdges
            """,
            {"docId": document["documentID"]},
        )[0]
        assert counts == {"points": 2, "fractions": 4, "compositionEdges": 4}

        derivation = connection.query(
            """
            MATCH (doc:Document {documentId: $docId})
                  -[:DECLARES_DERIVATION]->(d:Derivation)
            OPTIONAL MATCH (dim:Dimension)-[:DERIVED_BY]->(d)
            OPTIONAL MATCH (dp:DataPoint)-[:DERIVED_BY]->(d)
            OPTIONAL MATCH (pv:PropValue)-[:DERIVED_BY]->(d)
            RETURN d.derivationId AS derivationId,
                   d.sourceDimension AS sourceDimension,
                   collect(DISTINCT dim.dimensionId) AS dimensions,
                   collect(DISTINCT dp.datapointId) AS datapoints,
                   collect(DISTINCT pv.dimensionId) AS values
            """,
            {"docId": document["documentID"]},
        )
        assert len(derivation) == 1
        row = derivation[0]
        assert row["derivationId"] == "der-excess"
        assert row["sourceDimension"] == ["eta"]
        assert row["dimensions"] == ["eta"]
        assert row["datapoints"] == ["p1"]
        assert row["values"] == ["eta"]

        basis = connection.query(
            """
            MATCH (d:Dimension {docId: $docId, dimensionId: 'eta'})
            RETURN d.molarBasis AS molarBasis
            """,
            {"docId": document["documentID"]},
        )[0]["molarBasis"]
        assert "stoichiometricCoefficient" in basis

        # Unloading owns the hoisted Derivation too, so nothing is orphaned.
        loader.unload(document["documentID"])
        assert connection.query(
            "MATCH (d:Derivation {docId: $docId}) RETURN count(d) AS n",
            {"docId": document["documentID"]},
        )[0] == {"n": 0}
