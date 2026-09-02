from pathlib import Path

import pytest
from neo4j.exceptions import Neo4jError

from fairfluids_neo4j.cypher import WORKED_QUERY
from fairfluids_neo4j.driver import Neo4jConfig, Neo4jConnection
from fairfluids_neo4j.loader import Neo4jLoader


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

    try:
        with Neo4jConnection(config) as connection:
            loader = Neo4jLoader(config, connection)
            first = loader.load(document)
            second = loader.load(document)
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
    except Neo4jError:
        raise

    assert [row["T_K"] for row in rows] == [280.0, 290.0, 300.0]
    assert [row["eta"] for row in rows] == pytest.approx([1.0, 1.2, 1.1])
    assert {row["method"] for row in rows} == {"Integration viscometer"}
