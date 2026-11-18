"""Core data types of the semantic validator: :class:`Severity`, :class:`Issue`,
:class:`Report`, :class:`Config`, and the RFC 6901 JSON-Pointer helper.

A rule is a pure function ``(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]``.
Every :class:`Issue` carries a machine-readable ``code`` (e.g. ``"CMP001"``), a
``severity``, a JSON-Pointer ``path`` into the document (so UIs/CI jump straight
to the offending node), a human ``message``, and a ``context`` dict of the
values that tripped the rule (expected vs. found, IDs …).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Iterator


class Severity(IntEnum):
    """Ordered so ``max(...)`` and comparisons work: INFO < WARNING < ERROR."""

    INFO = 0
    WARNING = 1
    ERROR = 2

    def __str__(self) -> str:  # "ERROR" not "Severity.ERROR"
        return self.name


def json_pointer(*parts: Any) -> str:
    """Build an RFC 6901 JSON Pointer from path segments.

    Ints are array indices; strings are keys with ``~``/``/`` escaped.
    ``json_pointer("dataset", 0, "series", 2)`` -> ``"/dataset/0/series/2"``.
    ``json_pointer()`` -> ``""`` (the whole-document pointer).
    """
    out = []
    for p in parts:
        token = str(p).replace("~", "~0").replace("/", "~1")
        out.append(token)
    return "".join("/" + t for t in out)


@dataclass(frozen=True)
class Issue:
    """One validation finding at one location."""

    code: str
    severity: Severity
    path: str
    message: str
    context: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": str(self.severity),
            "path": self.path,
            "message": self.message,
            "context": self.context,
        }

    def __str__(self) -> str:
        return f"[{self.severity}] {self.code} {self.path}: {self.message}"


@dataclass
class Report:
    """The result of validating one document."""

    issues: list[Issue] = field(default_factory=list)

    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]

    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.WARNING]

    def infos(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.INFO]

    def ok(self) -> bool:
        """True when there are no ERROR-level issues."""
        return not any(i.severity is Severity.ERROR for i in self.issues)

    def to_json(self) -> list[dict]:
        return [i.to_dict() for i in self.issues]

    def group_by_code(self) -> dict[str, list[Issue]]:
        out: dict[str, list[Issue]] = {}
        for i in self.issues:
            out.setdefault(i.code, []).append(i)
        return out

    def extend(self, issues: list[Issue]) -> None:
        self.issues.extend(issues)

    def __len__(self) -> int:
        return len(self.issues)

    def __iter__(self) -> Iterator[Issue]:
        return iter(self.issues)

    def __bool__(self) -> bool:
        """Truthy means *clean* (no errors) — mirrors :meth:`ok`."""
        return self.ok()


@dataclass
class Config:
    """Tunable policy for a validation run.

    ``max_level`` caps which rule layers run (L0..L7 from the architecture doc).
    ``severity_overrides`` re-grades a rule by code (e.g. ``{"CMP001": INFO}``
    for an exploratory pipeline). ``disabled`` switches rules off entirely.
    ``short_circuit`` drops higher-level findings within a scope once L1
    reference integrity fails there (a dangling reference makes L>=2 moot).
    The scope is the DataSet the broken reference sits in; a break outside any
    DataSet (a define-once entity) silences L>=2 for the whole document. A
    missing required field (STR001) never short-circuits — that is the normal
    state of a document still being written.
    ``raise_rule_errors`` re-raises an exception from inside a rule instead of
    reporting it as an ``INT001`` ERROR; tests set it so a crash fails loudly.
    """

    max_level: int = 7
    disabled: set[str] = field(default_factory=set)
    severity_overrides: dict[str, Severity] = field(default_factory=dict)
    short_circuit: bool = True
    raise_rule_errors: bool = False

    # L7 (external/ontology) rules are opt-in — off by default so the validator
    # stays offline and side-effect-free unless explicitly asked to reach out.
    allow_external: bool = False

    # Rule-specific tolerances.
    composition_tol: float = 1e-6

    def severity_for(self, code: str, default: Severity) -> Severity:
        return self.severity_overrides.get(code, default)

    def is_enabled(self, code: str) -> bool:
        return code not in self.disabled
