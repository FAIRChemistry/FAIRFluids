"""Corpus-wide composition coverage guard.

Runs over the local ThermoML corpus (the original FAIRFluids repo) when it is
available; skipped otherwise so the unit suite still passes without the data.
Set ``FAIRFLUIDS_CORPUS`` to point at a different corpus root.

Asserts the invariants that matter for the project:
  * every file parses/builds without raising;
  * no reconstructed composition ever sums to **more than 1** (a hard bug);
  * overall mole-fraction coverage stays above a floor.
"""

import glob
import logging
import os
import warnings

import pytest

logging.disable(logging.CRITICAL)
warnings.simplefilter("ignore")

CORPUS = os.environ.get("FAIRFLUIDS_CORPUS", "/home/sga/Code/FAIRFluids")
SUM_TOL = 5e-3
COVERAGE_FLOOR = 0.80  # fraction of multi-component series with Σ(mole fraction)=1


def _unique_xml_files():
    if not os.path.isdir(CORPUS):
        return []
    seen = {}
    for f in sorted(glob.glob(os.path.join(CORPUS, "**", "*.xml"), recursive=True)):
        seen.setdefault(os.path.basename(f), f)
    return sorted(seen.values())


FILES = _unique_xml_files()
pytestmark = pytest.mark.skipif(not FILES, reason=f"ThermoML corpus not found at {CORPUS}")


@pytest.fixture(scope="module")
def scan():
    from fairfluids.ingest.thermoml.builder import build_document
    from fairfluids.ingest.thermoml.parser import parse

    parse_failures = []
    over_one = []          # (file, series, Σ) — must stay empty
    n_ok = n_multi = 0

    for f in FILES:
        name = os.path.basename(f)
        try:
            doc = build_document(parse(f))
        except Exception as exc:  # noqa: BLE001 — we want the file name in the report
            parse_failures.append((name, repr(exc)))
            continue
        sysmap = {s.systemID: [c.compoundID for c in s.component] for s in doc.system}
        for ds in doc.dataset:
            comps = sysmap.get(ds.systemID, [])
            if len(comps) <= 1:
                continue
            for s in ds.series:
                comp = next(
                    (c.composition for c in (s.condition or []) if c.composition is not None),
                    None,
                )
                if comp is None or comp.type.value.split("#")[0].strip() != "mole_fraction":
                    continue
                n_multi += 1
                total = sum(e.value for e in comp.entry if e.value)
                if total > 1.0 + SUM_TOL:
                    over_one.append((name, s.seriesID, round(total, 4)))
                elif abs(total - 1.0) <= SUM_TOL:
                    n_ok += 1
    return {
        "parse_failures": parse_failures,
        "over_one": over_one,
        "n_ok": n_ok,
        "n_multi": n_multi,
    }


def test_all_files_parse(scan):
    assert not scan["parse_failures"], f"parse/build failures: {scan['parse_failures'][:5]}"


def test_no_composition_exceeds_one(scan):
    # Summing to >1 means a basis was mis-read (e.g. solvent-basis added as total).
    assert not scan["over_one"], f"composition Σ>1 (wrong): {scan['over_one'][:10]}"


def test_mole_fraction_coverage_floor(scan):
    n_ok, n_multi = scan["n_ok"], scan["n_multi"]
    coverage = n_ok / n_multi if n_multi else 1.0
    assert coverage >= COVERAGE_FLOOR, (
        f"mole-fraction coverage {coverage:.3f} < floor {COVERAGE_FLOOR} "
        f"({n_ok}/{n_multi} multi-component series complete)"
    )
