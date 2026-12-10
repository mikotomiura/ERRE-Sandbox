"""論文04 本文の直し (attack-me round-1) — 段 2・段 3-2 の本走の記録から見た後の量を CPU で再計算する (記述).

判定は変えない。段 2・段 3-2 の verdict・prereg・manifest は読むだけ。凍結の読み手・単位・統計は import だけで使う。

量 (``experiments/20261211-paper04-revision-posthoc/notes.md``):

* (X2) 方策の対の内訳: 名指しの対に併記した方策の対 (実験 1 の v3 の 15 対・実験 2 の 237 対) を、
  「属性を読まない方策どうし」と「属性の一部を読む方策を含む」に分けて数える。分類は登録の ``registered`` の族から機械で決める。
* (X7) replicate 平均の下限の天井: 名指しの対ごとに、R 個の replicate 平均がすべて観測の平均に等しいときの下限
  (= 分散 0 の下限。区間と R だけで決まる) と、Δ_min に届くのに要る replicate の数。項目の型の段の量と同じ形。
* (X8) Δ_min の掃引: Δ_min を 0.05・0.10・0.15 にして、凍結の判定関数 (``decide_battery``・``decide``) を
  記録の上でそのまま走らせ、梯子の各段の数を出す。0.10 の結果が凍結の verdict と一致しなければ書かない (exit 2)。
  同等域 (EQUIV)・集中の帯・α・K は変えない。
"""

from __future__ import annotations

import argparse
import contextlib
import json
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
    from collections.abc import Iterator, Mapping, Sequence

SCHEMA: Final[str] = "paper04_revision_posthoc/1"
S2: Final[Path] = sens.S2
S3: Final[Path] = sens.S3
FIX1: Final[Path] = S2 / "fixture_diffs_main.json"
FIX2: Final[Path] = S3 / "fixture_diffs.json"
OUT_JSON: Final[Path] = (
    _REPO_ROOT
    / "experiments"
    / "20261211-paper04-revision-posthoc"
    / "results"
    / "posthoc.json"
)
BATTERIES: Final[tuple[str, ...]] = ("v2", "v3", "O_time")
DELTAS: Final[tuple[float, ...]] = (0.05, 0.10, 0.15)
FROZEN_DELTA: Final[float] = 0.10
ROUND: Final[int] = 12

# 属性を読まない方策の族 (登録の ``registered``)。v3 は定理の族 (outcome_blind)、O_time は札の数字を見ない族
# (定理 1: tag_blind と、札の入れ替えに不変な tag_relative)。v2 は対で消える方策の一覧 (定理ではない、§3.2)。
BLIND: Final[dict[str, frozenset[str]]] = {
    "v2": frozenset(
        {"label_prior", "position", "priming", "recency_last_entry", "uniform_null"}
    ),
    "v3": frozenset({"outcome_blind"}),
    "O_time": frozenset({"tag_blind", "tag_relative"}),
}
# 実験 2 で足した位置の方策 (登録の 29 の外、prereg §I.3 の「位置の方策を加えた対」)
POSITION_EXTRA: Final[str] = "position_extra"


def _r(x: float) -> float:
    return round(float(x), ROUND)


def input_paths() -> dict[str, Path]:
    paths = dict(sens.input_paths())
    for p in (FIX1, FIX2):
        paths[p.relative_to(_REPO_ROOT).as_posix()] = p
    return paths


INPUT_SHA256: Final[dict[str, str]] = {
    **sens.INPUT_SHA256,
    "experiments/20261126-benchmark-stage2-discriminability/results/fixture_diffs_main.json": "61a567fb30f692db27ffbc870da8efd703bce4308f5ce3e46cc8cd3889063653",
    "experiments/20261130-benchmark-stage3-main/results/fixture_diffs.json": "3a89e1d49f7357c3c2d228f0a9bf85b705d2e57a2eb77ff34953182ce946512f",
}


@contextlib.contextmanager
def delta_min(value: float) -> Iterator[None]:
    """凍結の判定関数が読む Δ_min (モジュールの大域) を一時的に差し替える."""
    old2, old3 = st.DELTA_MIN, s3.DELTA_MIN
    st.DELTA_MIN, s3.DELTA_MIN = value, value
    try:
        yield
    finally:
        st.DELTA_MIN, s3.DELTA_MIN = old2, old3


# ------------------------------------------------------------ (X2) 方策の対の内訳


def _kind(battery: str, family: str) -> str:
    if family == POSITION_EXTRA:
        return "blind"
    return "blind" if family in BLIND[battery] else "reads_part"


def _breakdown(
    battery: str, pairs: Sequence[Mapping[str, Any]], family: Mapping[str, str]
) -> dict[str, Any]:
    out = {"both_blind": 0, "one_reads_part": 0, "both_read_part": 0}
    by_family: dict[str, int] = {}
    for p in pairs:
        ka, kb = (_kind(battery, family[p[k]]) for k in ("high", "low"))
        n_read = (ka == "reads_part") + (kb == "reads_part")
        key = ("both_blind", "one_reads_part", "both_read_part")[n_read]
        out[key] += 1
        fam = " + ".join(sorted((family[p["high"]], family[p["low"]])))
        by_family[fam] = by_family.get(fam, 0) + 1
    out["total"] = len(pairs)
    out["with_a_policy_that_reads_part"] = out["one_reads_part"] + out["both_read_part"]
    out["by_family"] = dict(sorted(by_family.items()))
    return out


def policy_pairs() -> dict[str, Any]:
    f1 = json.loads(FIX1.read_text(encoding="utf-8"))
    f2 = json.loads(FIX2.read_text(encoding="utf-8"))
    exp1 = {}
    for b in BATTERIES:
        v = f1["batteries"][b]
        fam = {k: x["registered"] for k, x in v["policies"].items()}
        exp1[b] = {
            "n_policies": v["n_policies"],
            "families": dict(sorted(fam.items())),
            "blind_families": sorted(BLIND[b]),
            "pairs_over_delta_min": _breakdown(
                b, v["nuisance_pairs_over_delta_min"], fam
            ),
        }
    fam_o = {
        k: x["registered"] for k, x in f1["batteries"]["O_time"]["policies"].items()
    }
    fam_pos = dict(fam_o)
    for k in f2["position_policy_P"]:
        fam_pos[k] = POSITION_EXTRA
    exp2 = {
        "n_policies": f2["n_policies"],
        "position_policies": sorted(f2["position_policy_P"]),
        "registered_pairs_over_delta_min": _breakdown(
            "O_time", f2["pairs_over_delta_min"], fam_o
        ),
        "with_position_pairs_over_delta_min": _breakdown(
            "O_time", f2["pairs_over_delta_min_with_position"], fam_pos
        ),
        "registered_blind_pairs_over_delta_min_examples": [
            p
            for p in f2["pairs_over_delta_min"]
            if _kind("O_time", fam_o[p["high"]]) == "blind"
            and _kind("O_time", fam_o[p["low"]]) == "blind"
        ][:3],
    }
    return {"experiment1": exp1, "experiment2": exp2}


def _policy_values(battery: str | None) -> list[float]:
    """Δ_min を変えたときの方策の対の点検に使う、陽性対照を除く方策の値 (実験 1 は C、実験 2 は P)."""
    if battery is None:
        f2 = json.loads(FIX2.read_text(encoding="utf-8"))
        return [float(x) for x in f2["policy_P"].values()]
    f1 = json.loads(FIX1.read_text(encoding="utf-8"))
    pol = f1["batteries"][battery]["policies"]
    return [float(x["C"]) for x in pol.values() if not x["positive_control"]]


def _n_policy_pairs_over(values: Sequence[float], d: float) -> int:
    v = list(values)
    return sum(
        abs(v[i] - v[j]) > d for i in range(len(v)) for j in range(i + 1, len(v))
    )


# ------------------------------------------------------------ 記録の読み込み


def _load_stage2() -> tuple[dict[str, Any], dict[str, Any]]:
    verdict = json.loads((S2 / "main" / "verdict.json").read_text(encoding="utf-8"))
    reference, _ = rd.load_reference(S2 / "models.json")
    r_by = {b: verdict["batteries"][b]["R"] for b in BATTERIES}
    models_by = {b: verdict["batteries"][b]["entrants"] for b in BATTERIES}
    run = rd.read_run(
        S2, rd.STAGE_MAIN, reference, r_by_battery=r_by, models_by_battery=models_by
    )
    if run.violations:
        msg = f"stage2 records: {run.violations}"
        raise sens.InputError(msg)
    data = {}
    for b in BATTERIES:
        v = verdict["batteries"][b]
        r0, r1 = v["r_list"]
        r_list = list(range(r0, r1))
        report = list(v["report_set"])
        counts = []
        for m in report:
            sr = run.segments[rd.seg_name(rd.STAGE_MAIN, b, m)]
            counts.append(un.unit_counts(b, rd.unit_choices(b, sr.rows), r_list))
        data[b] = {
            "report": report,
            "r_list": r_list,
            "units": np.stack([un.unit_values(c) for c in counts]),
            "counts": np.stack(counts),
            "halves": st.half_labels(st.SPECS[b], r_list),
            "K": int(verdict["K"]),
            "sum_M": int(v["sum_M"]) if "sum_M" in v else int(verdict["sum_M"]),
            "n_entered": int(v["n_entered"]),
            "per_rep": un.UNITS_PER_REP[b],
        }
    return verdict, data


def _load_stage3() -> tuple[dict[str, Any], dict[str, Any]]:
    verdict = json.loads((S3 / "verdict.json").read_text(encoding="utf-8"))
    reference, _ = rd.load_reference(S2 / "models.json")
    r_main = int(verdict["R"])
    report = list(verdict["reporting"])
    run = rc.read_run(
        S3, rc.STAGE_MAIN, reference, r_main=r_main, entrants=verdict["entrants"]
    )
    if run.violations:
        msg = f"stage3 records: {run.violations}"
        raise sens.InputError(msg)
    by = run.by_model()
    r_list = s3.main_r(r_main)
    arrays = {m: un3.model_arrays(by[m].rows, r_list) for m in report}
    return verdict, {
        "report": report,
        "R": r_main,
        "x": np.stack([arrays[m]["cell_scores"] for m in report]),
        "counts": np.stack([arrays[m]["cell_counts"] for m in report]),
        "p": np.stack([arrays[m]["p_units"] for m in report]),
        "halves": s3.half_labels(r_list),
        "K": int(verdict["K"]),
        "n_entered": int(verdict["n_entered"]),
        "per_rep": s3.UNITS_PER_REP,
    }


# ------------------------------------------------------------ 梯子 (Δ_min ごと)


def _rep_lower(units: np.ndarray, a: int, b: int, per_rep: int, level: float) -> float:
    reps = sens.by_replicate(units[[a, b]], units.shape[1] // per_rep, per_rep)
    return sens.lower(reps[0] - reps[1], level)


def ladder_stage2(data: Mapping[str, Any], d: float) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for b in BATTERIES:
        x = data[b]
        with delta_min(d):
            dec = st.decide_battery(
                x["units"],
                x["K"],
                x["sum_M"],
                x["halves"],
                cell_counts=x["counts"],
                n_entered=x["n_entered"],
            )
        level = st.ALPHA / x["K"]
        policy_pairs_over = _n_policy_pairs_over(_policy_values(b), d)
        rows = []
        for a, bb in dec.established:
            rows.append(
                {
                    "pair": [x["report"][a], x["report"][bb]],
                    "sensitivity_ok": (a, bb) in dec.sensitivity_ok,
                    "replicate_lower_bound": _r(
                        _rep_lower(x["units"], a, bb, x["per_rep"], level)
                    ),
                }
            )
        out[b] = {
            "verdict": dec.verdict,
            "named": rows,
            "policy_pairs_over_delta_min": policy_pairs_over,
        }
    return out


def ladder_stage3(data: Mapping[str, Any], d: float) -> dict[str, Any]:
    with delta_min(d):
        dec = s3.decide(
            data["x"],
            data["K"],
            data["halves"],
            n_entered=data["n_entered"],
            cell_counts=data["counts"],
        )
    level = s3.ALPHA / data["K"]
    rows = [
        {
            "pair": [data["report"][a], data["report"][b]],
            "sensitivity_ok": (a, b) in dec.sensitivity_ok,
            "replicate_lower_bound": _r(
                _rep_lower(data["p"], a, b, data["per_rep"], level)
            ),
        }
        for a, b in dec.established
    ]
    return {
        "verdict": dec.verdict,
        "named": rows,
        "policy_pairs_over_delta_min": _n_policy_pairs_over(_policy_values(None), d),
    }


def _steps(groups: Sequence[Mapping[str, Any]], d: float) -> dict[str, int]:
    """梯子の段の数: 名指し → 方策の対で作れない → + 感度 (最悪の割付) → + replicate 平均の下限 ≥ Δ_min."""
    s = {"named": 0, "no_policy_pair": 0, "worst_case": 0, "replicate": 0}
    for g in groups:
        for row in g["named"]:
            s["named"] += 1
            if g["policy_pairs_over_delta_min"]:
                continue
            s["no_policy_pair"] += 1
            if not row["sensitivity_ok"]:
                continue
            s["worst_case"] += 1
            if row["replicate_lower_bound"] >= d:
                s["replicate"] += 1
    return s


# ------------------------------------------------------------ (X7) replicate 平均の下限の天井


def replicate_ceiling(
    units: np.ndarray, pairs: Sequence[tuple[int, int]], per_rep: int, level: float
) -> list[dict[str, Any]]:
    out = []
    n_reps = units.shape[1] // per_rep
    for a, b in pairs:
        reps = sens.by_replicate(units[[a, b]], n_reps, per_rep)
        dr = reps[0] - reps[1]
        out.append(
            {
                "pair": [a, b],
                "delta": _r(dr.mean()),
                "replicate_lower_bound": _r(sens.lower(dr, level)),
                "replicate_lower_bound_if_constant": _r(sens.ceiling(dr, level)),
                "n_replicates_needed_if_constant": sens.n_needed(
                    float(dr.mean()), level
                ),
            }
        )
    return out


# ------------------------------------------------------------ 入口


def _names(report: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    for row in rows:
        a, b = row["pair"]
        row["pair"] = [report[a], report[b]]


def compute(
    pinned: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    problems = sens.check_inputs(
        input_paths(), INPUT_SHA256 if pinned is None else pinned
    )
    if problems:
        return {}, problems
    v2_verdict, d2 = _load_stage2()
    v3_verdict, d3 = _load_stage3()

    sweep = {}
    for d in DELTAS:
        e1 = ladder_stage2(d2, d)
        e2 = ladder_stage3(d3, d)
        sweep[f"{d:.2f}"] = {
            "experiment1": e1,
            "experiment2": e2,
            "steps_experiment1": _steps([e1[b] for b in BATTERIES], d),
            "steps_experiment2": _steps([e2], d),
        }
    # 自己照合: 凍結の Δ_min で verdict と一致すること
    at = sweep[f"{FROZEN_DELTA:.2f}"]
    for b in BATTERIES:
        want = v2_verdict["batteries"][b]["named"]
        got = at["experiment1"][b]["named"]
        if [w["pair"] for w in want] != [g["pair"] for g in got] or [
            w["sensitivity_ok"] for w in want
        ] != [g["sensitivity_ok"] for g in got]:
            problems.append(f"stage2 {b}: named/sensitivity differ from verdict")
        rep_want = v2_verdict["batteries"][b].get("replicate_lower_bounds")
        if rep_want is not None:
            for g in got:
                key = f"{g['pair'][0]} - {g['pair'][1]}"
                if abs(rep_want[key] - g["replicate_lower_bound"]) > sens.ATOL:
                    problems.append(f"stage2 {b} {g['pair']}: replicate bound differs")
    got3 = at["experiment2"]["named"]
    if [list(p) for p in v3_verdict["established"]] != [g["pair"] for g in got3]:
        problems.append("stage3: named differ from verdict")
    if [list(p) for p in v3_verdict["sensitivity_ok"]] != [
        g["pair"] for g in got3 if g["sensitivity_ok"]
    ]:
        problems.append("stage3: sensitivity differs from verdict")

    ceil1 = {}
    for b in BATTERIES:
        x = d2[b]
        rep = x["report"]
        pairs = [
            (rep.index(n["pair"][0]), rep.index(n["pair"][1]))
            for n in v2_verdict["batteries"][b]["named"]
        ]
        rows = replicate_ceiling(x["units"], pairs, x["per_rep"], st.ALPHA / x["K"])
        _names(rep, rows)
        ceil1[b] = {"R": len(x["r_list"]), "named": rows}
    rep3 = d3["report"]
    pairs3 = [(rep3.index(a), rep3.index(b)) for a, b in v3_verdict["established"]]
    rows3 = replicate_ceiling(d3["p"], pairs3, d3["per_rep"], s3.ALPHA / d3["K"])
    _names(rep3, rows3)

    body = {
        "schema": SCHEMA,
        "note": "見た後の記述。段 2・段 3-2 の判定は変えない。Δ_min の掃引は凍結の判定関数を記録にそのまま当てた。",
        "policy_pairs": policy_pairs(),
        "replicate_ceiling": {
            "experiment1": ceil1,
            "experiment2": {"R": d3["R"], "named": rows3},
        },
        "delta_min_sweep": sweep,
        "inputs": dict(sorted(INPUT_SHA256.items())),
    }
    return body, problems


def text(obj: object) -> str:
    return sens.text(obj)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--print-shas", action="store_true")
    args = ap.parse_args(argv)
    if args.print_shas:
        for name, p in sorted(input_paths().items()):
            print(f'    "{name}": "{sens._sha(p)}",')  # noqa: T201, SLF001
        return 0
    body, problems = compute()
    if problems:
        for p in problems:
            print(f"[posthoc] {p}", file=sys.stderr)  # noqa: T201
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
