"""Turn what a source states about a sample's composition into mole fractions.

This is the decision at the heart of every import: the source reports a
composition in some basis — mole or mass fractions, molalities, a molar ratio
a deep eutectic solvent was prepared at, fractions *within the solvent*, an
amount per kg of solution — and the document stores mole fractions only
(decision 7.2), with the reported value kept as provenance. Which conversion
applies, and when the honest answer is "this cannot be resolved", used to be
decided inside the ThermoML builder, in one 235-line method threading five
mutable dicts. Here it is one pure function over typed input:

    resolve_composition(terms, sample)
        -> MoleFractions | Phased | Scalars | Dropped | NoComposition

* :class:`Term` — one stated quantity: compound, value, *kind* (the basis),
  *scope* (of the whole sample, or within the solvent), the *phase* it was
  stated for, and the reported unit. Terms are source-neutral; the ThermoML
  builder and the table ingest both translate their own vocabulary into them.
* :class:`Sample` — what is known about the mixture: its components, which of
  them form the solvent (ThermoML ``<Solvent>``), and their molar masses.

The routes are tried in a fixed, documented order (:data:`ROUTES`). Whatever
route resolves, one place (:func:`_finish`) applies the invariants every
composition must meet: zero fractions are absent, Σ > 1 beyond the reported
precision is impossible (dropped, never stored), and Σ < 1 is a partial
composition marked ``under_determined`` — never completed by guessing.

Phases. A source that states the composition of more than one phase (the
liquid x and vapour y of a VLE point) describes several compositions, not one:
the adapter gives every term its phase, and each phase is resolved on its own
into a phase-resolved composition (:class:`Phased`). Terms without a phase are
the overall (whole-sample) composition. Which of the two applies is the
adapter's call, made once per dataset — never guessed here.

Rule of thumb carried over from the composition bugs of 2026-07: never resolve
a composition that ignores a stated term. When in doubt, drop — with a reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Mapping, Optional, Sequence, Union

from fairfluids.core import composition as conv
from fairfluids.core.precision import rounding_budget

__all__ = [
    "Dropped",
    "MoleFractions",
    "NoComposition",
    "Phased",
    "ROUTES",
    "Sample",
    "Scalars",
    "Scope",
    "Source",
    "Term",
    "resolve_composition",
]

#: Σ within this of 1 counts as closed — the floor under the rounding budget
#: of the reported precision (:func:`~fairfluids.core.precision.rounding_budget`).
CLOSED_TOL = 1e-6

FRACTIONS = frozenset({"mole_fraction", "mass_fraction", "volume_fraction"})
#: Component-specific measures that are not simplex fractions (never sum to 1).
MEASURES = frozenset({"molality", "molarity", "molar_concentration", "mass_concentration"})
#: Measures per volume: without a density they say nothing about amounts.
NEEDS_DENSITY = frozenset({"molarity", "molar_concentration", "mass_concentration", "volume_fraction"})
AMOUNT_PER_SOLUTION_MASS = "amount_per_solution_mass"  # mol solute / kg solution
AMOUNT_PER_SOLVENT_MASS = "amount_per_solvent_mass"    # mol component / kg solvent
RATIOS = frozenset({
    "binary_solvent_amount_ratio",
    "binary_solvent_mass_ratio",
    "solute_solvent_amount_ratio",
    "solute_solvent_mass_ratio",
})


class Scope(str, Enum):
    TOTAL = "total"      # a share of the whole sample
    SOLVENT = "solvent"  # a share within the solvent (ThermoML "Solvent: …")


@dataclass(frozen=True)
class Term:
    """One stated composition quantity, source-neutral."""

    compound: Optional[str]
    value: float
    kind: str
    scope: Scope = Scope.TOTAL
    unit: Any = None  # as reported; provenance only
    #: The phase the term was stated for (a schema ``Phase`` value), or
    #: ``None`` for the overall composition. See the module docstring.
    phase: Optional[str] = None


@dataclass(frozen=True)
class Sample:
    components: tuple[str, ...]
    solvents: tuple[str, ...] = ()
    molar_masses: Mapping[str, Optional[float]] = field(default_factory=dict)


@dataclass(frozen=True)
class Source:
    """Where one stored mole fraction came from (CompositionEntry.source*)."""

    basis: str
    value: float
    unit: Any = None


@dataclass(frozen=True)
class MoleFractions:
    fractions: dict[str, float]           # component order, > 0 only
    sources: dict[str, Source]            # converted entries only
    closure: Optional[str]                # None = complete; "under_determined"
    route: str
    phase: Optional[str] = None           # None = the overall composition


@dataclass(frozen=True)
class Phased:
    """One composition per phase the source stated it for (VLE x and y)."""

    compositions: tuple[MoleFractions, ...]


@dataclass(frozen=True)
class Scalars:
    """Non-fraction measures (molality, concentration) that cannot become mole
    fractions here: kept as they were stated, as scalar conditions."""

    terms: tuple[Term, ...]


@dataclass(frozen=True)
class Dropped:
    reason: str


@dataclass(frozen=True)
class NoComposition:
    """No composition was stated (a pure compound, or composition measured as
    an output rather than fixed for the sample)."""


Resolution = Union[MoleFractions, Phased, Scalars, Dropped, NoComposition]


# ---------------------------------------------------------------------------
# Working state of one resolution (built once from the terms)
# ---------------------------------------------------------------------------


@dataclass
class _Terms:
    """The stated terms, grouped, plus which of them a route has used."""

    total: dict[str, Term]                 # TOTAL-scope fractions and measures
    solvent_fractions: dict[str, Term]     # SOLVENT-scope fractions
    solvent_molality: dict[str, Term]      # SOLVENT-scope molality
    per_solution_mass: dict[str, Term]     # AMOUNT_PER_SOLUTION_MASS
    per_solvent_mass: dict[str, Term]      # AMOUNT_PER_SOLVENT_MASS
    ratios: list[Term]
    solvents: list[str]                    # may be inferred during resolution
    stated: list[Term] = field(default_factory=list)
    unattributed: list[Term] = field(default_factory=list)  # no component named
    conflicts: list[tuple[Term, Term]] = field(default_factory=list)
    consumed: set[int] = field(default_factory=set)
    # a term stated twice with the same value; a derived term's origins
    _also: dict[int, list[Term]] = field(default_factory=dict)

    @classmethod
    def split(cls, terms: Sequence[Term], sample: Sample) -> "_Terms":
        t = cls({}, {}, {}, {}, {}, [], list(sample.solvents))
        for term in terms:
            if term.compound is None:
                t.unattributed.append(term)
                continue
            t.stated.append(term)
            if term.kind in RATIOS:
                t.ratios.append(term)
                continue
            group = t._group_for(term)
            previous = group.get(term.compound)
            if previous is not None:
                if previous.kind == term.kind and previous.value == term.value:
                    t._also.setdefault(id(previous), []).append(term)  # restated
                    continue
                t.conflicts.append((previous, term))
            group[term.compound] = term
        return t

    def _group_for(self, term: Term) -> dict[str, Term]:
        if term.kind == AMOUNT_PER_SOLUTION_MASS:
            return self.per_solution_mass
        if term.kind == AMOUNT_PER_SOLVENT_MASS:
            return self.per_solvent_mass
        if term.scope is Scope.SOLVENT and term.kind in FRACTIONS:
            return self.solvent_fractions
        if term.scope is Scope.SOLVENT and term.kind == "molality":
            return self.solvent_molality
        return self.total

    def consume(self, *terms: Term) -> None:
        stack = list(terms)
        while stack:
            term = stack.pop()
            if id(term) in self.consumed:
                continue
            self.consumed.add(id(term))
            stack.extend(self._also.get(id(term), ()))

    def derived(self, term: Term, origins: Sequence[Term]) -> Term:
        """*term* stands for *origins*: consuming it consumes them."""
        self._also[id(term)] = list(origins)
        return term

    def unused(self) -> list[Term]:
        return [t for t in self.stated if id(t) not in self.consumed]

    def solvent_basis(self) -> dict[str, tuple[float, str]]:
        return {c: (t.value, t.kind) for c, t in self.solvent_fractions.items()}

    def known_mole(self) -> dict[str, float]:
        return {c: t.value for c, t in self.total.items() if t.kind == "mole_fraction"}


# A route returns: None (does not apply / fall through), a final Resolution, or
# (fractions, sources-by-provenance) for _finish to check and classify.
_Raw = tuple[dict[str, float], dict[str, Source]]
_RouteResult = Optional[Union[Resolution, _Raw]]


def _total_sources(t: _Terms) -> dict[str, Source]:
    """Provenance of total-basis entries converted from another basis."""
    out = {}
    for cid, term in t.total.items():
        if term.kind != "mole_fraction":
            unit = term.unit
            code = getattr(unit, "ucumCode", None)
            out[cid] = Source(term.kind, term.value, unit if code not in (None, "1") else None)
    return out


def _with(sources: dict[str, Source], t: _Terms) -> dict[str, Source]:
    """Route provenance first, then the total-basis entries' own."""
    return {**_total_sources(t), **sources}


# ---------------------------------------------------------------------------
# Routes, in the order they are tried
# ---------------------------------------------------------------------------


def _prepare_solvent_basis(t: _Terms, sample: Sample) -> Optional[Dropped]:
    """Express solvent-molality and amount-per-solvent-mass terms as a
    solvent-internal mole-fraction basis, so the solvent route handles them."""
    if t.solvent_molality and not t.solvent_fractions:
        values = {c: x.value for c, x in t.solvent_molality.items()}
        y = conv.solvent_molality_mole_basis(values, t.solvents, dict(sample.molar_masses))
        if y is None:
            mm = sample.molar_masses
            missing = any(not mm.get(c) for c in (*t.solvents, *t.solvent_molality))
            return Dropped("missing_molar_mass" if missing else "solvent_basis")
        origins = list(t.solvent_molality.values())
        t.solvent_fractions = {
            c: t.derived(Term(c, v, "mole_fraction", Scope.SOLVENT), origins)
            for c, v in y.items()
        }
    if t.per_solvent_mass and not t.solvent_fractions:
        solvents = t.solvents or [
            c for c in sample.components
            if c not in t.total and c not in t.per_solution_mass
        ]
        values = {c: x.value for c, x in t.per_solvent_mass.items()}
        y = conv.solvent_amount_per_mass_mole_basis(values, solvents, dict(sample.molar_masses))
        if y is None:
            return Dropped("solvent_amount_per_mass")
        origins = list(t.per_solvent_mass.values())
        t.solvent_fractions = {
            c: t.derived(Term(c, v, "mole_fraction", Scope.SOLVENT), origins)
            for c, v in y.items()
        }
        t.solvents = solvents
    return None


def _route_ratio(t: _Terms, sample: Sample) -> _RouteResult:
    """One composition-defining amount/mass ratio (DES, LTTM), alone or next
    to the mole fraction of a diluent: exact.

    Anything else next to the ratio — a mass fraction, a molality, fractions
    within a mixed solvent, a second ratio — is the frame route's.
    """
    if not t.ratios:
        return None
    if len(t.ratios) > 1 or _beyond_ratio_and_mole(t):
        return None
    derived = _from_ratio(t, sample)
    if derived is None:
        return Dropped("ratio_unresolved")
    fracs, ratio_ids, kind, value = derived
    t.consume(*t.ratios, *(x for x in t.total.values() if x.kind == "mole_fraction"))
    return fracs, _with({cid: Source(kind, value) for cid in ratio_ids}, t)


def _beyond_ratio_and_mole(t: _Terms) -> bool:
    """Terms the plain ratio route cannot use: all but total mole fractions."""
    return bool(
        t.solvent_fractions or t.solvent_molality or t.per_solution_mass
        or t.per_solvent_mass
        or any(x.kind != "mole_fraction" for x in t.total.values())
    )


def _route_frame(t: _Terms, sample: Sample) -> _RouteResult:
    """Ratios combined with other terms: solve in the frame of the solvent.

    The *frame* is the part of the sample whose internal composition is
    stated: a binary solvent (from its ratio), a mixed solvent (from its
    solvent-internal fractions), the pair a lone solute/solvent ratio defines
    when everything else is a share of the whole, or else the single solvent.
    Every other component is stated either *per frame* — a solute/solvent
    amount or mass ratio, a molality — or as a *share of the whole sample* —
    a total mole or mass fraction. Taking one mole of frame, the per-frame
    amounts follow directly and the shares from the closure of the total:

        n_frame,i = y_i                     (Σ y = 1)
        n_j       = a_j                     (per mole of frame)
        n_k       = x_k · N,  N = (1 + Σa) / (1 − Σx)      (mole shares)
        n_k       = w_k · m / M_k,  m = (M_F + Σ a M) / (1 − Σw)   (mass shares)

    A component with no term is absent, as on the other routes (the solute
    whose solubility is the measured output).
    """
    if not t.ratios:
        return None
    components = list(sample.components)
    mm = dict(sample.molar_masses)
    if any(x.kind in NEEDS_DENSITY for x in t.total.values()):
        return Dropped("needs_density")
    if t.per_solution_mass or t.per_solvent_mass:
        return None  # not combined here: left unused, so the composition drops

    binary = [r for r in t.ratios if r.kind.startswith("binary_solvent")]
    per_solvent = [r for r in t.ratios if r.kind.startswith("solute_solvent")]
    molality = [x for x in t.total.values() if x.kind == "molality"]
    shares = [x for x in t.total.values() if x.kind in ("mole_fraction", "mass_fraction")]
    used: list[Term] = list(t.ratios) + molality + shares

    # 1. The frame and its mole basis y.
    frame_sources: dict[str, Source] = {}
    if len(binary) > 1 or (binary and t.solvent_fractions):
        return Dropped("ratio_unresolved")  # the solvent defined twice
    if binary:
        pair = _binary_partner(binary[0], t, sample)
        if pair is None:
            return Dropped("ratio_unresolved")
        y = _pair_mole_basis(binary[0], pair, mm)
        frame_sources = {c: Source(binary[0].kind, binary[0].value) for c in pair}
    elif t.solvent_fractions:
        y = conv.solvent_mole_basis(t.solvent_basis(), t.solvents, mm)
        frame_sources = {
            c: Source(f"solvent_{x.kind}", x.value) for c, x in t.solvent_fractions.items()
        }
        used += list(t.solvent_fractions.values())
    elif len(per_solvent) == 1 and shares and not molality:
        # A lone solute/solvent ratio next to shares of the whole: the ratio
        # fixes the pair, the shares fix the rest.
        solvent = _single_solvent(t, sample, exclude=per_solvent[0].compound)
        if solvent is None:
            return Dropped("ratio_unresolved")
        pair = (per_solvent[0].compound, solvent)
        y = _pair_mole_basis(per_solvent[0], pair, mm)
        frame_sources = {c: Source(per_solvent[0].kind, per_solvent[0].value) for c in pair}
        per_solvent = []
    else:
        solvent = _single_solvent(t, sample, exclude=None)
        if solvent is None:
            return Dropped("ratio_unresolved")
        y = {solvent: 1.0}
    if y is None:
        return Dropped("missing_molar_mass")
    frame_mass = _mean_molar_mass(y, mm)  # g per mole of frame; None if unknown

    # 2. Per-frame amounts a_j (mol per mol of frame).
    amounts: dict[str, float] = {}
    sources: dict[str, Source] = {}
    for term in [*per_solvent, *molality]:
        cid = term.compound
        if cid in y or cid in amounts:
            return Dropped("ratio_unresolved")  # a frame member stated as a solute
        if term.kind == "solute_solvent_amount_ratio":
            amounts[cid] = term.value
        elif frame_mass is None or (term.kind == "solute_solvent_mass_ratio" and not mm.get(cid)):
            return Dropped("missing_molar_mass")
        elif term.kind == "solute_solvent_mass_ratio":
            amounts[cid] = term.value * frame_mass / mm[cid]  # type: ignore[operator]
        else:  # molality, mol per kg of solvent
            amounts[cid] = term.value * frame_mass / 1000.0
        sources[cid] = Source(term.kind, term.value, term.unit)

    # 3. Shares of the whole sample.
    if any(x.compound in y or x.compound in amounts for x in shares):
        return Dropped("ratio_unresolved")
    n = {**y, **amounts}
    kinds = {x.kind for x in shares}
    if len(kinds) > 1:
        return Dropped("mixed_basis")
    if shares:
        total_share = sum(x.value for x in shares)
        if total_share > 1.0 + rounding_budget([x.value for x in shares], CLOSED_TOL):
            return Dropped("sum_exceeds_one")
        if total_share >= 1.0 - CLOSED_TOL:
            # The shares are the whole sample (water at w = 1): the frame and
            # its solutes are absent, whatever ratio they were stated at.
            if kinds == {"mass_fraction"} and any(not mm.get(x.compound) for x in shares):
                return Dropped("missing_molar_mass")
            n = {
                x.compound: x.value if kinds == {"mole_fraction"} else x.value / mm[x.compound]  # type: ignore[operator]
                for x in shares
            }
            t.consume(*used)
            total = sum(n.values())
            return {c: n.get(c, 0.0) / total for c in components}, _total_sources(t)
        if kinds == {"mole_fraction"}:
            amount = (1.0 + sum(amounts.values())) / (1.0 - total_share)
            n.update({x.compound: x.value * amount for x in shares})
        else:
            if frame_mass is None or any(not mm.get(c) for c in amounts) or any(
                not mm.get(x.compound) for x in shares
            ):
                return Dropped("missing_molar_mass")
            mass = (frame_mass + sum(a * mm[c] for c, a in amounts.items())) / (1.0 - total_share)  # type: ignore[operator]
            n.update({x.compound: x.value * mass / mm[x.compound] for x in shares})  # type: ignore[operator]
    total = sum(n.values())
    if total <= 0.0:
        return None
    t.consume(*used)
    fracs = {c: n.get(c, 0.0) / total for c in components}
    return fracs, _with({**frame_sources, **sources}, t)


def _binary_partner(term: Term, t: _Terms, sample: Sample) -> Optional[tuple[str, str]]:
    """The binary solvent ``(A, B)`` a ratio ``n_A/n_B`` (or ``m_A/m_B``) names."""
    a = term.compound
    components = list(sample.components)
    if a not in components:
        return None
    others = [c for c in components if c != a]
    declared = [c for c in t.solvents if c in components and c != a]
    stated = {x.compound for x in t.stated}
    unstated = [c for c in others if c not in stated]
    for candidates in (others, declared, unstated):
        if len(candidates) == 1:
            return a, candidates[0]
    return None


def _single_solvent(t: _Terms, sample: Sample, *, exclude: Optional[str]) -> Optional[str]:
    """The one solvent a per-solvent term refers to: the declared one, or the
    only component nothing is stated for."""
    components = list(sample.components)
    declared = [c for c in t.solvents if c in components and c != exclude]
    if declared:
        return declared[0] if len(declared) == 1 else None
    stated = {x.compound for x in t.stated}
    unstated = [c for c in components if c not in stated and c != exclude]
    return unstated[0] if len(unstated) == 1 else None


def _pair_mole_basis(
    term: Term, pair: tuple[str, str], mm: Mapping[str, Optional[float]]
) -> Optional[dict[str, float]]:
    """Mole basis of the pair ``(A, B)`` from ``n_A/n_B`` or ``m_A/m_B``."""
    a, b = pair
    r = term.value
    if term.kind.endswith("_mass_ratio"):
        if not mm.get(a) or not mm.get(b):
            return None
        r = r * mm[b] / mm[a]  # type: ignore[operator]
    if r < 0.0:
        return None
    return {a: r / (1.0 + r), b: 1.0 / (1.0 + r)}


def _mean_molar_mass(y: Mapping[str, float], mm: Mapping[str, Optional[float]]) -> Optional[float]:
    if any(v > 0 and not mm.get(c) for c, v in y.items()):
        return None
    return sum(v * mm[c] for c, v in y.items() if v > 0)  # type: ignore[operator]


def _route_solvent_basis(t: _Terms, sample: Sample) -> _RouteResult:
    """Fractions within the solvent plus the solutes' own terms."""
    if not t.solvent_fractions:
        return None
    components = list(sample.components)
    mm = dict(sample.molar_masses)
    solvent_basis = t.solvent_basis()
    solute_total = {c: (x.value, x.kind) for c, x in t.total.items()
                    if x.kind in ("mole_fraction", "mass_fraction")}
    molality_solutes = {c: x.value for c, x in t.total.items() if x.kind == "molality"}
    # Any other solute measure (a concentration) needs the density.
    other_solutes = len(t.total) > len(solute_total) + len(molality_solutes)
    fracs = None
    if other_solutes:
        fracs = None
    elif solute_total and not molality_solutes:
        fracs = conv.solvent_solute_to_mole_fractions(components, solvent_basis, solute_total, mm, t.solvents)
    elif molality_solutes and not solute_total:
        fracs = conv.molalities_to_mole_fractions(components, molality_solutes, solvent_basis, mm, t.solvents)
    elif not t.total:
        # No solute term: the solute is the measured output (a solubility);
        # the stated composition is the solvent mixture alone.
        solvents = [c for c in t.solvents if c in components] or list(solvent_basis)
        y = conv.solvent_mole_basis(solvent_basis, solvents, mm)
        if y is not None:
            fracs = {c: y.get(c, 0.0) for c in components}
    if fracs is not None:
        t.consume(*t.solvent_fractions.values(), *t.total.values())
        sources = {c: Source(f"solvent_{kind}", v) for c, (v, kind) in solvent_basis.items()}
        return fracs, _with(sources, t)
    return Dropped("needs_density" if other_solutes else "solvent_basis")


def _route_per_solution_mass(t: _Terms, sample: Sample) -> _RouteResult:
    """Amount of solute per mass of solution: molar masses suffice."""
    if not t.per_solution_mass:
        return None
    components = list(sample.components)
    mm = dict(sample.molar_masses)
    mole_only = {c: x.value for c, x in t.total.items() if x.kind == "mole_fraction"}
    if len(mole_only) != len(t.total):
        return Dropped("solution_mass_mixed")
    per_mass = {c: x.value for c, x in t.per_solution_mass.items()}
    if mole_only:
        fracs = conv.solution_mass_with_mole_fractions(components, per_mass, mole_only, mm)
    else:
        fracs = conv.solution_molality_to_mole_fractions(components, per_mass, mm)
    if fracs is None:
        return Dropped("solution_mass")
    t.consume(*t.per_solution_mass.values(), *t.total.values())
    sources = {c: Source("solute_per_solution_mass", v) for c, v in per_mass.items()}
    return fracs, _with(sources, t)


def _route_total_basis(t: _Terms, sample: Sample) -> _RouteResult:
    """Shares of the whole sample, in one basis or mole+mass mixed."""
    if not t.total:
        return NoComposition()
    stripped = {c: (x.value, x.kind) for c, x in t.total.items()}
    fracs, status = conv.to_mole_fractions(
        list(sample.components), stripped, dict(sample.molar_masses), solvent_ids=t.solvents
    )
    if fracs is not None:
        t.consume(*t.total.values())
        return fracs, _total_sources(t)
    if {x.kind for x in t.total.values()} <= MEASURES:
        t.consume(*t.total.values())
        return Scalars(tuple(t.total.values()))
    return Dropped(status or "mixed_basis")


#: The routes, in order. The first that applies decides.
ROUTES: tuple[tuple[str, Callable[[_Terms, Sample], _RouteResult]], ...] = (
    ("ratio", _route_ratio),
    ("frame", _route_frame),
    ("solvent_basis", _route_solvent_basis),
    ("per_solution_mass", _route_per_solution_mass),
    ("total_basis", _route_total_basis),
)


def resolve_composition(terms: Sequence[Term], sample: Sample) -> Resolution:
    """Resolve the stated *terms* of one sample into mole fractions.

    Every stated term must be used by the route that resolves. A term a route
    leaves unused (a ratio next to a mass fraction it cannot combine, a
    solvent molality that does not resolve) means the stored composition
    would silently contradict the source — so the composition is dropped,
    with the reason ``unused_terms``. Two different values stated for the
    same component and basis are ``conflicting_terms``.

    Terms that carry a phase are resolved per phase (:class:`Phased`); every
    phase must resolve to mole fractions, or the whole sample is dropped.
    """
    phases = list(dict.fromkeys(t.phase for t in terms))
    if phases == [None] or not phases:
        return _resolve_one(terms, sample)
    if None in phases:
        # Some terms name a phase and some do not: which composition the
        # phase-less ones belong to is not stated.
        return Dropped("phase_ambiguous")
    parts = []
    for phase in phases:
        result = _resolve_one([t for t in terms if t.phase == phase], sample)
        if isinstance(result, NoComposition):
            continue
        if isinstance(result, Dropped):
            return result
        if not isinstance(result, MoleFractions):
            # A phase-resolved molality or concentration: no mole fractions to
            # store for that phase, and keeping the others would ignore it.
            return Dropped("phase_resolved_measure")
        parts.append(replace(result, phase=phase))
    return Phased(tuple(parts)) if parts else NoComposition()


def _resolve_one(terms: Sequence[Term], sample: Sample) -> Resolution:
    """One composition (overall, or of one phase) from its terms."""
    t = _Terms.split(terms, sample)
    if t.unattributed:
        # A composition term naming no component (ThermoML without RegNum)
        # cannot be placed; resolving the rest would ignore it.
        return Dropped("term_without_component")
    if t.conflicts:
        return Dropped("conflicting_terms")
    dropped = _prepare_solvent_basis(t, sample)
    if dropped is not None:
        return dropped
    for name, route in ROUTES:
        result = route(t, sample)
        if result is None:
            continue
        if isinstance(result, tuple):
            result = _finish(*result, sample=sample, route=name)
            if result is None:  # nothing positive left to store
                result = _nothing_positive(t)
        if isinstance(result, (MoleFractions, Scalars, NoComposition)) and t.unused():
            return Dropped("unused_terms")
        return result
    return Dropped("unused_terms") if t.stated else NoComposition()


def _nothing_positive(t: _Terms) -> Resolution:
    """A route resolved, but no component has a positive fraction.

    Every stated term zero is a statement of absence — the edge of a ternary
    scan, ``x_water = 0`` — and zero fractions are not stored: there is no
    fixed composition to write, and the series stands without one. A positive
    term that resolved to nothing is a degenerate conversion: drop.
    """
    if all(term.value == 0 for term in t.stated):
        return NoComposition()
    return Dropped("no_positive_fraction")


def _finish(
    fracs: dict[str, float], sources: dict[str, Source], *, sample: Sample, route: str
) -> Optional[Resolution]:
    """The invariants every resolved composition meets; ``None`` when nothing
    positive is left (no composition to store)."""
    present = {c: fracs.get(c, 0.0) for c in sample.components if fracs.get(c, 0.0) > 0}
    if not present:
        return None
    values = list(present.values())
    total = sum(values)
    # One budget both ways, the validator's (CMP001): what the reported
    # precision explains is closed — 0.3333 three times is a complete
    # equimolar ternary, not a partial one.
    budget = rounding_budget(values, CLOSED_TOL)
    if total > 1.0 + budget:
        return Dropped("sum_exceeds_one")
    closure = None if total >= 1.0 - budget else "under_determined"
    return MoleFractions(
        fractions=present,
        sources={c: s for c, s in sources.items() if c in present},
        closure=closure,
        route=route,
    )


# ---------------------------------------------------------------------------
# Ratio reconstruction (moved unchanged from the ThermoML builder)
# ---------------------------------------------------------------------------


def _from_ratio(t: _Terms, sample: Sample) -> Optional[tuple[dict[str, float], set[str], str, float]]:
    """Mole fractions from a single composition-defining ratio, or ``None``."""
    components = list(sample.components)
    mm = dict(sample.molar_masses)
    known_mole = t.known_mole()
    if len(t.ratios) != 1:
        return None  # several ratios: not resolvable here (-> ratio_unresolved)
    term = t.ratios[0]
    ratio_cid, ratio_value, kind = term.compound, term.value, term.kind
    if ratio_cid not in components:
        return None

    if kind in ("binary_solvent_amount_ratio", "binary_solvent_mass_ratio"):
        others = [c for c in components if c != ratio_cid]
        non_mole = [c for c in others if c not in known_mole]
        # The partner is the other <Solvent> member; a component with its own
        # reported mole fraction is a diluent, not the partner.
        solvent_others = [c for c in t.solvents if c in components and c != ratio_cid]
        if len(others) == 1:
            other = others[0]
        elif len(solvent_others) == 1:
            other = solvent_others[0]
        elif len(non_mole) == 1:
            other = non_mole[0]
        else:
            return None
        r = ratio_value
        if kind == "binary_solvent_mass_ratio":
            m_ratio, m_other = mm.get(ratio_cid), mm.get(other)
            if not m_ratio or not m_other:
                return None
            r = ratio_value * m_other / m_ratio  # n_A/n_B = (m_A/m_B)·M_B/M_A
        pair = {ratio_cid, other}
        diluent = {c: known_mole[c] for c in known_mole if c not in pair}
        if len(diluent) > 1:
            return None
        dil_x = next(iter(diluent.values())) if diluent else None
        try:
            derived = conv.mole_fractions_from_binary_solvent_amount_ratio(
                r, ratio_cid, other, known_mole, diluent_mole_fraction=dil_x
            )
        except ValueError:
            return None
        if not derived:
            return None
        fracs = dict(known_mole)
        fracs.update(derived)
        return conv.complete_mole_fractions(components, fracs), set(derived), kind, ratio_value

    if kind in ("solute_solvent_amount_ratio", "solute_solvent_mass_ratio"):
        solvents = [c for c in t.solvents if c in components and c != ratio_cid]
        if not solvents and len(components) == 2:
            solvents = [c for c in components if c != ratio_cid]
        if len(solvents) != 1:
            return None
        solvent = solvents[0]
        if kind == "solute_solvent_amount_ratio":
            derived = conv.mole_fractions_from_solute_solvent_amount_ratios(
                {ratio_cid: ratio_value}, solvent, components
            )
        else:
            derived = conv.mole_fractions_from_solute_solvent_mass_ratios(
                {ratio_cid: ratio_value}, solvent, mm, components
            )
        if not derived:
            return None
        return derived, {ratio_cid, solvent}, kind, ratio_value

    return None
