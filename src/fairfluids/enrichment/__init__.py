"""Reusable compound enrichment (isolated I/O boundary).

Producers (ThermoML ingest, future CSV converter, …) share one PubChem
enrichment path here, so the network policy and identifier-resolution chain live
in a single maintainable place::

    from fairfluids.enrichment import enrich_compound

    fields = enrich_compound(pubchem_cid=962)          # water
    # -> {"commonName": "water", "molecularWeight": 18.015, "standardInChIKey": ...}
"""

from .pubchem import enrich_compound

__all__ = ["enrich_compound"]
