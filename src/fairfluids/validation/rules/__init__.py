"""Rule modules. Importing this package registers every rule via the ``@rule``
decorator side effect.

Each new rule module must be imported here so its rules land in the registry
when :func:`validation.validate` loads the package.
"""

from __future__ import annotations

from fairfluids.validation.rules import (
    composition,  # CMP00x (L3)
    external,  # EXT00x (L7, opt-in)
    phases,  # PHS00x (L5)
    provenance,  # PRV00x + FIT00x (L6)
    referential,  # REF00x (L1)
    statespace,  # SS00x (L2)
    structure,  # STR001 (L1)
    units,  # UNI00x + UNC00x (L4)
)

__all__ = [
    "composition",
    "external",
    "phases",
    "provenance",
    "referential",
    "statespace",
    "structure",
    "units",
]
