"""段 3-2 の stats の判定の契約のうち、第 1 段の witness が捕まえない部分.

第 1 段の witness (``tests/test_benchmark_stage3_prereg/test_stats.py``) は
封印済みで変えられないので、split-half・集中の分母・(2) の OC の MCSE・
scorer が本走の split-half を渡すことを、ここで固定する (certification の補い)。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
from scripts import benchmark_stage3_stats as stats

if TYPE_CHECKING:
    import pytest


def _cells(p_units: np.ndarray) -> np.ndarray:
    """単位の P の値 (0 か 1) → (n, 2, 4) のセル得点.

    揃えのセルを +P、逆揃えのセルを −P にする (単位の P_u = P)。
    """
    x = np.zeros((p_units.size, 2, 4))
    x[:, 0, :] = p_units[:, None]
    x[:, 1, :] = -p_units[:, None]
    return x


def test_split_half_blocks_a_one_sided_difference() -> None:
    """差が片方の半分にしか無い対は (1) にならない (§E)."""
    r_list = stats.main_r(24)
    halves = stats.half_labels(r_list)
    a = (halves == 0).astype(float)  # 半分 0 でだけ P = 1
    zero = np.zeros_like(a)
    x = np.stack([_cells(a), _cells(zero), _cells(zero)])
    d = stats.decide(x, 6, halves, n_entered=3)
    assert d.lower_bounds["0-1"] >= stats.DELTA_MIN  # 区間だけなら名指せる
    assert d.verdict != stats.VERDICT_ESTABLISHED
    assert d.established == ()


def test_concentration_level_depends_on_the_entrants() -> None:
    """集中の各側の水準は α / (4 n_entered) (§E)。入場数が多いほど帯に入りにくい."""
    found = None
    for k in range(10, 600, 5):
        u = np.array([0.04, -0.04] * k)
        series_al = np.stack([u] * 3)
        series_anti = np.stack([u] * 3)
        one = stats.concentration(series_al, series_anti, 1)
        six = stats.concentration(series_al, series_anti, 6)
        if one != six:
            found = (one, six)
            break
    assert found == ("floor", None)


def test_negative_oc_needs_two_mcse_margin(monkeypatch: pytest.MonkeyPatch) -> None:
    """(2) の OC の合格は P((2)) − 2·MCSE ≥ 0.8 (§G-4)。0.81 (N 2,000) は届かない."""
    monkeypatch.setattr(stats.s2, "spike_power", lambda *_a, **_k: "spike")

    def neg(p: float) -> Any:
        return lambda *_a, **_k: stats.NegativeOC(p, 0.0, (), (), 0.0, calibrated=True)

    pilot = np.zeros((3, 144))
    monkeypatch.setattr(stats, "spike_negative_equal", neg(0.81))
    row = stats.r_row(pilot, (0, 1), 6, 24, np.random.default_rng(0), 2000)
    assert row.p_negative == 0.81
    assert math.isclose(row.p_negative_mcse, math.sqrt(0.81 * 0.19 / 2000))
    assert row.negative_ok is False
    monkeypatch.setattr(stats, "spike_negative_equal", neg(0.83))
    row = stats.r_row(pilot, (0, 1), 6, 24, np.random.default_rng(0), 2000)
    assert row.negative_ok is True


def test_scorer_passes_the_main_run_halves(monkeypatch: pytest.MonkeyPatch) -> None:
    """scorer は本走の r の列の split-half を decide に渡す (§E)."""
    import pathlib
    import tempfile

    from scripts import benchmark_stage3_records as rc
    from scripts import benchmark_stage3_scorer as sc

    from tests.test_benchmark_stage3_driver import fakes

    ent = ("qwen3:1.7b", "qwen3:8b", "gemma2:9b")
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp) / "run"
        fakes.main_run(d, fakes.always_w, 6, ent)
        run = rc.read_run(d, "main", fakes.reference(), r_main=6, entrants=ent)
    seen: dict[str, Any] = {}
    real = stats.decide

    def spy(x: Any, k: int, halves: Any, **kw: Any) -> stats.Decision:
        seen["halves"] = halves
        return real(x, k, halves, **kw)

    monkeypatch.setattr(stats, "decide", spy)
    gate = sc.GateInfo(6, ent, 6, dict.fromkeys(ent, stats.s2.ENVELOPE_MARGIN_FR), 0.9)
    sc.compute_verdict(
        run, gate, pre_problems=[], fixtures={"pairs_over_delta_min": []}, inputs={}
    )
    np.testing.assert_array_equal(seen["halves"], stats.half_labels(stats.main_r(6)))
    assert set(seen["halves"]) == {0, 1}
