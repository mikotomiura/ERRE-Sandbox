"""Fixtures for tests/test_paper04_standard_comparison.

論文04 DV-6 の標準の手順との比較は ``scripts/paper04_standard_comparison.py``。
repository root を ``sys.path`` に置き、
``scripts.paper04_standard_comparison`` として import する
(``tests/test_o_time_probe/conftest.py`` と同じ型)。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
