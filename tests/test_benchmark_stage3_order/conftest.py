"""Fixtures for tests/test_benchmark_stage3_order.

判別性 gate 段 3-0 の renderer と検査は ``scripts/benchmark_stage3_order.py``。
repository root を ``sys.path`` に置き、``scripts.benchmark_stage3_order`` として
import する (``tests/test_o_time_probe/conftest.py`` と同じ型)。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
