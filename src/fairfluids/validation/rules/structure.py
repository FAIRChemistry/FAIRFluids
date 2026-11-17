"""L1 — structural completeness (STR001).

Pydantic enforces the schema's required fields for documents built *through the
model*. The validator's whole point, though, is that it also works on foreign
JSON that Pydantic never saw — and there a missing ``datasetID`` or
``compoundID`` would otherwise pass silently, because the referential rules only
check the references that are actually present.

This rule is the dict-level mirror of the Pydantic requirement. The required
field set is **read off the generated model** rather than restated here, so it
tracks ``specifications/model3.3.md`` automatically and cannot drift.
"""

from __future__ import annotations

import inspect
from functools import lru_cache
from typing import Any, Iterator

from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule


@lru_cache(maxsize=1)
def required_fields() -> dict[str, tuple[str, ...]]:
    """``{class name: required field names}`` from the generated Pydantic model."""
    from pydantic import BaseModel

    from fairfluids.core import lib

    out: dict[str, tuple[str, ...]] = {}
    for name, cls in vars(lib).items():
        if not (inspect.isclass(cls) and issubclass(cls, BaseModel) and cls is not BaseModel):
            continue
        req = tuple(f for f, info in cls.model_fields.items() if info.is_required())
        if req:
            out[name] = req
    return out


def _nodes(doc: dict) -> Iterator[tuple[str, str, Any]]:
    """Yield ``(class name, json pointer, node)`` for every typed object."""

    def dv(values: Any, base: str, slot: str) -> Iterator[tuple[str, str, Any]]:
        for i, v in enumerate(values or []):
            yield "DimensionValue", base + json_pointer(slot, i), v

    for i, c in enumerate(doc.get("compound", []) or []):
        yield "Compound", json_pointer("compound", i), c
    for i, s in enumerate(doc.get("system", []) or []):
        base = json_pointer("system", i)
        yield "System", base, s
        for j, comp in enumerate(s.get("component", []) or []):
            yield "Component", base + json_pointer("component", j), comp
    for i, ss in enumerate(doc.get("stateSpace", []) or []):
        base = json_pointer("stateSpace", i)
        yield "StateSpace", base, ss
        for slot in ("inputDimension", "outputDimension"):
            for j, d in enumerate(ss.get(slot, []) or []):
                db = base + json_pointer(slot, j)
                yield "Dimension", db, d
                if not isinstance(d, dict):
                    continue
                mb = d.get("molarBasis")
                if isinstance(mb, dict):
                    yield "MolarBasis", db + json_pointer("molarBasis"), mb
                    for k, con in enumerate(mb.get("constituent", []) or []):
                        yield (
                            "MolarBasisConstituent",
                            db + json_pointer("molarBasis", "constituent", k),
                            con,
                        )
                for k, uc in enumerate(d.get("uncertaintyComponent", []) or []):
                    yield (
                        "UncertaintyComponent",
                        db + json_pointer("uncertaintyComponent", k),
                        uc,
                    )
    for i, m in enumerate(doc.get("method", []) or []):
        yield "Method", json_pointer("method", i), m
    for i, der in enumerate(doc.get("derivation", []) or []):
        yield "Derivation", json_pointer("derivation", i), der

    for i, ds in enumerate(doc.get("dataset", []) or []):
        dsb = json_pointer("dataset", i)
        yield "DataSet", dsb, ds
        for j, fm in enumerate(ds.get("fittedModel", []) or []):
            fmb = dsb + json_pointer("fittedModel", j)
            yield "FittedModel", fmb, fm
            for k, p in enumerate(fm.get("parameter", []) or []):
                yield "FittedParameter", fmb + json_pointer("parameter", k), p
            for k, v in enumerate(fm.get("variable", []) or []):
                yield "ModelVariable", fmb + json_pointer("variable", k), v
        for j, se in enumerate(ds.get("series", []) or []):
            seb = dsb + json_pointer("series", j)
            yield "Series", seb, se
            for k, cond in enumerate(se.get("condition", []) or []):
                cb = seb + json_pointer("condition", k)
                yield "Condition", cb, cond
                comp = cond.get("composition")
                if isinstance(comp, dict):
                    yield "Composition", cb + json_pointer("composition"), comp
                    for m_, e in enumerate(comp.get("entry", []) or []):
                        yield (
                            "CompositionEntry",
                            cb + json_pointer("composition", "entry", m_),
                            e,
                        )
            for k, dp in enumerate(se.get("datapoint", []) or []):
                pb = seb + json_pointer("datapoint", k)
                yield "DataPoint", pb, dp
                yield from dv(dp.get("inputValue"), pb, "inputValue")
                yield from dv(dp.get("outputValue"), pb, "outputValue")


@rule("STR001", level=1, severity=Severity.ERROR)
def str001_required_fields_present(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Every object carries the fields the schema declares required (R1.1)."""
    sev = cfg.severity_for("STR001", Severity.ERROR)
    required = required_fields()
    issues: list[Issue] = []
    for cls_name, path, node in _nodes(doc):
        if not isinstance(node, dict):
            continue
        for field_name in required.get(cls_name, ()):
            # `is None` on purpose: 0.0 is a legitimate value, and an absent key
            # and an explicit null are the same defect here.
            if node.get(field_name) is None:
                issues.append(
                    Issue(
                        "STR001",
                        sev,
                        path + json_pointer(field_name),
                        f"{cls_name}.{field_name} is required but missing",
                        {"class": cls_name, "field": field_name},
                    )
                )
    return issues
