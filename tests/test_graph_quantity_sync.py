"""Every QuantityKind must have a canonical unit on the graph side.

``fairfluids-neo4j`` deliberately does not import ``fairfluids``: it re-declares
the document shape as its own IR so the loader can read foreign JSON. The price
is that its ``CANONICAL_UNITS`` table is a second, hand-maintained list of the
quantities we support, and nothing noticed when v3.3 added the three
measurement parameters (D6) to :class:`QuantityKind` but not to that table --
the corpus reload refused 32 documents over a missing canonical unit for
``frequency`` and ``wavelength``.

This reads the table without importing the package, so the decoupling stands
and the drift still cannot survive a test run.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fairfluids.core.lib import QuantityKind

_TABLE = (
    Path(__file__).resolve().parents[1]
    / "fairfluids-neo4j"
    / "src"
    / "fairfluids_neo4j"
    / "canonicalize.py"
)

# Keys that are not QuantityKind values on purpose: tolerated spellings the
# loader accepts from foreign documents.
TOLERATED_ALIASES = {"dynamic_viscosity"}


def _canonical_units() -> dict[str, str]:
    tree = ast.parse(_TABLE.read_text())
    for node in ast.walk(tree):
        target = getattr(node, "target", None)
        if isinstance(node, ast.AnnAssign) and getattr(target, "id", "") == "CANONICAL_UNITS":
            return {
                key.value: value.value
                for key, value in zip(node.value.keys, node.value.values, strict=True)
            }
    raise AssertionError("CANONICAL_UNITS not found in canonicalize.py")


@pytest.fixture(scope="module")
def table() -> dict[str, str]:
    if not _TABLE.exists():
        pytest.skip("fairfluids-neo4j/ not present")
    return _canonical_units()


def test_every_quantity_kind_has_a_canonical_unit(table):
    missing = {k.value for k in QuantityKind} - set(table)
    assert not missing, (
        "QuantityKind values with no canonical unit in fairfluids-neo4j: "
        f"{sorted(missing)} -- the loader refuses any document using them"
    )


def test_table_declares_no_unknown_quantities(table):
    unknown = set(table) - {k.value for k in QuantityKind} - TOLERATED_ALIASES
    assert not unknown, f"canonical units for non-QuantityKind names: {sorted(unknown)}"


def test_the_measurement_parameters_keep_their_quoted_units(table):
    """D6's parameters are canonicalised in the unit they are measured in."""
    assert table["frequency"] == "MHz"
    assert table["wavelength"] == "nm"
