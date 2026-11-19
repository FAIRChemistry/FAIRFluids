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


@rule("STR001", level=1, severity=Severity.ERROR)
def str001_required_fields_present(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Every object carries the fields the schema declares required (R1.1)."""
    sev = cfg.severity_for("STR001", Severity.ERROR)
    required = required_fields()
    issues: list[Issue] = []
    # Every object, wherever the model places it (core.walk): a hand-written
    # map of class -> location here used to miss e.g. FittedModel.appliesTo.
    for walked in idx.all_nodes():
        cls_name, path, node = walked.cls, walked.pointer, walked.value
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


# ---------------------------------------------------------------------------
# STR000 — the document has the schema's shape (L0)
# ---------------------------------------------------------------------------


@rule("STR000", level=0, severity=Severity.ERROR)
def str000_schema_shape(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Types and enum values are the schema's (L0).

    Pydantic checks these for a document built through the model — and for
    nothing else: a foreign or hand-edited dict with ``"quantity": "densty"``,
    an uncertainty type ``"expanded"`` or a value ``"abc"`` passed every rule
    with zero issues, because the rules read the dict and enum membership lives
    only in Pydantic. This runs the generated model over the dict and reports
    each of its errors at its JSON Pointer. A document that came in as a model
    instance was validated on construction and is not checked twice.
    """
    if idx.from_model:
        return []
    from pydantic import ValidationError

    from fairfluids.core.lib import FAIRFluidsDocument

    sev = cfg.severity_for("STR000", Severity.ERROR)
    try:
        FAIRFluidsDocument.model_validate(doc)
    except ValidationError as exc:
        return [
            Issue(
                "STR000",
                sev,
                json_pointer(*err["loc"]),
                f"{err['msg']} (got {_short(err.get('input'))})",
                {"type": err["type"]},
            )
            for err in exc.errors()
        ]
    return []


def _short(value: object, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# STR002 — required lists are not empty (L1)
# ---------------------------------------------------------------------------

#: List fields the spec marks required (``__field__`` with a ``Type: X[]``).
#: md-models turns a required list into ``default_factory=list``, so the
#: generated model cannot say which lists are required; this table does, and
#: ``tests/test_validation.py`` re-reads it from ``specifications/model3.3.md``.
REQUIRED_LISTS: dict[str, tuple[str, ...]] = {
    "StateSpace": ("inputDimension", "outputDimension"),
    "MolarBasis": ("constituent",),
    "Composition": ("entry",),
    "FittedModel": ("parameter",),
}


#: Required by the spec but not enforced yet — each an open schema decision.
#: StateSpace.inputDimension: a melting point, boiling point or transition
#: enthalpy of a pure compound is one value with no state variable (an R^0
#: state space); 28 of 150 sampled ThermoML corpus documents have one. Whether
#: the spec relaxes "at least one input dimension" or the ingest must declare
#: an axis is a v3.4 decision (architecture audit 2026-11-18, Phase 2).
NOT_ENFORCED: frozenset[tuple[str, str]] = frozenset({("StateSpace", "inputDimension")})


@rule("STR002", level=1, severity=Severity.ERROR)
def str002_required_lists_not_empty(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A list the schema requires has at least one element (R1.1)."""
    sev = cfg.severity_for("STR002", Severity.ERROR)
    issues: list[Issue] = []
    for cls_name, fields in REQUIRED_LISTS.items():
        for node in idx.nodes_of(cls_name):
            for field_name in fields:
                if (cls_name, field_name) in NOT_ENFORCED:
                    continue
                if not node.value.get(field_name):
                    issues.append(
                        Issue(
                            "STR002",
                            sev,
                            node.pointer + json_pointer(field_name),
                            f"{cls_name}.{field_name} is required and must not be empty",
                            {"class": cls_name, "field": field_name},
                        )
                    )
    return issues


# ---------------------------------------------------------------------------
# STR003 — no fields the schema does not have (L0)
# ---------------------------------------------------------------------------


@lru_cache(maxsize=None)
def _known_keys(cls_name: str) -> frozenset[str]:
    from fairfluids.core import lib

    cls = getattr(lib, cls_name, None)
    if cls is None:
        return frozenset()
    keys: set[str] = set()
    for name, info in cls.model_fields.items():
        keys.add(name)
        if info.serialization_alias:
            keys.add(info.serialization_alias)
        if info.alias:
            keys.add(info.alias)
    return frozenset(keys)


@rule("STR003", level=0, severity=Severity.WARNING)
def str003_unknown_fields(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """A key the schema does not define is ignored by every reader — say so.

    A top-level ``"datasets"`` instead of ``"dataset"`` used to make the whole
    document's data invisible without a single issue.
    """
    sev = cfg.severity_for("STR003", Severity.WARNING)
    issues: list[Issue] = []
    for node in idx.all_nodes():
        known = _known_keys(node.cls)
        for key in node.value:
            if key not in known:
                issues.append(
                    Issue(
                        "STR003",
                        sev,
                        node.pointer + json_pointer(key),
                        f"{node.cls} has no field {key!r}; every reader ignores it",
                        {"class": node.cls, "field": key},
                    )
                )
    return issues


# ---------------------------------------------------------------------------
# STR004 — identifiers follow the spec's Identifier pattern (L1)
# ---------------------------------------------------------------------------


@rule("STR004", level=1, severity=Severity.WARNING)
def str004_identifier_pattern(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """Every identifier matches ``^[a-z][a-z0-9_-]*$`` (model3.3.md § Identifier).

    Checked where an identifier is *defined* (core.identity.ID_SCOPES); a
    reference to it is held to the definition by the REF rules. A WARNING for
    now, and ``documentID`` is left out: the ThermoML ingest uses the DOI there,
    the graph keys documents by it, and the spec's own examples ('T', a UUID)
    break the pattern — an open schema decision (architecture audit §7.7).
    """
    from fairfluids.core.identity import ID_SCOPES, IDENTIFIER_PATTERN

    sev = cfg.severity_for("STR004", Severity.WARNING)
    issues: list[Issue] = []
    for cls_name, (id_field, _scope) in ID_SCOPES.items():
        for node in idx.nodes_of(cls_name):
            value = node.value.get(id_field)
            if isinstance(value, str) and not IDENTIFIER_PATTERN.match(value):
                issues.append(
                    Issue(
                        "STR004",
                        sev,
                        node.pointer + json_pointer(id_field),
                        f"{cls_name}.{id_field} {value!r} is not an Identifier "
                        "(lowercase, starting with a letter: ^[a-z][a-z0-9_-]*$)",
                        {"class": cls_name, "field": id_field, "value": value},
                    )
                )
    return issues
