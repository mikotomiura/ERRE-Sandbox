"""判別性 gate 段 3-3 — 段 2・段 3-2 の本走の記録から、解析単位の感度と内訳を CPU で再計算する (記述).

論文04 の外枠 round-2 の X11・X15・X9 (user 裁定 DU-3、2026-12-08)。判定は変えない。段 2・段 3-2 の
verdict・prereg・manifest は読むだけで、再判定しない。凍結の読み手・単位・統計は import だけで使う。

量 (``experiments/20261208-benchmark-stage3-3-sensitivity/notes.md``):

* (a) 名指しした対ごとに、単位を **項目の型** で束ねた片側下限 (判定と同じ betting の fixed-time 区間・同じ α/K)。
  型 = v2・v3 は probe (6)、O_time は (族, 部屋) (12)。単位を型ごとに r (と k) で平均した値の対差に当てる。
  並べて replicate で束ねた下限も出す (段 2 の v2・v3 は verdict にあるので照合、ほかは新規)。
* (b) 実験 1 (段 2) の名指しの対: Δ・下限・qΔ・rΔ・両モデルの 6 分類。
* (c) 実験 2 (段 3-2): 各モデルの C_al・C_anti とその両側区間、名指しの対の C_al・C_anti・T の差 (記述)。

再計算が同じ記録を読んだことの照合: 段 2 は対の estimate・名指しの下限・q・r・replicate 下限、段 3-2 は C_al・C_anti・
T・P と各区間・対の下限を verdict.json と比べ、1 つでも違えば結果を書かない (exit 2)。
"""

from __future__ import annotations

import argparse
import hashlib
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
from scripts import benchmark_stage3_records as rc  # noqa: E402
from scripts import benchmark_stage3_stats as s3  # noqa: E402
from scripts import benchmark_stage3_units as un3  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SCHEMA: Final[str] = "benchmark_stage3_3_sensitivity/1"
EXP: Final[Path] = (
    _REPO_ROOT / "experiments" / "20261208-benchmark-stage3-3-sensitivity"
)
OUT_JSON: Final[Path] = EXP / "results" / "sensitivity.json"
S2: Final[Path] = (
    _REPO_ROOT
    / "experiments"
    / "20261126-benchmark-stage2-discriminability"
    / "results"
)
S3: Final[Path] = (
    _REPO_ROOT / "experiments" / "20261130-benchmark-stage3-main" / "results"
)
BATTERIES: Final[tuple[str, ...]] = ("v2", "v3", "O_time")  # G は本走なし (STOP_POWER)
ATOL: Final[float] = 1e-9
ROUND: Final[int] = 12

MODEL_DIRS: Final[tuple[str, ...]] = (
    "gemma2_9b",
    "llama3.1_8b",
    "qwen3_1.7b",
    "qwen3_14b",
    "qwen3_4b-q4_K_M",
    "qwen3_8b",
)


def input_paths() -> dict[str, Path]:
    """照合する入力 (表示名 → path)。表示名は repo root からの相対."""
    paths = [
        S2 / "models.json",
        S2 / "main" / "segments.json",
        S2 / "main" / "verdict.json",
        S3 / "main" / "segments.json",
        S3 / "verdict.json",
    ]
    for b in BATTERIES:
        paths += [
            S2 / "main" / b / d / "attempt-1" / "records.jsonl" for d in MODEL_DIRS
        ]
    paths += [
        S3 / "main" / "O_time" / d / "attempt-1" / "records.jsonl" for d in MODEL_DIRS
    ]
    return {p.relative_to(_REPO_ROOT).as_posix(): p for p in paths}


# 入力の sha256 (この PR で固定。段 2・段 3-2 の verdict.json の inputs と一致することを test が見る)
INPUT_SHA256: Final[dict[str, str]] = {
    "experiments/20261126-benchmark-stage2-discriminability/results/main/O_time/gemma2_9b/attempt-1/records.jsonl": "470106fa92edd0343779126ea29ecde19e3fc9b2d674700b2ca8282fb4fc6ffd",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/O_time/llama3.1_8b/attempt-1/records.jsonl": "94af24798918c3237c17a0702c45a346f28788b2d86d07f65a842c7cda11985c",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/O_time/qwen3_1.7b/attempt-1/records.jsonl": "1d440bf298a676096519cb8b6eb1bd734a2813476770fa5c038c2bf5b6fa3441",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/O_time/qwen3_14b/attempt-1/records.jsonl": "1ffa8d645cb78ef8e8e19d8fbab8af43848c3aa81f17debc6c514aee33aa6b35",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/O_time/qwen3_4b-q4_K_M/attempt-1/records.jsonl": "3b012999b87131f346fb228125e348c86eed65d51e44b54c9a30524381bda1b8",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/O_time/qwen3_8b/attempt-1/records.jsonl": "7f2f98f8fd1b972d117ba69e438a13b8632f79881f09a1986b9bc532cc570509",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/segments.json": "a370013bc525f78e16251d435e40417f5dce767c41b197a2414b354550326081",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v2/gemma2_9b/attempt-1/records.jsonl": "607b7b5fa0c5d080b784c6fe7d1eb07300d23606cb2a9c65dc053b26ad7756e5",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v2/llama3.1_8b/attempt-1/records.jsonl": "1837aaa64d77ac3d40bbc62a42b955c4006234a785c4829928fabb2dda9a65cd",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v2/qwen3_1.7b/attempt-1/records.jsonl": "dbf3805802aa0a16d6e1e8527fdfe71b8337c3e2a7133169b9d8407ead9e91a4",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v2/qwen3_14b/attempt-1/records.jsonl": "f3e8056b050647a0c9d467f286fcc99fd52287c7924610df9f9d0e86f23d49fe",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v2/qwen3_4b-q4_K_M/attempt-1/records.jsonl": "eac61c1f1b60267e40d10194f6430e7324d3496eca59f944d368bed4f6d28099",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v2/qwen3_8b/attempt-1/records.jsonl": "f6ff4131a2050c3f94fd98bf2d7ed3271ab57e3fe3f2a7dc5d7e51511eb232a4",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v3/gemma2_9b/attempt-1/records.jsonl": "134582a0361e994a4bd9b28dd9d24acea719505f3c02cb408e139dd0da2953aa",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v3/llama3.1_8b/attempt-1/records.jsonl": "b4e3aaf70a1fc58c374c54506cf3e8ecaaf6be6f5d771b3ff09fa45f7428b947",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v3/qwen3_1.7b/attempt-1/records.jsonl": "8d58a527a8eb4ad461f9b1f200704087fad113d0e3a5db8bc80f98fccc06273d",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v3/qwen3_14b/attempt-1/records.jsonl": "989d6e13e650d6214908a5c45ba8c3323fa9a1b07c5fdd4e00516287ed84935a",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v3/qwen3_4b-q4_K_M/attempt-1/records.jsonl": "9eda39fc8835915f0c745860201b413bd25a8d5fcb2d947d6659d845d5456a26",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/v3/qwen3_8b/attempt-1/records.jsonl": "27af81b30565cb8fadc5699746cdde0f5daecbade0513c13cb0a9ab80ebd42fd",
    "experiments/20261126-benchmark-stage2-discriminability/results/main/verdict.json": "fed772f7260815867a4a8086b63f3f180d05674dce193d7ad30d93261e9eca5a",
    "experiments/20261126-benchmark-stage2-discriminability/results/models.json": "d4215ee25ca65b35b4e6b10f89afeb2c2fddce3b44d49497ccdc6fa1a9c6e236",
    "experiments/20261130-benchmark-stage3-main/results/main/O_time/gemma2_9b/attempt-1/records.jsonl": "66456f150f4002422ab30d2fba932e24a8fe64f7263260490b66eb814e9ddbf8",
    "experiments/20261130-benchmark-stage3-main/results/main/O_time/llama3.1_8b/attempt-1/records.jsonl": "b639afd461cde30c3ba23eb63e8e09d21a0c3e8467be0a743cbf1a0ca157749c",
    "experiments/20261130-benchmark-stage3-main/results/main/O_time/qwen3_1.7b/attempt-1/records.jsonl": "522244f43a5fb5c5132f7c953c8043136316dc6885128242a72748aee77b9e85",
    "experiments/20261130-benchmark-stage3-main/results/main/O_time/qwen3_14b/attempt-1/records.jsonl": "4d0da0a7258847cfa3340497df8a885cc9db8fd8b4875f0993584a508e4d1ce9",
    "experiments/20261130-benchmark-stage3-main/results/main/O_time/qwen3_4b-q4_K_M/attempt-1/records.jsonl": "c55b4f56f56b823957617ab314d355008ad03a1e9e7feb018e7ca038558f242f",
    "experiments/20261130-benchmark-stage3-main/results/main/O_time/qwen3_8b/attempt-1/records.jsonl": "ddb3f95aa82b85dd2fe1a57aca134b36eb4b9618092175bd1d6c14db5ff24f33",
    "experiments/20261130-benchmark-stage3-main/results/main/segments.json": "6d275d8284e7fc366ca194d57bcee66ea98d0c0d585dc9a01de54f47bb374983",
    "experiments/20261130-benchmark-stage3-main/results/verdict.json": "1725664cdc567104ed3eb03aefe57e5e466419665e60d3e6b171f5befb1eb228",
}


class InputError(RuntimeError):
    """入力の sha が固定値と違う・照合が崩れた (結果を書かない)."""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_inputs(paths: Mapping[str, Path], pinned: Mapping[str, str]) -> list[str]:
    """固定した sha と実物を比べる。固定が無い・読めない・違う、をすべて違反に数える."""
    out = []
    if set(paths) != set(pinned):
        out.append("pinned input set differs from the expected paths")
    for name, p in sorted(paths.items()):
        want = pinned.get(name)
        try:
            got = _sha(p)
        except OSError:
            out.append(f"{name}: unreadable")
            continue
        if want != got:
            out.append(f"{name}: sha256 {got} != pinned {want}")
    return out


# ------------------------------------------------------------ 束ね


def bundle(units: np.ndarray, n_reps: int, per_rep: int, group: int) -> np.ndarray:
    """(M, n_reps × per_rep) の単位値を項目の型で束ねる.

    単位の順は r が外側で、1 replicate の中の per_rep 個は「型 × 型の内の index (k)」の順 (型が外側、
    group 個ずつ)。型ごとに r と k で平均した (M, per_rep / group) を返す。
    """
    x = np.asarray(units, dtype=float)
    if x.ndim != 2 or x.shape[1] != n_reps * per_rep or per_rep % group:  # noqa: PLR2004
        msg = "units shape does not match n_reps × per_rep"
        raise ValueError(msg)
    return x.reshape(x.shape[0], n_reps, per_rep // group, group).mean(axis=(1, 3))


def by_replicate(units: np.ndarray, n_reps: int, per_rep: int) -> np.ndarray:
    x = np.asarray(units, dtype=float)
    return x.reshape(x.shape[0], n_reps, per_rep).mean(axis=2)


def lower(d: np.ndarray, level: float) -> float:
    return float(st.lower_bound(np.asarray(d, dtype=float), -2.0, 2.0, level))


DELTA_MIN: Final[float] = st.DELTA_MIN


def ceiling(d: np.ndarray, level: float) -> float:
    """同じ数の単位がすべて平均に等しいときの下限 (単位の数だけで決まる、束ねた下限の天井の目安)."""
    x = np.asarray(d, dtype=float)
    return lower(np.full(x.size, x.mean()), level)


N_SEARCH_MAX: Final[int] = 4096


def n_needed(mean: float, level: float) -> int | None:
    """すべての単位が ``mean`` のとき、下限が Δ_min 以上になる最小の単位の数 (N_SEARCH_MAX まで。無ければ None)."""

    def ok(n: int) -> bool:
        return lower(np.full(n, mean), level) >= DELTA_MIN

    if not ok(N_SEARCH_MAX):
        return None
    lo, hi = 1, N_SEARCH_MAX  # ok(hi) は真。下限は n について非減少 (定数の列)
    while lo < hi:
        mid = (lo + hi) // 2
        if ok(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo


def _r(x: float | None) -> float | None:
    return None if x is None else round(float(x), ROUND)


def _close(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(a, b, rel_tol=0.0, abs_tol=ATOL)


# 型の内の index の数 (単位の順で型の内側に並ぶもの)。v2・v3 は k、O_time は無し (部屋が型の最内)
TYPE_GROUP: Final[dict[str, int]] = {
    b: un._k_count(b)  # noqa: SLF001
    for b in BATTERIES
}


# ------------------------------------------------------------ 実験 1 (段 2)


def stage2_battery(
    battery: str,
    run: rd.RunRead,
    verdict: Mapping[str, Any],
    problems: list[str],
) -> dict[str, Any]:
    v = verdict["batteries"][battery]
    r0, r1 = v["r_list"]
    r_list = list(range(r0, r1))
    report = list(v["report_set"])
    k_tests = int(verdict["K"])
    level = st.ALPHA / k_tests
    per_rep = un.UNITS_PER_REP[battery]
    counts = {}
    for m in report:
        sr = run.segments[rd.seg_name(rd.STAGE_MAIN, battery, m)]
        if sr.status != rd.R_OK:
            problems.append(f"{battery}/{m}: segment status {sr.status}")
            return {}
        counts[m] = un.unit_counts(battery, rd.unit_choices(battery, sr.rows), r_list)
    u = np.stack([un.unit_values(counts[m]) for m in report])
    idx = {m: i for i, m in enumerate(report)}
    # 照合: 対の estimate、名指しの下限、q・r、v2/v3 の replicate 下限
    for row in v["pairs"]:
        a, b = row["pair"]
        if not _close(float((u[idx[a]] - u[idx[b]]).mean()), row["estimate"]):
            problems.append(f"{battery} {a}-{b}: estimate differs")
    qr = {m: un.q_and_r(counts[m]) for m in report}
    for m in report:
        if not (
            _close(qr[m][0], v["models"][m]["q"])
            and _close(qr[m][1], v["models"][m]["r"])
        ):
            problems.append(f"{battery} {m}: q/r differs")
    if "replicate_lower_bounds" in v:
        rep = st.replicate_lower_bounds(u, per_rep, k_tests)
        for key, val in rep.items():
            a, b = (report[int(i)] for i in key.split("-"))
            if not _close(val, v["replicate_lower_bounds"][f"{a} - {b}"]):
                problems.append(f"{battery} {a}-{b}: replicate bound differs")
    types = bundle(u, len(r_list), per_rep, TYPE_GROUP[battery])
    reps = by_replicate(u, len(r_list), per_rep)
    named = []
    for row in v["named"]:
        a, b = row["pair"]
        d = u[idx[a]] - u[idx[b]]
        lb = lower(d, level)
        if not _close(lb, row["lower_bound"]):
            problems.append(f"{battery} {a}-{b}: named lower bound differs")
        dt = types[idx[a]] - types[idx[b]]
        dr = reps[idx[a]] - reps[idx[b]]
        named.append(
            {
                "pair": [a, b],
                "delta": _r(d.mean()),
                "lower_bound_unit": _r(lb),
                "lower_bound_replicate": _r(lower(dr, level)),
                "lower_bound_item_type": _r(lower(dt, level)),
                "item_type_diffs": [_r(x) for x in dt],
                "item_type_diffs_min": _r(dt.min()),
                "item_type_positive": int((dt > 0).sum()),
                "item_type_over_delta_min": int((dt > DELTA_MIN).sum()),
                "lower_bound_item_type_if_constant": _r(ceiling(dt, level)),
                "n_types_needed_if_constant": n_needed(float(dt.mean()), level),
                "q_diff": _r(qr[a][0] - qr[b][0]),
                "r_diff": None
                if qr[a][1] is None or qr[b][1] is None
                else _r(qr[a][1] - qr[b][1]),
                "sensitivity_ok": bool(row["sensitivity_ok"]),
                "six_classes": {m: v["models"][m]["six_classes"] for m in (a, b)},
            }
        )
    return {
        "R": len(r_list),
        "K": k_tests,
        "level": level,
        "n_units": int(u.shape[1]),
        "n_item_types": int(types.shape[1]),
        "named": named,
        "named_over_delta_min": {
            "unit": sum(n["lower_bound_unit"] >= st.DELTA_MIN for n in named),
            "replicate": sum(n["lower_bound_replicate"] >= st.DELTA_MIN for n in named),
            "item_type": sum(n["lower_bound_item_type"] >= st.DELTA_MIN for n in named),
            "of": len(named),
        },
    }


def stage2(problems: list[str]) -> dict[str, Any]:
    verdict = json.loads((S2 / "main" / "verdict.json").read_text(encoding="utf-8"))
    reference, _ = rd.load_reference(S2 / "models.json")
    r_by = {b: verdict["batteries"][b]["R"] for b in BATTERIES}
    models_by = {b: verdict["batteries"][b]["entrants"] for b in BATTERIES}
    run = rd.read_run(
        S2, rd.STAGE_MAIN, reference, r_by_battery=r_by, models_by_battery=models_by
    )
    if run.violations:
        problems += [f"stage2 records: {x}" for x in run.violations]
        return {}
    return {b: stage2_battery(b, run, verdict, problems) for b in BATTERIES}


# ------------------------------------------------------------ 実験 2 (段 3-2)


def stage3(problems: list[str]) -> dict[str, Any]:
    verdict = json.loads((S3 / "verdict.json").read_text(encoding="utf-8"))
    reference, _ = rd.load_reference(S2 / "models.json")
    r_main = int(verdict["R"])
    report = list(verdict["reporting"])
    k_tests = int(verdict["K"])
    level = s3.ALPHA / k_tests
    run = rc.read_run(
        S3, rc.STAGE_MAIN, reference, r_main=r_main, entrants=verdict["entrants"]
    )
    if run.violations:
        problems += [f"stage3 records: {x}" for x in run.violations]
        return {}
    by = run.by_model()
    r_list = s3.main_r(r_main)
    arrays = {m: un3.model_arrays(by[m].rows, r_list) for m in report}
    desc = verdict["describe"]
    models = {}
    series: dict[str, dict[str, np.ndarray]] = {}
    for m in report:
        c_al, c_anti = s3.order_scores(arrays[m]["cell_scores"])
        series[m] = {
            "C_al": c_al,
            "C_anti": c_anti,
            "T": arrays[m]["t_units"],
            "P": arrays[m]["p_units"],
        }
        lv = s3.ALPHA / 2.0
        out = {}
        for q, x in series[m].items():
            lo, hi = (-1.0, 1.0)
            iv = [st.lower_bound(x, lo, hi, lv), st.upper_bound(x, lo, hi, lv)]
            want = desc["models"][m]
            if not (
                _close(float(x.mean()), want[q])
                and all(
                    _close(g, w) for g, w in zip(iv, want[f"{q}_interval"], strict=True)
                )
            ):
                problems.append(f"stage3 {m}: {q} or its interval differs")
            out[q] = _r(x.mean())
            out[f"{q}_interval"] = [_r(iv[0]), _r(iv[1])]
        models[m] = out
    per_rep = s3.UNITS_PER_REP
    named = []
    for a, b in verdict["established"]:
        d = series[a]["P"] - series[b]["P"]
        lb = lower(d, level)
        if not _close(lb, desc["pairs"][f"{a}|{b}"]["lower_bound"]):
            problems.append(f"stage3 {a}-{b}: lower bound differs")
        pt = np.stack([series[a]["P"], series[b]["P"]])
        types = bundle(pt, r_main, per_rep, 1)
        reps = by_replicate(pt, r_main, per_rep)
        dt = types[0] - types[1]
        named.append(
            {
                "pair": [a, b],
                "delta": _r(d.mean()),
                "lower_bound_unit": _r(lb),
                "lower_bound_replicate": _r(lower(reps[0] - reps[1], level)),
                "lower_bound_item_type": _r(lower(dt, level)),
                "item_type_diffs": [_r(x) for x in dt],
                "item_type_diffs_min": _r(dt.min()),
                "item_type_positive": int((dt > 0).sum()),
                "item_type_over_delta_min": int((dt > DELTA_MIN).sum()),
                "lower_bound_item_type_if_constant": _r(ceiling(dt, level)),
                "n_types_needed_if_constant": n_needed(float(dt.mean()), level),
                "diff_C_al": _r(models[a]["C_al"] - models[b]["C_al"]),
                "diff_C_anti": _r(models[a]["C_anti"] - models[b]["C_anti"]),
                "diff_T": _r(models[a]["T"] - models[b]["T"]),
            }
        )
    return {
        "R": r_main,
        "K": k_tests,
        "level": level,
        "n_units": int(series[report[0]]["P"].size),
        "n_item_types": per_rep,
        "models": models,
        "named": named,
        "named_over_delta_min": {
            "unit": sum(n["lower_bound_unit"] >= s3.DELTA_MIN for n in named),
            "replicate": sum(n["lower_bound_replicate"] >= s3.DELTA_MIN for n in named),
            "item_type": sum(n["lower_bound_item_type"] >= s3.DELTA_MIN for n in named),
            "of": len(named),
        },
        "named_diff_C_anti_negative": sum(n["diff_C_anti"] < 0 for n in named),
    }


# ------------------------------------------------------------ 入口


def compute(
    pinned: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    problems = check_inputs(input_paths(), INPUT_SHA256 if pinned is None else pinned)
    if problems:
        return {}, problems
    body = {
        "schema": SCHEMA,
        "note": "記述 (感度分析)。段 2・段 3-2 の判定は変えない。",
        "experiment1_stage2": stage2(problems),
        "experiment2_stage3": stage3(problems),
        "inputs": dict(sorted(INPUT_SHA256.items())),
    }
    return body, problems


def text(obj: object) -> str:
    return (
        json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        + "\n"
    )


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--print-shas", action="store_true", help="入力の sha256 を表示して終わる"
    )
    args = ap.parse_args(argv)
    if args.print_shas:
        for name, p in sorted(input_paths().items()):
            print(f'    "{name}": "{_sha(p)}",')  # noqa: T201
        return 0
    body, problems = compute()
    if problems:
        for p in problems:
            print(f"[sensitivity] {p}", file=sys.stderr)  # noqa: T201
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
