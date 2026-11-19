"""
Layer 2 — Builder: ThermoML (raw) → new-schema ``FAIRFluidsDocument``.

Mapping strategy
----------------
ThermoML groups measurements into ``PureOrMixtureData`` blocks. Within a block,
*Constraints* are quantities held fixed across every row, *Variables* are
quantities that vary from row to row, and *Properties* are the measured
outputs. The new schema expresses the same shape as:

    PureOrMixtureData  ->  DataSet   (+ one System, StateSpace, Method)
      Constraints      ->  StateSpace.inputDimension  + Series.condition (fixed)
      Variables        ->  StateSpace.inputDimension  + DataPoint.inputValue
      Properties       ->  StateSpace.outputDimension + DataPoint.outputValue
      each NumValues   ->  DataPoint

Compounds, systems, methods and state spaces are defined once at document level
and referenced by ID, following the schema's define-once pattern.

Note on ``QuantityKind`` values: several members in the generated ``core/lib.py``
carry an inline ``# appliesTo REQUIRED/forbidden`` comment *inside* the enum
value string (e.g. ``TEMPERATURE``, ``PRESSURE``, ``MOLE_FRACTION``). Those
comments would otherwise leak into the serialised JSON, so
:func:`build_document_dict` strips them from the final dict.
"""

from __future__ import annotations

import logging
import re
from collections import Counter, OrderedDict
from datetime import date
from typing import Any, Optional

from fairfluids.core.composition_axes import declare_composition_axes
from fairfluids.core.identity import mint_identifier
from fairfluids.core.lib import (
    Author,
    Citation,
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
    MethodType,
    QuantityKind,
    ReferenceState,
    ReviewStatus,
    Series,
    StateSpace,
    System,
    Uncertainty,
    UncertaintyType,
)
from fairfluids.core.precision import rounding_budget
from fairfluids.core.quantity_rules import (
    default_reference_state,
    requires_reference_state,
)
from fairfluids.enrichment.formula import molar_mass_from_formula
from fairfluids.ingest.report import DatasetDrop, IngestReport, SeriesDrop, finalize

from . import vocab
from .parser import (
    RawConstraint,
    RawDataset,
    RawThermoML,
    RawVariable,
)

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "3.3"

# Composition is pinned per-Series (one sample lineage) and canonicalised to a
# mole-fraction ``Composition`` object — it is NOT a state-space dimension.
_FRACTION_QUANTITIES = frozenset(
    {
        QuantityKind.MOLE_FRACTION,
        QuantityKind.MASS_FRACTION,
        QuantityKind.VOLUME_FRACTION,
    }
)
_COMPOSITION_QUANTITIES = _FRACTION_QUANTITIES | frozenset(
    {
        QuantityKind.MOLALITY,
        QuantityKind.MOLAR_CONCENTRATION,
        QuantityKind.MASS_CONCENTRATION,
    }
)
# Tolerance for calling a composition "closed" (Σ = 1).
_COMPOSITION_TOL = 1e-6

# Component-specific measures that are *not* simplex fractions: they never sum to
# 1 and live as scalar conditions (schema: molality/concentration are scalar with
# appliesTo, never inside a Composition).
_NON_FRACTION_MEASURES = frozenset(
    {"molality", "molarity", "molar_concentration", "mass_concentration"}
)

# Map a ``to_mole_fractions`` failure status to a closure category. A successful
# conversion that still sums to < 1 means more than one component was missing
# and could not be filled — under-determined.
_CLOSURE_FOR_STATUS = {
    "needs_density": CompositionClosure.NEEDS_DENSITY,
    "molality_multi_solvent": CompositionClosure.MULTI_SOLVENT_MOLALITY,
}


def _closure_for(total: float, status: Optional[str]) -> Optional[CompositionClosure]:
    """Classify a composition's closure from its fraction sum.

    Σ ≈ 1 → COMPLETE, encoded as an absent marker (the schema default). Σ < 1 →
    the reason: the ``to_mole_fractions`` *status* when it names one, else
    UNDER_DETERMINED. The ingest never produces Σ > 1 (guarded corpus-wide).
    """
    if total >= 1.0 - _COMPOSITION_TOL:
        return None
    return _CLOSURE_FOR_STATUS.get(status, CompositionClosure.UNDER_DETERMINED)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _clean_doi(doi: Optional[str]) -> Optional[str]:
    if not doi:
        return None
    doi = doi.strip()
    if not doi.startswith("10."):
        for marker in ("doi.org/", "dx.doi.org/"):
            if marker in doi:
                doi = doi.split(marker)[-1]
                break
    return doi or None


def _parse_authors(author_text: str) -> list[Author]:
    """Split a ThermoML ``sAuthor`` entry ("Family, Given") into Authors."""
    authors: list[Author] = []
    cleaned = re.sub(r"\[.*?\]", "", author_text).strip()
    for entry in cleaned.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(",", 1)
        if len(parts) == 2:
            authors.append(
                Author(familyName=parts[0].strip(), givenName=parts[1].strip())
            )
        else:
            authors.append(Author(familyName=entry))
    return authors


def _uncertainty(
    value: Optional[float],
    kind: Optional[str] = None,
    decl: Optional[Any] = None,
) -> Optional[Uncertainty]:
    """Map a ThermoML uncertainty magnitude to a GUM-typed ``Uncertainty``.

    The magnitude alone does not say what it is. ThermoML's *combined expanded*
    value is k·u_c, and the coverage that pins it sits in the Property-level
    declaration (``nCombUncertLevOfConfid``) — so a 95 %-expanded value becomes
    a coverage interval with its probability, not a k = 1 standard uncertainty.
    Nothing is invented: where the source states no coverage at all, the value
    stays typed as expanded with that gap recorded in ``source``.
    """
    if value is None:
        return None

    level = getattr(decl, "level_of_confidence", None) if decl is not None else None
    method = getattr(decl, "eval_method", None) if decl is not None else None
    note = f"ThermoML {kind or 'standard'} uncertainty"
    if method:
        note += f" ({method})"

    if kind == "combined_expanded":
        if level is not None and 0 < float(level) < 100:
            return Uncertainty(
                value=value,
                type=UncertaintyType.CONFIDENCE_INTERVAL,
                coverageProbability=float(level) / 100.0,
                source=f"{note}, level of confidence {level:g} %",
            )
        return Uncertainty(
            value=value,
            type=UncertaintyType.EXPANDED_UNCERTAINTY,
            source=f"{note}; source states no coverage factor or probability",
        )
    if kind == "combined_standard":
        return Uncertainty(
            value=value,
            type=UncertaintyType.COMBINED_STANDARD_UNCERTAINTY,
            source=note,
        )
    return Uncertainty(
        value=value, type=UncertaintyType.STANDARD_UNCERTAINTY, source=note
    )


def _uncert_decl(prop: Optional[Any], pv: Any) -> Optional[Any]:
    """The Property-level uncertainty declaration a PropertyValue refers to.

    Matched on ``nCombUncertAssessNum``; a single unnumbered declaration is
    taken as the one in force, which is how most files are written.
    """
    if prop is None:
        return None
    decls = getattr(prop, "uncertainty_declaration", None) or []
    if not decls:
        return None
    num = getattr(pv, "uncertainty_assess_num", None)
    if num is not None:
        for d in decls:
            if d.assess_num == num:
                return d
    return decls[0] if len(decls) == 1 else None


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------


class _Builder:
    """Stateful builder holding document-level dedup registries."""

    def __init__(
        self,
        raw: RawThermoML,
        *,
        fetch_from_pubchem: bool = False,
        resolve_nonequilibrium_composition: bool = False,
    ):
        self.raw = raw
        self.fetch_from_pubchem = fetch_from_pubchem
        # Opt-in: resolve out-of-scope *process-state* compositions ("Initial/
        # Final … of solute") via their underlying basis instead of disregarding
        # them. Off by default — the model targets equilibrium data.
        self.resolve_nonequilibrium_composition = resolve_nonequilibrium_composition
        # org_num -> compoundID
        self.compound_id_by_org: dict[int, str] = {}
        self.compounds: list[Compound] = []
        # frozenset(compoundID) -> systemID
        self.system_id_by_key: dict[frozenset[str], str] = {}
        self.systems: list[System] = []
        # (type, name) -> methodID
        self.method_id_by_key: dict[tuple[Optional[str], Optional[str]], str] = {}
        self.methods: list[Method] = []
        self.state_spaces: list[StateSpace] = []
        self.datasets: list[DataSet] = []
        self.doi = _clean_doi(raw.citation.doi)
        # Composition bookkeeping, surfaced as a low-verbosity ingest summary so a
        # user can see (and later re-check) what was kept-but-incomplete vs. dropped.
        self.comp_complete = 0
        self.comp_partial: Counter = Counter()   # closure reason -> count
        self.comp_dropped: Counter = Counter()   # drop reason -> count
        self.comp_scalar: Counter = Counter()    # non-fraction basis kept scalar -> count
        self.comp_unsupported: Counter = Counter()  # out-of-scope comp term -> datasets dropped
        # The same account as a value the caller gets back (ingest.report).
        self.report = IngestReport()
        self._source_dataset: Any = None

    # -- compounds ---------------------------------------------------------

    def build_compounds(self) -> None:
        used: set[str] = set()
        for rc in self.raw.compounds:
            # The shared rule (core.identity): "1-butanol" -> "c_1_butanol", so
            # an Identifier starts with a letter as the spec requires.
            cid = mint_identifier(
                rc.common_name or f"compound_{rc.org_num}", prefix="c", taken=used
            )
            self.compound_id_by_org[rc.org_num] = cid

            # ThermoML values are authoritative; PubChem fills the gaps (notably
            # molecularWeight, which unlocks mass↔mole composition conversion).
            enriched: dict[str, Any] = {}
            if self.fetch_from_pubchem:
                from fairfluids.enrichment import enrich_compound

                enriched = enrich_compound(
                    pubchem_cid=rc.pubchem_cid,
                    inchi=rc.standard_inchi,
                    inchikey=rc.standard_inchi_key,
                    common_name=rc.common_name,
                )

            # Molar mass unlocks mass↔mole composition conversion. Prefer an
            # authoritative PubChem value; otherwise compute it offline from the
            # molecular formula (present for ~all ThermoML deposits).
            formula = rc.formula or enriched.get("molecularFormula")
            molecular_weight = enriched.get("molecularWeight")
            if molecular_weight is None:
                molecular_weight = molar_mass_from_formula(formula)

            self.compounds.append(
                Compound(
                    compoundID=cid,
                    standardInChIKey=rc.standard_inchi_key
                    or enriched.get("standardInChIKey"),
                    standardInChI=rc.standard_inchi or enriched.get("standardInChI"),
                    smiles=enriched.get("smiles"),
                    iupacName=enriched.get("iupacName"),
                    commonName=rc.common_name or enriched.get("commonName"),
                    pubChemID=rc.pubchem_cid or enriched.get("pubChemID"),
                    casNumber=rc.cas_number,
                    molecularFormula=formula,
                    molecularWeight=molecular_weight,
                )
            )

    def _compound_ref(self, org_num: Optional[int]) -> Optional[str]:
        if org_num is None:
            return None
        return self.compound_id_by_org.get(org_num)

    # -- systems -----------------------------------------------------------

    def _system_for(self, ds: RawDataset) -> str:
        refs = [
            self.compound_id_by_org[c.org_num]
            for c in ds.components
            if c.org_num in self.compound_id_by_org
        ]
        key = frozenset(refs)
        if key in self.system_id_by_key:
            return self.system_id_by_key[key]

        sid = f"system_{len(self.systems) + 1}"
        self.system_id_by_key[key] = sid
        self.systems.append(
            System(
                systemID=sid,
                name=" + ".join(refs) if refs else None,
                component=[Component(compoundID=r) for r in refs],
            )
        )
        return sid

    # -- methods -----------------------------------------------------------

    def _method_for(self, ds: RawDataset) -> Optional[str]:
        # First property carrying a method hint drives the dataset method.
        method_name: Optional[str] = None
        mtype: Optional[MethodType] = None
        for p in ds.properties:
            if p.method_name:
                method_name = p.method_name
                mtype = vocab.method_type_for(p.method_name)
                if mtype is not None:
                    break
        if mtype is None:
            mtype = MethodType.LITERATURE

        key = (mtype.value, method_name)
        if key in self.method_id_by_key:
            return self.method_id_by_key[key]

        mid = f"method_{len(self.methods) + 1}"
        self.method_id_by_key[key] = mid
        self.methods.append(Method(methodID=mid, type=mtype, name=method_name))
        return mid

    # -- dimensions --------------------------------------------------------

    def _make_dimension(
        self,
        dimension_id: str,
        axis_index: int,
        source_term: str,
        reg_num: Optional[int],
        phase: Optional[str],
        default_compound: Optional[str] = None,
    ) -> Optional[Dimension]:
        quantity = vocab.quantity_for(source_term)
        if quantity is None:
            return None

        applies_to = None
        if vocab.requires_applies_to(quantity):
            # Fall back to the sole component when the source tags no compound
            # (e.g. self-diffusion in a pure liquid) — unambiguous there.
            applies_to = self._compound_ref(reg_num) or default_compound

        # Excess/relative quantities are undefined without a reference state
        # (R3.6) and ThermoML rarely carries one. The convention differs by
        # quantity — the ideal mixture for an excess property, the pure solvent
        # for an apparent molar one — so the default comes from the one table
        # that knows (quantity_rules), not from this call site.
        reference_state = None
        if requires_reference_state(quantity):
            standard_state = default_reference_state(quantity)
            if standard_state is not None:
                reference_state = ReferenceState(standardState=standard_state)

        # Fractions and other pure numbers are dimensionless; everything else
        # takes its unit from the ThermoML "Quantity, unit" string.
        if quantity in (
            QuantityKind.MOLE_FRACTION,
            QuantityKind.MASS_FRACTION,
            QuantityKind.VOLUME_FRACTION,
            QuantityKind.ACTIVITY_COEFFICIENT,
            QuantityKind.OSMOTIC_COEFFICIENT,
            QuantityKind.REFRACTIVE_INDEX,
            QuantityKind.RELATIVE_PERMITTIVITY,
            QuantityKind.PH,
            QuantityKind.WATER_ACTIVITY,
        ):
            unit = vocab.dimensionless()
        else:
            unit = vocab.unit_for(source_term)

        return Dimension(
            dimensionID=dimension_id,
            axisIndex=axis_index,
            quantity=quantity,
            unit=unit,
            appliesTo=applies_to,
            phase=vocab.phase_for(phase),
            referenceState=reference_state,
        )

    # -- datasets ----------------------------------------------------------

    def _composition_quantity(self, type_string: str) -> Optional[QuantityKind]:
        """QuantityKind under which to treat *type_string* as composition.

        The mapped quantity when it is a composition basis; otherwise, in opt-in
        mode only, the underlying basis of an out-of-scope process-state term
        (``Initial/Final … of solute``). ``None`` when it is not composition.
        """
        quantity = vocab.quantity_for(type_string)
        if quantity in _COMPOSITION_QUANTITIES:
            return quantity
        if self.resolve_nonequilibrium_composition:
            nq = vocab.nonequilibrium_composition_quantity(type_string)
            if nq is not None:
                return nq
        return None

    def build_dataset(self, ds: RawDataset) -> None:
        self._source_dataset = ds.dataset_number
        # Out-of-scope *process-state* compositions ("Initial/Final … of solute")
        # describe a reaction/mixing endpoint, not the equilibrium composition
        # this model targets. Disregard the whole dataset (with a warning) unless
        # the caller opted in to resolve them anyway.
        if not self.resolve_nonequilibrium_composition:
            unsupported = sorted(
                {
                    vocab.nonequilibrium_composition_quantity(x.type_string).value  # type: ignore[union-attr]
                    for x in (*ds.variables, *ds.constraints)
                    if vocab.nonequilibrium_composition_quantity(x.type_string) is not None
                }
            )
            if unsupported:
                for basis in unsupported:
                    self.comp_unsupported[basis] += 1
                self.report.datasets_dropped.append(
                    DatasetDrop(ds.dataset_number, "out_of_scope_composition")
                )
                logger.warning(
                    "dataset %s carries out-of-scope process-state composition "
                    "(%s); disregarding (model targets equilibrium data; pass "
                    "resolve_nonequilibrium_composition=True to resolve anyway)",
                    ds.dataset_number,
                    unsupported,
                )
                return

        # Resolve dimensions. Variables + constraints are inputs; properties
        # are outputs. Dimension IDs are stable within the state space.
        input_dims: list[Dimension] = []
        # var_number -> dimensionID  (varying *state* inputs, e.g. T, P)
        state_var_dim: dict[int, str] = {}
        # var_number -> RawVariable   (varying *composition* axes; NOT dimensions)
        comp_var: dict[int, "RawVariable"] = {}
        # var_number -> RawVariable   (varying composition *ratio* terms)
        ratio_var: dict[int, "RawVariable"] = {}
        # constraint_number -> (dimensionID, RawConstraint)  (state constraints)
        con_dim: dict[int, tuple[str, RawConstraint]] = {}
        comp_con: list[RawConstraint] = []  # composition constraints
        ratio_con: list[RawConstraint] = []  # composition-defining ratio constraints
        # prop_number -> dimensionID  (outputs)
        prop_dim: dict[int, str] = {}
        output_dims: list[Dimension] = []

        # Sole component of a pure-compound system: the unambiguous appliesTo for
        # component-specific quantities the source leaves untagged (e.g. self
        # diffusion of a pure liquid).
        comps = [
            self.compound_id_by_org[c.org_num]
            for c in ds.components
            if c.org_num in self.compound_id_by_org
        ]
        sole = comps[0] if len(comps) == 1 else None

        # Sole non-solvent component: the unambiguous appliesTo for a
        # component-specific *output* (a solubility / concentration measurement)
        # the source leaves untagged. Only inferred when <Solvent> membership
        # makes it unique; otherwise left unset (an honest SS002 finding).
        solvents = {
            self.compound_id_by_org[o]
            for o in ds.solvent_refs
            if o in self.compound_id_by_org
        }
        solutes = [c for c in comps if c not in solvents]
        sole_solute = solutes[0] if solvents and len(solutes) == 1 else None

        axis = 0
        for v in ds.variables:
            # Amount/mass ratios define composition (DES/LTTM deposits); route
            # them before quantity mapping so unmapped ratio terms don't warn.
            if vocab.composition_ratio_kind(v.type_string) is not None:
                ratio_var[v.var_number] = v
                continue
            # Composition (any basis) is pinned per-series as a mole-fraction
            # Composition object — never a state-space dimension.
            if (
                vocab.composition_massbasis_kind(v.type_string) is not None
                or self._composition_quantity(v.type_string) is not None
            ):
                comp_var[v.var_number] = v
                continue
            dim = self._make_dimension(
                f"v{v.var_number}", axis, v.type_string, v.reg_num, v.phase, sole
            )
            if dim is not None:
                input_dims.append(dim)
                state_var_dim[v.var_number] = dim.dimensionID
                axis += 1

        for c in ds.constraints:
            if vocab.composition_ratio_kind(c.type_string) is not None:
                ratio_con.append(c)
                continue
            if (
                vocab.composition_massbasis_kind(c.type_string) is not None
                or self._composition_quantity(c.type_string) is not None
            ):
                comp_con.append(c)
                continue
            dim = self._make_dimension(
                f"c{c.constraint_number}", axis, c.type_string, c.reg_num, c.phase, sole
            )
            if dim is not None:
                input_dims.append(dim)
                con_dim[c.constraint_number] = (dim.dimensionID, c)
                axis += 1

        out_axis = 0
        for p in ds.properties:
            dim = self._make_dimension(
                f"p{p.prop_number}", out_axis, p.prop_name, p.reg_num, p.phase,
                sole_solute or sole,
            )
            if dim is not None:
                output_dims.append(dim)
                prop_dim[p.prop_number] = dim.dimensionID
                out_axis += 1

        if not output_dims:
            logger.warning(
                "Dataset %s has no mappable properties; skipping", ds.dataset_number
            )
            self.report.datasets_dropped.append(
                DatasetDrop(ds.dataset_number, "no_mappable_property")
            )
            return

        # Series first: the composition coordinates of the signature are only
        # known once the compositions are resolved (v3.3 D1).
        ds_id = f"dataset_{len(self.datasets) + 1}"
        series = self._build_series(
            ds, ds_id, state_var_dim, comp_var, comp_con,
            ratio_var, ratio_con, con_dim, prop_dim,
        )
        if not series:
            # Every series was dropped (unresolvable composition): writing the
            # DataSet, its StateSpace, System and Method anyway left a shell
            # that validated clean and hid the loss.
            self.report.datasets_dropped.append(
                DatasetDrop(ds.dataset_number, "all_series_dropped")
            )
            return
        comp_dims = declare_composition_axes(series, axis)

        ss_id = f"statespace_{len(self.state_spaces) + 1}"
        self.state_spaces.append(
            StateSpace(
                stateSpaceID=ss_id,
                name=self._state_space_name(input_dims, output_dims),
                inputDimension=input_dims + comp_dims,
                outputDimension=output_dims,
            )
        )
        self.datasets.append(
            DataSet(
                datasetID=ds_id,
                name=ds.exp_purpose or f"ThermoML dataset {ds.dataset_number}",
                systemID=self._system_for(ds),
                stateSpaceID=ss_id,
                methodID=self._method_for(ds),
                series=series,
            )
        )

    @staticmethod
    def _state_space_name(
        input_dims: list[Dimension], output_dims: list[Dimension]
    ) -> str:
        def _clean(q: Optional[QuantityKind]) -> str:
            return q.value.split("#")[0].strip() if q is not None else "?"

        ins = ", ".join(_clean(d.quantity) for d in input_dims)
        outs = ", ".join(_clean(d.quantity) for d in output_dims)
        return f"{ins} -> {outs}"

    def _build_conditions(
        self, con_dim: dict[int, tuple[str, RawConstraint]]
    ) -> list[Condition]:
        conditions: list[Condition] = []
        for dim_id, c in con_dim.values():
            quantity = vocab.quantity_for(c.type_string)
            if quantity is None:
                continue
            applies_to = (
                self._compound_ref(c.reg_num)
                if vocab.requires_applies_to(quantity)
                else None
            )
            if quantity in (
                QuantityKind.MOLE_FRACTION,
                QuantityKind.MASS_FRACTION,
                QuantityKind.VOLUME_FRACTION,
            ):
                unit = vocab.dimensionless()
            else:
                unit = vocab.unit_for(c.type_string)

            conditions.append(
                Condition(
                    conditionID=f"cond_{dim_id}",
                    dimensionID=dim_id,
                    quantity=quantity,
                    value=c.value,
                    unit=unit,
                    appliesTo=applies_to,
                )
            )
        return conditions

    def _build_series(
        self,
        ds: RawDataset,
        ds_id: str,
        state_var_dim: dict[int, str],
        comp_var: dict[int, "RawVariable"],
        comp_con: list[RawConstraint],
        ratio_var: dict[int, "RawVariable"],
        ratio_con: list[RawConstraint],
        con_dim: dict[int, tuple[str, RawConstraint]],
        prop_dim: dict[int, str],
    ) -> list[Series]:
        """Build one Series per distinct composition (schema: one sample lineage).

        Rows are grouped by their composition-axis values; each group becomes a
        Series whose composition is pinned as a single mole-fraction
        ``Composition`` object (converted from the reported basis; originals kept
        as ``sourceBasis``/``sourceValue`` provenance). Only genuine state axes
        (T, P) vary within a series.
        """
        base_conditions = self._build_conditions(con_dim)
        components = [
            self.compound_id_by_org[c.org_num]
            for c in ds.components
            if c.org_num in self.compound_id_by_org
        ]
        molar_masses = {c.compoundID: c.molecularWeight for c in self.compounds}
        # Explicit ThermoML <Solvent> membership (used to resolve binary-solvent
        # ratios); order preserved, mapped to compoundIDs.
        solvent_ids = [
            self.compound_id_by_org[o]
            for o in ds.solvent_refs
            if o in self.compound_id_by_org
        ]
        # Composition axes that split rows into per-composition series: both the
        # fraction/molality variables and any varying ratio term.
        comp_numbers = sorted(comp_var) + sorted(ratio_var)

        # Group NumValues rows by their (rounded) composition vector.
        groups: "OrderedDict[tuple, list[tuple[int, Any]]]" = OrderedDict()
        for i, nv in enumerate(ds.num_values, 1):
            values = {vv.var_number: vv.value for vv in nv.variable_values}
            key = tuple(
                (n, round(values[n], 9)) if n in values else (n, None)
                for n in comp_numbers
            )
            groups.setdefault(key, []).append((i, nv))

        series: list[Series] = []
        for si, rows in enumerate(groups.values(), 1):
            series_id = f"{ds_id}_series_{si}"
            comp_conditions = self._composition_condition(
                components, comp_var, comp_con, ratio_var, ratio_con,
                solvent_ids, rows[0][1], molar_masses,
            )
            if comp_conditions is None:
                continue  # composition not resolvable to mole fractions — drop series
            datapoints = self._build_datapoints_for_rows(
                ds, rows, state_var_dim, prop_dim, series_id
            )
            if not datapoints:
                continue
            series.append(
                Series(
                    seriesID=series_id,
                    condition=base_conditions + comp_conditions,
                    datapoint=datapoints,
                )
            )
        return series

    def _composition_condition(
        self,
        components: list[str],
        comp_var: dict[int, "RawVariable"],
        comp_con: list[RawConstraint],
        ratio_var: dict[int, "RawVariable"],
        ratio_con: list[RawConstraint],
        solvent_ids: list[str],
        nv: Any,
        molar_masses: dict[str, Optional[float]],
    ) -> Optional[list[Condition]]:
        """Pin a series' composition as one canonical mole-fraction ``Composition``.

        Gathers the composition from the (per-series) varying axes and the fixed
        composition constraints, converts to mole fraction via molar masses, and
        keeps the original basis/value as provenance. Composition-defining amount
        ratios (DES/LTTM: binary-solvent or solute/solvent ratios) are
        reconstructed exactly using the ThermoML ``<Solvent>`` membership. When
        conversion is not possible (missing molar mass, or a density-dependent
        basis), the composition is kept in its reported basis instead.
        """
        # Total-basis terms: compoundID -> (value, basis_quantity_value, unit).
        entries: dict[str, tuple[float, str, Any]] = {}
        # Solvent-basis fractions (``Solvent: Mole/Mass/Volume fraction``):
        # within-solvent fractions, kept apart with their basis.
        solvent_basis: dict[str, tuple[float, str]] = {}
        # ``Solvent: Molality`` (binary solvent): mol per kg of the other solvent.
        solvent_molality: dict[str, float] = {}
        # ``Ratio of amount of solute to mass of solution`` (mol/kg solution).
        solution_molality: dict[str, float] = {}
        # ``Solvent: Ratio of amount of component to mass of solvent`` (mol/kg solvent).
        solvent_amtmass: dict[str, float] = {}
        row_values = {vv.var_number: vv.value for vv in nv.variable_values}
        for var_number, v in comp_var.items():
            if var_number not in row_values:
                continue
            self._collect_comp_entry(
                entries, solvent_basis, solvent_molality, solution_molality,
                solvent_amtmass, v.type_string, v.reg_num, row_values[var_number],
            )
        for c in comp_con:
            self._collect_comp_entry(
                entries, solvent_basis, solvent_molality, solution_molality,
                solvent_amtmass, c.type_string, c.reg_num, c.value,
            )

        # ``Solvent: Molality`` → solvent-internal mole fractions, then treated
        # like a solvent basis (reconstructed with the total-basis solute below).
        if solvent_molality and not solvent_basis:
            from fairfluids.core.composition import solvent_molality_mole_basis

            y = solvent_molality_mole_basis(solvent_molality, solvent_ids, molar_masses)
            if y is not None:
                solvent_basis = {c: (v, "mole_fraction") for c, v in y.items()}

        # ``Solvent: Ratio of amount of component to mass of solvent`` → solvent
        # mole fractions, then a solvent basis. ThermoML often omits <Solvent>
        # membership here, so infer the solvent set as the components that are not
        # reported solutes (total-basis or molality).
        if solvent_amtmass and not solvent_basis:
            from fairfluids.core.composition import solvent_amount_per_mass_mole_basis

            sids = solvent_ids or [
                c for c in components if c not in entries and c not in solution_molality
            ]
            y = solvent_amount_per_mass_mole_basis(solvent_amtmass, sids, molar_masses)
            if y is not None:
                solvent_basis = {c: (v, "mole_fraction") for c, v in y.items()}
                solvent_ids = sids  # let the reconstruction below see the solvents
            else:
                self._record_comp_drop(
                    "solvent_amount_per_mass", set(), {c: () for c in solvent_amtmass}
                )
                return None

        known_mole = {
            cid: val for cid, (val, basis, _u) in entries.items() if basis == "mole_fraction"
        }

        # (1) Ratio-defined composition (DES/LTTM): reconstruct exact mole
        #     fractions from binary-solvent or solute/solvent amount ratios.
        ratio_terms = self._gather_ratio_terms(ratio_var, ratio_con, row_values)
        if ratio_terms:
            derived = self._mole_fractions_from_ratio_terms(
                components, known_mole, ratio_terms, solvent_ids, molar_masses
            )
            if derived is not None:
                fracs, ratio_ids, ratio_basis, ratio_value = derived
                prov = {cid: (ratio_basis, ratio_value) for cid in ratio_ids}
                conds = self._mole_fraction_composition(components, fracs, entries, prov)
                if conds is None:
                    return None  # oversaturated → drop
                if conds:
                    return conds

        # (2) Solvent-basis composition (ThermoML ``Solvent: X``): reconstruct
        #     overall mole fractions from the solvent-internal fractions plus the
        #     total-basis solutes. Deterministic via ``<Solvent>`` membership.
        if solvent_basis:
            from fairfluids.core.composition import (
                molalities_to_mole_fractions,
                solvent_mole_basis,
                solvent_solute_to_mole_fractions,
            )

            solute_total = {
                cid: (val, basis)
                for cid, (val, basis, _u) in entries.items()
                if basis in ("mole_fraction", "mass_fraction")
            }
            molality_solutes = {
                cid: val for cid, (val, basis, _u) in entries.items() if basis == "molality"
            }
            # Any other total-basis solute (concentration, …) makes the overall
            # composition density-dependent — not resolvable from a solvent basis.
            other_solutes = len(entries) > len(solute_total) + len(molality_solutes)
            fracs = None
            if other_solutes:
                fracs = None  # → drop below
            elif solute_total and not molality_solutes:
                fracs = solvent_solute_to_mole_fractions(
                    components, solvent_basis, solute_total, molar_masses, solvent_ids
                )
            elif molality_solutes and not solute_total:
                fracs = molalities_to_mole_fractions(
                    components, molality_solutes, solvent_basis, molar_masses, solvent_ids
                )
            elif not entries:
                # Solvent basis with NO solute term at all (a solubility solute is
                # the measured output, absent from the input): the input
                # composition IS the complete solvent mixture. Normalise the
                # solvent-internal fractions; any non-solvent component is absent.
                solvents = [c for c in solvent_ids if c in components] or list(solvent_basis)
                y = solvent_mole_basis(solvent_basis, solvents, molar_masses)
                if y is not None:
                    fracs = {c: y.get(c, 0.0) for c in components}

            if fracs is not None:
                prov = {
                    cid: (f"solvent_{basis}", val)
                    for cid, (val, basis) in solvent_basis.items()
                }
                conds = self._mole_fraction_composition(components, fracs, entries, prov)
                if conds is None:
                    return None  # oversaturated → drop
                if conds:
                    return conds

            # Had a solvent basis but could not reconstruct → drop (never guess).
            # A leftover concentration/volume solute makes it density-dependent.
            reason = "needs_density" if other_solutes else "solvent_basis"
            combined = {**{c: () for c in solvent_basis}, **{c: () for c in entries}}
            self._record_comp_drop(reason, set(), combined)
            return None

        # (3) Solute-per-solution-mass (``Ratio of amount of solute to mass of
        #     solution``): resolves with molar masses alone — no density. Pure
        #     (one implied solvent) or mixed with total-basis mole fractions
        #     (≤1 unknown component). Mixed with any *other* basis (mass fraction,
        #     concentration) has no common frame → drop (never ignore a solute).
        if solution_molality:
            from fairfluids.core.composition import (
                solution_mass_with_mole_fractions,
                solution_molality_to_mole_fractions,
            )

            mole_only = {
                cid: val
                for cid, (val, basis, _u) in entries.items()
                if basis == "mole_fraction"
            }
            if len(mole_only) != len(entries):
                self._record_comp_drop(
                    "solution_mass_mixed", set(), {c: () for c in solution_molality}
                )
                return None
            if mole_only:
                fracs = solution_mass_with_mole_fractions(
                    components, solution_molality, mole_only, molar_masses
                )
            else:
                fracs = solution_molality_to_mole_fractions(
                    components, solution_molality, molar_masses
                )
            if fracs is not None:
                prov = {
                    cid: ("solute_per_solution_mass", val)
                    for cid, val in solution_molality.items()
                }
                return self._mole_fraction_composition(components, fracs, entries, prov)
            self._record_comp_drop(
                "solution_mass", set(), {c: () for c in solution_molality}
            )
            return None

        if not entries:
            return []

        from fairfluids.core.composition import to_mole_fractions

        stripped = {cid: (val, basis) for cid, (val, basis, _u) in entries.items()}
        fracs, status = to_mole_fractions(
            components, stripped, molar_masses, solvent_ids=solvent_ids
        )

        if fracs is not None:
            return self._mole_fraction_composition(components, fracs, entries, None)

        # Conversion to the canonical mole-fraction basis failed. mole_fraction is
        # the only accepted composition form; the reported basis survives only as
        # provenance on a mole-fraction entry, never as its own fraction Condition.
        bases = {basis for _, basis, _ in entries.values()}

        # Non-fraction component measures (molality, molarity, concentration) are
        # canonical *scalar* conditions — they never claim to sum to 1, so keep
        # them as-is with appliesTo.
        if bases <= _NON_FRACTION_MEASURES:
            for basis in bases:
                self.comp_scalar[basis] += 1
            return [
                Condition(
                    conditionID=f"cond_x_{cid}",
                    quantity=QuantityKind(basis),
                    appliesTo=cid,
                    value=val,
                    unit=unit,
                )
                for cid, (val, basis, unit) in entries.items()
            ]

        # A fraction basis we cannot express as mole fractions (missing molar mass,
        # or a mixed basis). Without the gold-standard form the composition is
        # unusable, so drop the series and record why.
        self._record_comp_drop(status, bases, entries)
        return None

    def _record_comp_drop(
        self,
        status: str,
        bases: set[str],
        entries: dict[str, tuple[float, str, Any]],
    ) -> None:
        """Record and log a series dropped for an unresolvable composition.

        Low-verbosity: the per-drop detail goes to DEBUG (so a suspicious drop can
        be re-checked on demand) while ``build`` logs one INFO summary line.
        """
        reason = status or "mixed_basis"
        self.comp_dropped[reason] += 1
        self.report.series_dropped.append(SeriesDrop(self._source_dataset, reason))
        logger.debug(
            "composition unresolvable to mole fractions (%s); dropping series. "
            "bases=%s compounds=%s",
            reason,
            sorted(bases),
            sorted(entries),
        )

    def _collect_comp_entry(
        self,
        entries: dict[str, tuple[float, str, Any]],
        solvent_basis: dict[str, tuple[float, str]],
        solvent_molality: dict[str, float],
        solution_molality: dict[str, float],
        solvent_amtmass: dict[str, float],
        type_string: str,
        reg_num: Optional[int],
        value: float,
    ) -> None:
        compound = self._compound_ref(reg_num)
        # Amount-per-mass terms (mol/kg, not molality): solute per kg solution, or
        # a solvent component per kg solvent. Closed with molar masses only.
        massbasis = vocab.composition_massbasis_kind(type_string)
        if massbasis is not None:
            if compound is None:
                return
            if massbasis == "solute_per_solution_mass":
                solution_molality[compound] = value
            else:  # solvent_amount_per_solvent_mass
                solvent_amtmass[compound] = value
            return

        quantity = vocab.quantity_for(type_string)
        if quantity is None and self.resolve_nonequilibrium_composition:
            # Opt-in: resolve an out-of-scope process-state term via its basis.
            quantity = vocab.nonequilibrium_composition_quantity(type_string)
        if quantity is None or compound is None:
            return
        # ``Solvent: X`` (ThermoML eSolventComposition) is a solvent-only basis,
        # not a total one; keep such terms apart so the caller reconstructs the
        # overall composition (never mistaking them for total-basis values).
        if type_string.strip().lower().startswith("solvent:"):
            if quantity in _FRACTION_QUANTITIES:
                solvent_basis[compound] = (value, quantity.value)
                return
            if quantity == QuantityKind.MOLALITY:
                solvent_molality[compound] = value
                return
        if quantity in _FRACTION_QUANTITIES:
            unit = vocab.dimensionless()
        else:
            unit = vocab.unit_for(type_string)
        entries[compound] = (value, quantity.value, unit)

    def _mole_fraction_composition(
        self,
        components: list[str],
        fracs: dict[str, float],
        entries: dict[str, tuple[float, str, Any]],
        provenance: Optional[dict[str, tuple[str, float]]],
    ) -> Optional[list[Condition]]:
        """Wrap reconstructed mole fractions into a single composition ``Condition``.

        Returns ``None`` (drop the series) when the fractions sum to more than 1
        beyond the reported-precision budget — an impossible composition, e.g. an
        unlabelled solvent-basis fraction summed with a total-basis one, which is
        ambiguous to reinterpret without ``<Solvent>`` membership.
        """
        comp_entries = [
            self._mole_fraction_entry(cid, fracs.get(cid, 0.0), entries, provenance)
            for cid in components
            if fracs.get(cid, 0.0) > 0  # absence encodes zero
        ]
        if not comp_entries:
            return []
        total = sum(ce.value for ce in comp_entries)
        if total > 1.0 + rounding_budget([ce.value for ce in comp_entries], _COMPOSITION_TOL):
            self._record_comp_drop(
                "sum_exceeds_one", {"mole_fraction"}, {ce.compoundID: () for ce in comp_entries}
            )
            return None
        closure = _closure_for(total, None)
        if closure is None:
            self.comp_complete += 1
        else:
            self.comp_partial[closure.value] += 1
        return [
            Condition(
                conditionID="composition",
                composition=Composition(
                    type=CompositionType.MOLE_FRACTION,
                    entry=comp_entries,
                    closure=closure,
                ),
            )
        ]

    def _mole_fraction_entry(
        self,
        cid: str,
        x: float,
        entries: dict[str, tuple[float, str, Any]],
        provenance: Optional[dict[str, tuple[str, float]]] = None,
    ) -> CompositionEntry:
        """Build one mole-fraction ``CompositionEntry``, recording provenance.

        A component reconstructed from a ratio or solvent-basis term carries that
        basis tag and source value (via ``provenance``); one converted from
        another total basis (mass fraction, molality) keeps that basis and its
        original value/unit.
        """
        ce = CompositionEntry(compoundID=cid, value=x)
        if provenance and cid in provenance:
            ce.sourceBasis, ce.sourceValue = provenance[cid]
        elif cid in entries and entries[cid][1] != "mole_fraction":
            ce.sourceBasis = entries[cid][1]
            ce.sourceValue = entries[cid][0]
            unit = entries[cid][2]
            if unit is not None and getattr(unit, "ucumCode", None) not in (None, "1"):
                ce.sourceUnit = unit
        return ce

    def _gather_ratio_terms(
        self,
        ratio_var: dict[int, "RawVariable"],
        ratio_con: list[RawConstraint],
        row_values: dict[int, float],
    ) -> list[tuple[str, float, str]]:
        """Collect ``(compoundID, value, kind)`` for this row's ratio terms."""
        terms: list[tuple[str, float, str]] = []
        for var_number, v in ratio_var.items():
            if var_number not in row_values:
                continue
            kind = vocab.composition_ratio_kind(v.type_string)
            cid = self._compound_ref(v.reg_num)
            if kind and cid:
                terms.append((cid, float(row_values[var_number]), kind))
        for c in ratio_con:
            kind = vocab.composition_ratio_kind(c.type_string)
            cid = self._compound_ref(c.reg_num)
            if kind and cid:
                terms.append((cid, float(c.value), kind))
        return terms

    def _mole_fractions_from_ratio_terms(
        self,
        components: list[str],
        known_mole: dict[str, float],
        ratio_terms: list[tuple[str, float, str]],
        solvent_ids: list[str],
        molar_masses: dict[str, Optional[float]],
    ) -> Optional[tuple[dict[str, float], set[str], str, float]]:
        """Reconstruct mole fractions from a single composition-defining ratio.

        Returns ``(mole_fractions, ratio_derived_ids, kind, ratio_value)`` or
        ``None`` when the pattern is unsupported/under-determined (the caller then
        falls back to the total-basis path). Mirrors the canonical FAIRFluids
        ``derive_mole_fractions_from_binary_solvent_ratio`` logic.
        """
        from fairfluids.core.composition import (
            complete_mole_fractions,
            mole_fractions_from_binary_solvent_amount_ratio,
            mole_fractions_from_solute_solvent_amount_ratios,
            mole_fractions_from_solute_solvent_mass_ratios,
        )

        if len(ratio_terms) != 1:
            return None  # multiple ratios: under-determined here
        ratio_cid, ratio_value, kind = ratio_terms[0]
        if ratio_cid not in components:
            return None

        if kind in ("binary_solvent_amount_ratio", "binary_solvent_mass_ratio"):
            others = [c for c in components if c != ratio_cid]
            non_mole = [c for c in others if c not in known_mole]
            # The ratio defines the binary *solvent* (ratio_cid + one partner).
            # The partner is the other <Solvent> member; any component carrying an
            # independently reported mole fraction is a diluent, not the partner.
            # (Selecting the partner by <Solvent> membership fixes ternary cases
            # with a non-water diluent, e.g. CO2 dissolved in an IL + methanol
            # solvent, where the old water-only heuristic mis-picked the diluent
            # as the partner and produced mole fractions > 1.)
            solvent_others = [c for c in solvent_ids if c in components and c != ratio_cid]
            if len(others) == 1:
                other = others[0]
            elif len(solvent_others) == 1:
                other = solvent_others[0]
            elif len(non_mole) == 1:
                # No usable <Solvent> membership: the partner is the solvent
                # without an independent fraction; measured components are diluents.
                other = non_mole[0]
            else:
                return None

            r = ratio_value
            if kind == "binary_solvent_mass_ratio":
                m_ratio = molar_masses.get(ratio_cid)
                m_other = molar_masses.get(other)
                if not m_ratio or not m_other:
                    return None  # need molar masses to convert mass→amount ratio
                r = ratio_value * m_other / m_ratio  # n_A/n_B = (m_A/m_B)·M_B/M_A

            pair = {ratio_cid, other}
            diluent = {c: known_mole[c] for c in known_mole if c not in pair}
            if len(diluent) > 1:
                return None
            dil_x = next(iter(diluent.values())) if diluent else None
            try:
                derived = mole_fractions_from_binary_solvent_amount_ratio(
                    r, ratio_cid, other, known_mole, diluent_mole_fraction=dil_x
                )
            except ValueError:
                return None
            if not derived:
                return None
            fracs = dict(known_mole)
            fracs.update(derived)
            fracs = complete_mole_fractions(components, fracs)
            return fracs, set(derived), kind, ratio_value

        if kind in ("solute_solvent_amount_ratio", "solute_solvent_mass_ratio"):
            solvents = [c for c in solvent_ids if c in components and c != ratio_cid]
            if not solvents and len(components) == 2:
                # binary system: the solvent is unambiguously the other component
                solvents = [c for c in components if c != ratio_cid]
            if len(solvents) != 1:
                return None
            solvent = solvents[0]
            if kind == "solute_solvent_amount_ratio":
                derived = mole_fractions_from_solute_solvent_amount_ratios(
                    {ratio_cid: ratio_value}, solvent, components
                )
            else:
                derived = mole_fractions_from_solute_solvent_mass_ratios(
                    {ratio_cid: ratio_value}, solvent, molar_masses, components
                )
            if not derived:
                return None
            return derived, {ratio_cid, solvent}, kind, ratio_value

        return None

    def _build_datapoints_for_rows(
        self,
        ds: RawDataset,
        rows: list[tuple[int, Any]],
        state_var_dim: dict[int, str],
        prop_dim: dict[int, str],
        series_id: str,
    ) -> list[DataPoint]:
        prop_by_num = {p.prop_number: p for p in ds.properties}
        datapoints: list[DataPoint] = []
        for i, nv in rows:
            input_values: list[DimensionValue] = []
            for vv in nv.variable_values:
                dim_id = state_var_dim.get(vv.var_number)  # composition excluded
                if dim_id is None:
                    continue
                input_values.append(
                    DimensionValue(
                        dimensionID=dim_id,
                        value=vv.value,
                        uncertainty=_uncertainty(vv.uncertainty),  # var: always std
                    )
                )

            output_values: list[DimensionValue] = []
            for pv in nv.property_values:
                dim_id = prop_dim.get(pv.prop_number)
                if dim_id is None:
                    continue
                output_values.append(
                    DimensionValue(
                        dimensionID=dim_id,
                        value=pv.value,
                        uncertainty=_uncertainty(
                            pv.uncertainty,
                            pv.uncertainty_kind,
                            _uncert_decl(prop_by_num.get(pv.prop_number), pv),
                        ),
                    )
                )

            if not input_values and not output_values:
                continue

            datapoints.append(
                DataPoint(
                    # Document-unique and Identifier-pattern valid (v3.3 D2):
                    # the old "<n>_dp_<i>" was series-local AND started with a
                    # digit, which the Identifier pattern forbids.
                    datapointID=f"{series_id}_p{i}",
                    inputValue=input_values,
                    outputValue=output_values,
                )
            )
        return datapoints

    # -- citation / document ----------------------------------------------

    def build_citation(self) -> Optional[Citation]:
        c = self.raw.citation
        authors: list[Author] = []
        for a in c.authors:
            authors.extend(_parse_authors(a))
        if not (c.title or self.doi or authors):
            return None
        return Citation(
            doi=self.doi,
            litType=vocab.lit_type_for(c.lit_type),
            title=c.title,
            author=authors,
            publicationYear=c.pub_year,
            pubName=c.pub_name,
            volume=c.volume,
            page=c.page,
        )

    def build(self) -> FAIRFluidsDocument:
        self.build_compounds()
        for ds in self.raw.datasets:
            self.build_dataset(ds)

        if self.comp_partial or self.comp_dropped or self.comp_scalar or self.comp_unsupported:
            logger.info(
                "composition summary: %d complete, %d incomplete-but-kept %s, "
                "%d kept scalar (non-fraction) %s, %d series dropped %s, "
                "%d datasets disregarded (out-of-scope composition) %s",
                self.comp_complete,
                sum(self.comp_partial.values()),
                dict(self.comp_partial),
                sum(self.comp_scalar.values()),
                dict(self.comp_scalar),
                sum(self.comp_dropped.values()),
                dict(self.comp_dropped),
                sum(self.comp_unsupported.values()),
                dict(self.comp_unsupported),
            )

        doc = FAIRFluidsDocument(
            documentID=self.doi or None,
            version=SCHEMA_VERSION,
            citation=self.build_citation(),
            curation=Curation(
                extractionMethod=ExtractionMethod.THERMOML_IMPORT,
                tool="FF2 thermoml ingest",
                date=date.today().isoformat(),
                reviewStatus=ReviewStatus.UNREVIEWED,
            ),
            compound=self.compounds,
            system=self.systems,
            stateSpace=self.state_spaces,
            method=self.methods,
            dataset=self.datasets,
        )
        self.report.composition_complete = self.comp_complete
        self.report.composition_partial = Counter(self.comp_partial)
        self.report.composition_scalar = Counter(self.comp_scalar)
        return doc


# ---------------------------------------------------------------------------
# QuantityKind value cleaning (see module docstring)
# ---------------------------------------------------------------------------

_QUANTITY_VALUE_FIXUP: dict[str, str] = {
    m.value: m.value.split("#")[0].strip() for m in QuantityKind if "#" in m.value
}


def _clean_enum_comments(obj: Any) -> Any:
    """Recursively replace ``QuantityKind`` values that carry inline comments."""
    if isinstance(obj, dict):
        return {k: _clean_enum_comments(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean_enum_comments(v) for v in obj]
    if isinstance(obj, str):
        return _QUANTITY_VALUE_FIXUP.get(obj, obj)
    return obj


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_document(
    raw: RawThermoML,
    *,
    fetch_from_pubchem: bool = False,
    resolve_nonequilibrium_composition: bool = False,
) -> FAIRFluidsDocument:
    """Build a :class:`FAIRFluidsDocument` (validated model) from parsed ThermoML.

    ``resolve_nonequilibrium_composition`` opts in to resolving out-of-scope
    process-state compositions ("Initial/Final … of solute") instead of
    disregarding them; off by default (the model targets equilibrium data).
    Use :func:`build_document_with_report` to also get what was dropped.
    """
    doc, _report = build_document_with_report(
        raw,
        fetch_from_pubchem=fetch_from_pubchem,
        resolve_nonequilibrium_composition=resolve_nonequilibrium_composition,
        validate=False,
    )
    return doc


def build_document_with_report(
    raw: RawThermoML,
    *,
    fetch_from_pubchem: bool = False,
    resolve_nonequilibrium_composition: bool = False,
    source_path: Any = None,
    validate: bool = True,
) -> tuple[FAIRFluidsDocument, IngestReport]:
    """Build the document and the :class:`~fairfluids.ingest.report.IngestReport`
    of what was written, kept partial or dropped — and, with *validate*, the
    validator's verdict on the result."""
    builder = _Builder(
        raw,
        fetch_from_pubchem=fetch_from_pubchem,
        resolve_nonequilibrium_composition=resolve_nonequilibrium_composition,
    )
    doc = builder.build()
    return finalize(doc, builder.report, source_path=source_path, validate=validate)


def build_document_dict(
    raw: RawThermoML,
    *,
    fetch_from_pubchem: bool = False,
    resolve_nonequilibrium_composition: bool = False,
) -> dict[str, Any]:
    """Build a JSON-LD-serialisable dict from parsed ThermoML."""
    doc = build_document(
        raw,
        fetch_from_pubchem=fetch_from_pubchem,
        resolve_nonequilibrium_composition=resolve_nonequilibrium_composition,
    )
    dumped = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    return _clean_enum_comments(dumped)
