"""Offline molar mass from a molecular formula.

ThermoML deposits almost always carry ``sFormulaMolec`` (a Hill-notation
molecular formula, e.g. ``C2H6O``). That is enough to compute a molar mass with
no network access, which in turn unlocks the mass-fraction / molality → mole
fraction conversions for the bulk of the corpus. PubChem enrichment remains the
path for identifiers/InChI and for the rare compound whose formula is missing.
"""

from __future__ import annotations

import re
from typing import Optional

# IUPAC 2021 standard atomic weights (g/mol) for elements seen in the corpus.
# Extend as needed — an unknown element makes the whole formula unresolvable
# (returns None) rather than silently undercounting.
ATOMIC_WEIGHTS: dict[str, float] = {
    "H": 1.008, "D": 2.014, "He": 4.0026, "Li": 6.94, "Be": 9.0122,
    "B": 10.81, "C": 12.011, "N": 14.007, "O": 15.999, "F": 18.998,
    "Ne": 20.180, "Na": 22.990, "Mg": 24.305, "Al": 26.982, "Si": 28.085,
    "P": 30.974, "S": 32.06, "Cl": 35.45, "Ar": 39.948, "K": 39.098,
    "Ca": 40.078, "Sc": 44.956, "Ti": 47.867, "V": 50.942, "Cr": 51.996,
    "Mn": 54.938, "Fe": 55.845, "Co": 58.933, "Ni": 58.693, "Cu": 63.546,
    "Zn": 65.38, "Ga": 69.723, "Ge": 72.630, "As": 74.922, "Se": 78.971,
    "Br": 79.904, "Kr": 83.798, "Rb": 85.468, "Sr": 87.62, "Y": 88.906,
    "Zr": 91.224, "Nb": 92.906, "Mo": 95.95, "Ag": 107.868, "Cd": 112.414,
    "In": 114.818, "Sn": 118.710, "Sb": 121.760, "Te": 127.60, "I": 126.904,
    "Xe": 131.293, "Cs": 132.905, "Ba": 137.327, "La": 138.905, "Ce": 140.116,
    "Hf": 178.486, "Ta": 180.948, "W": 183.84, "Re": 186.207, "Os": 190.23,
    "Ir": 192.217, "Pt": 195.084, "Au": 196.967, "Hg": 200.592, "Tl": 204.38,
    "Pb": 207.2, "Bi": 208.980, "Nd": 144.242, "Sm": 150.36, "Eu": 151.964,
    "Gd": 157.25, "Yb": 173.045,
}

# Trailing ionic charge, e.g. "+", "-", "2+", "3-" (electron mass is negligible).
_CHARGE = re.compile(r"(\d*[+-]+|[+-]+\d*)$")

# One token: an element (symbol + optional count), an opening paren, or a
# closing paren with an optional group multiplier.
_TOKEN = re.compile(r"(?P<elem>[A-Z][a-z]?)(?P<n>\d*)|(?P<open>\()|(?P<close>\))(?P<mult>\d*)")


def molar_mass_from_formula(formula: Optional[str]) -> Optional[float]:
    """Return the molar mass (g/mol) of a Hill-notation formula, or ``None``.

    Handles nested parentheses and group multipliers (``Ca(NO3)2``). Dot-notation
    hydrates/salts and any unrecognised element or stray character yield ``None``
    so the caller can fall back rather than silently miscount.
    """
    if not formula:
        return None
    text = formula.strip()
    if not text or "." in text or "," in text:
        return None  # hydrates / salts with dot notation: don't guess
    text = _CHARGE.sub("", text)  # ionic species: drop the charge, keep the mass
    if not text:
        return None

    # Stack of element→count maps, one frame per open parenthesis.
    stack: list[dict[str, int]] = [{}]
    pos = 0
    for m in _TOKEN.finditer(text):
        if m.start() != pos:
            return None  # unparseable character between tokens
        pos = m.end()
        if m.group("open"):
            stack.append({})
        elif m.group("close"):
            if len(stack) == 1:
                return None  # unbalanced ')'
            group = stack.pop()
            mult = int(m.group("mult")) if m.group("mult") else 1
            for e, c in group.items():
                stack[-1][e] = stack[-1].get(e, 0) + c * mult
        else:
            elem = m.group("elem")
            if elem not in ATOMIC_WEIGHTS:
                return None
            n = int(m.group("n")) if m.group("n") else 1
            stack[-1][elem] = stack[-1].get(elem, 0) + n

    if pos != len(text) or len(stack) != 1:
        return None

    total = sum(ATOMIC_WEIGHTS[e] * c for e, c in stack[0].items())
    return round(total, 4) if total > 0 else None


__all__ = ["molar_mass_from_formula", "ATOMIC_WEIGHTS"]
