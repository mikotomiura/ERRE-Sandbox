"""Fixtures for tests/test_paper04_revision_posthoc.

論文04 本文の直しの見た後の再計算は ``scripts/paper04_revision_posthoc.py``。
repository root を ``sys.path`` に置き、
``scripts.paper04_revision_posthoc`` として import する
(``tests/test_o_time_probe/conftest.py`` と同じ型)。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
