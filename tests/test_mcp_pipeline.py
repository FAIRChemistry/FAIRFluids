"""The PDF-extraction workflow, end to end, without MinerU or an LLM.

Driven through :mod:`fairfluids.mcp.pipeline` against a stand-in MinerU content
list, so the whole path — parse, map, register facts, assemble, check — is
exercised deterministically. The tests are mostly about what the pipeline
*refuses* to do.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fairfluids.mcp import pipeline as p
from fairfluids.mcp.checks import check_round_trip
from fairfluids.mcp.workspace import Workspace
from fixtures_mineru import content_list

WS = "jced_demo"

# What the model has to work out from the header — the values stay in the cells.
DENSITY_SPEC = {
    "reshape": {
        "id_columns": ["T / K"],
        "value_column": "density",
        "columns": {
            "x1 = 0.25": {"mole_fraction(chcl)": 0.25, "mole_fraction(glycerol)": 0.75},
            "x1 = 0.20": {"mole_fraction(chcl)": 0.20, "mole_fraction(glycerol)": 0.80},
        },
    },
    "columns": {
        "T / K": {"role": "input", "quantity": "temperature", "unit": "K"},
        "density": {"role": "output", "quantity": "density", "unit": "g/cm3"},
        "mole_fraction(chcl)": {
            "role": "composition", "quantity": "mole_fraction", "compound": "chcl",
        },
        "mole_fraction(glycerol)": {
            "role": "composition", "quantity": "mole_fraction", "compound": "glycerol",
        },
    },
}

FACTS = [
    ("citation",
     {"doi": "10.1021/acs.jced.6b00001", "title": "Density of choline chloride/glycerol "
      "deep eutectic solvents", "publicationYear": "2026", "pubName": "J. Chem. Eng. Data",
      "authors": ["A. B. Mustermann", "C. D. Beispiel"]},
     "J. Chem. Eng. Data, 2026, 71, 1234-1240. DOI: 10.1021/acs.jced.6b00001"),
    ("compound", {"compoundID": "chcl", "commonName": "Choline chloride", "casNumber": "67-48-1"},
     "Choline chloride (ChCl, mass fraction purity 0.98)"),
    ("compound", {"compoundID": "glycerol", "commonName": "Glycerol", "casNumber": "56-81-5"},
     "and glycerol (0.995) were purchased from Sigma-Aldrich"),
    ("method", {"type": "experimental", "name": "Anton Paar DMA 4500 M"},
     "Densities were measured with an Anton Paar DMA 4500 M vibrating-tube densimeter"),
    ("preparation", {"method": "gravimetric mixing", "atmosphere": "N2"},
     "Mixtures were prepared gravimetrically in a nitrogen-filled glovebox"),
    ("purity", {"compoundID": "chcl", "value": 98.0, "basis": "mass_fraction",
                "supplier": "Sigma-Aldrich"},
     "Choline chloride (ChCl, mass fraction purity 0.98)"),
]


@pytest.fixture
def parsed(tmp_path):
    """A workspace with the paper parsed, nothing mapped or extracted yet."""
    cl = content_list(tmp_path / "content_list.json")
    result = p.register_parsed(str(cl), name=WS, root=tmp_path / "ws")
    assert result["n_tables"] == 1
    return tmp_path / "ws"


@pytest.fixture
def mapped(parsed):
    assert "error" not in p.map_table(WS, "paper_t1", DENSITY_SPEC, root=parsed)
    return parsed


@pytest.fixture
def extracted(mapped):
    for kind, payload, quote in FACTS:
        result = p.register_extraction(
            WS, kind, payload, quote, extractor="test", confidence=0.9, root=mapped
        )
        assert result.get("stored"), result
    return mapped


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def test_parsing_produces_markdown_and_one_csv_per_table(parsed):
    ws = Workspace.open(WS, root=parsed)
    assert "Karl Fischer" in ws.markdown("paper")
    csv = ws.table_csv_path("paper_t1")
    assert csv.exists()
    assert csv.read_text().splitlines()[0] == "T / K,x1 = 0.25,x1 = 0.20"


def test_describe_table_shows_the_surrounding_text(parsed):
    described = p.describe_table(WS, "paper_t1", root=parsed)
    assert described["header"] == ["T / K", "x1 = 0.25", "x1 = 0.20"]
    assert "Densities were measured" in described["context"]


def test_status_lists_what_is_missing(parsed):
    todo = p.workspace_status(WS, root=parsed)["todo"]
    assert any("none mapped" in t for t in todo)
    assert any("citation" in t for t in todo)


# ---------------------------------------------------------------------------
# Mapping — a wide publication table
# ---------------------------------------------------------------------------


def test_a_wide_table_becomes_one_series_per_mixture(mapped):
    result = p.map_table(WS, "paper_t1", DENSITY_SPEC, root=mapped)
    assert result["n_series"] == 2
    assert result["n_datapoints"] == 6


def test_a_broken_mapping_is_refused_and_not_stored(parsed):
    spec = json.loads(json.dumps(DENSITY_SPEC))
    spec["columns"]["density"]["quantity"] = "not_a_quantity"
    result = p.map_table(WS, "paper_t1", spec, root=parsed)
    assert "error" in result
    assert not Workspace.open(WS, root=parsed).mapped_tables()


def test_a_mapping_may_name_compounds_before_they_are_described(parsed):
    # compound identity arrives as fragments later; the two steps are independent
    assert "error" not in p.map_table(WS, "paper_t1", DENSITY_SPEC, root=parsed)


# ---------------------------------------------------------------------------
# Facts must be anchored
# ---------------------------------------------------------------------------


def test_a_fact_supported_by_the_text_is_stored(mapped):
    result = p.register_extraction(
        WS, "method", {"type": "experimental", "name": "Anton Paar DMA 4500 M"},
        "Densities were measured with an Anton Paar DMA 4500 M vibrating-tube densimeter",
        root=mapped,
    )
    assert result["stored"] and result["anchor"]["verified"]


def test_a_fact_the_paper_does_not_state_is_refused(mapped):
    result = p.register_extraction(
        WS, "method", {"type": "experimental", "name": "Rudolph Research AutoViscometer"},
        "Viscosities were measured with a Rudolph Research AutoViscometer",
        root=mapped,
    )
    assert result["stored"] is False
    assert not list(Workspace.open(WS, root=mapped).fragments())


def test_a_quote_with_an_altered_number_is_refused(mapped):
    result = p.register_extraction(
        WS, "purity", {"compoundID": "chcl", "value": 88.0},
        "Choline chloride (ChCl, mass fraction purity 0.88)",
        root=mapped,
    )
    assert result["stored"] is False
    assert "numbers do not match" in result["reason"]


def test_a_malformed_payload_names_the_problem(mapped):
    result = p.register_extraction(
        WS, "compound", {"compoundID": "chcl", "melting_point": 575}, "Choline chloride",
        root=mapped,
    )
    assert "error" in result and "compound payload" in result["error"]


def test_an_unknown_fact_kind_lists_the_valid_ones(mapped):
    result = p.register_extraction(WS, "spectrum", {}, "some quote", root=mapped)
    assert "unknown fragment kind" in result["error"]


def test_find_in_source_helps_copy_a_quote_exactly(mapped):
    hits = p.find_in_source(WS, "Karl Fischer titration", root=mapped)
    assert hits["n_hits"] == 1
    assert "0.05 wt" in hits["hits"][0]["excerpt"]


# ---------------------------------------------------------------------------
# Second pass
# ---------------------------------------------------------------------------


def test_disagreement_excludes_a_fact_but_keeps_the_record(extracted):
    fragments = p.list_fragments(WS, kind="method", root=extracted)["fragments"]
    fid = fragments[0]["fragmentID"]
    result = p.verify_extraction(WS, fid, agrees=False, note="instrument is not stated",
                                 root=extracted)
    assert result["review"] == "rejected"

    assert Workspace.open(WS, root=extracted).get_fragment(fid) is not None
    doc = p.build_document(WS, root=extracted)
    assert doc["n_datapoints"] == 6
    assert not json.loads(Path(doc["document"]).read_text()).get("method")


def test_verifying_every_fact_promotes_the_review_status(extracted):
    for fragment in p.list_fragments(WS, root=extracted)["fragments"]:
        p.verify_extraction(WS, fragment["fragmentID"], agrees=True, root=extracted)
    assert p.build_document(WS, root=extracted)["reviewStatus"] == "human_reviewed"


def test_an_unverified_document_stays_unreviewed(extracted):
    assert p.build_document(WS, root=extracted)["reviewStatus"] == "unreviewed"


# ---------------------------------------------------------------------------
# Assembly and the check suite
# ---------------------------------------------------------------------------


def test_the_assembled_document_passes_every_check(extracted):
    result = p.build_document(WS, root=extracted)
    assert result["checks_passed"], result["checks"]
    assert result["n_datapoints"] == 6
    assert result["n_compounds"] == 2


def test_the_document_carries_the_facts_and_their_provenance(extracted):
    p.build_document(WS, root=extracted)
    doc = json.loads(Path(Workspace.open(WS, root=extracted).document_path).read_text())

    assert doc["citation"]["doi"] == "10.1021/acs.jced.6b00001"
    assert doc["citation"]["author"][0]["familyName"] == "Mustermann"
    assert doc["method"][0]["name"] == "Anton Paar DMA 4500 M"
    assert {c["compoundID"] for c in doc["compound"]} == {"chcl", "glycerol"}

    series = doc["dataset"][0]["series"][0]
    assert series["preparation"]["atmosphere"] == "N2"
    assert series["preparation"]["componentPurity"][0]["compoundID"] == "chcl"

    curation = doc["curation"]
    assert curation["extractionMethod"] == "llm_extracted"
    assert curation["sourceHash"] is None or isinstance(curation["sourceHash"], str)


def test_the_values_are_the_ones_in_the_table(extracted):
    from fairfluids import viz

    p.build_document(WS, root=extracted)
    doc = json.loads(Path(Workspace.open(WS, root=extracted).document_path).read_text())
    df = viz.to_dataframe(doc)

    assert sorted(df["density [g/cm3]"].tolist()) == [
        1.1581, 1.1642, 1.1703, 1.178, 1.1841, 1.1902
    ]
    assert sorted(set(df["temperature [K]"].tolist())) == [293.15, 303.15, 313.15]
    assert sorted(set(df["mole_fraction(chcl)"].tolist())) == [0.20, 0.25]


def test_a_fabricated_value_is_caught_by_the_round_trip(extracted):
    p.build_document(WS, root=extracted)
    ws = Workspace.open(WS, root=extracted)
    doc = json.loads(ws.document_path.read_text())
    doc["dataset"][0]["series"][0]["datapoint"][0]["outputValue"][0]["value"] = 9.9999

    result = check_round_trip(ws, doc)
    assert not result.passed
    assert result.findings[0]["value"] == 9.9999


def test_a_mistyped_header_reading_is_caught(parsed):
    # The one place a number is typed into a mapping is the reshape: it says
    # what "x1 = 0.25" means. A wrong reading has to be caught somewhere.
    from fairfluids.mcp.checks import check_declared_values

    spec = json.loads(json.dumps(DENSITY_SPEC))
    spec["reshape"]["columns"]["x1 = 0.25"] = {
        "mole_fraction(chcl)": 0.35,  # the header says 0.25
        "mole_fraction(glycerol)": 0.65,
    }
    p.map_table(WS, "paper_t1", spec, root=parsed)
    result = check_declared_values(Workspace.open(WS, root=parsed), {})
    assert not result.passed
    assert "0.35" in result.findings[0]["issue"]


def test_building_without_a_mapping_says_so(parsed):
    assert "no table has been mapped" in p.build_document(WS, root=parsed)["error"]


# ---------------------------------------------------------------------------
# Compound identity
# ---------------------------------------------------------------------------


def test_a_fabricated_cas_number_is_caught():
    from fairfluids.mcp.checks import check_identity

    good = check_identity({"compound": [{"compoundID": "chcl", "casNumber": "67-48-1"}]})
    assert good.passed

    bad = check_identity({"compound": [{"compoundID": "chcl", "casNumber": "67-48-2"}]})
    assert not bad.passed and "check digit" in bad.findings[0]["issue"]


def test_a_malformed_inchikey_is_caught():
    from fairfluids.mcp.checks import check_identity

    result = check_identity(
        {"compound": [{"compoundID": "water", "standardInChIKey": "NOT-A-KEY"}]}
    )
    assert not result.passed and "malformed" in result.findings[0]["issue"]


def test_a_molecular_weight_that_contradicts_the_formula_is_caught():
    from fairfluids.mcp.checks import check_identity

    result = check_identity(
        {"compound": [{"compoundID": "water", "molecularFormula": "H2O",
                       "molecularWeight": 55.0}]}
    )
    assert not result.passed and "disagrees" in result.findings[0]["issue"]


# ---------------------------------------------------------------------------
# The server surface
# ---------------------------------------------------------------------------


def test_the_server_exposes_every_pipeline_step():
    """The tool surface must import against the installed `mcp` package.

    `FastMCP` was renamed to `MCPServer` in mcp 2.0, and `mcp>=1.2` resolves to
    2.x — so the server raised ImportError while every other test passed. The
    tests drove the pipeline directly and never touched the tool layer.
    """
    import asyncio

    pytest.importorskip("mcp")
    from fairfluids.mcp.server import mcp

    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert {
        "ingest_pdf", "register_parsed", "list_sources", "drop_source",
        "list_tables", "describe_table", "read_source", "find_in_source",
        "map_table", "list_mappings", "clear_mapping",
        "register_extraction", "list_fragments", "drop_fragment",
        "verify_extraction", "build_document", "workspace_status",
    } == names
