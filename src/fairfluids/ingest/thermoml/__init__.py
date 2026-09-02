"""
ThermoML → FAIRFluids (schema v3.2) ingest.

Converts ThermoML XML records into documents conforming to the new FAIRFluids
schema defined in ``core/lib.py``. The pipeline is a two-layer, deterministic
transformation::

    ThermoML XML  ->  RawThermoML  ->  FAIRFluidsDocument (JSON-LD)
                     (parser.py)       (builder.py, via vocab.py crosswalk)

Typical use::

    from fairfluids.ingest.thermoml import from_thermoml, convert

    doc = from_thermoml("paper.xml")          # validated FAIRFluidsDocument
    data = convert("paper.xml")               # JSON-LD-serialisable dict

Compounds, systems, methods and state spaces are defined once at document level
and referenced by ID; each ThermoML ``PureOrMixtureData`` block becomes one
``DataSet`` with a single ``Series`` of ``DataPoint`` rows.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Union

from fairfluids.core.lib import FAIRFluidsDocument

from .builder import build_document, build_document_dict
from .parser import RawThermoML, parse


def from_thermoml(xml_path: Union[str, Path], *, fetch_from_pubchem: bool = False) -> FAIRFluidsDocument:
    """Convert a ThermoML XML file into a validated :class:`FAIRFluidsDocument`."""
    return build_document(parse(xml_path), fetch_from_pubchem=fetch_from_pubchem)


def convert(xml_path: Union[str, Path], *, fetch_from_pubchem: bool = False) -> dict[str, Any]:
    """Convert a ThermoML XML file into a JSON-LD-serialisable dict."""
    return build_document_dict(parse(xml_path), fetch_from_pubchem=fetch_from_pubchem)


__all__ = [
    "from_thermoml",
    "convert",
    "parse",
    "build_document",
    "build_document_dict",
    "RawThermoML",
    "FAIRFluidsDocument",
]
