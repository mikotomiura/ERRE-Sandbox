"""論文04 DV-6 — 同じ本走の記録に標準の手順を当てたとき、何対を「差あり」と報告したかを数える (CPU・見た後).

user 裁定 (2026-12-10、``.steering/20261210-paper04-standard-comparison/``): 「標準」を 1 つに決めず、引用できる推奨
(Miller [65]) を錨にして、本稿の手順まで部品を 1 つずつ足す **梯子** にする。実験 2 (O_time の並び) にも当てる。
段 2・段 3-2 の verdict・prereg・manifest は読むだけで、再判定しない。凍結の読み手・単位・統計は import だけで使う。

段 (実験 1、task ごとに 6 モデル)。段は「この順に手順を置き換えたときの結果」で、段の間の件数の差を
1 つの部品に帰属させない (Codex HIGH-1)。対は report の順 (a, b) に向きを固定し、+1 / 0 / −1 で記す (HIGH-2)。

* L0  下の錨: 正答率、呼びを独立とみなし対応なし 2 割合 z (pooled)、両側 α、補正なし。
* L1  錨 (Miller [65] の対応差・clustered SE を本設計に当てたもの): 正答率の単位ごとの対差、replicate を
      cluster とした CR1 SE、両側 z、task 内 15 対で Holm。z の代わりに t_{R−1} の版 (L1_t) も記す。
* La  L1 の得点を C (target − foil) に替える。
* Lb  片側・帰無を「差 ≤ Δ_min」に替える (順序あり 30 向きで Holm)。
* Lc  区間を betting の fixed-time 下限 (単位を独立)・Bonferroni α/K に替える (= 本稿の下限)。
* Ld  split-half を足す (= 本稿の名指し。verdict と向きまで一致しなければ exit 2)。

方策対の検査と replicate の下限は梯子の段にせず、名指しの対の並列の記述にする (HIGH-3)。

実験 2: L1 を正答率と C で、整列順だけ・逆順だけ・両順の平均・順序の対比 P に当てる (HIGH-4)。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import benchmark_stage2_records as rd  # noqa: E402
from scripts import benchmark_stage2_stats as st  # noqa: E402
from scripts import benchmark_stage2_units as un  # noqa: E402
from scripts import benchmark_stage3_3_sensitivity as sens  # noqa: E402
from scripts import benchmark_stage3_records as rc  # noqa: E402
from scripts import benchmark_stage3_stats as s3  # noqa: E402
from scripts import benchmark_stage3_units as un3  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SCHEMA: Final[str] = "paper04_standard_comparison/1"
S2: Final[Path] = sens.S2
S3: Final[Path] = sens.S3
BATTERIES: Final[tuple[str, ...]] = sens.BATTERIES  # G は本走なし
ALPHA: Final[float] = st.ALPHA  # 0.05
DELTA_MIN: Final[float] = st.DELTA_MIN  # 0.10
ROUND: Final[int] = 12
EXP: Final[Path] = _REPO_ROOT / "experiments" / "20261210-paper04-standard-comparison"
OUT_JSON: Final[Path] = EXP / "results" / "comparison.json"
text = sens.text

# 入力は前例 (段 3-3 の感度) と同じ 29 本に、段 2 の fixture_diffs_main を足す (方策対の検査の出所)
FIXTURE: Final[Path] = S2 / "fixture_diffs_main.json"


def input_paths() -> dict[str, Path]:
    out = dict(sens.input_paths())
    out[FIXTURE.relative_to(_REPO_ROOT).as_posix()] = FIXTURE
    return out


INPUT_SHA256: Final[dict[str, str]] = {
    **sens.INPUT_SHA256,
    "experiments/20261126-benchmark-stage2-discriminability/results/fixture_diffs_main.json": "61a567fb30f692db27ffbc870da8efd703bce4308f5ce3e46cc8cd3889063653",
}


# ------------------------------------------------------------ 統計の部品


def norm_sf(z: float) -> float:
    """標準正規の上側確率 P(Z > z)."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def two_sided_p(z: float) -> float:
    return 2.0 * norm_sf(abs(z))


def z_from(est: float, se: float) -> float:
    """Est / se。se = 0 は est の符号で ±inf (est = 0 なら 0)."""
    if se > 0.0:
        return est / se
    if est == 0.0:
        return 0.0
    return math.copysign(math.inf, est)


def unpaired_z(t_a: int, n_a: int, t_b: int, n_b: int) -> tuple[float, float]:
    """2 割合の対応なし z (pooled)。(p_a − p_b, z) を返す."""
    pa, pb = t_a / n_a, t_b / n_b
    p = (t_a + t_b) / (n_a + n_b)
    se = math.sqrt(p * (1.0 - p) * (1.0 / n_a + 1.0 / n_b))
    return pa - pb, z_from(pa - pb, se)


def cluster_se(d: np.ndarray, clusters: np.ndarray) -> float:
    """平均の cluster-robust SE (CR1: G / (G − 1) の補正)。d と clusters は同じ長さ."""
    x = np.asarray(d, dtype=float)
    g = np.asarray(clusters)
    resid = x - x.mean()
    labels = np.unique(g)
    n_g = labels.size
    if n_g < 2:  # noqa: PLR2004
        msg = "cluster_se needs at least two clusters"
        raise ValueError(msg)
    sums = np.array([resid[g == lab].sum() for lab in labels])
    var = n_g / (n_g - 1) * float((sums**2).sum()) / x.size**2
    return math.sqrt(var)


def holm(pvals: Sequence[float], alpha: float) -> list[bool]:
    """Holm の step-down。棄却の真偽を入力の順で返す."""
    order = sorted(range(len(pvals)), key=lambda i: (pvals[i], i))
    out = [False] * len(pvals)
    m = len(pvals)
    for rank, i in enumerate(order):
        if pvals[i] <= alpha / (m - rank):
            out[i] = True
        else:
            break
    return out


def _r(x: float) -> float:
    return round(float(x), ROUND)


def t_two_sided_p(t: float, df: int) -> float:
    """Student t (整数の自由度) の両側 p。A&S 26.7.3・26.7.4 の有限和 (scipy を使わない)."""
    if df < 1:
        msg = "df must be a positive integer"
        raise ValueError(msg)
    if math.isinf(t):
        return 0.0
    theta = math.atan(abs(t) / math.sqrt(df))
    s, c2 = math.sin(theta), math.cos(theta) ** 2
    if df % 2:  # 奇数
        acc, term = 1.0, 1.0
        for k in range(1, (df - 1) // 2):
            term *= c2 * (2 * k) / (2 * k + 1)
            acc += term
        a = (2.0 / math.pi) * (theta + (s * math.cos(theta) * acc if df > 1 else 0.0))
    else:  # 偶数
        acc, term = 1.0, 1.0
        for k in range(1, df // 2):
            term *= c2 * (2 * k - 1) / (2 * k)
            acc += term
        a = s * acc
    return max(0.0, 1.0 - a)


# ------------------------------------------------------------ 梯子 (実験 1)

# 段は「この順に手順を置き換えたときの結果」。段の間の件数の差を 1 つの部品に帰属させない (Codex HIGH-1)。
STEPS: Final[tuple[str, ...]] = ("L0", "L1", "La", "Lb", "Lc", "Ld")


def unordered(models: Sequence[str]) -> list[tuple[str, str]]:
    return [
        (models[i], models[j])
        for i in range(len(models))
        for j in range(i + 1, len(models))
    ]


def oriented(a: str, b: str, est: float) -> list[str]:
    """差ありとした対を「高い − 低い」の向きで返す."""
    return [a, b] if est > 0 else [b, a]


def _pair_key(a: str, b: str) -> str:
    return f"{a} - {b}"


def sign3(reject: bool, est: float) -> int:  # noqa: FBT001
    """3 値: +1 = a − b が正で差あり、−1 = 負で差あり、0 = 検出なし."""
    if not reject:
        return 0
    return 1 if est > 0 else -1


def transitions(
    prev: Mapping[str, int], cur: Mapping[str, int]
) -> dict[str, list[str]]:
    """前の段からの追加・脱落・向きの逆転 (対の鍵で)."""
    return {
        "added": [k for k in cur if cur[k] and not prev[k]],
        "dropped": [k for k in cur if prev[k] and not cur[k]],
        "reversed": [k for k in cur if prev[k] and cur[k] and prev[k] != cur[k]],
    }


def ladder_battery(  # noqa: PLR0915
    battery: str,
    run: rd.RunRead,
    verdict: Mapping[str, Any],
    fixture: Mapping[str, Any],
    problems: list[str],
) -> dict[str, Any]:
    """1 task の梯子。対は report の順 (a, b) で向きを固定し、各段を +1 / 0 / −1 で記す."""
    v = verdict["batteries"][battery]
    r0, r1 = v["r_list"]
    r_list = list(range(r0, r1))
    report = list(v["report_set"])
    k_tests = int(verdict["K"])
    level = ALPHA / k_tests
    per_rep = un.UNITS_PER_REP[battery]
    spec = st.SPECS[battery]
    if v.get("concentration") is not None:
        problems.append(f"{battery}: concentration detected in the verdict")
    counts: dict[str, np.ndarray] = {}
    for m in report:
        sr = run.segments[rd.seg_name(rd.STAGE_MAIN, battery, m)]
        if sr.status != rd.R_OK:
            problems.append(f"{battery}/{m}: segment status {sr.status}")
            return {}
        counts[m] = un.unit_counts(battery, rd.unit_choices(battery, sr.rows), r_list)
    n_units = counts[report[0]].shape[0]
    n_reps = len(r_list)
    clusters = np.arange(n_units) // per_rep
    halves = st.half_labels(spec, r_list)
    acc = {m: counts[m][:, 0] / counts[m][:, 2] for m in report}
    qq = {m: (counts[m][:, 0] + counts[m][:, 1]) / counts[m][:, 2] for m in report}
    c_u = {m: un.unit_values(counts[m]) for m in report}

    # 照合: verdict の対の estimate・両向きの下限・halves
    for p in v["pairs"]:
        a, b = p["pair"]
        d = c_u[a] - c_u[b]
        got = [
            float(d.mean()),
            float(st.lower_bound(d, -2.0, 2.0, level)),
            float(st.lower_bound(-d, -2.0, 2.0, level)),
            *(float(d[halves == h].mean()) for h in (0, 1)),
        ]
        want = [
            p["estimate"],
            p["lower_bound_a_minus_b"],
            p["lower_bound_b_minus_a"],
            *p["halves"],
        ]
        if not all(sens._close(g, w) for g, w in zip(got, want, strict=True)):  # noqa: SLF001
            problems.append(f"{battery} {a}-{b}: estimate / bound / halves differ")

    pairs = unordered(report)
    keys = [_pair_key(a, b) for a, b in pairs]
    rows: dict[str, dict[str, Any]] = {}
    p1z: list[float] = []
    p1t: list[float] = []
    pa: list[float] = []
    for (a, b), key in zip(pairs, keys, strict=True):
        ta, na = int(counts[a][:, 0].sum()), int(counts[a][:, 2].sum())
        tb, nb = int(counts[b][:, 0].sum()), int(counts[b][:, 2].sum())
        d0, z0 = unpaired_z(ta, na, tb, nb)
        d_acc = acc[a] - acc[b]
        d_c = c_u[a] - c_u[b]
        d_q = qq[a] - qq[b]
        if not math.isclose(
            2.0 * float(d_acc.mean()),
            float(d_c.mean()) + float(d_q.mean()),
            abs_tol=1e-12,
        ):
            problems.append(f"{battery} {key}: 2Δacc ≠ ΔC + Δq")
        se_acc = cluster_se(d_acc, clusters)
        se_c = cluster_se(d_c, clusters)
        z1 = z_from(float(d_acc.mean()), se_acc)
        za = z_from(float(d_c.mean()), se_c)
        p1z.append(two_sided_p(z1))
        p1t.append(t_two_sided_p(z1, n_reps - 1))
        pa.append(two_sided_p(za))
        se_iid = float(d_c.std(ddof=1)) / math.sqrt(d_c.size)
        rows[key] = {
            "pair": [a, b],
            "acc_diff": _r(d0),
            "C_diff": _r(d_c.mean()),
            "q_diff": _r(d_q.mean()),
            "acc_diff_se_cluster": _r(se_acc),
            "C_diff_se_cluster": _r(se_c),
            "design_effect_C": _r((se_c / se_iid) ** 2) if se_iid > 0 else None,
            "p": {
                "L0": _r(two_sided_p(z0)),
                "L1": _r(p1z[-1]),
                "L1_t": _r(p1t[-1]),
                "La": _r(pa[-1]),
            },
            "L0": sign3(two_sided_p(z0) <= ALPHA, d0),
        }
    for key, r1z, r1t, ra in zip(
        keys, holm(p1z, ALPHA), holm(p1t, ALPHA), holm(pa, ALPHA), strict=True
    ):
        rows[key]["L1"] = sign3(r1z, rows[key]["acc_diff"])
        rows[key]["L1_t"] = sign3(r1t, rows[key]["acc_diff"])
        rows[key]["La"] = sign3(ra, rows[key]["C_diff"])

    # 片側の段 (Lb〜Ld) は順序あり 30 向き。対 (a, b) の行に、+ 向き (a − b) と − 向き (b − a) を畳む
    directed = [(a, b, 1) for a, b in pairs] + [(b, a, -1) for a, b in pairs]
    p_lb = []
    for x, y, _ in directed:
        d = c_u[x] - c_u[y]
        p_lb.append(
            norm_sf(z_from(float(d.mean()) - DELTA_MIN, cluster_se(d, clusters)))
        )
    rej_b = holm(p_lb, ALPHA)
    for key in keys:
        rows[key].update({"Lb": 0, "Lc": 0, "Ld": 0})
    for (x, y, sgn), rb in zip(directed, rej_b, strict=True):
        key = _pair_key(x, y) if sgn > 0 else _pair_key(y, x)
        d = c_u[x] - c_u[y]
        lc = st.rejects_lower(d, DELTA_MIN, -2.0, level)
        hv = [float(d[halves == h].mean()) for h in (0, 1)]
        ld = lc and all(h > DELTA_MIN for h in hv)
        for s, ok in (("Lb", rb), ("Lc", lc), ("Ld", ld)):
            if ok:
                if rows[key][s]:
                    problems.append(f"{battery} {key}: both directions at {s}")
                rows[key][s] = sgn
        if sgn > 0:
            rows[key]["lower_bound_a_minus_b"] = _r(st.lower_bound(d, -2.0, 2.0, level))
        else:
            rows[key]["lower_bound_b_minus_a"] = _r(st.lower_bound(d, -2.0, 2.0, level))

    # 照合: Ld = verdict の名指し (向きまで)
    got_named = sorted(
        tuple(oriented(*rows[k]["pair"], rows[k]["Ld"])) for k in keys if rows[k]["Ld"]
    )
    want_named = sorted(tuple(n["pair"]) for n in v["named"])
    if got_named != want_named:
        problems.append(f"{battery}: Ld differs from the named pairs of the verdict")

    # 名指しの対の並列の記述 (梯子の段ではない、Codex HIGH-3)
    fx_over = list(fixture["batteries"][battery]["nuisance_pairs_over_delta_min"])
    reps = sens.by_replicate(np.stack([c_u[m] for m in report]), n_reps, per_rep)
    idx = {m: i for i, m in enumerate(report)}
    named_desc = []
    for hi, lo in want_named:
        rep_lb = sens.lower(reps[idx[hi]] - reps[idx[lo]], level)
        named_desc.append(
            {
                "pair": [hi, lo],
                "policy_pair_same_sign_over_delta_min": bool(fx_over),
                "replicate_lower_bound": _r(rep_lb),
                "replicate_lower_bound_over_delta_min": rep_lb >= DELTA_MIN,
            }
        )

    per_step = {s: {k: rows[k][s] for k in keys} for s in (*STEPS, "L1_t")}
    steps_out: dict[str, Any] = {}
    prev = None
    for s in STEPS:
        cur = per_step[s]
        steps_out[s] = {
            "n": sum(1 for k in keys if cur[k]),
            "pairs": [oriented(*rows[k]["pair"], cur[k]) for k in keys if cur[k]],
            **({"from_previous": transitions(per_step[prev], cur)} if prev else {}),
        }
        prev = s
    steps_out["L1_t"] = {
        "n": sum(1 for k in keys if per_step["L1_t"][k]),
        "differs_from_L1": [
            k for k in keys if per_step["L1_t"][k] != per_step["L1"][k]
        ],
    }
    return {
        "R": n_reps,
        "K": k_tests,
        "n_units": n_units,
        "units_per_replicate": per_rep,
        "policy_pairs_over_delta_min": len(fx_over),
        "steps": steps_out,
        "acc_and_C_differ_in_sign": [
            k for k in keys if rows[k]["acc_diff"] * rows[k]["C_diff"] < 0
        ],
        "pairs": [rows[k] for k in keys],
        "named_descriptions": named_desc,
        "named_counts": {
            "named": len(named_desc),
            "no_policy_pair": sum(
                not n["policy_pair_same_sign_over_delta_min"] for n in named_desc
            ),
            "replicate_over_delta_min": sum(
                n["replicate_lower_bound_over_delta_min"] for n in named_desc
            ),
            "both": sum(
                (not n["policy_pair_same_sign_over_delta_min"])
                and n["replicate_lower_bound_over_delta_min"]
                for n in named_desc
            ),
        },
    }


# ------------------------------------------------------------ 実験 2 (段 3-2)

# 量: 正答率と C を、整列順だけ (al)・逆順だけ (anti)・両順の平均 (acc は mean2、C は T)、
# と順序の対比 P = (al − anti) / 2 (持ち帰り 2 に対応する量、Codex HIGH-4)。Holm は量ごとの 15 対。
E2_SERIES: Final[tuple[str, ...]] = (
    "acc_al",
    "acc_anti",
    "acc_mean2",
    "acc_P",
    "C_al",
    "C_anti",
    "C_T",
    "C_P",
)


def stage3(problems: list[str]) -> dict[str, Any]:
    verdict = json.loads((S3 / "verdict.json").read_text(encoding="utf-8"))
    reference, _ = rd.load_reference(S2 / "models.json")
    r_main = int(verdict["R"])
    report = list(verdict["reporting"])
    run = rc.read_run(
        S3, rc.STAGE_MAIN, reference, r_main=r_main, entrants=verdict["entrants"]
    )
    if run.violations:
        problems += [f"stage3 records: {x}" for x in run.violations]
        return {}
    by = run.by_model()
    r_list = s3.main_r(r_main)
    per_rep = s3.UNITS_PER_REP
    series: dict[str, dict[str, np.ndarray]] = {}
    desc = verdict["describe"]["models"]
    for m in report:
        arr = un3.model_arrays(by[m].rows, r_list)
        cc = arr["cell_counts"]  # (n, 2, 3) = 並び × (target, foil, 全)
        acc = cc[:, :, 0] / cc[:, :, 2]
        c = (cc[:, :, 0] - cc[:, :, 1]) / cc[:, :, 2]
        series[m] = {
            "acc_al": acc[:, 0],
            "acc_anti": acc[:, 1],
            "acc_mean2": acc.mean(axis=1),
            "acc_P": (acc[:, 0] - acc[:, 1]) / 2.0,
            "C_al": c[:, 0],
            "C_anti": c[:, 1],
            "C_T": c.mean(axis=1),
            "C_P": (c[:, 0] - c[:, 1]) / 2.0,
        }
        for q, key in (
            ("C_al", "C_al"),
            ("C_anti", "C_anti"),
            ("C_T", "T"),
            ("C_P", "P"),
        ):
            if not sens._close(float(series[m][q].mean()), desc[m][key]):  # noqa: SLF001
                problems.append(f"stage3 {m}: {key} differs")
        if not np.allclose(series[m]["C_P"], arr["p_units"], rtol=0.0, atol=1e-12):
            problems.append(f"stage3 {m}: P units differ")
    n_units = series[report[0]]["C_al"].size
    clusters = np.arange(n_units) // per_rep
    pairs = unordered(report)
    keys = [_pair_key(a, b) for a, b in pairs]
    out: dict[str, Any] = {
        "R": r_main,
        "n_units": n_units,
        "units_per_replicate": per_rep,
    }
    res: dict[str, dict[str, int]] = {}
    ests: dict[str, dict[str, float]] = {}
    for q in E2_SERIES:
        e, pv = [], []
        for a, b in pairs:
            d = series[a][q] - series[b][q]
            e.append(float(d.mean()))
            pv.append(two_sided_p(z_from(float(d.mean()), cluster_se(d, clusters))))
        res[q] = {
            k: sign3(r, x) for k, r, x in zip(keys, holm(pv, ALPHA), e, strict=True)
        }
        ests[q] = dict(zip(keys, e, strict=True))
        out[q] = {
            "n_reported": sum(1 for k in keys if res[q][k]),
            "reported": [
                oriented(*k.split(" - "), res[q][k]) for k in keys if res[q][k]
            ],
        }
    for s in ("acc", "C"):
        al, anti = res[f"{s}_al"], res[f"{s}_anti"]
        eal, eanti = ests[f"{s}_al"], ests[f"{s}_anti"]
        out[f"{s}_orders"] = {
            "point_sign_differs": [k for k in keys if eal[k] * eanti[k] < 0],
            "reported_opposite_directions": [
                k for k in keys if al[k] and anti[k] and al[k] != anti[k]
            ],
            "reported_in_one_order_only": [
                k for k in keys if bool(al[k]) != bool(anti[k])
            ],
            "reported_same_direction_in_both": [
                k for k in keys if al[k] and al[k] == anti[k]
            ],
        }
    named = {
        _pair_key(a, b) if _pair_key(a, b) in res["C_P"] else _pair_key(b, a): (a, b)
        for a, b in verdict["established"]
    }
    out["named_P"] = [list(p) for p in verdict["established"]]
    out["C_P_reported_vs_named"] = {
        "reported_not_named": [k for k in keys if res["C_P"][k] and k not in named],
        "named_not_reported": [k for k in named if not res["C_P"][k]],
    }
    out["pairs"] = [
        {
            "pair": k.split(" - "),
            **{q: _r(ests[q][k]) for q in E2_SERIES},
            "result": {q: res[q][k] for q in E2_SERIES},
        }
        for k in keys
    ]
    return out


# ------------------------------------------------------------ 入口


def stage2(problems: list[str]) -> dict[str, Any]:
    verdict = json.loads((S2 / "main" / "verdict.json").read_text(encoding="utf-8"))
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    reference, _ = rd.load_reference(S2 / "models.json")
    r_by = {b: verdict["batteries"][b]["R"] for b in BATTERIES}
    models_by = {b: verdict["batteries"][b]["entrants"] for b in BATTERIES}
    run = rd.read_run(
        S2, rd.STAGE_MAIN, reference, r_by_battery=r_by, models_by_battery=models_by
    )
    if run.violations:
        problems += [f"stage2 records: {x}" for x in run.violations]
        return {}
    return {b: ladder_battery(b, run, verdict, fixture, problems) for b in BATTERIES}


def compute(
    pinned: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    problems = sens.check_inputs(
        input_paths(), INPUT_SHA256 if pinned is None else pinned
    )
    if problems:
        return {}, problems
    body = {
        "schema": SCHEMA,
        "note": "見た後の分析 (post hoc)。段 2・段 3-2 の判定は変えない。",
        "alpha": ALPHA,
        "delta_min": DELTA_MIN,
        "experiment1_stage2": stage2(problems),
        "experiment2_stage3": stage3(problems),
        "inputs": dict(sorted(INPUT_SHA256.items())),
    }
    return body, problems


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--print-shas", action="store_true")
    args = ap.parse_args(argv)
    if args.print_shas:
        for name, p in sorted(input_paths().items()):
            print(f'    "{name}": "{sens._sha(p)}",')  # noqa: SLF001, T201
        return 0
    if args.out is None:
        ap.error("--out is required")
    body, problems = compute()
    if problems:
        for p in problems:
            print(f"[standard-comparison] {p}", file=sys.stderr)  # noqa: T201
        return 2
    try:
        with args.out.open("xb") as fh:
            fh.write(text(body).encode("utf-8"))
    except FileExistsError:
        print(f"refusing to overwrite {args.out}", file=sys.stderr)  # noqa: T201
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
