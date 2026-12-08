"""判別性 gate 段 3-3 — 感度の追加の記述 (q/r の寄与の分解・replicate の内の相関と SD).

論文04 の外枠 round-3 の Y3・Y9・Y18 (user 裁定 DU-7、2026-12-08)。判定は変えない。入力は
``benchmark_stage3_3_sensitivity`` と同じ (同じ sha256 の固定・同じ verdict.json との照合を通す)。

量 (``experiments/20261208-benchmark-stage3-3-sensitivity/notes.md`` の「追加」節):

* **q/r の寄与の分解**: C = q(2r − 1) なので、モデル対の差は中点 (q̄ = (q_a + q_b)/2、r̄ = (r_a + r_b)/2) で
  ΔC = Δq·(2r̄ − 1) + 2q̄·Δr と厳密に分かれる。前の項を q の寄与、後の項を r の寄与と呼ぶ (記述)。
  実験 1 は名指しの対の C の差、実験 2 は名指しの対の揃え・逆揃えそれぞれの C の差に当てる。
* **replicate の内の相関**: 単位の値 (実験 1 は C の単位値、実験 2 は P の単位値) とその対差について、
  replicate 平均の分散 × (1 replicate の単位の数) / 単位の分散 = design effect (deff)。deff = 1 なら replicate の内に
  相関が無く、replicate で束ねた下限が下がるのは観測の数が減ったため。ICC = (deff − 1) / (m − 1)。
* **replicate の間の SD**: 各モデルの replicate 平均の得点の SD と、名指しの対の replicate 平均の差の SD (Δ_min と並べる)。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import benchmark_stage2_records as rd  # noqa: E402
from scripts import benchmark_stage2_units as un  # noqa: E402
from scripts import benchmark_stage3_3_sensitivity as sens  # noqa: E402
from scripts import benchmark_stage3_records as rc  # noqa: E402
from scripts import benchmark_stage3_stats as s3  # noqa: E402
from scripts import benchmark_stage3_units as un3  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SCHEMA: Final[str] = "benchmark_stage3_3_followup/1"
OUT_JSON: Final[Path] = sens.EXP / "results" / "followup.json"
_r = sens._r  # noqa: SLF001
_close = sens._close  # noqa: SLF001


def decompose(qa: float, ra: float, qb: float, rb: float) -> dict[str, float]:
    """ΔC = Δq·(2r̄ − 1) + 2q̄·Δr (中点の恒等式)。"""
    qm, rm = (qa + qb) / 2.0, (ra + rb) / 2.0
    dq, dr = qa - qb, ra - rb
    return {
        "delta_C": qa * (2 * ra - 1) - qb * (2 * rb - 1),
        "q_part": dq * (2 * rm - 1),
        "r_part": 2 * qm * dr,
        "delta_q": dq,
        "delta_r": dr,
    }


def deff(units: np.ndarray, per_rep: int) -> dict[str, float | None]:
    """design effect と ICC (replicate 平均の分散 × m / 単位の分散)。単位の分散が 0 なら None."""
    x = np.asarray(units, dtype=float)
    reps = x.reshape(-1, per_rep).mean(axis=1)
    v_unit = float(x.var(ddof=1))
    if v_unit == 0.0:
        return {"deff": None, "icc": None, "rep_sd": _r(reps.std(ddof=1))}
    d = float(reps.var(ddof=1)) * per_rep / v_unit
    return {
        "deff": _r(d),
        "icc": _r((d - 1.0) / (per_rep - 1)),
        "rep_sd": _r(reps.std(ddof=1)),
    }


def _round(d: Mapping[str, float]) -> dict[str, float | None]:
    return {k: _r(v) for k, v in d.items()}


def stage2(problems: list[str]) -> dict[str, Any]:
    verdict = json.loads(
        (sens.S2 / "main" / "verdict.json").read_text(encoding="utf-8")
    )
    reference, _ = rd.load_reference(sens.S2 / "models.json")
    r_by = {b: verdict["batteries"][b]["R"] for b in sens.BATTERIES}
    models_by = {b: verdict["batteries"][b]["entrants"] for b in sens.BATTERIES}
    run = rd.read_run(
        sens.S2,
        rd.STAGE_MAIN,
        reference,
        r_by_battery=r_by,
        models_by_battery=models_by,
    )
    if run.violations:
        problems += [f"stage2 records: {x}" for x in run.violations]
        return {}
    out: dict[str, Any] = {}
    for b in sens.BATTERIES:
        v = verdict["batteries"][b]
        r0, r1 = v["r_list"]
        r_list = list(range(r0, r1))
        per_rep = un.UNITS_PER_REP[b]
        units, qr = {}, {}
        for m in v["report_set"]:
            sr = run.segments[rd.seg_name(rd.STAGE_MAIN, b, m)]
            c = un.unit_counts(b, rd.unit_choices(b, sr.rows), r_list)
            units[m] = un.unit_values(c)
            qr[m] = un.q_and_r(c)
        named = []
        for row in v["named"]:
            a, bb = row["pair"]
            dec = decompose(qr[a][0], qr[a][1], qr[bb][0], qr[bb][1])
            if not _close(dec["delta_C"], float((units[a] - units[bb]).mean())):
                problems.append(f"{b} {a}-{bb}: q(2r-1) differs from the unit mean")
            if not _close(dec["q_part"] + dec["r_part"], dec["delta_C"]):
                problems.append(f"{b} {a}-{bb}: decomposition does not add up")
            named.append(
                {
                    "pair": [a, bb],
                    "decomposition": _round(dec),
                    "pair_units": deff(units[a] - units[bb], per_rep),
                }
            )
        out[b] = {
            "units_per_replicate": per_rep,
            "named": named,
            "models": {m: deff(units[m], per_rep) for m in v["report_set"]},
        }
    return out


def stage3(problems: list[str]) -> dict[str, Any]:
    verdict = json.loads((sens.S3 / "verdict.json").read_text(encoding="utf-8"))
    reference, _ = rd.load_reference(sens.S2 / "models.json")
    r_main = int(verdict["R"])
    run = rc.read_run(
        sens.S3, rc.STAGE_MAIN, reference, r_main=r_main, entrants=verdict["entrants"]
    )
    if run.violations:
        problems += [f"stage3 records: {x}" for x in run.violations]
        return {}
    by = run.by_model()
    report = list(verdict["reporting"])
    arrays = {m: un3.model_arrays(by[m].rows, s3.main_r(r_main)) for m in report}
    per_rep = s3.UNITS_PER_REP
    named = []
    for a, b in verdict["established"]:
        by_order = {}
        for oi, order in enumerate(s3.ORDERS):
            qa, ra = (arrays[a]["breakdown"][order][k] for k in ("q", "r"))
            qb, rb = (arrays[b]["breakdown"][order][k] for k in ("q", "r"))
            dec = decompose(qa, ra, qb, rb)
            ca = s3.order_scores(arrays[a]["cell_scores"])[oi].mean()
            cb = s3.order_scores(arrays[b]["cell_scores"])[oi].mean()
            if not _close(dec["delta_C"], float(ca - cb)):
                problems.append(f"stage3 {a}-{b} {order}: q(2r-1) differs")
            by_order[order] = _round(dec)
        named.append(
            {
                "pair": [a, b],
                "by_order": by_order,
                "pair_units_P": deff(
                    arrays[a]["p_units"] - arrays[b]["p_units"], per_rep
                ),
            }
        )
    return {
        "units_per_replicate": per_rep,
        "named": named,
        "models_P": {m: deff(arrays[m]["p_units"], per_rep) for m in report},
    }


def compute(
    pinned: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    problems = sens.check_inputs(
        sens.input_paths(), sens.INPUT_SHA256 if pinned is None else pinned
    )
    if problems:
        return {}, problems
    body = {
        "schema": SCHEMA,
        "note": "記述 (感度分析の追加)。段 2・段 3-2 の判定は変えない。",
        "experiment1_stage2": stage2(problems),
        "experiment2_stage3": stage3(problems),
        "inputs": dict(sorted(sens.INPUT_SHA256.items())),
    }
    return body, problems


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    body, problems = compute()
    if problems:
        for p in problems:
            print(f"[followup] {p}", file=sys.stderr)  # noqa: T201
        return 2
    try:
        with args.out.open("xb") as fh:
            fh.write(sens.text(body).encode("utf-8"))
    except FileExistsError:
        print(f"refusing to overwrite {args.out}", file=sys.stderr)  # noqa: T201
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
