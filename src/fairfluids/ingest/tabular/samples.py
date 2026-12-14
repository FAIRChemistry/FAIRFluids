"""Samples, lots and storage of a table — the MIDES context of its series.

A lab table holds what was measured; what the solvent *was* is stated once
per batch (`samples`), per chemical lot (`compounds.<id>.lot`) and per storage
(`storage`), and the rows only say which batch they were measured on (a
`sample` column). This module turns those parts of a :class:`TableSpec` into
the schema's ``Sample``, ``ChemicalLot`` and ``SampleStorage`` and links them
to the series the engine built.

Rules, so that a document says no more than the table did:

- Each series stands on one sample in one state of storage. Rows on different
  samples, or on one sample stored differently (longer, in another vessel), are
  different series. On everything else — the water content, the preparation —
  the rows of a series must agree: taking the first row would bury a mistake.
- Several series may stand on one sample (one batch, measured at several
  ages or in several tables). What the table says about that sample must then
  agree across them.
- A sample's lots default to the only lot of each compound of its series'
  composition. A compound with several lots must be named in `sourceLot`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

import pandas as pd

from fairfluids.core.identity import IDENTIFIER_PATTERN
from fairfluids.core.lib import (
    ChemicalLot,
    ComponentRole,
    CompositionType,
    ExternalReference,
    KeyValue,
    LotSource,
    LotStatus,
    Method,
    MethodType,
    Preparation,
    PurificationStep,
    SampleStorage,
    Series,
    UnitDefinition,
    Weighing,
)
from fairfluids.core.lib import Sample as PhysicalSample

from .spec import STORAGE_FIELDS, ColumnSpec


def _error(message: str) -> Exception:
    from .engine import TabularIngestError

    return TabularIngestError(message)


def _unit(code: Optional[str]) -> Optional[UnitDefinition]:
    return UnitDefinition(ucumCode=code) if code else None


def _enum(cls: Any, value: Optional[str], where: str) -> Any:
    if value is None:
        return None
    try:
        return cls(value)
    except ValueError as exc:
        raise _error(
            f"{where}: {value!r} is not one of {sorted(m.value for m in cls)}"
        ) from exc


# ---------------------------------------------------------------------------
# Compounds: lots and roles; further methods
# ---------------------------------------------------------------------------


def lots_of(spec: Any) -> dict[str, list[ChemicalLot]]:
    """compoundID -> its ChemicalLots, built from `compounds.<id>.lot`."""
    out: dict[str, list[ChemicalLot]] = {}
    for cid, c in spec.compounds.items():
        ids = spec.lot_ids()[cid]
        out[cid] = [
            ChemicalLot(
                lotID=lid,
                source=_enum(LotSource, lot.source, f"lot {lid!r} source"),
                status=_enum(LotStatus, lot.status, f"lot {lid!r} status"),
                supplier=lot.supplier,
                productNumber=lot.productNumber,
                lotNumber=lot.lotNumber,
                step=[
                    PurificationStep(
                        step=s.step if s.step is not None else n,
                        purificationMethod=list(s.purificationMethod),
                        purity=s.purity,
                        purityBasis=CompositionType(s.purityBasis) if s.purityBasis else None,
                        waterMassPercent=s.waterMassPercent,
                        waterMolePercent=s.waterMolePercent,
                        halideMassPercent=s.halideMassPercent,
                        halideMolePercent=s.halideMolePercent,
                        analysisMethod=list(s.analysisMethod),
                    )
                    for n, s in enumerate(lot.step, 1)
                ],
                externalReference=_references(lot.externalReference, f"lot {lid!r}"),
            )
            for lid, lot in zip(ids, c.lot, strict=True)
        ]
    return out


def _references(refs: list[dict[str, str]], where: str) -> list[ExternalReference]:
    try:
        return [ExternalReference(**r) for r in refs]
    except (TypeError, ValueError) as exc:
        raise _error(f"{where}: invalid externalReference ({exc})") from exc


def role_of(spec: Any, cid: str) -> Optional[ComponentRole]:
    c = spec.compounds.get(cid)
    return _enum(ComponentRole, c.role if c else None, f"compound {cid!r} role")


def method_from(method_id: str, m: Any) -> Method:
    return Method(
        methodID=method_id,
        type=MethodType(m.type),
        name=m.name,
        description=m.description,
        software=m.software,
        parameter=[
            KeyValue(name=p.name, value=p.value, numericValue=p.numericValue, unit=_unit(p.unit))
            for p in m.parameter
        ],
    )


def further_methods(spec: Any) -> list[Method]:
    return [method_from(key, m) for key, m in spec.methods.items()]


# ---------------------------------------------------------------------------
# Per series: which sample, and how it was stored
# ---------------------------------------------------------------------------


def _agreed(chunk: pd.DataFrame, col: str, what: str) -> Optional[str]:
    """The one value a series' rows give in *col*, or None when all are blank."""
    values = {
        str(v).strip()
        for v in chunk[col].tolist()
        if v is not None and str(v).strip() and not (isinstance(v, float) and math.isnan(v))
    }
    if len(values) > 1:
        raise _error(
            f"column {col!r} states {what}, but its rows disagree within one series "
            f"({sorted(values)}). Rows measured on different samples are different "
            "series — add the column to `series.key`."
        )
    return values.pop() if values else None


def sample_ref(chunk: pd.DataFrame, spec: Any) -> Optional[str]:
    cols = list(spec.by_role("sample"))
    if not cols:
        return None
    ref = _agreed(chunk, cols[0], "the sample it was measured on")
    if ref is not None:
        if ref.endswith(".0") and ref[:-2].isdigit():
            ref = ref[:-2]  # a batch number read as a float
        if not IDENTIFIER_PATTERN.match(ref):
            raise _error(
                f"column {cols[0]!r}: {ref!r} is not a valid sampleID (lowercase, "
                "starting with a letter, e.g. 'batch_1')"
            )
    return ref


#: The storage fields that tell states of one sample apart, in the order they
#: are applied: age first, so that "open" and "closed" are compared at one age.
#: Water content and observations are what storage *did*, not what it was.
_STORAGE_STATE = ("duration", "container", "atmosphere", "temperature", "lightExposure")


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or not str(value).strip()


def split_by_storage(
    df: pd.DataFrame, spec: Any, group_cols: list[str]
) -> tuple[pd.DataFrame, list[str]]:
    """The `storage` columns that split *group_cols*' groups into states, and
    the table with their blanks filled where only one state is stated.

    A blank next to several stated states is an error: which one the row
    belongs to is not for the ingest to guess.
    """
    order = {name: i for i, name in enumerate(_STORAGE_STATE)}
    candidates = sorted(
        (c for c, s in spec.storage_columns.items()
         if s.field in order and c in df.columns and c not in group_cols),
        key=lambda c: order[spec.columns[c].field],
    )
    out, splitting = df, []
    for col in candidates:
        keys = [*group_cols, *splitting]
        chunks = [c for _, c in out.groupby(keys, dropna=False, sort=False)] if keys else [out]
        fill: dict[Any, Any] = {}
        splits = False
        for chunk in chunks:
            blank = [i for i, v in chunk[col].items() if _blank(v)]
            stated = list(dict.fromkeys(v for v in chunk[col] if not _blank(v)))
            if len(stated) > 1:
                splits = True
                if blank:
                    raise _error(
                        f"column {col!r} tells the storage states {stated} of one sample "
                        f"apart, but is blank in row(s) {[int(i) + 2 for i in blank]}"
                    )
            elif stated:
                fill.update(dict.fromkeys(blank, stated[0]))
        if splits:
            if fill:
                out = out.copy()
                out[col] = [fill.get(i, v) for i, v in out[col].items()]
            splitting.append(col)
    return out, splitting


def notes_an_observation(chunk: pd.DataFrame, spec: Any) -> bool:
    """Whether the rows themselves (not a table-wide default) say what was seen."""
    return any(
        s.field == "stabilityObservation" and not all(_blank(v) for v in chunk[col])
        for col, s in spec.storage_columns.items()
    )


def storage_for(chunk: pd.DataFrame, spec: Any, method_ids: dict[str, str]) -> Optional[SampleStorage]:
    """The SampleStorage of one series: `storage` defaults, overridden by the
    series' `storage` columns."""
    fields: dict[str, Any] = {}
    base = spec.storage
    if base is not None:
        for name in STORAGE_FIELDS:
            value = getattr(base, name)
            if value is not None:
                fields[name] = value
                if STORAGE_FIELDS[name]:
                    fields[f"{name}Unit"] = _unit(getattr(base, f"{name}Unit"))
        if base.waterContentMethod:
            fields["waterContentMethodID"] = method_ids[base.waterContentMethod]
    for col, s in spec.storage_columns.items():
        raw = _agreed(chunk, col, f"the sample's storage ({s.field})")
        if raw is None:
            continue
        if STORAGE_FIELDS[s.field]:
            try:
                fields[s.field] = float(raw.replace(",", ".") if raw.count(",") == 1 else raw)
            except ValueError as exc:
                raise _error(f"column {col!r}: {raw!r} is not a number") from exc
            fields[f"{s.field}Unit"] = _unit(s.unit)
        else:
            fields[s.field] = raw
    return SampleStorage(**fields) if fields else None


# ---------------------------------------------------------------------------
# Linking series to samples
# ---------------------------------------------------------------------------


@dataclass
class SeriesSample:
    """What the engine learned about one series' sample while building it."""

    series: Series
    ref: Optional[str]
    preparation: Optional[Preparation]  # from `preparation` columns
    index: int  # 1-based series number, for generated IDs
    members: list[str] = field(default_factory=list)


def _members(series: Series) -> list[str]:
    for cond in series.condition:
        if cond.composition is not None:
            return [e.compoundID for e in cond.composition.entry]
    return []


def _preparation(spec: Any, sid: str, members: list[str], method_ids: dict[str, str],
                 from_columns: Optional[Preparation]) -> Optional[Preparation]:
    s = spec.samples.get(sid)
    p = s.preparation if s else None
    lot_ids = spec.lot_ids()
    fields: dict[str, Any] = {}
    if p is not None:
        for name in ("method", "description", "atmosphere", "dryingProcedure", "purityControl"):
            if getattr(p, name) is not None:
                fields[name] = getattr(p, name)
        for name in ("temperature", "waterContent"):
            if getattr(p, name) is not None:
                fields[name] = getattr(p, name)
                fields[f"{name}Unit"] = _unit(getattr(p, f"{name}Unit"))
        if p.waterContentMethod:
            fields["waterContentMethodID"] = method_ids[p.waterContentMethod]
        if p.nominalComposition:
            from .engine import nominal_composition

            fields["nominalComposition"] = nominal_composition(p.nominalComposition, spec, sid)
    if from_columns is not None:
        fields.update(from_columns.model_dump(exclude_none=True, exclude_defaults=True,
                                              exclude={"ld_id", "ld_type", "ld_context"}))

    # Lots: as stated, or the only lot of each compound the sample contains.
    source = list(p.sourceLot) if p is not None and p.sourceLot else []
    if not source:
        # The compounds of the series' composition; for a sample no series
        # stands on (the parent of a recovered one), the compounds weighed in.
        for cid in members or (list(p.weighing) if p is not None else []):
            ids = lot_ids.get(cid) or []
            if len(ids) > 1:
                raise _error(
                    f"sample {sid!r}: compound {cid!r} has several lots {ids}; "
                    "name the one used in `samples.{sid}.preparation.sourceLot`"
                )
            source.extend(ids)
    if source:
        fields["sourceLot"] = source
    lot_of = {cid: lid for cid, ids in lot_ids.items() for lid in ids if lid in source}
    if p is not None and p.weighing:
        weighing = []
        for cid, w in p.weighing.items():
            lid = w.lot or lot_of.get(cid)
            if lid is None:
                raise _error(f"sample {sid!r} weighs {cid!r}, but no lot of it is in sourceLot")
            weighing.append(Weighing(lotID=lid, mass=w.mass, massUnit=_unit(w.unit),
                                     balanceResolution=w.balanceResolution))
        fields["weighing"] = weighing
    return Preparation(**fields) if fields else None


def _content(model: Any) -> Any:
    """A model's fields without the JSON-LD keys, which differ per instance."""
    def strip(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: strip(v) for k, v in obj.items() if not k.startswith(("ld_", "@"))}
        if isinstance(obj, list):
            return [strip(v) for v in obj]
        return obj
    return strip(model.model_dump(mode="json", exclude_none=True))


def attach(links: list[SeriesSample], spec: Any, method_ids: dict[str, str]) -> list[PhysicalSample]:
    """Set every series' ``sampleID`` and return the document's samples."""
    has_column = bool(spec.by_role("sample"))
    if spec.samples and not has_column and len(links) > 1:
        raise _error(
            "the mapping describes samples, but no column says which sample each "
            "row was measured on — add a column with role='sample'"
        )
    built: dict[str, PhysicalSample] = {}
    for link in links:
        link.members = _members(link.series)
        sid = link.ref
        if sid is None and spec.samples and not has_column:
            sid = next(iter(spec.samples))  # one series, one described sample
        if sid is None and link.preparation is None:
            continue
        sid = sid or f"series_{link.index}_sample"
        prep = _preparation(spec, sid, link.members, method_ids, link.preparation)
        s = spec.samples.get(sid)
        sample = PhysicalSample(
            sampleID=sid,
            description=s.description if s else None,
            preparedAt=s.preparedAt if s else None,
            derivedFrom=s.derivedFrom if s else None,
            reuseCycle=s.reuseCycle if s else None,
            recoveryMethod=s.recoveryMethod if s else None,
            recoveredFraction=s.recoveredFraction if s else None,
            preparation=prep,
            externalReference=_references(s.externalReference, f"sample {sid!r}") if s else [],
        )
        if sid in built and _content(built[sid]) != _content(sample):
            raise _error(
                f"series {link.series.seriesID!r} and an earlier series both stand on "
                f"sample {sid!r}, but the table describes it differently for each"
            )
        built.setdefault(sid, sample)
        link.series.sampleID = sid

    # A sample a used one was recovered from belongs in the document too.
    for sid, s in spec.samples.items():
        if sid not in built and any(b.derivedFrom == sid for b in built.values()):
            built[sid] = PhysicalSample(
                sampleID=sid, description=s.description, preparedAt=s.preparedAt,
                derivedFrom=s.derivedFrom, reuseCycle=s.reuseCycle,
                recoveryMethod=s.recoveryMethod, recoveredFraction=s.recoveredFraction,
                preparation=_preparation(spec, sid, [], method_ids, None),
                externalReference=_references(s.externalReference, f"sample {sid!r}"),
            )
    return list(built.values())


def is_column(spec: ColumnSpec) -> bool:
    """Roles this module reads, so the engine does not treat them as data."""
    return spec.role in ("sample", "storage")
