"""Every schema field is either projected into the graph or listed as not.

``fairfluids-neo4j`` reads documents through its own IR (``input_adapter.py``,
pydantic models with ``extra="allow"``), deliberately without importing
``fairfluids``. The cost: a field the schema gains is accepted by the IR and
dropped without a word — v3.3 lost nothing loudly, it just never reached the
graph. This test diffs the IR against ``core.lib`` by reading the adapter's
source (no import, the decoupling stands), so a new schema field fails here
until someone decides: project it, or add it below with the reason.

Same pattern as ``test_graph_quantity_sync.py``, one level up.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fairfluids.core import lib

_IR = (
    Path(__file__).resolve().parents[1]
    / "fairfluids-neo4j" / "src" / "fairfluids_neo4j" / "input_adapter.py"
)

# IR class stem -> generated class, where the names differ.
_LIB_NAME = {"Unit": "UnitDefinition", "Document": "FAIRFluidsDocument"}

#: Schema fields the graph does not project, per class — each a decision, not
#: an oversight. Entries marked GAP are known losses (architecture audit
#: 2026-11-18, §3H); the rest are out of the graph's scope.
NOT_PROJECTED: dict[str, set[str]] = {
    "Unit": {"baseUnit"},
    # GAP (v3.4): chemical lots and their purification history are not in the
    # graph yet; nor is the sample a series was measured on.
    "Compound": {"selfies", "lot"},
    "Dimension": {"domain"},
    "Method": {"parameter"},
    # GAP: the uncertainty of a fixed composition entry is not projected
    # (values and scalar conditions carry theirs since projection v4).
    "CompositionEntry": {"uncertainty"},
    "Derivation": {"externalSource", "parameter", "qualityMetric", "software", "softwareVersion"},
    "Series": {"externalReference", "sampleID", "sampleStorage"},
    # GAP: dataset-level curation is invisible to the review gate.
    "DataSet": {"citation", "curation", "externalReference", "fittedModel"},
    "Citation": {"author", "identifier", "litType", "page", "url", "volume"},
    "Curation": {
        "confidence", "curator", "curatorOrcid", "date", "description",
        "sourceHash", "toolVersion",
    },
    "Document": {"externalReference", "sample"},
}


def _ir_fields() -> dict[str, set[str]]:
    if not _IR.exists():
        pytest.skip("fairfluids-neo4j/ not present")
    out: dict[str, set[str]] = {}
    for node in ast.parse(_IR.read_text()).body:
        if isinstance(node, ast.ClassDef) and node.name.endswith("IR"):
            out[node.name[:-2]] = {
                s.target.id for s in node.body
                if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
            }
    return out


def _schema_fields(stem: str) -> set[str]:
    cls = getattr(lib, _LIB_NAME.get(stem, stem))
    return {f for f in cls.model_fields if not f.startswith("ld_")}


@pytest.mark.parametrize("stem", sorted(_ir_fields() if _IR.exists() else []))
def test_every_schema_field_is_projected_or_declared_not_to_be(stem):
    ir = _ir_fields()[stem]
    undecided = _schema_fields(stem) - ir - NOT_PROJECTED.get(stem, set())
    assert not undecided, (
        f"{_LIB_NAME.get(stem, stem)} has fields the graph IR silently drops: "
        f"{sorted(undecided)}. Project them in fairfluids-neo4j/input_adapter.py, "
        "or add them to NOT_PROJECTED here with the reason."
    )


def test_the_not_projected_list_is_not_stale():
    ir = _ir_fields()
    stale = {
        stem: sorted(fields & ir.get(stem, set()))
        for stem, fields in NOT_PROJECTED.items()
        if fields & ir.get(stem, set())
    }
    assert not stale, f"now projected, remove from NOT_PROJECTED: {stale}"
