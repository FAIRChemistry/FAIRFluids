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
        cfg.max_level = level

    # Importing the rules package triggers rule registration (decorator side
    # effect). Done lazily so importing the model types stays cheap.
    from fairfluids.validation import rules  # noqa: F401

    doc = as_dict(document)
    idx = Indexes(doc)

    report = Report()
    l1_failed = False
    for r in enabled_rules(cfg):
        # L7 is opt-in (external lookups / ontology resolution).
        if r.level >= 7 and not cfg.allow_external:
            continue
        # Short-circuit: a broken reference (L1) makes L>=2 rules moot.
        if cfg.short_circuit and r.level >= 2 and l1_failed:
            continue
        issues = r(doc, idx, cfg)
        report.extend(issues)
        if r.level == 1 and any(i.severity is Severity.ERROR for i in issues):
            l1_failed = True

    return report
