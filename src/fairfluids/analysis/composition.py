"""Moved to :mod:`fairfluids.core.composition`.

The composition converters are pure stdlib and are needed by the ingest, which
is base runtime; living under ``analysis`` made every mixture ingest pull in
sympy through ``analysis/__init__``. This alias keeps old imports working —
``fairfluids.analysis.composition`` *is* the core module, private names
included.
"""

import sys

from fairfluids.core import composition as _composition

sys.modules[__name__] = _composition
