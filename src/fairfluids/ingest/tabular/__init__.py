"""Declarative table → FAIRFluidsDocument ingest.

Three entry points, all driven by one :class:`~.spec.TableSpec`:

``from_table``   a table plus a mapping → a validated document
``scaffold_spec``  guess a mapping from a table's headers (a draft, not an oracle)
``write_template`` emit a fillable workbook whose headers *are* the mapping

The engine copies numbers; the mapping supplies meaning. Nothing in between
interprets a value, which is what keeps the path from spreadsheet to document
auditable::

    from fairfluids.ingest.tabular import from_table

    doc, report = from_table("densities.csv", "mapping.yaml")
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Union

import pandas as pd

from .engine import TabularIngestError, build_document, read_table
from .layout import LayoutSpec
from .scaffold import parse_header, scaffold_spec
from .spec import ColumnSpec, ConstantSpec, TableSpec, dump_spec, load_spec
from .template import build_template_spec, read_filled, write_template

__all__ = [
    "from_table",
    "build_document",
    "read_table",
    "scaffold_spec",
    "parse_header",
    "TableSpec",
    "ColumnSpec",
    "ConstantSpec",
    "LayoutSpec",
    "load_spec",
    "dump_spec",
    "TabularIngestError",
    "build_template_spec",
    "write_template",
    "read_filled",
]


def from_table(
    table: Union[str, Path, pd.DataFrame],
    spec: Optional[Any] = None,
    *,
    strict: bool = True,
):
    """Build a document from *table* and validate it.

    With ``spec=None`` the table must be a filled FAIRFluids template, whose
    headers and metadata sheets carry the mapping.

    Returns ``(document, report)``. ``strict`` (the default) raises when the
    document has validator ERRORs, so nothing invalid is written by accident;
    pass ``strict=False`` to inspect the report interactively instead.
    """
    import json

    from fairfluids.validation import validate

    source_path = Path(table) if isinstance(table, (str, Path)) else None

    if spec is None:
        if source_path is None:
            raise TabularIngestError("without a mapping spec, `table` must be a file path")
        data, spec = read_filled(source_path)
    else:
        data = table

    doc = build_document(data, spec, source_path=source_path)
    report = validate(json.loads(doc.model_dump_json(by_alias=True, exclude_none=True)))
    if strict and not report.ok():
        details = "\n".join(f"  {i}" for i in report.errors())
        raise TabularIngestError(f"the built document is not valid:\n{details}")
    return doc, report
