"""Terminal output goes through Rich — and a pipe must not notice."""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys

from fairfluids import console
from fairfluids.validation import Issue, Severity


def test_brackets_and_colons_are_text_not_markup(capsys):
    line = "[ERROR] [bold]x[/bold] :water: mm2.s-1"
    console.out.print(line)
    assert capsys.readouterr().out == line + "\n"


def test_an_issue_line_reads_as_its_str(capsys):
    issue = Issue("CMP001", Severity.ERROR, "/dataset/0", "the sum is [0.9], not 1 " + "x" * 200)
    console.out.print(console.issue_text(issue))
    assert capsys.readouterr().out == f"{issue}\n"


def test_piped_json_is_untouched(capsys):
    text = json.dumps({"long": "x" * 300, "tab": "[red]", "n": 1.10}, indent=2)
    console.data(text)
    assert capsys.readouterr().out == text + "\n"


def test_messages_go_to_stderr(capsys):
    console.error("no such file")
    console.note("a guess")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "error: no such file\nnote: a guess\n"


def test_nbprint_is_print_outside_a_notebook(capsys):
    console.nbprint("rho [kg/m3]", 1.5, ["a"], sep=" | ", end="!\n")
    assert capsys.readouterr().out == "rho [kg/m3] | 1.5 | ['a']!\n"


def test_nbprint_colours_but_keeps_the_text_in_a_notebook(monkeypatch):
    stream = type("OutStream", (io.StringIO,), {"__module__": "ipykernel.iostream"})()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.delenv("NO_COLOR", raising=False)
    line = "rho [kg/m3] = 997.05 " + "x" * 200
    console.nbprint(line)
    text = stream.getvalue()
    assert "\x1b[" in text
    assert re.sub(r"\x1b\[[0-9;]*m", "", text) == line + "\n"


def test_importing_the_package_does_not_load_rich():
    code = "import sys, fairfluids; assert 'rich' not in sys.modules"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
