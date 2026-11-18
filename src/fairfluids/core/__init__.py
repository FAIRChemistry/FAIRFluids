"""FAIRFluids v3.3 core schema.

``core.lib`` is generated from ``specifications/model3.3.md`` by md-models; this
package re-exports the document root for convenience, and adds what the
generator cannot express — reported-precision arithmetic, quantity rules, and
the deterministic ``@id``s of :mod:`~fairfluids.core.identity`.
"""

from .identity import assign_ids, canonical_ids
from .lib import FAIRFluidsDocument

__all__ = ["FAIRFluidsDocument", "assign_ids", "canonical_ids"]
