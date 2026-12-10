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


def test_the_dropped_page_furniture_is_kept_once(tmp_path):
    """Found on a real paper: the DOI is parsed, then thrown away.

    MinerU peels the running head, the footer and the page footnotes off the
    body. That is where a paper says what it *is* — DOI, journal, year, volume
    — so dropping them left every citation fragment with nothing to anchor to.
    They repeat on every page, so one copy is kept.
    """
    from fixtures_mineru import furnished_content_list

    root = tmp_path / "ws"
    p.register_parsed(str(furnished_content_list(tmp_path / "cl.json")), name=WS, root=root)
    text = Workspace.open(WS, root=root).markdown("paper")

    assert text.count("doi.org/10.1021/acs.jced.6b00001") == 1
    assert "J. Chem. Eng. Data 2026, 71, 1234-1240 (1 of 7)" in text
    assert "Institute of Technical Chemistry" in text


def test_the_reference_list_and_figure_captions_survive(tmp_path):
    """A `list` block keeps its text in `list_items`, so it was dropped whole."""
    from fixtures_mineru import furnished_content_list

    root = tmp_path / "ws"
    p.register_parsed(str(furnished_content_list(tmp_path / "cl.json")), name=WS, root=root)
    text = Workspace.open(WS, root=root).markdown("paper")

    assert "Chem. Soc. Rev. 2012, 41, 7108-7146" in text
    assert "Figure 1. Density against temperature" in text


def test_a_citation_can_be_anchored_in_the_furniture(tmp_path):
    from fixtures_mineru import furnished_content_list

    root = tmp_path / "ws"
    p.register_parsed(str(furnished_content_list(tmp_path / "cl.json")), name=WS, root=root)

    result = p.register_extraction(
        WS, "citation",
        {"doi": "10.1021/acs.jced.6b00001", "pubName": "J. Chem. Eng. Data",
         "publicationYear": "2026", "volume": "71"},
        "J. Chem. Eng. Data 2026, 71, 1234-1240 (1 of 7)",
        root=root,
    )
    assert result["stored"], result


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


def test_verified_facts_and_passing_checks_reach_auto_validated_only(extracted):
    """The second pass is a model, not a person: verifying every fragment and
    passing the checks earns auto_validated — loadable by the graph's default
    gate — and never human_reviewed, which only a human sets."""
    for fragment in p.list_fragments(WS, root=extracted)["fragments"]:
        p.verify_extraction(WS, fragment["fragmentID"], agrees=True, root=extracted)
    built = p.build_document(WS, root=extracted)
    assert built["checks_passed"]
    assert built["reviewStatus"] == "auto_validated"

    curation = json.loads(Path(built["document"]).read_text())["curation"]
    assert "Checks passed" in curation["description"]
    assert "checks sha256" in curation["description"]


def test_failed_checks_keep_a_verified_document_unreviewed(extracted, monkeypatch):
    for fragment in p.list_fragments(WS, root=extracted)["fragments"]:
        p.verify_extraction(WS, fragment["fragmentID"], agrees=True, root=extracted)
    monkeypatch.setattr(
        p, "run_all", lambda *a, **k: {"passed": False, "checks": []}
    )
    built = p.build_document(WS, root=extracted)
    assert built["reviewStatus"] == "unreviewed"
    curation = json.loads(Path(built["document"]).read_text())["curation"]
    assert "Checks FAILED" in curation["description"]


def test_no_pipeline_path_sets_human_reviewed():
    import inspect

    from fairfluids.mcp import assemble, pipeline

    for module in (assemble, pipeline):
        source = inspect.getsource(module)
        assert '"human_reviewed"' not in source, module.__name__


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


def test_assembling_twice_writes_the_same_bytes(extracted):
    # The per-table documents are renamed and merged after they were serialised,
    # so the assembler re-derives the @ids over the finished document.
    path = Path(Workspace.open(WS, root=extracted).document_path)
    p.build_document(WS, root=extracted)
    first = path.read_text(encoding="utf-8")
    p.build_document(WS, root=extracted)
    assert path.read_text(encoding="utf-8") == first

    doc = json.loads(first)
    assert doc["dataset"][0]["@id"] == "fairfluids:DataSet/paper_t1_dataset_chcl_glycerol"
    assert doc["dataset"][0]["series"][0]["datapoint"][0]["@id"].startswith(
        "fairfluids:DataPoint/paper_t1_dataset_chcl_glycerol/paper_t1_series_1/"
    )


def test_the_document_carries_the_facts_and_their_provenance(extracted):
    p.build_document(WS, root=extracted)
    doc = json.loads(Path(Workspace.open(WS, root=extracted).document_path).read_text())

    assert doc["citation"]["doi"] == "10.1021/acs.jced.6b00001"
    assert doc["citation"]["author"][0]["familyName"] == "Mustermann"
    assert doc["method"][0]["name"] == "Anton Paar DMA 4500 M"
    assert {c["compoundID"] for c in doc["compound"]} == {"chcl", "glycerol"}

    series = doc["dataset"][0]["series"][0]
    sample = next(s for s in doc["sample"] if s["sampleID"] == series["sampleID"])
    assert sample["preparation"]["atmosphere"] == "N2"
    # Purity is the chemical's: a lot under its compound, named by the sample.
    chcl = next(c for c in doc["compound"] if c["compoundID"] == "chcl")
    (lot,) = chcl["lot"]
    assert lot["supplier"] == "Sigma-Aldrich"
    assert lot["step"][0]["purity"] == 98.0
    assert lot["step"][0]["purityBasis"] == "mass_fraction"
    assert sample["preparation"]["sourceLot"] == [lot["lotID"]]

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


def test_the_shared_protocol_fills_around_what_the_table_said(extracted):
    """A table may state how one sample was made; the text states the protocol.

    The text's version is the same sentence for every series, so it must not
    overwrite the more specific line a formulation table gave for one of them.
    """
    from fairfluids.mcp.assemble import _apply_preparation

    doc = {
        "sample": [{"sampleID": "s1", "preparation": {"temperature": 85.0}}],
        "dataset": [{"series": [{"seriesID": "series_1", "sampleID": "s1"}]}],
    }
    _apply_preparation(doc, Workspace.open(WS, root=extracted), [])

    (sample,) = doc["sample"]
    prep = sample["preparation"]
    assert prep["temperature"] == 85.0            # from the table, kept
    assert prep["method"] == "gravimetric mixing"  # from the text, added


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


@pytest.fixture
def pubchem_says(monkeypatch):
    """PubChem's answers for choline chloride, without touching the network."""
    from fairfluids.enrichment import pubchem

    record = {
        "commonName": "Choline Chloride",
        "molecularFormula": "C5H14ClNO",
        "molecularWeight": 139.62,
        "standardInChIKey": "SGMZJAMFUVOLNK-UHFFFAOYSA-M",
    }
    monkeypatch.setattr(
        pubchem, "search_cid_by_name",
        lambda name: 6209 if name.strip().lower() == "choline chloride" else None,
    )
    monkeypatch.setattr(
        pubchem, "fetch_compound_from_pubchem",
        lambda cid: dict(record) if int(cid) == 6209 else {},
    )
    monkeypatch.setattr(
        pubchem, "cas_numbers",
        lambda cid, **kw: ["67-48-1"] if int(cid) == 6209 else [],
    )
    return record


def test_a_cas_number_from_the_wrong_compound_is_caught_online(pubchem_says):
    """The failure the offline checks cannot see.

    ``56-81-5`` is glycerol's, and a perfectly valid number: its check digit is
    right, so nothing local can tell that it was attached to choline chloride.
    """
    from fairfluids.mcp.checks import check_identity

    document = {"compound": [{"compoundID": "chcl", "commonName": "Choline chloride",
                              "casNumber": "56-81-5"}]}

    assert check_identity(document).passed
    online = check_identity(document, online=True)
    assert not online.passed and "not among the registry numbers" in online.findings[0]["issue"]


def test_an_inchikey_is_compared_with_pubchems_own(pubchem_says):
    from fairfluids.mcp.checks import check_identity

    result = check_identity(
        {"compound": [{"compoundID": "chcl", "commonName": "Choline chloride",
                       "standardInChIKey": "PEDCQBHIVMGVHV-UHFFFAOYSA-N"}]},
        online=True,
    )
    assert not result.passed and "standardInChIKey" in result.findings[0]["issue"]


def test_a_correct_compound_passes_and_is_reported_as_confirmed(pubchem_says):
    from fairfluids.mcp.checks import check_identity

    result = check_identity(
        {"compound": [{"compoundID": "chcl", "commonName": "Choline chloride",
                       "casNumber": "67-48-1", "molecularFormula": "C5H14ClNO"}]},
        online=True,
    )
    assert result.passed and "1 confirmed against PubChem" in result.detail


def test_a_compound_pubchem_does_not_know_is_noted_but_does_not_fail(pubchem_says):
    """A paper may describe something PubChem has no record of.

    Treating that as a failure would make the check unusable for exactly the
    novel mixtures this corpus is about.
    """
    from fairfluids.mcp.checks import check_identity

    result = check_identity(
        {"compound": [{"compoundID": "nades", "commonName": "BETCl:GA (1:8)"}]},
        online=True,
    )
    assert result.passed
    assert result.findings[0]["issue"].startswith("not found at PubChem")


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
        "ingest_pdf", "find_pdf", "ingest_doi", "ingest_table_file", "register_parsed",
        "list_sources", "drop_source",
        "mark_source_no_data", "drop_workspace",
        "list_tables", "describe_table", "read_source", "find_in_source",
        "map_table", "list_mappings", "clear_mapping", "copy_mapping",
        "merge_tables",
        "resolve_compound", "fetch_citation",
        "register_extraction", "list_fragments", "drop_fragment",
        "verify_extraction", "build_document", "read_document",
        "workspace_status", "job_status", "cancel_job",
    } == names


# ---------------------------------------------------------------------------
# What the surface looks like to someone who did not build it
# ---------------------------------------------------------------------------


def test_a_missing_file_says_which_machine_looked(tmp_path):
    """The server is local; the agent calling it may not be.

    "PDF not found: /mnt/user-data/uploads/x.pdf" cannot tell a mistyped path
    from a path that is perfectly valid on another machine, and the caller has
    no way to find out which.
    """
    import socket

    result = p.ingest_pdf("/mnt/user-data/uploads/x.pdf", root=tmp_path / "ws")

    assert result["looked_on_host"] == socket.gethostname()
    assert result["working_directory"]
    assert result["parent_exists"] is False
    assert "as that machine sees it" in result["hint"]


def test_the_workspace_list_says_how_far_each_one_got(parsed):
    """Six bare strings cannot answer "which of these is finished"."""
    entry = p.workspace_status(root=parsed)["workspaces"][0]

    assert entry["workspace"] == WS
    assert entry["tables"] == "0/1 mapped"
    assert entry["document_built"] is False
    assert entry["last_touched"]


def test_a_dry_run_writes_nothing(parsed):
    before = p.list_mappings(WS, root=parsed)["mapped"]
    result = p.map_table(WS, "paper_t1", DENSITY_SPEC, commit=False, root=parsed)

    assert result["n_datapoints"] and result["committed"] is False
    assert p.list_mappings(WS, root=parsed)["mapped"] == before


@pytest.fixture
def two_tables(tmp_path):
    """A paper reporting density and viscosity as twin tables — the usual shape."""
    from fixtures_mineru import (
        DENSITY_ROWS,
        VISCOSITY_ROWS,
        table_block,
        text_block,
    )

    blocks = [
        text_block("Density and viscosity of ChCl/glycerol", level=1),
        table_block("Table 1. Densities rho (g cm-3).", DENSITY_ROWS),
        table_block("Table 2. Viscosities eta (mPa s).", VISCOSITY_ROWS),
    ]
    path = tmp_path / "cl.json"
    path.write_text(json.dumps(blocks, indent=1), encoding="utf-8")
    p.register_parsed(str(path), name=WS, root=tmp_path / "ws")
    return tmp_path / "ws"


def test_a_mapping_can_be_reused_on_the_twin_table(two_tables):
    """Density and viscosity as twin tables is the normal shape of such a paper."""
    root = two_tables
    p.map_table(WS, "paper_t1", DENSITY_SPEC, root=root)

    result = p.copy_mapping(
        WS, "paper_t1", "paper_t2",
        changes={"columns": {"density": None,
                             "viscosity": {"role": "output", "quantity": "viscosity",
                                           "unit": "mPa.s"}},
                 "reshape": {"id_columns": ["T / K"], "value_column": "viscosity",
                             "columns": DENSITY_SPEC["reshape"]["columns"]}},
        root=root,
    )

    assert result["copied_from"] == "paper_t1"
    assert result["n_datapoints"] == 6
    assert sorted(p.list_mappings(WS, root=root)["mapped"][i]["table_id"] for i in (0, 1)) == [
        "paper_t1", "paper_t2"
    ]


def test_copying_a_mapping_that_does_not_fit_is_refused(two_tables):
    root = two_tables
    p.map_table(WS, "paper_t1", DENSITY_SPEC, root=root)
    result = p.copy_mapping(
        WS, "paper_t1", "paper_t2",
        changes={"reshape": {"id_columns": ["p / MPa"], "value_column": "density",
                             "columns": DENSITY_SPEC["reshape"]["columns"]}},
        root=root,
    )
    assert "error" in result
    assert p.workspace_status(WS, root=root)["mapped_tables"] == ["paper_t1"]


def test_a_rebuild_says_what_it_changed(extracted):
    parsed = extracted
    first = p.build_document(WS, root=parsed)
    assert first["changed_since_previous_build"] is None

    p.clear_mapping(WS, "paper_t1", root=parsed)
    half = json.loads(json.dumps(DENSITY_SPEC))
    del half["reshape"]["columns"]["x1 = 0.20"]
    p.map_table(WS, "paper_t1", half, root=parsed)

    again = p.build_document(WS, root=parsed)
    moved = again["changed_since_previous_build"]
    assert moved["datapoints"]["delta"] == -3


def test_the_document_can_be_read_back(extracted):
    parsed = extracted
    p.build_document(WS, root=parsed)

    result = p.read_document(WS, root=parsed)
    assert result["document"]["documentID"]
    assert result["checks_passed"] is not None


def test_reading_a_document_that_was_never_built_says_so(parsed):
    assert "no document yet" in p.read_document(WS, root=parsed)["error"]


def test_a_whole_workspace_can_be_dropped(parsed):
    result = p.drop_workspace(WS, root=parsed)
    assert result["dropped"] and not (parsed / WS).exists()


def test_a_long_table_shows_its_last_rows_too(parsed):
    """The endpoint x1 = 1.0000 and the uncertainty footnote are at the foot."""
    result = p.describe_table(WS, "paper_t1", max_rows=2, root=parsed)

    assert result["rows"] and result["last_rows"]
    assert result["last_rows"][-1] == ["313.15", "1.1780", "1.1581"]


# ---------------------------------------------------------------------------
# What a number can be, and how many of them there should be
# ---------------------------------------------------------------------------


def _document_with(quantity: str, unit: str, values: list[float]) -> dict:
    return {
        "stateSpace": [{
            "outputDimension": [
                {"dimensionID": "d", "quantity": quantity, "unit": {"ucumCode": unit}}
            ]
        }],
        "dataset": [{
            "datasetID": "ds",
            "series": [{
                "seriesID": "s1",
                "datapoint": [
                    {"datapointID": f"p{i}", "outputValue": [{"dimensionID": "d", "value": v}]}
                    for i, v in enumerate(values)
                ],
            }],
        }],
    }


def test_a_density_no_liquid_has_is_reported():
    """11.85 g/cm3 is a misplaced decimal, and every other check confirms it."""
    from fairfluids.mcp.checks import check_plausibility

    result = check_plausibility(_document_with("density", "g/cm3", [1.185, 11.85]))
    assert len(result.findings) == 1
    assert "11.85" in result.findings[0]["issue"]


def test_an_implausible_value_does_not_block_the_build():
    """A prior about fluids must not fail a publication, or it gets switched off."""
    from fairfluids.mcp.checks import check_plausibility

    assert check_plausibility(_document_with("density", "g/cm3", [11.85])).passed


def test_a_unit_the_check_cannot_judge_is_skipped_not_converted():
    from fairfluids.mcp.checks import check_plausibility

    result = check_plausibility(_document_with("density", "kg/m3", [1185.0]))
    assert result.findings == [] and "0 value(s)" in result.detail


def test_series_of_one_system_with_different_counts_are_flagged():
    from fairfluids.mcp.checks import check_completeness

    document = {"dataset": [{"datasetID": "ds", "series": [
        {"seriesID": "s1", "datapoint": [{}] * 12},
        {"seriesID": "s2", "datapoint": [{}] * 13},
    ]}]}
    result = check_completeness(document)
    assert result.passed and len(result.findings) == 1


def test_evenly_measured_series_say_nothing():
    from fairfluids.mcp.checks import check_completeness

    document = {"dataset": [{"datasetID": "ds", "series": [
        {"seriesID": "s1", "datapoint": [{}] * 12},
        {"seriesID": "s2", "datapoint": [{}] * 12},
    ]}]}
    assert check_completeness(document).findings == []


def test_grades_of_one_polydisperse_substance_are_not_a_contradiction():
    """PEG 200/400/600 share a CAS and differ only in average molar mass."""
    from fairfluids.mcp.checks import check_identity

    document = {"compound": [
        {"compoundID": "peg200", "casNumber": "25322-68-3", "molecularWeight": 200.0},
        {"compoundID": "peg400", "casNumber": "25322-68-3", "molecularWeight": 400.0},
    ]}
    result = check_identity(document)
    assert result.passed
    assert "distinct grades" in result.findings[0]["issue"]


def test_one_compound_declared_twice_under_one_cas_is_caught():
    from fairfluids.mcp.checks import check_identity

    document = {"compound": [
        {"compoundID": "water", "casNumber": "7732-18-5"},
        {"compoundID": "h2o", "casNumber": "7732-18-5"},
    ]}
    result = check_identity(document)
    assert not result.passed
    assert "nothing to tell them apart" in result.findings[0]["issue"]


def test_an_endpoint_ingested_from_two_tables_is_caught():
    """x1 = 1.0000 is in the mixture table and in the pure-compound table."""
    from fairfluids.mcp.checks import check_duplicates

    point = {"datapointID": "p1",
             "inputValue": [{"dimensionID": "temperature", "value": 293.15}],
             "outputValue": [{"dimensionID": "density", "value": 1.2613}]}
    pure = {"condition": [{"composition": {"entry": [{"compoundID": "gly", "value": 1.0}]}}]}
    document = {"dataset": [
        {"datasetID": "from_mixture_table", "series": [dict(pure, seriesID="s1",
                                                            datapoint=[point])]},
        {"datasetID": "from_pure_table", "series": [dict(pure, seriesID="s9",
                                                         datapoint=[point])]},
    ]}
    result = check_duplicates(document)
    assert not result.passed
    assert result.findings[0]["datapoints"] == ["s1/p1", "s9/p1"]


def test_the_same_value_at_a_different_composition_is_not_a_duplicate():
    from fairfluids.mcp.checks import check_duplicates

    point = {"datapointID": "p1",
             "outputValue": [{"dimensionID": "density", "value": 1.2613}]}
    document = {"dataset": [{"datasetID": "ds", "series": [
        {"seriesID": "s1", "datapoint": [point],
         "condition": [{"composition": {"entry": [{"compoundID": "gly", "value": 1.0}]}}]},
        {"seriesID": "s2", "datapoint": [point],
         "condition": [{"composition": {"entry": [{"compoundID": "chcl", "value": 1.0}]}}]},
    ]}]}
    assert check_duplicates(document).passed


# ---------------------------------------------------------------------------
# A table the page broke into pieces
# ---------------------------------------------------------------------------


@pytest.fixture
def continued(tmp_path):
    """"Table 2" and "Table 2 (continued)", as a long table arrives."""
    from fixtures_mineru import table_block, text_block

    head = [["T / K", "x1 = 0.25"], ["293.15", "1.1902"], ["303.15", "1.1841"]]
    tail = [["T / K", "x1 = 0.25"], ["313.15", "1.1780"], ["323.15", "1.1719"]]
    blocks = [
        text_block("Densities over a long temperature range", level=1),
        table_block("Table 2. Densities rho (g cm-3).", head, page=1),
        table_block("Table 2 (continued )", tail, page=2),
    ]
    path = tmp_path / "cl.json"
    path.write_text(json.dumps(blocks, indent=1), encoding="utf-8")
    p.register_parsed(str(path), name=WS, root=tmp_path / "ws")
    return tmp_path / "ws"


def test_the_pieces_of_one_table_become_one(continued):
    result = p.merge_tables(WS, ["paper_t1", "paper_t2"], root=continued)

    assert result["n_rows"] == 4
    assert result["header"] == ["T / K", "x1 = 0.25"]
    assert result["headers_that_differ"] == []


def test_the_repeated_header_does_not_become_a_row(continued):
    """The continuation's first row is its header again, not a measurement."""
    from fairfluids.ingest.tabular import read_table

    p.merge_tables(WS, ["paper_t1", "paper_t2"], root=continued)
    frame = read_table(Workspace.open(WS, root=continued).table_csv_path("paper_t1_merged"))

    assert frame["T / K"].tolist() == [293.15, 303.15, 313.15, 323.15]


def test_the_pieces_are_kept_as_the_parser_produced_them(continued):
    """The round trip still has to find every value in something parsed."""
    p.merge_tables(WS, ["paper_t1", "paper_t2"], root=continued)
    ids = [t["table_id"] for t in p.list_tables(WS, root=continued)["tables"]]

    assert "paper_t1" in ids and "paper_t2" in ids and "paper_t1_merged" in ids


def test_pieces_of_different_widths_are_refused(tmp_path):
    """Seen on a real review: the same header read as 9, 10, 11 and 12 columns."""
    from fixtures_mineru import table_block, text_block

    blocks = [
        text_block("Densities", level=1),
        table_block("Table 2.", [["T / K", "rho"], ["293.15", "1.1902"]], page=1),
        table_block("Table 2 (continued )", [["T / K"], ["303.15"]], page=2),
    ]
    path = tmp_path / "cl.json"
    path.write_text(json.dumps(blocks, indent=1), encoding="utf-8")
    p.register_parsed(str(path), name=WS, root=tmp_path / "ws")

    result = p.merge_tables(WS, ["paper_t1", "paper_t2"], root=tmp_path / "ws")
    assert "different numbers of columns" in result["error"]


def test_merging_one_table_with_itself_alone_is_refused(continued):
    assert "at least two" in p.merge_tables(WS, ["paper_t1"], root=continued)["error"]


# ---------------------------------------------------------------------------
# Resolving before recording, rather than checking afterwards
# ---------------------------------------------------------------------------


def test_a_compound_is_resolved_before_it_is_written_down(pubchem_says):
    """A model asked for an InChIKey invents a well-formed one; this fetches it."""
    result = p.resolve_compound("choline chloride")

    assert result["found"]
    assert result["payload"]["standardInChIKey"] == pubchem_says["standardInChIKey"]
    assert result["payload"]["casNumber"] == "67-48-1"
    # the provenance of every identifier above
    assert result["payload"]["pubChemID"] == 6209


def test_a_mixture_pubchem_cannot_know_says_so_usefully(pubchem_says):
    result = p.resolve_compound("Bet-Gly (1:8)")

    assert result["found"] is False
    assert "resolve its constituents" in result["hint"]


def test_nothing_is_stored_by_resolving(pubchem_says, parsed):
    p.resolve_compound("choline chloride")
    assert p.list_fragments(WS, root=parsed)["fragments"] == []


def test_what_pubchem_resolved_reaches_the_document(pubchem_says, mapped):
    """The resolved payload must be registrable as it stands.

    `resolve_compound` hands back `standardInChI` and the `pubChemID` that is
    the provenance of every identifier beside it, and `CompoundPayload` had
    neither field while forbidding extras — so its own output was refused at
    the tool boundary, and the InChIKey the tool exists to supply never
    reached a document.
    """
    payload = dict(p.resolve_compound("choline chloride")["payload"])
    payload["compoundID"] = "chcl"

    stored = p.register_extraction(
        WS, "compound", payload,
        "Choline chloride (ChCl, mass fraction purity 0.98)",
        root=mapped,
    )
    assert stored.get("stored"), stored

    built = p.build_document(WS, root=mapped)
    document = json.loads(Path(built["document"]).read_text())
    compound = next(c for c in document["compound"] if c["compoundID"] == "chcl")
    assert compound["standardInChIKey"] == pubchem_says["standardInChIKey"]
    assert compound["pubChemID"] == 6209


@pytest.fixture
def crossref_says(monkeypatch):
    """Crossref's answer for one DOI, without touching the network."""
    from fairfluids.enrichment import crossref

    message = {
        "DOI": "10.1002/cctc.202500986",
        "title": ["Rational Design of Hydrophilic Deep Eutectic Solvents"],
        "container-title": ["ChemCatChem"],
        "volume": "17",
        "article-number": "e00986",
        "issued": {"date-parts": [[2025, 8, 1]]},
        "author": [{"given": "Ningning", "family": "Zhang"},
                   {"given": "Selin", "family": "Kara"}],
        "publisher": "Wiley",
        "type": "journal-article",
    }
    crossref.clear_cache()
    monkeypatch.setattr(
        crossref, "_get_json",
        lambda url, **kw: {"message": message} if "cctc.202500986" in url else None,
    )
    return message


def test_a_citation_is_fetched_from_the_doi(crossref_says):
    result = p.fetch_citation("https://doi.org/10.1002/cctc.202500986")

    assert result["found"]
    payload = result["payload"]
    assert payload["pubName"] == "ChemCatChem"
    assert payload["publicationYear"] == "2025"
    assert payload["volume"] == "17"
    assert payload["page"] == "e00986"
    assert payload["authors"] == ["Ningning Zhang", "Selin Kara"]


def test_a_doi_printed_with_its_prefix_still_resolves(crossref_says):
    for written in ("doi.org/10.1002/cctc.202500986",
                    "doi:10.1002/cctc.202500986",
                    "10.1002/cctc.202500986."):
        assert p.fetch_citation(written)["found"], written


def test_a_doi_crossref_does_not_know_points_back_at_the_page(crossref_says):
    result = p.fetch_citation("10.9999/not.a.real.doi")

    assert result["found"] is False
    assert "Document metadata" in result["hint"]


# ---------------------------------------------------------------------------
# Getting the file onto this machine
# ---------------------------------------------------------------------------


def test_a_pdf_is_found_by_filename_fragment(tmp_path, monkeypatch):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "Sharma_JMolLiq_2022_120278.pdf").write_bytes(b"%PDF-1.4")
    (downloads / "unrelated.pdf").write_bytes(b"%PDF-1.4")
    monkeypatch.setenv("FAIRFLUIDS_PDF_ROOTS", str(downloads))

    result = p.find_pdf("sharma 2022")

    assert result["n_hits"] == 1
    assert result["hits"][0]["name"] == "Sharma_JMolLiq_2022_120278.pdf"
    assert result["looked_on_host"]


def test_a_closed_article_is_not_fetched_from_the_publisher(crossref_says, monkeypatch):
    """ingest_doi must not scrape a paywall. Unpaywall saying no is the answer."""
    from fairfluids.enrichment import unpaywall

    monkeypatch.setattr(unpaywall, "pdf_url", lambda doi: (None, None))
    result = p.ingest_doi("10.1002/cctc.202500986")

    assert result["found"] is False
    assert result["oa_pdf"] is False
    assert result["payload"]["pubName"] == "ChemCatChem"
    assert "ingest_pdf" in result["hint"]


def test_an_open_pdf_is_ingested_from_its_doi(crossref_says, monkeypatch, tmp_path):
    from fairfluids.enrichment import unpaywall

    monkeypatch.setattr(
        unpaywall, "pdf_url",
        lambda doi: ("https://example.org/open.pdf", "publisher"),
    )
    monkeypatch.setattr(
        unpaywall, "download_pdf",
        lambda url, dest, **kw: dest.parent.mkdir(parents=True, exist_ok=True)
        or dest.write_bytes(b"%PDF-1.4") or dest,
    )
    monkeypatch.setattr(
        p, "ingest_pdf",
        lambda path, **kw: {"workspace": kw.get("name"), "path": path, "n_tables": 3},
    )

    result = p.ingest_doi(
        "10.1002/cctc.202500986", name="zhang2025", root=tmp_path / "ws"
    )

    assert result["fetched_from"] == "publisher"
    assert result["citation"]["doi"] == "10.1002/cctc.202500986"
    assert result["n_tables"] == 3


def test_bytes_that_are_not_a_pdf_are_refused(tmp_path):
    import base64

    result = p.ingest_pdf(
        pdf_base64=base64.b64encode(b"not a pdf").decode(),
        name="upload",
        root=tmp_path / "ws",
    )
    assert "not a PDF" in result["error"]
    assert "ingest_table_file" in result["hint"]


def test_a_spreadsheet_supplement_does_not_go_through_mineru(tmp_path):
    csv = tmp_path / "si_table.csv"
    csv.write_text("T / K,rho\n293.15,1.1902\n303.15,1.1841\n", encoding="utf-8")

    result = p.ingest_table_file(
        str(csv), name="sheet_si", source=None, root=tmp_path / "ws"
    )

    assert result["n_tables"] == 1
    assert result["source"] == "paper"
    mapped = p.map_table(
        "sheet_si", "paper_t1",
        {
            "compounds": {"gly": {}},
            "composition": {"entry": {"gly": 1.0}},
            "columns": {
                "T / K": {"role": "input", "quantity": "temperature", "unit": "K"},
                "rho": {"role": "output", "quantity": "density", "unit": "g/cm3"},
            },
        },
        root=tmp_path / "ws",
    )
    assert mapped["n_datapoints"] == 2


# ---------------------------------------------------------------------------
# Typed numbers must stand in the source (audit H3)
# ---------------------------------------------------------------------------


def test_a_payload_number_the_quote_does_not_print_is_refused(mapped):
    """The quote proved only that it exists; the purity next to it was free."""
    result = p.register_extraction(
        WS, "purity", {"compoundID": "chcl", "value": 97.0},
        "Choline chloride (ChCl, mass fraction purity 0.98)", root=mapped,
    )
    assert not result["stored"] and result["fields"] == ["value"]


def test_a_purity_printed_as_a_fraction_anchors_its_percent(mapped):
    result = p.register_extraction(
        WS, "purity", {"compoundID": "chcl", "value": 98.0},
        "Choline chloride (ChCl, mass fraction purity 0.98)", root=mapped,
    )
    assert result["stored"], result


def _check_spec(parsed, **extra):
    from fairfluids.mcp.checks import check_declared_values

    spec = json.loads(json.dumps(DENSITY_SPEC))
    spec.update(extra)
    assert "error" not in p.map_table(WS, "paper_t1", spec, root=parsed)
    return check_declared_values(Workspace.open(WS, root=parsed), {})


def test_a_constant_without_a_quote_fails_the_check(parsed):
    result = _check_spec(parsed, constants=[
        {"quantity": "pressure", "value": 101.325, "unit": "kPa"}])
    assert not result.passed
    assert any("has no quote" in f["issue"] for f in result.findings)


def test_an_uncertainty_must_be_printed_in_its_footnote(parsed):
    quote = "with a combined standard uncertainty of 5e-5 g cm-3"
    good = _check_spec(parsed, uncertainties={"density": {"value": 5e-5, "unit": "g/cm3", "quote": quote}})
    assert good.passed, good.findings
    bad = _check_spec(parsed, uncertainties={"density": {"value": 5e-4, "unit": "g/cm3", "quote": quote}})
    assert not bad.passed
    assert any("not printed in its quote" in f["issue"] for f in bad.findings)


def test_a_quote_that_is_not_in_the_paper_fails(parsed):
    result = _check_spec(parsed, uncertainties={
        "density": {"value": 5e-5, "unit": "g/cm3",
                    "quote": "an uncertainty of 5e-5 that nobody wrote"}})
    assert not result.passed
    assert any("not in the source" in f["issue"] for f in result.findings)


# ---------------------------------------------------------------------------
# Concurrency (audit H16)
# ---------------------------------------------------------------------------


def test_parallel_extractions_never_overwrite_each_other(mapped):
    """The MCP server runs tools on a thread pool. Two register_extraction calls
    used to both pick compound_1, and one fact replaced the other."""
    from concurrent.futures import ThreadPoolExecutor

    quote = "Densities were measured with an Anton Paar DMA 4500 M vibrating-tube densimeter"

    def register(i):
        return p.register_extraction(
            WS, "method", {"type": "experimental", "name": f"instrument {i}"}, quote,
            root=mapped,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(register, range(24)))
    ids = [r["fragmentID"] for r in results]
    assert all(r["stored"] for r in results)
    assert len(set(ids)) == 24
    stored = {f.payload["name"] for f in Workspace.open(WS, root=mapped).fragments(kind="method")}
    assert {f"instrument {i}" for i in range(24)} <= stored


def test_workspace_writes_leave_no_partial_files(mapped):
    ws = Workspace.open(WS, root=mapped)
    leftovers = [p_ for p_ in ws.path.rglob("*.tmp")]
    assert not leftovers
