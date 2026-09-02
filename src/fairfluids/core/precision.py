"""Reported-precision helpers, shared by the ingest and the validator.

A composition (or any fraction set) reported to limited decimal precision has a
rounding budget: a value quoted to ``d`` decimals carries an error ≤ ``0.5·10⁻ᵈ``.
Summing such values, the largest deviation from 1 explainable purely by rounding
is the sum of those per-value budgets. Both the ThermoML ingest (deciding whether
Σ>1 is a genuine inconsistency worth dropping) and the validator (rule CMP001)
use this so "Σ=1 within the data's own precision" is accepted while real
blow-ups stay flagged — no blunt global tolerance.
"""

from __future__ import annotations


def decimals(v: float, cap: int = 12) -> int:
    """Reported decimal places of *v* from its shortest round-trip repr.
    Scientific notation (very small/large) is treated as full precision."""
    s = repr(float(v))
    if "e" in s or "E" in s:
        return cap
    return min(len(s.split(".")[1]), cap) if "." in s else 0


def rounding_budget(values, floor: float = 0.0) -> float:
    """Largest ``|Σ − 1|`` explainable by the reported precision of *values*.

    ``Σᵢ 0.5·10⁻ᵈⁱ`` where ``dᵢ`` is the decimals of value *i*, floored at
    *floor* (so an exact/high-precision composition keeps a strict tolerance)."""
    budget = sum(0.5 * 10 ** (-decimals(v)) for v in values)
    return max(budget, floor)
