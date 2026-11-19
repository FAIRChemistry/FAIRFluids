"""An ingest says what it did: written, kept partial, dropped — and validated.

Drops used to reach only the log, and a dataset whose every series was
dropped stayed behind as an empty shell that validated clean. The ThermoML
curation record also lacked the tool version and the source hash the table
ingest writes.
"""

from __future__ import annotations

import hashlib

from fairfluids.ingest.thermoml import ingest_thermoml
from fixtures_thermoml import Dataset, Term, write_thermoml

WATER = (3, "water", "H2O")
ETHANOL = (5, "ethanol", "C2H6O")
UREA = (1, "urea", "CH4N2O")
NACL = (2, "sodium chloride", "ClNa")


def _resolvable() -> Dataset:
    return Dataset(
        components=[3, 5],
        constraints=[("Temperature, K", None, 298.15)],
        variables=[Term("Mole fraction", 5)],
        rows=[([0.2], 990.0), ([0.4], 960.0)],
    )


def _unresolvable() -> Dataset:
    # mass fraction + molality, no common frame -> dropped, never guessed
    return Dataset(
        components=[1, 2, 3],
        solvents=[3],
        constraints=[("Mass fraction", 1, 0.2), ("Molality, mol/kg", 2, 1.5)],
        variables=[Term("Temperature, K")],
        rows=[([298.15], 1.0)],
    )


def test_the_report_counts_what_was_written_and_what_was_dropped(tmp_path):
    path = write_thermoml(
        tmp_path / "t.xml", [UREA, NACL, WATER, ETHANOL], [_resolvable(), _unresolvable()]
    )
    doc, report = ingest_thermoml(path)

    assert report.n_datasets == len(doc.dataset) == 1
    assert report.n_datapoints == 2
    assert [d.reason for d in report.series_dropped] == ["mixed_basis"]
    assert [(d.source_dataset, d.reason) for d in report.datasets_dropped] == [
        (2, "all_series_dropped")
    ]
    assert report.lost_anything
    assert "1 series dropped" in report.summary()
    assert report.ok() and report.validation is not None


def test_the_curation_names_the_tool_version_and_the_source(tmp_path):
    import fairfluids

    path = write_thermoml(tmp_path / "t.xml", [WATER, ETHANOL], [_resolvable()])
    doc, _ = ingest_thermoml(path, validate=False)
    assert doc.curation.toolVersion == fairfluids.__version__
    assert doc.curation.sourceHash == hashlib.sha256(path_bytes(path)).hexdigest()


def path_bytes(path) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()
