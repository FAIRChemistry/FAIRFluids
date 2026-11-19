"""StateSpace-aware resolver: read the data model's structure instead of guessing.

The v3.2 schema already declares, per ``(DataSet, Series)``, exactly which
quantities are **held fixed** (``Series.condition``) and which **vary**
(``DataPoint.inputValue``), together with each dimension's ``QuantityKind``,
unit and ``appliesTo`` compound. That is precisely the "isobaric vs. isothermal
vs. composition-scan" regime — and the ML feature/label schema — so nothing here
is hard-coded on ``"temperature"`` or ``"mole_fraction_water"``.

This module turns a document into a list of :class:`SeriesView` objects, each
carrying:

* its **regime** — the set of quantities held fixed vs. varying;
* semantically-named point data (``temperature``, ``pressure``,
  ``mole_fraction[water]``, ``viscosity`` …), derived from the dimensions;
* provenance (document / dataset / series / system / method IDs).

The result (:class:`ResolvedDataset`) can be filtered with the selectors in
:mod:`analysis.regime`, partitioned by regime, flattened to a tidy DataFrame, or
emitted as ``(X, y)`` for ML. Censored ``limitType`` values are omitted (they
are not exact observations); each point carries ``phase`` and ``is_derived``.

This is an *additive* layer: the flat :func:`analysis.extract_property_dataframe`
and the fitting stack are untouched.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Union

import pandas as pd

from fairfluids.core.lib import CompositionType, QuantityKind
from fairfluids.core.reading import as_str, phase_split_state_spaces, point_values

DocLike = Union[Any, dict, str, Path]

# Quantities used by the regime helpers (matched by QuantityKind value).
_TEMPERATURE = "temperature"
_PRESSURE = "pressure"
_FRACTION_QUANTITIES = frozenset(t.value for t in CompositionType)
# Composition measures normalize_composition can convert to mole fractions.
_COMPOSITION_MEASURES = _FRACTION_QUANTITIES | {
    QuantityKind.MOLALITY.value,
    QuantityKind.MOLAR_CONCENTRATION.value,
    QuantityKind.MASS_CONCENTRATION.value,
}


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _as_dict(doc: DocLike) -> dict:
    if hasattr(doc, "model_dump"):
        return doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    if isinstance(doc, (str, Path)):
        return json.loads(Path(doc).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        return doc
    raise TypeError(f"Unsupported document type: {type(doc)!r}")


def _iter_documents(doc: DocLike) -> list[dict]:
    if isinstance(doc, (str, Path)) or hasattr(doc, "model_dump") or (
        isinstance(doc, dict) and "dataset" in doc
    ):
        return [_as_dict(doc)]
    if isinstance(doc, dict):  # a mapping label -> document
        return [_as_dict(v) for v in doc.values()]
    if isinstance(doc, Iterable):
        return [_as_dict(d) for d in doc]
    return [_as_dict(doc)]


# ---------------------------------------------------------------------------
# Axis / SeriesView
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ErrorComponent:
    """One declared uncertainty component of an axis (v3.3, D7).

    ``(name, scope)`` is the correlation key: the same pair on two axes of one
    dataset is the *same* error source, fully correlated across both. ``scope``
    is POINT (independent per DataPoint, averages down), SERIES or DATASET
    (systematic, does not average down) — the split a GLS covariance block or a
    hierarchical offset needs, and the one a single combined u cannot express.
    """

    name: Optional[str]
    value: Optional[float]
    relative_value: Optional[float]
    scope: Optional[str]
    type: Optional[str] = None
    evaluation_type: Optional[str] = None

    def absolute(self, measured: Optional[float]) -> Optional[float]:
        """Magnitude in the axis unit; a relative component needs *measured*."""
        if self.value is not None:
            return abs(self.value)
        if self.relative_value is not None and measured is not None:
            return abs(self.relative_value * measured)
        return None


@dataclass(frozen=True)
class Axis:
    """One state-space dimension, named semantically (not by array position)."""

    dimension_id: str
    quantity: str
    unit: Optional[str]
    compound: Optional[str]  # appliesTo compoundID, for component-specific quantities
    role: str  # "input" | "output"
    molar_basis: Optional[str] = None  # "chcl + 2 glycerol" (v3.3, D9)
    error_budget: tuple[ErrorComponent, ...] = ()  # declared components (v3.3, D7)
    derivation_id: Optional[str] = None  # the whole column is derived (v3.3, D8)
    # Set only where the state space splits one quantity by phase (the x and y
    # of a VLE set); it then becomes part of the key, or the liquid and vapour
    # mole fraction would be one column.
    phase: Optional[str] = None

    @property
    def key(self) -> str:
        """Stable column key: ``quantity``, ``quantity[compound]``, plus
        ``@phase`` where the state space is split by phase."""
        base = f"{self.quantity}[{self.compound}]" if self.compound else self.quantity
        return f"{base}@{self.phase}" if self.phase else base


def _molar_basis_label(dim: dict) -> Optional[str]:
    basis = dim.get("molarBasis")
    if not basis:
        return None
    parts: list[str] = []
    for con in basis.get("constituent", []) or []:
        cid = con.get("compoundID")
        if cid is None:
            continue
        coeff = con.get("stoichiometricCoefficient")
        parts.append(str(cid) if coeff in (None, 1) else f"{coeff:g} {cid}")
    return " + ".join(parts) or basis.get("description")


def _error_budget(dim: dict) -> tuple[ErrorComponent, ...]:
    out: list[ErrorComponent] = []
    for con in dim.get("uncertaintyComponent", []) or []:
        out.append(
            ErrorComponent(
                name=con.get("name"),
                value=con.get("value"),
                relative_value=con.get("relativeValue"),
                scope=_enum_value(con.get("correlationScope")),
                type=_enum_value(con.get("type")),
                evaluation_type=_enum_value(con.get("evaluationType")),
            )
        )
    return tuple(out)


def _enum_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") and not isinstance(value, str) else value


def _dim_to_axis(dim: dict, role: str, *, split_by_phase: bool = False) -> Optional[Axis]:
    q = dim.get("quantity")
    if not q:
        return None
    unit = (dim.get("unit") or {}).get("ucumCode")
    return Axis(
        dimension_id=dim.get("dimensionID"),
        quantity=q,
        unit=None if unit in ("", "1") else unit,
        compound=dim.get("appliesTo"),
        role=role,
        molar_basis=_molar_basis_label(dim),
        error_budget=_error_budget(dim),
        derivation_id=dim.get("derivationID"),
        phase=as_str(dim.get("phase")) if split_by_phase else None,
    )


@dataclass
class SeriesView:
    """One physical sample (a ``Series``) with its regime and point data."""

    document_id: Optional[str]
    source_doi: Optional[str]
    dataset_id: Optional[str]
    series_id: Optional[str]
    system_id: Optional[str]
    method_id: Optional[str]
    compounds: tuple[str, ...]          # system component compoundIDs
    axes: dict[str, Axis]               # key -> Axis (inputs + outputs)
    fixed: dict[str, float]             # key -> value (held-fixed conditions)
    varying: frozenset[str]             # keys that vary across datapoints
    outputs: frozenset[str]             # output keys present
    points: pd.DataFrame                # one row per DataPoint; columns = keys (+ "<key> ±", phase, is_derived)
    derived: frozenset[str] = frozenset()  # keys added by normalisation (provenance-safe)
    composition_provenance: dict = field(default_factory=dict)  # key -> {basis, value}
    water_basis: Optional[str] = None   # NOMINAL | WATER_INCLUDED (v3.3, D10)
    constraints: dict = field(default_factory=dict)  # quantity -> StateConstraint (D11)

    # -- regime, by quantity (compound-agnostic) --------------------------

    def _quantities(self, keys: Iterable[str]) -> set[str]:
        return {self.axes[k].quantity for k in keys if k in self.axes}

    @property
    def held_fixed(self) -> set[str]:
        """QuantityKinds held fixed for this series (the regime signature)."""
        return self._quantities(self.fixed)

    @property
    def varies(self) -> set[str]:
        """QuantityKinds that vary across this series' datapoints."""
        return self._quantities(self.varying)

    @property
    def output_quantities(self) -> set[str]:
        return self._quantities(self.outputs)

    @property
    def is_isobaric(self) -> bool:
        return _PRESSURE in self.held_fixed

    @property
    def is_isothermal(self) -> bool:
        return _TEMPERATURE in self.held_fixed

    @property
    def composition_varies(self) -> bool:
        return bool(self.varies & _FRACTION_QUANTITIES)

    @property
    def regime(self) -> frozenset[str]:
        """The set of held-fixed QuantityKinds — the canonical regime key.

        A state constraint joins it as ``"<quantity>=<constraint>"``: a series
        along the saturation line is its own regime, and it is *not* isobaric,
        because no pressure is held fixed.
        """
        return frozenset(self.held_fixed) | {
            f"{quantity}={constraint}" for quantity, constraint in self.constraints.items()
        }

    def fixed_value(self, quantity: str, *, compound: Optional[str] = None) -> Optional[float]:
        """The held-fixed value of ``quantity`` (optionally for ``compound``)."""
        for key, val in self.fixed.items():
            ax = self.axes.get(key)
            if ax and ax.quantity == quantity and (compound is None or ax.compound == compound):
                return val
        return None

    @property
    def n_points(self) -> int:
        return len(self.points)

    def __repr__(self) -> str:
        fx = ",".join(sorted(self.held_fixed)) or "-"
        vr = ",".join(sorted(self.varies)) or "-"
        return (
            f"SeriesView({self.series_id!r}, fixed={{{fx}}}, varies={{{vr}}}, "
            f"n={self.n_points})"
        )


# ---------------------------------------------------------------------------
# ResolvedDataset
# ---------------------------------------------------------------------------


@dataclass
class ResolvedDataset:
    """A collection of :class:`SeriesView` plus a compound-identity index."""

    series: list[SeriesView] = field(default_factory=list)
    # compoundID -> {"commonName", "inchikey"} for identity-based selection
    compounds: dict[str, dict] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.series)

    def __iter__(self):
        return iter(self.series)

    # -- compound identity -------------------------------------------------

    def resolve_compound(self, name: str) -> Optional[str]:
        """Map a human name / InChIKey / compoundID to a compoundID."""
        needle = name.strip().lower()
        for cid, info in self.compounds.items():
            if cid.lower() == needle:
                return cid
            if (info.get("commonName") or "").strip().lower() == needle:
                return cid
            if (info.get("inchikey") or "").strip().lower() == needle:
                return cid
        # last resort: substring match on the compoundID (e.g. "water" in "water_2")
        for cid in self.compounds:
            if needle in cid.lower():
                return cid
        return None

    # -- filtering / partitioning -----------------------------------------

    def filter(self, selector: "Callable[[SeriesView], bool]") -> "ResolvedDataset":
        """Return a new dataset keeping series for which ``selector(series)`` is True.

        ``selector`` is any callable (typically a :mod:`analysis.regime` selector,
        which is also given this dataset for compound-name resolution)."""
        bind = getattr(selector, "bind", None)
        if callable(bind):
            selector = bind(self)
        kept = [s for s in self.series if selector(s)]
        return ResolvedDataset(series=kept, compounds=self.compounds)

    def partition_by_regime(self) -> dict[frozenset[str], "ResolvedDataset"]:
        """Group series by their held-fixed quantity set (isobaric/isothermal/…)."""
        out: dict[frozenset[str], list[SeriesView]] = {}
        for s in self.series:
            out.setdefault(s.regime, []).append(s)
        return {
            sig: ResolvedDataset(series=lst, compounds=self.compounds)
            for sig, lst in out.items()
        }

    def regimes(self) -> dict[frozenset[str], int]:
        """A ``{held-fixed-set: series count}`` overview."""
        counts: dict[frozenset[str], int] = {}
        for s in self.series:
            counts[s.regime] = counts.get(s.regime, 0) + 1
        return counts

    def normalize_composition(self) -> "ResolvedDataset":
        """Derive ``mole_fraction[<compound>]`` for every series (in place, idempotent).

        Uses ``Compound.molecularWeight`` from the compound registry. Original
        basis columns are kept; already-present mole fractions are untouched, so
        re-calling this — or calling it on a document whose mole fractions were
        already filled at ingest — is a no-op.
        """
        molar_masses = {cid: info.get("molecularWeight") for cid, info in self.compounds.items()}
        for sv in self.series:
            _normalize_series_composition(sv, molar_masses)
        return self

    # -- flat views --------------------------------------------------------

    def to_dataframe(self) -> pd.DataFrame:
        """Concatenate all series' points into one tidy frame with provenance + regime."""
        frames: list[pd.DataFrame] = []
        for s in self.series:
            if s.points.empty:
                continue
            df = s.points.copy()
            df["source_doi"] = s.source_doi
            df["dataset_id"] = s.dataset_id
            df["series_id"] = s.series_id
            df["system_id"] = s.system_id
            df["regime"] = "+".join(sorted(s.regime)) or "none"
            df["water_basis"] = s.water_basis
            frames.append(df)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def to_ml(
        self,
        inputs: list[str],
        output: str,
        *,
        dropna: bool = True,
    ) -> dict[str, Any]:
        """Emit an ``(X, y)`` matrix for the given input/output *keys*.

        ``inputs`` / ``output`` are column keys (``"temperature"``, ``"pressure"``,
        ``"mole_fraction[water]"``, ``"viscosity"`` …). Returns a dict with ``X``
        (n×k array), ``y`` (n,), ``feature_names`` and ``feature_units``.
        """

        df = self.to_dataframe()
        cols = [*inputs, output]
        missing = [c for c in cols if c not in df.columns]
        if missing:
            raise KeyError(
                f"to_ml: unknown column key(s) {missing}. Available: "
                f"{[c for c in df.columns if not c.endswith('±')]}"
            )
        sub = df[cols]
        if dropna:
            sub = sub.dropna()
        units = {}
        for s in self.series:
            for key, ax in s.axes.items():
                units.setdefault(key, ax.unit)
        return {
            "X": sub[inputs].to_numpy(dtype=float),
            "y": sub[output].to_numpy(dtype=float),
            "feature_names": list(inputs),
            "feature_units": [units.get(k) for k in inputs],
            "output": output,
        }


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------


def _system_index(doc: dict) -> dict[str, list[str]]:
    return {
        s.get("systemID"): [
            c.get("compoundID") for c in s.get("component", []) if c.get("compoundID")
        ]
        for s in doc.get("system", [])
    }


def _statespace_index(doc: dict) -> dict[str, tuple[dict[str, Axis], frozenset[str]]]:
    """Map stateSpaceID -> ({dimensionID -> Axis}, set of output keys)."""
    split = phase_split_state_spaces(doc)
    out: dict[str, tuple[dict[str, Axis], frozenset[str]]] = {}
    for ss in doc.get("stateSpace", []):
        by_phase = ss.get("stateSpaceID") in split
        axes: dict[str, Axis] = {}
        output_keys: set[str] = set()
        for dim in ss.get("inputDimension", []):
            ax = _dim_to_axis(dim, "input", split_by_phase=by_phase)
            if ax:
                axes[ax.dimension_id] = ax
        for dim in ss.get("outputDimension", []):
            ax = _dim_to_axis(dim, "output", split_by_phase=by_phase)
            if ax:
                axes[ax.dimension_id] = ax
                output_keys.add(ax.key)
        out[ss.get("stateSpaceID")] = (axes, frozenset(output_keys))
    return out


def _compound_index(doc: dict) -> dict[str, dict]:
    return {
        c.get("compoundID"): {
            "commonName": c.get("commonName"),
            "inchikey": c.get("standardInChIKey"),
            "molecularWeight": c.get("molecularWeight"),
        }
        for c in doc.get("compound", [])
        if c.get("compoundID")
    }


def resolve(
    doc: DocLike,
    *,
    normalize_composition: bool = False,
    canonicalize: bool = True,
    canonical_units: Optional[Mapping[str, str]] = None,
) -> ResolvedDataset:
    """Resolve one or more documents into a :class:`ResolvedDataset`.

    Accepts a ``FAIRFluidsDocument`` (model / dict / JSON path), or a sequence /
    mapping of them.

    When ``canonicalize`` is True (default), every document is first passed
    through :func:`viz.units.canonicalize_units`, so values from documents using
    different units (``kPa`` vs ``Pa``, ``mPa.s`` vs ``Pa.s``) end up in one unit
    per quantity — which is what makes concatenating them across documents safe.
    The conversion is idempotent; set ``canonicalize=False`` to keep source units.
    Pass ``canonical_units={"viscosity": "mPa.s"}`` to override the target unit for
    specific quantities for this call only (defaults to :data:`viz.units.CANONICAL_UNITS`).

    When ``normalize_composition`` is True, a ``mole_fraction[<compound>]`` column
    is derived for every component from whatever composition basis the series uses
    (mass fraction, molality — exact given ``Compound.molecularWeight``; see
    :mod:`fairfluids.core.composition`). Original basis columns are **kept** as
    provenance; the added keys are listed in ``SeriesView.derived``.
    """
    series_views: list[SeriesView] = []
    compounds: dict[str, dict] = {}

    documents = _iter_documents(doc)
    if canonicalize:
        from fairfluids.viz.units import canonicalize_units

        documents = [
            canonicalize_units(document, table=canonical_units) for document in documents
        ]

    for document in documents:
        compounds.update(_compound_index(document))
        systems = _system_index(document)
        spaces = _statespace_index(document)
        citation = document.get("citation") or {}
        doc_id = document.get("documentID")
        doi = citation.get("doi") or doc_id

        for ds in document.get("dataset", []):
            axes_by_dim, output_keys = spaces.get(ds.get("stateSpaceID"), ({}, frozenset()))
            axes_by_key = {ax.key: ax for ax in axes_by_dim.values()}
            comps = tuple(systems.get(ds.get("systemID"), []))

            for series in ds.get("series", []):
                series_axes = dict(axes_by_key)   # per-series: composition axes vary
                fixed: dict[str, float] = {}
                provenance: dict[str, dict] = {}
                water_basis: Optional[str] = None
                constraints: dict[str, str] = {}
                for cond in series.get("condition", []):
                    comp = cond.get("composition")
                    if comp:
                        ctype = _enum_value(comp.get("type")) or "mole_fraction"
                        water_basis = _enum_value(comp.get("waterBasis")) or water_basis
                        for e in comp.get("entry", []):
                            cid, val = e.get("compoundID"), e.get("value")
                            if cid is None or val is None:
                                continue
                            # v3.3 (D1): the entry names its axis, so a fixed
                            # composition joins exactly like a scanned one. Only
                            # documents declaring no composition axes fall back
                            # to a synthetic axis.
                            ax = axes_by_dim.get(e.get("dimensionID")) or Axis(
                                f"comp_{cid}", ctype, None, cid, "input"
                            )
                            fixed[ax.key] = float(val)
                            series_axes.setdefault(ax.key, ax)
                            if e.get("sourceBasis") is not None:
                                provenance[ax.key] = {
                                    "basis": e["sourceBasis"],
                                    "value": e.get("sourceValue"),
                                }
                        continue
                    ax = axes_by_dim.get(cond.get("dimensionID"))
                    constraint = _enum_value(cond.get("constraint"))
                    if constraint is not None:
                        # No number: the quantity is pinned by a state
                        # constraint (p = p_sat at each point's T).
                        quantity = (ax.quantity if ax is not None
                                    else _enum_value(cond.get("quantity")))
                        constraints[str(quantity)] = str(constraint)
                    elif ax is not None and cond.get("value") is not None:
                        fixed[ax.key] = float(cond["value"])
                    elif cond.get("quantity") and cond.get("value") is not None:
                        # A free metadata condition: no axis is declared for it,
                        # but it is still what holds this series' regime (the
                        # isobaric p of a T-x-y set, a molality not scanned).
                        q = _enum_value(cond["quantity"])
                        cid = cond.get("appliesTo")
                        unit = (cond.get("unit") or {}).get("ucumCode")
                        ax = Axis(
                            dimension_id=f"cond_{cid or q}",
                            quantity=q,
                            unit=None if unit in ("", "1") else unit,
                            compound=cid,
                            role="input",
                        )
                        fixed[ax.key] = float(cond["value"])
                        series_axes.setdefault(ax.key, ax)

                rows: list[dict[str, Any]] = []
                varying_keys: set[str] = set()
                series_phase = series.get("phase")
                if hasattr(series_phase, "value"):
                    series_phase = series_phase.value
                for dp in series.get("datapoint", []):
                    row: dict[str, Any] = dict(fixed)  # fixed conditions apply to every point
                    row["datapoint_id"] = dp.get("datapointID")
                    observed = dp.get("observedPhase")
                    if hasattr(observed, "value"):
                        observed = observed.value
                    row["phase"] = observed or series_phase
                    row["is_derived"] = (dp.get("derivationID") or dp.get("derivation")) is not None
                    for pv in point_values(dp):
                        ax = axes_by_dim.get(pv.dimension_id)
                        if ax is None or pv.censored:
                            # Spec: bounded values MUST NOT be consumed as exact.
                            continue
                        row[ax.key] = pv.value
                        if pv.role == "input":
                            varying_keys.add(ax.key)
                        # Shared reading (core.reading): a relative u becomes
                        # u_r·|x|; an asymmetric interval keeps both sides.
                        unc = pv.uncertainty
                        if unc.symmetric is not None:
                            row[f"{ax.key} ±"] = unc.symmetric
                        if unc.lower is not None:
                            row[f"{ax.key} -"] = unc.lower
                        if unc.upper is not None:
                            row[f"{ax.key} +"] = unc.upper
                    rows.append(row)

                series_views.append(
                    SeriesView(
                        document_id=doc_id,
                        source_doi=doi,
                        dataset_id=ds.get("datasetID"),
                        series_id=series.get("seriesID"),
                        system_id=ds.get("systemID"),
                        method_id=ds.get("methodID"),
                        compounds=comps,
                        axes=series_axes,
                        fixed=fixed,
                        varying=frozenset(varying_keys),
                        outputs=output_keys,
                        points=pd.DataFrame(rows),
                        composition_provenance=provenance,
                        water_basis=water_basis,
                        constraints=constraints,
                    )
                )

    rd = ResolvedDataset(series=series_views, compounds=compounds)
    if normalize_composition:
        rd.normalize_composition()
    return rd


def _normalize_series_composition(sv: SeriesView, molar_masses: dict) -> None:
    """Add derived ``mole_fraction[<compound>]`` columns to a series (in place).

    Reads the series' *input* composition axes (any basis), converts each
    DataPoint's composition to mole fractions, and writes the missing
    ``mole_fraction[c]`` columns. Existing mole-fraction columns are left as-is
    (provenance); only added keys are recorded in ``sv.derived``.
    """
    from fairfluids.core.composition import to_mole_fractions

    comp_axes = {
        key: ax
        for key, ax in sv.axes.items()
        if ax.role == "input" and ax.compound and ax.quantity in _COMPOSITION_MEASURES
    }
    if not comp_axes or sv.points.empty:
        return

    components = list(sv.compounds)
    new_cols: dict[str, list] = {}
    for _, row in sv.points.iterrows():
        entries = {
            ax.compound: (float(row[key]), ax.quantity)
            for key, ax in comp_axes.items()
            if key in row and row[key] == row[key]  # not NaN
        }
        fracs, _status = to_mole_fractions(components, entries, molar_masses)
        for c in components:
            col = f"mole_fraction[{c}]"
            if col in sv.points.columns:
                continue  # keep original mole fraction as-is
            new_cols.setdefault(col, []).append(None if fracs is None else fracs.get(c))

    if not new_cols:
        return

    derived_keys = set()
    for col, values in new_cols.items():
        if all(v is None for v in values):
            continue
        sv.points[col] = values
        compound = col[len("mole_fraction["):-1]
        sv.axes[col] = Axis(
            dimension_id=f"derived_x_{compound}",
            quantity="mole_fraction",
            unit=None,
            compound=compound,
            role="input",
        )
        derived_keys.add(col)
        # promote to a fixed condition when constant across the series
        nonnull = [v for v in values if v is not None]
        if nonnull and max(nonnull) - min(nonnull) < 1e-9:
            sv.fixed[col] = float(nonnull[0])

    sv.derived = frozenset(derived_keys)


__all__ = ["Axis", "SeriesView", "ResolvedDataset", "resolve"]
