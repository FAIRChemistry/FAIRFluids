"""MinerU as a detached job: a parse that outlasts the tool call is not lost.

The worker is a real separate process here, and MinerU is replaced by a small
script that writes a content list after an optional delay, so the whole path —
start, wait, store, status, cancel, a worker that dies — runs without MinerU.
"""

from __future__ import annotations

import os
import signal
import sys
import textwrap
import time

import pytest

from fairfluids.mcp import jobs
from fairfluids.mcp import pipeline as p
from fairfluids.mcp.workspace import Workspace
from fixtures_mineru import content_list

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the job runner uses POSIX process sessions"
)

#: A stand-in for MinerU 4's ``mineru-kit parse … -f middle_json``. Its "middle
#: JSON" just wraps a ready content list, which the fake ``mineru`` package below
#: hands back when the renderer asks for a Content List V1.
FAKE_MINERU_KIT = textwrap.dedent(
    """\
    import json, os, sys, time
    from pathlib import Path

    if "--version" in sys.argv:
        print("MinerU version: 4.9.9-fake")
        print("Python version: 3.12")
        sys.exit(0)
    if os.environ.get("MINERU_TELEMETRY_DISABLED") != "1":
        print("telemetry was left on", file=sys.stderr)
        sys.exit(3)
    assert sys.argv[1] == "parse", sys.argv
    pdf = Path(sys.argv[2])
    opts = dict(zip(sys.argv[3::2], sys.argv[4::2]))
    assert opts["-f"] == "middle_json" and opts["--tier"], opts
    time.sleep(float(os.environ.get("FAKE_MINERU_SLEEP", "0")))
    if os.environ.get("FAKE_MINERU_FAIL"):
        print("layout model exploded", file=sys.stderr)
        sys.exit(1)
    blocks = json.loads(Path(os.environ["FAKE_MINERU_CONTENT"]).read_text())
    Path(opts["-o"]).write_text(json.dumps({"fake_content_list": blocks}))
    """
)

#: Just enough of the ``mineru`` package for the content-list render step,
#: which runs in MinerU's own interpreter (here: the test's, via the shebang).
FAKE_MINERU_PACKAGE = {
    "__init__.py": "class MiddleJson:\n"
                   "    @staticmethod\n"
                   "    def from_dict(d):\n"
                   "        return d\n",
    "render.py": "class RenderFormat:\n"
                 "    CONTENT_LIST = 'content_list'\n"
                 "def render(middle, fmt):\n"
                 "    assert fmt == 'content_list'\n"
                 "    return middle['fake_content_list']\n",
}


@pytest.fixture
def fake_mineru(tmp_path, monkeypatch):
    """A MinerU 4 stand-in, found through FAIRFLUIDS_MINERU_BIN by the worker too."""
    script = tmp_path / "bin" / "mineru-kit"
    script.parent.mkdir()
    script.write_text(f"#!{sys.executable}\n{FAKE_MINERU_KIT}", encoding="utf-8")
    script.chmod(0o755)
    package = tmp_path / "fake_site" / "mineru"
    package.mkdir(parents=True)
    for name, body in FAKE_MINERU_PACKAGE.items():
        (package / name).write_text(body, encoding="utf-8")
    monkeypatch.setenv(
        "PYTHONPATH",
        os.pathsep.join(filter(None, [str(package.parent), os.environ.get("PYTHONPATH")])),
    )
    monkeypatch.setenv("FAIRFLUIDS_MINERU_BIN", str(script))
    monkeypatch.setenv("FAKE_MINERU_CONTENT", str(content_list(tmp_path / "cl.json")))
    monkeypatch.setenv("FAKE_MINERU_SLEEP", "0")
    monkeypatch.delenv("MINERU_TELEMETRY_DISABLED", raising=False)
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4 stand-in")
    return pdf


def _until(predicate, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("condition not reached in time")


def _finished(name, job_id, root):
    status = p.job_status(name, job_id, root=root)
    return status if status["state"] in jobs.FINISHED else None


def test_a_quick_background_parse_returns_its_tables_at_once(fake_mineru, tmp_path):
    root = tmp_path / "ws"
    result = p.ingest_pdf(
        str(fake_mineru), name="quick", root=root, background=True, wait_seconds=30
    )

    assert "error" not in result, result
    assert result["source"] == "paper"
    assert result["n_tables"] >= 1
    assert result["job_id"].startswith("ingest_pdf-")
    assert Workspace.open("quick", root=root, create=False).source_ids() == ["paper"]


def test_a_slow_parse_returns_a_job_and_finishes_on_its_own(
    fake_mineru, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_MINERU_SLEEP", "3")
    root = tmp_path / "ws"

    started = p.ingest_pdf(
        str(fake_mineru), name="slow", root=root, background=True, wait_seconds=0
    )
    assert started["state"] in ("queued", "running")
    assert "job_status" in started["next"]
    job_id = started["job_id"]

    # Nothing is stored yet, and the status says why.
    status = p.workspace_status("slow", root=root)
    assert status["sources"] == []
    assert [j["job_id"] for j in status["running_jobs"]] == [job_id]
    assert not any("run ingest_pdf" in t for t in status["todo"])

    # The slot is taken: a second call for the same file is refused, not run twice.
    again = p.ingest_pdf(str(fake_mineru), name="slow", root=root, background=True)
    assert again["job_id"] == job_id and "being parsed" in again["error"]
    assert "running_jobs" in p.drop_workspace("slow", root=root)

    done = _until(lambda: _finished("slow", job_id, root))
    assert done["state"] == "succeeded", done
    assert done["n_tables"] >= 1
    assert Workspace.open("slow", root=root, create=False).source_ids() == ["paper"]
    assert p.job_status("slow", root=root)["jobs"][0]["state"] == "succeeded"


def test_a_failing_mineru_is_reported_with_its_message(
    fake_mineru, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_MINERU_FAIL", "1")
    root = tmp_path / "ws"

    result = p.ingest_pdf(
        str(fake_mineru), name="broken", root=root, background=True, wait_seconds=30
    )

    assert result["state"] == "failed"
    assert "layout model exploded" in result["error"]
    # A failed parse does not hold the slot.
    assert p._busy_slots(Workspace.open("broken", root=root, create=False)) == {}


def test_a_worker_that_dies_is_reported_as_failed_not_running(
    fake_mineru, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_MINERU_SLEEP", "60")
    root = tmp_path / "ws"
    started = p.ingest_pdf(
        str(fake_mineru), name="killed", root=root, background=True, wait_seconds=0
    )
    job_dir = root / "killed" / "jobs" / started["job_id"]
    pid = jobs.status(job_dir)["pid"]

    os.killpg(pid, signal.SIGKILL)  # what an out-of-memory kill or a reboot does

    status = _until(lambda: _finished("killed", started["job_id"], root))
    assert status["state"] == "failed"
    assert "gone" in status["error"]


def test_a_cancelled_parse_frees_its_slot_and_stores_nothing(
    fake_mineru, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_MINERU_SLEEP", "60")
    root = tmp_path / "ws"
    started = p.ingest_pdf(
        str(fake_mineru), name="stopped", root=root, background=True, wait_seconds=0
    )
    _until(lambda: jobs.status(root / "stopped" / "jobs" / started["job_id"])["state"]
           == "running")

    cancelled = p.cancel_job("stopped", started["job_id"], root=root)

    assert cancelled["state"] == "cancelled"
    assert Workspace.open("stopped", root=root, create=False).source_ids() == []
    monkeypatch.setenv("FAKE_MINERU_SLEEP", "0")
    retry = p.ingest_pdf(
        str(fake_mineru), name="stopped", root=root, background=True, wait_seconds=30
    )
    assert retry["source"] == "paper" and "error" not in retry


def test_the_foreground_path_is_unchanged_and_leaves_no_job(fake_mineru, tmp_path):
    root = tmp_path / "ws"
    result = p.ingest_pdf(str(fake_mineru), name="sync", root=root)

    assert result["source"] == "paper" and "job_id" not in result
    assert not (root / "sync" / "jobs").exists()


def test_an_unknown_job_is_named_as_such(fake_mineru, tmp_path):
    root = tmp_path / "ws"
    p.ingest_pdf(str(fake_mineru), name="ws1", root=root)
    assert "no job" in p.job_status("ws1", "nope", root=root)["error"]
    assert "no job" in p.cancel_job("ws1", "nope", root=root)["error"]


def test_mineru_installed_as_a_uv_tool_is_found_without_path(tmp_path, monkeypatch):
    """`uv tool install mineru` is the recommended install, and an MCP client
    often starts the server without ``~/.local/bin`` on ``PATH``."""
    from fairfluids.mcp import parse

    bin_dir = tmp_path / "uv-bin"
    bin_dir.mkdir()
    (bin_dir / "mineru-kit").write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.delenv("FAIRFLUIDS_MINERU_BIN", raising=False)
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(bin_dir))
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setattr(parse.sys, "executable", str(tmp_path / "venv" / "bin" / "python"))

    assert parse.find_mineru() == str(bin_dir / "mineru-kit")


def test_the_parse_records_mineru_4_and_its_tier(fake_mineru, tmp_path):
    """Telemetry off (the fake refuses otherwise), version parsed, tier kept."""
    from fairfluids.mcp.parse import parse_pdf

    parsed = parse_pdf(fake_mineru, tmp_path / "out")

    assert parsed.tables
    assert parsed.parser == {
        "name": "mineru", "version": "4.9.9-fake", "tier": "basic",
        "output": "middle_json -> content_list v1",
    }
    assert (tmp_path / "out" / "paper_middle.json").exists()


def test_a_failed_reparse_does_not_read_the_previous_output(
    fake_mineru, tmp_path, monkeypatch
):
    from fairfluids.mcp.parse import ParseError, parse_pdf

    parse_pdf(fake_mineru, tmp_path / "out")
    monkeypatch.setenv("FAKE_MINERU_FAIL", "1")

    with pytest.raises(ParseError, match="layout model exploded"):
        parse_pdf(fake_mineru, tmp_path / "out")
    assert not (tmp_path / "out" / "paper_content_list.json").exists()


def test_mineru_python_is_read_from_the_console_script(tmp_path):
    from fairfluids.mcp.parse import mineru_python

    script = tmp_path / "mineru-kit"
    script.write_text(f"#!{sys.executable}\nprint()\n", encoding="utf-8")
    assert mineru_python(str(script)) == sys.executable
