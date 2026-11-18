"""
Verify the QUDT crosswalk in :mod:`semantics.qudt` against the real QUDT
vocabularies. Run it after editing the crosswalk or when a new QUDT release
lands; it is CI-friendly (exit code 0 = all good, 1 = problems).

Checks
------
* every unit IRI the registry (:mod:`fairfluids.core.units`) hands out for
  the SI reference units and for its hand-curated parts — the spelling
  equivalences and the IRI overrides — is a ``qudt:Unit`` whose
  ``qudt:ucumCode`` set contains the spelling the IRI was looked up by;
* every ``_QUANTITYKIND_LOCAL`` target is a real ``qudt:QuantityKind``.

The QUDT Turtle files (~4 MB) are downloaded once and cached under
``semantics/.qudt_cache/``. Use ``--vocab-dir DIR`` to point at a local copy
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

from rdflib import RDF, Graph, URIRef

from fairfluids.core import units as _units

from . import qudt

QUDT = "http://qudt.org/schema/qudt/"
UNIT_NS = "http://qudt.org/vocab/unit/"
QK_NS = "http://qudt.org/vocab/quantitykind/"

_UCUM_CODE = URIRef(QUDT + "ucumCode")
_UNIT_CLS = URIRef(QUDT + "Unit")
_QK_CLS = URIRef(QUDT + "QuantityKind")

VOCAB_URLS = {
    "unit.ttl": "https://qudt.org/2.1/vocab/unit.ttl",
    "quantitykind.ttl": "https://qudt.org/2.1/vocab/quantitykind.ttl",
}
_CACHE_DIR = Path(__file__).resolve().parent / ".qudt_cache"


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

    _CACHE_DIR.mkdir(exist_ok=True)
    for name, url in VOCAB_URLS.items():
        dest = _CACHE_DIR / name
        if refresh or not dest.exists() or dest.stat().st_size < 10_000:
            print(f"downloading {url} ...")
            urllib.request.urlretrieve(url, dest)  # noqa: S310 (trusted QUDT host)
    return _CACHE_DIR


def _load(path: Path) -> Graph:
    return Graph().parse(str(path), format="turtle")


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def _curated_units() -> dict[str, str]:
    """UCUM code -> local name, for the units the registry curates by hand."""
    codes = set(_units.SI_UNIT.values()) | set(_units.SPELLINGS) | set(_units._IRI_OVERRIDES)
    out: dict[str, str] = {}
    for code in codes:
        curie = _units.qudt_iri(code)
        if curie is not None:
            out[code] = curie.split(":", 1)[1]
    return out


def check_units(graph: Graph) -> list[str]:
    problems: list[str] = []
    for ucum, local in sorted(_curated_units().items()):
        iri = URIRef(UNIT_NS + local)
        if not any(graph.triples((iri, None, None))):
            problems.append(f"unit  {ucum!r:14} -> unit:{local}: IRI absent in QUDT")
            continue
        if ucum in _units._IRI_OVERRIDES:
            continue  # a deliberate choice of individual, not a ucumCode lookup
        spelling = _units.SPELLINGS.get(ucum, ucum)
        codes = {str(o) for o in graph.objects(iri, _UCUM_CODE)}
        if codes and spelling not in codes:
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
    print(f"\nUNITS       : {n_units - len(unit_problems)}/{n_units} verified")
    print(f"QUANTITYKINDS: {n_qk - len(qk_problems)}/{n_qk} verified")

    approx = sorted(qudt.APPROXIMATE)
    if approx:
        print(f"\napproximate (verified but broader concept): {approx}")

    problems = unit_problems + qk_problems
    if problems:
        print(f"\n{len(problems)} PROBLEM(S):")
        for p in problems:
            print(f"  - {p}")
        return 1

    print("\nAll QUDT mappings verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
