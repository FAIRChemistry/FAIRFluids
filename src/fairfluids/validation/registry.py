"""Rule registry and the ``@rule`` decorator.

Each rule is a pure function ``(doc, idx, cfg) -> list[Issue]`` that registers
itself with a code, a layer (L0..L7 from the architecture doc) and a *nominal*
severity. The decorator returns the original function unchanged, so rules stay
directly unit-testable; registration is a side effect that fires when the rule
module is imported.

A rule may emit issues of *different* severities (e.g. ``CMP001`` reports an
ERROR for a sum > 1 but only INFO for an intentionally partial composition).
The nominal severity is the rule's typical grade and the target of
``Config.severity_overrides``; rules pick the effective grade per issue via
``cfg.severity_for(code, nominal)``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from fairfluids.validation.model import Config, Issue, Severity

if TYPE_CHECKING:
    from fairfluids.validation.index import Indexes

RuleFunc = Callable[[dict, "Indexes", Config], list[Issue]]


@dataclass(frozen=True)
class Rule:
    code: str
    level: int
    severity: Severity  # nominal / default grade
    func: RuleFunc

    def __call__(self, doc: dict, idx: "Indexes", cfg: Config) -> list[Issue]:
        return self.func(doc, idx, cfg)


RULES: list[Rule] = []


def rule(code: str, *, level: int, severity: Severity) -> Callable[[RuleFunc], RuleFunc]:
    """Register *func* as a validation rule and return it unchanged."""

    def decorator(func: RuleFunc) -> RuleFunc:
        if any(r.code == code for r in RULES):
            raise ValueError(f"duplicate rule code: {code!r}")
        RULES.append(Rule(code=code, level=level, severity=severity, func=func))
        return func

    return decorator


def enabled_rules(cfg: Config) -> list[Rule]:
    """Rules to run for *cfg*, ordered by (level, code) — low/cheap first."""
    rs = [r for r in RULES if r.level <= cfg.max_level and cfg.is_enabled(r.code)]
    return sorted(rs, key=lambda r: (r.level, r.code))
