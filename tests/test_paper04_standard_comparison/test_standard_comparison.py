"""論文04 DV-6 — 標準の手順との比較 (``scripts/paper04_standard_comparison.py``).

統計の部品は手計算の値で照合する (参照値を実装から写さない)。
再計算の再現は commit した結果と byte で比べる。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
import pytest
from scripts import paper04_standard_comparison as m

if TYPE_CHECKING:
    from pathlib import Path


# ---------------------------------------------------------------- 統計の部品


def test_holm_stops_at_first_non_rejection() -> None:
    # 並べ替え: 0.01 ≤ 0.05/3 → 棄却、0.03 ≤ 0.05/2 = 0.025 ではない → 以降は棄却しない
    assert m.holm([0.01, 0.04, 0.03], 0.05) == [True, False, False]


def test_holm_rejects_all_when_each_step_passes() -> None:
    # 0.01 ≤ 0.0167、0.02 ≤ 0.025、0.04 ≤ 0.05
    assert m.holm([0.04, 0.01, 0.02], 0.05) == [True, True, True]


def test_holm_is_not_bonferroni() -> None:
    # Bonferroni なら 0.02 > 0.05/2 で 2 本目は落ちる。Holm は 0.02 ≤ 0.05/1 で残る
    assert m.holm([0.02, 0.001], 0.05) == [True, True]


def test_cluster_se_hand_value() -> None:
    # 平均 2.5、残差 (−1.5, −0.5, 0.5, 1.5)、cluster の和 (−2, 2)、Σ² = 8
    # G/(G−1) = 2 → var = 2·8/16 = 1
    se = m.cluster_se(np.array([1.0, 2.0, 3.0, 4.0]), np.array([0, 0, 1, 1]))
    assert se == pytest.approx(1.0)


def test_cluster_se_with_singleton_clusters_is_cr1_of_iid() -> None:
    # cluster が 1 個ずつなら Σ (x − x̄)² · n/(n−1) / n² = s² / n (標本分散の SE)
    x = np.array([0.0, 1.0, 1.0, 3.0, 5.0])
    se = m.cluster_se(x, np.arange(5))
    assert se == pytest.approx(x.std(ddof=1) / math.sqrt(5))


def test_cluster_se_rejects_one_cluster() -> None:
    with pytest.raises(ValueError, match="two clusters"):
        m.cluster_se(np.array([1.0, 2.0]), np.array([0, 0]))


def test_unpaired_z_hand_value() -> None:
    # 50/100 対 40/100: pooled 0.45、SE = sqrt(0.45·0.55·0.02) = 0.0703562…
    # z = 0.1 / SE
    diff, z = m.unpaired_z(50, 100, 40, 100)
    assert diff == pytest.approx(0.1)
    assert z == pytest.approx(0.1 / math.sqrt(0.45 * 0.55 * 0.02))


def test_normal_tail() -> None:
    assert m.norm_sf(1.959963984540054) == pytest.approx(0.025, abs=1e-12)
    assert m.two_sided_p(-1.959963984540054) == pytest.approx(0.05, abs=1e-12)


def test_z_from_zero_se() -> None:
    assert m.z_from(0.0, 0.0) == 0.0
    assert m.z_from(0.2, 0.0) == math.inf
    assert m.z_from(-0.2, 0.0) == -math.inf
    assert m.two_sided_p(math.inf) == 0.0


def test_t_p_df1_and_df2_closed_forms() -> None:
    # df = 1 (Cauchy): P(|T| < 1) = 2·atan(1)/π = 0.5
    assert m.t_two_sided_p(1.0, 1) == pytest.approx(0.5)
    # df = 2: P(|T| < t) = t / sqrt(2 + t²) → t = 2 で 2/√6
    assert m.t_two_sided_p(2.0, 2) == pytest.approx(1.0 - 2.0 / math.sqrt(6.0))
    # df = 3: P(|T| < t) = (2/π)(θ + sinθ cosθ)、θ = atan(t/√3)。t = 3 で θ = π/3
    th = math.pi / 3.0
    want = 1.0 - (2.0 / math.pi) * (th + math.sin(th) * math.cos(th))
    assert m.t_two_sided_p(3.0, 3) == pytest.approx(want)


def _t_tail_by_integration(t: float, df: int, n: int = 20000) -> float:
    """密度の Simpson 積分による両側 p (有限和とは独立な参照)."""
    c = math.exp(math.lgamma((df + 1) / 2) - math.lgamma(df / 2)) / math.sqrt(
        df * math.pi
    )
    xs = np.linspace(0.0, t, n + 1)
    f = c * (1.0 + xs**2 / df) ** (-(df + 1) / 2)
    h = t / n
    integral = h / 3.0 * (f[0] + f[-1] + 4.0 * f[1:-1:2].sum() + 2.0 * f[2:-1:2].sum())
    return 1.0 - 2.0 * integral


@pytest.mark.parametrize(("t", "df"), [(2.04, 31), (1.99, 79), (2.5, 137), (0.7, 8)])
def test_t_p_matches_numerical_integration(t: float, df: int) -> None:
    assert m.t_two_sided_p(t, df) == pytest.approx(
        _t_tail_by_integration(t, df), abs=1e-10
    )
    assert m.t_two_sided_p(-t, df) == m.t_two_sided_p(t, df)


def test_cluster_se_equal_clusters_is_sd_of_cluster_means() -> None:
    # 等しい大きさの cluster では CR1 の SE = cluster 平均の標本 SD / sqrt(G)
    # (Codex MEDIUM-2)
    rng = np.random.default_rng(0)
    x = rng.normal(size=40)
    g = np.arange(40) // 5
    means = x.reshape(8, 5).mean(axis=1)
    assert m.cluster_se(x, g) == pytest.approx(means.std(ddof=1) / math.sqrt(8))


def test_sign3_and_transitions() -> None:
    assert m.sign3(reject=False, est=0.5) == 0
    assert m.sign3(reject=True, est=0.5) == 1
    assert m.sign3(reject=True, est=-0.5) == -1
    prev = {"p": 1, "q": 0, "r": 1, "s": 1}
    cur = {"p": 1, "q": -1, "r": 0, "s": -1}
    assert m.transitions(prev, cur) == {
        "added": ["q"],
        "dropped": ["r"],
        "reversed": ["s"],
    }


def test_oriented_puts_higher_first() -> None:
    assert m.oriented("a", "b", 0.3) == ["a", "b"]
    assert m.oriented("a", "b", -0.3) == ["b", "a"]


# ---------------------------------------------------------------- 入力の固定


def test_pinned_set_equals_expected_paths() -> None:
    assert set(m.INPUT_SHA256) == set(m.input_paths())


def test_fixture_pin_matches_stage2_verdict_input() -> None:
    import json

    v = json.loads((m.S2 / "main" / "verdict.json").read_text(encoding="utf-8"))
    name = m.FIXTURE.relative_to(m._REPO_ROOT).as_posix()
    assert m.INPUT_SHA256[name] == v["inputs"]["fixture_diffs_main_sha256"]


def test_compute_refuses_on_wrong_pin() -> None:
    pinned = dict(m.INPUT_SHA256)
    first = sorted(pinned)[0]
    pinned[first] = "0" * 64
    body, problems = m.compute(pinned)
    assert body == {}
    assert any(first in p for p in problems)


# ---------------------------------------------------------------- 結果の再現


def test_recomputation_matches_committed_result() -> None:
    """記録から再計算し、照合の違反 0 かつ commit した結果と byte 一致 (約 7 秒)."""
    body, problems = m.compute()
    assert problems == []
    assert m.text(body).encode("utf-8") == m.OUT_JSON.read_bytes()


def test_ladder_step_d_is_the_named_set() -> None:
    """段 Ld (split-half まで) が verdict の名指し 28 対と同じ.

    照合が compute の中で働くこと。
    """
    body, problems = m.compute()
    assert problems == []
    e1 = body["experiment1_stage2"]
    assert sum(e1[b]["steps"]["Ld"]["n"] for b in m.BATTERIES) == 28


def test_main_refuses_to_overwrite(tmp_path: Path) -> None:
    out = tmp_path / "x.json"
    out.write_text("keep", encoding="utf-8")
    assert m.main(["--out", str(out)]) == 2
    assert out.read_text(encoding="utf-8") == "keep"
