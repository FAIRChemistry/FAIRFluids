"""Derived fluid identity — System + composition-bin + phase.

The schema deliberately does not mint a global fluid id. Same mixture, same
composition (to reported precision), same phase is one fluid across papers;
that identity is a consumer projection, not a document fact.

The key function is the single implementation. The Neo4j loader materialises
it as ``:FluidIdentity`` nodes; an offline store (Project 06/09) can reuse
the same key without a graph.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping

# Reported mole fractions typically carry 3–4 decimals. Binning at 4 keeps
# 0.3000 and 0.30004 together and still separates 0.30 from 0.31.
COMPOSITION_DECIMALS = 4


def bin_fraction(value: float, *, decimals: int = COMPOSITION_DECIMALS) -> float:
    """Round a mole fraction to the composition-bin precision."""

    return round(float(value), decimals)


def fluid_identity_key(
    *,
    system_key: str,
    fractions: Mapping[str, float],
    phase: str | None = None,
    decimals: int = COMPOSITION_DECIMALS,
) -> str:
    """Stable key for one fluid: membership + binned composition + phase.

    *fractions* is keyed by the same compound identity used in the graph
    (``inchi:…`` or ``fallback:doc:id``), not by document-local compoundIDs.
    Zero and missing components are equivalent (absence encodes zero).
    """

    binned = []
    for identity, value in fractions.items():
        fraction = bin_fraction(value, decimals=decimals)
        if fraction <= 0.0:
            continue
        binned.append(f"{identity}={fraction:.{decimals}f}")
    composition = ";".join(sorted(binned))
    phase_token = (phase or "").strip().lower()
    signature = f"{system_key}|{composition}|phase={phase_token}"
    digest = hashlib.sha256(signature.encode("utf-8")).hexdigest()
    return f"fluid:{digest}"


def composition_signature(
    fractions: Mapping[str, float],
    *,
    decimals: int = COMPOSITION_DECIMALS,
) -> str:
    """Human-readable binned composition, sorted by compound identity."""

    parts = []
    for identity, value in sorted(fractions.items()):
        fraction = bin_fraction(value, decimals=decimals)
        if fraction <= 0.0:
            continue
        parts.append(f"{identity}={fraction:.{decimals}f}")
    return ";".join(parts)


__all__ = [
    "COMPOSITION_DECIMALS",
    "bin_fraction",
    "composition_signature",
    "fluid_identity_key",
]
