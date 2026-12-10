"""MIDES profile — does a document report what MIDES requires?

MIDES (Minimum Information for DES Experiments) lists what makes a
deep-eutectic-solvent experiment repeatable and comparable, in three tiers:
**R** required, **R\\*** required when a condition applies, **Rec**
recommended. This module checks the items MIDES assigns to FAIRFluids (target
"FF"); enzyme and reaction metadata belong to EnzymeML/STRENDA and the
executable preparation protocol to XDL, so they are not checked here — only
that the preparation is stated or linked.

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
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from fairfluids.validation.index import as_dict
from fairfluids.validation.model import Issue, Report, Severity, json_pointer

#: Lot origins for which a supplier, product and lot number exist.
_SYNTHESIZED = {"synthesized_by_authors", "synthesized_by_others"}
#: Residual water is measured (Karl Fischer), not weighed; it needs a weighed
#: lot only when it was added on purpose, i.e. when a lot of it is named.
_WATER_INCHIKEY = "XLYOFNOQVPJJNP-UHFFFAOYSA-N"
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
        Item("MID105", "R", "3.1", "Pre-treatment of components"),
        Item("MID106", "Rec", "3.1", "Water content of each component before mixing"),
        Item("MID107", "R", "3.1", "Weighed mass per component, balance resolution"),
        Item("MID108", "R", "3.1", "Composition as mole fractions including water, with uncertainty"),
        Item("MID201", "R", "3.2", "Preparation date and batch identifier"),
        Item("MID202", "R", "3.2", "Preparation method (stated, or linked as XDL)"),
        Item("MID203", "R", "3.2", "Appearance at use temperature"),
        Item("MID204", "R*", "3.2", "Identity check after preparation (if heated)"),
        Item("MID301", "R", "3.3", "Water content at time of use, with method"),
        Item("MID302", "R*", "3.3", "Apparent pH: scale, electrode, calibration (if pH is stated)"),
        Item("MID303", "R", "3.3", "Temperature and pressure of measurement"),
        Item("MID304", "R", "3.3", "Instrument and measurement principle"),
        Item("MID305", "R", "3.3", "Uncertainty: standard or expanded, coverage factor"),
        Item("MID306", "Rec", "3.3", "Viscosity: shear rate"),
        Item("MID401", "R", "3.4", "Storage: time to use, container, temperature, atmosphere, observed changes"),
        Item("MID402", "Rec", "3.4", "Storage: light exposure"),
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
        for di, ds in enumerate(self.doc.get("dataset") or []):
            system = self.systems.get(ds.get("systemID")) or {}
            members = [c.get("compoundID") for c in system.get("component") or []]
            space = self.spaces.get(ds.get("stateSpaceID")) or {}
            yield from self.measurement_context(di, ds, space)
            for si, series in enumerate(ds.get("series") or []):
                path = json_pointer("dataset", di, "series", si)
                yield from self.series(path, series, members, space)
                sid = series.get("sampleID")
                if sid not in self.samples:
                    yield from self.no_sample(path, members)
                # The batch a recovered sample came from carries its lots.
                while sid in self.samples and sid not in checked_samples:
                    checked_samples.add(sid)
                    yield from self.sample(*self.samples[sid], members)
                    sid = self.samples[sid][1].get("derivedFrom")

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

    def lot_checks(self, lot_id: str, sample_path: str, prep: dict) -> Iterable[Issue]:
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
        if not any(s.get("purificationMethod") for s in steps) and not prep.get("dryingProcedure"):
            yield self.miss("MID105", path, f"lot {lot_id!r} states no pre-treatment, and the "
                            "preparation no drying procedure", **ctx)
        if not any(
            s.get("waterMassPercent") is not None or s.get("waterMolePercent") is not None
            for s in steps
        ):
            yield self.miss("MID106", path, f"lot {lot_id!r} states no water content", **ctx)

    def no_lot(self, cid: str, path: str) -> Iterable[Issue]:
        """Every item a lot would have answered, for a compound without one."""
        for code in ("MID103", "MID104", "MID105", "MID106"):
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
                yield from self.lot_checks(lid, path, {})
            if lots:
                yield self.miss("MID107", path, f"no sample says how much of {cid!r} was "
                                "weighed in", compoundID=cid)
            else:
                yield from self.no_lot(cid, path)
        yield self.miss("MID202", path, "no sample says how it was prepared")

    def sample(self, index: int, sample: dict, members: list[str]) -> Iterable[Issue]:
        path = json_pointer("sample", index)
        prep = sample.get("preparation") or {}
        lots = prep.get("sourceLot") or []
        lot_compound = {self.lots[lid][0]: lid for lid in lots if lid in self.lots}

        for lid in lots:
            if lid in self.lots:
                yield from self.lot_checks(lid, path, prep)

        weighed = {
            w.get("lotID"): w for w in prep.get("weighing") or []
            if w.get("mass") is not None and w.get("balanceResolution") is not None
        }
        # A sample recovered from another was not weighed together; its
        # composition is the measured one of its series (MID108).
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
        if not (prep.get("method") or self._xdl(sample) or self._xdl(prep)):
            yield self.miss("MID202", path + json_pointer("preparation"),
                            "no preparation method and no XDL protocol linked")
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
        return (self.compounds.get(cid) or {}).get("standardInChIKey") == _WATER_INCHIKEY

    @staticmethod
    def _xdl(obj: dict) -> bool:
        return any(_q(r.get("type")) == "xdl" for r in obj.get("externalReference") or [])

    @staticmethod
    def _identity_checked(sample: dict) -> bool:
        prep = sample.get("preparation") or {}
        return bool(prep.get("purityControl")) or any(
            _q(r.get("type")) == "spectral" for r in sample.get("externalReference") or []
        )

    # -- per series ---------------------------------------------------------------

    def series(self, path: str, series: dict, members: list[str], space: dict) -> Iterable[Issue]:
        if not series.get("sampleID"):
            yield self.miss("MID201", path, "the series names no sample (sampleID)")

        comps = [c.get("composition") for c in series.get("condition") or [] if c.get("composition")]
        if not comps:
            yield self.miss("MID108", path, "no composition is stated for the series")
        for comp in comps:
            if _q(comp.get("waterBasis")) != "water_included":
                yield self.miss("MID108", path, "the composition does not include the water "
                                "as measured (waterBasis water_included)")
            bare = [e.get("compoundID") for e in comp.get("entry") or [] if not e.get("uncertainty")]
            if bare:
                yield self.miss("MID108", path, f"composition entries without uncertainty: "
                                f"{bare}", compounds=bare)

        if not series.get("phase") and not any(
            p.get("observedPhase") for p in series.get("datapoint") or []
        ):
            yield self.miss("MID203", path, "no phase state at use (Series.phase)")

        storage = series.get("sampleStorage") or {}
        if storage.get("waterContent") is None or not storage.get("waterContentUnit") \
                or not storage.get("waterContentMethodID"):
            yield self.miss("MID301", path + json_pointer("sampleStorage"),
                            "no water content at use with its unit and method")
        required = {
            "duration": storage.get("duration") is not None and storage.get("durationUnit"),
            "container": storage.get("container"),
            "temperature": storage.get("temperature") is not None and storage.get("temperatureUnit"),
            "atmosphere": storage.get("atmosphere"),
            "stabilityObservation": storage.get("stabilityObservation"),
        }
        missing = [f for f, ok in required.items() if not ok]
        if missing:
            yield self.miss("MID401", path + json_pointer("sampleStorage"),
                            f"storage lacks {missing}", missing=missing)
        if not storage.get("lightExposure"):
            yield self.miss("MID402", path + json_pointer("sampleStorage"), "no light exposure")

        unc_missing = 0
        for point in series.get("datapoint") or []:
            for v in point.get("outputValue") or []:
                u = v.get("uncertainty") or {}
                kind = _q(u.get("type"))
                if u.get("value") is None and u.get("relativeValue") is None:
                    unc_missing += 1
                elif kind is None or (kind == "expanded_uncertainty" and u.get("coverageFactor") is None):
                    unc_missing += 1
        if unc_missing:
            yield self.miss("MID305", path, f"{unc_missing} output value(s) without an "
                            "uncertainty of stated type (and coverage factor if expanded)",
                            count=unc_missing)

    # -- per dataset: the measurement context --------------------------------------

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

        shear_input = "shear_rate" in stated
        for dim in space.get("outputProperty") or []:
            quantity = _q(dim.get("quantity"))
            method = self._method_for(ds, dim)
            if not (method and method.get("name")):
                yield self.miss("MID304", path, f"{quantity!r} has no named method",
                                dimensionID=dim.get("dimensionID"))
            params = {p.get("name"): p for p in (method or {}).get("parameter") or []}
            if quantity == "ph":
                scale = (params.get("pHScale") or {}).get("value")
                if scale != "apparent" or not (method or {}).get("description"):
                    yield self.miss("MID302", path,
                                    "pH without pHScale 'apparent' and a description of "
                                    "electrode and calibration", dimensionID=dim.get("dimensionID"))
            if quantity in ("viscosity", "kinematic_viscosity") and not (
                shear_input or any("shear" in (k or "").lower() for k in params)
            ):
                yield self.miss("MID306", path, f"{quantity!r} without a shear rate",
                                dimensionID=dim.get("dimensionID"))
