"""MIDES profile — does a document report what MIDES requires?

MIDES (Minimum Information for DES Experiments) lists what makes a
deep-eutectic-solvent experiment repeatable and comparable, in three tiers:
**R** required, **R\\*** required when a condition applies, **Rec**
recommended. This module checks the items MIDES assigns to FAIRFluids (target
"FF"); enzyme and reaction metadata belong to EnzymeML/STRENDA and the
executable preparation protocol to XDL, so they are not checked here. The
method, temperature and atmosphere of the preparation are required all the
same: a linked protocol (DOI, XDL) adds detail and replaces none of them.

The schema keeps every MIDES field optional, because a ThermoML or literature
document cannot supply them. This profile is the opt-in gate for data that
claims MIDES compliance::

    from fairfluids.validation.mides import check_mides
    report = check_mides(doc)        # a validation Report
    report.ok()                      # no missing R / R* item

Every finding is an :class:`~fairfluids.validation.model.Issue` with code
``MIDxyz`` (x = MIDES section), severity ERROR for a missing R or R\\* item
and INFO for a missing Rec item, and ``context`` naming the tier, the MIDES
section and item. The profile assumes a document the semantic validator
accepts; unresolved references are skipped here, not reported twice.

As a rule, MIDES requires what only has to be written down; what needs an
additional measurement is recommended. The one exception is the water content,
measured once after preparation. Measuring it again at use is required only if
the solvent was stored open, and recommended for properties that depend on
water (its decision tree: not for density, pH and polarity). A sample that is
no longer one clear liquid is reported by its state.

Four facts have no field of their own in the schema. They are read from a
convention: the parameters ``calibration``, ``controlSample`` and
``replicates`` of a :class:`Method`, and the words for the vessel's closure in
``SampleStorage.container``.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from fairfluids.core.identity import is_water
from fairfluids.validation.index import as_dict
from fairfluids.validation.model import Issue, Report, Severity, json_pointer

#: Lot origins for which a supplier, product and lot number exist.
_SYNTHESIZED = {"synthesized_by_authors", "synthesized_by_others"}
#: Properties that water hardly changes (MIDES Figure 1): for these the water
#: content after preparation will do, if the vessel stayed closed.
_WATER_INSENSITIVE = {
    "density", "ph", "nile_red_polarity", "et30",
    "kamlet_taft_alpha", "kamlet_taft_beta", "kamlet_taft_pi_star",
}
_WATER_CONTENT = {"water_content_mass", "water_content_mole"}
#: States in which a sample is more than one phase.
_NOT_HOMOGENEOUS = {"biphasic_liquid", "suspension", "emulsion", "crystallized", "precipitated"}
#: How `container` says whether the vessel was closed. English and German.
#: "opened" is not "open": taking a sample is not open storage.
_OPEN = re.compile(r"\bopen\b|uncapped|without (a )?(cap|lid|closure)|\boffen|ohne (deckel|kappe)", re.I)
_CLOSED = re.compile(
    r"closed|\bcap(ped)?\b|\blid\b|seal|stopper|septum|crimp|"
    r"geschlossen|verschlossen|kappe|deckel|stopfen", re.I,
)
#: The fixed terms an observation uses. English and German.
_FIXED_TERMS = re.compile(
    r"clear|turbid|opaque|unchanged|no change|cryst|precipit|phase|colou?r|"
    r"klar|trüb|unverändert|keine veränderung|kristall|ausgefallen|niederschlag|farb", re.I,
)
#: Units of a storage duration below or at a day; any other unit is longer.
_DAYS = {"d": 1.0, "h": 1 / 24, "min": 1 / 1440, "s": 1 / 86400}
#: A preparation above this temperature counts as heated (MIDES 3.2: heating
#: can esterify choline chloride with acids, brown sugars, decompose urea).
_HEATED_K = 303.15


@dataclass(frozen=True)
class Item:
    """One MIDES checklist item this profile checks."""

    code: str
    tier: str  # "R", "R*", "Rec"
    section: str
    item: str


ITEMS: dict[str, Item] = {
    i.code: i
    for i in (
        Item("MID101", "R", "3.1", "Component identity: name, InChIKey, canonical SMILES"),
        Item("MID102", "Rec", "3.1", "PubChem CID, CAS number"),
        Item("MID103", "R", "3.1", "Supplier, product and lot number"),
        Item("MID104", "R", "3.1", "Purity and its basis (certificate or own analysis)"),
        Item("MID106", "Rec", "3.1", "Water content of each component before mixing"),
        Item("MID107", "Rec", "3.1", "Weighed mass per component, balance resolution"),
        Item("MID109", "R", "3.1", "Complete composition"),
        Item("MID201", "R", "3.2", "Preparation date and batch identifier"),
        Item("MID202", "R", "3.2", "Preparation method"),
        Item("MID204", "Rec", "3.2", "Identity check after preparation (if heated)"),
        Item("MID205", "R", "3.2", "Temperature and atmosphere of the preparation"),
        Item("MID301", "R", "3.3", "Water content after preparation, with method"),
        Item("MID302", "R*", "3.3", "Apparent pH: scale, electrode, calibration buffers (if pH is stated)"),
        Item("MID303", "R", "3.3", "Temperature and pressure of measurement"),
        Item("MID304", "R", "3.3", "Instrument and measurement principle"),
        Item("MID305", "R*", "3.3", "Scatter of the values (if measured more than once)"),
        Item("MID307", "Rec", "3.3", "Water activity, with method"),
        Item("MID308", "Rec", "3.3", "Calibration: reference standard"),
        Item("MID309", "R", "3.3", "Number and kind of replicates"),
        Item("MID310", "Rec", "3.3", "Individual readings, not only the mean"),
        Item("MID311", "Rec", "3.3", "Uncertainty: standard or expanded, coverage factor"),
        Item("MID312", "Rec", "3.3", "Control sample in every session"),
        Item("MID401", "R", "3.4", "Age at use"),
        Item("MID402", "Rec", "3.4", "Storage: light exposure"),
        Item("MID403", "R*", "3.4", "Water content re-measured at use (if stored open)"),
        Item("MID404", "Rec", "3.4", "Water content re-measured at use"),
        Item("MID405", "R", "3.4", "Appearance at use, in fixed terms; if not homogeneous, which part was measured"),
        Item("MID406", "R*", "3.4", "Storage: container and closure, temperature, atmosphere, changes (if stored)"),
        Item("MID601", "R*", "3.6", "Reuse: recovery method and recovered fraction (if reuse is claimed)"),
        Item("MID602", "R*", "3.6", "Reuse: identity check per cycle (if reuse is claimed)"),
    )
}

_SEVERITY = {"R": Severity.ERROR, "R*": Severity.ERROR, "Rec": Severity.INFO}


def check_mides(document: Any) -> Report:
    """Check *document* against the FAIRFluids part of MIDES."""
    # A lot mixed into several samples is checked with each; say it once.
    found: dict[tuple[str, str, str], Issue] = {}
    for issue in _Checker(as_dict(document)).run():
        found.setdefault((issue.code, issue.path, issue.message), issue)
    return Report(issues=list(found.values()))


# ---------------------------------------------------------------------------


def _q(value: Any) -> Optional[str]:
    """A quantity or enum value as stored (``"density"``), comments stripped."""
    if value is None:
        return None
    return str(getattr(value, "value", value)).split("#", 1)[0].strip()


def _kelvin(value: Optional[float], unit: Optional[dict]) -> Optional[float]:
    code = (unit or {}).get("ucumCode")
    if value is None or code is None:
        return None
    if code == "K":
        return value
    if code == "Cel":
        return value + 273.15
    return None


def _state(point: dict) -> tuple:
    """Where in state space a point lies; readings at one state are repeats."""
    return tuple(sorted((v.get("dimensionID"), v.get("value")) for v in point.get("inputValue") or []))


class _Checker:
    def __init__(self, doc: dict):
        self.doc = doc
        self.compounds = {c.get("compoundID"): c for c in doc.get("compound") or []}
        self.lots = {
            lot.get("lotID"): (c.get("compoundID"), lot)
            for c in doc.get("compound") or []
            for lot in c.get("lot") or []
        }
        self.samples = {s.get("sampleID"): (i, s) for i, s in enumerate(doc.get("sample") or [])}
        self.systems = {s.get("systemID"): s for s in doc.get("system") or []}
        self.spaces = {s.get("stateSpaceID"): s for s in doc.get("stateSpace") or []}
        self.methods = {m.get("methodID"): m for m in doc.get("method") or []}

    def miss(self, code: str, path: str, what: str, **context: Any) -> Issue:
        item = ITEMS[code]
        return Issue(
            code,
            _SEVERITY[item.tier],
            path,
            f"MIDES {item.section} ({item.tier}) {item.item}: {what}",
            {"tier": item.tier, "section": item.section, "item": item.item, **context},
        )

    # -- traversal ------------------------------------------------------------

    def run(self) -> Iterable[Issue]:
        yield from self.compound_identity()
        checked_samples: set[str] = set()
        of_sample: dict[str, list[tuple[dict, dict]]] = {}
        for di, ds in enumerate(self.doc.get("dataset") or []):
            system = self.systems.get(ds.get("systemID")) or {}
            members = [c.get("compoundID") for c in system.get("component") or []]
            space = self.spaces.get(ds.get("stateSpaceID")) or {}
            yield from self.measurement_context(di, ds, space)
            yield from self.water_activity(di, ds, space)
            for si, series in enumerate(ds.get("series") or []):
                path = json_pointer("dataset", di, "series", si)
                sid = series.get("sampleID")
                of_sample.setdefault(sid if sid in self.samples else path, []).append((series, space))
                yield from self.series(path, series, members, ds, space)
                sid = series.get("sampleID")
                if sid not in self.samples:
                    yield from self.no_sample(path, members)
                # The batch a recovered sample came from carries its lots.
                while sid in self.samples and sid not in checked_samples:
                    checked_samples.add(sid)
                    yield from self.sample(*self.samples[sid], members)
                    sid = self.samples[sid][1].get("derivedFrom")
        for key, series in of_sample.items():
            known = key in self.samples
            yield from self.water_once(json_pointer("sample", self.samples[key][0]) if known else key,
                                       key if known else None, series)

    # -- 3.1 compounds and lots ------------------------------------------------

    def compound_identity(self) -> Iterable[Issue]:
        for ci, c in enumerate(self.doc.get("compound") or []):
            path = json_pointer("compound", ci)
            missing = [f for f in ("commonName", "standardInChIKey", "smiles") if not c.get(f)]
            if missing:
                yield self.miss("MID101", path, f"{c.get('compoundID')!r} lacks {missing}",
                                missing=missing)
            rec = [f for f in ("pubChemID", "casNumber") if c.get(f) in (None, "")]
            if rec:
                yield self.miss("MID102", path, f"{c.get('compoundID')!r} lacks {rec}",
                                missing=rec)

    def lot_checks(self, lot_id: str, sample_path: str) -> Iterable[Issue]:
        cid, lot = self.lots[lot_id]
        ci = list(self.compounds).index(cid)
        li = [x.get("lotID") for x in self.compounds[cid].get("lot") or []].index(lot_id)
        path = json_pointer("compound", ci, "lot", li)
        ctx = {"lotID": lot_id, "sample": sample_path}
        if _q(lot.get("source")) not in _SYNTHESIZED:
            missing = [f for f in ("supplier", "productNumber", "lotNumber") if not lot.get(f)]
            if missing:
                yield self.miss("MID103", path, f"lot {lot_id!r} lacks {missing}",
                                missing=missing, **ctx)
        steps = lot.get("step") or []
        if not any(s.get("purity") is not None and s.get("analysisMethod") for s in steps):
            yield self.miss("MID104", path,
                            f"lot {lot_id!r} states no purity with the method it rests on "
                            "(an analysis, or 'Stated by supplier')", **ctx)
        if not any(
            s.get("waterMassPercent") is not None or s.get("waterMolePercent") is not None
            for s in steps
        ):
            yield self.miss("MID106", path, f"lot {lot_id!r} states no water content", **ctx)

    def no_lot(self, cid: str, path: str) -> Iterable[Issue]:
        """Every item a lot would have answered, for a compound without one."""
        for code in ("MID103", "MID104", "MID106"):
            yield self.miss(code, path, f"no lot of {cid!r} is named", compoundID=cid)
        yield self.miss("MID107", path, f"no lot of {cid!r} is named, so its weighed mass "
                        "cannot be", compoundID=cid)

    # -- 3.1 / 3.2 / 3.6 the sample ----------------------------------------------

    def no_sample(self, path: str, members: list[str]) -> Iterable[Issue]:
        """A series that names no sample leaves open all a sample would say."""
        for cid in members:
            if self._is_water(cid):
                continue
            lots = [lot.get("lotID") for lot in (self.compounds.get(cid) or {}).get("lot") or []]
            for lid in lots:
                yield from self.lot_checks(lid, path)
            if lots:
                yield self.miss("MID107", path, f"no sample says how much of {cid!r} was "
                                "weighed in", compoundID=cid)
            else:
                yield from self.no_lot(cid, path)
        for code in ("MID202", "MID205"):
            yield self.miss(code, path, "no sample says how it was prepared")

    def sample(self, index: int, sample: dict, members: list[str]) -> Iterable[Issue]:
        path = json_pointer("sample", index)
        prep = sample.get("preparation") or {}
        lots = prep.get("sourceLot") or []
        lot_compound = {self.lots[lid][0]: lid for lid in lots if lid in self.lots}

        for lid in lots:
            if lid in self.lots:
                yield from self.lot_checks(lid, path)

        weighed = {
            w.get("lotID"): w for w in prep.get("weighing") or []
            if w.get("mass") is not None and w.get("balanceResolution") is not None
        }
        # A sample recovered from another was not weighed together; its
        # composition is the measured one of its series (MID109).
        for cid in [] if sample.get("derivedFrom") else members:
            lid = lot_compound.get(cid)
            if lid is None and self._is_water(cid):
                continue  # residual water: measured at use (MID301), not weighed
            if lid is None:
                yield from self.no_lot(cid, path + json_pointer("preparation", "sourceLot"))
            elif lid not in weighed:
                yield self.miss("MID107", path + json_pointer("preparation", "weighing"),
                                f"lot {lid!r} has no weighed mass with balance resolution",
                                lotID=lid)

        if not sample.get("preparedAt"):
            yield self.miss("MID201", path, "no preparation date (preparedAt)")
        if not prep.get("method"):
            yield self.miss("MID202", path + json_pointer("preparation"), "no preparation method")
        stated = {"temperature": prep.get("temperature") is not None and prep.get("temperatureUnit"),
                  "atmosphere": prep.get("atmosphere")}
        missing = [f for f, ok in stated.items() if not ok]
        if missing:
            yield self.miss("MID205", path + json_pointer("preparation"),
                            f"the preparation lacks {missing}", missing=missing)
        heated = _kelvin(prep.get("temperature"), prep.get("temperatureUnit"))
        if heated is not None and heated > _HEATED_K and not self._identity_checked(sample):
            yield self.miss("MID204", path,
                            f"prepared at {heated:.2f} K without an identity check "
                            "(purityControl or a spectrum)", temperatureK=heated)

        if (sample.get("reuseCycle") or 0) > 0:
            missing = [
                f for f in ("derivedFrom", "recoveryMethod", "recoveredFraction")
                if sample.get(f) in (None, "")
            ]
            if missing:
                yield self.miss("MID601", path, f"reuse cycle {sample['reuseCycle']} lacks "
                                f"{missing}", missing=missing)
            if not self._identity_checked(sample):
                yield self.miss("MID602", path,
                                f"reuse cycle {sample['reuseCycle']} has no identity check")

    def _is_water(self, cid: str) -> bool:
        # Residual water is measured (Karl Fischer), not weighed; it needs a
        # weighed lot only when it was added on purpose.
        return is_water(self.compounds.get(cid) or {})

    @staticmethod
    def _identity_checked(sample: dict) -> bool:
        prep = sample.get("preparation") or {}
        return bool(prep.get("purityControl")) or any(
            _q(r.get("type")) == "spectral" for r in sample.get("externalReference") or []
        )

    # -- per series ---------------------------------------------------------------

    def series(self, path: str, series: dict, members: list[str], ds: dict, space: dict) -> Iterable[Issue]:
        if not series.get("sampleID"):
            yield self.miss("MID201", path, "the series names no sample (sampleID)")

        comps = [c.get("composition") for c in series.get("condition") or [] if c.get("composition")]
        yield from self.composition(path, series, comps, space)

        points = series.get("datapoint") or []
        phases = {_q(p) for p in [series.get("phase"), *(p.get("observedPhase") for p in points)] if p}
        storage = series.get("sampleStorage") or {}
        seen = storage.get("stabilityObservation")
        yield from self.appearance(path, phases, seen, points, comps, space)
        yield from self.water(path, series, storage, space)

        if storage.get("duration") is None or not storage.get("durationUnit"):
            yield self.miss("MID401", path + json_pointer("sampleStorage"), "no storage duration with its unit")
        required = {
            "container": storage.get("container"),
            "closure of the container (open, capped, sealed)": self._closure(storage),
            "temperature": storage.get("temperature") is not None and storage.get("temperatureUnit"),
            "atmosphere": storage.get("atmosphere"),
            # A state other than liquid is itself a change in fixed terms.
            "stabilityObservation": seen or phases - {"liquid"},
        }
        missing = [f for f, ok in required.items() if not ok]
        stored = self._stored(storage)
        if stored and missing:
            yield self.miss("MID406", path + json_pointer("sampleStorage"),
                            f"storage lacks {missing}", missing=missing)
        if seen and not _FIXED_TERMS.search(seen):
            yield self.miss("MID405", path + json_pointer("sampleStorage", "stabilityObservation"),
                            f"{seen!r} is not a fixed term (clear, turbid, crystallized, "
                            "precipitated, phase separation, colour change, unchanged)")
        if stored and not storage.get("lightExposure"):
            yield self.miss("MID402", path + json_pointer("sampleStorage"), "no light exposure")

        repeated = {d.get("dimensionID") for d in space.get("outputProperty") or []
                    if self._repeated(self._method_for(ds, d))}
        yield from self.scatter(path, points, repeated)

    def composition(self, path: str, series: dict, comps: list, space: dict) -> Iterable[Issue]:
        """The composition is stated in full. That stated fractions add up is the
        semantic validator's to check (CMP001); here it is that there are any, and
        that they are not declared incomplete."""
        prep = self.samples.get(series.get("sampleID"), (0, {}))[1].get("preparation") or {}
        stated = [*comps, *([prep["nominalComposition"]] if prep.get("nominalComposition") else [])]
        if any(_q(c.get("closure")) in (None, "complete") for c in stated):
            return
        fractions = {d.get("dimensionID") for d in space.get("inputParameter") or []
                     if (_q(d.get("quantity")) or "").endswith("_fraction")}
        if any(v.get("dimensionID") in fractions for p in series.get("datapoint") or []
               for v in p.get("inputValue") or []):
            return  # varied point by point (a titration)
        yield self.miss("MID109", path, f"the composition is incomplete ({_q(stated[0].get('closure'))})"
                        if stated else "neither the series nor its sample states a composition")

    def appearance(
        self, path: str, phases: set, seen: Optional[str], points: list, comps: list, space: dict
    ) -> Iterable[Issue]:
        if not phases:
            if not seen:
                yield self.miss("MID405", path, "no appearance at use (Series.phase or stabilityObservation)")
            return
        mixed = phases & _NOT_HOMOGENEOUS
        used = {v.get("dimensionID") for p in points for v in p.get("outputValue") or []}
        stated = any(c.get("phase") for c in comps) or any(
            d.get("phase") for d in space.get("outputProperty") or [] if d.get("dimensionID") in used
        )
        if mixed and used and not stated:
            yield self.miss("MID405", path, f"measured although {sorted(mixed)}, and nothing says which "
                            "part was measured (phase of the property or of the composition)")

    @staticmethod
    def _repeated(method: Optional[dict]) -> bool:
        """Whether a value of this method stands for several readings of one sample.
        Separate samples may each have their own series, so their values are not judged."""
        for p in (method or {}).get("parameter") or []:
            if p.get("name") == "replicates":
                return (p.get("numericValue") or 0) > 1 and "sample" not in (p.get("value") or "").lower()
        return False

    def scatter(self, path: str, points: list, repeated: set) -> Iterable[Issue]:
        """Scatter is required of values measured more than once (*repeated* names
        their dimensions), as an uncertainty or as the readings; a full uncertainty
        (of stated type) is recommended."""
        values = [(v, _state(p)) for p in points for v in p.get("outputValue") or []]
        readings = Counter((v.get("dimensionID"), at) for v, at in values)
        alone = untyped = 0
        for v, at in values:
            u = v.get("uncertainty") or {}
            kind = _q(u.get("type"))
            stated = any(u.get(k) is not None for k in ("value", "relativeValue", "upperValue"))
            alone += v.get("dimensionID") in repeated and not stated and readings[v.get("dimensionID"), at] < 2
            untyped += not stated or kind in (None, "standard_deviation") or (
                kind == "expanded_uncertainty" and u.get("coverageFactor") is None
            )
        if alone:
            yield self.miss("MID305", path, f"{alone} output value(s) measured more than once, with neither "
                            "an uncertainty nor the readings", count=alone)
        if untyped:
            yield self.miss("MID311", path, f"{untyped} output value(s) without a standard or expanded "
                            "uncertainty (with its coverage factor)", count=untyped)

    @staticmethod
    def _stored(storage: dict) -> bool:
        """False only where the duration says the sample was used on the day it was made."""
        days = _DAYS.get((storage.get("durationUnit") or {}).get("ucumCode"))
        duration = storage.get("duration")
        return duration is None or days is None or duration * days >= 1

    @staticmethod
    def _closure(storage: dict) -> Optional[str]:
        """"open" or "closed", or None where `container` does not say."""
        text = storage.get("container") or ""
        if _OPEN.search(text):
            return "open"
        return "closed" if _CLOSED.search(text) else None

    @staticmethod
    def _water_known(where: dict) -> bool:
        return where.get("waterContent") is not None and bool(
            where.get("waterContentUnit") and where.get("waterContentMethodID")
        )

    def water(self, path: str, series: dict, storage: dict, space: dict) -> Iterable[Issue]:
        quantity = {d.get("dimensionID"): _q(d.get("quantity")) for d in space.get("outputProperty") or []}
        measured = {quantity.get(v.get("dimensionID"))
                    for p in series.get("datapoint") or [] for v in p.get("outputValue") or []}
        measured -= _WATER_CONTENT  # its own value, which is the water content
        # Nothing but the state was reported, or the water content itself.
        # A sample of the same day has just had its water measured (MID301).
        if not measured or self._water_known(storage) or not self._stored(storage):
            return
        where, what = path + json_pointer("sampleStorage"), "no water content at use with its unit and method"
        if self._closure(storage) == "open":
            yield self.miss("MID403", where, what + ", although the sample was stored open")
        elif not measured <= _WATER_INSENSITIVE:
            yield self.miss("MID404", where, what)

    def water_once(self, path: str, sid: Optional[str], series: list[tuple[dict, dict]]) -> Iterable[Issue]:
        """Each sample's water content is known at least once: after preparation,
        or at one of its measurements. *series* are the sample's, with their spaces."""
        if sid in self.samples and self._water_known(self.samples[sid][1].get("preparation") or {}):
            return
        for s, space in series:
            dims = {d.get("dimensionID") for d in space.get("outputProperty") or []
                    if _q(d.get("quantity")) in _WATER_CONTENT}
            if self._water_known(s.get("sampleStorage") or {}) or any(
                v.get("dimensionID") in dims for p in s.get("datapoint") or [] for v in p.get("outputValue") or []
            ):
                return
        yield self.miss("MID301", path, "no water content with its unit and method")

    # -- per dataset: the measurement context --------------------------------------

    def water_activity(self, di: int, ds: dict, space: dict) -> Iterable[Issue]:
        """Samples water was added to need their water activity."""
        dims = {d.get("dimensionID") for d in space.get("outputProperty") or []
                if _q(d.get("quantity")) == "water_activity"}
        done: dict[str, bool] = {}
        for series in ds.get("series") or []:
            sid = series.get("sampleID")
            if sid in self.samples and self._water_added(self.samples[sid][1]):
                has = any(v.get("dimensionID") in dims for p in series.get("datapoint") or []
                          for v in p.get("outputValue") or [])
                done[sid] = done.get(sid, False) or has
        for sid, has in done.items():
            if not has and sid not in self._active_elsewhere(ds):
                yield self.miss("MID307", json_pointer("sample", self.samples[sid][0]),
                                "water was added, but no water activity is reported", sampleID=sid)

    def _active_elsewhere(self, here: dict) -> set:
        """Samples whose water activity another dataset of the document holds."""
        out = set()
        for ds in self.doc.get("dataset") or []:
            if ds is here:
                continue
            space = self.spaces.get(ds.get("stateSpaceID")) or {}
            dims = {d.get("dimensionID") for d in space.get("outputProperty") or []
                    if _q(d.get("quantity")) == "water_activity"}
            out |= {s.get("sampleID") for s in ds.get("series") or []
                    for p in s.get("datapoint") or [] for v in p.get("outputValue") or []
                    if v.get("dimensionID") in dims}
        return out

    def _water_added(self, sample: dict) -> bool:
        prep = sample.get("preparation") or {}
        nominal = (prep.get("nominalComposition") or {}).get("entry") or []
        lots = [self.lots[lid][0] for lid in prep.get("sourceLot") or [] if lid in self.lots]
        return any(self._is_water(cid) for cid in [*(e.get("compoundID") for e in nominal), *lots])

    def practice(self, path: str, ds: dict, dim: dict, method: Optional[dict]) -> Iterable[Issue]:
        """How a property was measured: calibration, control, replicates."""
        did, quantity = dim.get("dimensionID"), _q(dim.get("quantity"))
        params = {p.get("name"): p for p in (method or {}).get("parameter") or []}
        days, sets, deviation = set(), [], False
        for series in ds.get("series") or []:
            readings: dict[tuple, int] = {}
            for point in series.get("datapoint") or []:
                at = _state(point)
                for v in point.get("outputValue") or []:
                    if v.get("dimensionID") != did:
                        continue
                    readings[at] = readings.get(at, 0) + 1
                    deviation |= _q((v.get("uncertainty") or {}).get("type")) == "standard_deviation"
            if readings:
                sets.extend(readings.values())
                days.add((series.get("sampleStorage") or {}).get("duration"))
        if not sets:
            return

        if len(days - {None}) > 1:
            if not (params.get("controlSample") or {}).get("value"):
                yield self.miss("MID312", path, f"{quantity!r} is compared between days, but its method "
                                "states no control sample", dimensionID=did)
        if not (params.get("calibration") or {}).get("value"):
            yield self.miss("MID308", path, f"the method of {quantity!r} states no calibration", dimensionID=did)
        replicates = params.get("replicates") or {}
        number = replicates.get("numericValue")
        if number is None or not replicates.get("value"):
            yield self.miss("MID309", path, f"the method of {quantity!r} does not say how many readings a value "
                            "stands for, and whether of one sample or of several", dimensionID=did)
        if deviation or (number or 0) > max(sets):
            yield self.miss("MID310", path, f"{quantity!r} is given as a mean; its individual readings are missing",
                            dimensionID=did)

    def _method_for(self, ds: dict, dim: dict) -> Optional[dict]:
        return self.methods.get(dim.get("methodID") or ds.get("methodID"))

    def measurement_context(self, di: int, ds: dict, space: dict) -> Iterable[Issue]:
        path = json_pointer("dataset", di)
        # A quantity is stated when it has a value: held fixed in a condition,
        # or varied in the data points. A declared axis alone is not a value.
        axis_quantity = {
            d.get("dimensionID"): _q(d.get("quantity")) for d in space.get("inputParameter") or []
        }
        series = ds.get("series") or []
        fixed = {_q(c.get("quantity")) for s in series for c in s.get("condition") or []
                 if c.get("quantity") and c.get("value") is not None}
        varied = {axis_quantity.get(v.get("dimensionID")) for s in series
                  for p in s.get("datapoint") or [] for v in p.get("inputValue") or []}
        stated = fixed | varied
        missing = [q for q in ("temperature", "pressure") if q not in stated]
        if missing:
            yield self.miss("MID303", path, f"the measurement state lacks {missing}",
                            missing=missing)

        for dim in space.get("outputProperty") or []:
            quantity = _q(dim.get("quantity"))
            method = self._method_for(ds, dim)
            if not (method and method.get("name")):
                yield self.miss("MID304", path, f"{quantity!r} has no named method",
                                dimensionID=dim.get("dimensionID"))
            params = {p.get("name"): p for p in (method or {}).get("parameter") or []}
            yield from self.practice(path, ds, dim, method)
            if quantity == "ph":
                scale = (params.get("pHScale") or {}).get("value")
                if scale != "apparent" or not (method or {}).get("description"):
                    yield self.miss("MID302", path,
                                    "pH without pHScale 'apparent' and a description of electrode and buffers",
                                    dimensionID=dim.get("dimensionID"))
