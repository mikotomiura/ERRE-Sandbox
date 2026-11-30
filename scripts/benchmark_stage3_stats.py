"""判別性 gate 段 3-2 — P の単位値・区間・判定表・資格・R の選定・割付の検査・予算 (CPU のみ)。

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md`` (第 1 段 PILOT-FROZEN)。
本 module の定数はその写しで、食い違えば prereg が正しい。

- 問い (scoping ADR §1): 提示順による得点の変化 P(m) = (C_al − C_anti) / 2 が、モデルの間で
  Δ_min を超えて違うか。主たる推定対象は順序対ごとの Δ(a, b) = P(a) − P(b)。
- 区間・e-value・spike-in は段 2 の ``benchmark_stage2_stats`` を import して使う (書き換えない)。
  Δ_min・同等域・α・σ_up・予算の枠は段 2 と同じ値 (user 裁定 DU-1・DU-4) なので、段 2 の定数をそのまま使う。
- 凍結の O_time battery・段 3-0 の renderer は import だけにする。
- 段 3-1 の値はどこにも使わない (受け入れ済みの限界)。
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Final

import numpy as np
from scripts import benchmark_stage2_stats as s2
from scripts import benchmark_stage3_order as s3o
from scripts import o_time_probe_battery as obat

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# ------------------------------------------------------------ 凍結の定数 (prereg の写し)

ALPHA: Final[float] = s2.ALPHA  # 0.05 (DU-1)
DELTA_MIN: Final[float] = s2.DELTA_MIN  # 0.10 (DU-1)
EQUIV: Final[float] = s2.EQUIV  # ±0.10 (DU-1)
POWER: Final[float] = s2.POWER  # 0.8
POWER_NEG: Final[float] = 0.8  # 全モデル P 同一の注入での P((2)) の目標 (DU-3)
MIN_ENTRANTS: Final[int] = s2.MIN_ENTRANTS  # 3
R_PILOT: Final[int] = s2.R_PILOT  # 12
N_SPIKE: Final[int] = s2.N_SPIKE  # 2,000
SPIKE_SEED: Final[int] = 20261130  # (1) の spike-in の乱数 (段 2 の 20261126 と分ける)
NEG_SEED: Final[int] = 20261131  # (2) の注入の乱数。R ごとに [NEG_SEED, R] で作る

CYCLE: Final[int] = 3  # 表示の回転 (r + i) mod 3
UNITS_PER_REP: Final[int] = len(obat.FAMILIES) * obat.N_ROOMS  # 12 = (族, 部屋)
CELLS_PER_UNIT: Final[int] = 8  # 揃え・逆揃え × 2 arm × 2 書き方
CELLS_PER_ORDER: Final[int] = 4  # 2 arm × 2 書き方
CALLS_PER_REP: Final[int] = UNITS_PER_REP * CELLS_PER_UNIT  # 96
M0_CALLS: Final[int] = 288  # 凍結の M0 の腕 (段 2 prereg §A.2 と同じ規模、72 単位)

# 割付 (prereg §C)。r は凍結の sample_seed の上限 1000 未満。始点は 1 巡 (3) の倍数。
PILOT_R0: Final[int] = 462  # 8 セル単位の pilot と M0 の r の始点
M0_R: Final[int] = 6  # M0 の r の数 (凍結の pilot の規模、[462, 468))
MAIN_R0: Final[int] = 474
R_LIMIT: Final[int] = s3o.R_LIMIT  # 1000
SEED_K: Final[int] = 0  # sample_seed の第 4 引数 (段 2 と同じ。r の範囲で分ける)

# 予算 (DU-4): 1 モデルあたり 8B 換算 3 時間。秒は段 1 の O_time の表。
BUDGET_SECONDS: Final[int] = s2.BUDGET_SECONDS
SEC_PER_CALL: Final[Fraction] = s2.SPECS["O_time"].sec_per_call

# 段 2 の stats の spike-in を使うための spec (名は O_time: 層 = (族, 部屋) と回転 (r + 部屋) mod 3)
SPEC: Final[s2.BatterySpec] = s2.BatterySpec(
    "O_time",
    CYCLE,
    UNITS_PER_REP,
    CALLS_PER_REP,
    SEC_PER_CALL,
    PILOT_R0,
    MAIN_R0,
    R_LIMIT - MAIN_R0,
)

# 並びと arm の群 (資格の ⊥ の数の並び)。族は同じ並びの中の (AB, BA)・(CD, DC)
ORDERS: Final[tuple[str, ...]] = s3o.PAIRED_ORDERS  # (揃え, 逆揃え)
ARMS: Final[tuple[str, ...]] = tuple(a for fam in obat.FAMILIES for a in fam)
GROUPS: Final[tuple[tuple[str, str], ...]] = tuple((o, a) for o in ORDERS for a in ARMS)
FAMILY_GROUPS: Final[tuple[tuple[int, int], ...]] = ((0, 1), (2, 3), (4, 5), (6, 7))

VERDICT_INVALID: Final[str] = s2.VERDICT_INVALID
VERDICT_NOT_COMPUTED: Final[str] = s2.VERDICT_NOT_COMPUTED
VERDICT_NOT_QUALIFIED: Final[str] = s2.VERDICT_NOT_QUALIFIED
VERDICT_ESTABLISHED: Final[str] = s2.VERDICT_ESTABLISHED  # (1) 得点差を変えた
VERDICT_NEGATIVE: Final[str] = s2.VERDICT_NEGATIVE  # (2) 較正した否定
VERDICT_NEGATIVE_SUBSET: Final[str] = s2.VERDICT_NEGATIVE_SUBSET
VERDICT_INCONCLUSIVE: Final[str] = s2.VERDICT_INCONCLUSIVE  # (3)

GATE_GO: Final[str] = s2.GATE_GO
GATE_STOP_POWER: Final[str] = s2.GATE_STOP_POWER
R_RULE_BOTH: Final[str] = "power_and_negative"  # DU-3 の第 1 の枝
R_RULE_POWER_ONLY: Final[str] = "power_only"  # DU-3 の第 2 の枝 (P((2)) の低さを記録)

REASON_LOOKUP: Final[str] = s2.REASON_LOOKUP
REASON_PARSE: Final[str] = s2.REASON_PARSE
ENTERED: Final[str] = s2.ENTERED


# ------------------------------------------------------------ 割付 (§C)


def pilot_r() -> list[int]:
    return list(range(PILOT_R0, PILOT_R0 + R_PILOT))


def m0_r() -> list[int]:
    return list(range(PILOT_R0, PILOT_R0 + M0_R))


def main_r(r_count: int) -> list[int]:
    return list(range(MAIN_R0, MAIN_R0 + r_count))


def stage2_used_r(stage2_main_r: int) -> set[int]:
    """段 2 の O_time と段 3-0 の表が使った r (段 2 の module の定数と、段 2 の gate が選んだ R から導く、BL-C).

    - 凍結の旧 chain: ``benchmark_stage2_stats.USED_R["O_time"]`` ([0, 288)・[300, 306))
    - 段 2 の pilot: lever の [312, 324) と masked・M0 の [312, 318) (``SPECS``・``R_PILOT``)
    - 段 2 の本走: [324, 324 + R) (R は段 2 の pilot gate が選んだ値。呼び出し側が gate.json から渡す)
    - 段 3-0 の表: ``benchmark_stage3_order.TABLE_R0`` から ``TABLE_R`` 個
    """
    spec = s2.SPECS["O_time"]
    used: set[int] = set()
    for rng in s2.USED_R["O_time"]:
        used |= set(rng)
    used |= set(range(spec.pilot_r0, spec.pilot_r0 + s2.R_PILOT))
    used |= set(range(spec.main_r0, spec.main_r0 + stage2_main_r))
    used |= set(range(s3o.TABLE_R0, s3o.TABLE_R0 + s3o.TABLE_R))
    return used


STAGE2_DIR: Final[str] = "experiments/20261126-benchmark-stage2-discriminability"


def read_stage2_main_r(root: Path) -> int:
    """段 2 の pilot gate が選んだ O_time の R を、段 2 の manifest_main の封印と照合してから読む (Codex r1 LOW-7).

    gate.json の sha256 が manifest_main.json の ``gate_sha256`` と違えば止まる。
    """
    base = root / STAGE2_DIR
    gate = base / "results" / "pilot" / "gate.json"
    sealed = json.loads((base / "manifest_main.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(gate.read_bytes()).hexdigest()
    if digest != sealed["gate_sha256"]:
        msg = "段 2 の gate.json が manifest_main の封印と一致しない"
        raise ValueError(msg)
    r = int(json.loads(gate.read_text(encoding="utf-8"))["batteries"]["O_time"]["R"])
    if r <= 0:
        msg = "段 2 の O_time の R が正でない"
        raise ValueError(msg)
    return r


def check_allocation(r_main: int, stage2_main_r: int) -> list[str]:
    """r の範囲の機械検査 (§C): 連続・始点が 1 巡の倍数・R が 2 巡の倍数・上限・使用済みと交わらない・pilot と本走が交わらない."""
    out: list[str] = []
    p, m0, mn = pilot_r(), m0_r(), main_r(r_main)
    for name, rs, step in (
        ("pilot", p, CYCLE),
        ("m0", m0, CYCLE),
        ("main", mn, 2 * CYCLE),
    ):
        if not rs:
            out.append(f"{name}: empty r range")
            continue
        if rs[0] % CYCLE:
            out.append(f"{name}: r0 is not a multiple of the position cycle")
        if len(rs) % step:
            out.append(f"{name}: R is not a multiple of {step}")
        if rs[-1] >= R_LIMIT:
            out.append(f"{name}: r exceeds the seed limit")
    if not set(m0) <= set(p):
        out.append("m0: r range is not inside the pilot range")
    if set(p) & set(mn):
        out.append("pilot and main r ranges overlap")
    used = stage2_used_r(stage2_main_r)
    for name, rs in (("pilot", p), ("main", mn)):
        if used & set(rs):
            out.append(f"{name}: r range overlaps used records")
    return out


def check_allocation_sealed(root: Path, r_main: int) -> list[str]:
    """送信前の照合の入口: 段 2 の R を封印と照合して読み (read_stage2_main_r)、割付を検査する (DR-6)."""
    return check_allocation(r_main, read_stage2_main_r(root))


def unit_seed(unit: obat.Unit) -> int:
    """単位の 8 セルが共有する decoding の seed (凍結の ``sample_seed``、DM-3)."""
    return obat.sample_seed(f"fam{unit.family}", unit.replicate, unit.room, SEED_K)


def m0_seed(unit: obat.Unit) -> int:
    return obat.sample_seed(f"m0_fam{unit.family}", unit.replicate, unit.room, SEED_K)


def units_for(r_list: Sequence[int]) -> tuple[obat.Unit, ...]:
    """単位の順 = r が外側、族、部屋 (凍結の ``obat.units`` と同じ順)。"""
    return tuple(
        obat.Unit(fi, i, r)
        for r in r_list
        for fi in range(len(obat.FAMILIES))
        for i in range(obat.N_ROOMS)
    )


def stage2_seeds(stage2_main_r: int) -> set[int]:
    """段 2 と段 3-0 の r の上で、O_time の全 namespace が作りうる seed の集合 (分離の検査用)."""
    rs = sorted(r for r in stage2_used_r(stage2_main_r) if r < R_LIMIT)
    return {
        obat.sample_seed(ns, r, i, k)
        for ns in obat.SEED_NS
        for r in rs
        for i in range(obat.N_ROOMS)
        for k in (0,)
    }


# ------------------------------------------------------------ 単位の値 (§B・§D)


def order_scores(cell_scores: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(n, 2, 4) のセルの得点 (並び × (arm, 書き方)) → (C_al の単位値, C_anti の単位値)."""
    x = np.asarray(cell_scores, dtype=float)
    if x.ndim != 3 or x.shape[1:] != (len(ORDERS), CELLS_PER_ORDER):
        msg = "cell_scores must be (n, 2, 4)"
        raise ValueError(msg)
    return x[:, 0, :].mean(axis=1), x[:, 1, :].mean(axis=1)


def p_units(cell_scores: np.ndarray) -> np.ndarray:
    """単位ごとの P_u = (C_al,u − C_anti,u) / 2 ∈ [−1, 1]."""
    c_al, c_anti = order_scores(cell_scores)
    return (c_al - c_anti) / 2.0


def t_units(cell_scores: np.ndarray) -> np.ndarray:
    """単位ごとの T_u = (C_al,u + C_anti,u) / 2 (記述)."""
    c_al, c_anti = order_scores(cell_scores)
    return (c_al + c_anti) / 2.0


def worst_p_units(counts: np.ndarray, sign_al: float, sign_anti: float) -> np.ndarray:
    """感度条件 (§B): 単位ごとの (並び × (target, foil, 全セル)) の数から、対の外の出力を割り当てた P_u.

    counts は (n, 2, 3)。揃えの対外を sign_al、逆揃えの対外を sign_anti に置く。
    """
    c = np.asarray(counts, dtype=float)
    t, f, n = c[..., 0], c[..., 1], c[..., 2]
    signs = np.array([sign_al, sign_anti])
    c_order = (t - f + signs * (n - t - f)) / n  # (n, 2)
    return (c_order[:, 0] - c_order[:, 1]) / 2.0


# ------------------------------------------------------------ 判定表 (§F)


@dataclass(frozen=True)
class Decision:
    verdict: str
    established: tuple[tuple[int, int], ...]
    sensitivity_ok: tuple[tuple[int, int], ...]
    lower_bounds: dict[str, float]
    concentration: str | None
    model_p: tuple[float, ...]
    n_excluded: int = 0


def half_labels(r_list: Sequence[int]) -> np.ndarray:
    """split-half の半分: 位置の 1 巡 (3 r) を block にし、本走の始点から数えた block の偶奇 (§E)."""
    r0 = r_list[0]
    return np.array(
        [((r - r0) // CYCLE) % 2 for r in r_list for _ in range(UNITS_PER_REP)],
        dtype=int,
    )


def concentration(c_al: np.ndarray, c_anti: np.ndarray, n_entered: int) -> str | None:
    """§E の集中: 報告集合の全モデルで、C_al と C_anti の同時区間が**ともに**同じ帯に入るか.

    同時区間の数は入場集合の 2 並び × 本数 (n_entered) で、各側 α / (4 n_entered)。
    区間が帯に入る ⟺ 帯の端の片側検定が棄却 (E の単調性)。
    """
    level = ALPHA / (4 * n_entered)
    series = [*c_al, *c_anti]
    floor = all(
        s2.rejects_lower(u, s2.FLOOR_BAND[0], -1.0, level)
        and s2.rejects_upper(u, s2.FLOOR_BAND[1], 1.0, level)
        for u in series
    )
    if floor:
        return "floor"
    ceil = all(s2.rejects_lower(u, s2.CEILING_BAND[0], -1.0, level) for u in series)
    return "ceiling" if ceil else None


def decide(
    cell_scores: np.ndarray,
    k_tests: int,
    halves: np.ndarray,
    *,
    n_entered: int,
    cell_counts: np.ndarray | None = None,
    invalid: bool = False,
    not_computed: bool = False,
) -> Decision:
    """段 3-2 の判定 (§F)。cell_scores は (M, n, 2, 4) の報告集合のセルの得点 (+1 / −1 / 0).

    cell_counts は (M, n, 2, 3) の (target, foil, 全セル) の数 (感度条件に使う)。
    n_entered は pilot の入場集合の本数 (必須)。K ≥ n_entered (n_entered − 1) を検査する。
    """
    if n_entered < 0 or (
        n_entered >= MIN_ENTRANTS and k_tests < n_entered * (n_entered - 1)
    ):
        raise ValueError("K が入場集合の本数と整合しない")
    if invalid:
        return Decision(VERDICT_INVALID, (), (), {}, None, ())
    if not_computed:
        return Decision(VERDICT_NOT_COMPUTED, (), (), {}, None, ())
    x = np.asarray(cell_scores, dtype=float)
    n_models = x.shape[0]
    if n_models > n_entered:
        raise ValueError("報告集合は入場集合の部分集合")
    n_excl = n_entered - n_models
    pu = (
        np.stack([p_units(x[m]) for m in range(n_models)])
        if n_models
        else np.empty((0, 0))
    )
    model_p = tuple(float(u.mean()) for u in pu)
    if n_models < MIN_ENTRANTS:
        return Decision(VERDICT_NOT_QUALIFIED, (), (), {}, None, model_p, n_excl)
    level = ALPHA / k_tests
    pairs = s2.ordered_pairs(n_models)
    est, rep, equiv, lbs = [], [], [], {}
    for a, b in pairs:
        d = pu[a] - pu[b]
        lbs[f"{a}-{b}"] = s2.lower_bound(d, -2.0, 2.0, level)
        est.append(s2.rejects_lower(d, DELTA_MIN, -2.0, level))
        equiv.append(s2.rejects_lower(d, -EQUIV, -2.0, level))
        rep.append(all(d[halves == h].mean() > DELTA_MIN for h in (0, 1)))
    orders = [order_scores(x[m]) for m in range(n_models)]
    conc = concentration(
        np.stack([o[0] for o in orders]), np.stack([o[1] for o in orders]), n_entered
    )
    verdict = str(
        s2.classify(
            np.array(est), np.array(rep), np.array(equiv), np.array(conc is not None)
        )
    )
    if verdict == VERDICT_NEGATIVE and n_excl > 0:
        verdict = VERDICT_NEGATIVE_SUBSET
    established = tuple(p for p, e, r in zip(pairs, est, rep, strict=True) if e and r)
    if verdict != VERDICT_ESTABLISHED:
        established = ()
    sens = []
    if cell_counts is not None:
        for a, b in established:
            # a の揃え・b の逆揃え (係数 +) の対外を −1、a の逆揃え・b の揃え (係数 −) を +1 (ADR §3)
            d = worst_p_units(cell_counts[a], -1.0, 1.0) - worst_p_units(
                cell_counts[b], 1.0, -1.0
            )
            if s2.rejects_lower(d, DELTA_MIN, -2.0, level):
                sens.append((a, b))
    return Decision(verdict, established, tuple(sens), lbs, conc, model_p, n_excl)


# ------------------------------------------------------------ 資格 (§A)


@dataclass(frozen=True)
class ModelPilot:
    """1 モデルの pilot の資格の材料。⊥ は 8 群 (GROUPS の順) の数と群あたりの呼び出しの数."""

    lookup_ok: bool  # M0 (凍結の PASS の規則、o_time_probe_pilot_gate.m0_check)
    bot_counts: tuple[int, ...]
    bot_n: int


def parse_rule(bot_counts: Sequence[int], n: int) -> tuple[bool, Fraction]:
    """§A.3: 8 群の ⊥ 率の最大 ≤ 1/5 かつ同じ並びの族内の差 < 3/40 (整数の分数)。

    返り値: (通るか, 本走の各群の ⊥ 率の上限 min(1/5, pilot の最大 + 1/20))。
    """
    if n <= 0 or len(bot_counts) != len(GROUPS):
        raise ValueError("bot_counts は 8 群・n は正")
    rates = [Fraction(int(k), n) for k in bot_counts]
    top = max(rates)
    gap = max(abs(rates[a] - rates[b]) for a, b in FAMILY_GROUPS)
    ok = top <= s2.BOT_MAX_FR and gap < s2.BOT_FAMILY_GAP_FR
    return ok, min(s2.BOT_MAX_FR, top + s2.ENVELOPE_MARGIN_FR)


def envelope_exceeded(main_counts: Sequence[int], main_n: int, env: Fraction) -> bool:
    """§F-3: 本走のどれかの群の ⊥ 率が envelope を厳密に超えるか (段 2 の関数をそのまま使う)."""
    if len(main_counts) != len(GROUPS):
        raise ValueError("main_counts は 8 群")
    return s2.envelope_exceeded(main_counts, main_n, env)


def qualify(mp: ModelPilot) -> str:
    """§A の順 (M0 → ⊥) に当て、最初に落ちた理由 (通れば ENTERED)."""
    if not mp.lookup_ok:
        return REASON_LOOKUP
    if not parse_rule(mp.bot_counts, mp.bot_n)[0]:
        return REASON_PARSE
    return ENTERED


def n_tests(n_entered: int) -> int:
    """K = 入場モデルの順序対の数 (§D)。入場 < 3 なら 0 (判定しない)."""
    return n_entered * (n_entered - 1) if n_entered >= MIN_ENTRANTS else 0


# ------------------------------------------------------------ R の選定 (§G-4、DU-3)


def r_candidates() -> list[int]:
    """R の候補: 6 の倍数で、予算 (1 モデル 8B 換算 3 時間) と r の上限まで."""
    cap_budget = int(Fraction(BUDGET_SECONDS) / (CALLS_PER_REP * SEC_PER_CALL))
    cap = min(cap_budget, R_LIMIT - MAIN_R0)
    step = 2 * CYCLE
    return list(range(step, cap - cap % step + 1, step))


@dataclass(frozen=True)
class RRow:
    r: int
    # (1) の代理 OC (段 2 の spike_power): 指定の一対 (最大分散の対) の Δ_min の棄却と
    # split-half の同時成立の率。集中・他の対の名指しは見ない (最終判定の全体の OC は §I の見取り図)
    spike: s2.SpikeRow
    p_negative: float  # 全モデル P 同一の注入での P((2)) (spike_negative_equal)
    p_negative_mcse: float
    negative_ok: bool
    # (2) の注入の監査値 (Codex r1 HIGH-1): 共通の目標・各モデルの移動・実現した期待平均
    neg_target: float = math.nan
    neg_shifts: tuple[float, ...] = ()
    neg_expected: tuple[float, ...] = ()
    neg_max_abs_pair: float | None = None  # 期待平均の対差の最大 (較正の失敗は None)
    neg_calibrated: bool = False


@dataclass(frozen=True)
class RSelection:
    gate: str  # GO / STOP_POWER
    r: int | None
    rule: str | None  # R_RULE_BOTH / R_RULE_POWER_ONLY / None
    pair: tuple[int, int]
    rows: tuple[RRow, ...]


def _clipped_mean_p(
    resid: np.ndarray, st_p: np.ndarray, st_m: np.ndarray, b: float
) -> float:
    """層ごとの復元抽出で y = clip(b + e, −1, 1) の期待平均 (本走の層の重み)."""
    total = 0.0
    for s in np.unique(st_m):
        pool = resid[st_p == s]
        total += float(np.sum(st_m == s)) * float(np.clip(b + pool, -1.0, 1.0).mean())
    return total / st_m.size


def _solve_shift_p(
    resid: np.ndarray, st_p: np.ndarray, st_m: np.ndarray, target: float
) -> float | None:
    """_clipped_mean_p が target になる b (b について非減少、二分法)。届かなければ None.

    範囲は ±(1 + max |e|): 端では b + e が全単位で ±1 に張り付くので、[−1, 1] の target は
    必ず範囲の内にある (code-reviewer DR-2。±2 では |e| > 1 のとき解けるのに失敗した)。
    """
    span = 1.0 + float(np.max(np.abs(resid))) if resid.size else 1.0
    lo, hi = -span, span
    if not (
        _clipped_mean_p(resid, st_p, st_m, lo)
        <= target
        <= _clipped_mean_p(resid, st_p, st_m, hi)
    ):
        return None
    for _ in range(s2.BISECT_ITERS):
        mid = (lo + hi) / 2.0
        if _clipped_mean_p(resid, st_p, st_m, mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


@dataclass(frozen=True)
class NegativeOC:
    p: float
    target: float
    shifts: tuple[float, ...]
    expected: tuple[float, ...]
    max_abs_pair: float | None  # 期待平均の対差の最大 (較正に失敗した行は None)
    calibrated: bool
    # MC で実際に検定した対差の平均 (全 sim の平均、ordered_pairs の順。code-reviewer DR-1)
    realized_pair_means: tuple[float, ...] = ()


def spike_negative_equal(
    pilot_p: np.ndarray,
    k_tests: int,
    r_main: int,
    rng: np.random.Generator,
    n_sims: int = N_SPIKE,
) -> NegativeOC:
    """全モデルの真の P が等しい世界での P((2)) (§G-4、DU-3。Codex r1 HIGH-1 で段 2 の関数から置き換えた).

    1. 各モデルの pilot の P の単位値を項目 (族, 部屋) ごとに中心化し、σ_up 倍に膨張する (段 2 と同じ係数)。
    2. 各モデルの擬似の単位値を y_m = clip(b_m + e_m, −1, 1) とし、本走の層の重みでの期待平均が
       **共通の目標** (入場モデルの pilot の P の平均の平均) に一致する b_m を二分法で解く
       (clip の後でも全モデルの期待平均が等しい = 全対の真の Δ が 0)。解けなければ較正の失敗 (P((2)) = 0)。
    3. 全モデルで同じ単位の添字を項目の中から復元抽出し (モデル間の対応を保つ)、y の対差を作る
       (y ∈ [−1, 1] なので対差は [−2, 2] に収まり、再び clip しない。d_ab + d_bc = d_ac が成り立つ)。
    4. 全順序対で E(−EQUIV) ≥ K/α、かつどの対も Δ_min で棄却しない率を返す
       (split-half と集中を見ないので §F の (2) より厳しく数える)。
    """
    pilot_r_list = pilot_r()
    st_p = s2.strata(SPEC, pilot_r_list) // CYCLE
    st_m = s2.strata(SPEC, main_r(r_main)) // CYCLE
    units = np.asarray(pilot_p, dtype=float)
    m = units.shape[0]
    target = float(units.mean())
    resid = np.empty_like(units)
    for i in range(m):
        item_mean = np.array([units[i][st_p == it].mean() for it in st_p])
        resid[i] = (units[i] - item_mean) * s2.sigma_up_ratio()
    shifts = [_solve_shift_p(resid[i], st_p, st_m, target) for i in range(m)]
    if any(b is None for b in shifts):
        return NegativeOC(0.0, target, (), (), None, False)
    bs = [float(b) for b in shifts if b is not None]
    expected = [_clipped_mean_p(resid[i], st_p, st_m, bs[i]) for i in range(m)]
    max_abs = max(abs(expected[a] - expected[b]) for a, b in s2.ordered_pairs(m))
    calibrated = max_abs <= s2.CALIB_TOL / 100.0
    if not calibrated:
        return NegativeOC(0.0, target, tuple(bs), tuple(expected), max_abs, False)
    thr = math.log(k_tests / ALPHA)
    pools = {s: np.flatnonzero(st_p == s) for s in np.unique(st_m)}
    wheres = {s: np.flatnonzero(st_m == s) for s in pools}
    idx = np.empty(st_m.size, dtype=int)
    hits = 0
    pairs = s2.ordered_pairs(m)
    sums = np.zeros(len(pairs))
    for _ in range(n_sims):
        for s, pool in pools.items():
            idx[wheres[s]] = pool[rng.integers(0, pool.size, wheres[s].size)]
        y = np.clip(np.array(bs)[:, None] + resid[:, idx], -1.0, 1.0)
        diffs = [y[a] - y[b] for a, b in pairs]
        sums += [float(d.mean()) for d in diffs]
        ok = True
        for d in diffs:
            v, c = s2.support(d)
            if (
                s2.log_e_lower(v, c, -EQUIV, -2.0) < thr
                or s2.log_e_lower(v, c, DELTA_MIN, -2.0) >= thr
            ):
                ok = False
                break
        hits += ok
    return NegativeOC(
        hits / n_sims,
        target,
        tuple(bs),
        tuple(expected),
        max_abs,
        True,
        tuple(float(x) / n_sims for x in sums),
    )


def r_row(
    pilot_p: np.ndarray,
    pair: tuple[int, int],
    k_tests: int,
    r: int,
    rng: np.random.Generator,
    n_sims: int = N_SPIKE,
) -> RRow:
    a, b = pair
    spike = s2.spike_power(SPEC, pilot_p[a] - pilot_p[b], k_tests, r, rng, n_sims)
    neg = spike_negative_equal(
        pilot_p, k_tests, r, np.random.default_rng([NEG_SEED, r]), n_sims
    )
    mcse = math.sqrt(neg.p * (1.0 - neg.p) / n_sims)
    ok = neg.calibrated and neg.p - 2.0 * mcse >= POWER_NEG
    return RRow(
        r,
        spike,
        neg.p,
        mcse,
        ok,
        neg.target,
        neg.shifts,
        neg.expected,
        neg.max_abs_pair,
        neg.calibrated,
    )


def select_r(
    pilot_p: np.ndarray,
    k_tests: int,
    n_sims: int = N_SPIKE,
    candidates: Sequence[int] | None = None,
) -> RSelection:
    """DU-3: 候補を小さい順に当てる.

    1. (1) の OC (段 2 の SpikeRow.ok) と (2) の OC (P((2)) − 2·MCSE ≥ 0.8) を両方満たす最小の R。
    2. 無ければ (1) の OC だけを満たす最小の R (P((2)) の低さは rows に残る)。
    3. どちらも無ければ STOP_POWER。

    pilot_p は (M, 144) の入場モデルの pilot の P の単位値。(1) の乱数は SPIKE_SEED から候補の順に
    続けて引き、(2) の乱数は R ごとに [NEG_SEED, R] で作る (評価の順に依らない)。
    """
    pilot_p = np.asarray(pilot_p, dtype=float)
    pair = s2.worst_pair(pilot_p)
    rng = np.random.default_rng(SPIKE_SEED)
    rows: list[RRow] = []
    first_power: int | None = None
    for r in candidates if candidates is not None else r_candidates():
        row = r_row(pilot_p, pair, k_tests, r, rng, n_sims)
        rows.append(row)
        if row.spike.ok and first_power is None:
            first_power = r
        if row.spike.ok and row.negative_ok:
            return RSelection(GATE_GO, r, R_RULE_BOTH, pair, tuple(rows))
    if first_power is not None:
        return RSelection(GATE_GO, first_power, R_RULE_POWER_ONLY, pair, tuple(rows))
    return RSelection(GATE_STOP_POWER, None, None, pair, tuple(rows))


# ------------------------------------------------------------ 予算 (§H)


def cost_seconds(r_main: int) -> dict[str, Fraction]:
    """1 モデルあたりの 8B 換算の秒: pilot (8 セル単位 R_PILOT + M0) と本走."""
    pilot_calls = R_PILOT * CALLS_PER_REP + M0_CALLS
    return {
        "pilot": pilot_calls * SEC_PER_CALL,
        "main": r_main * CALLS_PER_REP * SEC_PER_CALL,
    }


def budget_ok(r_main: int) -> bool:
    return cost_seconds(r_main)["main"] <= BUDGET_SECONDS


def describe_pairs(pu: Mapping[str, np.ndarray]) -> dict[str, float]:
    """記述 (判定に使わない): モデル間の P の単位値の相関 (対ごと)."""
    names = list(pu)
    out = {}
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            xa, xb = pu[a], pu[b]
            if np.std(xa) == 0 or np.std(xb) == 0:
                out[f"{a}|{b}"] = math.nan
            else:
                out[f"{a}|{b}"] = float(np.corrcoef(xa, xb)[0, 1])
    return out
