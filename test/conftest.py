"""Make the project root and the test dir importable for the test suite."""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_TEST = Path(__file__).resolve().parent
for _p in (str(_ROOT), str(_TEST)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
