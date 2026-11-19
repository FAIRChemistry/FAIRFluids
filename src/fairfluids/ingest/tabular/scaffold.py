"""Guess a mapping spec from a table's headers.

The guess is a starting point, never an authority: the scaffolded file is meant
to be read and corrected before it is used. Anything not recognised is mapped to
``role: ignore`` with a comment, so a wrong guess drops data loudly rather than
inventing a meaning for it.

Two header conventions are understood exactly (no guessing involved):

* ``quantity [unit]`` — e.g. ``density [kg/m3]``, ``T [K]``
* ``quantity(compound) [unit]`` — e.g. ``mole_fraction(water)``, ``u(density)``

These are what :mod:`fairfluids.ingest.tabular.template` emits, so a filled-in
template round-trips without a hand-written mapping.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Union

import pandas as pd

from fairfluids.core.lib import CompositionType, QuantityKind
from fairfluids.core.quantity_rules import AppliesTo, applies_to_rule
from fairfluids.core.units import SI_UNIT

from .engine import read_table
from .spec import ColumnSpec, TableSpec

#: Free-form header patterns -> (quantity, default UCUM). Deliberately short:
#: a longer list guesses more confidently and is wrong more often.
PATTERNS: list[tuple[str, str, str]] = [
    (r"^t\b|temperat|tempér|°c|\bk\b", "temperature", "K"),
    (r"press|druck|^p\b", "pressure", "kPa"),
    (r"dens|dichte|rho|ρ", "density", "kg/m3"),
    (r"kin.*vis|^nu\b|ν", "kinematic_viscosity", "mm2/s"),
    (r"vis|visk|eta|η", "viscosity", "mPa.s"),
    (r"conduct|leitf|kappa|κ", "electrical_conductivity", "mS/cm"),
    (r"surf.*tens|oberfl", "surface_tension", "mN/m"),
    (r"refract|brechung|\bn_?d\b", "refractive_index", "1"),
    (r"speed.*sound|schallg", "speed_of_sound", "m/s"),
    (r"heat.*cap|wärmekap", "specific_heat_capacity", "J.kg-1.K-1"),
]

#: Headers that name the sample rather than a measurement.
SAMPLE_PATTERNS = r"^(sample|probe|mixture|specimen|id|name|label)\b"

#: Spellings of units that show up in lab spreadsheets -> UCUM. Only exact,
#: unambiguous spellings: a wrong unit is a silent factor-1000 error, so an
#: unrecognised one must stop the guess rather than fall back to a default.
UNIT_ALIASES: dict[str, str] = {
    "k": "K",
    "°c": "Cel",
    "c": "Cel",
    "degc": "Cel",
    "celsius": "Cel",
    "kpa": "kPa",
    "mpa": "MPa",
    "pa": "Pa",
    "bar": "bar",
    "g/cm3": "g/cm3",
    "g cm-3": "g/cm3",
    "g/cm^3": "g/cm3",
    "g/ml": "g/cm3",
    "kg/m3": "kg/m3",
    "kg m-3": "kg/m3",
    "kg/m^3": "kg/m3",
    "mpa.s": "mPa.s",
    "mpa s": "mPa.s",
    "mpas": "mPa.s",
    "cp": "cP",
    "pa.s": "Pa.s",
    "pa s": "Pa.s",
    "mm2/s": "mm2/s",
    "mm2 s-1": "mm2/s",
    "cst": "mm2/s",
    "m2/s": "m2/s",
    "ms/cm": "mS/cm",
    "s/m": "S/m",
    "mn/m": "mN/m",
    "n/m": "N/m",
    "m/s": "m/s",
    "mol/kg": "mol/kg",
    "mol/l": "mol/L",
    "-": "1",
    "1": "1",
}

#: Where a free-form header hides its unit: "(°C)", "[K]", "/ g cm-3", ", kPa".
_UNIT_IN_HEADER = re.compile(r"[(\[]([^)\]]+)[)\]]\s*$|[/,]\s*([^/,]+?)\s*$")


def normalize_unit(text: Optional[str]) -> Optional[str]:
    """Map a spreadsheet unit spelling to UCUM, or None if it is not recognised."""
    if not text:
        return None
    key = str(text).strip().strip("[]()").lower().replace("·", ".").replace("−", "-")
    return UNIT_ALIASES.get(key) or UNIT_ALIASES.get(key.replace(" ", ""))


def _unit_from_header(header: str) -> tuple[Optional[str], Optional[str]]:
    """Return ``(ucum, raw)`` for the unit a free-form header carries."""
    m = _UNIT_IN_HEADER.search(str(header))
    if not m:
        return None, None
    raw = (m.group(1) or m.group(2) or "").strip()
    return normalize_unit(raw), raw or None

_HEADER = re.compile(
    r"^\s*(?P<quantity>[^(\[]+?)\s*(?:\(\s*(?P<compound>[^)]+?)\s*\))?\s*"
    r"(?:\[\s*(?P<unit>[^\]]+?)\s*\])?\s*$"
)

_QUANTITIES = {q.value for q in QuantityKind}
_FRACTIONS = {t.value for t in CompositionType}

#: Quantities for which a missing unit safely means "dimensionless": those
#: whose SI unit is 1. (ET(30) used to be listed here; it is an energy per
#: mole, reported in kcal/mol, and a bare number for it is not unitless.)
_DIMENSIONLESS = {q for q, unit in SI_UNIT.items() if unit == "1"}

#: Quantities that are properties (outputs) rather than state coordinates.
_STATE = {
    "temperature",
    "pressure",
    "mole_fraction",
    "mass_fraction",
    "volume_fraction",
    "molality",
    "molarity",
    "molar_concentration",
    "mass_concentration",
    "water_content_mass",
    "water_content_mole",
    "partial_pressure",
}


def parse_header(header: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Split ``quantity(compound) [unit]`` into its parts.

    Returns ``(quantity, compound, unit)``; the quantity is only returned when
    it is a real ``QuantityKind`` value, so free text falls through to the
    pattern matching.
    """
    m = _HEADER.match(str(header))
    if not m:
        return None, None, None
    raw = (m.group("quantity") or "").strip()
    canonical = raw.lower().replace(" ", "_").replace("-", "_")
    quantity = canonical if canonical in _QUANTITIES else None
    return quantity, m.group("compound"), m.group("unit")


def _guess_from_text(header: str) -> tuple[Optional[str], Optional[str]]:
    low = str(header).lower()
    for pattern, quantity, unit in PATTERNS:
        if re.search(pattern, low):
            return quantity, unit
    return None, None


def scaffold_spec(
    table: Union[str, Path, pd.DataFrame],
    *,
    compounds: Optional[list[str]] = None,
) -> tuple[TableSpec, list[str]]:
    """Infer a :class:`TableSpec` from *table*'s headers.

    Returns the spec and a list of human-readable notes about what was guessed
    and what could not be resolved.
    """
    df = read_table(table)
    notes: list[str] = []
    columns: dict[str, ColumnSpec] = {}
    seen_compounds: dict[str, dict] = {c: {} for c in (compounds or [])}

    # Uncertainty columns are recognised first so the column they qualify can
    # point at them.
    uncertainty_of: dict[str, str] = {}
    for col in df.columns:
        m = re.match(r"^\s*(?:u|σ|sd|std|error|unc)[\s_]*\(\s*([^)]+?)\s*\)\s*$", str(col), re.I)
        if m:
            uncertainty_of[m.group(1).strip()] = str(col)

    for col in df.columns:
        name = str(col)
        if name in uncertainty_of.values():
            columns[name] = ColumnSpec(role="uncertainty")
            continue

        quantity, compound, unit = parse_header(name)
        canonical = quantity is not None

        if not canonical:
            # Free-form header. A parenthesis here means a unit, not a compound
            # ("T (°C)"), so the parsed compound is discarded.
            compound = None
            quantity, _default_unit = _guess_from_text(name)
            unit, raw_unit = _unit_from_header(name)
            if quantity is None:
                if re.match(SAMPLE_PATTERNS, name.strip(), re.I):
                    columns[name] = ColumnSpec(role="series_key")
                    notes.append(f"{name!r}: treated as a sample label (series key)")
                else:
                    columns[name] = ColumnSpec(role="ignore")
                    notes.append(f"{name!r}: not recognised — set a role or leave it ignored")
                continue

            notes.append(f"{name!r}: guessed quantity {quantity!r} from the header text")
            if unit is None:
                # Never fall back to a default unit here: the header carries one
                # and we could not read it, so any default is a coin flip on the
                # scale of the values.
                columns[name] = ColumnSpec(role="ignore")
                notes.append(
                    f"{name!r}: unit {raw_unit!r} not recognised — left as `ignore`; "
                    f"set `role` and `unit` (UCUM) by hand"
                    if raw_unit
                    else f"{name!r}: no unit in the header — left as `ignore`; "
                    "add `unit` (UCUM) by hand"
                )
                continue

        # A fraction of a named compound is composition, not a plain input.
        if quantity in _FRACTIONS and compound:
            cid = _compound_id(compound, seen_compounds)
            columns[name] = ColumnSpec(role="composition", quantity=quantity, compound=cid)
            continue

        # So is a molality — but only per kg of *solvent*, and the header
        # cannot say whether the paper means that or per kg of solution (same
        # unit). Proposed, and flagged for the person to check.
        if quantity == "molality":
            if not compound or not unit:
                columns[name] = ColumnSpec(role="ignore")
                notes.append(
                    f"{name!r}: a molality needs its `compound` and `unit` (mol/kg) — "
                    "map it as `role: composition` by hand"
                )
                continue
            cid = _compound_id(compound, seen_compounds)
            columns[name] = ColumnSpec(
                role="composition", quantity=quantity, unit=unit, compound=cid,
                uncertainty=uncertainty_of.get(name),
            )
            notes.append(
                f"{name!r}: mapped as a molality of {cid!r} (per kg of solvent). Check "
                "the paper: an amount per kg of *solution* has the same unit and is a "
                "different quantity. Name the solvent under `solvent:` if more than "
                "one compound is left."
            )
            continue

        cid = _compound_id(compound, seen_compounds) if compound else None
        if cid is None and applies_to_rule(quantity) is AppliesTo.REQUIRED:
            notes.append(
                f"{name!r}: quantity {quantity!r} needs a `compound` — add it to the mapping"
            )

        if not unit:
            if quantity in _DIMENSIONLESS:
                unit = "1"
            else:
                columns[name] = ColumnSpec(role="ignore")
                notes.append(
                    f"{name!r}: {quantity!r} has no unit in the header — left as "
                    "`ignore`; add `unit` (UCUM) by hand"
                )
                continue

        columns[name] = ColumnSpec(
            role="input" if quantity in _STATE else "output",
            quantity=quantity,
            unit=unit,
            compound=cid,
            uncertainty=uncertainty_of.get(name),
        )

    spec = TableSpec(
        compounds={cid: props for cid, props in seen_compounds.items()},  # type: ignore[arg-type]
        columns=columns,
    )
    return spec, notes


def _compound_id(name: str, registry: dict[str, dict]) -> str:
    cid = re.sub(r"[^a-z0-9_-]+", "_", str(name).lower()).strip("_") or "compound"
    if not cid[0].isalpha():
        cid = f"c_{cid}"
    registry.setdefault(cid, {"commonName": name} if name != cid else {})
    return cid
