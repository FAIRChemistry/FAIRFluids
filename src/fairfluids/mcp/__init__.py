"""LLM-assisted PDF extraction into FAIRFluids documents.

The design principle is that the model decides *meaning* and code moves *data*:

* MinerU parses tables into cells; the tabular engine reads them. A measurement
  is never retyped by a model, so digits cannot be transposed or invented.
* Every non-tabular fact must carry a verbatim quote, which is checked against
  the parsed text before the fact is stored — with the numbers in the quote
  required to match exactly.
* An assembled document is put through deterministic checks (validator, numeric
  round trip, anchor re-verification, compound identity) before it is trusted.

The pipeline promotes a document at most to ``reviewStatus: auto_validated``
— every fragment confirmed on the second pass *and* every check passed.
``human_reviewed`` is a person's decision; no code in this package sets it.

A workspace holds **several sources** — an article and its supporting
information are one paper but two files, and the measurements are often only in
the second. Each keeps its own text, tables and content hash; quotes record
which file they were found in, and each dataset carries the hash of the file its
numbers came from.

The pipeline is importable and scriptable on its own
(:mod:`fairfluids.mcp.pipeline`); :mod:`fairfluids.mcp.server` wraps it as MCP
tools and needs the ``[mcp]`` extra.
"""

from __future__ import annotations

from .anchors import AnchorResult, verify_across, verify_quote
from .fragments import Anchor, Fragment
from .workspace import Source, Workspace, workspace_root

__all__ = [
    "Workspace",
    "Source",
    "workspace_root",
    "Fragment",
    "Anchor",
    "verify_quote",
    "verify_across",
    "AnchorResult",
]
