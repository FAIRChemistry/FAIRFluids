"""Rule modules. Importing this package registers every rule via the ``@rule``
decorator side effect.

Each new rule module (``referential``, ``composition``, ``statespace``, …) must
be imported here so its rules land in the registry when
:func:`validation.validate` loads the package. Rules are added in Phase 1
(``REF00x`` + ``CMP00x``); until then the registry is intentionally empty and
``validate`` returns a clean report.
"""

from __future__ import annotations

from fairfluids.validation.rules import referential  # noqa: F401  REF00x  (L1)
from fairfluids.validation.rules import statespace   # noqa: F401  SS00x   (L2)
from fairfluids.validation.rules import composition  # noqa: F401  CMP00x  (L3)
from fairfluids.validation.rules import units        # noqa: F401  UNI/UNC (L4)
from fairfluids.validation.rules import phases       # noqa: F401  PHS00x  (L5)
from fairfluids.validation.rules import provenance   # noqa: F401  PRV/FIT (L6)
from fairfluids.validation.rules import external     # noqa: F401  EXT00x  (L7, opt-in)
