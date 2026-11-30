"""判別性 gate 段 3-2 の見取り図と fixture の差の点検."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scripts import benchmark_stage2_stats as s2
from scripts import benchmark_stage3_sim as sm
from scripts import benchmark_stage3_stats as st

_REPO_ROOT = Path(__file__).resolve().parents[2]
SKETCH = _REPO_ROOT / "experiments/20261130-benchmark-stage3-main/results/sketch.json"
NOISE = {n[0]: n for n in sm.NOISE}


def _cell_scores(num: np.ndarray) -> np.ndarray:
    """(M, 2, n) の対の和 S (∈ [−2, 2]) → (M, n, 2, 4) のセルの得点 (和 = 2 S)."""
    m, _, n = num.shape
    out = np.zeros((m, n, 2, 4))
    for k in range(4):
        out[..., k] = np.sign(num.transpose(0, 2, 1)) * (
            np.abs(num.transpose(0, 2, 1)) * 2 > k
        )
    return out


# ---------------------------------------------------------------- 構成


def test_noise_rows_and_best_row() -> None:
    assert len(sm.NOISE) == 12
    assert sm.NOISE[0][0] == sm.BEST_NOISE == "low_crn_oshared"
    assert {n[0] for n in sm.NOISE} >= {"mid_indep_oindep", "high_crn_oindep"}


def test_r_grid_matches_budget_cap() -> None:
    assert sm.R_GRID[-1] == st.r_candidates()[-1] == 204
    assert 138 in sm.R_GRID
    assert all(r % (2 * st.CYCLE) == 0 for r in sm.R_GRID)


def test_shapes_cover_the_registered_forms() -> None:
    names = set(sm.shapes())
    for need in (
        "all_equal_p0",
        "all_equal_p05",
        "one_diff_boundary",
        "one_diff_2dmin",
        "monotone",
        "family",
        "ties",
        "q_only",
        "p_q_corr",
        "floor_all",
        "floor_one",
        "ceiling_all",
        "ceiling_one",
        "select_3",
        "select_4",
        "select_5",
        "drop_diff",
        "drop_equal",
        "drop_to_2",
        "rule_bot_diff",
        "rule_bot_all",
    ):
        assert need in names


def test_shape_target_p() -> None:
    sh = sm.shapes()
    assert sm.true_p(sh["all_equal_p05"]) == pytest.approx([0.5] * 6)
    assert sm.true_p(sh["one_diff_2dmin"]) == pytest.approx([0.0] * 5 + [0.2])
    assert sm.true_p(sh["monotone"]) == pytest.approx(
        [-0.2 + 0.08 * i for i in range(6)]
    )
    assert sm.true_p(sh["ties"]) == pytest.approx([0, 0, 0.1, 0.1, 0.2, 0.2])
    assert sm.true_p(sh["q_only"]) == pytest.approx([0.0] * 5 + [0.2])
    assert sm.true_p(sh["p_q_corr"]) == pytest.approx([0.04 * i for i in range(6)])
    assert sm.true_p(sh["ceiling_one"]) == pytest.approx([0.0] * 5 + [0.2])
    assert sm.true_p(sh["floor_one"]) == pytest.approx([0.0] * 5 + [0.2])
    # ⊥ を含む真の P は (1 − b)·P
    assert sm.true_p(sh["rule_bot_diff"])[5] == pytest.approx(0.81 * 0.2)


def test_shape_fixed_g_is_consistent() -> None:
    """固定の g は |C| ≤ g。q_only は r = 0.9 固定・p_q_corr は r = 0.8 固定."""
    sh = sm.shapes()
    for sname in ("q_only", "p_q_corr"):
        s = sh[sname]
        for gk, ck in (("g_al", "c_al"), ("g_anti", "c_anti")):
            for g, c in zip(s[gk], s[ck], strict=True):
                assert abs(c) <= g + 1e-12
    q = sh["q_only"]
    assert q["c_anti"][5] / q["g_anti"][5] == pytest.approx(2 * 0.9 - 1)
    assert q["c_al"][5] / q["g_al"][5] == pytest.approx(2 * 0.9 - 1)
    pq = sh["p_q_corr"]
    for g, c in zip(pq["g_al"], pq["c_al"], strict=True):
        assert c / g == pytest.approx(2 * 0.8 - 1)


@pytest.mark.parametrize("noise", sm.NOISE, ids=lambda n: n[0])
def test_shrunk_h_keeps_probabilities_valid(
    noise: tuple[str, float, float, str, str],
) -> None:
    _, h, e, _, _ = noise
    for sname, shape in sm.shapes().items():
        hh = sm._shrunk_h(shape, h)
        assert 0.0 <= hh <= h
        for gk, ck in (("g_al", "c_al"), ("g_anti", "c_anti")):
            for i, c in enumerate(shape[ck]):
                g = sm._engagement((shape.get(gk) or [None] * 6)[i], c, hh, e)
                assert g <= 1.0 + 1e-12, sname
                assert abs(c) + hh <= g + 1e-12, sname
                assert abs(c) + hh <= 1.0 + 1e-12, sname


# ---------------------------------------------------------------- 生成


@pytest.mark.parametrize(
    "noise_name", ["low_crn_oshared", "mid_indep_oindep", "high_crn_oindep"]
)
@pytest.mark.parametrize(
    "sname",
    [
        "one_diff_2dmin",
        "q_only",
        "p_q_corr",
        "ceiling_one",
        "floor_one",
        "rule_bot_all",
    ],
)
def test_generator_hits_the_target_c(sname: str, noise_name: str) -> None:
    shape = sm.shapes()[sname]
    _, h, e, mc, oc = NOISE[noise_name]
    num = sm.generate(shape, h, e, mc, oc, 24, np.random.default_rng(8), 300)
    assert num.shape == (300, 6, 2, 24 * st.UNITS_PER_REP)
    assert num.min() >= -2
    assert num.max() <= 2
    assert sm._calibration(num, shape) < 0.01


def test_coupling_axes() -> None:
    """crn × oshared で同じ C のモデル・並びは同じ値、indep × oindep では別の値."""
    shape = sm.shapes()["all_equal_p0"]
    a = sm.generate(shape, 0.2, 0.3, "crn", "oshared", 12, np.random.default_rng(1), 4)
    assert np.array_equal(a[:, 0, 0], a[:, 1, 1])
    assert np.array_equal(a[:, 0, 0], a[:, 5, 1])
    b = sm.generate(shape, 0.2, 0.3, "crn", "oindep", 12, np.random.default_rng(1), 4)
    assert np.array_equal(b[:, 0, 0], b[:, 3, 0])
    assert not np.array_equal(b[:, 0, 0], b[:, 0, 1])
    c = sm.generate(
        shape, 0.2, 0.3, "indep", "oshared", 12, np.random.default_rng(1), 4
    )
    assert np.array_equal(c[:, 0, 0], c[:, 0, 1])
    assert not np.array_equal(c[:, 0, 0], c[:, 1, 0])
    d = sm.generate(shape, 0.2, 0.3, "indep", "oindep", 12, np.random.default_rng(1), 4)
    assert not np.array_equal(d[:, 0, 0], d[:, 0, 1])
    assert not np.array_equal(d[:, 0, 0], d[:, 1, 0])


def test_best_row_has_exactly_zero_p_when_c_equal() -> None:
    shape = sm.shapes()["all_equal_p0"]
    num = sm.generate(
        shape, 0.0, 0.0, "crn", "oshared", 12, np.random.default_rng(1), 5
    )
    assert np.array_equal(num[:, :, 0], num[:, :, 1])


# ----------------------------------------------------- 判定 (まとめて) = decide


@pytest.mark.parametrize(
    ("sname", "noise_name"),
    [
        ("one_diff_2dmin", "low_crn_oshared"),
        ("one_diff_2dmin", "mid_indep_oindep"),
        ("all_equal_p0", "mid_indep_oindep"),
        ("all_equal_p05", "high_indep_oindep"),
        ("floor_all", "low_crn_oshared"),
        ("ceiling_all", "low_crn_oshared"),
        ("select_3", "mid_crn_oindep"),
        ("family", "mid_indep_oshared"),
    ],
)
def test_batch_matches_decide(sname: str, noise_name: str) -> None:
    """見取り図の (N,) 本まとめた判定が、stats.decide の 1 本ずつの判定と一致する."""
    shape = sm.shapes()[sname]
    _, h, e, mc, oc = NOISE[noise_name]
    r_main = 24
    num = sm.generate(shape, h, e, mc, oc, r_main, np.random.default_rng(7), 6)
    m = num.shape[1]
    k = st.n_tests(m)
    fl = sm.batch_flags(num, k, m, r_main)
    verdict = s2.classify(fl["est"], fl["rep"], fl["equiv"], fl["concentrated"])
    halves = st.half_labels(st.main_r(r_main))
    for i in range(num.shape[0]):
        d = st.decide(_cell_scores(num[i]), k, halves, n_entered=m)
        assert d.verdict == verdict[i]
        assert (d.concentration is not None) == bool(fl["concentrated"][i])
        want = {
            (a, b)
            for (a, b), keep in zip(
                s2.ordered_pairs(m), fl["est"][i] & fl["rep"][i], strict=True
            )
            if keep
        }
        if d.verdict == st.VERDICT_ESTABLISHED:
            assert set(d.established) == want


def test_batch_matches_decide_with_dropped_model() -> None:
    """入場の本数で K と集中の水準が決まり、報告集合で判定する (drop)."""
    shape = sm.shapes()["drop_equal"]
    r_main = 24
    num = sm.generate(
        shape, 0.2, 0.3, "indep", "oindep", r_main, np.random.default_rng(3), 4
    )
    keep = [1, 2, 3, 4, 5]
    k = st.n_tests(6)
    fl = sm.batch_flags(num[:, keep], k, 6, r_main)
    verdict = s2.classify(fl["est"], fl["rep"], fl["equiv"], fl["concentrated"])
    halves = st.half_labels(st.main_r(r_main))
    for i in range(4):
        d = st.decide(_cell_scores(num[i][keep]), k, halves, n_entered=6)
        expect = verdict[i]
        if expect == st.VERDICT_NEGATIVE:
            expect = st.VERDICT_NEGATIVE_SUBSET
        assert d.verdict == expect
        assert d.n_excluded == 1


def test_cell_scores_helper_roundtrip() -> None:
    num = np.array([[[2, -1, 0, 1], [-2, 1, 0, 0]]])  # (1, 2, 4)
    cells = _cell_scores(num)
    c_al, c_anti = st.order_scores(cells[0])
    assert list(c_al) == [1.0, -0.5, 0.0, 0.5]
    assert list(c_anti) == [-1.0, 0.5, 0.0, 0.0]


# ---------------------------------------------------------------- 点・止める条件


def test_point_reports_rates() -> None:
    r = sm.point(
        sm.shapes()["one_diff_2dmin"], sm.NOISE[0], 24, np.random.default_rng(1), 50
    )
    assert r["P1"] + r["P2"] + r["P3"] == pytest.approx(1.0)
    assert r["negative_size_applies"]
    assert r["K"] == 30
    assert r["P1_pair"] is not None


def test_point_is_deterministic() -> None:
    shape = sm.shapes()["rule_bot_all"]
    a = sm.point(shape, NOISE["mid_indep_oindep"], 24, np.random.default_rng(5), 40)
    b = sm.point(shape, NOISE["mid_indep_oindep"], 24, np.random.default_rng(5), 40)
    assert a == b


def test_pair_power_is_undefined_without_a_true_difference() -> None:
    r = sm.point(
        sm.shapes()["all_equal_p0"], sm.NOISE[0], 24, np.random.default_rng(8), 20
    )
    assert r["P1_pair"] is None


def test_drop_rows_use_pilot_k_and_reported_set() -> None:
    sh = sm.shapes()
    r = sm.point(sh["drop_diff"], sm.NOISE[0], 24, np.random.default_rng(2), 30)
    assert r["K"] == 12  # pilot の入場 4 本
    assert r["entered_models"] == 4
    assert r["reported_models"] == 3
    assert not r["negative_size_applies"]  # 残りの 3 本は P が同じ
    r2 = sm.point(sh["drop_to_2"], sm.NOISE[0], 24, np.random.default_rng(3), 20)
    assert r2["P_not_qualified"] == 1.0
    assert r2["P1"] == 0.0
    assert r2["P1_pair"] is None


def test_rule_rows_apply_registered_rules_per_trial() -> None:
    r = sm.point(
        sm.shapes()["rule_bot_all"], sm.NOISE[0], 24, np.random.default_rng(6), 200
    )
    assert r["P1"] + r["P2"] + r["P3"] + r["P_not_qualified"] == pytest.approx(1.0)
    assert 0 <= r["reported_models"] <= r["entered_models"] <= 6
    used = sum(r["K_counts"].values())
    assert used + round(r["P_not_qualified"] * 200) == 200
    # ⊥ 0.18 の 6 本・8 群: 全群で 1/5 以下かつ族内の差 < 3/40 になる確率は小さい
    assert r["entered_models"] < 3


def test_rule_rows_diff_shape_enters_most_models() -> None:
    r = sm.point(
        sm.shapes()["rule_bot_diff"], sm.NOISE[0], 24, np.random.default_rng(6), 200
    )
    assert r["entered_models"] > 4  # ⊥ 0 の 5 本はほぼ必ず入場
    assert r["max_calibration_err"] < 0.02


def _fake_row(shape: str, noise: str, r: int, pair: float) -> dict[str, Any]:
    return {"shape": shape, "noise": noise, "R": r, "P1": pair, "P1_pair": pair}


def test_door_close_uses_best_row_top_r_and_two_dmin() -> None:
    top = sm.R_GRID[-1]
    rows = [
        _fake_row(sm.DOOR_SHAPE, sm.BEST_NOISE, top, 0.79),
        _fake_row(sm.DOOR_SHAPE, sm.BEST_NOISE, sm.R_GRID[0], 1.0),
        _fake_row(sm.DOOR_SHAPE, "high_indep_oindep", top, 1.0),
        _fake_row("all_equal_p0", sm.BEST_NOISE, top, 1.0),
    ]
    d = sm.door_close(rows)
    assert d["R"] == top
    assert d["reaches_power"] is False
    rows[0]["P1_pair"] = 0.80
    assert sm.door_close(rows)["reaches_power"] is True
    assert d["budget_cap_R"] == 204


def test_detection_prob_is_exact() -> None:
    assert sm.detection_prob(2000, 146, 0.15) > 0.999
    assert sm.detection_prob(2000, 146, 0.05) < 0.01


# ---------------------------------------------------------------- 出力


def test_dumps_is_canonical() -> None:
    text = sm.dumps({"b": 1.0 / 3.0, "a": [0.1 + 0.2, None, "日本語"]})
    assert "\r" not in text
    assert text.endswith("\n")
    assert '"a"' in text.split('"b"')[0]
    assert "0.333333333333" in text
    assert "0.30000000000000004" not in text
    assert "日本語" in text


needs_sketch = pytest.mark.skipif(
    not SKETCH.is_file(), reason="sketch.json not generated"
)


@needs_sketch
def test_committed_sketch_shape_and_conclusion() -> None:
    sk = json.loads(SKETCH.read_text(encoding="utf-8"))
    assert len(sk["rows"]) == len(sm.R_GRID) * len(sm.shapes()) * len(sm.NOISE)
    assert sk["door_close_any"] is (not sk["door_close"]["reaches_power"])
    assert sk["door_close"]["R"] == 204
    assert sk["size_points"] == 2 * len(sk["rows"])


@needs_sketch
def test_committed_sketch_rows_recompute_exactly() -> None:
    """数点を同じ seed で再計算して、sketch.json の行と一致する (決定性)."""
    sk = json.loads(SKETCH.read_text(encoding="utf-8"))
    n_sims = sk["params"]["n_sims"]
    for sname, noise_i, r in (
        ("one_diff_2dmin", 0, 24),
        ("rule_bot_diff", 7, 24),
        ("drop_equal", 5, 24),
    ):
        got = json.loads(sm.dumps(sm._run_point((sname, noise_i, r, n_sims))))
        want = next(
            x
            for x in sk["rows"]
            if x["shape"] == sname
            and x["noise"] == sm.NOISE[noise_i][0]
            and x["R"] == r
        )
        assert got == want


@needs_sketch
def test_render_is_deterministic_and_complete() -> None:
    sk = json.loads(SKETCH.read_text(encoding="utf-8"))
    fx = sm.fixture_diffs()
    a1, b1 = sm.render(sk, fx)
    a2, b2 = sm.render(sk, fx)
    assert (a1, b1) == (a2, b2)
    for sname in sm.shapes():
        assert f"| {sname} |" in a1
    assert "表 1" in a1
    assert "表 2" in a1
    assert "表 3" in a1
    assert "枝ごとの size" in a1
    assert "all_equal_p0" in a1
    assert "出典" in b1


# ---------------------------------------------------------------- fixture の差


def test_fixture_diffs_from_order_table() -> None:
    fx = sm.fixture_diffs()
    assert fx["r_range"] == [900, 924]
    assert "900" in fx["scope"]
    assert set(fx["excluded_positive_controls"]) == {
        "follow_newer",
        "follow_older",
        "newer_in_asc_only",
    }
    assert not set(fx["excluded_positive_controls"]) & set(fx["policy_P"])
    pairs = fx["pairs_over_delta_min"]
    assert {
        "high": "digit_plus_position",
        "low": "digit_is_1",
        "diff": 1.0,
    } in pairs
    assert all(p["diff"] > st.DELTA_MIN for p in pairs)
    assert not any(p["high"] == p["low"] for p in pairs)
    # 位置の方策は別枠 (later_probe_row の P = +1)
    assert "later_probe_row" in fx["position_policy_P"]
    assert len(fx["pairs_over_delta_min_with_position"]) > len(pairs)
    assert fx["source"]["sha256"]


# ---------------------------------------------------------------- Codex r1 の反映


def test_floor_opposite_true_delta() -> None:
    shape = sm.shapes()["floor_opposite"]
    p = sm.true_p(shape)
    assert p == pytest.approx([0.08] * 3 + [-0.08] * 3)
    deltas = [a - b for a in p for b in p]
    assert max(deltas) == pytest.approx(0.16)
    assert max(deltas) >= st.EQUIV
    # 全モデルの C が床の帯の中
    assert all(abs(c) < 0.1 for c in [*shape["c_al"], *shape["c_anti"]])
    # (2) の size の対象 (真の |Δ| ≥ 0.10)
    r = sm.point(shape, sm.NOISE[0], 24, np.random.default_rng(1), 20)
    assert r["negative_size_applies"] is True


def _fake_sk() -> dict[str, Any]:
    names = ["all_equal_p0", "all_equal_p05", sm.DOOR_SHAPE, "one_diff_boundary"]
    grid = [24, 204]
    rows = [
        {
            "shape": s,
            "noise": nz[0],
            "R": r,
            "P1": 0.5,
            "P2": 0.25,
            "P3": 0.25,
            "P_not_qualified": 0.0,
            "P1_pair": 0.5,
            "P2_upper95": 0.3,
            "false_establish": 0,
            "false_negative": 0,
            "false_establish_upper95": 0.001,
            "false_negative_upper95": 0.001,
            "max_calibration_err": 0.001,
            "concentrated": 0.37,
            "negative_size_applies": True,
        }
        for r in grid
        for s in names
        for nz in sm.NOISE
    ]
    return {
        "params": {"n_sims": 2000, "r_grid": grid, "shapes": {n: {} for n in names}},
        "size_points": len(rows) * 2,
        "size_accept_max": 146,
        "size_ok": True,
        "door_close_any": False,
        "door_close": {
            "R": 204,
            "units": 2448,
            "P1": 1.0,
            "P1_pair": 1.0,
            "reaches_power": True,
            "hours_8b": 2.95,
            "budget_cap_R": 204,
        },
        "mc_detection": {"0.075": 0.6, "0.1": 1.0, "0.15": 1.0},
        "rows": rows,
    }


def _fake_fx() -> dict[str, Any]:
    return {
        "source": {"path": "x", "sha256": "0" * 64},
        "scope": "s",
        "excluded_positive_controls": [],
        "n_policies": 1,
        "max_abs_P": 0.0,
        "policy_P": {"a": 0.0},
        "pairs_over_delta_min": [],
        "pairs_over_delta_min_with_position": [],
    }


def test_render_picks_negative_representative_from_applicable_rows_only() -> None:
    sk = _fake_sk()
    # 対象外の点 (真の |Δ| < 0.10) の誤った否定が大きくても代表にしない
    bad = next(x for x in sk["rows"] if x["shape"] == "all_equal_p0")
    bad["false_negative"] = 99
    bad["negative_size_applies"] = False
    good = next(
        x
        for x in sk["rows"]
        if x["shape"] == "all_equal_p05"
        and x["R"] == 204
        and x["noise"] == "mid_crn_oindep"
    )
    good["false_negative"] = 5
    bad2 = next(
        x for x in sk["rows"] if x["shape"] == "one_diff_boundary" and x["R"] == 24
    )
    bad2["false_establish"] = 3
    bad2["noise"] = "high_crn_oindep"
    text, _ = sm.render(sk, _fake_fx())
    assert "最大 5 / 2000 (R 204・all_equal_p05・mid_crn_oindep)" in text
    assert "99 / 2000" not in text
    # 境界の形の両枝の最大と点
    assert "境界の形" in text
    assert "最大 3 / 2000 (R 24・one_diff_boundary・high_crn_oindep)" in text
    # 表 3 の全セルに集中の検出率
    assert text.count("(集中 0.37)") >= 2 * 4 - 0  # 4 形 × 2 雑音
