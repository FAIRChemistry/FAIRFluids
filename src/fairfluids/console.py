"""Terminal output: every message the package prints goes through Rich here.

``out`` is stdout, ``err`` is stderr. Two things differ from a default Rich
console, and both matter:

* **Markup and emoji are off.** The text printed is mostly data — UCUM codes
  (``mm2.s-1``), issue lines (``[ERROR] CMP001``), paths — and Rich would read
  ``[ERROR]`` or ``:water:`` in it as instructions. Colour comes from ``style=``
  or a :class:`~rich.text.Text`.
* **Nothing is wrapped.** Outside a terminal Rich assumes 80 columns and would
  break lines; with ``soft_wrap`` piped output is the plain text it always was.

Colour appears only in a terminal. A document or report that another program
reads goes through :func:`data`, which hands it to a pipe byte for byte.
"""

from __future__ import annotations

import io
import logging
import sys
from typing import Any

from rich.console import Console
from rich.highlighter import JSONHighlighter, ReprHighlighter
from rich.logging import RichHandler
from rich.text import Text

__all__ = [
    "out", "err", "data", "error", "issue_text", "nbprint", "note", "setup_logging", "wrote",
]

# force_jupyter=False: in a notebook Rich would otherwise turn every line into an
# HTML output of its own, which redirect_stdout cannot capture.
_OPTIONS: dict[str, Any] = {
    "markup": False,
    "emoji": False,
    "highlight": False,
    "soft_wrap": True,
    "force_jupyter": False,
}

out = Console(**_OPTIONS)
err = Console(stderr=True, **_OPTIONS)

#: A notebook is no terminal, but it shows ANSI colours; the 16 standard ones
#: follow its light or dark theme.
_NOTEBOOK: dict[str, Any] = {
    **_OPTIONS,
    "highlight": True,
    "force_terminal": True,
    "color_system": "standard",
    "width": 110,
}

#: Colouring a megabyte takes seconds, and nobody reads it on screen.
_MAX_HIGHLIGHT = 200_000

#: By name, so this module need not import the validator.
_SEVERITY_STYLE = {"ERROR": "bold red", "WARNING": "yellow", "INFO": "cyan"}


def data(text: str, *, json: bool = True) -> None:
    """Print a payload to stdout: coloured in a terminal, untouched in a pipe."""
    if not sys.stdout.isatty() or len(text) > _MAX_HIGHLIGHT:
        print(text)  # deliberately not Rich
        return
    highlighter = JSONHighlighter() if json else ReprHighlighter()
    out.print(highlighter(Text(text)))


def error(message: object, label: str = "error:") -> None:
    """``error: …`` on stderr."""
    err.print(Text.assemble((label, "bold red"), f" {message}"))


def note(message: object, label: str = "note:") -> None:
    """``note: …`` on stderr."""
    err.print(Text.assemble((label, "yellow"), f" {message}"))


def wrote(path: object, detail: str = "", *, console: Console = out) -> None:
    """``wrote <path>`` — a file was written."""
    console.print(Text.assemble(("wrote", "green"), " ", (str(path), "bold"), detail))


def issue_text(issue: Any) -> Text:
    """A validation :class:`~fairfluids.validation.Issue` as a coloured line;
    its text is ``str(issue)``."""
    style = _SEVERITY_STYLE.get(str(issue.severity), "")
    return Text.assemble(
        (f"[{issue.severity}]", style),
        " ",
        (issue.code, "bold"),
        " ",
        (issue.path, "dim"),
        f": {issue.message}",
    )


def setup_logging(level: int = logging.INFO) -> None:
    """Log to stderr: through Rich in a terminal, as plain lines in a file."""
    if err.is_terminal:
        handler = RichHandler(console=err, show_path=False, omit_repeated_times=False)
        logging.basicConfig(
            level=level, format="%(name)s | %(message)s", datefmt="[%X]", handlers=[handler]
        )
    else:
        logging.basicConfig(level=level, format="%(levelname)s | %(name)s | %(message)s")


def nbprint(
    *values: object, sep: str = " ", end: str = "\n", file: Any = None, flush: bool = False
) -> None:
    """``print`` for notebooks, with numbers, strings and paths coloured.

    ::

        from fairfluids.console import nbprint as print

    It prints what ``print`` prints, except that a list or dict passed on its
    own is laid out over several lines when it is long. Outside a notebook, or
    with ``file=``, it *is* ``print``. Preferred over ``from rich import print``,
    which reads ``[kg/m3]`` as markup, wraps tables and, in a notebook, makes
    every line a separate output.
    """
    if file is not None or not type(sys.stdout).__module__.startswith("ipykernel"):
        print(*values, sep=sep, end=end, file=file, flush=flush)
        return
    alone = len(values) == 1 and isinstance(values[0], (dict, list, tuple, set))
    # Rendered to a buffer and then printed: Rich flushes after every call, and a
    # flush ends the cell's output block, so a saved notebook would hold one per line.
    buffer = io.StringIO()
    Console(file=buffer, **_NOTEBOOK).print(
        values[0] if alone else sep.join(map(str, values)), end=end
    )
    print(buffer.getvalue(), end="", flush=flush)
