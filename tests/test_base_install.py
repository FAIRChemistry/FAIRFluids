"""The base install (pydantic, pandas, numpy) must ingest mixtures.

``import fairfluids`` staying light is guarded in CI, but that never exercised
an ingest: the composition converters used to live under ``analysis``, whose
``__init__`` pulls in sympy, so a ThermoML file with a composition failed with
``ImportError`` on a bare install while a pure-compound file went through.
These tests run the ingest in a subprocess with every optional extra blocked.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap

from fixtures_thermoml import Dataset, Term, write_thermoml

_ALL_EXTRAS = frozenset(
    {"scipy", "sympy", "matplotlib", "rdflib", "jax", "numpyro", "arviz",
     "openpyxl", "yaml", "mcp", "requests", "lxml"}
)
_BAYESIAN_EXTRAS = frozenset({"jax", "numpyro", "arviz"})

_BLOCKER = textwrap.dedent(
    """
    import importlib.abc, sys

    class _Block(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name.split(".")[0] in BLOCKED:
                exc = ModuleNotFoundError(f"optional dependency {name!r} is blocked")
                exc.name = name
                raise exc

    sys.meta_path.insert(0, _Block())
    """
)


def _run_bare(code: str, blocked: frozenset[str] = _ALL_EXTRAS) -> subprocess.CompletedProcess:
    script = f"BLOCKED = {set(blocked)!r}\n" + _BLOCKER + textwrap.dedent(code)
    return subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=120
    )


def test_thermoml_mixture_ingests_without_optional_extras(tmp_path):
    path = write_thermoml(
        tmp_path / "mixture.xml",
        [(3, "water", "H2O"), (5, "ethanol", "C2H6O"), (4, "glycerol", "C3H8O3")],
        [
            Dataset(
                components=[3, 5, 4],
                constraints=[("Temperature, K", None, 298.15)],
                variables=[Term("Mass fraction", 3), Term("Mass fraction", 5)],
                rows=[([0.4, 0.3], 1.0)],
            )
        ],
    )
    result = _run_bare(
        f"""
        from fairfluids.ingest.thermoml import from_thermoml
        doc = from_thermoml({str(path)!r})
        comp = [
            c for ds in doc.dataset for s in ds.series for c in s.condition
            if c.composition is not None
        ]
        assert comp, "the mixture lost its composition"
        assert all(c.composition.type.value == "mole_fraction" for c in comp)
        print("ok")
        """
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_ratio_arithmetic_needs_no_optional_extras():
    result = _run_bare(
        """
        from fairfluids.ingest.tabular.ratio import mole_fractions_from_ratio
        x = mole_fractions_from_ratio([1.0, 2.0], ["choline_chloride", "glycerol"])
        assert abs(x["glycerol"] - 2 / 3) < 1e-12, x
        print("ok")
        """
    )
    assert result.returncode == 0, result.stderr


def test_get_bayesian_names_the_extra_when_it_is_missing():
    import pytest

    pytest.importorskip("scipy")
    pytest.importorskip("sympy")
    result = _run_bare(
        """
        from fairfluids import analysis
        try:
            analysis.get_bayesian()
        except ImportError as exc:
            assert "[bayesian]" in str(exc), exc
            print("ok")
        """,
        blocked=_BAYESIAN_EXTRAS,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_get_bayesian_returns_the_package():
    import pytest

    pytest.importorskip("numpyro")
    from fairfluids import analysis

    assert analysis.get_bayesian().__name__ == "fairfluids.analysis.bayesian"


def test_the_package_version_matches_pyproject():
    """``__version__`` is a literal next to pyproject's; they drifted before."""
    import tomllib
    from pathlib import Path

    import fairfluids

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    declared = tomllib.loads(pyproject.read_text())["project"]["version"]
    assert fairfluids.__version__ == declared


def test_the_old_import_path_is_the_core_module():
    from fairfluids.analysis import composition as old
    from fairfluids.core import composition as new

    assert old is new


def test_thermoml_export_needs_no_optional_extras(tmp_path):
    """The ThermoML exporter is standard library only; lxml only validates."""
    path = tmp_path / "x.xml"
    write_thermoml(
        path,
        compounds=[(1, "water", "H2O")],
        datasets=[Dataset(components=[1], variables=[Term("Temperature, K")],
                          rows=[([298.15], 997.05)])],
    )
    res = _run_bare(
        f"""
        from fairfluids.ingest.thermoml import ingest_thermoml
        from fairfluids.export.thermoml import to_thermoml
        doc, _ = ingest_thermoml({str(path)!r}, validate=False)
        xml, report = to_thermoml(doc)
        assert b"<nPropValue>997.05</nPropValue>" in xml, xml
        print("ok")
        """
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "ok"
