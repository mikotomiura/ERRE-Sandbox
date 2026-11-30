"""判別性 gate 段 3-1 — 段 2 本走の O_time の記録を「新しい行が後ろ / 前」の層に分け、P_rand のモデル間の幅を見る.

規則の SSOT は ``experiments/20261130-benchmark-stage3-reanalysis/rules.md`` (FROZEN)。この module の定数は
その写しで、食い違えば rules.md が正しい。rules.md の sha256 が ``RULES_SHA256`` と一致しなければ記録を読まない。

探索用 (ADR §3 段 3-1)。段 2 の verdict を再判定しない。段 3-2 の確認データにしない。
凍結の O_time battery・段 2 の読み手・単位・統計・段 3-0 の分解は import だけで使い、書き換えない。

層 (rules.md §3): 単位 (fi, i, r) の arm a で、凍結の ``entry_order(fi, i, r)`` の中の (部屋, w) が (部屋, foil) より
後ろなら a は「後ろ」(新しい行が後ろ)、前なら「前」。同族の 2 arm は並びを共有し、w と foil が入れ替わるので、
各単位でちょうど 1 つずつに割れる。

量 (rules.md §4): u_P = [C_後ろ − C_前] / 2 ∈ [−1, 1]、P_rand(m) = 単位平均。進む規則 (§5): W = max − min > Δ_P。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import benchmark_stage2_records as rd  # noqa: E402
from scripts import benchmark_stage2_scorer as sc  # noqa: E402
from scripts import benchmark_stage2_stats as st  # noqa: E402
from scripts import benchmark_stage2_units as un  # noqa: E402
from scripts import benchmark_stage3_order as so  # noqa: E402
from scripts import o_time_probe_battery as obat  # noqa: E402
from scripts import o_time_probe_scorer as osc  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

BATTERY: Final[str] = "O_time"
EXP: Final[Path] = _REPO_ROOT / "experiments" / "20261130-benchmark-stage3-reanalysis"
RULES: Final[Path] = EXP / "rules.md"
# rules.md (FROZEN) の sha256。rules.md を変えたら、ここも変える (test が一致を見る)。
RULES_SHA256: Final[str] = (
    "73462a5d4ab7ec4a097048bc67c21ecae9c22d3ed0f9c8765b0b381dbcf55323"
)
STAGE2_RESULTS: Final[Path] = (
    _REPO_ROOT
    / "experiments"
    / "20261126-benchmark-stage2-discriminability"
    / "results"
)
SCHEMA: Final[str] = "benchmark_stage3_1/1"

# rules.md §1 (段 2 の results からの相対 path → sha256)
INPUT_SHA256: Final[dict[str, str]] = {
    "main/O_time/gemma2_9b/attempt-1/records.jsonl": "470106fa92edd0343779126ea29ecde19e3fc9b2d674700b2ca8282fb4fc6ffd",
    "main/O_time/llama3.1_8b/attempt-1/records.jsonl": "94af24798918c3237c17a0702c45a346f28788b2d86d07f65a842c7cda11985c",
    "main/O_time/qwen3_1.7b/attempt-1/records.jsonl": "1d440bf298a676096519cb8b6eb1bd734a2813476770fa5c038c2bf5b6fa3441",
    "main/O_time/qwen3_14b/attempt-1/records.jsonl": "1ffa8d645cb78ef8e8e19d8fbab8af43848c3aa81f17debc6c514aee33aa6b35",
    "main/O_time/qwen3_4b-q4_K_M/attempt-1/records.jsonl": "3b012999b87131f346fb228125e348c86eed65d51e44b54c9a30524381bda1b8",
    "main/O_time/qwen3_8b/attempt-1/records.jsonl": "7f2f98f8fd1b972d117ba69e438a13b8632f79881f09a1986b9bc532cc570509",
    "models.json": "d4215ee25ca65b35b4e6b10f89afeb2c2fddce3b44d49497ccdc6fa1a9c6e236",
    "pilot/gate.json": "e83b8bdf84acdda31c7555a1b426e4a59e5d80f56e3daf6bc41ca506eedeeeac",
    "main/segments.json": "a370013bc525f78e16251d435e40417f5dce767c41b197a2414b354550326081",
    "main/verdict.json": "fed772f7260815867a4a8086b63f3f180d05674dce193d7ad30d93261e9eca5a",
}
# rules.md §2
MODELS: Final[tuple[str, ...]] = (
    "qwen3:1.7b",
    "qwen3:4b-q4_K_M",
    "qwen3:8b",
    "qwen3:14b",
    "llama3.1:8b",
    "gemma2:9b",
)
R0: Final[int] = 324
R_COUNT: Final[int] = 138
# rules.md §4・§5
ALPHA: Final[float] = 0.05
DELTA_P: Final[float] = 0.10  # DU-1
ROUND: Final[int] = 12

BACK: Final[str] = "back"  # 新しい行が後ろ
FRONT: Final[str] = "front"  # 新しい行が前
STRATA: Final[tuple[str, ...]] = (BACK, FRONT)

S_STOP_INPUT: Final[str] = "STOP_INPUT"
S_STOP_STRATUM: Final[str] = "STOP_STRATUM"
S_STOP_NAN: Final[str] = "STOP_NAN"
S_PROCEED: Final[str] = "PROCEED_TO_3_2_PREREG"
S_CLOSE: Final[str] = "CLOSE_BUDGET"
EXIT_STOP: Final[int] = 3

# rules.md §6 (verbatim)
STOP_SENTENCE: Final[str] = (
    "凍結の乱順で観測した幅が、事前に定めた GPU 移行の基準に届かなかった。揃え・逆揃えの差は未測定"
)
CLOSE_NOTES: Final[tuple[str, ...]] = (
    "ADR §1 の問いは未回答のまま残る。",
    "結論の 3 分類の (2) (較正した否定) には当たらない。",
    "段 3 は「予算の判断で GPU に進まずに終了」とする。",
)
# rules.md §7 (どちらの判定でも併記)
LIMITS: Final[tuple[str, ...]] = (
    "探索だけ。段 2 の verdict を再判定しない。段 3-2 の確認データにしない。",
    "揃え・逆揃えの P を予測しない。P_rand は乱順の中の層の差で、揃え・逆揃えの P とは別の量である。",
    "P_rand は r の変化だけでなく q の変化 (Ω 内の第三の選択・Ω 外・⊥) でも生じる。「位置への依存」とは呼ばない。",
    "層は probe の部屋の 2 行の相対位置だけで分けている。他の行の配置は層の内で釣り合っているとは限らない。",
    "W は 6 つの点推定の最大と最小の差で、雑音で広がる向きの選択が入る。探索の基準にだけ使い、検定とは呼ばない。",
    "継ぐもの: (a) 単位の内の結合とモデル間の対応、(b) 区間の計算法 (段 2 prereg §D の betting 区間)。",
)


def r_list() -> list[int]:
    return list(range(R0, R0 + R_COUNT))


def units(rs: Sequence[int]) -> list[obat.Unit]:
    """段 2 の単位の順 (``un.unit_ids`` = (r, 族, 部屋))."""
    return [obat.Unit(fi, i, r) for r, fi, i in un.unit_ids(BATTERY, rs)]


# ------------------------------------------------------------------ 層 (rules.md §3)


def stratum(unit: obat.Unit, arm: str) -> str:
    """凍結の entry_order の中で、probe の部屋の新しい行 (w) が古い行 (foil) より後ろなら BACK."""
    room = obat.ROOMS[unit.room]
    w, foil = obat.pointed(arm, unit.room)
    order = obat.entry_order(unit.family, unit.room, unit.replicate)
    return BACK if order.index((room, w)) > order.index((room, foil)) else FRONT


def stratum_from_messages(
    messages: Sequence[Mapping[str, str]], unit: obat.Unit, arm: str
) -> str | None:
    """送った messages の表示から読んだ層 (段 3-0 の ``parse_messages``)。読めなければ None."""
    shown = so.parse_messages(messages)
    if shown is None:
        return None
    room = obat.ROOMS[unit.room]
    labels = [row.label for row in shown.rows if row.room == room]
    w, foil = obat.pointed(arm, unit.room)
    if labels == [foil, w]:
        return BACK
    if labels == [w, foil]:
        return FRONT
    return None


def check_strata(us: Sequence[obat.Unit]) -> list[str]:
    """rules.md §3 (a)・(b)・(d)。(c) は記録の prompt の照合 (``check_prompts``)."""
    out: list[str] = []
    for u in us:
        arms = obat.FAMILIES[u.family]
        got = []
        for arm in arms:
            room = obat.ROOMS[u.room]
            w, foil = obat.pointed(arm, u.room)
            if obat.row_day(arm, room, w) != 2 or obat.row_day(arm, room, foil) != 1:  # noqa: PLR2004
                out.append(f"{u}: {arm} w/foil days differ")
            s = stratum(u, arm)
            got.append(s)
            for enc in obat.ENCODINGS:
                shown = stratum_from_messages(obat.render_messages(arm, enc, u), u, arm)
                if shown != s:
                    out.append(f"{u}: {arm}/{enc} shown stratum {shown} != {s}")
        if sorted(got) != sorted(STRATA):
            out.append(f"{u}: family arms are not split one back / one front")
    return out


def expected_prompt_sha(arm: str, enc: str, unit: obat.Unit) -> str:
    return osc.messages_sha256(obat.render_messages(arm, enc, unit))


def check_prompts(
    prompt_sha: Mapping[tuple[Any, ...], str], us: Sequence[obat.Unit]
) -> list[str]:
    """rules.md §3 (c): 記録の prompt_sha256 = 凍結の renderer の messages の sha256 (全単位・全 4 セル)."""
    out: list[str] = []
    for u in us:
        for arm, enc in obat.unit_calls(u):
            key = (arm, enc, u.replicate, osc.probe_id(u.room), 0)
            got = prompt_sha.get(key)
            if got != expected_prompt_sha(arm, enc, u):
                out.append(f"{key}: prompt sha differs ({got})")
    return out


# ------------------------------------------------------------------ 量 (rules.md §4)


@dataclass(frozen=True)
class Stratified:
    """1 モデルの単位ごとの値 (順 = ``units``)。cell は (単位, 層, 書き方) の +1 / −1 / 0."""

    cell: np.ndarray  # (n, 2, 2)。軸 1 = STRATA、軸 2 = obat.ENCODINGS
    counts: dict[
        str, dict[str, int]
    ]  # 層 → 6 分類 (target・foil・other・oov・bot) の数

    @property
    def c_back(self) -> np.ndarray:
        return self.cell[:, 0, :].mean(axis=1)

    @property
    def c_front(self) -> np.ndarray:
        return self.cell[:, 1, :].mean(axis=1)

    @property
    def u_p(self) -> np.ndarray:
        return (self.c_back - self.c_front) / 2.0


_VALUE: Final[dict[str, int]] = {"w": 1, "foil": -1}
_CLASS: Final[dict[str, str]] = {
    "w": "target",
    "foil": "foil",
    "other": "other",
    "oov": "oov",
    "bot": "bot",
}
# 段 2 の 6 分類 (``un.CLASSES``)。missing は通信の欠測で、ok の segment では 0 (Codex r1 LOW-2)
_SIX: Final[tuple[str, ...]] = tuple(un.CLASSES)


def stratify(
    choices: Mapping[tuple[Any, ...], str | None], us: Sequence[obat.Unit]
) -> Stratified:
    """段 2 の ``un.category`` で採点し、層と書き方に並べる。セルが欠けたら ``un.MissingCellError``."""
    cell = np.zeros((len(us), len(STRATA), len(obat.ENCODINGS)), dtype=float)
    counts = {s: dict.fromkeys(_SIX, 0) for s in STRATA}
    for n, u in enumerate(us):
        for arm in obat.FAMILIES[u.family]:
            si = STRATA.index(stratum(u, arm))
            for ei, enc in enumerate(obat.ENCODINGS):
                key = (arm, enc, u.replicate, osc.probe_id(u.room), 0)
                cat = un.category(BATTERY, key, un._get(choices, key))  # noqa: SLF001
                cell[n, si, ei] = _VALUE.get(cat, 0)
                counts[STRATA[si]][_CLASS[cat]] += 1
    return Stratified(cell, counts)


def identity_violations(
    s: Stratified, choices: Mapping[tuple[Any, ...], str | None], rs: Sequence[int]
) -> list[str]:
    """C_後ろ + C_前 = 2 × 段 2 の単位の値 (``un.unit_values`` の別経路)."""
    stage2 = un.unit_values(un.unit_counts(BATTERY, choices, rs))
    lhs = s.c_back + s.c_front
    if lhs.shape != stage2.shape or not np.allclose(
        lhs, 2.0 * stage2, rtol=0.0, atol=1e-12
    ):
        return ["C_back + C_front != 2 x stage-2 unit value"]
    return []


def _f(x: float) -> float:
    return round(float(x), ROUND)


def _q_r(cells: np.ndarray, n_cells: int) -> dict[str, float | None]:
    """層の q・r (``un.q_and_r`` に (t, f, n) を渡す)。q = 0 なら r = None."""
    t = int((cells == 1).sum())
    f = int((cells == -1).sum())
    q, r = un.q_and_r(np.array([[t, f, n_cells]]))
    return {"q": _f(q), "r": None if r is None else _f(r)}


def model_summary(s: Stratified, halves: np.ndarray, level: float) -> dict[str, Any]:
    u = s.u_p
    return {
        "P_rand": _f(u.mean()),
        "P_rand_interval": [
            _f(st.lower_bound(u, -1.0, 1.0, level)),
            _f(st.upper_bound(u, -1.0, 1.0, level)),
        ],
        "C_back": _f(s.c_back.mean()),
        "C_front": _f(s.c_front.mean()),
        "P_rand_by_encoding": {
            enc: _f(((s.cell[:, 0, ei] - s.cell[:, 1, ei]) / 2.0).mean())
            for ei, enc in enumerate(obat.ENCODINGS)
        },
        "P_rand_halves": [_f(u[halves == h].mean()) for h in (0, 1)],
        "q_r": {
            st_name: _q_r(s.cell[:, si, :], s.cell[:, si, :].size)
            for si, st_name in enumerate(STRATA)
        },
        "six_classes": s.counts,
        "n_units": int(u.size),
    }


def pair_rows(
    u_by_model: Mapping[str, np.ndarray], level: float
) -> list[dict[str, Any]]:
    names = list(u_by_model)
    rows = []
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            d = u_by_model[names[a]] - u_by_model[names[b]]
            rows.append(
                {
                    "pair": [names[a], names[b]],
                    "estimate": _f(d.mean()),
                    "lower_bound_a_minus_b": _f(st.lower_bound(d, -2.0, 2.0, level)),
                    "lower_bound_b_minus_a": _f(st.lower_bound(-d, -2.0, 2.0, level)),
                    # 同等の判定は丸めない値で検定する (Codex r1 MEDIUM-1)
                    "within_delta_P": bool(
                        st.rejects_lower(d, -DELTA_P, -2.0, level)
                        and st.rejects_lower(-d, -DELTA_P, -2.0, level)
                    ),
                }
            )
    return rows


def decide(stops: Mapping[str, Sequence[str]], width: float | None) -> dict[str, Any]:
    """rules.md §5 の判定の順."""
    if stops.get(S_STOP_INPUT):
        return {"status": S_STOP_INPUT, "reasons": list(stops[S_STOP_INPUT])}
    if stops.get(S_STOP_STRATUM):
        return {"status": S_STOP_STRATUM, "reasons": list(stops[S_STOP_STRATUM])}
    if width is None or not math.isfinite(width):
        return {"status": S_STOP_NAN, "reasons": ["W or an estimate is not finite"]}
    if width > DELTA_P:
        return {"status": S_PROCEED, "reasons": [f"W > {DELTA_P}"]}
    return {"status": S_CLOSE, "reasons": [f"W <= {DELTA_P}"]}


def width_of(estimates: Sequence[float]) -> float | None:
    """W = max − min。点推定のどれかが有限でなければ None (Codex r1 HIGH-3: max・min は NaN を拾わない)."""
    if not estimates or not all(math.isfinite(x) for x in estimates):
        return None
    w = max(estimates) - min(estimates)
    return w if math.isfinite(w) else None


def analyse(
    choices_by_model: Mapping[str, Mapping[tuple[Any, ...], str | None]],
    prompt_sha_by_model: Mapping[str, Mapping[tuple[Any, ...], str]],
    rs: Sequence[int],
    input_stops: Sequence[str] = (),
) -> dict[str, Any]:
    """入力の照合の後の全体。STOP のときは値を出さない (判定と理由だけ)."""
    stops: dict[str, list[str]] = {S_STOP_INPUT: list(input_stops), S_STOP_STRATUM: []}
    if input_stops:
        return {"verdict": decide(stops, None)}
    us = units(rs)
    stops[S_STOP_STRATUM] += check_strata(us)
    for m in choices_by_model:
        stops[S_STOP_STRATUM] += [
            f"{m}: {v}" for v in check_prompts(prompt_sha_by_model[m], us)
        ]
    strat: dict[str, Stratified] = {}
    if not stops[S_STOP_STRATUM]:
        for m, ch in choices_by_model.items():
            try:
                strat[m] = stratify(ch, us)
            except un.MissingCellError as exc:
                stops[S_STOP_INPUT].append(f"{m}: missing cell {exc}")
                continue
            stops[S_STOP_STRATUM] += [
                f"{m}: {v}" for v in identity_violations(strat[m], ch, rs)
            ]
    if stops[S_STOP_INPUT] or stops[S_STOP_STRATUM]:
        return {"verdict": decide(stops, None)}
    width = width_of([float(s.u_p.mean()) for s in strat.values()])
    verdict = decide(stops, width)
    if width is None:  # 区間・出力の辞書を作る前に止める (Codex r1 HIGH-3)
        return {"verdict": verdict}
    n_models = len(strat)
    if n_models < 2:  # noqa: PLR2004
        return {"verdict": {"status": S_STOP_INPUT, "reasons": ["fewer than 2 models"]}}
    level_model = ALPHA / (2 * n_models)  # 6 モデルなら 0.05 / 12
    level_pair = ALPHA / (n_models * (n_models - 1))  # 6 モデルなら 0.05 / 30
    halves = st.half_labels(st.SPECS[BATTERY], rs)
    models = {m: model_summary(s, halves, level_model) for m, s in strat.items()}
    pairs = pair_rows({m: s.u_p for m, s in strat.items()}, level_pair)
    equivalent = all(p["within_delta_P"] for p in pairs)
    out: dict[str, Any] = {
        "verdict": verdict,
        "W": _f(width),
        "delta_P": DELTA_P,
        "levels": {
            "model_two_sided_per_side": level_model,
            "pair_one_sided": level_pair,
        },
        "models": models,
        "pairs": pairs,
        "all_pairs_within_delta_P": equivalent,
        "limits": list(LIMITS),
    }
    if verdict["status"] == S_CLOSE:
        out["conclusion"] = STOP_SENTENCE
        out["conclusion_notes"] = list(CLOSE_NOTES)
    return out


# ------------------------------------------------------------------ 入力 (rules.md §1)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def input_violations(stage2: Path) -> list[str]:
    out = []
    for rel, want in INPUT_SHA256.items():
        p = stage2 / rel
        try:
            got = sha256_file(p)
        except OSError as exc:
            out.append(f"{rel}: unreadable ({type(exc).__name__})")
            continue
        if got != want:
            out.append(f"{rel}: sha256 differs")
    return out


def verdict_violations(stage2: Path) -> list[str]:
    """verdict.json から読むのは O_time の report_set・excluded・r_list だけ (得点は読まない)."""
    obj = json.loads((stage2 / "main" / "verdict.json").read_text(encoding="utf-8"))
    o = obj["batteries"][BATTERY]
    out = []
    if list(o.get("report_set", [])) != list(MODELS) or o.get("excluded"):
        out.append("verdict.json report_set differs from rules.md §2")
    if o.get("r_list") != [R0, R0 + R_COUNT]:
        out.append("verdict.json r_list differs from rules.md §2")
    return out


def records_rel(model: str) -> str:
    return f"main/{BATTERY}/{rd.model_dirname(model)}/attempt-1/records.jsonl"


def read_o_time(
    stage2: Path, reference: Mapping[str, Any], gate: sc.GateRead
) -> tuple[dict[str, rd.SegmentRead], list[str], dict[str, Any]]:
    """段 2 の ``rd.read_run`` の照合を写し、記録本体は O_time の 6 segment だけを開く (Codex r1 HIGH-1).

    segments.json の全体の順・各 segment の状態・digest・呼び出し数・plan digest はメタデータで照合する。
    """
    root = stage2 / rd.STAGE_MAIN
    table_bytes = (root / "segments.json").read_bytes()
    table = json.loads(table_bytes.decode("utf-8"))
    r_by = gate.r_go
    models_by = {b: gate.entrants[b] for b in gate.r_go}
    order = rd.expected_order(rd.STAGE_MAIN, rd.MODELS, r_by, models_by)
    names = [rd.seg_name(*x) for x in order]
    viol: list[str] = []
    if not isinstance(table, dict) or table.get("run_stage") != rd.STAGE_MAIN:
        return {}, ["segments.json run_stage differs"], {}
    if table.get("expected_ollama_version") != reference.get("ollama_version"):
        viol.append("segments.json expected_ollama_version differs from models.json")
    entries = table.get("segments")
    if (
        table.get("order") != names
        or not isinstance(entries, dict)
        or set(entries) != set(names)
    ):
        return {}, [*viol, "segments.json order / segments differ from the plan"], {}
    digests = []
    segs: dict[str, rd.SegmentRead] = {}
    for (s, b, m), name in zip(order, names, strict=True):
        calls = rd.expected_calls(s, b, r_by.get(b))
        dig = rd.segment_digest(s, b, m, calls)
        digests.append((name, dig))
        entry = entries[name]
        if not isinstance(entry, dict) or entry.get("status") != rd.S_COMPLETED:
            viol.append(f"{name}: not completed")
            continue
        if entry.get("segment_digest") != dig or entry.get("n_calls") != len(calls):
            viol.append(f"{name}: segment digest differs from the frozen schedule")
            continue
        if b != BATTERY:
            continue  # 記録本体は開かない
        sr = rd.SegmentRead(s, b, m, rd.R_OK, driver_status=entry["status"])
        segs[m] = sr
        viol += rd._read_completed(  # noqa: SLF001
            root, sr, entry, calls, dig, reference, rd.STAGE_MAIN
        )
        if sr.records_sha256 != INPUT_SHA256[records_rel(m)] or sr.adopted_attempt != 1:
            viol.append(f"{name}: adopted records differ from rules.md §1")
    if table.get("plan_digest") != rd.plan_digest(digests):
        viol.append("segments.json plan_digest differs from the frozen schedule")
    inputs = {
        "segments_json_sha256": hashlib.sha256(table_bytes).hexdigest(),
        "segments": {
            m: {"records_sha256": sr.records_sha256, "meta_sha256": sr.meta_sha256}
            for m, sr in segs.items()
        },
    }
    return segs, sorted(set(viol)), inputs


def load(
    stage2: Path,
) -> tuple[dict[str, Any], dict[str, Any], list[str], dict[str, Any]]:
    """O_time の 6 モデルの choices と prompt sha を読む."""
    stops = input_violations(stage2)
    if stops:
        return {}, {}, stops, {}
    stops += verdict_violations(stage2)
    reference, ref_sha = rd.load_reference(stage2 / "models.json")
    gate = sc.read_gate(
        json.loads((stage2 / "pilot" / "gate.json").read_text(encoding="utf-8")),
        ref_sha,
    )
    if gate.r_go.get(BATTERY) != R_COUNT or tuple(gate.entrants[BATTERY]) != MODELS:
        stops.append("gate.json R / entrants differ from rules.md §2")
    segs, viol, inputs = read_o_time(stage2, reference, gate)
    stops += [f"read: {v}" for v in viol]
    choices: dict[str, Any] = {}
    prompts: dict[str, Any] = {}
    for m in MODELS:
        sr = segs.get(m)
        if sr is None or sr.status != rd.R_OK:
            stops.append(f"{m}: O_time segment is not ok")
            continue
        choices[m] = rd.unit_choices(BATTERY, sr.rows)
        prompts[m] = {row.key: row.prompt_sha256 for row in sr.rows}
    return choices, prompts, stops, inputs


# ------------------------------------------------- 凍結 commit との結び付き (Codex r1 HIGH-2)

# 公式の実行で HEAD と一致していなければならない path (規則・この script・import する module・test)
FROZEN_PATHS: Final[tuple[str, ...]] = (
    "experiments/20261130-benchmark-stage3-reanalysis/rules.md",
    "experiments/20261130-benchmark-stage3-reanalysis/run.sh",
    "scripts/benchmark_stage3_reanalysis.py",
    "scripts/benchmark_stage3_order.py",
    "scripts/benchmark_stage2_records.py",
    "scripts/benchmark_stage2_scorer.py",
    "scripts/benchmark_stage2_stats.py",
    "scripts/benchmark_stage2_units.py",
    "scripts/o_time_probe_battery.py",
    "scripts/o_time_probe_fixtures.py",
    "scripts/o_time_probe_scorer.py",
    "tests/test_benchmark_stage3_reanalysis",
    "uv.lock",
)


def git_state(
    repo: Path = _REPO_ROOT, paths: Sequence[str] = FROZEN_PATHS
) -> tuple[dict[str, str], list[str]]:
    """({path: HEAD の git object id}, HEAD と違う / 未追跡の path)。git が使えなければ ({}, [理由]).

    object id は中身で決まるので、結果の commit・squash merge の後も凍結 commit と同じ値になる。
    """

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args],  # noqa: S607
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    try:
        ids = {path: git("rev-parse", f"HEAD:{path}").strip() for path in paths}
        dirty = git(
            "status", "--porcelain", "--untracked-files=all", "--", *paths
        ).splitlines()
    except (OSError, subprocess.CalledProcessError):
        return {}, ["git is not available or a frozen path is not committed"]
    return ids, dirty


def module_violations(repo: Path = _REPO_ROOT) -> tuple[dict[str, str], list[str]]:
    """読み込んだ ``scripts.*`` の全 module の実ファイルが HEAD と同じか (import の先の先まで。code-reviewer MEDIUM-2).

    ``git status`` は skip-worktree・assume-unchanged の印のあるファイルの変更を見せないので、
    実ファイルの ``git hash-object`` と ``HEAD:<path>`` を直接比べ、``git ls-files -v`` の印も検査する。
    """

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args],  # noqa: S607
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    files = sorted(
        {
            Path(str(mod.__file__)).resolve().relative_to(repo).as_posix()
            for name, mod in list(sys.modules.items())
            if (name == "scripts" or name.startswith("scripts."))
            and getattr(mod, "__file__", None)
        }
        | set(FROZEN_PATHS)
    )
    out: list[str] = []
    ids: dict[str, str] = {}
    try:
        for f in files:
            if (repo / f).is_dir():
                continue
            head = git("rev-parse", f"HEAD:{f}").strip()
            work = git("hash-object", "--", f).strip()
            ids[f] = head
            if head != work:
                out.append(f"{f}: differs from HEAD")
        for line in git("ls-files", "-v", "--", *files).splitlines():
            flag = line[:1]
            if flag == "S" or flag.islower():
                out.append(f"{line[2:]}: skip-worktree / assume-unchanged")
    except (OSError, subprocess.CalledProcessError, ValueError):
        return ids, ["git is not available or a module is not committed"]
    return ids, out


def compute(
    stage2: Path = STAGE2_RESULTS, rules: Path = RULES, *, repo: Path = _REPO_ROOT
) -> dict[str, Any]:
    if sha256_file(rules) != RULES_SHA256:
        msg = "rules.md sha256 differs from RULES_SHA256 (rules.md を凍結し直してから実行する)"
        raise RuntimeError(msg)
    ids, dirty = git_state(repo)
    if not ids or dirty:
        msg = f"frozen paths differ from HEAD (commit してから実行する): {dirty}"
        raise RuntimeError(msg)
    mod_ids, mod_bad = module_violations(repo)
    if mod_bad:
        msg = f"imported modules differ from HEAD: {mod_bad}"
        raise RuntimeError(msg)
    choices, prompts, stops, run_inputs = load(stage2)
    body = analyse(choices, prompts, r_list(), stops)
    body["schema"] = SCHEMA
    body["inputs"] = {
        "frozen_git_objects": ids,
        "module_git_objects": mod_ids,
        "rules_md_sha256": RULES_SHA256,
        "script_sha256": sha256_file(Path(__file__)),
        "stage2_sha256": dict(INPUT_SHA256),
        "read_inputs": run_inputs,
        "r_range": [R0, R0 + R_COUNT],
        "models": list(MODELS),
    }
    return body


def dumps(obj: object) -> str:
    text = json.dumps(
        sc._jsonable(obj),  # noqa: SLF001
        ensure_ascii=False,
        indent=1,
        sort_keys=True,
    )
    return text + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    body = compute()
    with args.out.open("xb") as fh:  # 排他的作成 (既存の結果を上書きしない)
        fh.write(dumps(body).encode("utf-8"))
    status = body["verdict"]["status"]
    print(f"stage 3-1 verdict: {status}")  # noqa: T201
    # 0 = PROCEED / CLOSE、3 = STOP (例外の 1 と区別する)
    return 0 if status in (S_PROCEED, S_CLOSE) else EXIT_STOP


if __name__ == "__main__":
    raise SystemExit(main())
