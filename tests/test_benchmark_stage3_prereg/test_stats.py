"""判別性 gate 段 3-2 の規則 (P の単位値・判定表・資格・R の選定・割付・予算)."""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from scripts import benchmark_stage3_stats as st

_REPO_ROOT = Path(__file__).resolve().parents[2]
GATE = (
    _REPO_ROOT
    / "experiments/20261126-benchmark-stage2-discriminability/results/pilot/gate.json"
)
STAGE2_MAIN_R = (
    138  # 段 2 の pilot gate が O_time に選んだ R (test_stage2_r_in_gate で確かめる)
)
N_UNITS = 288  # R = 24 の本走 (12 単位 × 24)


def _cells(c_al: float, c_anti: float, n: int = N_UNITS) -> np.ndarray:
    """(n, 2, 4): 4 セルの平均が c_al・c_anti になるセルの得点 (+1 / 0 / −1)."""
    out = np.zeros((n, 2, 4))
    for oi, c in enumerate((c_al, c_anti)):
        k = round(abs(c) * 4)
        out[:, oi, :k] = np.sign(c)
    return out


def _decide(
    models: list[tuple[float, float]],
    *,
    n_entered: int | None = None,
    k: int | None = None,
    **kw: bool,
) -> st.Decision:
    ne = len(models) if n_entered is None else n_entered
    kk = st.n_tests(ne) if k is None else k
    x = np.stack([_cells(a, b) for a, b in models])
    halves = st.half_labels(st.main_r(N_UNITS // st.UNITS_PER_REP))
    return st.decide(x, kk, halves, n_entered=ne, **kw)


# ---------------------------------------------------------------- 単位の値


def test_unit_values_known_solution() -> None:
    cells = np.zeros((2, 2, 4))
    cells[0, 0] = [1, 1, 0, 0]  # C_al = 0.5
    cells[0, 1] = [-1, 0, 0, 0]  # C_anti = -0.25
    cells[1, 0] = [1, 1, 1, 1]  # C_al = 1
    cells[1, 1] = [1, 1, 1, 1]  # C_anti = 1
    c_al, c_anti = st.order_scores(cells)
    assert list(c_al) == [0.5, 1.0]
    assert list(c_anti) == [-0.25, 1.0]
    assert list(st.p_units(cells)) == [0.375, 0.0]
    assert list(st.t_units(cells)) == [0.125, 1.0]


def test_order_scores_rejects_wrong_shape() -> None:
    with pytest.raises(ValueError, match="must be"):
        st.order_scores(np.zeros((3, 4)))


def test_delta_is_difference_of_p() -> None:
    rng = np.random.default_rng(0)
    a = rng.integers(-1, 2, size=(30, 2, 4)).astype(float)
    b = rng.integers(-1, 2, size=(30, 2, 4)).astype(float)
    pa, pb = st.p_units(a), st.p_units(b)
    ca, cb = st.order_scores(a), st.order_scores(b)
    direct = ((ca[0] - ca[1]) - (cb[0] - cb[1])) / 2.0
    assert np.allclose(pa - pb, direct)
    assert np.allclose(pa - pb, -(pb - pa))


def test_worst_p_units_signs() -> None:
    # 4 セル: 対の中 (target 1・foil 1)、対の外 2。
    # 揃えの対外を −1・逆揃えの対外を +1 にすると P が最小
    counts = np.tile(np.array([[1.0, 1.0, 4.0], [1.0, 1.0, 4.0]]), (3, 1, 1))
    low = st.worst_p_units(counts, -1.0, 1.0)
    high = st.worst_p_units(counts, 1.0, -1.0)
    mid = st.worst_p_units(counts, 0.0, 0.0)
    assert np.allclose(low, (-0.5 - 0.5) / 2.0)
    assert np.allclose(high, (0.5 + 0.5) / 2.0)
    assert np.allclose(mid, 0.0)
    for sa in (-1.0, 1.0):
        for sn in (-1.0, 1.0):
            v = st.worst_p_units(counts, sa, sn)
            assert np.all(low <= v + 1e-12)
            assert np.all(v <= high + 1e-12)


def test_sensitivity_uses_a_low_b_high() -> None:
    """ADR §3: a の揃え・b の逆揃えの対外 −1、逆の 2 つが +1 で Δ が最小."""
    n = N_UNITS
    cnt = np.zeros((3, n, 2, 3))
    cnt[..., 2] = 4.0  # 全セル 4
    cnt[0, ..., 0] = [4.0, 0.0]  # model 0: 揃え 4 target、逆揃え 0
    cnt[0, ..., 1] = [0.0, 4.0]  # 揃えの foil 0、逆揃えの foil 4 → P = 1
    cnt[1, ..., 0] = 2.0
    cnt[1, ..., 1] = 2.0  # 対の中は 4 セルすべて (対外 0)
    cnt[2, ..., 0] = 2.0
    cnt[2, ..., 1] = 2.0
    models = [(1.0, -1.0), (0.0, 0.0), (0.0, 0.0)]
    d = _decide(models, cell_counts=cnt)
    assert d.verdict == st.VERDICT_ESTABLISHED
    assert {(0, 1), (0, 2)} <= set(d.established)
    # 対外が無ければ感度条件も同じ対を通す
    assert {(0, 1), (0, 2)} <= set(d.sensitivity_ok)


def test_sensitivity_fails_when_outside_cells_can_flip() -> None:
    n = N_UNITS
    cnt = np.zeros((3, n, 2, 3))
    cnt[..., 2] = 4.0
    # model 0 は揃えで target 1・foil 0 (根拠が薄い)。対外 3 セルが最悪なら P < 0
    cnt[0, :, 0, 0] = 1.0
    cnt[0, :, 1, 1] = 1.0
    cnt[1, ..., 0] = 2.0
    cnt[1, ..., 1] = 2.0
    cnt[2, ..., 0] = 2.0
    cnt[2, ..., 1] = 2.0
    models = [(0.25, -0.25), (0.0, 0.0), (0.0, 0.0)]
    # 判定そのものは (1) にならない可能性があるので、感度条件の関数だけを直接見る
    d = st.worst_p_units(cnt[0], -1.0, 1.0) - st.worst_p_units(cnt[1], 1.0, -1.0)
    assert d.mean() < st.DELTA_MIN
    assert _decide(models, cell_counts=cnt).sensitivity_ok == ()


# ---------------------------------------------------------------- 判定表


def test_decide_invalid_and_not_computed() -> None:
    assert _decide([(0.5, 0.5)] * 3, invalid=True).verdict == st.VERDICT_INVALID
    assert (
        _decide([(0.5, 0.5)] * 3, not_computed=True).verdict == st.VERDICT_NOT_COMPUTED
    )
    # invalid が not_computed より先
    both = _decide([(0.5, 0.5)] * 3, invalid=True, not_computed=True)
    assert both.verdict == st.VERDICT_INVALID


def test_decide_not_qualified_below_three() -> None:
    d = _decide([(0.5, 0.5)] * 2)
    assert d.verdict == st.VERDICT_NOT_QUALIFIED
    assert d.model_p == (0.0, 0.0)
    # 入場 3 本のうち報告 2 本も資格不足 (外れた本数を数える)
    d2 = _decide([(0.5, 0.5)] * 2, n_entered=3)
    assert d2.verdict == st.VERDICT_NOT_QUALIFIED
    assert d2.n_excluded == 1


def test_decide_established() -> None:
    d = _decide([(0.5, -0.5), (0.25, 0.25), (0.25, 0.25)])
    assert d.verdict == st.VERDICT_ESTABLISHED
    assert set(d.established) == {(0, 1), (0, 2)}
    assert d.concentration is None
    assert d.lower_bounds["0-1"] > st.DELTA_MIN


def test_decide_calibrated_negative_and_subset() -> None:
    models = [(0.5, 0.5)] * 3
    assert _decide(models).verdict == st.VERDICT_NEGATIVE
    sub = _decide(models, n_entered=4, k=12)
    assert sub.verdict == st.VERDICT_NEGATIVE_SUBSET
    assert sub.n_excluded == 1


def test_decide_inconclusive() -> None:
    # model 0 の P が単位ごとに ±1、他は 0: 差の平均は 0 だが分散が大きく同等も言えない
    x = np.zeros((3, N_UNITS, 2, 4))
    x[0, ::2, 0, :] = 1.0
    x[0, ::2, 1, :] = -1.0
    x[0, 1::2, 0, :] = -1.0
    x[0, 1::2, 1, :] = 1.0
    halves = st.half_labels(st.main_r(N_UNITS // st.UNITS_PER_REP))
    d = st.decide(x, 6, halves, n_entered=3)
    assert d.verdict == st.VERDICT_INCONCLUSIVE


def test_decide_concentration_floor_and_ceiling() -> None:
    floor = _decide([(0.0, 0.0)] * 3)
    assert floor.concentration == "floor"
    ceil = _decide([(1.0, 1.0)] * 3)
    assert ceil.concentration == "ceiling"
    # 1 並びでも帯の外なら集中でない (両並びが同じ帯)
    assert _decide([(0.0, 0.0), (0.0, 0.0), (0.5, 0.0)]).concentration is None
    assert _decide([(1.0, 1.0), (1.0, 1.0), (1.0, 0.5)]).concentration is None
    # 集中の水準は入場の本数で決まる (報告が減っても入場の本数を使う)
    assert _decide([(0.0, 0.0)] * 3, n_entered=4, k=12).concentration == "floor"


def test_decide_k_consistency_value_errors() -> None:
    with pytest.raises(ValueError, match="K が入場集合"):
        _decide([(0.5, 0.5)] * 3, n_entered=4, k=11)
    with pytest.raises(ValueError, match="部分集合"):
        _decide([(0.5, 0.5)] * 4, n_entered=3, k=6)
    # 入場 3 本未満では K を検査しない
    assert _decide([(0.5, 0.5)] * 2, k=0).verdict == st.VERDICT_NOT_QUALIFIED


# ---------------------------------------------------------------- 資格


def _counts(**kv: int) -> list[int]:
    out = [0] * len(st.GROUPS)
    for k, v in kv.items():
        out[int(k[1:])] = v
    return out


def test_parse_rule_boundaries_exact_fractions() -> None:
    # 族内の差 3/40 ちょうどは落ちる (< 3/40)
    ok, _ = st.parse_rule(_counts(g0=3), 40)
    assert not ok
    assert st.parse_rule(_counts(g0=2), 40)[0]
    # 最大の ⊥ 率 1/5 ちょうどは通る (≤ 1/5)。族内の差を 3/40 未満にそろえる
    ok2, env2 = st.parse_rule(_counts(g0=8, g1=8), 40)
    assert ok2
    assert env2 == Fraction(1, 5)
    ok3, _ = st.parse_rule(_counts(g0=9, g1=9), 40)
    assert not ok3
    # 上限 = min(1/5, 最大 + 1/20)
    _, env = st.parse_rule(_counts(), 40)
    assert env == Fraction(1, 20)
    _, env_mid = st.parse_rule(_counts(g2=4, g3=4), 40)
    assert env_mid == Fraction(3, 20)


def test_parse_rule_uses_each_family_pair() -> None:
    # 族 (g2, g3) の差が 3/40 以上で落ちる (他の族では落ちない)
    assert not st.parse_rule(_counts(g2=0, g3=3), 40)[0]
    # 族をまたぐ差は見ない (g1 と g2 は別の族)
    assert st.parse_rule(_counts(g1=2, g2=0), 40)[0]


def test_parse_rule_validates_input() -> None:
    with pytest.raises(ValueError, match="8 群"):
        st.parse_rule([0] * 4, 40)
    with pytest.raises(ValueError, match="8 群"):
        st.parse_rule([0] * 8, 0)


def test_envelope_is_strictly_greater() -> None:
    env = Fraction(1, 20)
    assert not st.envelope_exceeded(_counts(g0=2), 40, env)  # 2/40 = 1/20 ちょうど
    assert st.envelope_exceeded(_counts(g0=3), 40, env)
    assert st.envelope_exceeded(_counts(g7=3), 40, env)  # どの群でも
    with pytest.raises(ValueError, match="8 群"):
        st.envelope_exceeded([0] * 4, 40, env)


def test_qualify_order() -> None:
    bad = tuple(_counts(g0=9, g1=9))
    good = tuple(_counts())
    assert (
        st.qualify(st.ModelPilot(lookup_ok=False, bot_counts=bad, bot_n=40))
        == st.REASON_LOOKUP
    )
    assert (
        st.qualify(st.ModelPilot(lookup_ok=True, bot_counts=bad, bot_n=40))
        == st.REASON_PARSE
    )
    assert (
        st.qualify(st.ModelPilot(lookup_ok=True, bot_counts=good, bot_n=40))
        == st.ENTERED
    )


def test_n_tests() -> None:
    assert [st.n_tests(m) for m in (0, 2, 3, 4, 6)] == [0, 0, 6, 12, 30]


# ---------------------------------------------------------------- 割付・予算


def test_r_candidates_and_budget() -> None:
    cand = st.r_candidates()
    assert cand[-1] == 204
    assert all(r % (2 * st.CYCLE) == 0 for r in cand)
    assert st.budget_ok(cand[-1])
    assert not st.budget_ok(cand[-1] + 2 * st.CYCLE)
    cost = st.cost_seconds(cand[-1])
    assert cost["main"] == 204 * st.CALLS_PER_REP * st.SEC_PER_CALL
    assert cost["main"] <= st.BUDGET_SECONDS


def test_allocation_ok() -> None:
    assert st.check_allocation(204, STAGE2_MAIN_R) == []
    assert st.check_allocation(24, STAGE2_MAIN_R) == []


def test_allocation_negative_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    # R が 2 巡の倍数でない
    assert any("not a multiple of 6" in e for e in st.check_allocation(205, 138))
    # 上限
    assert any("exceeds the seed limit" in e for e in st.check_allocation(600, 138))
    # 使用済みと重なる (段 2 の本走が長いとした場合)
    assert any("overlaps used" in e for e in st.check_allocation(204, 300))
    # 始点が 1 巡の倍数でない
    monkeypatch.setattr(st, "MAIN_R0", 475)
    assert any("r0 is not a multiple" in e for e in st.check_allocation(204, 138))
    # pilot と本走の重なり
    monkeypatch.setattr(st, "MAIN_R0", 468)
    assert "pilot and main r ranges overlap" in st.check_allocation(204, 138)
    monkeypatch.setattr(st, "MAIN_R0", 474)
    # 刻み: pilot が 3 の倍数でない (R_PILOT を 10 に)
    monkeypatch.setattr(st, "R_PILOT", 10)
    assert any(
        "pilot: R is not a multiple of 3" in e for e in st.check_allocation(204, 138)
    )
    monkeypatch.setattr(st, "R_PILOT", 12)
    # pilot が使用済みに重なる
    monkeypatch.setattr(st, "PILOT_R0", 300)
    assert "pilot: r range overlaps used records" in st.check_allocation(204, 138)


def test_stage2_r_in_gate() -> None:
    gate = json.loads(GATE.read_text(encoding="utf-8"))
    assert gate["batteries"]["O_time"]["R"] == STAGE2_MAIN_R


def test_seed_disjoint_from_stage2_and_stage30() -> None:
    gate_r = json.loads(GATE.read_text(encoding="utf-8"))["batteries"]["O_time"]["R"]
    for stage2_r in (gate_r, STAGE2_MAIN_R):
        used = st.stage2_seeds(stage2_r)
        mine: set[int] = set()
        for u in st.units_for(st.pilot_r() + st.main_r(204)):
            mine.add(st.unit_seed(u))
        for u in st.units_for(st.m0_r()):
            mine.add(st.m0_seed(u))
        assert mine
        assert not (mine & used)
    # 段 3-0 の表の r (900…) と、段 2 の本走 [324, 462) も使用済みに入る
    r_used = st.stage2_used_r(STAGE2_MAIN_R)
    assert 900 in r_used
    assert 461 in r_used
    assert 462 not in r_used


# ---------------------------------------------------------------- R の選定 (合成データ)


def _pilot(
    rng: np.random.Generator, offsets: list[np.ndarray], sd: list[float]
) -> np.ndarray:
    """(M, 144) の合成 pilot: 項目 (rep 内の位置) ごとの水準 + 単位ごとの雑音."""
    rows = []
    for off, s in zip(offsets, sd, strict=True):
        noise = rng.normal(0.0, s, size=144) if s > 0 else np.zeros(144)
        rows.append(np.tile(off, 12) + noise)
    return np.stack(rows)


def test_select_r_both() -> None:
    rng = np.random.default_rng(1)
    z = np.zeros(12)
    alt = np.where(np.arange(12) % 2 == 0, 0.5, -0.5)
    pilot = _pilot(rng, [alt, -alt, z], [0.01, 0.01, 0.01])
    sel = st.select_r(pilot, st.n_tests(3), n_sims=40, candidates=[24])
    assert sel.gate == st.GATE_GO
    assert sel.rule == st.R_RULE_BOTH
    assert sel.r == 24
    assert sel.pair == (0, 1)
    assert sel.rows[0].negative_ok


def test_select_r_power_only() -> None:
    rng = np.random.default_rng(2)
    z = np.zeros(12)
    alt = np.where(np.arange(12) % 2 == 0, 0.8, -0.8)
    # 0 対 1 は項目の水準だけが逆向きに違う (生の分散が最大・中心化で残差 0)。
    # → (1) は通る。
    # モデル 2 の雑音が大きく (生の分散は 0 対 1 より小さい)、(2) は通らない
    pilot = _pilot(rng, [alt, -alt, z], [0.0, 0.0, 0.9])
    sel = st.select_r(pilot, st.n_tests(3), n_sims=40, candidates=[24])
    assert sel.pair == (0, 1)
    assert sel.gate == st.GATE_GO
    assert sel.rule == st.R_RULE_POWER_ONLY
    assert sel.r == 24
    assert not sel.rows[0].negative_ok


def test_select_r_stop_power() -> None:
    rng = np.random.default_rng(3)
    z = np.zeros(12)
    pilot = _pilot(rng, [z, z, z], [1.0, 1.0, 1.0])
    sel = st.select_r(pilot, st.n_tests(3), n_sims=40, candidates=[6, 12])
    assert sel.gate == st.GATE_STOP_POWER
    assert sel.r is None
    assert sel.rule is None
    assert len(sel.rows) == 2


# ---------------------------------------------------------------- Codex r1 の反映


def _by_r(pattern: list[float]) -> np.ndarray:
    """(144,) の pilot: r ごとの値 (12 r) を全 12 単位に置く (r が外側)."""
    return np.repeat(np.array(pattern, dtype=float), 12)


SKEW = [1.0, 1.0, 1.0] + [
    -1.0 / 3.0
] * 9  # 項目の平均 0、中心化した残差は +2.07 と −0.52


def test_clipped_mean_matches_definition() -> None:
    """DR-1: 期待平均 = pilot の全単位の clip(b + e, −1, 1) の平均 (層は等重み)."""
    e = (_by_r(SKEW) - 0.0) * 1.55
    st_p = np.tile(np.arange(12), 12)
    st_m = np.tile(np.arange(12), 24)
    for b in (-0.7, 0.0, 0.4):
        ref = float(np.clip(b + e, -1.0, 1.0).mean())
        assert abs(st._clipped_mean_p(e, st_p, st_m, b) - ref) < 1e-12


def test_negative_injection_skewed_clip_keeps_pair_means_zero() -> None:
    """HIGH-1・DR-1: 片側だけ clip される残差でも、検定した対差の平均が 0 の近く.

    段 2 の型 (残差の対差を作ってから [−2, 2] に clip) では、この pilot の
    対 (0, 1) の対差の平均は約 −0.13 になる。各モデルの b_m を抽出で足さない・
    期待平均の clip を外す、のどちらでも 0 からずれる。
    """
    a = _by_r(SKEW)
    pilot = np.stack([a, -a, np.zeros(144)])
    neg = st.spike_negative_equal(
        pilot, st.n_tests(3), 24, np.random.default_rng(0), n_sims=200
    )
    assert neg.calibrated
    assert neg.max_abs_pair is not None
    assert neg.max_abs_pair < 1e-6
    assert all(abs(x - neg.target) < 1e-6 for x in neg.expected)
    assert len(neg.realized_pair_means) == 6
    assert max(abs(x) for x in neg.realized_pair_means) < 0.01


def test_negative_injection_shares_unit_indices() -> None:
    """DR-1: 同じ pilot の 2 モデルは、同じ単位の添字の抽出で対差が全 sim で 0."""
    a = _by_r(SKEW)
    pilot = np.stack([a, a.copy(), np.zeros(144)])
    neg = st.spike_negative_equal(
        pilot, st.n_tests(3), 24, np.random.default_rng(1), n_sims=50
    )
    assert neg.realized_pair_means[0] == 0.0  # 順序対 (0, 1)


def test_negative_injection_solves_with_large_residuals() -> None:
    """DR-2: |e| > 1 の二峰のモデルと −1 のモデル 5 本でも較正に失敗しない."""
    bimodal = _by_r([1.0, -1.0] * 6)
    pilot = np.stack([bimodal] + [-np.ones(144)] * 5)
    neg = st.spike_negative_equal(
        pilot, st.n_tests(6), 24, np.random.default_rng(2), n_sims=5
    )
    assert neg.calibrated
    assert neg.max_abs_pair is not None
    assert neg.max_abs_pair < 1e-6


def test_read_stage2_main_r_checks_seal(tmp_path: Path) -> None:
    """LOW-7: 段 2 の gate.json は manifest_main の封印と照合してから R を読む."""
    assert st.read_stage2_main_r(_REPO_ROOT) == STAGE2_MAIN_R
    base = tmp_path / st.STAGE2_DIR
    (base / "results" / "pilot").mkdir(parents=True)
    src = _REPO_ROOT / st.STAGE2_DIR
    (base / "manifest_main.json").write_bytes((src / "manifest_main.json").read_bytes())
    gate = json.loads(GATE.read_text(encoding="utf-8"))
    gate["batteries"]["O_time"]["R"] = 6
    (base / "results" / "pilot" / "gate.json").write_text(
        json.dumps(gate), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="封印"):
        st.read_stage2_main_r(tmp_path)
    with pytest.raises(ValueError, match="封印"):
        st.check_allocation_sealed(tmp_path, 204)
    assert st.check_allocation_sealed(_REPO_ROOT, 204) == []


def test_new_seeds_are_distinct_per_unit() -> None:
    """LOW-7: 段 3-2 の新しい単位はそれぞれ別の seed (8 セルだけが共有する)."""
    units = st.units_for(st.pilot_r() + st.main_r(204))
    seeds = [st.unit_seed(u) for u in units]
    assert len(set(seeds)) == len(units)
    m0 = st.units_for(st.m0_r())
    m0_seeds = [st.m0_seed(u) for u in m0]
    assert len(set(m0_seeds)) == len(m0)
    assert not set(seeds) & set(m0_seeds)
