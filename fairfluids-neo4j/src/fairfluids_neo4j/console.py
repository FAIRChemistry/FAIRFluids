"""Terminal output through Rich.

The counterpart of ``fairfluids.console``, kept separate because the loader
core does not depend on fairfluids. Markup is off (graph IDs and reasons may
contain ``[...]``), nothing is wrapped, and a pipe or log file gets plain text.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

from rich.console import Console
from rich.highlighter import JSONHighlighter
from rich.logging import RichHandler
from rich.text import Text

_OPTIONS: dict[str, Any] = {"markup": False, "emoji": False, "highlight": False, "soft_wrap": True, "force_jupyter": False}

out = Console(**_OPTIONS)
err = Console(stderr=True, **_OPTIONS)

#: Colouring a megabyte takes seconds, and nobody reads it on screen.
_MAX_HIGHLIGHT = 200_000


def data(text: str) -> None:
    """Print JSON to stdout: coloured in a terminal, untouched in a pipe."""
    if not sys.stdout.isatty() or len(text) > _MAX_HIGHLIGHT:
        print(text)  # deliberately not Rich
        return
    out.print(JSONHighlighter()(Text(text)))


def setup_logging(*, verbose: bool = False) -> None:
    """Log to stderr: through Rich in a terminal, as plain lines in a file."""
    level = logging.DEBUG if verbose else logging.INFO
    if err.is_terminal:
        handler = RichHandler(console=err, show_path=False, omit_repeated_times=False)
        logging.basicConfig(
            level=level, format="%(name)s: %(message)s", datefmt="[%X]", handlers=[handler]
        )
    else:
        logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("neo4j.notifications").setLevel(logging.WARNING)
