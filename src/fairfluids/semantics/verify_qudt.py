"""
Verify the QUDT crosswalk in :mod:`semantics.qudt` against the real QUDT
vocabularies. Run it after editing the crosswalk or when a new QUDT release
lands; it is CI-friendly (exit code 0 = all good, 1 = problems).

Checks
------
* every unit IRI the registry (:mod:`fairfluids.core.units`) hands out for
  the SI reference units and its hand-curated parts (alias targets, parts of
  composed units) is a live (not deprecated) QUDT unit, the generated table
  agrees with it on factor and dimension, and one of its ``qudt:ucumCode``s
  has the same normal form as the code it was looked up by;
* every ``_QUANTITYKIND_LOCAL`` target is a real ``qudt:QuantityKind``.

The QUDT Turtle files (~6 MB) of the release pinned in :data:`QUDT_VERSION`
are downloaded once and cached under ``semantics/.qudt_cache/<version>/``. Use ``--vocab-dir DIR`` to point at a local copy
(offline / air-gapped CI) — DIR must contain ``unit.ttl`` and
``quantitykind.ttl``.

Usage::

    python -m fairfluids.semantics.verify_qudt                 # download (cached) + verify
    python -m fairfluids.semantics.verify_qudt --vocab-dir ./q # use local ttl, no network
    python -m fairfluids.semantics.verify_qudt --refresh       # force re-download
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

from rdflib import RDF, Graph, Literal, URIRef

from fairfluids.console import out
from fairfluids.core import units as _units
from fairfluids.core.lib import QuantityKind

from . import qudt

QUDT = "http://qudt.org/schema/qudt/"
UNIT_NS = "http://qudt.org/vocab/unit/"
QK_NS = "http://qudt.org/vocab/quantitykind/"

_UCUM_CODE = URIRef(QUDT + "ucumCode")
_MULT = URIRef(QUDT + "conversionMultiplier")
_DIMV = URIRef(QUDT + "hasDimensionVector")
_DEPRECATED = URIRef(QUDT + "deprecated")
_UNIT_CLS = URIRef(QUDT + "Unit")
_QK_CLS = URIRef(QUDT + "QuantityKind")

# The one QUDT release this package is generated from and verified against.
# gen_units records it in qudt_units.json's "_source"; bump it, regenerate,
# re-verify and review the table diff together.
QUDT_VERSION = "3.5.3"

VOCAB_URLS = {
    name: f"https://qudt.org/{QUDT_VERSION}/vocab/{name}"
    for name in ("unit.ttl", "quantitykind.ttl")
}
_CACHE_DIR = Path(__file__).resolve().parent / ".qudt_cache" / QUDT_VERSION


# ---------------------------------------------------------------------------
# Vocabulary loading
# ---------------------------------------------------------------------------


def _ensure_vocab(vocab_dir: Path | None, refresh: bool) -> Path:
    """Return a directory holding unit.ttl + quantitykind.ttl (download if needed)."""
    if vocab_dir is not None:
        for name in VOCAB_URLS:
            if not (vocab_dir / name).exists():
                sys.exit(f"error: {vocab_dir / name} not found (offline mode)")
        return vocab_dir

    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for name, url in VOCAB_URLS.items():
        dest = _CACHE_DIR / name
        if refresh or not dest.exists() or dest.stat().st_size < 10_000:
            out.print(f"downloading {url} ...")
            urllib.request.urlretrieve(url, dest)  # noqa: S310 (trusted QUDT host)
    return _CACHE_DIR


def _load(path: Path) -> Graph:
    return Graph().parse(str(path), format="turtle")


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def _curated_units() -> dict[str, str]:
    """UCUM code -> local name, for every unit the registry names by hand: the
    SI reference units, the alias targets and the parts of composed units."""
    codes = set(_units.SI_UNIT.values()) | set(_units.ALIASES.values())
    for parts in _units.COMPOSED.values():
        codes |= set(parts)
    out: dict[str, str] = {}
    for code in codes:
        curie = _units.qudt_iri(code)
        if curie is not None:
            out[code] = curie.split(":", 1)[1]
    return out


def check_units(graph: Graph) -> list[str]:
    """Each curated unit is a live QUDT individual, the generated table agrees
    with the vocabulary on factor and dimension, and the code means what one
    of the individual's ucumCodes means (same :func:`~core.units.ucum_key`)."""
    problems: list[str] = []
    for ucum, local in sorted(_curated_units().items()):
        iri = URIRef(UNIT_NS + local)
        if not any(graph.triples((iri, None, None))):
            problems.append(f"unit  {ucum!r:14} -> unit:{local}: IRI absent in QUDT")
            continue
        if (iri, _DEPRECATED, Literal(True)) in graph:
            problems.append(f"unit  {ucum!r:14} -> unit:{local}: deprecated in QUDT")
        unit = _units.resolve(ucum)
        mult = next((float(o) for o in graph.objects(iri, _MULT)), None)
        dims = {str(o).rsplit("/", 1)[-1] for o in graph.objects(iri, _DIMV)}
        if mult is None or abs(mult - unit.m) > 1e-12 * abs(mult) or unit.d not in dims:
            problems.append(
                f"unit  {ucum!r:14} -> unit:{local}: table m={unit.m} d={unit.d} "
                f"!= QUDT m={mult} d={sorted(dims)} (regenerate qudt_units.json)"
            )
        codes = {str(o) for o in graph.objects(iri, _UCUM_CODE)}
        if not codes:
            continue  # unit:UNITLESS for "1": bound by gen_units, no ucumCode
        if _units.ucum_key(ucum) not in {_units.ucum_key(c) for c in codes}:
            problems.append(
                f"unit  {ucum!r:14} -> unit:{local}: ucumCode mismatch (QUDT {sorted(codes)})"
            )
    return problems


def check_quantitykinds(graph: Graph) -> list[str]:
    problems: list[str] = []
    for name, local in sorted(qudt._QUANTITYKIND_LOCAL.items()):
        iri = URIRef(QK_NS + local)
        if (iri, RDF.type, _QK_CLS) not in graph:
            problems.append(f"qkind {name:28} -> quantitykind:{local}: not a QUDT QuantityKind")
            continue
        if (iri, _DEPRECATED, Literal(True)) in graph:
            problems.append(f"qkind {name:28} -> quantitykind:{local}: deprecated in QUDT")
        # The QUDT kind must have the dimension FAIRFluids gives the quantity.
        ours = _units.dimension(_units.SI_UNIT[QuantityKind[name].value])
        theirs = {str(o).rsplit("/", 1)[-1] for o in graph.objects(iri, _DIMV)}
        if theirs and ours not in theirs:
            problems.append(
                f"qkind {name:28} -> quantitykind:{local}: dimension {sorted(theirs)} "
                f"!= SI_UNIT's {ours}"
            )
    return problems


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--vocab-dir",
        type=Path,
        default=None,
        help="local dir with unit.ttl + quantitykind.ttl (offline mode)",
    )
    parser.add_argument(
        "--refresh", action="store_true", help="force re-download of cached vocab"
    )
    args = parser.parse_args(argv)

    vocab = _ensure_vocab(args.vocab_dir, args.refresh)
    unit_g = _load(vocab / "unit.ttl")
    qk_g = _load(vocab / "quantitykind.ttl")

    unit_problems = check_units(unit_g)
    qk_problems = check_quantitykinds(qk_g)

    n_units = len(_curated_units())
    n_qk = len(qudt._QUANTITYKIND_LOCAL)
    out.print(f"\nUNITS       : {n_units - len(unit_problems)}/{n_units} verified")
    out.print(f"QUANTITYKINDS: {n_qk - len(qk_problems)}/{n_qk} verified")
    out.print(f"QUDT release : {QUDT_VERSION}")

    approx = sorted(qudt.APPROXIMATE)
    if approx:
        out.print(f"\napproximate (verified but broader concept): {approx}")

    problems = unit_problems + qk_problems
    if problems:
        out.print(f"\n{len(problems)} PROBLEM(S):", style="bold red")
        for p in problems:
            out.print(f"  - {p}", style="red")
        return 1

    out.print("\nAll QUDT mappings verified.", style="green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
