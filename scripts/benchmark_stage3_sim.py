"""判別性 gate 段 3-2 — 見取り図 (CPU、実データの前) と fixture の差の点検。

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md``。判定式は
``benchmark_stage3_stats`` (と、そこが使う段 2 の検定・``classify``) と同値で、単位の値の分布を
度数で持ち、同じ検定を (N,) 本まとめて計算する (``tests/test_benchmark_stage3_prereg`` が
``stats.decide`` との一致を検査する)。

生成の模型:
- 単位 = 並びごとの対 2 個の平均 (n_p = 2)。対の値 ∈ {+1, 0, −1} (0 は相殺・⊥・Ω 内の残り)。
- モデル m・並び o の真の得点 C_o と相殺しない率 g_o から、単位 u の平均 μ = C_o + h·z_u、
  P(+1) = (g + μ) / 2・P(−1) = (g − μ) / 2。g の既定は min(1, |C_o| + h + e)。
  h は |μ| ≤ g ≤ 1 を保つように縮める (全モデル・全並びで共通の h)。z_u = ±1 は単位の順に交互で、
  2 並びで共有する (同じ単位の難しさ)。
- 結合は 2 軸: モデル間 {crn, indep}、並び間 {oshared, oindep}。
- 単位の P_u = (al の対の和 − anti の対の和) / 4、x_u = P_u(a) − P_u(b) は 1/4 刻みで [−2, 2]。

使い方: ``python -m scripts.benchmark_stage3_sim --out <dir>`` (``PYTHONDONTWRITEBYTECODE=1``)。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Final

import numpy as np
from scripts import benchmark_stage2_stats as s2
from scripts import benchmark_stage3_stats as st

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent

N_SIMS: Final[int] = 2000
SIM_SEED: Final[int] = 20261130
R_GRID: Final[tuple[int, ...]] = (24, 72, 138, 204)
BASE: Final[float] = 0.3  # T 基準 (C_al + C_anti) / 2
N_PAIRS: Final[int] = 2  # 単位あたりの対 (O_time と同じ)
N_MODELS: Final[int] = 6
PLAN_GAP: Final[float] = s2.PLAN_GAP  # 0.20 = 2 Δ_min
SCALE: Final[int] = 4  # P_u の刻み (1/4)

# 雑音の水準 (h, e) = 段 2 と同じ。結合の 2 軸。行 = 3 × 2 × 2 = 12
LEVELS: Final[tuple[tuple[str, float, float], ...]] = (
    ("low", 0.0, 0.0),
    ("mid", 0.2, 0.3),
    ("high", 0.3, 1.0),
)
MODEL_COUPLINGS: Final[tuple[str, ...]] = ("crn", "indep")
ORDER_COUPLINGS: Final[tuple[str, ...]] = ("oshared", "oindep")
NOISE: Final[tuple[tuple[str, float, float, str, str], ...]] = tuple(
    (f"{lv}_{mc}_{oc}", h, e, mc, oc)
    for lv, h, e in LEVELS
    for mc in MODEL_COUPLINGS
    for oc in ORDER_COUPLINGS
)
BEST_NOISE: Final[str] = "low_crn_oshared"  # 最も有利な行 (door-close の判定に使う)
DOOR_SHAPE: Final[str] = "one_diff_2dmin"
TABLE3_NOISES: Final[tuple[str, ...]] = ("mid_indep_oindep", BEST_NOISE)

# 資格・除外の規則を当てる行の呼び出しの数: 群あたり (pilot の R_PILOT 全体 / 本走の 1 replicate)
GROUP_CALLS_PILOT: Final[int] = st.R_PILOT * st.UNITS_PER_REP  # 144
GROUP_CALLS_PER_R: Final[int] = st.UNITS_PER_REP  # 12


# ------------------------------------------------------------ 形


def _from_p(p: list[float], t: float = BASE) -> dict[str, Any]:
    """T 基準 t と P から C_al = t + P・C_anti = t − P (P = (C_al − C_anti) / 2)."""
    return {
        "c_al": [round(t + x, 10) for x in p],
        "c_anti": [round(t - x, 10) for x in p],
    }


def shapes() -> dict[str, dict[str, Any]]:
    """形。c_al・c_anti = 真の C。g_al・g_anti = 相殺しない率 (None なら既定)。drop = 本走で外す。bot = ⊥ の率."""
    six = N_MODELS
    out: dict[str, dict[str, Any]] = {
        "all_equal_p0": _from_p([0.0] * six),
        "all_equal_p05": _from_p([0.5] * six),
        "one_diff_boundary": _from_p([0.0] * 5 + [s2.DELTA_MIN]),
        "one_diff_2dmin": _from_p([0.0] * 5 + [PLAN_GAP]),
        "monotone": _from_p([round(-0.2 + 0.08 * i, 10) for i in range(six)]),
        "family": _from_p([0.0] * 4 + [PLAN_GAP] * 2),
        "ties": _from_p([0.0, 0.0, 0.1, 0.1, 0.2, 0.2]),
        # P が q (相殺しない率) の変化だけで生じる: 全モデルで r = 0.9 固定
        "q_only": {
            "c_al": [0.8] * six,
            "c_anti": [0.8] * 5 + [0.4],
            "g_al": [1.0] * six,
            "g_anti": [1.0] * 5 + [0.5],
        },
        "floor_all": {"c_al": [0.0] * six, "c_anti": [0.0] * six},
        "floor_one": {"c_al": [0.0] * 5 + [0.2], "c_anti": [0.0] * 5 + [-0.2]},
        # 全モデルが床の帯の中だが、向きが逆の 3 本ずつ (P = ±0.08、真の Δ は最大 0.16)
        "floor_opposite": {
            "c_al": [0.08] * 3 + [-0.08] * 3,
            "c_anti": [-0.08] * 3 + [0.08] * 3,
        },
        "ceiling_all": {"c_al": [0.97] * six, "c_anti": [0.97] * six},
        "ceiling_one": {"c_al": [0.97] * six, "c_anti": [0.97] * 5 + [0.57]},
    }
    # q と P の相関: q_i = 0.5 + 0.1 i、r = 0.8 固定の C = q (2r − 1) を揃えの値に、
    # 逆揃えは g = q_i・C_anti = C_al − 2 P_i・P_i = 0.04 i (|C| ≤ g)
    q = [round(0.5 + 0.1 * i, 10) for i in range(six)]
    c_al = [round(qi * (2 * 0.8 - 1), 10) for qi in q]
    p_i = [round(0.04 * i, 10) for i in range(six)]
    out["p_q_corr"] = {
        "c_al": c_al,
        "c_anti": [round(c - 2 * p, 10) for c, p in zip(c_al, p_i, strict=True)],
        "g_al": q,
        "g_anti": q,
    }
    for m in (3, 4, 5):
        out[f"select_{m}"] = _from_p([0.0] * (m - 1) + [PLAN_GAP])
    # 入場から最終判定まで: pilot の入場集合で K を決め、本走で外れたモデルを除いて判定する
    out["drop_diff"] = {**_from_p([0.0, 0.0, 0.0, 0.3]), "drop": [3]}
    out["drop_equal"] = {**_from_p([0.0] * 5 + [PLAN_GAP]), "drop": [0]}
    out["drop_to_2"] = {**_from_p([0.0, 0.0, PLAN_GAP]), "drop": [2]}
    # 登録した規則を試行ごとに当てる行。⊥ は対ごとに確率 b で 0 (得点の ⊥ と群別の ⊥ の数は率だけを共有し、別に抽出する。§I.1)。
    # 真の C は (1 − b)·C (⊥ を含む)。形の P は ⊥ の前の値
    out["rule_bot_diff"] = {
        **_from_p([0.0] * 5 + [PLAN_GAP]),
        "bot": [0.0] * 5 + [0.19],
    }
    out["rule_bot_all"] = {
        **_from_p([0.0] * 5 + [PLAN_GAP]),
        "bot": [0.18] * six,
    }
    return out


def true_p(shape: dict[str, Any]) -> list[float]:
    """真の P (⊥ を含む): (1 − b)·(C_al − C_anti) / 2."""
    bot = shape.get("bot") or [0.0] * len(shape["c_al"])
    return [
        (1.0 - b) * (a - n) / 2.0
        for a, n, b in zip(shape["c_al"], shape["c_anti"], bot, strict=True)
    ]


def true_c(shape: dict[str, Any]) -> np.ndarray:
    """真の (C_al, C_anti) (⊥ を含む)、(M, 2)."""
    bot = np.array(shape.get("bot") or [0.0] * len(shape["c_al"]))
    c = np.stack([np.array(shape["c_al"]), np.array(shape["c_anti"])], axis=1)
    return c * (1.0 - bot)[:, None]


# ------------------------------------------------------------ 生成


def _shrunk_h(shape: dict[str, Any], h: float) -> float:
    """|μ| ≤ g ≤ 1 を保つ h (全モデル・全並びで共通)。固定の g は |C| との余白で縮める."""
    cs = [*shape["c_al"], *shape["c_anti"]]
    hh = min(h, 1.0 - max(abs(x) for x in cs))
    for gk, ck in (("g_al", "c_al"), ("g_anti", "c_anti")):
        gs = shape.get(gk)
        if gs is not None:
            hh = min(hh, min(g - abs(c) for g, c in zip(gs, shape[ck], strict=True)))
    return max(hh, 0.0)


def _engagement(g: float | None, c: float, h: float, e: float) -> float:
    return g if g is not None else min(1.0, abs(c) + h + e)


def generate(
    shape: dict[str, Any],
    h: float,
    e: float,
    model_coupling: str,
    order_coupling: str,
    r_main: int,
    rng: np.random.Generator,
    n_sims: int,
) -> np.ndarray:
    """(N, M, 2, n) の並びごとの単位の分子 (対の値の和、∈ [−2, 2])。並び = (揃え, 逆揃え).

    shape に "bot" があれば、対ごとに確率 b で対の値を 0 にする。
    """
    n = r_main * st.UNITS_PER_REP
    m_count = len(shape["c_al"])
    hh = _shrunk_h(shape, h)
    alt = np.where(np.arange(n) % 2 == 0, 1.0, -1.0)
    bot = shape.get("bot")
    out = np.empty((n_sims, m_count, 2, n), dtype=np.int8)
    cache: dict[tuple[int, int], np.ndarray] = {}
    z_shared = alt
    for mi in range(m_count):
        z = z_shared if model_coupling == "crn" else rng.permutation(alt)
        if model_coupling == "indep":
            cache.clear()
        for oi, (ck, gk) in enumerate((("c_al", "g_al"), ("c_anti", "g_anti"))):
            c = shape[ck][mi]
            g = _engagement((shape.get(gk) or [None] * m_count)[mi], c, hh, e)
            mu = c + hh * z
            p_plus = ((g + mu) / 2.0)[None, :, None]
            p_minus = ((g - mu) / 2.0)[None, :, None]
            key = (
                0 if model_coupling == "crn" else mi,
                0 if order_coupling == "oshared" else oi,
            )
            if key not in cache:
                cache[key] = rng.random((n_sims, n, N_PAIRS))
            u = cache[key]
            vals = (u < p_plus).astype(np.int8) - (u > 1.0 - p_minus).astype(np.int8)
            if bot is not None and bot[mi] > 0:
                vals[rng.random((n_sims, n, N_PAIRS)) < bot[mi]] = 0
            out[:, mi, oi, :] = vals.sum(axis=2, dtype=np.int8)
    return out


# ------------------------------------------------------------ 判定 (まとめて)


def _counts(num: np.ndarray, offset: int, width: int) -> np.ndarray:
    """(N, n) の整数から (N, width) の度数."""
    n_sims = num.shape[0]
    flat = (num.astype(np.int64) + offset) + width * np.arange(n_sims)[:, None]
    return (
        np.bincount(flat.ravel(), minlength=n_sims * width)
        .reshape(n_sims, width)
        .astype(float)
    )


def batch_flags(
    num: np.ndarray, k_tests: int, n_entered: int, r_main: int
) -> dict[str, np.ndarray]:
    """``stats.decide`` の検定と同じ真偽を (N,) 本まとめて計算する。num は (N, M, 2, n) の報告集合."""
    main_r = st.main_r(r_main)
    halves = st.half_labels(main_r)
    n_sims, m_count = num.shape[0], num.shape[1]
    pnum = num[:, :, 0, :].astype(np.int64) - num[:, :, 1, :].astype(np.int64)  # 4 P_u
    pairs = s2.ordered_pairs(m_count)
    thr = math.log(1.0 / (st.ALPHA / k_tests))
    span = 2 * SCALE  # d の分子の範囲 ±span
    dvals = np.arange(-span, span + 1) / SCALE
    est, rep, equiv = [], [], []
    for a, b in pairs:
        d = pnum[:, a, :] - pnum[:, b, :]
        cnt = _counts(d, span, 2 * span + 1)
        est.append(s2.log_e_lower(dvals, cnt, st.DELTA_MIN, -2.0) >= thr)
        equiv.append(s2.log_e_lower(dvals, cnt, -st.EQUIV, -2.0) >= thr)
        ok = np.ones(n_sims, dtype=bool)
        for hv in (0, 1):
            ok &= (d[:, halves == hv] / SCALE).mean(axis=1) > st.DELTA_MIN
        rep.append(ok)
    lvl = math.log(1.0 / (st.ALPHA / (4 * n_entered)))
    mvals = np.arange(-N_PAIRS, N_PAIRS + 1) / N_PAIRS
    floor = np.ones(n_sims, dtype=bool)
    ceil = np.ones(n_sims, dtype=bool)
    for mi in range(m_count):
        for oi in range(2):
            cnt = _counts(num[:, mi, oi, :], N_PAIRS, 2 * N_PAIRS + 1)
            floor &= (s2.log_e_lower(mvals, cnt, s2.FLOOR_BAND[0], -1.0) >= lvl) & (
                s2.log_e_upper(mvals, cnt, s2.FLOOR_BAND[1], 1.0) >= lvl
            )
            ceil &= s2.log_e_lower(mvals, cnt, s2.CEILING_BAND[0], -1.0) >= lvl
    return {
        "est": np.stack(est, axis=1),
        "rep": np.stack(rep, axis=1),
        "equiv": np.stack(equiv, axis=1),
        "concentrated": floor | ceil,
    }


def _bounds(k1: int, k2: int, fe: int, fn: int, n: int) -> dict[str, float]:
    """端点でも読める二項の片側 95% の限界 (Clopper-Pearson)."""
    return {
        "P1_lower95": 1.0 - s2.binom_upper(n - k1, n),
        "P1_upper95": s2.binom_upper(k1, n),
        "P2_upper95": s2.binom_upper(k2, n),
        "false_establish_upper95": s2.binom_upper(fe, n),
        "false_negative_upper95": s2.binom_upper(fn, n),
    }


def _calibration(num: np.ndarray, shape: dict[str, Any]) -> float:
    """実現した C_al・C_anti と目標 ((1 − b)·C) の差の最大."""
    real = num.mean(axis=(0, 3)) / N_PAIRS  # (M, 2)
    return float(np.max(np.abs(real - true_c(shape))))


def _judge(
    num: np.ndarray, p_true: list[float], k_tests: int, n_entered: int, r_main: int
) -> dict[str, Any]:
    """報告集合の (N, M, 2, n) から、判定の数 (P1・P2・P3・誤り・集中) を数える."""
    n_sims = num.shape[0]
    fl = batch_flags(num, k_tests, n_entered, r_main)
    verdict = s2.classify(fl["est"], fl["rep"], fl["equiv"], fl["concentrated"])
    pairs = s2.ordered_pairs(num.shape[1])
    true_d = np.array([p_true[a] - p_true[b] for a, b in pairs])
    est1 = verdict == s2.VERDICT_ESTABLISHED
    named = fl["est"] & fl["rep"] & est1[:, None]
    false_est = np.any(named & (true_d <= st.DELTA_MIN + 1e-12)[None, :], axis=1)
    k2 = int(np.sum(verdict == s2.VERDICT_NEGATIVE))
    max_abs = float(np.max(np.abs(true_d)))
    return {
        "k1": int(est1.sum()),
        "k2": k2,
        "k3": int(np.sum(verdict == s2.VERDICT_INCONCLUSIVE)),
        "fe": int(false_est.sum()),
        "fn": k2 if max_abs >= st.EQUIV - 1e-12 else 0,
        "named": named,
        "true_d": true_d,
        "max_abs": max_abs,
        "concentrated": int(fl["concentrated"].sum()),
        "n": n_sims,
    }


def point(
    shape: dict[str, Any],
    noise: tuple[str, float, float, str, str],
    r_main: int,
    rng: np.random.Generator,
    n_sims: int = N_SIMS,
) -> dict[str, Any]:
    """1 点 (形 × 雑音 × R) の判定の率と誤りの数."""
    _, h, e, mc, oc = noise
    if shape.get("bot") is not None:
        return _point_rules(shape, noise, r_main, rng, n_sims)
    m_pilot = len(shape["c_al"])
    k_tests = st.n_tests(m_pilot)
    num_all = generate(shape, h, e, mc, oc, r_main, rng, n_sims)
    calib = _calibration(num_all, shape)
    keep = [i for i in range(m_pilot) if i not in shape.get("drop", [])]
    base = {
        "K": k_tests,
        "entered_models": m_pilot,
        "reported_models": len(keep),
        "max_calibration_err": calib,
    }
    if len(keep) < st.MIN_ENTRANTS:
        return {
            **base,
            "P1": 0.0,
            "P2": 0.0,
            "P3": 0.0,
            "P_not_qualified": 1.0,
            "P1_pair": None,
            "false_establish": 0,
            "false_negative": 0,
            "negative_size_applies": False,
            "concentrated": 0.0,
            **_bounds(0, 0, 0, 0, n_sims),
        }
    p_all = true_p(shape)
    j = _judge(num_all[:, keep], [p_all[i] for i in keep], k_tests, m_pilot, r_main)
    pair_idx = int(np.argmax(j["true_d"]))  # 真の差が最大の順序対 (指定の一対)
    return {
        **base,
        "P1": j["k1"] / n_sims,
        "P2": j["k2"] / n_sims,
        "P3": j["k3"] / n_sims,
        "P_not_qualified": 0.0,
        "P1_pair": float(np.mean(j["named"][:, pair_idx]))
        if j["max_abs"] > 0
        else None,
        "false_establish": j["fe"],
        "false_negative": j["fn"],
        "negative_size_applies": j["max_abs"] >= st.EQUIV - 1e-12,
        "concentrated": j["concentrated"] / n_sims,
        **_bounds(j["k1"], j["k2"], j["fe"], j["fn"], n_sims),
    }


def _point_rules(
    shape: dict[str, Any],
    noise: tuple[str, float, float, str, str],
    r_main: int,
    rng: np.random.Generator,
    n_sims: int,
) -> dict[str, Any]:
    """登録した資格 (``stats.parse_rule``)・除外 (``stats.envelope_exceeded``) を試行ごとに当てる.

    8 群 (``stats.GROUPS``) の ⊥ の数は、得点の ⊥ と同じ率 b で群あたりの呼び出しの数の二項から引く。
    """
    _, h, e, mc, oc = noise
    m_all = len(shape["c_al"])
    bot = shape["bot"]
    num = generate(shape, h, e, mc, oc, r_main, rng, n_sims)
    calib = _calibration(num, shape)
    p_all = true_p(shape)
    n_main = GROUP_CALLS_PER_R * r_main
    n_groups = len(st.GROUPS)
    entered = np.zeros((n_sims, m_all), dtype=bool)
    reported = np.zeros((n_sims, m_all), dtype=bool)
    for mi, b in enumerate(bot):
        kp = rng.binomial(GROUP_CALLS_PILOT, b, size=(n_sims, n_groups))
        km = rng.binomial(n_main, b, size=(n_sims, n_groups))
        for t in range(n_sims):
            ok, env = st.parse_rule([int(x) for x in kp[t]], GROUP_CALLS_PILOT)
            entered[t, mi] = ok
            reported[t, mi] = ok and not st.envelope_exceeded(
                [int(x) for x in km[t]], n_main, env
            )
    counts = {"k1": 0, "k2": 0, "k3": 0, "NQ": 0, "fe": 0, "fn": 0, "conc": 0}
    m_entered_sum = 0
    k_counts: dict[int, int] = {}
    groups: dict[tuple[tuple[bool, ...], tuple[bool, ...]], list[int]] = {}
    for t in range(n_sims):
        groups.setdefault((tuple(entered[t]), tuple(reported[t])), []).append(t)
    for (ent, rep), idx in sorted(groups.items()):
        m_p = sum(ent)
        m_entered_sum += m_p * len(idx)
        keep = [i for i in range(m_all) if rep[i]]
        if m_p < st.MIN_ENTRANTS or len(keep) < st.MIN_ENTRANTS:
            counts["NQ"] += len(idx)
            continue
        k_tests = st.n_tests(m_p)
        k_counts[k_tests] = k_counts.get(k_tests, 0) + len(idx)
        sub = num[np.array(idx)][:, keep]
        j = _judge(sub, [p_all[i] for i in keep], k_tests, m_p, r_main)
        for key in ("k1", "k2", "k3", "fe", "fn"):
            counts[key] += j[key]
        counts["conc"] += j["concentrated"]
    return {
        "K": st.n_tests(
            m_all
        ),  # 上限 (全候補が入場した場合)。実際に使った値は K_counts
        "K_counts": {str(k): v for k, v in sorted(k_counts.items())},
        "entered_models": m_entered_sum / n_sims,
        "reported_models": float(reported.sum(axis=1).mean()),
        "max_calibration_err": calib,
        "P1": counts["k1"] / n_sims,
        "P2": counts["k2"] / n_sims,
        "P3": counts["k3"] / n_sims,
        "P_not_qualified": counts["NQ"] / n_sims,
        "P1_pair": None,
        "false_establish": counts["fe"],
        "false_negative": counts["fn"],
        "negative_size_applies": True,
        "concentrated": counts["conc"] / n_sims,
        **_bounds(counts["k1"], counts["k2"], counts["fe"], counts["fn"], n_sims),
    }


def detection_prob(n: int, x: int, p: float) -> float:
    """MC の検査が、真の誤り率 p の点を不合格 (X > x) にする確率 (正確な二項の和)."""
    terms = [
        math.lgamma(n + 1)
        - math.lgamma(i + 1)
        - math.lgamma(n - i + 1)
        + i * math.log(p)
        + (n - i) * math.log1p(-p)
        for i in range(x + 1)
    ]
    mx = max(terms)
    return 1.0 - math.exp(mx) * sum(math.exp(t - mx) for t in terms)


# ------------------------------------------------------------ 見取り図の全体


def _seed(*parts: str) -> int:
    h = hashlib.sha256("|".join((str(SIM_SEED), *parts)).encode()).digest()
    return int.from_bytes(h[:8], "little")


def _run_point(args: tuple[str, int, int, int]) -> dict[str, Any]:
    sname, noise_i, r_main, n_sims = args
    shape = shapes()[sname]
    noise = NOISE[noise_i]
    rng = np.random.default_rng(_seed(sname, noise[0], str(r_main)))
    res = point(shape, noise, r_main, rng, n_sims)
    return {"shape": sname, "noise": noise[0], "R": r_main, **res}


def door_close(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """止める条件: 最も有利な行・1 本だけ P = +0.20・格子の最大の R で、指定の一対の検出力が 0.8 に届かなければ door-close."""
    top = max(r["R"] for r in rows)
    best = next(
        r
        for r in rows
        if r["shape"] == DOOR_SHAPE and r["noise"] == BEST_NOISE and r["R"] == top
    )
    return {
        "R": best["R"],
        "units": best["R"] * st.UNITS_PER_REP,
        "P1": best["P1"],
        "P1_pair": best["P1_pair"],
        "reaches_power": best["P1_pair"] >= st.POWER,
        "hours_8b": float(best["R"] * st.CALLS_PER_REP * st.SEC_PER_CALL / 3600),
        "budget_cap_R": st.r_candidates()[-1],
    }


def sketch(n_sims: int = N_SIMS, workers: int = 1) -> dict[str, Any]:
    """全点を回す。乱数は点ごとに (形, 雑音, R) の sha256 から固定するので workers に依らず同じ値."""
    tasks = [
        (sname, ni, r_main, n_sims)
        for r_main in R_GRID
        for sname in shapes()
        for ni in range(len(NOISE))
    ]
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            rows = list(ex.map(_run_point, tasks, chunksize=4))
    else:
        rows = [_run_point(t) for t in tasks]
    n_size = len(rows) * 2
    acc = s2.binom_accept_max(n_sims, st.ALPHA, n_size)
    size_ok = all(
        r["false_establish"] <= acc and r["false_negative"] <= acc for r in rows
    )
    door = door_close(rows)
    return {
        "params": {
            "alpha": st.ALPHA,
            "delta_min": st.DELTA_MIN,
            "equiv": st.EQUIV,
            "lambda_c": [float(x) for x in s2.LAMBDA_C],
            "n_sims": n_sims,
            "sim_seed": SIM_SEED,
            "r_grid": list(R_GRID),
            "noise": [list(x) for x in NOISE],
            "pairs_per_unit": N_PAIRS,
            "units_per_rep": st.UNITS_PER_REP,
            "k_tests_assumed": "M_p*(M_p-1)",
            "shapes": shapes(),
        },
        "size_accept_max": acc,
        "mc_detection": {
            str(p): detection_prob(n_sims, acc, p) for p in (0.075, 0.10, 0.15)
        },
        "size_points": n_size,
        "size_ok": size_ok,
        "door_close": door,
        "door_close_any": not door["reaches_power"],
        "rows": rows,
    }


# ------------------------------------------------------------ fixture の差の点検

ORDER_TABLE: Final[str] = (
    "experiments/20261130-benchmark-stage3-order/results/order_table.json"
)


def fixture_diffs(root: Path = _REPO_ROOT) -> dict[str, Any]:
    """段 3-0 の表の登録方策の P から、|ΔP| > Δ_min の対を列挙する.

    登録方策 = 表の ``registered`` 節 (陽性対照 = ``positive_controls`` 節の 3 方策は除く)。
    位置の方策 (``position_policies``、交絡の検査用の診断) は別枠で併記する。
    表の r の範囲 [r0, r0 + r_count) の上の値で、段 3-2 の割付の上の再計算は別 (次のタスク)。
    """
    path = root / ORDER_TABLE
    raw = path.read_bytes()
    table = json.loads(raw.decode("utf-8"))
    reg = {k: float(v["P"]) for k, v in table["registered"].items()}
    pos = {k: float(v["P"]) for k, v in table["position_policies"].items()}

    def pairs(pol: dict[str, float]) -> list[dict[str, Any]]:
        names = sorted(pol)
        return [
            {"high": a, "low": b, "diff": pol[a] - pol[b]}
            for a in names
            for b in names
            if pol[a] - pol[b] > st.DELTA_MIN + 1e-12
        ]

    r0, rc = int(table["r0"]), int(table["r_count"])
    return {
        "delta_min": st.DELTA_MIN,
        "source": {"path": ORDER_TABLE, "sha256": hashlib.sha256(raw).hexdigest()},
        "r_range": [r0, r0 + rc],
        "scope": (
            f"段 3-0 の表の r の範囲 [{r0}, {r0 + rc}) の上の値。"
            "段 3-2 の割付の上の再計算は次のタスク。"
        ),
        "excluded_positive_controls": sorted(table["positive_controls"]),
        "n_policies": len(reg),
        "max_abs_P": max(abs(v) for v in reg.values()),
        "policy_P": reg,
        "pairs_over_delta_min": pairs(reg),
        "position_policy_P": pos,
        "pairs_over_delta_min_with_position": pairs({**reg, **pos}),
    }


# ------------------------------------------------------------ markdown


def _row(rows: list[dict[str, Any]], shape: str, noise: str, r: int) -> dict[str, Any]:
    return next(
        x for x in rows if x["shape"] == shape and x["noise"] == noise and x["R"] == r
    )


def _cell3(row: dict[str, Any]) -> str:
    conc = f"集中 {row['concentrated']:.2f}"
    if row["P_not_qualified"] == 1.0:
        return f"資格不足 ({conc})"
    s = f"{row['P1']:.2f} / {row['P2']:.2f} / {row['P3']:.2f}"
    if row["P_not_qualified"] > 0:
        s += f" (資格不足: {row['P_not_qualified']:.2f})"
    return f"{s} ({conc})"


def render(sk: dict[str, Any], fx: dict[str, Any]) -> tuple[str, str]:
    """prereg の SKETCH・FIXTURE 節の表を JSON から機械的に作る (判定に使わない)."""
    rows = sk["rows"]
    n = sk["params"]["n_sims"]
    top = sk["params"]["r_grid"][-1]
    d = sk["door_close"]
    lines = [
        f"**条件**: `results/sketch.json` (2 回の実行で byte 一致)。N = {n}、"
        f"size の点 G = {sk['size_points']}、MC の採否 x = {sk['size_accept_max']} "
        f"(率 {sk['size_accept_max'] / n:.4f})。R の格子 = {tuple(sk['params']['r_grid'])}。",
        f"size の採否: {'全点で合格' if sk['size_ok'] else '不合格の点がある'}。"
        f"door-close: {'あり' if sk['door_close_any'] else 'なし'}。",
        "",
        f"**表 1**: 止める条件 (最も有利な行 = {BEST_NOISE}、1 モデルだけ P = +0.20、格子の最大の R)。",
        "",
        "| R | 単位 | P((1)) | P(指定の一対を名指す) | 到達 (指定の一対) | 8B 換算の時間 | 予算の上限の R |",
        "|---|---|---|---|---|---|---|",
        f"| {d['R']} | {d['units']} | {d['P1']:.3f} | {d['P1_pair']:.3f} | "
        f"{'○' if d['reaches_power'] else '×'} | {d['hours_8b']:.2f} h | {d['budget_cap_R']} |",
        "",
        "**表 2**: 1 モデルだけ P = +0.20 の P((1)) / P(指定の一対を名指す) (雑音の 12 行 × R)。",
        "",
        "| 雑音 | " + " | ".join(f"R {r}" for r in sk["params"]["r_grid"]) + " |",
        "|---|" + "---|" * len(sk["params"]["r_grid"]),
    ]
    for nz in NOISE:
        cells = []
        for r in sk["params"]["r_grid"]:
            row = _row(rows, DOOR_SHAPE, nz[0], r)
            cells.append(f"{row['P1']:.3f} / {row['P1_pair']:.3f}")
        lines.append(f"| {nz[0]} | " + " | ".join(cells) + " |")
    lines += [
        "",
        f"**表 3**: 形ごとの P((1)) / P((2)) / P((3)) (R = {top}、{' と '.join(TABLE3_NOISES)})。"
        "「資格不足」は pilot の入場か本走の報告集合が 3 本未満の率。",
        "",
        "| 形 | " + " | ".join(TABLE3_NOISES) + " |",
        "|---|" + "---|" * len(TABLE3_NOISES),
    ]
    for s in sk["params"]["shapes"]:
        lines.append(
            f"| {s} | "
            + " | ".join(_cell3(_row(rows, s, nz, top)) for nz in TABLE3_NOISES)
            + " |"
        )
    worst_fe = max(rows, key=lambda x: x["false_establish"])
    # (2) の size の代表行は、negative_size_applies が真の点だけから選ぶ
    applies = [x for x in rows if x["negative_size_applies"]]
    worst_fn = max(applies, key=lambda x: x["false_negative"])
    bound = [x for x in rows if x["shape"] == "one_diff_boundary"]
    bound_fe = max(bound, key=lambda x: x["false_establish"])
    bound_fn = max(bound, key=lambda x: x["false_negative"])
    calib = max(x["max_calibration_err"] for x in rows)
    ub_fe = max(x["false_establish_upper95"] for x in rows)
    ub_fn = max(x["false_negative_upper95"] for x in applies)
    det = ", ".join(f"p = {k}: {v:.3f}" for k, v in sk["mc_detection"].items())

    def where(x: dict[str, Any]) -> str:
        return f"R {x['R']}・{x['shape']}・{x['noise']}"

    lines += [
        "",
        f"**枝ごとの size**: (1) の誤った名指しの数の最大 {worst_fe['false_establish']} / {n} "
        f"({where(worst_fe)})、(2) の誤った否定の数の最大 {worst_fn['false_negative']} / {n} "
        f"({where(worst_fn)})。二項の片側 95% の上限 (Clopper-Pearson) の最大は、"
        f"それぞれ {ub_fe:.4f}・{ub_fn:.4f}。",
        f"**境界の形 (one_diff_boundary)**: 誤った名指し (false_establish) の最大 "
        f"{bound_fe['false_establish']} / {n} ({where(bound_fe)})、誤った否定 "
        f"(false_negative) の最大 {bound_fn['false_negative']} / {n} ({where(bound_fn)})。",
        f"**MC の検査の検出力** (実装の異常を見つける検査): 真の誤り率 p の点を不合格にする確率 {det}。",
        f"**模擬の較正**: 実現した C_al・C_anti と目標の差の最大 {calib:.4f}。",
        "",
        "**読み (数だけ)**:",
    ]
    for s in ("all_equal_p0", "all_equal_p05"):
        for nn in TABLE3_NOISES:
            row = _row(rows, s, nn, top)
            lines.append(
                f"- {s}・{nn}・R {top}: P((2)) = {row['P2']:.3f} (上限 {row['P2_upper95']:.3f})、"
                f"P((1)) = {row['P1']:.3f}"
            )
    flines = [
        f"**出典**: `{fx['source']['path']}` (sha256 `{fx['source']['sha256'][:16]}…`)。{fx['scope']}",
        f"陽性対照として除外した方策: {', '.join(fx['excluded_positive_controls'])}。",
        "",
        "| 方策の数 | 最大 \\|P\\| | \\|ΔP\\| > Δ_min の対 (登録方策) | 位置の方策を加えた対 |",
        "|---|---|---|---|",
        f"| {fx['n_policies']} | {fx['max_abs_P']:.4f} | {len(fx['pairs_over_delta_min'])} | "
        f"{len(fx['pairs_over_delta_min_with_position'])} |",
        "",
        "| P の水準 | 方策の数 | 方策 (先頭 4) |",
        "|---|---|---|",
    ]
    levels: dict[float, list[str]] = {}
    for name, v in sorted(fx["policy_P"].items()):
        levels.setdefault(round(v, 6), []).append(name)
    for v, names in sorted(levels.items()):
        more = " ほか" if len(names) > 4 else ""
        flines.append(f"| {v:+.4f} | {len(names)} | {', '.join(names[:4])}{more} |")
    return "\n".join(lines), "\n".join(flines)


# ------------------------------------------------------------ 出力


def _round(obj: Any, digits: int = 12) -> Any:
    if isinstance(obj, float):
        return round(obj, digits)
    if isinstance(obj, dict):
        return {k: _round(v, digits) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round(v, digits) for v in obj]
    return obj


def dumps(obj: object) -> str:
    """byte 一致のための正規形: sort_keys・ensure_ascii=False・LF・float は 12 桁."""
    return json.dumps(_round(obj), ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(dumps(obj).encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--render", type=Path, default=None)
    ap.add_argument("--n-sims", type=int, default=N_SIMS)
    ap.add_argument("--workers", type=int, default=0, help="0 = 自動 (CPU 数、最大 8)")
    ap.add_argument("--root", type=Path, default=_REPO_ROOT)
    args = ap.parse_args(argv)
    if args.out is None and args.render is None:
        ap.error("--out か --render が要る")
    workers = args.workers or min(os.cpu_count() or 1, 8)
    if args.out is not None:
        fx = fixture_diffs(args.root)
        write_json(args.out / "fixture_diffs.json", fx)
        sk = sketch(args.n_sims, workers)
        write_json(args.out / "sketch.json", sk)
        print(
            json.dumps(
                {"door_close": sk["door_close"], "size_ok": sk["size_ok"]},
                ensure_ascii=False,
            )
        )
    if args.render is not None:
        src = args.out if args.out is not None else args.render.parent
        sk_j = json.loads((src / "sketch.json").read_text(encoding="utf-8"))
        fx_j = json.loads((src / "fixture_diffs.json").read_text(encoding="utf-8"))
        a, b = render(sk_j, fx_j)
        text = (
            "<!-- SKETCH:BEGIN -->\n" + a + "\n<!-- SKETCH:END -->\n\n"
            "<!-- FIXTURE:BEGIN -->\n" + b + "\n<!-- FIXTURE:END -->\n"
        )
        args.render.parent.mkdir(parents=True, exist_ok=True)
        args.render.write_bytes(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
