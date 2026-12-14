"""
Layer 2 — Builder: ThermoML (raw) → new-schema ``FAIRFluidsDocument``.

Mapping strategy
----------------
ThermoML groups measurements into ``PureOrMixtureData`` blocks. Within a block,
*Constraints* are quantities held fixed across every row, *Variables* are
quantities that vary from row to row, and *Properties* are the measured
outputs. The new schema expresses the same shape as:

    PureOrMixtureData  ->  DataSet   (+ one System, StateSpace, Method)
      Constraints      ->  StateSpace.inputParameter  + Series.condition (fixed)
      Variables        ->  StateSpace.inputParameter  + DataPoint.inputValue
      Properties       ->  StateSpace.outputProperty + DataPoint.outputValue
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
from fairfluids.core.composition_resolver import (
    AMOUNT_PER_SOLUTION_MASS,
    AMOUNT_PER_SOLVENT_MASS,
    Dropped,
    MoleFractions,
    NoComposition,
    Phased,
    Sample,
    Scalars,
    Scope,
    Term,
    resolve_composition,
)
from fairfluids.core.identity import mint_identifier
from fairfluids.core.lib import (
    Author,
    ChemicalLot,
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
    Phase,
    Preparation,
    PurificationStep,
    QuantityKind,
    ReferenceState,
    ReviewStatus,
    Series,
    StateSpace,
    System,
    Uncertainty,
    UncertaintyType,
)
from fairfluids.core.lib import Sample as PhysicalSample
from fairfluids.core.quantity_rules import (
    default_reference_state,
    requires_reference_state,
)
from fairfluids.enrichment.formula import molar_mass_from_formula
from fairfluids.ingest.report import DatasetDrop, IngestReport, Note, SeriesDrop, finalize

from . import vocab
from .parser import (
    RawConstraint,
    RawDataset,
    RawProperty,
    RawThermoML,
    RawVariable,
)

logger = logging.getLogger(__name__)

from fairfluids.core.version import SCHEMA_VERSION  # noqa: E402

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
        # (org_num, nSampleNm) -> lotID, and the samples series were measured on
        self.lot_id_by_ref: dict[tuple[int, int], str] = {}
        self.samples: list[PhysicalSample] = []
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
                    lot=self._lots(rc, cid),
                )
            )

    def _lots(self, rc: Any, cid: str) -> list[ChemicalLot]:
        """``Compound/Sample`` -> ``ChemicalLot`` with its purification steps."""
        lots: list[ChemicalLot] = []
        for rs in rc.samples:
            lot_id = f"{cid}_lot_{rs.sample_num}"
            self.lot_id_by_ref[(rc.org_num, rs.sample_num)] = lot_id
            source = vocab.SAMPLE_SOURCE.get(rs.source) if rs.source else None
            status = vocab.SAMPLE_STATUS.get(rs.status) if rs.status else None
            if rs.source and source is None:
                logger.warning("unknown ThermoML eSource %r on %s", rs.source, lot_id)
            if rs.status and status is None:
                logger.warning("unknown ThermoML eStatus %r on %s", rs.status, lot_id)
            lots.append(
                ChemicalLot(
                    lotID=lot_id,
                    source=source,
                    status=status,
                    step=[_purification_step(i, p) for i, p in enumerate(rs.steps, 1)],
                )
            )
        return lots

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

    # ThermoML marks a dataset the authors measured themselves with this
    # purpose; every dataset of the NIST archive carries it.
    _OWN_WORK = "principal objective of the work"

    def _method_key(
        self, ds: RawDataset, p: RawProperty
    ) -> tuple[str, Optional[str]]:
        """``(MethodType value, name)`` of one property's method.

        The name is ThermoML's controlled ``eMethodName`` or, failing that, the
        free-text ``sMethodName``. A controlled name is a measurement method; a
        free-text one is typed by its keywords (``calculated``, ``correlation``
        …) and is otherwise measured too. A dataset the authors measured
        themselves is experimental even when no method is named; only then
        does the old ``literature`` fallback apply.
        """
        own = (ds.exp_purpose or "").strip().lower() == self._OWN_WORK
        default = MethodType.EXPERIMENTAL if own else MethodType.LITERATURE
        if p.method_enum:
            return MethodType.EXPERIMENTAL.value, p.method_enum
        if p.method_name:
            mtype = vocab.method_type_for(p.method_name) or MethodType.EXPERIMENTAL
            return mtype.value, p.method_name
        return default.value, None

    def _method_id(self, key: tuple[str, Optional[str]]) -> str:
        if key not in self.method_id_by_key:
            mid = f"method_{len(self.methods) + 1}"
            self.method_id_by_key[key] = mid
            self.methods.append(
                Method(methodID=mid, type=MethodType(key[0]), name=key[1])
            )
        return self.method_id_by_key[key]

    def _bind_methods(
        self,
        ds: RawDataset,
        output_dims: list[Dimension],
        prop_dim: dict[int, str],
    ) -> str:
        """The dataset's method; axes measured differently get their own.

        ThermoML names a method per property. The dataset takes the most
        common one (the first on a tie) and each output axis whose property
        used another gets ``Dimension.methodID`` — the spec's per-axis
        override. A property without a method gets a nameless one of its own
        rather than inheriting its neighbour's.
        """
        by_dim = {
            prop_dim[p.prop_number]: self._method_key(ds, p)
            for p in ds.properties
            if p.prop_number in prop_dim
        }
        # Every output axis comes from a property, so keys is never empty.
        keys = [by_dim[d.dimensionID] for d in output_dims if d.dimensionID in by_dim]
        default = max(keys, key=keys.count)
        for dim in output_dims:
            key = by_dim.get(dim.dimensionID)
            if key is not None and key != default:
                dim.methodID = self._method_id(key)
        return self._method_id(default)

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

        # The unit comes from the "Quantity, unit" string; a dimensionless
        # quantity named without one gets 1 (decided by the unit registry).
        unit = vocab.unit_for(source_term, quantity)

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
                inputParameter=input_dims + comp_dims,
                outputProperty=output_dims,
            )
        )
        self.datasets.append(
            DataSet(
                datasetID=ds_id,
                name=ds.exp_purpose or f"ThermoML dataset {ds.dataset_number}",
                systemID=self._system_for(ds),
                stateSpaceID=ss_id,
                methodID=self._bind_methods(ds, output_dims, prop_dim),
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
            unit = vocab.unit_for(c.type_string, quantity)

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
        phased = self._phase_resolved(comp_var, comp_con, ratio_var, ratio_con)

        # Group NumValues rows by their (rounded) composition vector.
        groups: "OrderedDict[tuple, list[tuple[int, Any]]]" = OrderedDict()
        for i, nv in enumerate(ds.num_values, 1):
            values = {vv.var_number: vv.value for vv in nv.variable_values}
            key = tuple(
                (n, round(values[n], 9)) if n in values else (n, None)
                for n in comp_numbers
            )
            groups.setdefault(key, []).append((i, nv))

        # ThermoML names a lot per dataset component (Component/nSampleNm) but
        # no mixture batch: every series is its own sample, mixed from those lots.
        lot_ids = [
            self.lot_id_by_ref[(c.org_num, c.sample_num)]
            for c in ds.components
            if c.sample_num is not None and (c.org_num, c.sample_num) in self.lot_id_by_ref
        ]

        series: list[Series] = []
        for si, rows in enumerate(groups.values(), 1):
            series_id = f"{ds_id}_series_{si}"
            comp_conditions = self._composition_condition(
                components, comp_var, comp_con, ratio_var, ratio_con,
                solvent_ids, rows[0][1], molar_masses, phased,
            )
            if comp_conditions is None:
                continue  # composition not resolvable to mole fractions — drop series
            datapoints = self._build_datapoints_for_rows(
                ds, rows, state_var_dim, prop_dim, series_id
            )
            if not datapoints:
                continue
            sample_id = None
            if lot_ids:
                sample_id = f"{series_id}_sample"
                self.samples.append(
                    PhysicalSample(
                        sampleID=sample_id,
                        preparation=Preparation(sourceLot=list(lot_ids)),
                    )
                )
            series.append(
                Series(
                    seriesID=series_id,
                    sampleID=sample_id,
                    condition=base_conditions + comp_conditions,
                    datapoint=datapoints,
                )
            )
        return series

    def _phase_resolved(
        self,
        comp_var: dict[int, "RawVariable"],
        comp_con: list[RawConstraint],
        ratio_var: dict[int, "RawVariable"],
        ratio_con: list[RawConstraint],
    ) -> bool:
        """Whether this dataset's composition is stated per phase.

        Yes when one compound's composition is stated in more than one phase —
        the liquid x and vapour y of a VLE set: then every term keeps its
        phase, and each phase becomes its own composition. Different compounds
        tagged with different phases are not evidence enough: over the corpus
        that is a compiler slip far more often than a mixed x/y specification
        (an ionic liquid "in the gas", a ``Solvent:`` fraction tagged with the
        output's phase; audit §7.14). Those terms stay one overall composition,
        and the report notes it. Decided once per dataset, for every row alike.
        """
        by_compound: dict[Any, set] = {}
        tagged: set = set()
        for x in (*comp_var.values(), *comp_con, *ratio_var.values(), *ratio_con):
            phase = vocab.phase_for(x.phase)
            if phase is None:
                continue
            tagged.add(phase)
            by_compound.setdefault(self._compound_ref(x.reg_num), set()).add(phase)
        if any(len(phases) > 1 for phases in by_compound.values()):
            return True
        if len(tagged) > 1:
            self.report.notes.append(Note(self._source_dataset, "phase_tags_merged"))
        return False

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
        phased: bool = False,
    ) -> Optional[list[Condition]]:
        """The Conditions that pin one series' composition — or ``None`` to drop it.

        ThermoML specifics end here: the row's composition terms become
        source-neutral :class:`~fairfluids.core.composition_resolver.Term`s, and
        :func:`~fairfluids.core.composition_resolver.resolve_composition`
        decides. This method only writes its answer as schema objects.
        """
        row_values = {vv.var_number: vv.value for vv in nv.variable_values}
        terms = self._composition_terms(
            comp_var, comp_con, ratio_var, ratio_con, row_values, phased
        )
        result = resolve_composition(
            terms, Sample(tuple(components), tuple(solvent_ids), molar_masses)
        )
        if isinstance(result, NoComposition):
            return []
        if isinstance(result, Dropped):
            self._record_comp_drop(result.reason, terms)
            return None
        if isinstance(result, Scalars):
            for kind in {t.kind for t in result.terms}:
                self.comp_scalar[kind] += 1
            return [
                Condition(
                    conditionID=f"cond_x_{t.compound}",
                    quantity=QuantityKind(t.kind),
                    appliesTo=t.compound,
                    value=t.value,
                    unit=t.unit,
                )
                for t in result.terms
            ]
        if isinstance(result, Phased):
            return [self._composition_object(part) for part in result.compositions]
        return [self._composition_object(result)]

    def _composition_object(self, result: MoleFractions) -> Condition:
        """One resolved composition as a ``Condition`` (overall, or of a phase)."""
        if result.closure is None:
            self.comp_complete += 1
        else:
            self.comp_partial[result.closure] += 1
        entries = []
        for cid, x in result.fractions.items():
            entry = CompositionEntry(compoundID=cid, value=x)
            source = result.sources.get(cid)
            if source is not None:
                entry.sourceBasis = source.basis
                entry.sourceValue = source.value
                if source.unit is not None:
                    entry.sourceUnit = source.unit
            entries.append(entry)
        return Condition(
            conditionID="composition" if result.phase is None else f"composition_{result.phase}",
            composition=Composition(
                type=CompositionType.MOLE_FRACTION,
                entry=entries,
                closure=CompositionClosure(result.closure) if result.closure else None,
                phase=Phase(result.phase) if result.phase is not None else None,
            ),
        )

    def _composition_terms(
        self,
        comp_var: dict[int, "RawVariable"],
        comp_con: list[RawConstraint],
        ratio_var: dict[int, "RawVariable"],
        ratio_con: list[RawConstraint],
        row_values: dict[int, float],
        phased: bool = False,
    ) -> list[Term]:
        """This row's composition, as stated, in the resolver's vocabulary."""

        def phase_of(raw: Optional[str]) -> Optional[str]:
            if not phased:
                return None
            phase = vocab.phase_for(raw)
            return phase.value if phase is not None else None

        terms: list[Term] = []
        for var_number, v in comp_var.items():
            if var_number in row_values:
                terms.extend(self._composition_term(
                    v.type_string, v.reg_num, row_values[var_number], phase_of(v.phase)))
        for c in comp_con:
            terms.extend(self._composition_term(c.type_string, c.reg_num, c.value, phase_of(c.phase)))
        for var_number, v in ratio_var.items():
            if var_number in row_values:
                kind = vocab.composition_ratio_kind(v.type_string)
                terms.append(Term(self._compound_ref(v.reg_num), float(row_values[var_number]),
                                  kind, phase=phase_of(v.phase)))
        for c in ratio_con:
            kind = vocab.composition_ratio_kind(c.type_string)
            terms.append(Term(self._compound_ref(c.reg_num), float(c.value), kind,
                              phase=phase_of(c.phase)))
        return terms

    def _composition_term(
        self, type_string: str, reg_num: Optional[int], value: float, phase: Optional[str] = None
    ) -> list[Term]:
        """One ThermoML composition term (``[]`` when it is no composition)."""
        compound = self._compound_ref(reg_num)
        massbasis = vocab.composition_massbasis_kind(type_string)
        if massbasis is not None:
            kind = (
                AMOUNT_PER_SOLUTION_MASS
                if massbasis == "solute_per_solution_mass"
                else AMOUNT_PER_SOLVENT_MASS
            )
            return [Term(compound, value, kind, phase=phase)]
        quantity = vocab.quantity_for(type_string)
        if quantity is None and self.resolve_nonequilibrium_composition:
            quantity = vocab.nonequilibrium_composition_quantity(type_string)
        if quantity is None:
            return []
        # ThermoML ``Solvent: X`` (eSolventComposition) is a share within the
        # solvent, never of the whole sample.
        in_solvent = type_string.strip().lower().startswith("solvent:")
        scope = Scope.SOLVENT if in_solvent else Scope.TOTAL
        solvent_term = in_solvent and (
            quantity in _FRACTION_QUANTITIES or quantity == QuantityKind.MOLALITY
        )
        unit = None if solvent_term or compound is None else vocab.unit_for(type_string, quantity)
        return [Term(compound, value, quantity.value, scope, unit, phase)]

    def _record_comp_drop(self, reason: str, terms: list[Term]) -> None:
        """Record a series dropped for a composition that cannot be resolved.

        The per-drop detail goes to DEBUG; ``build`` logs one INFO summary, and
        the IngestReport carries every drop with its reason.
        """
        self.comp_dropped[reason] += 1
        self.report.series_dropped.append(SeriesDrop(self._source_dataset, reason))
        logger.debug(
            "composition unresolvable to mole fractions (%s); dropping series. terms=%s",
            reason,
            [(t.compound, t.kind, t.scope.value, t.value) for t in terms],
        )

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
                tool="fairfluids.ingest.thermoml",
                date=date.today().isoformat(),
                reviewStatus=ReviewStatus.UNREVIEWED,
            ),
            compound=self.compounds,
            system=self.systems,
            sample=self.samples,
            stateSpace=self.state_spaces,
            method=self.methods,
            dataset=self.datasets,
        )
        self.report.composition_complete = self.comp_complete
        self.report.composition_partial = Counter(self.comp_partial)
        self.report.composition_scalar = Counter(self.comp_scalar)
        return doc


def _purification_step(index: int, raw: Any) -> PurificationStep:
    """One ``Sample/purity`` stage. ThermoML states at most one purity basis per
    stage (11 921-file corpus); should a file state two, mole wins over mass
    over volume over unstated (``nUnknownPerCent``) and the others are logged."""
    stated = [
        (v, basis)
        for v, basis in (
            (raw.purity_mol, CompositionType.MOLE_FRACTION),
            (raw.purity_mass, CompositionType.MASS_FRACTION),
            (raw.purity_vol, CompositionType.VOLUME_FRACTION),
            (raw.unknown_percent, None),
        )
        if v is not None
    ]
    if len(stated) > 1:
        logger.warning("purity stage states %d bases; keeping %s", len(stated), stated[0][1])
    purity, basis = stated[0] if stated else (None, None)
    return PurificationStep(
        step=raw.step if raw.step is not None else index,
        purificationMethod=list(raw.purif_methods),
        purity=purity,
        purityBasis=basis,
        waterMassPercent=raw.water_mass_percent,
        waterMolePercent=raw.water_mol_percent,
        halideMassPercent=raw.halide_mass_percent,
        halideMolePercent=raw.halide_mol_percent,
        analysisMethod=list(raw.anal_methods),
    )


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
