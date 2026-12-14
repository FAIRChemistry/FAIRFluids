"""The one unit registry: UCUM code → QUDT IRI, SI factor, dimension.

Every other place that knows something about units reads it from here:

* ``semantics/qudt_units.json`` — **generated** from the QUDT vocabulary by
  ``semantics/gen_units.py`` and checked against it by ``verify_qudt`` — is the
  base. Each entry carries the QUDT IRI, a multiplier ``m`` and offset ``o`` to
  SI (``si = value * m + o``) and a dimension vector ``d``.
* :func:`ucum_key` matches a code on its meaning, not its spelling: QUDT 3.x
  lists one ucumCode per unit (``kPa.K-1``), the writers emit ``kPa/K``.
* :data:`ALIASES` accepts friendly spellings (``°C``, ``cP``) on input.
* :data:`COMPOSED` covers units the ThermoML corpus uses that QUDT has no
  individual for. Their factor and dimension are *computed* from table units
  (``/kPa`` = ``kPa``⁻¹), never typed in; they convert, but have no IRI.
* :data:`SI_UNIT` gives, per :class:`~fairfluids.core.lib.QuantityKind`, the
  coherent SI unit — and with it the quantity's **dimension**. Consumer tables
  that pick a different unit for display or storage (the graph keeps pressure
  in kPa) are checked against it by test, so a unit of the wrong dimension for
  its quantity cannot sit in any of them.

This module is stdlib-only and base runtime.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

__all__ = [
    "ALIASES",
    "COMPOSED",
    "SI_UNIT",
    "IncompatibleUnitsError",
    "Unit",
    "compatible",
    "convert",
    "dimension",
    "known",
    "qudt_iri",
    "resolve",
    "scale_factor",
    "si_unit",
    "ucum_key",
]

_TABLE_PATH = Path(__file__).resolve().parents[1] / "semantics" / "qudt_units.json"


class IncompatibleUnitsError(ValueError):
    """Raised when two units have different physical dimensions."""


@dataclass(frozen=True)
class Unit:
    """One resolved unit. ``iri`` is a ``unit:`` CURIE, or ``None`` when QUDT
    has no individual for it (a :data:`COMPOSED` unit)."""

    code: str
    iri: Optional[str]
    m: float
    o: float
    d: str


# Friendly input spellings -> UCUM.
ALIASES: dict[str, str] = {
    "°C": "Cel",
    "degC": "Cel",
    "C": "Cel",
    "celsius": "Cel",
    "mPas": "mPa.s",
    "cP": "mPa.s",  # 1 cP = 1 mPa.s exactly
    "cp": "mPa.s",
    "Pas": "Pa.s",
    "K-1": "/K",
    "g/ml": "g/cm3",
}

# Units with no QUDT individual: UCUM code -> {table unit: exponent}.
COMPOSED: dict[str, dict[str, int]] = {
    "/kPa": {"kPa": -1},
    "K/kPa": {"K": 1, "kPa": -1},
    "m6.mol-2": {"m": 6, "mol": -2},
    "kPa.dm3/mol": {"kPa": 1, "dm3": 1, "mol": -1},
    "kPa.kg/mol": {"kPa": 1, "kg": 1, "mol": -1},
    "kPa.m3/mol": {"kPa": 1, "m3": 1, "mol": -1},
    "Pa.kg/mol": {"Pa": 1, "kg": 1, "mol": -1},
    "Pa.m3/mol": {"Pa": 1, "m3": 1, "mol": -1},
}

# One row per QuantityKind: its coherent SI unit, which fixes its dimension.
# Reaction-dependent dimensions follow the corpus convention (an equilibrium
# constant in terms of partial pressure is reported as a pressure).
SI_UNIT: dict[str, str] = {
    "activity": "1",
    "activity_coefficient": "1",
    "amount_density": "mol/m3",
    "amount_ratio_solute_solvent": "1",
    "apparent_molar_enthalpy": "J/mol",
    "apparent_molar_heat_capacity": "J.mol-1.K-1",
    "apparent_molar_volume": "m3/mol",
    "boiling_point": "K",
    "compressibility_factor": "1",
    "density": "kg/m3",
    "diffusion_coefficient": "m2/s",
    "electrical_conductivity": "S/m",
    "equilibrium_constant_mole_fraction": "1",
    "equilibrium_constant_partial_pressure": "Pa",
    "et30": "J/mol",
    "eutectic_temperature": "K",
    "excess_molar_enthalpy": "J/mol",
    "excess_molar_gibbs_energy": "J/mol",
    "excess_molar_heat_capacity": "J.mol-1.K-1",
    "excess_molar_volume": "m3/mol",
    "frequency": "Hz",
    "fugacity_coefficient": "1",
    "glass_transition_temperature": "K",
    "henry_constant_concentration": "Pa.m3/mol",
    "henry_constant_molality": "Pa.kg/mol",
    "henry_constant_mole_fraction": "Pa",
    "interfacial_tension": "N/m",
    "isobaric_expansion_coefficient": "/K",
    "isothermal_compressibility": "/Pa",
    "joule_thomson_coefficient": "K/Pa",
    "kamlet_taft_alpha": "1",
    "kamlet_taft_beta": "1",
    "kamlet_taft_pi_star": "1",
    "kinematic_viscosity": "m2/s",
    "mass_concentration": "kg/m3",
    "mass_fraction": "1",
    "mass_ratio_solute_solvent": "1",
    "melting_point": "K",
    "molality": "mol/kg",
    "molar_concentration": "mol/m3",
    "molar_conductivity": "S.m2.mol-1",
    "molar_enthalpy": "J/mol",
    "molar_enthalpy_function": "J.mol-1.K-1",
    "molar_enthalpy_of_dilution": "J/mol",
    "molar_enthalpy_of_mixing": "J/mol",
    "molar_enthalpy_of_reaction": "J/mol",
    "molar_enthalpy_of_solution": "J/mol",
    "molar_enthalpy_of_transition": "J/mol",
    "molar_enthalpy_of_vaporization": "J/mol",
    "molar_entropy": "J.mol-1.K-1",
    "molar_entropy_of_reaction": "J.mol-1.K-1",
    "molar_gibbs_energy": "J/mol",
    "molar_gibbs_energy_of_reaction": "J/mol",
    "molar_heat_capacity": "J.mol-1.K-1",
    "molar_internal_energy_of_reaction": "J/mol",
    "molar_volume": "m3/mol",
    "molarity": "mol/m3",
    "mole_fraction": "1",
    "nile_red_polarity": "J/mol",
    "osmotic_coefficient": "1",
    "ostwald_coefficient": "1",
    "partial_molar_enthalpy": "J/mol",
    "partial_molar_volume": "m3/mol",
    "partial_pressure": "Pa",
    "ph": "1",
    "pressure": "Pa",
    "refractive_index": "1",
    "relative_permittivity": "1",
    "second_virial_coefficient": "m3/mol",
    "self_diffusion_coefficient": "m2/s",
    "shear_rate": "/s",
    "solute_amount_per_solution_mass": "mol/kg",
    "specific_heat_capacity": "J.kg-1.K-1",
    "specific_internal_energy_of_reaction": "J/kg",
    "specific_volume": "m3/kg",
    "speed_of_sound": "m/s",
    "surface_tension": "N/m",
    "temperature": "K",
    "thermal_conductivity": "W.m-1.K-1",
    "thermal_diffusivity": "m2/s",
    "thermal_pressure_coefficient": "Pa/K",
    "thermodynamic_equilibrium_constant": "1",
    "third_virial_coefficient": "m6.mol-2",
    "vapor_pressure": "Pa",
    "viscosity": "Pa.s",
    "volume_fraction": "1",
    "volumetric_heat_capacity": "J.m-3.K-1",
    "water_activity": "1",
    "water_content_mass": "1",
    "water_content_mole": "1",
    "wavelength": "m",
}


@lru_cache(maxsize=1)
def _table() -> dict[str, dict[str, Any]]:
    return json.loads(_TABLE_PATH.read_text(encoding="utf-8"))["units"]


# ---------------------------------------------------------------------------
# UCUM spelling normal form
# ---------------------------------------------------------------------------
#
# QUDT 2.1 listed several spellings per unit ("kg/m3" and "kg.m-3"); from 3.x
# on each unit carries one ucumCode, in the "." / negative-exponent form. The
# writers (and the papers) use both, so a code is matched on its *meaning*:
# the multiset of UCUM atoms with their summed exponents. "kg/m3", "kg.m-3"
# and "m-3.kg" are one key; "J/mol.K" is (J/mol)·K under UCUM's left-to-right
# rule, so it is NOT "J.mol-1.K-1". Exponents that cancel stay in the key
# ("%.%-1" is percent per percent, not the unit "1").

_EXPONENT = re.compile(r"^(.*?[^0-9+\-*^])([+-]?\d+)$")
# UCUM has two symbols for the litre, "l" and "L"; QUDT lists only "L".
_LITRE = re.compile(r"^([munpfcdhk]?)l$")


def _split(code: str) -> list[tuple[str, str]]:
    """``[(operator, component)]`` at the top level; brackets, braces and
    parentheses are copied whole. A leading ``/`` is the unary reciprocal."""
    parts: list[tuple[str, str]] = []
    op, buf = ".", []
    closers = {"[": "]", "{": "}", "(": ")"}
    stack: list[str] = []
    for ch in code:
        if stack:
            buf.append(ch)
            if ch == stack[-1]:
                stack.pop()
            elif ch in closers and stack[-1] == ")":
                stack.append(closers[ch])
            continue
        if ch in closers:
            stack.append(closers[ch])
            buf.append(ch)
        elif ch in "./":
            if buf:
                parts.append((op, "".join(buf)))
            elif ch == "/" and not parts:
                pass  # leading "/": the next component is inverted
            else:
                raise ValueError(f"empty component in UCUM code {code!r}")
            op, buf = ch, []
        else:
            buf.append(ch)
    if stack:
        raise ValueError(f"unbalanced brackets in UCUM code {code!r}")
    if not buf:
        raise ValueError(f"UCUM code {code!r} ends in an operator")
    parts.append((op, "".join(buf)))
    return parts


def _factors(code: str, sign: int, out: dict[str, int]) -> None:
    for op, comp in _split(code):
        s = sign * (-1 if op == "/" else 1)
        if comp.startswith("(") and comp.endswith(")"):
            _factors(comp[1:-1], s, out)
            continue
        m = _EXPONENT.match(comp)
        atom, exp = (m.group(1), int(m.group(2))) if m else (comp, 1)
        if atom == "1" or comp == "1":
            continue  # the unity factor
        atom = _LITRE.sub(r"\1L", atom)
        out[atom] = out.get(atom, 0) + s * exp


@lru_cache(maxsize=4096)
def ucum_key(code: str) -> tuple[tuple[str, int], ...]:
    """The spelling-independent normal form of a UCUM code (``ValueError`` if
    it does not parse). ``"1"`` is the empty tuple."""
    out: dict[str, int] = {}
    _factors(code.strip(), 1, out)
    return tuple(sorted(out.items()))


@lru_cache(maxsize=1)
def _by_key() -> dict[tuple[tuple[str, int], ...], str]:
    """Normal form -> the table's own spelling. When two table codes share a
    normal form the shorter, then alphabetically first, spelling wins."""
    index: dict[tuple[tuple[str, int], ...], str] = {}
    for code in sorted(_table(), key=lambda c: (len(c), c)):
        try:
            index.setdefault(ucum_key(code), code)
        except ValueError:
            continue
    return index


def _lookup(code: str) -> Optional[dict[str, Any]]:
    """The table entry for *code*, matched exactly, then by normal form."""
    entry = _table().get(code)
    if entry is not None:
        return entry
    try:
        key = ucum_key(code)
    except ValueError:
        return None
    hit = _by_key().get(key)
    return None if hit is None else _table()[hit]


_DIM = re.compile(r"([A-Z])(-?\d+)")
_DIM_ORDER = "AELIMHT"


def _parse_dimension(d: str) -> dict[str, int]:
    return {axis: int(exp) for axis, exp in _DIM.findall(d) if axis != "D"}


def _format_dimension(exponents: dict[str, int]) -> str:
    dimensionless = all(exponents.get(a, 0) == 0 for a in _DIM_ORDER)
    body = "".join(f"{a}{exponents.get(a, 0)}" for a in _DIM_ORDER)
    return f"{body}D{1 if dimensionless else 0}"


@lru_cache(maxsize=None)
def _composed(code: str) -> Unit:
    m = 1.0
    exponents: dict[str, int] = {}
    for part, power in COMPOSED[code].items():
        entry = _lookup(part)
        if entry is None:
            raise KeyError(f"COMPOSED part {part!r} of {code!r} is not in the table")
        if entry["o"]:
            raise ValueError(f"cannot compose an affine unit ({part!r}) into {code!r}")
        m *= entry["m"] ** power
        for axis, exp in _parse_dimension(entry["d"]).items():
            exponents[axis] = exponents.get(axis, 0) + exp * power
    return Unit(code=code, iri=None, m=m, o=0.0, d=_format_dimension(exponents))


def resolve(code: str) -> Unit:
    """The :class:`Unit` for a UCUM code (or an alias); ``KeyError`` if unknown."""
    ucum = ALIASES.get(code, code)
    if ucum in COMPOSED:
        return _composed(ucum)
    entry = _lookup(ucum)
    if entry is None:
        raise KeyError(f"unknown unit {code!r} (no QUDT ucumCode match)")
    return Unit(code=ucum, iri=entry["iri"], m=entry["m"], o=entry["o"], d=entry["d"])


def known(code: str) -> bool:
    """True if *code* (or an alias) resolves to a unit."""
    try:
        resolve(code)
    except KeyError:
        return False
    return True


def dimension(code: str) -> str:
    """The QUDT dimension vector of *code* (``KeyError`` if unknown)."""
    return resolve(code).d


def compatible(a: str, b: str) -> bool:
    """True if *a* and *b* are convertible (same physical dimension)."""
    try:
        return resolve(a).d == resolve(b).d
    except KeyError:
        return False


def scale_factor(from_unit: str, to_unit: str) -> float:
    """Pure multiplicative factor ``m_from / m_to`` (for scaling uncertainties)."""
    a, b = resolve(from_unit), resolve(to_unit)
    if a.d != b.d:
        raise IncompatibleUnitsError(f"{from_unit!r} and {to_unit!r} differ in dimension")
    return a.m / b.m


def convert(value: Any, from_unit: str, to_unit: str) -> Any:
    """Convert *value* (scalar or array-like) from *from_unit* to *to_unit*.

    ``value_to = (value_from * m_from + o_from - o_to) / m_to`` — scale and
    affine (K ↔ °C) alike. Raises :class:`IncompatibleUnitsError` when the
    dimensions differ and ``KeyError`` when a unit is unknown.
    """
    a, b = resolve(from_unit), resolve(to_unit)
    if a.d != b.d:
        raise IncompatibleUnitsError(
            f"cannot convert {from_unit!r} (dim {a.d}) to {to_unit!r} (dim {b.d})"
        )
    return (value * a.m + a.o - b.o) / b.m


def qudt_iri(code: str) -> Optional[str]:
    """The ``unit:`` CURIE of a UCUM code, or ``None`` (unknown, or no QUDT individual)."""
    try:
        return resolve(code).iri
    except KeyError:
        return None


def si_unit(quantity: Any) -> Optional[str]:
    """The coherent SI unit of a QuantityKind (enum member or value string)."""
    return SI_UNIT.get(str(getattr(quantity, "value", quantity)).strip().lower())
