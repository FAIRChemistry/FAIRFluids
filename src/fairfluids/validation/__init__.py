"""Semantic validator for FAIRFluids v3.3 documents.

Pydantic enforces *structure* (types, enums, required fields — layer L0). This
package adds the schema's semantic **MUST** invariants (reference integrity,
composition sums and axis binding, ``appliesTo`` rules, condition forms,
phase-encoding coherence, uncertainty budgets, …) as a graded, diagnostic
:class:`~validation.model.Report` over the *serialized dict*, so foreign
documents are checkable too.

Usage::

    from fairfluids.validation import validate
    report = validate(document)          # model | dict | path
    if not report.ok():
        for issue in report.errors():
            print(issue)

See ``docs/validator-architecture.md`` for the layer model and rule catalogue.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Optional

from fairfluids.validation.index import DocLike, Indexes, as_dict
from fairfluids.validation.model import Config, Issue, Report, Severity, json_pointer
from fairfluids.validation.registry import Rule, enabled_rules, rule

__all__ = [
    "validate",
    "Config",
    "Report",
    "Issue",
    "Severity",
    "Indexes",
    "Rule",
    "rule",
    "json_pointer",
]


def validate(
    document: DocLike,
    *,
    level: Optional[int] = None,
    config: Optional[Config] = None,
) -> Report:
    """Validate *document* and return a :class:`Report`.

    ``document`` may be a :class:`FAIRFluidsDocument`, a plain dict, or a path
    to a JSON file. ``level`` caps the highest rule layer to run (L0..L7);
    ``config`` supplies severity overrides, disabled rules and tolerances.
    """
    cfg = config or Config()
    if level is not None:
        cfg = dataclasses.replace(cfg, max_level=level)  # never mutate the caller's

    # Importing the rules package triggers rule registration (decorator side
    # effect). Done lazily so importing the model types stays cheap.
    from fairfluids.validation import rules  # noqa: F401

    doc = as_dict(document)
    report = Report()
    try:
        idx = Indexes(doc, from_model=hasattr(document, "model_dump"))
    except Exception as exc:
        if cfg.raise_rule_errors:
            raise
        report.extend([_internal_error("the document index", exc)])
        return report

    broken_scopes: set[str] = set()  # "/dataset/<i>" prefixes, or "" for all
    for r in enabled_rules(cfg):
        # L7 is opt-in (external lookups / ontology resolution).
        if r.level >= 7 and not cfg.allow_external:
            continue
        if cfg.short_circuit and r.level >= 2 and "" in broken_scopes:
            continue
        try:
            issues = r(doc, idx, cfg)
        except Exception as exc:
            if cfg.raise_rule_errors:
                raise
            issues = [_internal_error(f"rule {r.code}", exc)]
        if cfg.short_circuit and r.level >= 2 and broken_scopes:
            issues = [i for i in issues if _scope_of(i.path) not in broken_scopes]
        report.extend(issues)
        if r.level == 1 and r.code not in _NO_SHORT_CIRCUIT:
            broken_scopes |= {
                _scope_of(i.path) for i in issues if i.severity is Severity.ERROR
            }

    return report


# A missing required field or list is the normal state of a document being authored;
# it must not blind the rules that say what else is missing.
_NO_SHORT_CIRCUIT = frozenset({"STR001", "STR002"})

_DATASET_SCOPE = re.compile(r"^/dataset/\d+")


def _scope_of(path: str) -> str:
    """The DataSet a finding sits in, or "" when it is document-wide."""
    match = _DATASET_SCOPE.match(path or "")
    return match.group(0) if match else ""


def _internal_error(where: str, exc: Exception) -> Issue:
    """A rule that crashed reports it instead of crashing ``validate()``.

    Foreign or half-built documents reach shapes no rule anticipated (a dict
    where a list belongs, a number where an ID belongs). The report says which
    rule could not read the document, and the other rules still run.
    """
    return Issue(
        "INT001",
        Severity.ERROR,
        "",
        f"{where} could not read the document ({type(exc).__name__}: {exc}); "
        "its shape does not match the schema there",
        {"exception": type(exc).__name__},
    )
