"""
ThermoML → FAIRFluids (schema v3.3) ingest.

Converts ThermoML XML records into documents conforming to the new FAIRFluids
schema defined in ``core/lib.py``. The pipeline is a two-layer, deterministic
transformation::

    ThermoML XML  ->  RawThermoML  ->  FAIRFluidsDocument (JSON-LD)
                     (parser.py)       (builder.py, via vocab.py crosswalk)

Typical use::

    from fairfluids.ingest.thermoml import from_thermoml, convert

    doc = from_thermoml("paper.xml")          # FAIRFluidsDocument (pydantic-valid)
    doc, report = ingest_thermoml("paper.xml")  # + what was dropped, + validate()
    data = convert("paper.xml")               # JSON-LD-serialisable dict

Compounds, systems, methods and state spaces are defined once at document level
and referenced by ID; each ThermoML ``PureOrMixtureData`` block becomes one
``DataSet`` (one ``Series`` per sample composition). What cannot be resolved
without guessing is dropped, never fabricated — and reported:
:func:`ingest_thermoml` returns the :class:`~fairfluids.ingest.report.IngestReport`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Union

from fairfluids.core.lib import FAIRFluidsDocument
from fairfluids.ingest.report import IngestReport

from .builder import build_document, build_document_dict, build_document_with_report
from .parser import RawThermoML, parse


def from_thermoml(xml_path: Union[str, Path], *, fetch_from_pubchem: bool = False) -> FAIRFluidsDocument:
    """Convert a ThermoML XML file into a :class:`FAIRFluidsDocument`.

    The document is pydantic-valid; it is *not* run through the semantic
    validator (use :func:`ingest_thermoml` for that, and for the account of
    what was dropped).
    """
    doc, _report = build_document_with_report(
        parse(xml_path), fetch_from_pubchem=fetch_from_pubchem,
        source_path=xml_path, validate=False,
    )
    return doc


def ingest_thermoml(
    xml_path: Union[str, Path], *, fetch_from_pubchem: bool = False, validate: bool = True
) -> tuple[FAIRFluidsDocument, IngestReport]:
    """Convert a ThermoML file and say what happened: the document, plus the
    :class:`IngestReport` of series and datasets dropped (with reasons),
    compositions kept partial, and — with *validate* — the validator's report."""
    return build_document_with_report(
        parse(xml_path), fetch_from_pubchem=fetch_from_pubchem,
        source_path=xml_path, validate=validate,
    )


def convert(xml_path: Union[str, Path], *, fetch_from_pubchem: bool = False) -> dict[str, Any]:
    """Convert a ThermoML XML file into a JSON-LD-serialisable dict."""
    return build_document_dict(parse(xml_path), fetch_from_pubchem=fetch_from_pubchem)


__all__ = [
    "from_thermoml",
    "ingest_thermoml",
    "IngestReport",
    "build_document_with_report",
    "convert",
    "parse",
    "build_document",
    "build_document_dict",
    "RawThermoML",
    "FAIRFluidsDocument",
]
