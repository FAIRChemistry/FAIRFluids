"""The ThermoML → FAIRFluids → ThermoML round trip, with every loss classified.

T0 (the archived file) is ingested, the document exported (T1), and the two
files compared fact by fact by :mod:`.thermoml_diff` — which reads both with
its own code. This module only *classifies* what the comparison found, into
exactly one class per lost fact:

``a``  never read by the ingest (the parser does not touch the element)
``b``  read but dropped by the ingest (reason from the ``IngestReport`` where
       it gives one, else ``unreported``)
``c``  transformed beyond tolerance (still there, but different) — with the
       stage that changed it (``ingest`` or ``export``)
``d``  in the document but not exported
``e``  not representable in the FAIRFluids schema

Precedence: a fact with no place in the schema is ``e`` whether or not the
parser reads it (nothing the ingest could have done); a fact the schema could
hold but the parser never reads is ``a``; only facts that are read *and*
representable are attributed dynamically to ``b``/``c``/``d``. A value the
exporter had to write as an XSD placeholder (see ``ExportReport``) is never
credited as preserved, even when it happens to equal the original.

The static part — which ThermoML elements the parser reads and which have a
place in the schema — is :data:`ELEMENT_TABLE`, written from the parser's
source and the v3.3 specification. A test keeps it honest against the parser.
"""

from __future__ import annotations

import logging
import math
import time
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Optional, Union

from .thermoml import to_thermoml, validate
from .thermoml_diff import Outcome, diff, read

__all__ = ["ELEMENT_TABLE", "element_class", "classify", "roundtrip_file", "LOSS_CLASSES"]

LOSS_CLASSES = {
    "a": "never read by the ingest",
    "b": "read but dropped by the ingest",
    "c": "transformed beyond tolerance",
    "d": "in the document but not exported",
    "e": "not representable in the FF schema",
}

P = "PureOrMixtureData"
NV = f"{P}/NumValues"

#: ``(xpath pattern, parser reads it, FF schema has a place for it)``; first
#: match wins. Patterns are fnmatch over the normalised XPath of the fact.
ELEMENT_TABLE: tuple[tuple[str, bool, bool], ...] = (
    # --- citation ---
    ("Citation/sTitle", True, True),
    ("Citation/sDOI", True, True),
    ("Citation/sPubName", True, True),
    ("Citation/yrPubYr", True, True),
    ("Citation/sVol", True, True),
    ("Citation/sPage", True, True),
    ("Citation/eType", True, True),
    ("Citation/sAuthor", True, True),
    ("Citation/urlCit", False, True),  # Citation.url
    ("Citation/*", False, False),  # TRCRefID, abstract, keywords, dates, issue …
    # --- compounds ---
    ("Compound", True, True),
    ("Compound/sStandardInChIKey", True, True),
    ("Compound/sStandardInChI", True, True),
    ("Compound/sFormulaMolec", True, True),
    ("Compound/sCommonName#id", True, True),  # the first name (identity fact)
    ("Compound/sCommonName", False, False),  # further names: one commonName slot
    ("Compound/RegNum/nCASRNum", False, True),  # parser reads RegNum/sCASRegNum
    ("Compound/nPubChemID", False, True),  # parser reads nPubChemCID
    ("Compound/sIUPACName", False, True),
    ("Compound/sSmiles", False, True),
    ("Compound/ion/nCharge", False, True),
    # Lots and their purification stages (v3.4: Compound.lot / PurificationStep).
    # Digit counts have no slot: the exporter prints the shortest text, which
    # matches the stated digits for ~97 % of the corpus' purity values.
    ("Compound/Sample/purity/n*Digits", False, False),
    ("Compound/Sample/purity/nPurityMol", True, True),
    ("Compound/Sample/purity/nPurityMass", True, True),
    ("Compound/Sample/purity/nPurityVol", True, True),
    ("Compound/Sample/purity/nUnknownPerCent", True, True),
    ("Compound/Sample/purity/nWaterMassPerCent", True, True),
    ("Compound/Sample/purity/nWaterMolPerCent", True, True),
    ("Compound/Sample/purity/nHalideMassPerCent", True, True),
    ("Compound/Sample/purity/nHalideMolPerCent", True, True),
    ("Compound/Sample/purity/eAnalMeth", True, True),
    ("Compound/Sample/purity/sAnalMeth", True, True),
    ("Compound/Sample/purity/ePurifMethod", True, True),
    ("Compound/Sample/purity/sPurifMethod", True, True),
    ("Compound/Sample/eSource", True, True),  # ChemicalLot.source
    ("Compound/Sample/eStatus", True, True),  # ChemicalLot.status
    ("Compound/Sample/*", False, False),
    ("Compound/*", False, False),
    # --- datasets ---
    (P, True, True),
    (f"{P}/Component", True, True),
    # Which of a compound's lots a dataset used: Series.sampleID ->
    # Sample.preparation.sourceLot (v3.4).
    (f"{P}/Component/nSampleNm", True, True),
    (f"{P}/eExpPurpose", True, True),  # kept as DataSet.name
    (f"{P}/PhaseID/ePhase", False, True),  # Series.phase / DataPoint.observedPhase
    (f"{P}/PhaseID/*", False, False),
    (f"{P}/Equation/*", False, True),  # FittedModel
    (f"{P}/Solvent/*", True, True),  # (pre-4.0 layout) Component.role
    (f"{P}/*/Solvent/*", True, True),
    (f"{P}/Property/Property-MethodID/RegNum/nOrgNum", True, True),  # appliesTo
    (f"{P}/Variable/VariableID/RegNum/nOrgNum", True, True),
    (f"{P}/Constraint/ConstraintID/RegNum/nOrgNum", True, True),
    (f"{P}/Property/Property-MethodID/PropertyGroup/*/ePropName", True, True),
    (f"{P}/Property/Property-MethodID/PropertyGroup/*/eMethodName", True, True),
    (f"{P}/Property/Property-MethodID/PropertyGroup/*/sMethodName", True, True),
    (f"{P}/Property/Property-MethodID/PropertyGroup/*", False, True),  # Prediction …
    (f"{P}/Property/PropPhaseID/ePropPhase", True, True),
    (f"{P}/Property/PropPhaseID/*", False, False),
    (f"{P}/Property/ePresentation", False, False),
    (f"{P}/Property/eRefStateType", False, True),  # ReferenceState
    (f"{P}/Property/nRefTemp*", False, True),
    (f"{P}/Property/nRefPressure*", False, True),
    (f"{P}/Property/RefPhaseID/*", False, True),
    (f"{P}/Property/eStandardState", False, True),
    (f"{P}/Property/CombinedUncertainty/nCombUncertLevOfConfid", True, True),
    (f"{P}/Property/CombinedUncertainty/nCombCoverageFactor", False, True),
    (f"{P}/Property/CombinedUncertainty/eCombUncertEvalMethod", True, False),
    (f"{P}/Property/CombinedUncertainty/sCombUncertEvaluator", True, False),
    (f"{P}/Property/PropUncertainty/nUncertLevOfConfid", False, True),
    (f"{P}/Property/PropUncertainty/nCoverageFactor", False, True),
    (f"{P}/Property/*", False, False),
    (f"{P}/Variable/VariableID/VariableType/*", True, True),
    (f"{P}/Variable/VarPhaseID/eVarPhase", True, True),
    (f"{P}/Variable/VarUncertainty/nUncertLevOfConfid", False, True),
    (f"{P}/Variable/VarUncertainty/nCoverageFactor", False, True),
    (f"{P}/Variable/*", False, False),
    (f"{P}/Constraint/ConstraintID/ConstraintType/*", True, True),
    (f"{P}/Constraint/ConstraintPhaseID/eConstraintPhase", True, True),
    (f"{P}/Constraint/nConstraintValue", True, True),
    (f"{P}/Constraint/nConstrDigits", False, False),  # Condition has no reportedDigits
    (f"{P}/Constraint/ConstrUncertainty/*", False, True),  # Condition.uncertainty
    (f"{P}/Constraint/*", False, False),
    (f"{NV}/VariableValue/nVarValue", True, True),
    (f"{NV}/VariableValue/nVarDigits", False, True),  # DimensionValue.reportedDigits
    (f"{NV}/VariableValue/VarUncertainty/nStdUncertValue", True, True),
    (f"{NV}/VariableValue/VarUncertainty/nExpandUncertValue", False, True),
    (f"{NV}/VariableValue/*", False, False),
    (f"{NV}/PropertyValue/nPropValue", True, True),
    (f"{NV}/PropertyValue/nPropDigits", False, True),
    (f"{NV}/PropertyValue/PropLimit/*", False, True),  # DimensionValue.limitType
    (f"{NV}/PropertyValue/CombinedUncertainty/nCombStdUncertValue", True, True),
    (f"{NV}/PropertyValue/CombinedUncertainty/nCombExpandUncertValue", True, True),
    (f"{NV}/PropertyValue/CombinedUncertainty/Asym*", False, True),  # lower/upperValue
    (f"{NV}/PropertyValue/PropUncertainty/nStdUncertValue", True, True),
    (f"{NV}/PropertyValue/PropUncertainty/nExpandUncertValue", False, True),
    (f"{NV}/PropertyValue/PropUncertainty/Asym*", False, True),
    (f"{NV}/PropertyValue/*", False, False),  # repeatability, device spec, CurveDev
    (f"{P}/*", False, False),  # compiler, contributor, dates, auxiliary substances
    ("*", False, False),  # ReactionData and anything else
)


def element_class(xpath: str) -> tuple[bool, bool]:
    """``(read by the parser, representable in the schema)`` for an XPath."""
    for pattern, read_, slot in ELEMENT_TABLE:
        if fnmatchcase(xpath, pattern):
            return read_, slot
    return False, False


def _xpath_for(o: Outcome) -> str:
    if o.kind == "compound_id" and o.xpath == "Compound/sCommonName":
        return "Compound/sCommonName#id"
    return o.xpath


# ---------------------------------------------------------------------------
# Context for the dynamic classes
# ---------------------------------------------------------------------------


def _sig(v: float) -> float:
    return float(f"{v:.9g}")


class _DocIndex:
    """Every string and number the document holds — "is it in the document?".

    Keys in *skip* are not entered: a chemical lot's purity of 95 % says
    nothing about whether a dataset's level of confidence of 95 reached the
    document, so lots are indexed apart (:attr:`_Context.lots`).
    """

    def __init__(self, doc: Any, skip: tuple[str, ...] = ()):
        self.strings: set[str] = set()
        self.numbers: set[float] = set()
        self._skip = skip
        self._walk(doc)

    def _walk(self, obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k not in self._skip:
                    self._walk(v)
        elif isinstance(obj, list):
            for v in obj:
                self._walk(v)
        elif isinstance(obj, bool):
            return
        elif isinstance(obj, (int, float)):
            if math.isfinite(obj):
                self.numbers.add(_sig(float(obj)))
        elif isinstance(obj, str):
            self.strings.add(" ".join(obj.split()))

    def has(self, text: Optional[str]) -> bool:
        if text is None:
            return False
        try:
            v = float(text)
        except ValueError:
            return " ".join(text.split()) in self.strings
        return math.isfinite(v) and _sig(v) in self.numbers or text in self.strings


class _Context:
    def __init__(self, doc: dict, report: Any, export_report: Any):
        self.doc = _DocIndex(doc, skip=("lot",))
        self.lots = _DocIndex([c.get("lot") for c in doc.get("compound") or []])
        self.ds_drop = {d.source_dataset: d.reason for d in report.datasets_dropped}
        self.series_drop: dict[Any, Counter] = {}
        for d in report.series_dropped:
            self.series_drop.setdefault(d.source_dataset, Counter())[d.reason] += 1
        self.placeholders = list(export_report.placeholders)
        self.decl: dict[str, tuple[str, str]] = {}  # decl label -> class of the declaration
        # Solvent membership has a place (Component.role); is it ever written?
        self.solvent_role = any(
            c.get("role") == "solvent"
            for s in doc.get("system") or []
            for c in s.get("component") or []
        )
        self.zero_states: set[str] = set()  # composition states stated only as 0
        self.unc_kept: set[str] = set()  # value labels with a kept uncertainty

    def prepare(self, outcomes: list[Outcome]) -> None:
        """What classifying one outcome needs to know about its siblings."""
        values: dict[str, list[Optional[float]]] = {}
        for o in outcomes:
            if o.kind == "state_value" and o.t0 is not None:
                values.setdefault(o.key.split("#", 1)[0], []).append(_num(o.t0))
            elif o.kind == "value_unc" and o.status == "ok":
                self.unc_kept.add(o.key)
        self.zero_states = {
            label for label, vs in values.items()
            if vs and all(v == 0.0 for v in vs) and _is_composition(label)
        }

    def placeholder(self, xpath: str) -> bool:
        return any(fnmatchcase(xpath, p) for p in self.placeholders)


def _num(text: Optional[str]) -> Optional[float]:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


_COMPOSITION_WORDS = ("fraction", "molality", "molarity", "ratio", "concentration")


def _is_composition(label: str) -> bool:
    """Is the fact label ``ds3:Mole fraction[KEY]`` a composition term?"""
    name = label.split(":", 1)[-1].rsplit("[", 1)[0].lower()
    return any(w in name for w in _COMPOSITION_WORDS)


def _phase(name: Optional[str]) -> Any:
    from fairfluids.ingest.thermoml import vocab

    return vocab.phase_for(name)


def _quantity(name: Optional[str]) -> Any:
    if not name:
        return None
    from fairfluids.ingest.thermoml import vocab

    vlog = logging.getLogger(vocab.__name__)
    level = vlog.level
    vlog.setLevel(logging.ERROR)
    try:
        q = vocab.quantity_for(name)
        if q is None:
            q = (
                vocab.composition_ratio_kind(name)
                or vocab.composition_massbasis_kind(name)
                or vocab.nonequilibrium_composition_quantity(name)
            )
        return q
    finally:
        vlog.setLevel(level)


def classify(o: Outcome, ctx: _Context) -> Optional[tuple[str, str]]:
    """``(class, reason)`` of a lost fact; ``None`` for a preserved one or an extra."""
    if o.status == "extra":
        return None
    if o.status == "ok":
        if ctx.placeholder(o.xpath):
            return ("e", "xsd_placeholder")
        return None
    read_, slot = element_class(_xpath_for(o))
    if not slot:
        return ("e", "no_schema_slot")
    if not read_:
        return ("a", "not_read")

    if o.status == "changed":
        if o.kind in ("prop_phase", "state_phase"):
            p0, p1 = _phase(o.t0), _phase(o.t1)
            if p0 is not None and p0 == p1:
                return ("e", "vocabulary_many_to_one")
        if o.kind in ("property_name", "state_name"):
            q0, q1 = _quantity(o.t0), _quantity(o.t1)
            if q0 is not None and q0 == q1:
                return ("e", "vocabulary_many_to_one")
            return ("c", "renamed")
        if _num(o.t1) is not None:
            # A number the exporter wrote as the document holds it was
            # changed before the document; any other, by the export.
            return ("c", "ingest" if ctx.doc.has(o.t1) else "export")
        return ("c", "export" if ctx.doc.has(o.t0) else "ingest")

    # missing
    label = o.key.split("#", 1)[0]
    if (o.kind == "state" and label in ctx.zero_states) or (
        o.kind == "state_value" and _num(o.t0) == 0.0 and _is_composition(label)
    ):
        # A composition term stated as 0: the schema keeps no zero entry
        # (CompositionEntry.value > 0), nor the basis it was stated in.
        return ("e", "zero_fraction_not_stored")
    if o.kind == "value_unc" and o.key in ctx.unc_kept:
        # The value kept another of its uncertainties; the schema holds one.
        return ("e", "one_uncertainty_per_value")
    if o.note == "dataset_unaligned" and o.ds in ctx.ds_drop:
        return ("b", ctx.ds_drop[o.ds])
    if o.note == "row_unaligned" and o.ds in ctx.series_drop:
        return ("b", "+".join(sorted(ctx.series_drop[o.ds])))
    if o.kind in ("property", "state"):
        if _quantity(o.t0) is None:
            cls = ("e", "no_quantity_kind")
        elif ctx.doc.has(o.t0):
            cls = ("d", "export")
        else:
            cls = ("b", "unreported")
        ctx.decl[o.key] = cls
        return cls
    if o.kind in ("state_compound", "property_compound"):
        # The export writes every appliesTo the document holds: a compound
        # reference that did not come back was not kept by the ingest.
        return ("b", "compound_ref_not_kept")
    if o.kind == "solvent" or o.xpath.endswith("/Solvent/RegNum/nOrgNum"):
        # The value is a compound label, so "is it in the document" says
        # nothing; what matters is whether the role was stored at all.
        return ("d", "export") if ctx.solvent_role else ("b", "solvent_role_not_stored")
    if o.note in ("property_unaligned", "state_unaligned"):
        cls = ctx.decl.get(o.key.split("#", 1)[0])
        if cls is not None:
            return cls
    if o.kind in ("sample", "sample_link"):
        return ("d", "export") if ctx.lots.has(o.t0) else ("b", "unreported")
    if ctx.doc.has(o.t0):
        return ("d", "export")
    return ("b", "unreported")


# ---------------------------------------------------------------------------
# One file
# ---------------------------------------------------------------------------


def roundtrip_file(
    path: Union[str, Path], *, xsd: Union[str, Path, None] = None, examples: int = 1
) -> dict[str, Any]:
    """Run T0 → document → T1 for one file and return its JSON-able record."""
    from fairfluids.ingest.thermoml import ingest_thermoml

    path = str(path)
    rec: dict[str, Any] = {"path": path}
    t = time.perf_counter()
    try:
        doc, report = ingest_thermoml(path, validate=False)
    except Exception as exc:  # noqa: BLE001 — recorded, the run goes on
        rec["error"] = f"ingest: {type(exc).__name__}: {exc}"[:400]
        return rec
    data = doc.model_dump(mode="json", by_alias=True, exclude_none=True)
    try:
        xml, er = to_thermoml(data)
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"export: {type(exc).__name__}: {exc}"[:400]
        return rec
    rec["export"] = er.to_dict()
    rec["export"]["not_representable"] = _collapse(er.not_representable)
    if xsd is not None:
        errors = validate(xml, xsd)
        rec["valid"] = not errors
        if errors:
            rec["xsd_errors"] = errors[:10]
    rec["ingest"] = {
        "datasets_dropped": dict(Counter(d.reason for d in report.datasets_dropped)),
        "series_dropped": dict(Counter(d.reason for d in report.series_dropped)),
        "notes": dict(Counter(n.reason for n in report.notes)),
    }
    try:
        a, b = read(path), read(xml)
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"read: {type(exc).__name__}: {exc}"[:400]
        return rec
    outcomes = diff(a, b)
    ctx = _Context(data, report, er)
    ctx.prepare(outcomes)
    counts: Counter = Counter()
    ex: dict[str, list] = {}
    for o in outcomes:
        cls = classify(o, ctx)
        if o.status == "extra":
            status, c, reason = "extra", "-", "-"
        elif cls is None:
            status, c, reason = "kept", "-", "-"
        else:
            status, (c, reason) = "lost", cls
            if len(ex.setdefault(c, [])) < examples:
                ex[c].append([o.kind, o.xpath, o.key, o.t0, o.t1, reason])
        counts[(o.level, o.kind, o.xpath, status, c, reason, o.pclass)] += 1
    rec["counts"] = [list(k) + [n] for k, n in sorted(counts.items())]
    rec["examples"] = ex
    ca, cb = a["coverage"], b["coverage"]
    rec["coverage"] = {
        x: [ca.get(x, 0), cb.get(x, 0)] for x in sorted(set(ca) | set(cb)) if ca.get(x, 0) != cb.get(x, 0)
    }
    rec["n_elements"] = [sum(ca.values()), sum(cb.values())]
    rec["seconds"] = round(time.perf_counter() - t, 3)
    return rec


def _collapse(counter: Counter) -> dict[str, int]:
    """Not-representable document paths, collapsed to three segments."""
    out: Counter = Counter()
    for path, n in counter.items():
        out[".".join(path.split(".")[:3])] += n
    return dict(sorted(out.items()))


def loss_list(rec: dict[str, Any]) -> list[tuple]:
    """The record's lost facts as sorted ``(level, kind, xpath, class, reason, n)``."""
    out: Counter = Counter()
    for level, kind, xpath, status, c, reason, _pc, n in rec.get("counts", []):
        if status == "lost":
            out[(level, kind, xpath, c, reason)] += n
    return sorted(k + (n,) for k, n in out.items())
