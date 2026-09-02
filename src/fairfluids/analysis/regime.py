"""Declarative selectors over the resolved state space — regime & composition.

Where :mod:`analysis.fluids` filters DataFrame *rows* by string columns, these
selectors filter :class:`~analysis.resolve.SeriesView` *samples* by their
**semantic structure**: which quantities are held fixed vs. varying (the regime),
which properties are measured, and which compounds are present — all resolved from
the data model, never from hard-coded column names.

Combine with ``&`` / ``|`` / ``~`` and hand the result to
:meth:`ResolvedDataset.filter`::

    from fairfluids.analysis import resolve
    from fairfluids.analysis import regime as R

    rd = resolve(doc)
    isobaric_eta = rd.filter(
        R.isobaric() & R.varies("temperature") & R.has_output("viscosity")
    )
    rich_in_water = rd.filter(R.mole_fraction("water").above(0.3))

Compound names (``"water"``) are resolved to ``compoundID`` via the document's
compound registry (by common name, InChIKey or ID) — so ``mole_fraction_water``
and friends disappear.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from .resolve import ResolvedDataset, SeriesView


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------


class Selector:
    """A predicate over a :class:`SeriesView`, composable with ``& | ~``."""

    def test(self, sv: SeriesView) -> bool:
        raise NotImplementedError

    def bind(self, dataset: ResolvedDataset) -> "Selector":
        """Return a copy with compound names resolved against ``dataset`` (default: self)."""
        return self

    def __call__(self, sv: SeriesView) -> bool:
        return self.test(sv)

    def __and__(self, other: "Selector") -> "Selector":
        return _And(self, _coerce(other))

    def __or__(self, other: "Selector") -> "Selector":
        return _Or(self, _coerce(other))

    def __invert__(self) -> "Selector":
        return _Not(self)


def _coerce(obj: Any) -> Selector:
    if isinstance(obj, Selector):
        return obj
    if callable(obj):
        return Predicate(obj)
    raise TypeError(f"Cannot combine Selector with {type(obj).__name__}.")


class _And(Selector):
    def __init__(self, a: Selector, b: Selector):
        self.a, self.b = a, b

    def test(self, sv):
        return self.a.test(sv) and self.b.test(sv)

    def bind(self, dataset):
        return _And(self.a.bind(dataset), self.b.bind(dataset))

    def __repr__(self):
        return f"({self.a!r} & {self.b!r})"


class _Or(Selector):
    def __init__(self, a: Selector, b: Selector):
        self.a, self.b = a, b

    def test(self, sv):
        return self.a.test(sv) or self.b.test(sv)

    def bind(self, dataset):
        return _Or(self.a.bind(dataset), self.b.bind(dataset))

    def __repr__(self):
        return f"({self.a!r} | {self.b!r})"


class _Not(Selector):
    def __init__(self, inner: Selector):
        self.inner = inner

    def test(self, sv):
        return not self.inner.test(sv)

    def bind(self, dataset):
        return _Not(self.inner.bind(dataset))

    def __repr__(self):
        return f"~{self.inner!r}"


class Predicate(Selector):
    """Escape hatch: wrap an arbitrary ``SeriesView -> bool`` callable."""

    def __init__(self, func: Callable[[SeriesView], bool]):
        self.func = func

    def test(self, sv):
        return bool(self.func(sv))


# ---------------------------------------------------------------------------
# Regime selectors (fixed / varying quantities)
# ---------------------------------------------------------------------------


class _Regime(Selector):
    def __init__(self, attr: str, label: str):
        self._attr, self._label = attr, label

    def test(self, sv):
        return bool(getattr(sv, self._attr))

    def __repr__(self):
        return f"{self._label}()"


def isobaric() -> Selector:
    """Series where pressure is held fixed."""
    return _Regime("is_isobaric", "isobaric")


def isothermal() -> Selector:
    """Series where temperature is held fixed."""
    return _Regime("is_isothermal", "isothermal")


class _QuantityIn(Selector):
    def __init__(self, quantity: str, source: str, label: str):
        self.quantity, self._source, self._label = quantity, source, label

    def test(self, sv):
        return self.quantity in getattr(sv, self._source)

    def __repr__(self):
        return f"{self._label}({self.quantity!r})"


def varies(quantity: str) -> Selector:
    """Series where ``quantity`` varies across datapoints (an input axis)."""
    return _QuantityIn(quantity, "varies", "varies")


def held_fixed(quantity: str) -> Selector:
    """Series where ``quantity`` is held fixed (a condition)."""
    return _QuantityIn(quantity, "held_fixed", "held_fixed")


def has_output(quantity: str) -> Selector:
    """Series that measure ``quantity`` as an output (e.g. ``"viscosity"``)."""
    return _QuantityIn(quantity, "output_quantities", "has_output")


def regime_is(*held_fixed_quantities: str) -> Selector:
    """Series whose held-fixed set is exactly ``held_fixed_quantities``."""
    target = frozenset(held_fixed_quantities)
    return Predicate(lambda sv: sv.regime == target)


# ---------------------------------------------------------------------------
# Fixed-value selectors (e.g. isobaric at ~101 kPa, fixed composition)
# ---------------------------------------------------------------------------


class _FixedValue(Selector):
    def __init__(
        self,
        quantity: str,
        *,
        low: Optional[float] = None,
        high: Optional[float] = None,
        of: Optional[str] = None,
        compound_id: Optional[str] = None,
    ):
        self.quantity = quantity
        self.low, self.high = low, high
        self.of = of
        self.compound_id = compound_id

    def bind(self, dataset):
        cid = self.compound_id
        if self.of is not None and cid is None:
            cid = dataset.resolve_compound(self.of)
        return _FixedValue(
            self.quantity, low=self.low, high=self.high, of=self.of, compound_id=cid
        )

    def test(self, sv):
        val = sv.fixed_value(self.quantity, compound=self.compound_id)
        if val is None:
            return False
        if self.low is not None and val < self.low:
            return False
        if self.high is not None and val > self.high:
            return False
        return True

    def __repr__(self):
        of = f", of={self.of!r}" if self.of else ""
        return f"fixed({self.quantity!r}, low={self.low}, high={self.high}{of})"


def fixed(
    quantity: str,
    *,
    low: Optional[float] = None,
    high: Optional[float] = None,
    of: Optional[str] = None,
) -> Selector:
    """Series whose held-fixed value of ``quantity`` lies in ``[low, high]``.

    For component-specific quantities pass ``of=<compound name>`` (resolved to a
    compoundID). Only matches series where ``quantity`` is actually held fixed.
    """
    return _FixedValue(quantity, low=low, high=high, of=of)


class MoleFractionOf:
    """Builder for held-fixed mole-fraction filters: ``mole_fraction("water").above(0.3)``."""

    def __init__(self, name: str, quantity: str = "mole_fraction"):
        self.name = name
        self.quantity = quantity

    def above(self, value: float) -> Selector:
        return fixed(self.quantity, low=value, of=self.name)

    def below(self, value: float) -> Selector:
        return fixed(self.quantity, high=value, of=self.name)

    def between(self, low: float, high: float) -> Selector:
        return fixed(self.quantity, low=low, high=high, of=self.name)

    def equals(self, value: float, tol: float = 1e-6) -> Selector:
        return fixed(self.quantity, low=value - tol, high=value + tol, of=self.name)


def mole_fraction(name: str) -> MoleFractionOf:
    """Filter by a compound's held-fixed mole fraction, by identity (not column name)."""
    return MoleFractionOf(name)


# ---------------------------------------------------------------------------
# Composition / system membership
# ---------------------------------------------------------------------------


class _Component(Selector):
    def __init__(self, name: str, compound_id: Optional[str] = None):
        self.name = name
        self.compound_id = compound_id

    def bind(self, dataset):
        return _Component(self.name, dataset.resolve_compound(self.name))

    def test(self, sv):
        cid = self.compound_id
        if cid is not None:
            return cid in sv.compounds
        needle = self.name.strip().lower()  # unbound fallback: substring on compoundIDs
        return any(needle in c.lower() for c in sv.compounds)

    def __repr__(self):
        return f"component({self.name!r})"


def component(name: str) -> Selector:
    """Series whose system contains the named compound (identity-resolved)."""
    return _Component(name)


class _SystemIs(Selector):
    def __init__(self, names: tuple[str, ...], *, exact: bool, ids: Optional[frozenset[str]] = None):
        self.names = names
        self.exact = exact
        self.ids = ids

    def bind(self, dataset):
        ids = frozenset(
            cid for n in self.names if (cid := dataset.resolve_compound(n)) is not None
        )
        return _SystemIs(self.names, exact=self.exact, ids=ids)

    def test(self, sv):
        present = set(sv.compounds)
        if self.ids is not None:
            wanted = set(self.ids)
        else:
            # unbound fallback: match each name as a substring of a compoundID
            wanted = {
                c for c in present
                if any(n.strip().lower() in c.lower() for n in self.names)
            }
        if self.exact:
            return present == wanted and len(wanted) == len(self.names)
        return wanted <= present

    def __repr__(self):
        kind = "exact" if self.exact else "contains"
        return f"system({list(self.names)}, {kind})"


def system(*names: str, exact: bool = True) -> Selector:
    """Series whose system is exactly (or, with ``exact=False``, contains) ``names``."""
    if not names:
        raise ValueError("system() needs at least one component name.")
    return _SystemIs(names, exact=exact)


__all__ = [
    "Selector",
    "Predicate",
    "isobaric",
    "isothermal",
    "varies",
    "held_fixed",
    "has_output",
    "regime_is",
    "fixed",
    "mole_fraction",
    "MoleFractionOf",
    "component",
    "system",
]
