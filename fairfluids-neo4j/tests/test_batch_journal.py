"""The batch journal survives a crash: one durable JSON line per file."""

from __future__ import annotations

import json

from fairfluids_neo4j.thermoml_batch import FileResult, _append_journal, read_journal


def test_the_journal_keeps_the_last_entry_per_file_and_skips_a_torn_line(tmp_path):
    journal = tmp_path / "run.jsonl"
    _append_journal(journal, FileResult(path="a.xml", status="failed", error="boom"))
    _append_journal(journal, FileResult(path="a.xml", status="loaded", projection_version="4"))
    _append_journal(journal, FileResult(path="b.xml", status="loaded", projection_version="4",
                                        ingest_dropped={"under_determined": 2}))
    with open(journal, "a", encoding="utf-8") as fh:
        fh.write('{"path": "c.xml", "stat')  # the line a crash cut off

    entries = read_journal(journal)
    assert set(entries) == {"a.xml", "b.xml"}
    assert entries["a.xml"]["status"] == "loaded"
    assert entries["b.xml"]["ingestDropped"] == {"under_determined": 2}
    assert all(json.loads(line) for line in journal.read_text().splitlines()[:3])
