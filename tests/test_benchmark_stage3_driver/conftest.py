"""Fixtures for tests/test_benchmark_stage3_driver.

判別性 gate 段 3-2 の plan・driver・records・units・pilot gate・scorer は
``scripts/benchmark_stage3_*.py``。repository root を ``sys.path`` に置き、
``scripts.benchmark_stage3_plan`` などとして import する
(``tests/test_benchmark_stage2/conftest.py`` と同じ型)。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
