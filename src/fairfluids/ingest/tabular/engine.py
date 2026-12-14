"""Turn a table plus a mapping spec into a FAIRFluidsDocument.

The engine never interprets a cell: it copies numbers from the table into
``DimensionValue.value`` and takes every meaning from the spec. Unit conversion
is the one transformation, and it is recorded as provenance.

Grouping into Series follows design principle 3 — one Series is one physical
sample. Rows that differ in composition were measured on different preparations,
so they become different Series with the composition fixed in ``condition``.
Only ``series.in_situ`` (a titration) puts composition on an input axis.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import warnings
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional, Union

import pandas as pd

from fairfluids.core.composition_axes import declare_composition_axes
from fairfluids.core.composition_resolver import (
    Dropped,
    MoleFractions,
    NoComposition,
    Sample,
    Scope,
    Source,
    Term,
    resolve_composition,
)
from fairfluids.core.identity import assign_ids, is_water, mint_identifier
from fairfluids.core.lib import (
    Component,
    Composition,
    CompositionClosure,
    CompositionEntry,
    CompositionType,
    Compound,
    Condition,
    Curation,
    DataPoint,
    DataSet,
    Dimension,
    DimensionValue,
    ExtractionMethod,
    FAIRFluidsDocument,
    Method,
    Phase,
    Preparation,
    QuantityKind,
    ReviewStatus,
    Series,
    StateSpace,
    System,
    Uncertainty,
    UncertaintyType,
    UnitDefinition,
    WaterBasis,
)
from fairfluids.core.precision import rounding_budget
from fairfluids.core.version import SCHEMA_VERSION

from . import samples as sample_context
from .layout import split_footnote_markers
from .ratio import (
    RatioError,
    mole_fractions_from_ratio,
    parse_ratio,
    resolve_components,
)
from .spec import (
    MOLALITY,
    MOLALITY_UNIT,
    PREPARATION_FIELDS,
    STORAGE_FIELDS,
    ColumnSpec,
    load_spec,
)

logger = logging.getLogger(__name__)

#: ``sourceBasis`` of an entry that comes from a molar ratio cell; its
#: ``sourceValue`` is the entry's own part of the ratio ("1:2" -> 1 and 2).
AMOUNT_RATIO = "amount_ratio"

#: Composition columns are fractions; which kind is decided by the quantity.
#: Whatever the kind, the stored Composition is a mole fraction (the one
#: normalisation target); the reported value is kept in ``source*``.
_FRACTION_KINDS = frozenset(
    {CompositionType.MOLE_FRACTION.value, CompositionType.MASS_FRACTION.value,
     CompositionType.VOLUME_FRACTION.value}
)


def _molar_masses(spec: Any) -> dict[str, Optional[float]]:
    """g/mol per declared compound: the stated molecularWeight, else the formula's."""
    from fairfluids.enrichment.formula import molar_mass_from_formula

    return {
        cid: c.molecularWeight or molar_mass_from_formula(c.molecularFormula)
        for cid, c in spec.compounds.items()
    }


def _resolved(
    terms: list[Term],
    molar_masses: dict[str, Optional[float]],
    *,
    where: str,
    uncertainty_of: Optional[dict[str, Optional[Uncertainty]]] = None,
    solvent: tuple[str, ...] = (),
    ratio_parts: Optional[dict[str, float]] = None,
) -> Optional[Composition]:
    """The engine's one door to the composition resolver.

    The table's own rules are checked before this is called — one basis per
    composition, fractions only, and the stated fractions close to 1 (the
    ingest never infers a remainder). Which conversion applies and the
    invariants of a stored composition are the resolver's, exactly as for
    ThermoML (audit §7.14). The sample is what the terms name: a mapping may
    cover several mixtures, and a compound one sample does not name is not in
    it. *solvent* names the compounds a ratio fixed the proportions of (their
    terms are shares within the group, scope ``solvent``), or the solvent a
    molality is per kg of.

    Provenance: a converted entry keeps the reported basis and value. An entry
    that comes from a ratio keeps ``amount_ratio`` and its own part, so "1:2"
    stays readable from the document as the parts 1 and 2 — printed numbers,
    not a computed 0.3333.

    A stated uncertainty stays with a value reported as a mole fraction. A
    converted value does not get it: a u(w) is not a u(x), and propagating it
    needs the full covariance of the conversion — except where only one value
    is uncertain (:func:`_propagated`).
    """
    if not terms:
        return None
    components = tuple(dict.fromkeys([*(t.compound for t in terms), *solvent]))
    sample = Sample(components, solvent, {c: molar_masses.get(c) for c in components})
    result = resolve_composition(terms, sample)
    if isinstance(result, NoComposition):
        return None
    if isinstance(result, Dropped):
        raise TabularIngestError(
            _unresolved(result.reason, terms, molar_masses, where=where, solvent=solvent)
        )
    if not isinstance(result, MoleFractions):
        # Scalars: the resolver would keep a molality it cannot convert as a
        # condition (as for ThermoML). A mapping stores mole fractions, so it
        # says what the conversion is missing instead.
        raise TabularIngestError(
            _unresolved("not_converted", terms, molar_masses, where=where, solvent=solvent)
        )

    stated = uncertainty_of or {}
    dropped = sorted(c for c in result.sources if stated.get(c) is not None)
    if dropped:
        warnings.warn(
            f"{where}: the stated {result.sources[dropped[0]].basis} uncertainty of "
            f"{dropped} is not carried over to the converted mole fractions.",
            stacklevel=3,
        )
    entries = []
    for cid, x in result.fractions.items():
        source = result.sources.get(cid)
        if ratio_parts and cid in ratio_parts:
            source = Source(AMOUNT_RATIO, ratio_parts[cid])
        entries.append(
            CompositionEntry(
                compoundID=cid,
                value=x,
                uncertainty=None if source else stated.get(cid),
                sourceBasis=source.basis if source else None,
                sourceValue=source.value if source else None,
                sourceUnit=source.unit if source else None,
            )
        )
    return Composition(
        type=CompositionType.MOLE_FRACTION,
        entry=entries,
        closure=CompositionClosure(result.closure) if result.closure else None,
    )


def _unresolved(
    reason: str,
    terms: list[Term],
    molar_masses: dict[str, Optional[float]],
    *,
    where: str,
    solvent: tuple[str, ...] = (),
) -> str:
    """Why a stated composition cannot be stored, as the fix the mapping needs."""
    kinds = {t.kind for t in terms}
    if MOLALITY in kinds:
        # A molality counts the kilogram of solvent in moles: that needs the
        # solvent's molar mass — not a density, and not the solute's.
        missing = sorted(c for c in solvent if not molar_masses.get(c))
        if missing:
            return (
                f"{where}: molalities are converted to mole fractions, which needs "
                f"the molar mass of the solvent {missing}. Add `molecularWeight` or "
                "`molecularFormula` under `compounds:` in the mapping."
            )
        return (
            f"{where}: the molalities did not resolve to mole fractions ({reason}) "
            f"with the solvent {list(solvent)}"
        )
    if reason == "needs_density" and CompositionType.VOLUME_FRACTION.value in kinds:
        return (
            f"{where}: volume fractions cannot be converted to mole fractions "
            "without the pure-component densities. Give the composition as mole "
            "or mass fractions."
        )
    # Mass fractions convert with the molar mass of every compound they are
    # weighed against — next to a ratio, those of the ratio's compounds too.
    missing = sorted(
        {t.compound for t in terms if not molar_masses.get(t.compound)}
        if CompositionType.MASS_FRACTION.value in kinds
        else set()
    )
    if missing and reason in ("missing_molar_mass", "solvent_basis"):
        return (
            f"{where}: mass fractions are converted to mole fractions, which needs "
            f"the molar mass of {missing}. Add `molecularWeight` or "
            "`molecularFormula` under `compounds:` in the mapping."
        )
    return f"{where}: the composition did not resolve to mole fractions ({reason})"


class TabularIngestError(ValueError):
    """A table cannot be mapped as specified."""


# ---------------------------------------------------------------------------
# Table loading
# ---------------------------------------------------------------------------


def read_table(source: Union[str, Path, pd.DataFrame], *, sheet: str = "data") -> pd.DataFrame:
    """Read a CSV/TSV/Excel table, or pass a DataFrame through unchanged."""
    if isinstance(source, pd.DataFrame):
        return source
    path = Path(source)
    if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        book = pd.read_excel(path, sheet_name=None)
        if sheet in book:
            return book[sheet]
        # A single-sheet workbook needs no naming convention.
        first = next(iter(book.values()))
        return first
    sep = "\t" if path.suffix.lower() in (".tsv", ".tab") else None
    return pd.read_csv(path, sep=sep, engine="python")


def _slug(text: Any, fallback: str = "x") -> str:
    """An Identifier from *text*: the shared rule, :func:`core.identity.mint_identifier`."""
    return mint_identifier(text, prefix=fallback)


def _unit(ucum: str) -> UnitDefinition:
    return UnitDefinition(ucumCode=ucum)


#: Phases in which a measurement on the prepared liquid could not be made.
_FAILED_PHASES = frozenset(Phase) - {
    Phase.LIQUID, Phase.GAS, Phase.SUPERCRITICAL, Phase.UNSPECIFIED,
}


def _row_phase(cell: Any, row: int) -> Optional[Phase]:
    """The phase a row states (role='phase'), or None for a blank cell."""
    if cell is None or (isinstance(cell, float) and math.isnan(cell)) or not str(cell).strip():
        return None
    try:
        return Phase(str(cell).strip().lower())
    except ValueError as exc:
        raise TabularIngestError(
            f"row {row}: {cell!r} is not a phase — one of {sorted(p.value for p in Phase)}. "
            "Anything else seen on the sample goes into a storage column with "
            "field 'stabilityObservation'."
        ) from exc


def _enum_phase(value: Optional[str]) -> Optional[Phase]:
    if value is None:
        return None
    try:
        return Phase(value)
    except ValueError as exc:
        raise TabularIngestError(
            f"series.phase: {value!r} is not one of {sorted(p.value for p in Phase)}"
        ) from exc


def _quantity(name: Any, *, where: str) -> QuantityKind:
    """Resolve a QuantityKind, naming the closest alternatives when it fails.

    The bare enum error ("'dichte' is not a valid QuantityKind") gives a mapping
    author nothing to act on, and this is the most common mapping mistake.
    """
    try:
        return QuantityKind(name)
    except ValueError as exc:
        from difflib import get_close_matches

        vocabulary = sorted(q.value for q in QuantityKind)
        near = get_close_matches(str(name), vocabulary, n=4, cutoff=0.5)
        hint = f" Did you mean {', '.join(near)}?" if near else ""
        raise TabularIngestError(
            f"{where}: {name!r} is not a known quantity.{hint} "
            f"See `fairfluids template --list-quantities` for the {len(vocabulary)} valid values."
        ) from exc


def _dimension_id(s: ColumnSpec, column: str, taken: set[str]) -> str:
    """A readable, stable dimensionID: the quantity, narrowed only if it must be.

    Naming axes after the quantity (``density``, not ``density_kg_m3``) keeps
    the tidy table and any downstream query readable. Compound and phase are
    appended only when two axes would otherwise collide.
    """
    stem = _slug(s.quantity, "dim")
    for candidate in (
        stem,
        f"{stem}_{_slug(s.compound)}" if s.compound else None,
        f"{stem}_{_slug(s.phase)}" if s.phase else None,
        f"{stem}_{_slug(s.compound)}_{_slug(s.phase)}" if s.compound and s.phase else None,
        _slug(column, "dim"),
    ):
        if candidate and candidate not in taken:
            taken.add(candidate)
            return candidate
    n = 2
    while f"{stem}_{n}" in taken:
        n += 1
    taken.add(f"{stem}_{n}")
    return f"{stem}_{n}"


#: Roles whose cells are read as numbers, and so may carry a footnote marker.
#: A text column is left alone: the final letter of "ChCl" is part of a name.
_NUMERIC_ROLES = (
    "input", "output", "uncertainty", "composition", "composition_ratio",
)


def _resolve_footnotes(df: pd.DataFrame, spec: Any) -> pd.DataFrame:
    """Settle every footnote marker printed on a value, before any value is read.

    A marker is provenance, not decoration: the footnote it points at may say
    the number was taken from another study. Stripping it to make the cell
    parse would file someone else's measurement under this paper, and nothing
    downstream could tell — the value genuinely is in a parsed cell, so the
    round trip confirms it.

    So an undeclared marker stops the ingest. The mapping author has to read
    the footnote, which is the only place its meaning exists.
    """
    numeric = [
        col for col, s in spec.columns.items()
        if s.role in _NUMERIC_ROLES
        or (s.role == "preparation" and PREPARATION_FIELDS.get(s.field))
        or (s.role == "storage" and STORAGE_FIELDS.get(s.field))
    ]
    if not numeric:
        return df

    out = df.copy()
    for col in numeric:
        values = out[col].tolist()
        for i, cell in enumerate(values):
            if not isinstance(cell, str):
                continue
            clean, markers = split_footnote_markers(cell)
            if not markers:
                continue
            undeclared = [m for m in markers if m not in spec.footnotes]
            if undeclared:
                raise TabularIngestError(
                    f"row {i + 2}, column {col!r}: {cell!r} carries footnote "
                    f"marker {undeclared[0]!r}. Read the table's footnote and say "
                    f"what it means — `footnotes: {{{undeclared[0]}: keep}}` if it "
                    f"does not change the value, `{{{undeclared[0]}: drop}}` if the "
                    "value is not this paper's measurement."
                )
            # One 'drop' is enough: the cell reports a number this paper did
            # not measure, whatever the other markers add.
            values[i] = "" if any(spec.footnotes[m] == "drop" for m in markers) else clean
        out[col] = values
    return out


def _number(value: Any, *, column: str, row: int) -> Optional[float]:
    """Coerce one cell to a float, or None when the cell is empty."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", ".") if value.count(",") == 1 else value.strip()
        if not text:
            return None
        value = text
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise TabularIngestError(
            f"row {row}, column {column!r}: {value!r} is not a number"
        ) from exc


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------


@dataclass
class _Shares:
    """Fractions stated for one sample: shares of the whole."""

    where: str
    kind: str = CompositionType.MOLE_FRACTION.value
    terms: list[Term] = field(default_factory=list)       # positive ones; molality: all
    values: list[float] = field(default_factory=list)     # every stated value
    uncertainty_of: dict[str, Optional[Uncertainty]] = field(default_factory=dict)


def _sample_composition(
    row: pd.Series,
    spec: Any,
    comp_cols: dict[str, ColumnSpec],
    ratio_cols: dict[str, ColumnSpec],
    *,
    row_no: int,
    tolerance: float,
    stated: Optional[dict[str, Uncertainty]] = None,
    molar_masses: Optional[dict[str, Optional[float]]] = None,
) -> Optional[Composition]:
    """The fixed Composition of one sample, from what the mapping states.

    Fractions — a fixed `composition:` or fraction columns — and a molar ratio
    may each describe the sample alone, or together: the ratio fixes the
    proportions within its compounds (a eutectic solvent at 1:2), the
    fractions are the shares of the whole held by the others (its water
    content). Absence encodes zero (design principle 5). Fractions without a
    ratio must close to 1; with one, the ratio states the rest — nothing is
    inferred either way.

    Molalities — columns, a fixed `composition:` of type molality, or a
    molality held in `constants` — join them as amounts per kg of solvent
    (:func:`_molal_composition`).
    """
    mm = molar_masses or {}
    shares = _fixed_shares(spec) or _column_shares(row, comp_cols, row_no=row_no, stated=stated)
    group = _ratio_group(row, ratio_cols, spec, row_no=row_no)
    if shares is not None and not shares.terms:
        shares = None  # every fraction blank or zero: nothing stated
    molal = _constant_molalities(spec)
    if shares is not None and shares.kind == MOLALITY:
        molal, shares = _joined(shares, molal), None
    if molal is not None:
        return _molal_composition(molal, group, shares, spec, mm, tolerance=tolerance)
    if group is None:
        if shares is None:
            return None
        _check_closure(shares.values, tolerance, where=shares.where)
        return _resolved(shares.terms, mm, where=shares.where, uncertainty_of=shares.uncertainty_of)
    y, parts, where = group
    if shares is None:
        return _resolved(
            [Term(c, v, CompositionType.MOLE_FRACTION.value) for c, v in y.items() if v > 0],
            {},
            where=where,
            ratio_parts=parts,
        )
    return _ratio_with_shares(y, parts, shares, mm, tolerance=tolerance, where=where)


def nominal_composition(nominal: Any, spec: Any, sid: str) -> Composition:
    """The Composition a sample was mixed to have, from a ratio and fractions."""
    where = f"sample {sid!r}: nominalComposition"
    molar_masses = _molar_masses(spec)
    shares = _Shares(
        where=where,
        kind=nominal.type,
        terms=[Term(c, v, nominal.type) for c, v in nominal.entry.items() if v > 0],
        values=list(nominal.entry.values()),
    )
    total = sum(nominal.ratio.values())
    y = {c: v / total for c, v in nominal.ratio.items()}
    if not y:
        _check_closure(shares.values, 1e-6, where=where)
        comp = _resolved(shares.terms, molar_masses, where=where)
    elif not shares.terms:
        comp = _resolved(
            [Term(c, v, CompositionType.MOLE_FRACTION.value) for c, v in y.items() if v > 0],
            {}, where=where, ratio_parts=nominal.ratio,
        )
    else:
        comp = _ratio_with_shares(
            y, nominal.ratio, shares, molar_masses, tolerance=1e-6, where=where
        )
    if comp is None:
        raise TabularIngestError(f"{where} states no amounts")
    comp.waterBasis = WaterBasis.NOMINAL
    return comp


def _molal_composition(
    molal: _Shares,
    group: Optional[tuple[dict[str, float], dict[str, float], str]],
    fractions: Optional[_Shares],
    spec: Any,
    molar_masses: dict[str, Optional[float]],
    *,
    tolerance: float,
) -> Optional[Composition]:
    """Molalities: amounts per kg of solvent, so the solvent must be known.

    The solvent is, in this order: the compounds of a ratio (a salt in a
    eutectic solvent); the compounds of fractions that close to 1 without the
    molality's compounds — they can only be the solvent's composition, salt
    free (NaCl in water + ethanol at x'_ethanol = 0.3); else the one compound
    :func:`_solvent_of` names. Converting needs the solvent's molar mass,
    never a density.
    """
    stated = {t.compound for t in molal.terms}
    if group is not None and fractions is not None:
        raise TabularIngestError(
            f"{molal.where}: next to a molality, a ratio and fractions both describe "
            "the solvent, and the mapping does not say how they combine"
        )
    if group is not None:
        y, parts, where = group
        both = sorted(set(y) & stated)
        if both:
            raise TabularIngestError(
                f"{where}: {both} is in the ratio and also given a molality. Next to "
                "a molality the ratio describes the solvent, and a molality is an "
                "amount per kg of the other compounds"
            )
        members = tuple(c for c, v in y.items() if v > 0)
        terms = [
            Term(c, y[c], CompositionType.MOLE_FRACTION.value, Scope.SOLVENT) for c in members
        ] + molal.terms
        return _resolved(
            terms, molar_masses, where=where, uncertainty_of=molal.uncertainty_of,
            solvent=members, ratio_parts=parts,
        )
    if fractions is not None:
        both = sorted({t.compound for t in fractions.terms} & stated)
        if both:
            raise TabularIngestError(
                f"{fractions.where}: {both} is given a fraction and a molality. Next "
                "to a molality the fractions are the solvent's composition, and a "
                "molality is an amount per kg of the other compounds"
            )
        _check_closure(fractions.values, tolerance, where=fractions.where)
        members = tuple(t.compound for t in fractions.terms)
        named = _fraction_compounds(spec)
        if spec.solvent and set(spec.solvent) != named:
            raise TabularIngestError(
                f"{fractions.where}: `solvent` {spec.solvent} differs from the compounds "
                f"the fractions are given for {sorted(named)}; next to a molality the "
                "fractions are the solvent's composition, so give one or make them agree"
            )
        terms = [
            Term(t.compound, t.value, t.kind, Scope.SOLVENT) for t in fractions.terms
        ] + molal.terms
        return _resolved(
            terms, molar_masses, where=f"{fractions.where} with molalities",
            uncertainty_of={**fractions.uncertainty_of, **molal.uncertainty_of},
            solvent=members,
        )
    return _resolved(
        molal.terms, molar_masses, where=molal.where,
        uncertainty_of=molal.uncertainty_of, solvent=_solvent_of(spec, molal),
    )


def _constant_molalities(spec: Any) -> Optional[_Shares]:
    """Molalities held in `constants` — a composition like any other."""
    held = [c for c in spec.constants if c.quantity == MOLALITY]
    if not held:
        return None
    shares = _Shares(where="`constants` molalities", kind=MOLALITY)
    for c in held:
        shares.terms.append(_molality_term(c.compound, c.value, c.unit))
        shares.values.append(c.value)
        shares.uncertainty_of[c.compound] = (
            _stated_uncertainty(c.uncertainty) if c.uncertainty else None
        )
    return shares


def _joined(a: _Shares, b: Optional[_Shares]) -> _Shares:
    """Molalities from two places (a column and a constant) for one sample."""
    if b is None:
        return a
    twice = sorted({t.compound for t in a.terms} & {t.compound for t in b.terms})
    if twice:
        raise TabularIngestError(f"{a.where}: {twice} is given a molality twice")
    return _Shares(
        where=a.where,
        kind=MOLALITY,
        terms=a.terms + b.terms,
        values=a.values + b.values,
        uncertainty_of={**a.uncertainty_of, **b.uncertainty_of},
    )


def _fraction_compounds(spec: Any) -> set[str]:
    """The compounds the mapping gives a fraction for, in any row."""
    named = {
        s.compound for s in spec.composition_columns.values() if s.quantity != MOLALITY
    }
    if spec.composition is not None and spec.composition.type != MOLALITY:
        named |= set(spec.composition.entry)
    return named


def _solvent_of(spec: Any, shares: _Shares) -> tuple[str, ...]:
    """The one compound a molality is per kg of: declared, or else the only
    declared compound nothing else is stated for."""
    if spec.solvent:
        if len(spec.solvent) > 1:
            raise TabularIngestError(
                f"{shares.where}: the solvent {spec.solvent} has several compounds, and "
                "the mapping does not say in which proportions. Give the solvent as a "
                "composition_ratio; it is then the solvent the molalities refer to."
            )
        return tuple(spec.solvent)
    stated = {s.compound for s in spec.composition_columns.values()}
    if spec.composition is not None:
        stated |= set(spec.composition.entry)
    stated |= {c.compound for c in spec.constants if c.quantity == MOLALITY}
    candidates = [c for c in spec.compounds if c not in stated]
    if len(candidates) == 1:
        return (candidates[0],)
    raise TabularIngestError(
        f"{shares.where}: a molality is an amount per kg of solvent, and the mapping "
        f"does not say which compound that is (candidates: {candidates or 'none'}). "
        "Name it under `solvent:`."
    )


def _ratio_with_shares(
    y: dict[str, float],
    parts: dict[str, float],
    shares: _Shares,
    molar_masses: dict[str, Optional[float]],
    *,
    tolerance: float,
    where: str,
) -> Optional[Composition]:
    """A ratio's compounds plus shares of the whole held by the others."""
    both = sorted(set(y) & {t.compound for t in shares.terms})
    if both:
        raise TabularIngestError(
            f"{where}: {both} is in the ratio and also given as a fraction. The "
            "ratio fixes the proportions within its compounds, the fractions are "
            "the shares of the other compounds — a compound belongs to one of them"
        )
    total = sum(shares.values)
    budget = rounding_budget(shares.values, floor=tolerance)
    if total > 1.0 + budget:
        raise TabularIngestError(
            f"{shares.where} sum to {total:.6g}, more than the whole sample, which "
            "leaves nothing for the compounds of the ratio"
        )
    if total >= 1.0 - budget:
        # The shares are the whole sample (pure water at the end of a dilution
        # series): the ratio's compounds are absent, whatever their proportions.
        return _resolved(
            shares.terms, molar_masses, where=shares.where, uncertainty_of=shares.uncertainty_of
        )
    members = tuple(c for c, v in y.items() if v > 0)
    ratio_terms = [
        Term(c, y[c], CompositionType.MOLE_FRACTION.value, Scope.SOLVENT) for c in members
    ]

    def resolve(share_terms: list[Term], uncertainty_of: dict) -> Optional[Composition]:
        return _resolved(
            ratio_terms + share_terms, molar_masses, where=where,
            uncertainty_of=uncertainty_of, solvent=members, ratio_parts=parts,
        )

    uncertain = [t for t in shares.terms if shares.uncertainty_of.get(t.compound) is not None]
    if len(uncertain) != 1:
        return resolve(shares.terms, shares.uncertainty_of)
    return _propagated(
        resolve, shares.terms, uncertain[0], shares.uncertainty_of[uncertain[0].compound],
        room=1.0 - total,
    )


def _propagated(
    resolve: Any, terms: list[Term], uncertain: Term, u: Uncertainty, *, room: float
) -> Optional[Composition]:
    """The composition, with the one uncertain share's uncertainty on every
    mole fraction it moves (GUM, first order).

    A ratio and one share — a eutectic solvent and its measured water — leave
    nothing to correlate: each u(x) is |dx/dw| u(w), whatever the others do.
    The ratio counts as exact; how well it was weighed is not known here.
    """
    comp = resolve(terms, {})
    if comp is None or u.value is None:
        return comp

    def fractions(value: float) -> dict[str, float]:
        shifted = [replace(t, value=value) if t is uncertain else t for t in terms]
        return {e.compoundID: e.value for e in resolve(shifted, {}).entry}

    w = uncertain.value
    h = 1e-4 * min(w, room)
    low, high = fractions(w - h), fractions(w + h)
    for e in comp.entry:
        slope = (high[e.compoundID] - low[e.compoundID]) / (2 * h)
        e.uncertainty = u.model_copy(update={
            "value": abs(slope) * u.value,
            "source": f"propagated from the {uncertain.kind} of {uncertain.compound}",
        })
    return comp


def _check_water_stated(df: pd.DataFrame, spec: Any, comp_cols: dict[str, ColumnSpec]) -> None:
    """``water_basis: water_included`` says the water of every row is stated.

    A blank fraction reads as "not in this mixture", so without this a missing
    Karl Fischer value would turn a wet sample into a dry one — and the
    document would claim that its water had been counted.
    """
    if spec.water_basis != "water_included":
        return
    for col, s in comp_cols.items():
        if not is_water(spec.compounds[s.compound].model_dump()):
            continue
        blank = [
            int(i) + 2 for i, v in df[col].items()
            if v is None or (isinstance(v, float) and math.isnan(v)) or not str(v).strip()
        ]
        if blank:
            raise TabularIngestError(
                f"water_basis is 'water_included', but column {col!r} is blank in row(s) "
                f"{blank}. Give the water as measured (0 if there is none)."
            )


def _column_shares(
    row: pd.Series,
    comp_cols: dict[str, ColumnSpec],
    *,
    row_no: int,
    stated: Optional[dict[str, Uncertainty]] = None,
) -> Optional[_Shares]:
    """The fractions one row's composition columns state."""
    if not comp_cols:
        return None

    kinds = {(s.quantity or "mole_fraction") for s in comp_cols.values()}
    if len(kinds) > 1:
        raise TabularIngestError(
            f"row {row_no}: composition columns mix bases {sorted(kinds)}; "
            "a composition has exactly one type"
        )
    kind = kinds.pop()
    if kind not in _FRACTION_KINDS and kind != MOLALITY:
        raise TabularIngestError(
            f"composition columns must be a fraction quantity, got {kind!r}. "
            "Non-fraction measures (molality, concentration) belong in `constants` "
            "or as an input column."
        )

    molal = kind == MOLALITY
    shares = _Shares(
        where=f"row {row_no}: composition {'molalities' if molal else 'fractions'}", kind=kind
    )
    for col, s in comp_cols.items():
        value = _number(row.get(col), column=col, row=row_no)
        if value is None:
            continue
        if value < 0:
            raise TabularIngestError(
                f"row {row_no}, column {col!r}: negative {'molality' if molal else 'fraction'} {value}"
            )
        shares.values.append(value)
        if molal:
            # Zero molality is a statement (the pure solvent), not an absence.
            shares.terms.append(_molality_term(s.compound, value, s.unit))
            shares.uncertainty_of[s.compound] = (stated or {}).get(col)
        elif value > 0:  # absence encodes zero (design principle 5)
            shares.terms.append(Term(s.compound, value, kind))
            shares.uncertainty_of[s.compound] = _uncertainty(row, s, row_no, col, stated)
    return shares


def _molality_term(compound: str, value: float, unit: Optional[str]) -> Term:
    """A molality in mol/kg, whatever unit the mapping states it in."""
    from fairfluids.core.units import convert

    if unit and unit != MOLALITY_UNIT:
        value = float(convert(value, unit, MOLALITY_UNIT))
    return Term(compound, value, MOLALITY, unit=_unit(MOLALITY_UNIT))


def _fixed_shares(spec: Any) -> Optional[_Shares]:
    """The fractions stated in the mapping rather than in a column."""
    cs = spec.composition
    if cs is None or not cs.entry:
        return None
    if cs.type == MOLALITY:
        return _Shares(
            where="`composition` molalities",
            kind=MOLALITY,
            terms=[_molality_term(cid, v, cs.unit) for cid, v in cs.entry.items()],
            values=list(cs.entry.values()),
        )
    return _Shares(
        where="`composition` fractions",
        kind=cs.type,
        terms=[Term(cid, value, cs.type) for cid, value in cs.entry.items() if value > 0],
        values=list(cs.entry.values()),
    )


def _ratio_group(
    row: pd.Series, ratio_cols: dict[str, ColumnSpec], spec: Any, *, row_no: int
) -> Optional[tuple[dict[str, float], dict[str, float], str]]:
    """The proportions a molar ratio cell such as ``"1:8"`` fixes, as mole
    fractions within its compounds, the printed part of each compound, and
    where it was read.

    Papers on eutectic solvents state the ratio the mixture was prepared at,
    not its mole fractions. Converting is arithmetic (``x_i = r_i / Σr``), so it
    is done here rather than being typed into the mapping: a declared 0.1111 is
    a calculation nobody can check against the paper, while a declared "position
    one is betcl" is a claim the formulation table settles.
    """
    if not ratio_cols:
        return None
    if len(ratio_cols) > 1:
        raise TabularIngestError(
            f"row {row_no}: {sorted(ratio_cols)} are both composition ratios; "
            "one mixture has one ratio"
        )

    col, s = next(iter(ratio_cols.items()))
    where = f"row {row_no}, column {col!r}"
    try:
        parts = parse_ratio(row.get(col))
        if s.components:
            components = list(s.components)
        else:
            names = [row.get(c) for c in s.component_columns or []]
            components = resolve_components(names, spec.compound_names, where=where)
        fractions = mole_fractions_from_ratio(parts, components)
        return fractions, dict(zip(components, parts, strict=True)), where
    except RatioError as exc:
        raise TabularIngestError(f"{where}: {exc}") from exc


def _check_closure(values: list[float], floor: float, *, where: str) -> None:
    """Fractions must sum to 1 within the precision they were reported at.

    A fixed tolerance is wrong here, and wrong in a way that only shows up for
    ternary and larger mixtures: an equimolar ternary written as 0.3333 three
    times sums to 0.9999, which is correct to the quoted precision but off by
    1e-4. Each value carries a rounding error of 0.5·10⁻ᵈ, so the budget grows
    with the number of components — the same rule the validator's CMP001 uses,
    so the ingest never rejects what the validator would accept.
    """
    total = sum(values)
    budget = rounding_budget(values, floor=floor)
    if abs(total - 1.0) > budget:
        raise TabularIngestError(
            f"{where} sum to {total:.6g}, not 1 (allowing {budget:.3g} for the "
            f"precision of {len(values)} reported value(s)). Give every "
            "component's fraction; the ingest never infers a remainder."
        )


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build_document(
    table: Union[str, Path, pd.DataFrame],
    spec: Any,
    *,
    source_path: Optional[Path] = None,
    composition_tolerance: float = 1e-6,
    related: Optional[dict[str, Any]] = None,
) -> FAIRFluidsDocument:
    """Map *table* onto a :class:`FAIRFluidsDocument` using *spec*.

    Identifiers are derived from the mapping, not from row order, so ingesting
    the same table twice yields an identical document.

    *related* holds the other tables of the same paper by id, for a ``lookup``
    that pulls a sample's formulation alongside its measurements. A plain path
    is resolved from disk, so the CSV path needs no extra plumbing.
    """
    spec = load_spec(spec)
    df = read_table(table)

    if spec.layout is not None:
        # The page's layout is undone before anything reads a column name, since
        # a caption sitting in the header row renames every column at once.
        from .layout import LayoutError, apply_layout

        try:
            df = apply_layout(df, spec.layout)
        except LayoutError as exc:
            raise TabularIngestError(str(exc)) from exc

    if spec.row_band is not None:
        # A band label is a fact about the table's *layout*, so it is resolved
        # before anything reads a row: from here on every row states its own
        # coordinates, and the lookup and the melt need know nothing about bands.
        from .band import apply_row_bands

        try:
            df = apply_row_bands(df, spec.row_band)
        except ValueError as exc:
            raise TabularIngestError(str(exc)) from exc

    if spec.lookup is not None:
        # The formulation is joined on before anything else, so `columns` and
        # `reshape` describe one table regardless of which file each part
        # of it came from.
        from .lookup import apply_lookup

        other = (related or {}).get(spec.lookup.table)
        try:
            other = read_table(other if other is not None else spec.lookup.table)
        except (OSError, ValueError) as exc:
            raise TabularIngestError(
                f"lookup names table {spec.lookup.table!r}, which could not be read: {exc}"
            ) from exc
        try:
            df, _ = apply_lookup(df, other, spec.lookup)
        except ValueError as exc:
            raise TabularIngestError(str(exc)) from exc

    if spec.reshape is not None:
        # A wide table is melted first, so `columns` always describes one row per
        # measurement regardless of how the source was laid out.
        from .reshape import apply_reshape

        try:
            df = apply_reshape(df, spec.reshape)
        except ValueError as exc:
            raise TabularIngestError(str(exc)) from exc

    missing = [c for c in spec.columns if c not in df.columns]
    if missing:
        raise TabularIngestError(
            f"mapping names column(s) {missing} that the table does not have. "
            f"Table columns: {list(df.columns)}"
        )

    df = _resolve_footnotes(df, spec)

    inputs = spec.by_role("input")
    outputs = spec.by_role("output")
    comp_cols = spec.composition_columns
    ratio_cols = spec.ratio_columns
    if not outputs:
        raise TabularIngestError(
            "the mapping declares no output column — nothing is measured. "
            "Give at least one column `role: output`."
        )

    # -- compounds --------------------------------------------------------
    lots = sample_context.lots_of(spec)
    compounds = [
        Compound(
            compoundID=cid,
            **c.model_dump(exclude_none=True, exclude={"role", "lot"}),
            lot=lots[cid],
        )
        for cid, c in spec.compounds.items()
    ]
    # Method keys of the mapping are the document's methodIDs.
    method_ids = {key: key for key in spec.methods}
    if not compounds:
        logger.warning(
            "the mapping declares no compounds, so the document does not say which "
            "fluid was measured. Add a `compounds:` block."
        )

    # -- dimensions -------------------------------------------------------
    in_dims: list[Dimension] = []
    dim_of_column: dict[str, Dimension] = {}
    taken: set[str] = set()
    for i, (col, s) in enumerate(inputs.items()):
        d = Dimension(
            dimensionID=_dimension_id(s, col, taken),
            axisIndex=i,
            quantity=_quantity(s.quantity, where=f"column {col!r}"),
            unit=_unit(s.unit),
            appliesTo=s.compound,
            phase=s.phase,
        )
        in_dims.append(d)
        dim_of_column[col] = d

    # In-situ composition varies within one sample, so it is an input axis.
    if spec.series.in_situ:
        for col, s in comp_cols.items():
            # A titration keeps the axis it was run along; a molality keeps its unit.
            axis_unit = s.unit if s.quantity == MOLALITY and s.unit else "1"
            d = Dimension(
                dimensionID=_dimension_id(
                    ColumnSpec(
                        role="input",
                        quantity=s.quantity or "mole_fraction",
                        unit=axis_unit,
                        compound=s.compound,
                    ),
                    col,
                    taken,
                ),
                axisIndex=len(in_dims),
                quantity=_quantity(s.quantity or "mole_fraction", where=f"column {col!r}"),
                unit=_unit(axis_unit),
                appliesTo=s.compound,
            )
            in_dims.append(d)
            dim_of_column[col] = d

    out_dims: list[Dimension] = []
    for i, (col, s) in enumerate(outputs.items()):
        d = Dimension(
            dimensionID=_dimension_id(s, col, taken),
            axisIndex=i,
            quantity=_quantity(s.quantity, where=f"column {col!r}"),
            unit=_unit(s.unit),
            appliesTo=s.compound,
            phase=s.phase,
            methodID=method_ids.get(s.method) if s.method else None,
        )
        out_dims.append(d)
        dim_of_column[col] = d

    stated_uncertainties = {
        col: _stated_uncertainty(u) for col, u in spec.uncertainties.items()
    }

    # -- constants become fixed conditions, shared by every series --------
    const_dims: list[Dimension] = []
    const_conditions: list[Condition] = []
    # A molality held for the whole table is part of each sample's composition
    # and is resolved with it (`_constant_molalities`) — except in a titration,
    # whose composition is an axis: there it stays a fixed condition.
    held = [
        c for c in spec.constants
        if c.quantity != MOLALITY or spec.series.in_situ
    ]
    for i, c in enumerate(held):
        d = Dimension(
            dimensionID=_dimension_id(
                ColumnSpec(role="input", quantity=c.quantity, unit=c.unit, compound=c.compound),
                f"fixed_{c.quantity}",
                taken,
            ),
            axisIndex=len(in_dims) + i,
            quantity=_quantity(c.quantity, where=f"constant {c.quantity!r}"),
            unit=_unit(c.unit),
            appliesTo=c.compound,
        )
        const_dims.append(d)
        const_conditions.append(
            Condition(
                conditionID=f"fix_{d.dimensionID}",
                dimensionID=d.dimensionID,
                quantity=d.quantity,
                value=c.value,
                unit=_unit(c.unit),
                uncertainty=_stated_uncertainty(c.uncertainty) if c.uncertainty else None,
                appliesTo=c.compound,
            )
        )

    state_space = StateSpace(
        stateSpaceID="ss",
        name=spec.dataset.name,
        inputParameter=in_dims + const_dims,
        outputProperty=out_dims,
    )

    # -- group rows into series ------------------------------------------
    _check_water_stated(df, spec, comp_cols)
    group_cols = list(spec.series.key)
    # Rows measured on different prepared batches are different samples, so
    # different series — as rows of different compositions are.
    group_cols += [c for c in spec.by_role("sample") if c not in group_cols]
    if not spec.series.in_situ:
        group_cols += [c for c in comp_cols if c not in group_cols]
        # A different ratio — or the same ratio between different compounds —
        # is a different prepared mixture, so it is a different sample.
        for col, s in ratio_cols.items():
            for c in [col, *(s.component_columns or [])]:
                if c not in group_cols:
                    group_cols.append(c)
        # One sample stored differently is a different state of it.
        df, states = sample_context.split_by_storage(df, spec, group_cols)
        group_cols += states

    if group_cols:
        grouped = df.groupby(group_cols, dropna=False, sort=False)
        groups = list(grouped)
    else:
        groups = [((), df)]

    molar_masses = _molar_masses(spec)
    series_list: list[Series] = []
    sample_links: list[sample_context.SeriesSample] = []
    phase_col = next(iter(spec.by_role("phase")), None)
    left_out: list[int] = []  # rows that hold no value, no failure and no note
    for gi, (key, chunk) in enumerate(groups, start=1):
        first = chunk.iloc[0]
        conditions = list(const_conditions)
        if not spec.series.in_situ:
            row_no = int(chunk.index[0]) + 2
            comp = _sample_composition(
                first,
                spec,
                comp_cols,
                ratio_cols,
                row_no=row_no,
                tolerance=composition_tolerance,
                stated=stated_uncertainties,
                molar_masses=molar_masses,
            )
            if comp is not None:
                if spec.water_basis:
                    comp.waterBasis = WaterBasis(spec.water_basis)
                conditions.append(Condition(conditionID="composition", composition=comp))

        datapoints = []
        empty: dict[int, str] = {}  # row without a value -> the id its point would have
        for n, (idx, row) in enumerate(chunk.iterrows(), start=1):
            row_no = int(idx) + 2  # 1-based, past the header — matches the spreadsheet
            in_vals, out_vals = [], []
            for col, s in spec.columns.items():
                if col not in dim_of_column:
                    continue
                cell = row.get(col)
                if s.inline_uncertainty:
                    cell, _ = split_inline_uncertainty(cell)
                value = _number(cell, column=col, row=row_no)
                if value is None:
                    continue  # sparse output is allowed
                dv = DimensionValue(
                    dimensionID=dim_of_column[col].dimensionID,
                    value=_scaled(value, s),
                    uncertainty=_uncertainty(row, s, row_no, col, stated_uncertainties),
                )
                (out_vals if s.role == "output" else in_vals).append(dv)
            phase = _row_phase(row.get(phase_col), row_no) if phase_col else None
            # A row without a value still says something when the sample had
            # failed: "attempted but impossible" (schema, DataPoint.outputValue).
            if not in_vals and not out_vals and phase not in _FAILED_PHASES:
                empty[row_no] = f"s{gi}_p{n}"
                continue
            datapoints.append(
                DataPoint(
                    datapointID=f"s{gi}_p{n}",
                    inputValue=in_vals,
                    outputValue=out_vals,
                    observedPhase=phase,
                )
            )

        storage = sample_context.storage_for(chunk, spec, method_ids)
        if not datapoints and sample_context.notes_an_observation(chunk, spec):
            # Nothing measured, but the rows say what became of the sample.
            datapoints = [DataPoint(datapointID=pid) for pid in empty.values()]
            empty = {}
        left_out += empty
        if not datapoints:
            continue
        # One phase throughout is the series'; a point keeps its own only
        # where it differs, or where it explains a missing value.
        series_phase = _enum_phase(spec.series.phase)
        observed = {p.observedPhase for p in datapoints}
        if len(observed) == 1 and None not in observed:
            series_phase = observed.pop()
            for p in datapoints:
                if p.outputValue:
                    p.observedPhase = None
        # A series' rows are one prepared sample (the grouping says so); what
        # the table states about it — which batch, how it was prepared, how it
        # was stored — is linked once every series exists (samples.attach).
        series = Series(
            seriesID=f"series_{gi}",
            description=_series_label(group_cols, key),
            phase=series_phase,
            sampleStorage=storage,
            condition=conditions,
            datapoint=datapoints,
        )
        series_list.append(series)
        sample_links.append(
            sample_context.SeriesSample(
                series=series,
                ref=sample_context.sample_ref(chunk, spec),
                preparation=_preparation_for(chunk, spec.preparation_columns),
                index=gi,
            )
        )

    if not series_list:
        raise TabularIngestError("the table produced no data points — is it empty?")
    if left_out:
        logger.warning("row(s) %s hold no value and were left out", sorted(left_out))
    samples = sample_context.attach(sample_links, spec, method_ids)

    method = None
    if spec.method:
        method = sample_context.method_from("method", spec.method)

    # Composition coordinates become declared axes, bound per entry (v3.3 D1),
    # so the input vector assembles by ID join like every other coordinate.
    state_space.inputParameter.extend(
        declare_composition_axes(series_list, len(state_space.inputParameter))
    )

    citation = None
    if spec.document.citation:
        from fairfluids.core.lib import Citation

        citation = Citation(**spec.document.citation.model_dump(exclude_none=True))

    systems, datasets = _split_by_system(
        series_list, compounds, spec, state_space, method
    )

    return assign_ids(
        FAIRFluidsDocument(
            documentID=spec.document.documentID,
            version=SCHEMA_VERSION,
            citation=citation,
            curation=_curation(source_path),
            compound=compounds,
            system=systems,
            sample=samples,
            stateSpace=[state_space],
            method=([method] if method else []) + sample_context.further_methods(spec),
            dataset=datasets,
        )
    )


def _series_members(series: Series) -> Optional[frozenset[str]]:
    """Which compounds a sample actually contains, from its composition."""
    for condition in series.condition or []:
        if condition.composition and condition.composition.entry:
            return frozenset(
                e.compoundID for e in condition.composition.entry if e.compoundID
            )
    return None


def _split_by_system(
    series_list: list[Series],
    compounds: list[Compound],
    spec: Any,
    state_space: StateSpace,
    method: Optional[Method],
) -> tuple[list[System], list[DataSet]]:
    """One System per distinct set of components, and a DataSet for each.

    A System declares *membership* — which compounds are present — and the
    schema puts ``systemID`` on the DataSet. So a table listing three different
    eutectic solvents describes three systems, not one: a single System over all
    four compounds would claim a fluid that was never prepared, and it would
    claim it in the one field that says what was measured.

    Membership is not asked for: it follows from each Series' composition, which
    the mapping already had to state. Series without a composition cannot be
    told apart this way and stay together under the declared compounds.

    The identifier is derived from the membership rather than fixed, so that two
    tables of one paper measuring the *same* mixture land on one system when
    their documents are merged, and two measuring different mixtures do not.
    A constant ``"sys"`` made the second case collapse into the first silently.
    """
    grouped: dict[Optional[frozenset[str]], list[Series]] = {}
    for series in series_list:
        grouped.setdefault(_series_members(series), []).append(series)
    if not grouped:
        grouped = {None: []}

    single = len(grouped) == 1
    systems: list[System] = []
    datasets: list[DataSet] = []
    taken: set[str] = set()

    for members, group in grouped.items():
        ids = _ordered(members, compounds) if members else [c.compoundID for c in compounds]
        label = "/".join(ids)
        suffix = "_".join(ids)
        system_id = _unique(f"sys_{suffix}" if suffix else "sys", taken)
        systems.append(
            System(
                systemID=system_id,
                # With one system the mapping's name stands on its own; with
                # several it says what they have in common, so each is qualified.
                name=spec.system.name
                if single or not spec.system.name
                else f"{spec.system.name} — {label}",
                description=spec.system.description,
                component=[
                    Component(compoundID=cid, role=sample_context.role_of(spec, cid))
                    for cid in ids
                ],
            )
        )
        datasets.append(
            DataSet(
                datasetID=_unique(f"dataset_{suffix}" if suffix else "dataset", taken),
                name=spec.dataset.name
                if single or not spec.dataset.name
                else f"{spec.dataset.name} — {label}",
                description=spec.dataset.description,
                systemID=system_id,
                stateSpaceID=state_space.stateSpaceID,
                methodID=method.methodID if method else None,
                series=group,
            )
        )
    return systems, datasets


def _ordered(members: Optional[frozenset[str]], compounds: list[Compound]) -> list[str]:
    """Members in the mapping's declaration order, so ids are reproducible."""
    if not members:
        return []
    declared = [c.compoundID for c in compounds]
    known = [cid for cid in declared if cid in members]
    return known + sorted(members - set(known))


def _unique(candidate: str, taken: set[str]) -> str:
    name, n = candidate, 2
    while name in taken:
        name, n = f"{candidate}_{n}", n + 1
    taken.add(name)
    return name


#: How published tables print a value and its uncertainty in one cell.
_PLUS_MINUS = re.compile(r"\s*(?:±|\+/-|\+-)\s*")

#: What the mapping may call the reported uncertainty. Deliberately short: a
#: paper that does not say which kind it reports gets the neutral default.
_UNCERTAINTY_TYPES = {
    "standard": UncertaintyType.STANDARD_UNCERTAINTY,
    "expanded": UncertaintyType.EXPANDED_UNCERTAINTY,
    "combined": UncertaintyType.COMBINED_STANDARD_UNCERTAINTY,
    "standard_deviation": UncertaintyType.STANDARD_DEVIATION,
}


def split_inline_uncertainty(cell: Any) -> tuple[Any, Optional[str]]:
    """Split ``"416.0 ± 2.4"`` into its value and its uncertainty.

    Publication tables print both in one cell. Splitting them in code preserves
    the rule that no measured number is ever retyped: the mapping only says the
    column is written this way, and both parts come from the cell.
    """
    if not isinstance(cell, str):
        return cell, None
    parts = _PLUS_MINUS.split(cell.strip(), maxsplit=1)
    if len(parts) != 2:
        return cell, None
    return parts[0], parts[1]


def _uncertainty_type(s: ColumnSpec) -> UncertaintyType:
    if not s.uncertainty_type:
        return UncertaintyType.STANDARD_UNCERTAINTY
    key = str(s.uncertainty_type).strip().lower()
    if key not in _UNCERTAINTY_TYPES:
        raise TabularIngestError(
            f"unknown uncertainty_type {s.uncertainty_type!r}; "
            f"expected one of {sorted(_UNCERTAINTY_TYPES)}"
        )
    return _UNCERTAINTY_TYPES[key]


def _scaled(value: float, s: ColumnSpec) -> float:
    """Apply the column's scale factor, if the header carried one.

    A header reading ``V_m^E (x 10^6 m3 mol-1)`` prints every value multiplied
    by a million. Declaring the factor keeps the arithmetic out of the mapping
    author's head, which is where it turns into a silent factor-of-ten.

    The multiplication runs in decimal. Moving the point by a power of ten is
    exact there, while in binary ``-0.1234 * 1e-6`` lands on
    ``-1.2339999999999998e-07`` and puts sixteen digits into a document that
    reported four.
    """
    if s.scale is None:
        return value
    return float(Decimal(str(value)) * Decimal(str(s.scale)))


def _stated_uncertainty(u: Any) -> Uncertainty:
    """The uncertainty a footnote states for a whole column.

    The footnote itself is kept as the source, because the number is the one
    part of the uncertainty that does not sit in a cell — without the sentence
    there is no way to see where it came from.
    """
    kind = _UNCERTAINTY_TYPES.get(str(u.type or "standard").strip().lower())
    if kind is None:
        raise TabularIngestError(
            f"unknown uncertainty type {u.type!r}; "
            f"expected one of {sorted(_UNCERTAINTY_TYPES)}"
        )
    return Uncertainty(value=abs(u.value), type=kind, source=u.quote)


def _uncertainty(
    row: pd.Series,
    s: ColumnSpec,
    row_no: int,
    column: Optional[str] = None,
    stated: Optional[dict[str, Uncertainty]] = None,
) -> Optional[Uncertainty]:
    if s.inline_uncertainty:
        _, reported = split_inline_uncertainty(row.get(column))
        if reported is None:
            return None
        value = _number(reported, column=column or "", row=row_no)
        if value is None:
            return None
        return Uncertainty(value=abs(_scaled(value, s)), type=_uncertainty_type(s))

    if not s.uncertainty:
        # A value stated once under the table applies to every row of it.
        return (stated or {}).get(column or "")
    value = _number(row.get(s.uncertainty), column=s.uncertainty, row=row_no)
    if value is None:
        return None
    # The uncertainty column is printed at the value's scale, not in `unit`.
    return Uncertainty(value=abs(_scaled(value, s)), type=_uncertainty_type(s))


def _preparation_for(chunk: pd.DataFrame, columns: dict[str, ColumnSpec]) -> Optional[Preparation]:
    """Build the Preparation a series' rows describe, if any column does.

    A formulation table prints how a sample was made next to what it is made
    of — the temperature it was stirred at until it turned liquid, say. That is
    not measured *on* the sample, so it belongs here rather than on an axis;
    calling it a melting point would be a reading the paper never made.

    One series is one physical sample, so its rows must agree about how it was
    prepared. They disagree only when the grouping is wrong, and silently
    taking the first row would bury that.
    """
    if not columns:
        return None

    fields: dict[str, Any] = {}
    for col, spec in columns.items():
        values = {
            str(v).strip()
            for v in chunk[col].tolist()
            if v is not None
            and str(v).strip()
            and not (isinstance(v, float) and math.isnan(v))
        }
        if not values:
            continue
        if len(values) > 1:
            raise TabularIngestError(
                f"column {col!r} describes how the sample was prepared, but its rows "
                f"disagree within one series ({sorted(values)}). Rows that were "
                "prepared differently are different samples — add the column to "
                "`series.key`."
            )
        raw = values.pop()
        if PREPARATION_FIELDS[spec.field]:
            fields[spec.field] = _number(raw, column=col, row=int(chunk.index[0]) + 2)
            fields[f"{spec.field}Unit"] = _unit(spec.unit)
        else:
            fields[spec.field] = raw

    return Preparation(**fields) if fields else None


def _series_label(group_cols: list[str], key: Any) -> Optional[str]:
    if not group_cols:
        return None
    values = key if isinstance(key, tuple) else (key,)
    return ", ".join(
        f"{c}={v}" for c, v in zip(group_cols, values, strict=True)
        if not (v is None or (isinstance(v, float) and math.isnan(v)))
    ) or None


def _curation(source_path: Optional[Path]) -> Curation:
    from datetime import date

    source_hash = None
    if source_path is not None and Path(source_path).exists():
        source_hash = hashlib.sha256(Path(source_path).read_bytes()).hexdigest()
    return Curation(
        extractionMethod=ExtractionMethod.PROGRAMMATIC,
        tool="fairfluids.ingest.tabular",
        toolVersion=_version(),
        date=date.today().isoformat(),
        sourceHash=source_hash,
        reviewStatus=ReviewStatus.UNREVIEWED,
    )


def _version() -> str:
    import fairfluids

    return fairfluids.__version__
