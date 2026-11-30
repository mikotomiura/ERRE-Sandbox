"""判別性 gate 段 3-2 — 記録の独立な読み手 (decisions DD-4).

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md`` (第 1 段 PILOT-FROZEN) の §A.1・§D・§F-1・2・§G.2-1・2。

* plan・driver を import しない (AST の test で固定)。期待する呼び出しは凍結の関数から列挙する:
  8 セル単位 = 段 3-0 の ``s3o.unit_cells``・``s3o.render_messages`` と凍結の ``obat.sample_seed`` (``fam{族}``)、
  M0 = 凍結の ``opg.expected``。区切りの digest も独立に再計算し、状態表・meta の値 (plan が作ったもの) と照合する。
* 読むのは ``segments.json`` が ``completed`` と確定した区切りの ``adopted_attempt`` (= 1 だけ。2 は違反、§F-2) の
  ``records.jsonl``・``meta.json``・``attempts.jsonl``。bytes の sha を状態表と照合する。
* 生の応答は凍結の ``osc.parse_choice`` で読む。
* 再送の記述 (§A.1・§D): セルごとの ``n_sends`` を ``attempts.jsonl`` (送信ごとの結果) と照合し、再送したセルを列挙する。
* 分類 (段 2 と同じ語)
  - **STOP (records)** (``violations``): 状態表・meta・schema・重複・範囲外・順・seed・prompt・digest・送信の記録の違反。
  - **not_computed**: 区切りが completed でない (通信の欠測・時間切れ・未着手)。
  - **invalid_meta**: driver が区切りの開始時に digest・template の違いを見た (そのモデルを INVALID)。
  - **invalid_version**: Ollama の版の違い (run の全モデルを INVALID)。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Final

from scripts import benchmark_stage2_records as rd
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_stats as stats
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_pilot_gate as opg
from scripts import o_time_probe_scorer as osc

if TYPE_CHECKING:
    import pathlib
    from collections.abc import Mapping, Sequence

BATTERY: Final[str] = "O_time"
MODELS: Final[tuple[str, ...]] = rd.MODELS  # §A.1 の表の順
STAGE_PILOT: Final[str] = "pilot"
STAGE_MAIN: Final[str] = "main"
P_ALIGNED: Final[str] = s3o.ALIGNED
P_ANTI: Final[str] = s3o.ANTI
P_M0: Final[str] = rd.P_M0
ORDER_PURPOSES: Final[tuple[str, ...]] = (P_ALIGNED, P_ANTI)
ADOPTED_ATTEMPT: Final[int] = 1  # モデル単位の再実行をしない (§F-2)
MAX_SENDS: Final[int] = rd.MAX_SENDS  # 初回 + 再送 3 回 (§H)

R_OK: Final[str] = rd.R_OK
R_NOT_COMPUTED: Final[str] = rd.R_NOT_COMPUTED
R_INVALID_META: Final[str] = rd.R_INVALID_META
R_INVALID_VERSION: Final[str] = rd.R_INVALID_VERSION

# 記録の key = (purpose, arm, encoding, replicate, probe_id, k) (並びを purpose に持つ、DD-2)
FullKey = tuple[str, str, str, int, str, int]


# ------------------------------------------------------------ 期待する呼び出し (plan に頼らない列挙)


def _units(rs: Sequence[int]) -> list[obat.Unit]:
    """単位の順 = r が外側、族、部屋 (§H)."""
    return [
        obat.Unit(fi, i, r)
        for r in rs
        for fi in range(len(obat.FAMILIES))
        for i in range(obat.N_ROOMS)
    ]


def _order_expected(rs: Sequence[int]) -> list[rd.Expected]:
    out = []
    for u in _units(rs):
        seed = obat.sample_seed(f"fam{u.family}", u.replicate, u.room, 0)
        pid = osc.probe_id(u.room)
        for cell in s3o.unit_cells(u):
            sha = osc.messages_sha256(
                s3o.render_messages(cell.arm, cell.enc, u, cell.order)
            )
            out.append(
                rd.Expected(
                    (cell.arm, cell.enc, u.replicate, pid, 0),
                    cell.order,
                    seed,
                    sha,
                    osc.parse_choice,
                )
            )
    return out


def _m0_expected(rs: Sequence[int]) -> list[rd.Expected]:
    m0_of = {lever: m for m, lever in opg.M0_ARMS.items()}
    out = []
    for u in _units(rs):
        pid = osc.probe_id(u.room)
        for lever, enc in obat.unit_calls(u):
            arm = m0_of[lever]
            seed, sha = opg.expected(arm, enc, u.replicate, pid, 0)
            out.append(
                rd.Expected(
                    (arm, enc, u.replicate, pid, 0), P_M0, seed, sha, osc.parse_choice
                )
            )
    return out


def pilot_r() -> range:
    return range(stats.PILOT_R0, stats.PILOT_R0 + stats.R_PILOT)


def m0_r() -> range:
    return range(stats.PILOT_R0, stats.PILOT_R0 + stats.M0_R)


def main_r(r_main: int) -> range:
    return range(stats.MAIN_R0, stats.MAIN_R0 + r_main)


@lru_cache(maxsize=8)
def expected_calls(stage: str, r_main: int | None = None) -> tuple[rd.Expected, ...]:
    """stage の 1 モデルの期待する呼び出し (順どおり)。pilot = 8 セル単位 → M0、main = 8 セル単位."""
    if stage == STAGE_PILOT:
        return tuple(_order_expected(pilot_r()) + _m0_expected(m0_r()))
    if stage == STAGE_MAIN:
        if r_main is None or r_main <= 0:
            msg = "main needs a positive R"
            raise ValueError(msg)
        return tuple(_order_expected(main_r(r_main)))
    msg = f"unknown stage {stage!r}"
    raise ValueError(msg)


def full_key(e: rd.Expected) -> FullKey:
    arm, enc, r, pid, k = e.key
    assert enc is not None
    return (e.purpose, arm, enc, r, pid, k)


def expected_order(stage: str, entrants: Sequence[str] | None = None) -> list[str]:
    """区切りの名の順 (§H: モデルは §A.1 の表の順。本走は入場モデルだけ)."""
    models = MODELS if entrants is None else [m for m in MODELS if m in entrants]
    return [rd.seg_name(stage, BATTERY, m) for m in models]


# ------------------------------------------------------------ 読み


@dataclass(frozen=True)
class Row:
    key: FullKey  # (purpose, arm, enc, r, probe_id, k)
    raw: str
    parsed: str | None
    call_index: int
    seed: int
    n_sends: int

    @property
    def purpose(self) -> str:
        return self.key[0]


@dataclass
class SegmentRead:
    stage: str
    model: str
    status: str
    reason: str | None = None
    driver_status: str | None = None
    rows: list[Row] = field(default_factory=list)
    meta: dict[str, Any] | None = None
    records_sha256: str | None = None
    meta_sha256: str | None = None
    attempts_sha256: str | None = None
    resent: list[dict[str, Any]] = field(default_factory=list)
    # 途中で終わった区切りの送信の記録 (記述だけ。採点に使わない、Codex r1 MEDIUM-7)
    partial_sends: dict[str, Any] | None = None

    @property
    def name(self) -> str:
        return rd.seg_name(self.stage, BATTERY, self.model)


@dataclass
class RunRead:
    stage: str
    segments: dict[str, SegmentRead]
    violations: list[str]
    inputs: dict[str, Any]

    @property
    def stop(self) -> bool:
        return bool(self.violations)

    def by_model(self) -> dict[str, SegmentRead]:
        return {sr.model: sr for sr in self.segments.values()}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_int(x: object) -> bool:
    return type(x) is int


def row_schema(obj: object) -> str | None:
    """1 行の欄と型 (段 2 の driver の記録の形)."""
    if not isinstance(obj, dict) or set(obj) != rd.ROW_KEYS:
        return "row keys differ"
    for f in ("attempt", "call_index", "replicate", "k", "seed", "n_sends"):
        if not _is_int(obj[f]):
            return f"{f} is not int"
    for f in (
        "stage",
        "battery",
        "model",
        "purpose",
        "arm",
        "encoding",
        "probe_id",
        "prompt_sha256",
        "raw",
        "response_model",
    ):
        if type(obj[f]) is not str:
            return f"{f} is not str"
    if obj["done_reason"] is not None and type(obj["done_reason"]) is not str:
        return "done_reason is not str or null"
    for f in ("prompt_eval_count", "eval_count"):
        if obj[f] is not None and not _is_int(obj[f]):
            return f"{f} is not int or null"
    return None


def _jsonl(data: bytes) -> list[Any] | None:
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return None
    lines = text.split("\n")  # LF だけで割る (U+2028 は escape 済み)
    if lines[-1] != "":
        return None
    try:
        return [json.loads(line) for line in lines[:-1]]
    except ValueError:
        return None


def sends_problems(
    name: str, rows: Sequence[Mapping[str, Any]], attempts: Sequence[Any]
) -> list[str]:
    """attempts.jsonl (送信ごと) が各呼び出しの n_sends と一致する: send 0..n−1、最後だけ ok、前は transport_failure."""
    out = []
    by_call: dict[int, list[Mapping[str, Any]]] = {}
    for a in attempts:
        if (
            not isinstance(a, dict)
            or not _is_int(a.get("call_index"))
            or not _is_int(a.get("send"))
            or a.get("outcome") not in ("ok", "transport_failure")
        ):
            out.append(f"{name}: attempts.jsonl has a malformed line")
            continue
        by_call.setdefault(a["call_index"], []).append(a)
    if set(by_call) != {r["call_index"] for r in rows}:
        out.append(f"{name}: attempts.jsonl calls differ from the records")
    for r in rows:
        sends = by_call.get(r["call_index"], [])
        n = r["n_sends"]
        if [a["send"] for a in sends] != list(range(n)):
            out.append(f"{name}: call {r['call_index']}: sends differ from n_sends")
            continue
        outcomes = [a["outcome"] for a in sends]
        if outcomes != ["transport_failure"] * (n - 1) + ["ok"]:
            out.append(f"{name}: call {r['call_index']}: send outcomes differ")
    return out


def partial_sends(adir: pathlib.Path) -> dict[str, Any] | None:
    """completed でない区切りの attempts.jsonl の要約 (送信数・失敗数・再送した呼び出し)。無ければ None."""
    try:
        attempts = _jsonl((adir / "attempts.jsonl").read_bytes())
    except OSError:
        return None
    if attempts is None:
        return {"malformed": True}
    try:
        partial = _jsonl((adir / "records.partial.jsonl").read_bytes()) or []
    except OSError:
        partial = []
    recorded = {
        r["call_index"]
        for r in partial
        if isinstance(r, dict) and _is_int(r.get("call_index"))
    }
    by_call: dict[int, int] = {}
    fails = 0
    ok_not_adopted = 0
    for a in attempts:
        if isinstance(a, dict) and _is_int(a.get("call_index")):
            by_call[a["call_index"]] = by_call.get(a["call_index"], 0) + 1
            fails += a.get("outcome") == "transport_failure"
            # 期限を越えて返った応答 (Codex r1 HIGH-1 で採用しなかったもの、CR-11)
            ok_not_adopted += (
                a.get("outcome") == "ok" and a["call_index"] not in recorded
            )
    return {
        "n_sends": len(attempts),
        "n_transport_failures": fails,
        "n_ok_not_adopted": ok_not_adopted,
        "resent_calls": sorted(i for i, n in by_call.items() if n > 1),
    }


def _read_completed(
    root: pathlib.Path,
    sr: SegmentRead,
    entry: Mapping[str, Any],
    calls: Sequence[rd.Expected],
    seg_digest: str,
    reference: Mapping[str, Any],
) -> list[str]:
    """completed の区切りを読み、STOP (records) の違反を返す."""
    name = sr.name
    attempt = entry.get("adopted_attempt")
    if not _is_int(attempt) or attempt != ADOPTED_ATTEMPT:
        return [f"{name}: adopted_attempt is not 1 (no model-level re-run, §F-2)"]
    if entry.get("attempts_run") != ADOPTED_ATTEMPT:
        return [f"{name}: attempts_run is not 1"]
    adir = root / BATTERY / rd.model_dirname(sr.model) / f"attempt-{attempt}"
    try:
        rec_bytes = (adir / "records.jsonl").read_bytes()
        meta_bytes = (adir / "meta.json").read_bytes()
        att_bytes = (adir / "attempts.jsonl").read_bytes()
    except OSError as exc:
        return [f"{name}: cannot read adopted attempt ({type(exc).__name__})"]
    out = []
    if _sha(rec_bytes) != entry.get("records_sha256"):
        out.append(f"{name}: records sha differs from segments.json")
    if _sha(meta_bytes) != entry.get("meta_sha256"):
        out.append(f"{name}: meta sha differs from segments.json")
    try:
        meta = json.loads(meta_bytes.decode("utf-8"))
    except ValueError:
        return [*out, f"{name}: meta is not JSON"]
    out += [
        f"{name}: {v}"
        for v in rd.meta_violations(
            meta,
            sr.stage,
            BATTERY,
            sr.model,
            attempt,
            len(calls),
            seg_digest,
            reference,
        )
    ]
    objs = _jsonl(rec_bytes)
    if objs is None:
        return [*out, f"{name}: records are not ASCII JSON lines ending with LF"]
    attempts = _jsonl(att_bytes)
    if attempts is None:
        return [*out, f"{name}: attempts.jsonl is not ASCII JSON lines ending with LF"]
    by_key = {full_key(e): e for e in calls}
    order = {full_key(e): i for i, e in enumerate(calls)}
    seen: set[FullKey] = set()
    ranks: list[int] = []
    rows: list[Row] = []
    good: list[Mapping[str, Any]] = []
    for i, obj in enumerate(objs):
        bad = row_schema(obj)
        if bad:
            out.append(f"{name}: line {i}: {bad}")
            continue
        key: FullKey = (
            obj["purpose"],
            obj["arm"],
            obj["encoding"],
            obj["replicate"],
            obj["probe_id"],
            obj["k"],
        )
        ident = {
            "stage": sr.stage,
            "battery": BATTERY,
            "model": sr.model,
            "attempt": attempt,
            "call_index": i,
            "response_model": sr.model,
        }
        if any(obj[k] != v for k, v in ident.items()):
            out.append(
                f"{name}: line {i}: stage/battery/model/attempt/call_index/response_model differ"
            )
        if key in seen:
            out.append(f"{name}: duplicate key {key}")
            continue
        seen.add(key)
        exp = by_key.get(key)
        if exp is None:
            out.append(f"{name}: key outside the registered grid {key}")
            continue
        ranks.append(order[key])
        if obj["seed"] != exp.seed:
            out.append(f"{name}: {key}: seed differs from the registered schedule")
        if obj["prompt_sha256"] != exp.prompt_sha256:
            out.append(f"{name}: {key}: prompt differs from the registered renderer")
        if not 1 <= obj["n_sends"] <= MAX_SENDS:
            out.append(f"{name}: {key}: n_sends out of range")
        good.append(obj)
        rows.append(
            Row(
                key,
                obj["raw"],
                osc.parse_choice(obj["raw"]),
                i,
                obj["seed"],
                obj["n_sends"],
            )
        )
    if ranks != sorted(ranks):
        out.append(f"{name}: call order differs from the registered order")
    if len(seen) != len(calls):
        out.append(
            f"{name}: {len(calls) - len(seen)} rows missing in a completed segment"
        )
    out += sends_problems(name, good, attempts)
    if out:
        return out
    sr.rows = rows
    sr.meta = meta
    sr.records_sha256 = _sha(rec_bytes)
    sr.meta_sha256 = _sha(meta_bytes)
    sr.attempts_sha256 = _sha(att_bytes)
    sr.resent = [
        {
            "call_index": r.call_index,
            "purpose": r.key[0],
            "arm": r.key[1],
            "encoding": r.key[2],
            "replicate": r.key[3],
            "probe_id": r.key[4],
            "n_sends": r.n_sends,
        }
        for r in rows
        if r.n_sends > 1
    ]
    return []


def read_run(
    run_dir: pathlib.Path,
    stage: str,
    reference: Mapping[str, Any],
    *,
    r_main: int | None = None,
    entrants: Sequence[str] | None = None,
) -> RunRead:
    """``<run>/<stage>`` を読む。STOP (records) の違反は ``violations`` に (例外にしない)."""
    root = run_dir / stage
    inputs: dict[str, Any] = {}
    try:
        table_bytes = (root / "segments.json").read_bytes()
        table = json.loads(table_bytes.decode("utf-8"))
    except (OSError, ValueError) as exc:
        return RunRead(
            stage, {}, [f"segments.json unreadable ({type(exc).__name__})"], inputs
        )
    inputs["segments_json_sha256"] = _sha(table_bytes)
    names = expected_order(stage, entrants)
    violations: list[str] = []
    if not isinstance(table, dict) or table.get("run_stage") != stage:
        return RunRead(stage, {}, ["segments.json run_stage differs"], inputs)
    if table.get("expected_ollama_version") != reference.get("ollama_version"):
        violations.append(
            "segments.json expected_ollama_version differs from models.json"
        )
    if table.get("order") != names:
        return RunRead(
            stage, {}, [*violations, "segments.json order differs from §H"], inputs
        )
    entries = table.get("segments")
    if not isinstance(entries, dict) or set(entries) != set(names):
        return RunRead(
            stage, {}, [*violations, "segments.json segments differ from §H"], inputs
        )
    calls = expected_calls(stage, r_main)
    digests = []
    segs: dict[str, SegmentRead] = {}
    models = [n.rsplit("/", 1)[1] for n in names]
    for m, name in zip(models, names, strict=True):
        dig = rd.segment_digest(stage, BATTERY, m, calls)
        digests.append((name, dig))
        entry = entries[name]
        sr = SegmentRead(stage, m, R_NOT_COMPUTED)
        segs[name] = sr
        if not isinstance(entry, dict) or entry.get("status") not in rd.DRIVER_STATUSES:
            violations.append(f"{name}: unknown status")
            continue
        sr.driver_status = entry["status"]
        sr.reason = entry.get("reason")
        mdir = root / BATTERY / rd.model_dirname(m)
        if mdir.exists() and sorted(x.name for x in mdir.iterdir()) not in (
            [],
            [f"attempt-{ADOPTED_ATTEMPT}"],
        ):
            violations.append(
                f"{name}: attempt dirs other than attempt-1 (no re-run, §F-2)"
            )
            continue
        if entry.get("segment_digest") != dig or entry.get("n_calls") != len(calls):
            violations.append(
                f"{name}: segment digest differs from the registered schedule"
            )
            continue
        if entry["status"] != rd.S_COMPLETED:
            if entry.get("adopted_attempt") is not None:
                violations.append(f"{name}: adopted_attempt on a non-completed segment")
            # 状態別 (CR-5): 未着手は 0、走り始めた区切りは 1 (再実行しない、§F-2)。
            # 版の違いは run の開始時 (0) と途中で見たとき (finish が全区切りを書き換える、0 か 1) がある
            want_run = {
                rd.S_NOT_STARTED: (0,),
                rd.S_INVALID_VERSION: (0, 1),
            }.get(entry["status"], (1,))
            if entry.get("attempts_run") not in want_run:
                violations.append(
                    f"{name}: attempts_run is not {want_run} for {entry['status']}"
                )
            sr.status = {
                rd.S_INVALID_META: R_INVALID_META,
                rd.S_INVALID_VERSION: R_INVALID_VERSION,
            }.get(entry["status"], R_NOT_COMPUTED)
            sr.partial_sends = partial_sends(mdir / f"attempt-{ADOPTED_ATTEMPT}")
            continue
        sr.status = R_OK
        violations += _read_completed(root, sr, entry, calls, dig, reference)
    if table.get("plan_digest") != rd.plan_digest(digests):
        violations.append(
            "segments.json plan_digest differs from the registered schedule"
        )
    statuses = {sr.status for sr in segs.values()}
    if R_INVALID_VERSION in statuses and statuses != {R_INVALID_VERSION}:
        violations.append("invalid_version on some segments only (§A.1: the whole run)")
    inputs["segments"] = {
        n: {
            "records_sha256": sr.records_sha256,
            "meta_sha256": sr.meta_sha256,
            "attempts_sha256": sr.attempts_sha256,
        }
        for n, sr in segs.items()
        if sr.status == R_OK
    }
    return RunRead(stage, segs, sorted(set(violations)), inputs)


def resend_summary(run: RunRead) -> dict[str, Any]:
    """再送の記述 (§A.1・§D): モデルごとの再送したセルの数と一覧・送信の総数."""
    out: dict[str, Any] = {}
    for sr in run.segments.values():
        if sr.status != R_OK:
            out[sr.model] = {
                "status": sr.status,
                "reason": sr.reason,
                "partial_sends": sr.partial_sends,
            }
            continue
        out[sr.model] = {
            "status": sr.status,
            "n_calls": len(sr.rows),
            "cost_8b_s": str(sum(r.n_sends for r in sr.rows) * stats.SEC_PER_CALL),
            "n_sends": sum(r.n_sends for r in sr.rows),
            "n_resent_cells": len(sr.resent),
            "resent": list(sr.resent),
        }
    return out


def load_reference(path: pathlib.Path) -> tuple[dict[str, Any], str]:
    data = path.read_bytes()
    return json.loads(data.decode("utf-8")), _sha(data)
