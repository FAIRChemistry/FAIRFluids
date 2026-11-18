"""Molar ratios ("1:8", "1:4:2.5") → mole fractions.

Papers on deep eutectic solvents almost never print mole fractions. They print
the ratio the mixture was *prepared* at — "BETCl:GLY 1:8" — usually in a
formulation table, while the measurements sit in another.

Converting that is arithmetic, not judgement, so it belongs in code:
``x_i = r_i / Σr``. The mapping only says which compound each position refers
to. A model that types 0.1111 into a mapping has done a calculation nobody can
check against the paper; a model that says "position 1 is betcl" has made a
statement the formulation table either supports or does not.

The arithmetic itself is :mod:`fairfluids.core.composition`, which already
handles the n-ary case and is used by the ThermoML ingest for the same purpose.
"""

from __future__ import annotations

import re
from typing import Any, Optional

#: ``1:8``, ``1 : 4 : 2.5``, ``1/8`` — the separators papers actually use.
_SEPARATOR = re.compile(r"\s*[:/]\s*")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")


class RatioError(ValueError):
    """A molar ratio cannot be read, or does not describe the components."""


def parse_ratio(text: Any) -> list[float]:
    """Read ``"1:8"`` as ``[1.0, 8.0]``.

    Nothing is inferred: every position must be a non-negative number, and a
    ratio of one part is not a ratio.
    """
    if text is None:
        raise RatioError("the molar ratio cell is empty")
    raw = str(text).strip()
    if not raw:
        raise RatioError("the molar ratio cell is empty")

    parts = _SEPARATOR.split(raw)
    if len(parts) < 2:
        raise RatioError(
            f"{raw!r} is not a molar ratio; expected something like '1:8' or '1:4:2.5'"
        )

    values = []
    for part in parts:
        if not _NUMBER.match(part):
            raise RatioError(f"{raw!r}: {part!r} is not a number")
        values.append(float(part))

    if sum(values) <= 0:
        raise RatioError(f"{raw!r}: the parts sum to zero")
    return values


def mole_fractions_from_ratio(parts: list[float], components: list[str]) -> dict[str, float]:
    """Mole fractions of a mixture prepared at the amount ratio *parts*.

    ``components`` names the compound at each position, in the same order.
    """
    if len(parts) != len(components):
        raise RatioError(
            f"the ratio has {len(parts)} part(s) but {len(components)} component(s) "
            f"were named: {components}. Each position needs exactly one compound."
        )
    if len(set(components)) != len(components):
        raise RatioError(f"a compound is named twice in {components}")

    from fairfluids.core.composition import (
        mole_fractions_from_solute_solvent_amount_ratios,
    )

    # The converter works in amount ratios against one reference component;
    # the last position is as good a reference as any, and the result is the
    # same r_i / Σr either way.
    reference = components[-1]
    reference_amount = parts[-1]
    if reference_amount <= 0:
        raise RatioError(
            f"the reference component {reference!r} has a zero part in the ratio; "
            "a component that is absent should not be named"
        )

    solute_ratios = {
        compound: amount / reference_amount
        for compound, amount in zip(components[:-1], parts[:-1], strict=True)
    }
    return mole_fractions_from_solute_solvent_amount_ratios(
        solute_ratios, reference, list(components)
    )


def resolve_components(
    names: list[Any], compound_names: dict[str, str], *, where: str
) -> list[str]:
    """Map the compound names printed in a table to declared compoundIDs.

    Matching is exact after case-folding and whitespace collapse, and an
    unmapped name is an error naming it. Guessing that "Glycolic acid
    (hydroxyacetic acid)" is the ``ga`` in the mapping is precisely the kind of
    inference that has to stay with the person writing it.
    """
    if not compound_names:
        raise RatioError(
            f"{where}: the components are read from table cells, so the mapping "
            "needs a `compound_names:` block mapping the printed names to "
            "compoundIDs"
        )

    lookup = {_norm(name): cid for name, cid in compound_names.items()}
    resolved, missing = [], []
    for name in names:
        key = _norm(name)
        if key in lookup:
            resolved.append(lookup[key])
        else:
            missing.append(str(name))
    if missing:
        raise RatioError(
            f"{where}: no compoundID declared for {missing}. Add them to "
            f"`compound_names:` (known: {sorted(compound_names)})"
        )
    return resolved


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().casefold()


def describe(parts: list[float], components: list[str]) -> Optional[str]:
    """``"1:8 (betcl:gly)"`` — for a preview a person can check against the paper."""
    if not parts or not components:
        return None
    ratio = ":".join(f"{p:g}" for p in parts)
    return f"{ratio} ({':'.join(components)})"
