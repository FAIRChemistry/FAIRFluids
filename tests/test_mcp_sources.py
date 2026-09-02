"""A paper is often two files: the article and its supporting information.

The article carries the citation, the compounds and the methods; the SI usually
carries the measurement tables. They belong in one workspace — one citation, one
set of compounds — but must stay distinguishable, because "which file did this
number come from" is what an auditor asks.

Most of these tests are about what the pipeline *refuses*: registering a second
file used to overwrite the first in place while leaving its mappings behind, so
a mapping written for the article's Table 1 came to describe the SI's Table S1.
Right cells, wrong name — and the numeric round trip cannot see it, because the
values really are in a parsed cell.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fairfluids.mcp import pipeline as p
from fairfluids.mcp.checks import check_round_trip, check_sources
from fairfluids.mcp.workspace import Workspace
from fixtures_mineru import content_list, si_content_list

WS = "jced_two_files"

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

VISCOSITY_SPEC = json.loads(json.dumps(DENSITY_SPEC))
VISCOSITY_SPEC["reshape"]["value_column"] = "viscosity"
del VISCOSITY_SPEC["columns"]["density"]
VISCOSITY_SPEC["columns"]["viscosity"] = {
    "role": "output", "quantity": "viscosity", "unit": "mPa.s",
}


@pytest.fixture
def both(tmp_path):
    """A workspace with the article and its supporting information registered."""
    root = tmp_path / "ws"
    p.register_parsed(str(content_list(tmp_path / "paper.json")), name=WS, root=root)
    p.register_parsed(
        str(si_content_list(tmp_path / "si.json")),
        name=WS, source="si", label="supporting information", root=root,
    )
    return root


# ---------------------------------------------------------------------------
# Refusing to guess
# ---------------------------------------------------------------------------


def test_a_second_file_without_a_source_id_is_refused(tmp_path):
    root = tmp_path / "ws"
    p.register_parsed(str(content_list(tmp_path / "paper.json")), name=WS, root=root)

    result = p.register_parsed(str(si_content_list(tmp_path / "si.json")), name=WS, root=root)

    assert "already has source" in result["error"]
    assert result["sources"] == ["paper"]
    # and nothing was touched
    ws = Workspace.open(WS, root=root)
    assert ws.source_ids() == ["paper"]
    assert "Karl Fischer" in ws.markdown("paper")


def test_re_registering_a_source_needs_replace(both):
    result = p.register_parsed("/dev/null", name=WS, source="si", root=both)
    assert "already registered" in result["error"]


def test_replacing_a_source_drops_its_mappings(both, tmp_path):
    # A mapping names the columns of one specific parsed table. After a re-parse
    # those columns may have moved, so the mapping must not survive silently.
    p.map_table(WS, "si_t1", VISCOSITY_SPEC, root=both)
    assert Workspace.open(WS, root=both).mapped_tables() == ["si_t1"]

    result = p.register_parsed(
        str(si_content_list(tmp_path / "si2.json")),
        name=WS, source="si", replace=True, root=both,
    )
    assert result["replaced"]["mappings"] == ["si_t1"]
    assert Workspace.open(WS, root=both).mapped_tables() == []


def test_re_parsing_the_article_does_not_demote_it(both, tmp_path):
    """Order decides which file is primary, and the primary names the document.

    Found on a real paper: re-parsing the article moved it to the end of the
    list, so the supporting information became primary and the document-level
    sourceHash silently became the SI's.
    """
    ws = Workspace.open(WS, root=both)
    article_hash = ws.get_source("paper").sha256

    p.register_parsed(
        str(content_list(tmp_path / "paper2.json")),
        name=WS, source="paper", replace=True, root=both,
    )

    ws = Workspace.open(WS, root=both)
    assert ws.source_ids() == ["paper", "si"]
    assert ws.primary_source().source_id == "paper"
    assert ws.get_source("paper").sha256 == article_hash


def test_the_articles_mapping_is_untouched_by_registering_the_si(tmp_path):
    """The regression this whole layout exists to prevent."""
    root = tmp_path / "ws"
    p.register_parsed(str(content_list(tmp_path / "paper.json")), name=WS, root=root)
    p.map_table(WS, "paper_t1", DENSITY_SPEC, root=root)
    p.register_parsed(
        str(si_content_list(tmp_path / "si.json")), name=WS, source="si", root=root
    )

    ws = Workspace.open(WS, root=root)
    # the article's table still holds densities, not the SI's viscosities
    assert ws.table_csv_path("paper_t1").read_text().splitlines()[1] == "293.15,1.1902,1.1703"
    assert ws.table_csv_path("si_t1").read_text().splitlines()[1] == "293.15,376.2,412.8"
    assert ws.mapped_tables() == ["paper_t1"]


def test_a_dangling_mapping_is_caught_by_the_source_check(both):
    p.map_table(WS, "si_t1", VISCOSITY_SPEC, root=both)
    ws = Workspace.open(WS, root=both)
    assert check_sources(ws).passed

    # Drop the SI but leave its mapping behind, as an interrupted edit might.
    ws.drop_source("si")
    ws.write_mapping("si_t1", "columns: {}")

    result = check_sources(ws)
    assert not result.passed
    assert "si" in result.findings[0]["issue"]


# ---------------------------------------------------------------------------
# Two files, one document
# ---------------------------------------------------------------------------


def test_table_ids_are_namespaced_by_source(both):
    tables = p.list_tables(WS, root=both)["tables"]
    assert [t["table_id"] for t in tables] == ["paper_t1", "si_t1"]
    assert [t["source"] for t in tables] == ["paper", "si"]


def test_listing_can_be_narrowed_to_one_file(both):
    tables = p.list_tables(WS, source="si", root=both)["tables"]
    assert [t["table_id"] for t in tables] == ["si_t1"]


def test_a_tables_context_comes_from_its_own_file(both):
    described = p.describe_table(WS, "si_t1", root=both)
    assert described["source"] == "si"
    # the rheometer is described in the SI, the densimeter in the article
    assert "MCR 302" in described["context"]
    assert "DMA 4500" not in described["context"]


def test_a_quote_records_which_file_states_it(both):
    article = p.register_extraction(
        WS, "method", {"type": "experimental", "name": "Anton Paar DMA 4500 M"},
        "Densities were measured with an Anton Paar DMA 4500 M vibrating-tube densimeter",
        root=both,
    )
    si = p.register_extraction(
        WS, "method", {"type": "experimental", "name": "Anton Paar MCR 302"},
        "Viscosities were determined with an Anton Paar MCR 302 rotational rheometer",
        root=both,
    )
    assert article["source"] == "paper"
    assert si["source"] == "si"


def test_restricting_the_search_to_the_wrong_file_refuses(both):
    result = p.register_extraction(
        WS, "method", {"type": "experimental", "name": "Anton Paar MCR 302"},
        "Viscosities were determined with an Anton Paar MCR 302 rotational rheometer",
        source="paper", root=both,
    )
    assert result["stored"] is False
    assert result["searched"] == ["paper"]


def test_find_in_source_names_the_file_of_each_hit(both):
    hits = p.find_in_source(WS, "Anton Paar", root=both)["hits"]
    assert {h["source"] for h in hits} == {"paper", "si"}


def test_measurements_from_both_files_land_in_one_document(both):
    p.map_table(WS, "paper_t1", DENSITY_SPEC, root=both)
    p.map_table(WS, "si_t1", VISCOSITY_SPEC, root=both)
    for kind, payload, quote in (
        ("citation", {"doi": "10.1021/acs.jced.6b00001"},
         "DOI: 10.1021/acs.jced.6b00001"),
        ("compound", {"compoundID": "chcl", "commonName": "Choline chloride"},
         "Choline chloride (ChCl, mass fraction purity 0.98)"),
        ("compound", {"compoundID": "glycerol", "commonName": "Glycerol"},
         "and glycerol (0.995) were purchased from Sigma-Aldrich"),
        ("method", {"type": "experimental", "name": "Anton Paar DMA 4500 M"},
         "Densities were measured with an Anton Paar DMA 4500 M vibrating-tube densimeter"),
    ):
        assert p.register_extraction(WS, kind, payload, quote, root=both)["stored"]

    result = p.build_document(WS, root=both)
    assert result["checks_passed"], result["checks"]
    assert result["n_datapoints"] == 12  # 6 densities + 6 viscosities

    from fairfluids import viz

    doc = json.loads(Path(result["document"]).read_text())
    df = viz.to_dataframe(doc)
    assert sorted(df["density [g/cm3]"].dropna().tolist()) == [
        1.1581, 1.1642, 1.1703, 1.178, 1.1841, 1.1902
    ]
    assert sorted(df["viscosity [mPa.s]"].dropna().tolist()) == [
        115.7, 128.3, 198.4, 221.5, 376.2, 412.8
    ]


def test_each_dataset_records_the_file_its_numbers_came_from(both):
    p.map_table(WS, "paper_t1", DENSITY_SPEC, root=both)
    p.map_table(WS, "si_t1", VISCOSITY_SPEC, root=both)
    doc = json.loads(Path(p.build_document(WS, root=both)["document"]).read_text())

    by_id = {ds["datasetID"]: ds["curation"] for ds in doc["dataset"]}
    hashes = {k: v["sourceHash"] for k, v in by_id.items()}
    assert len(set(hashes.values())) == 2, "the two files must not share a hash"

    paper = next(v for k, v in by_id.items() if k.startswith("paper_"))
    si = next(v for k, v in by_id.items() if k.startswith("si_"))
    assert "paper" in paper["description"]
    assert "supporting information" in si["description"]

    ws = Workspace.open(WS, root=both)
    assert doc["curation"]["sourceHash"] == ws.get_source("paper").sha256
    assert "2 source(s)" in doc["curation"]["description"]


def test_the_round_trip_covers_the_cells_of_both_files(both):
    p.map_table(WS, "paper_t1", DENSITY_SPEC, root=both)
    p.map_table(WS, "si_t1", VISCOSITY_SPEC, root=both)
    p.build_document(WS, root=both)

    ws = Workspace.open(WS, root=both)
    doc = json.loads(ws.document_path.read_text())
    assert check_round_trip(ws, doc).passed

    si_dataset = next(ds for ds in doc["dataset"] if ds["datasetID"].startswith("si_"))
    si_dataset["series"][0]["datapoint"][0]["outputValue"][0]["value"] = 9.9999
    assert not check_round_trip(ws, doc).passed


# ---------------------------------------------------------------------------
# Status and cleanup
# ---------------------------------------------------------------------------


def test_status_points_at_the_file_nothing_was_mapped_from(both):
    p.map_table(WS, "paper_t1", DENSITY_SPEC, root=both)
    todo = p.workspace_status(WS, root=both)["todo"]
    assert any("'si' has 1 table(s), none mapped" in t for t in todo)


def test_dropping_a_source_reports_what_it_orphans(both):
    p.register_extraction(
        WS, "method", {"type": "experimental", "name": "Anton Paar MCR 302"},
        "Viscosities were determined with an Anton Paar MCR 302 rotational rheometer",
        root=both,
    )
    result = p.drop_source(WS, "si", root=both)
    assert result["sources"] == ["paper"]
    assert result["orphaned_fragments"] == ["method_1"]


def test_an_orphaned_fragment_fails_anchor_verification(both):
    from fairfluids.mcp.checks import check_anchors

    p.register_extraction(
        WS, "method", {"type": "experimental", "name": "Anton Paar MCR 302"},
        "Viscosities were determined with an Anton Paar MCR 302 rotational rheometer",
        root=both,
    )
    ws = Workspace.open(WS, root=both)
    assert check_anchors(ws).passed

    ws.drop_source("si")
    result = check_anchors(ws)
    assert not result.passed
    assert "no longer registered" in result.findings[0]["issue"]
