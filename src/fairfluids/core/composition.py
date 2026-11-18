"""Normalise composition to mole fractions — the common denominator.

Lives in ``core`` (stdlib only) because the ingest, which is base runtime,
resolves compositions with it; ``fairfluids.analysis.composition`` is an alias.

ThermoML reports composition in many bases (mole/mass/volume fraction, molality,
concentration). For analysis we want **one** basis: mole fraction. This module
converts, keeping the original values untouched (they stay in the document /
resolved series as provenance).

Exactness:

* ``mole_fraction`` → identity (with one-missing completion).
* ``mass_fraction`` → **exact** given molar masses:
  ``x_i = (w_i / M_i) / Σ_j (w_j / M_j)``.
* ``molality`` (mol solute / kg solvent) → **exact** for a single solvent:
  solute moles ``= b_i``, solvent moles ``= 1000 / M_solvent``.
* ``molar_concentration`` / ``mass_concentration`` / ``volume_fraction`` →
  require density / partial molar volumes → **not** converted here (flagged).

Molar masses come from ``Compound.molecularWeight`` (populate it via the
``enrichment`` package / PubChem).
"""

from __future__ import annotations

from typing import Optional

_FRACTION = "fraction"
_COMPLETE_TOL = 1e-9
_ZERO_TOL = 1e-12

# QuantityKind values recognised as composition bases.
MOLE_FRACTION = "mole_fraction"
MASS_FRACTION = "mass_fraction"
VOLUME_FRACTION = "volume_fraction"
MOLALITY = "molality"
MOLAR_CONCENTRATION = "molar_concentration"
MASS_CONCENTRATION = "mass_concentration"

_NEEDS_DENSITY = frozenset({VOLUME_FRACTION, MOLAR_CONCENTRATION, MASS_CONCENTRATION})


def _complete(components: list[str], reported: dict[str, float]) -> dict[str, float]:
    """Fill exactly one missing component as ``1 − Σ``; others absent → 0."""
    out = {c: float(reported.get(c, 0.0)) for c in components}
    missing = [c for c in components if c not in reported]
    if len(missing) == 1:
        out[missing[0]] = max(0.0, 1.0 - sum(reported.values()))
    return out


def _complete_within_basis(
    values: dict[str, float], member_ids: list[str]
) -> Optional[dict[str, float]]:
    """Normalise a fraction set over *member_ids* to sum 1, filling at most one
    missing complement. Returns ``None`` if under-determined (>1 missing)."""
    known = {c: v for c, v in values.items() if c in member_ids}
    missing = [c for c in member_ids if c not in known]
    if not missing:
        total = sum(known.values())
        if total <= 0.0:
            return None
        return {c: known[c] / total for c in member_ids}
    if len(missing) == 1:
        known[missing[0]] = max(0.0, 1.0 - sum(known.values()))
        return {c: known.get(c, 0.0) for c in member_ids}
    return None


def _mole_and_mass_fractions(
    components: list[str],
    entries: dict[str, tuple[float, str]],
    molar_masses: dict[str, Optional[float]],
) -> tuple[Optional[dict[str, float]], str]:
    """Resolve a composition reported in mole and/or mass fractions (total basis).

    Handles the homogeneous mass-fraction case **and** the genuinely *mixed*
    case where some components carry a mole fraction and others a mass fraction
    (ThermoML allows both bases in one block). The system closes exactly when at
    most **one** component is left unreported (``|U| ≤ 1``); with two or more
    unaccounted components it is under-determined and is **not** fabricated.

    Let ``P`` be the mole-fraction components (``x_i`` known), ``Q`` the
    mass-fraction ones (``w_j`` known) and ``U`` the unreported remainder. On a
    normalised ``Σ n = 1`` frame with mean molar mass ``M̄ = Σ x_i M_i``:

    * ``|U| = 0`` — closure gives ``M̄ = (1 − Σ_P x_i) / Σ_Q (w_j/M_j)`` and
      ``x_j = w_j M̄ / M_j`` (pure mass fraction is the ``P = ∅`` special case).
    * ``|U| = 1`` — one extra unknown ``x_u`` and ``M̄`` solve the linear pair of
      the closure and mean-molar-mass equations::

          M̄ = (Σ_P x_i M_i + M_u (1 − Σ_P x_i))
               / (1 − Σ_Q w_j + M_u Σ_Q w_j/M_j)
          x_u = 1 − Σ_P x_i − M̄ Σ_Q w_j/M_j

    Mass-fraction (and, when ``|U| = 1``, all) molar masses are required. Returns
    ``(mole_fractions, status)`` with *status* ``"mass_fraction"`` (pure) or
    ``"mole_mass_fraction"`` (mixed), or ``(None, reason)`` when under-determined,
    missing a molar mass, or the (over-specified) data yields a negative fraction.
    """
    mole = {c: v for c, (v, b) in entries.items() if b == MOLE_FRACTION}
    mass = {c: v for c, (v, b) in entries.items() if b == MASS_FRACTION}
    unknown = [c for c in components if c not in mole and c not in mass]
    status = "mass_fraction" if not mole else "mole_mass_fraction"

    if len(unknown) > 1:
        return None, "under_determined"  # ≥2 gaps: cannot close — never fabricate
    # Mass-fraction terms need molar masses; a |U|=1 gap also needs the mole-side
    # and the missing component's molar mass to solve for M̄.
    need_mm = set(mass)
    if unknown:
        need_mm |= set(mole) | {unknown[0]}
    if any(not molar_masses.get(c) for c in need_mm):
        return None, "missing_molar_mass"

    sum_xP = sum(mole.values())
    sum_xP_M = sum(mole[c] * molar_masses[c] for c in mole)  # type: ignore[operator]
    W = sum(mass.values())
    S_wM = sum(v / molar_masses[c] for c, v in mass.items())  # type: ignore[operator]

    if not unknown:
        if S_wM <= 0.0:
            return None, "degenerate"
        mean_molar_mass = (1.0 - sum_xP) / S_wM
        if mean_molar_mass <= 0.0:
            return None, "degenerate"  # Σ_P x_i > 1 — inconsistent
        moles_x = dict(mole)
        for c, w in mass.items():
            moles_x[c] = w * mean_molar_mass / molar_masses[c]  # type: ignore[operator]
    else:
        u = unknown[0]
        m_u = molar_masses[u]
        denom = 1.0 - W + m_u * S_wM  # type: ignore[operator]
        if denom <= 0.0:
            return None, "degenerate"
        mean_molar_mass = (sum_xP_M + m_u * (1.0 - sum_xP)) / denom  # type: ignore[operator]
        if mean_molar_mass <= 0.0:
            return None, "degenerate"
        x_u = 1.0 - sum_xP - mean_molar_mass * S_wM
        moles_x = dict(mole)
        for c, w in mass.items():
            moles_x[c] = w * mean_molar_mass / molar_masses[c]  # type: ignore[operator]
        moles_x[u] = x_u

    # Over-specified / inconsistent data can drive a fraction negative — drop
    # rather than emit an impossible composition.
    if any(v < -_ZERO_TOL for v in moles_x.values()):
        return None, "inconsistent"
    return {c: max(0.0, moles_x.get(c, 0.0)) for c in components}, status


def _molality_with_solvent_composition(
    components: list[str],
    entries: dict[str, tuple[float, str]],
    molar_masses: dict[str, Optional[float]],
    solvent_ids: Optional[list[str]],
) -> Optional[dict[str, float]]:
    """Mixed basis: molality solutes + solvent-side fractions.

    Molality is mol per **kg of total solvent**; the solvent-side fractions
    apportion that kilogram across the solvent components. On a 1 kg-solvent
    reference frame the solute moles are the molalities directly. Solvents are
    the ``<Solvent>`` members (``solvent_ids``); absent that, the fraction-
    reported compounds. Returns overall mole fractions, or ``None`` if the case
    is not this (clean) pattern.
    """
    solutes = {c: v for c, (v, b) in entries.items() if b == MOLALITY}
    fracs = {c: (v, b) for c, (v, b) in entries.items() if b in (MASS_FRACTION, MOLE_FRACTION)}
    if not solutes or not fracs:
        return None
    frac_bases = {b for _, b in fracs.values()}
    if len(frac_bases) != 1:  # do not mix mass- and mole-basis solvent fractions
        return None
    basis = next(iter(frac_bases))

    solvents = [c for c in (solvent_ids or list(fracs)) if c in components]
    if not solvents or any(c in solutes for c in solvents):
        return None
    # Every fraction entry must describe a solvent. A fraction on a non-solvent
    # is a solute reported by fraction mixed with a molality solute — genuinely
    # ambiguous (no common reference frame), so bail rather than guess.
    if any(c not in solvents for c in fracs):
        return None
    if any(not molar_masses.get(c) for c in solvents):
        return None

    completed = _complete_within_basis({c: v for c, (v, _b) in fracs.items()}, solvents)
    if completed is None:
        return None

    if basis == MASS_FRACTION:
        solvent_moles = {c: completed[c] * 1000.0 / molar_masses[c] for c in solvents}  # type: ignore[operator]
    else:  # solvent mole fractions → moles via the mean solvent molar mass
        mean_molar_mass = sum(completed[c] * molar_masses[c] for c in solvents)  # type: ignore[operator]
        if mean_molar_mass <= 0.0:
            return None
        n_total = 1000.0 / mean_molar_mass
        solvent_moles = {c: completed[c] * n_total for c in solvents}

    moles = dict(solvent_moles)
    for c in solutes:
        moles[c] = solutes[c]  # mol per kg solvent
    total = sum(moles.get(c, 0.0) for c in components)
    if total <= 0.0:
        return None
    return {c: moles.get(c, 0.0) / total for c in components}


def solvent_mole_basis(
    solvent_basis: dict[str, tuple[float, str]],
    solvent_ids: list[str],
    molar_masses: dict[str, Optional[float]],
) -> Optional[dict[str, float]]:
    """Solvent-internal fractions → solvent mole fractions (sum 1 over solvents).

    ``solvent_basis`` maps a solvent compound to ``(value, basis)`` where *basis*
    is ``mole_fraction`` or ``mass_fraction`` on the **solvent-only** basis
    (ThermoML ``Solvent: Mole/Mass fraction``). One missing solvent is completed.
    """
    bases = {b for _, b in solvent_basis.values()}
    if len(bases) != 1:
        return None
    basis = next(iter(bases))
    reported = {c: v for c, (v, _b) in solvent_basis.items()}
    completed = _complete_within_basis(reported, solvent_ids)
    if completed is None:
        return None
    if basis == MOLE_FRACTION:
        return completed
    if basis == MASS_FRACTION:
        if any(not molar_masses.get(c) for c in solvent_ids):
            return None
        moles = {c: completed[c] / molar_masses[c] for c in solvent_ids}  # type: ignore[operator]
        tot = sum(moles.values())
        if tot <= 0.0:
            return None
        return {c: moles[c] / tot for c in solvent_ids}
    return None  # volume fraction needs density


def solvent_solute_to_mole_fractions(
    components: list[str],
    solvent_basis: dict[str, tuple[float, str]],
    solute_total: dict[str, tuple[float, str]],
    molar_masses: dict[str, Optional[float]],
    solvent_ids: list[str],
) -> Optional[dict[str, float]]:
    """Overall mole fractions from a **solvent-basis** composition + **total-basis**
    solute fractions (single liquid phase).

    ``solvent_basis`` = solvent-internal fractions (mole/mass); ``solute_total`` =
    total-basis solute fractions (mole/mass). Deterministic — no guessing — since
    ThermoML tags solvent-basis terms explicitly (``eSolventComposition`` /
    ``Solvent:`` prefix) with their own ``<Solvent>`` membership.
    """
    solvents = [c for c in solvent_ids if c in components]
    solutes = [c for c in solute_total if c in components and c not in solvents]
    if not solvents or not solutes or not solvent_basis:
        return None

    y = solvent_mole_basis(solvent_basis, solvents, molar_masses)
    if y is None:
        return None

    sbases = {b for _, b in solute_total.values()}
    if len(sbases) != 1:
        return None
    sbasis = next(iter(sbases))

    if sbasis == MOLE_FRACTION:
        # Pure mole accounting — molar masses not needed.
        solute_sum = sum(solute_total[c][0] for c in solutes)
        solvent_share = 1.0 - solute_sum
        if solvent_share <= 0.0:
            return None
        out = {c: solute_total[c][0] for c in solutes}
        for c in solvents:
            out[c] = y[c] * solvent_share
        return {c: out.get(c, 0.0) for c in components}

    if sbasis == MASS_FRACTION:
        # Total mass basis of 1 kg; requires all molar masses.
        involved = set(solvents) | set(solutes)
        if any(not molar_masses.get(c) for c in involved):
            return None
        solute_mass = sum(solute_total[c][0] for c in solutes)
        solvent_mass = 1.0 - solute_mass
        if solvent_mass <= 0.0:
            return None
        mean_solvent_molar_mass = sum(y[c] * molar_masses[c] for c in solvents)  # type: ignore[operator]
        if mean_solvent_molar_mass <= 0.0:
            return None
        n_solvent_total = solvent_mass / mean_solvent_molar_mass
        moles = {c: solute_total[c][0] / molar_masses[c] for c in solutes}  # type: ignore[operator]
        for c in solvents:
            moles[c] = y[c] * n_solvent_total
        total = sum(moles.values())
        if total <= 0.0:
            return None
        return {c: moles.get(c, 0.0) / total for c in components}

    return None


def molalities_to_mole_fractions(
    components: list[str],
    molalities: dict[str, float],
    solvent_basis: dict[str, tuple[float, str]],
    molar_masses: dict[str, Optional[float]],
    solvent_ids: list[str],
) -> Optional[dict[str, float]]:
    """Overall mole fractions from molality solutes + a **solvent-basis** composition.

    Molality is mol per **kg of total solvent**; the solvent-basis fractions
    (``Solvent: Mole/Mass fraction``) apportion that kilogram across the solvent
    components. On a 1 kg-solvent frame the solute moles are the molalities.
    """
    solvents = [c for c in solvent_ids if c in components]
    if not solvents or not molalities:
        return None
    y = solvent_mole_basis(solvent_basis, solvents, molar_masses)  # solvent mole fractions
    if y is None or any(not molar_masses.get(c) for c in solvents):
        return None
    mean_molar_mass = sum(y[c] * molar_masses[c] for c in solvents)  # type: ignore[operator]
    if mean_molar_mass <= 0.0:
        return None
    n_solvent_total = 1000.0 / mean_molar_mass
    moles = {c: y[c] * n_solvent_total for c in solvents}
    for c in molalities:
        moles[c] = molalities[c]  # mol per kg solvent
    total = sum(moles.get(c, 0.0) for c in components)
    if total <= 0.0:
        return None
    return {c: moles.get(c, 0.0) / total for c in components}


def solvent_molality_mole_basis(
    solvent_molality: dict[str, float],
    solvent_ids: list[str],
    molar_masses: dict[str, Optional[float]],
) -> Optional[dict[str, float]]:
    """``Solvent: Molality`` (binary solvent) → solvent-internal mole fractions.

    ThermoML ``Solvent: Molality`` of component *i* is mol of *i* per **kg of the
    other** solvent component. On a 1 kg co-solvent frame: ``n_i = molality`` and
    ``n_co = 1000 / M_co``. Implemented for the corpus case: a binary solvent with
    a single ``Solvent: Molality`` entry. Returns mole fractions summing to 1 over
    the two solvents, or ``None`` outside that pattern.
    """
    if len(solvent_ids) != 2 or len(solvent_molality) != 1:
        return None
    indexed, mval = next(iter(solvent_molality.items()))
    co = [c for c in solvent_ids if c != indexed]
    if len(co) != 1:
        return None
    co = co[0]
    if not molar_masses.get(indexed) or not molar_masses.get(co):
        return None
    n_indexed = mval
    n_co = 1000.0 / molar_masses[co]  # type: ignore[operator]
    total = n_indexed + n_co
    if total <= 0.0:
        return None
    return {indexed: n_indexed / total, co: n_co / total}


def solution_molality_to_mole_fractions(
    components: list[str],
    solutes: dict[str, float],
    molar_masses: dict[str, Optional[float]],
) -> Optional[dict[str, float]]:
    """``Ratio of amount of solute to mass of solution`` (mol/kg **solution**) →
    overall mole fractions, for one implied solvent.

    Unlike molality (per kg of *solvent*), this is per kg of the whole
    *solution*, so it closes **exactly with molar masses alone** — no density.
    On a 1 kg-solution frame the solute moles are the reported values; the
    solvent takes the remaining mass::

        m_solutes = Σ b_i · M_i        (g, in 1000 g of solution)
        n_solvent = (1000 − m_solutes) / M_solvent

    Requires a single non-solute component and all involved molar masses; returns
    ``None`` outside that pattern (e.g. multiple solvents, or solute mass ≥ 1 kg).
    """
    if not solutes:
        return None
    solvents = [c for c in components if c not in solutes]
    if len(solvents) != 1:
        return None
    solvent = solvents[0]
    if any(not molar_masses.get(c) for c in (solvent, *solutes)):
        return None
    mass_solutes = sum(solutes[c] * molar_masses[c] for c in solutes)  # type: ignore[operator]
    mass_solvent = 1000.0 - mass_solutes
    if mass_solvent <= 0.0:
        return None  # solute mass exceeds a kg of solution — inconsistent
    moles = dict(solutes)
    moles[solvent] = mass_solvent / molar_masses[solvent]  # type: ignore[operator]
    total = sum(moles.values())
    if total <= 0.0:
        return None
    return {c: moles.get(c, 0.0) / total for c in components}


def solution_mass_with_mole_fractions(
    components: list[str],
    bsoln: dict[str, float],
    mole_fracs: dict[str, float],
    molar_masses: dict[str, Optional[float]],
) -> Optional[dict[str, float]]:
    """``Ratio of amount of solute to mass of solution`` solutes **mixed with**
    total-basis mole fractions → overall mole fractions.

    Closes exactly when at most one component is otherwise unreported (``|U|≤1``),
    solving the closure and mean-molar-mass pair on an ``Σn = 1`` frame where a
    b_soln solute obeys ``β_i = 1000 · n_i / M̄`` (per kg of solution). Molar
    masses are required for the b_soln solutes and, when ``|U|=1``, for the
    mole-fraction components and the unknown. Returns ``None`` outside the pattern.
    """
    if not bsoln:
        return None
    unknown = [c for c in components if c not in bsoln and c not in mole_fracs]
    if len(unknown) > 1:
        return None
    need = set(bsoln)
    if unknown:
        need |= set(mole_fracs) | {unknown[0]}
    if any(not molar_masses.get(c) for c in need):
        return None

    sum_xP = sum(mole_fracs.values())
    sum_beta = sum(bsoln.values())
    if not unknown:
        if sum_beta <= 0.0:
            return None
        mean_molar_mass = 1000.0 * (1.0 - sum_xP) / sum_beta
        if mean_molar_mass <= 0.0:
            return None  # Σ mole fractions ≥ 1 with solute still present
        moles = dict(mole_fracs)
        for c, beta in bsoln.items():
            moles[c] = beta * mean_molar_mass / 1000.0
    else:
        u = unknown[0]
        m_u = molar_masses[u]
        sum_xP_M = sum(mole_fracs[c] * molar_masses[c] for c in mole_fracs)  # type: ignore[operator]
        denom = 1.0 + sum(bsoln[c] * (m_u - molar_masses[c]) for c in bsoln) / 1000.0  # type: ignore[operator]
        if denom <= 0.0:
            return None
        mean_molar_mass = (sum_xP_M + m_u * (1.0 - sum_xP)) / denom  # type: ignore[operator]
        if mean_molar_mass <= 0.0:
            return None
        moles = dict(mole_fracs)
        for c, beta in bsoln.items():
            moles[c] = beta * mean_molar_mass / 1000.0
        moles[u] = 1.0 - sum_xP - mean_molar_mass * sum_beta / 1000.0

    if any(v < -_ZERO_TOL for v in moles.values()):
        return None
    total = sum(moles.values())
    if total <= 0.0:
        return None
    return {c: max(0.0, moles.get(c, 0.0)) / total for c in components}


def solvent_amount_per_mass_mole_basis(
    amtmass: dict[str, float],
    solvent_ids: list[str],
    molar_masses: dict[str, Optional[float]],
) -> Optional[dict[str, float]]:
    """``Solvent: Ratio of amount of component to mass of solvent`` (mol/kg
    **solvent**) → solvent-internal mole fractions.

    On a 1 kg total-solvent frame the reported components take ``n_i = γ_i`` and
    the single remaining solvent component fills the rest of the kilogram::

        n_co = (1000 − Σ γ_i · M_i) / M_co

    Implemented for the corpus pattern — a binary solvent with one reported term
    and one implied co-solvent. Returns mole fractions over the solvents, or
    ``None`` outside that pattern (needs exactly one co-solvent without a term).
    """
    solvents = list(solvent_ids)
    if len(solvents) < 2:
        return None
    with_term = [c for c in solvents if c in amtmass]
    without = [c for c in solvents if c not in amtmass]
    if not with_term or len(without) != 1:
        return None
    if any(not molar_masses.get(c) for c in solvents):
        return None
    mass_with = sum(amtmass[c] * molar_masses[c] for c in with_term)  # type: ignore[operator]
    mass_co = 1000.0 - mass_with
    if mass_co <= 0.0:
        return None
    co = without[0]
    moles = {c: amtmass[c] for c in with_term}
    moles[co] = mass_co / molar_masses[co]  # type: ignore[operator]
    total = sum(moles.values())
    if total <= 0.0:
        return None
    return {c: moles[c] / total for c in solvents}


def to_mole_fractions(
    components: list[str],
    entries: dict[str, tuple[float, str]],
    molar_masses: dict[str, Optional[float]],
    *,
    solvent_ids: Optional[list[str]] = None,
) -> tuple[Optional[dict[str, float]], str]:
    """Convert a composition to mole fractions.

    Args:
        components: all compounds of the system (defines the output vector).
        entries: ``{compoundID: (value, basis)}`` where *basis* is a QuantityKind
            value (``"mass_fraction"``, ``"molality"`` …).
        molar_masses: ``{compoundID: g/mol}`` (may contain ``None``).
        solvent_ids: the ``<Solvent>`` members, used to apportion the 1 kg of
            solvent in a mixed molality + solvent-fraction composition.

    Returns:
        ``(mole_fractions | None, status)``. ``status`` is the source basis on
        success, or a reason (``"missing_molar_mass"``, ``"molality_multi_solvent"``,
        ``"needs_density"``, ``"mixed_basis"``) on failure.
    """
    if not entries:
        return None, "no_composition"
    bases = {b for _, b in entries.values()}

    if bases <= {MOLE_FRACTION}:
        return _complete(components, {c: v for c, (v, _) in entries.items()}), MOLE_FRACTION

    # Mass fractions — alone, or genuinely mixed with mole fractions (both total
    # basis). Closes only when ≤1 component is unreported; ≥2 gaps stay
    # under-determined (never fabricated). See _mole_and_mass_fractions.
    if MASS_FRACTION in bases and bases <= {MOLE_FRACTION, MASS_FRACTION}:
        return _mole_and_mass_fractions(components, entries, molar_masses)

    if bases <= {MOLALITY}:
        solutes = {c: v for c, (v, b) in entries.items() if b == MOLALITY}
        solvents = [c for c in components if c not in solutes]
        if len(solvents) != 1:
            return None, "molality_multi_solvent"
        solvent = solvents[0]
        if not molar_masses.get(solvent):
            return None, "missing_molar_mass"
        moles = dict(solutes)
        moles[solvent] = 1000.0 / molar_masses[solvent]  # type: ignore[operator]
        total = sum(moles.values())
        return {c: moles.get(c, 0.0) / total for c in components}, MOLALITY

    # Concentrations: when *every* component is reported, the (unknown) solution
    # volume cancels in the ratio — no density needed. A partial report (solute
    # only, solvent implied) genuinely needs density.
    if bases <= {MOLAR_CONCENTRATION}:
        if len(entries) < len(components):
            return None, "needs_density"  # partial concentration → density required
        c = {cid: v for cid, (v, _) in entries.items()}
        total = sum(c.values())
        if total <= 0:
            return None, "degenerate"
        return {cid: c.get(cid, 0.0) / total for cid in components}, MOLAR_CONCENTRATION

    if bases <= {MASS_CONCENTRATION}:
        if len(entries) < len(components):
            return None, "needs_density"
        if any(not molar_masses.get(c) for c in entries):
            return None, "missing_molar_mass"
        moles = {cid: v / molar_masses[cid] for cid, (v, _) in entries.items()}  # type: ignore[operator]
        total = sum(moles.values())
        if total <= 0:
            return None, "degenerate"
        return {cid: moles.get(cid, 0.0) / total for cid in components}, MASS_CONCENTRATION

    # Mixed basis: molality solutes + solvent-side fractions. The solvent
    # fractions apportion the 1 kg of solvent that molality is defined against.
    # (Density-based bases are excluded here and fall through to needs_density.)
    if MOLALITY in bases and bases <= {MOLALITY, MASS_FRACTION, MOLE_FRACTION}:
        fracs = _molality_with_solvent_composition(
            components, entries, molar_masses, solvent_ids
        )
        if fracs is not None:
            return fracs, "molality_solvent_composition"

    if bases & _NEEDS_DENSITY:
        return None, "needs_density"  # volume fraction / partial concentration

    return None, "mixed_basis"


# ---------------------------------------------------------------------------
# Ratio-based composition (DES / LTTM deposits)
# ---------------------------------------------------------------------------
#
# ThermoML frequently pins a mixture's composition not as n mole fractions but as
# an *amount ratio* between components — either the internal ratio of a binary
# solvent (``Solvent: Amount ratio of component to other component of binary
# solvent``, e.g. reline's urea:choline-chloride = 2) or a solute-to-solvent
# ratio. These are mole ratios, so they convert to mole fractions **exactly**
# without molar masses. The functions below mirror the canonical FAIRFluids
# converter (``fairfluids/io/canonical/composition.py``).


def mole_fractions_from_binary_solvent_amount_ratio(
    ratio: float,
    ratio_component_id: str,
    other_component_id: str,
    known_mole_fractions: dict[str, float],
    *,
    diluent_mole_fraction: Optional[float] = None,
) -> dict[str, float]:
    """Derive the two binary-solvent mole fractions from ``n_A / n_B``.

    ``ratio = n_A / n_B`` for the RegNum component *A* (``ratio_component_id``);
    *B* is ``other_component_id``. When a diluent (a third component outside the
    binary solvent, e.g. water) has a known mole fraction, the solvent pair
    shares the remainder::

        x_B = (1 - x_diluent) / (ratio + 1)
        x_A = ratio * x_B

    With one binary member's mole fraction already known instead, the partner
    follows ``x_A / x_B = ratio``. With neither known (a pure binary solvent),
    ``x_A = ratio / (ratio + 1)``.

    Only members not already present in ``known_mole_fractions`` are returned.
    """
    if ratio < 0.0:
        raise ValueError(f"Negative binary solvent amount ratio: {ratio}")
    if not ratio_component_id or not other_component_id:
        return {}

    pair = {ratio_component_id, other_component_id}
    derived: dict[str, float] = {}

    if diluent_mole_fraction is not None:
        remainder = 1.0 - diluent_mole_fraction
        if remainder < -_ZERO_TOL:
            return {}
        x_other = max(remainder, 0.0) / (ratio + 1.0)
        x_ratio = ratio * x_other
        derived[ratio_component_id] = x_ratio
        derived[other_component_id] = x_other
    elif other_component_id in known_mole_fractions:
        x_other = known_mole_fractions[other_component_id]
        derived[ratio_component_id] = ratio * x_other
        derived[other_component_id] = x_other
    elif ratio_component_id in known_mole_fractions:
        x_ratio = known_mole_fractions[ratio_component_id]
        derived[ratio_component_id] = x_ratio
        derived[other_component_id] = (
            x_ratio / ratio if ratio > _ZERO_TOL else 0.0
        )
    else:
        derived[ratio_component_id] = ratio / (ratio + 1.0)
        derived[other_component_id] = 1.0 / (ratio + 1.0)

    return {
        compound_id: derived[compound_id]
        for compound_id in pair
        if compound_id not in known_mole_fractions
    }


def mole_fractions_from_solute_solvent_amount_ratios(
    solute_ratios: dict[str, float],
    solvent_id: str,
    components: list[str],
) -> dict[str, float]:
    """Convert amount ratios ``n_solute / n_solvent`` to mole fractions.

    Supports several solutes sharing one solvent::

        x_solute_i = R_i / (1 + Σ R_j)
        x_solvent  = 1 / (1 + Σ R_j)
    """
    if not solute_ratios or not solvent_id:
        return {}

    ratio_sum = sum(solute_ratios.values())
    if ratio_sum < 0.0:
        return {}
    denom = ratio_sum + 1.0
    if denom <= _ZERO_TOL:
        return {}

    fracs = {solvent_id: 1.0 / denom}
    for solute_id, ratio in solute_ratios.items():
        if ratio < 0.0:
            raise ValueError(f"Negative amount ratio for {solute_id!r}")
        fracs[solute_id] = ratio / denom

    return {compound_id: fracs.get(compound_id, 0.0) for compound_id in components}


def mole_fractions_from_solute_solvent_mass_ratios(
    solute_ratios: dict[str, float],
    solvent_id: str,
    molar_masses: dict[str, Optional[float]],
    components: list[str],
) -> Optional[dict[str, float]]:
    """Convert mass ratios ``m_solute / m_solvent`` to mole fractions.

    On a reference frame of one mass unit of solvent, moles follow from the molar
    masses (``n_solvent = 1/M_solvent``, ``n_solute_i = R_i / M_solute_i``).
    Returns ``None`` if any needed molar mass is missing. Single solvent only.
    """
    if not solute_ratios or not solvent_id:
        return None
    needed = {solvent_id, *solute_ratios}
    if any(not molar_masses.get(c) for c in needed):
        return None

    moles = {solvent_id: 1.0 / molar_masses[solvent_id]}  # type: ignore[operator]
    for solute_id, ratio in solute_ratios.items():
        if ratio < 0.0:
            raise ValueError(f"Negative mass ratio for {solute_id!r}")
        moles[solute_id] = ratio / molar_masses[solute_id]  # type: ignore[operator]

    total = sum(moles.values())
    if total <= _ZERO_TOL:
        return None
    return {c: moles.get(c, 0.0) / total for c in components}


def complete_mole_fractions(
    components: list[str], reported: dict[str, float]
) -> dict[str, float]:
    """Public wrapper around one-missing completion (fills a lone gap as ``1 − Σ``)."""
    return _complete(components, reported)


__all__ = [
    "to_mole_fractions",
    "mole_fractions_from_binary_solvent_amount_ratio",
    "mole_fractions_from_solute_solvent_amount_ratios",
    "mole_fractions_from_solute_solvent_mass_ratios",
    "complete_mole_fractions",
    "MOLE_FRACTION",
    "MASS_FRACTION",
    "MOLALITY",
]
