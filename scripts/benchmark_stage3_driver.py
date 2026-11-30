"""判別性 gate 段 3-2 — driver (段 2 の certified な実行器を import し、``Runner.run()`` だけを上書きする).

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md`` (第 1 段 PILOT-FROZEN) の §A.1・§F-2・§H・§J。
設計 = ``.steering/20261130-benchmark-stage3-driver/design-final.md`` (案 2)・decisions DD-1・DD-6。

* 送信前の body の照合・初回 + 3 回の同じ body の再送・公開・meta (版・digest・template) の照合・記録の形は
  段 2 の ``benchmark_stage2_driver`` そのもの (段 2 の証明書が担う)。
* 段 3-2 で違う規則は 1 つ: **モデル単位の再実行をしない** (§F-2・§H)。段 2 の ``Runner.run()`` は通信の欠測の
  区切りを最後に 1 回まるごと再実行する (attempt-2 = 全記録の置き換え) ので、``Stage3Runner.run()`` で上書きし、
  attempt 1 だけを回す。解けない区切りは ``not_computed_transport`` のまま (成功したセルを置き換えない)。
* 期限 (§H): pilot 6 時間・本走 36 時間。走り終えていないモデルは ``not_computed_timeout``。
* 送信の前に ``benchmark_stage3_plan.preflight`` (違反があれば chat を 1 件も送らず exit 2)。
* ``--meta-only`` (DD-6): chat を送らず、6 モデルの版・digest・template を読み、段 2 の ``models.json`` と照合して報告する
  (§A.1「違えば pilot の前に user 裁定」の材料)。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import pathlib
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, TextIO

import httpx
from scripts import benchmark_stage2_driver as sd
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_plan as p3
from scripts import benchmark_stage3_stats as stats

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

_REPO_ROOT: Final[pathlib.Path] = pathlib.Path(__file__).resolve().parent.parent
EXP: Final[pathlib.Path] = _REPO_ROOT / "experiments" / "20261130-benchmark-stage3-main"
GATE_JSON: Final[pathlib.Path] = EXP / "results" / "pilot" / "gate.json"
STAGE2_MANIFEST_MAIN: Final[pathlib.Path] = (
    _REPO_ROOT / stats.STAGE2_DIR / "manifest_main.json"
)
MODELS_JSON: Final[pathlib.Path] = sd.MODELS_JSON  # 段 2 の results/models.json (§A.1)

DEADLINE_S: Final[dict[str, float]] = {
    pl.STAGE_PILOT: 6 * 3600.0,  # §H: pilot の実時間の停止
    pl.STAGE_MAIN: 36 * 3600.0,  # §H: 本走の実時間の停止
}
ATTEMPT: Final[int] = 1  # モデル単位の再実行をしない (§F-2・§H)

EXIT_OK: Final[int] = sd.EXIT_OK
EXIT_INCOMPLETE: Final[int] = sd.EXIT_INCOMPLETE
EXIT_REFUSED: Final[int] = sd.EXIT_REFUSED
EXIT_META_DIFFERS: Final[int] = 4  # --meta-only で照合が違った (user 裁定の材料)

GATE_SCHEMA: Final[str] = "benchmark_stage3_pilot_gate/1"


class Stage3Runner(sd.Runner):
    """段 2 の ``Runner`` と同じ実行で、違うのは 2 点.

    * ``run()``: attempt 1 だけ、再実行・再生なし (§F-2・§H)。
    * ``call_with_resend``: 応答を受けた後に期限を見直し、過ぎていればその応答を採用しない (Codex r1 HIGH-1)。
      段 2 は送信の前と失敗の後にだけ期限を見るので、区切りの最後の呼び出しが期限を越えて返ると公開されうる。
    """

    async def call_with_resend(
        self,
        seg: pl.Segment,
        attempt: int,
        index: int,
        spec: pl.CallSpec,
        attempts_fh: TextIO,
    ) -> tuple[sd.Reply | None, int]:
        reply, n_sends = await super().call_with_resend(
            seg, attempt, index, spec, attempts_fh
        )
        if self.deadline.remaining() <= 0:
            raise sd.DeadlineReachedError
        return reply, n_sends

    async def run(self) -> dict[str, Any]:
        self.started = self.clock.now()
        self.save_partial()
        try:
            await self._run_list(list(self.segments), attempt=ATTEMPT)
        finally:
            self.save_partial()
        return self.finish()


def check_segments(stage: str, segments: Sequence[pl.Segment]) -> None:
    if stage not in DEADLINE_S:
        msg = f"unknown stage {stage!r}"
        raise ValueError(msg)
    for seg in segments:
        if seg.stage != stage or seg.battery != p3.BATTERY:
            msg = f"segment {seg.name} does not belong to stage {stage}"
            raise ValueError(msg)


async def run_stage3(
    stage: str,
    run_dir: pathlib.Path,
    segments: Sequence[pl.Segment],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    endpoint: str = sd.DEFAULT_ENDPOINT,
    reference: Mapping[str, Any] | None = None,
    clock: sd.Clock | None = None,
    deadline_s: float | None = None,
    backoff_scale: float = 1.0,
    timeout_s: float = sd.TIMEOUT_S,
    preflight: Callable[[Sequence[pl.Segment]], list[str]] | None = None,
) -> dict[str, Any]:
    """1 stage を回して ``segments.json`` の中身を返す (``sd.run_stage`` と同じ手順で ``Stage3Runner`` を使う).

    最初の chat の前に (1) ``preflight`` を**送る同じ segments** に当て (Codex r1 HIGH-2)、(2) 全区切りのモデルの
    版・digest・template を読んで参照と照合する (Codex r1 MEDIUM-8)。どちらかが違えば chat を 1 件も送らず
    ``PreflightError`` (§A.1 の user 裁定へ)。

    事前の meta の読み取りは期限を作る前に行い、request ごとに ``timeout_s`` を使う (最大 3 request × モデル数。
    期限は送信の区切りにだけ当てる。code-reviewer CR-8)。
    """
    check_segments(stage, segments)
    segments = tuple(segments)
    if preflight is not None:
        problems = preflight(segments)
        if problems:
            msg = f"preflight: {len(problems)} violations: " + "; ".join(problems[:5])
            raise sd.PreflightError(msg)
    reference = reference if reference is not None else sd.load_reference()
    clock = clock or sd.Clock()
    stage_root = run_dir / stage
    sd.prepare_stage_root(stage_root)
    observer = sd.ObservingTransport(transport or httpx.AsyncHTTPTransport())
    async with httpx.AsyncClient(
        base_url=endpoint, transport=observer, timeout=timeout_s
    ) as http:
        try:
            version = await sd.read_version(http, timeout_s)
        except sd.TransportFailure as exc:
            msg = f"Ollama is not reachable: {exc}"
            raise sd.PreflightError(msg) from exc
        if version == sd.OLLAMA_VERSION:
            problems = await premeta_problems(
                http, observer, [s.model for s in segments], reference, timeout_s
            )
            if problems:
                msg = (
                    "meta differs before the first chat (§A.1, user ruling): "
                    + "; ".join(problems)
                )
                raise sd.PreflightError(msg)
        runner = Stage3Runner(
            run_stage=stage,
            stage_root=stage_root,
            segments=tuple(segments),
            http=http,
            observer=observer,
            reference=reference,
            deadline=sd.Deadline(
                clock,
                clock.now() + (DEADLINE_S[stage] if deadline_s is None else deadline_s),
            ),
            clock=clock,
            timeout_s=timeout_s,
            backoff_scale=backoff_scale,
        )
        if version != sd.OLLAMA_VERSION:
            # §A.1: 版を混ぜない。chat を 1 件も送らず、全区切りを invalid_version で閉じる
            runner.started = clock.now()
            runner.versions_seen.add(version)
            for state in runner.states.values():
                state.reason = "not run"
            return runner.finish()
        return await runner.run()


# ------------------------------------------------------------ models.json と gate


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_models_bytes(
    models_path: pathlib.Path = MODELS_JSON,
    manifest_path: pathlib.Path = STAGE2_MANIFEST_MAIN,
) -> bytes:
    """段 2 の models.json を、段 2 の ``manifest_main.json`` の ``models_json_sha256`` と照合してから返す."""
    try:
        data = models_path.read_bytes()
        sealed = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = f"models.json or stage-2 manifest_main: {exc}"
        raise sd.PreflightError(msg) from exc
    if not isinstance(sealed, dict) or sha256_bytes(data) != sealed.get(
        "models_json_sha256"
    ):
        msg = "models.json differs from the stage-2 manifest_main seal"
        raise sd.PreflightError(msg)
    return data


def read_gate(
    gate: Mapping[str, Any], models_json_sha256: str
) -> tuple[int, tuple[str, ...]]:
    """gate.json (pilot gate の出力) から本走の R と入場集合を読む。GO でなければ止まる."""
    if gate.get("schema") != GATE_SCHEMA or gate.get("status") != "OK":
        msg = "gate.json: schema or status is not an OK pilot gate"
        raise sd.PreflightError(msg)
    inputs = gate.get("inputs")
    if (
        not isinstance(inputs, dict)
        or inputs.get("models_json_sha256") != models_json_sha256
    ):
        msg = "gate.json: models_json_sha256 differs from the models.json in use"
        raise sd.PreflightError(msg)
    if gate.get("gate") != stats.GATE_GO:
        msg = f"gate.json: gate is {gate.get('gate')!r}, not GO"
        raise sd.PreflightError(msg)
    entrants = gate.get("entrants")
    models = gate.get("models")
    if (
        not isinstance(entrants, list)
        or not isinstance(models, dict)
        or entrants
        != [
            m
            for m in p3.MODELS
            if isinstance(models.get(m), dict)
            and models[m].get("status") == stats.ENTERED
        ]
        or len(entrants) < stats.MIN_ENTRANTS
    ):
        msg = "gate.json: entrants differ from the entered models"
        raise sd.PreflightError(msg)
    r = gate.get("R")
    if type(r) is not int or r not in stats.r_candidates() or not stats.budget_ok(r):
        msg = f"gate.json: R {r!r} is not a registered candidate within budget"
        raise sd.PreflightError(msg)
    k = gate.get("K")
    if type(k) is not int or k != stats.n_tests(len(entrants)):
        msg = "gate.json: K differs from the entrants"
        raise sd.PreflightError(msg)
    return r, tuple(entrants)


@dataclass(frozen=True)
class StagePlan:
    """送る区切りと、その送信前の照合 (同じ tuple に当てる、Codex r1 HIGH-2)."""

    stage: str
    segments: tuple[pl.Segment, ...]
    r_main: int | None
    entrants: tuple[str, ...] | None
    root: pathlib.Path

    def preflight(self, segments: Sequence[pl.Segment]) -> list[str]:
        return p3.preflight(
            segments,
            self.stage,
            root=self.root,
            r_main=self.r_main,
            entrants=self.entrants,
        )


def plan_for(
    stage: str,
    gate_path: pathlib.Path | None,
    models_bytes: bytes,
    *,
    root: pathlib.Path = _REPO_ROOT,
) -> StagePlan:
    """区切りの plan。本走は gate.json を、送信に使う models.json の sha と結んで読む."""
    r_main: int | None = None
    entrants: tuple[str, ...] | None = None
    if stage == pl.STAGE_PILOT:
        segs = p3.pilot_plan()
    elif stage == pl.STAGE_MAIN:
        if gate_path is None:
            msg = "--stage main requires --gate"
            raise sd.PreflightError(msg)
        try:
            gate = json.loads(gate_path.read_bytes().decode("utf-8"))
        except (OSError, ValueError) as exc:
            msg = f"gate.json: {exc}"
            raise sd.PreflightError(msg) from exc
        r_main, entrants = read_gate(gate, sha256_bytes(models_bytes))
        segs = p3.main_plan(r_main, entrants)
    else:
        msg = f"unknown stage {stage!r}"
        raise sd.PreflightError(msg)
    return StagePlan(stage, segs, r_main, entrants, root)


# ------------------------------------------------------------ meta の事前照合 (DD-6・Codex r1 MEDIUM-8)


async def premeta_problems(
    http: httpx.AsyncClient,
    observer: sd.ObservingTransport,
    models: Sequence[str],
    reference: Mapping[str, Any],
    timeout_s: float,
) -> list[str]:
    """最初の chat の前に、全モデルの版・digest・template を読み参照と照合する (違いの文の list)."""
    out: list[str] = []
    for m in dict.fromkeys(models):
        try:
            obs = await sd.read_observed(http, observer, m, timeout_s)
        except sd.TransportFailure as exc:
            out.append(f"{m}: meta read failed ({exc})")
            continue
        if obs.ollama_version != sd.OLLAMA_VERSION:
            out.append(
                f"{m}: Ollama version {obs.ollama_version} != {sd.OLLAMA_VERSION}"
            )
        out += sd.meta_problems(obs, m, reference)
    return out


async def meta_report(
    reference: Mapping[str, Any],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    endpoint: str = sd.DEFAULT_ENDPOINT,
    timeout_s: float = 60.0,
    models: Sequence[str] = p3.MODELS,
) -> dict[str, Any]:
    """chat を送らず、版・各モデルの digest・template の sha を読み、models.json と照合する."""
    observer = sd.ObservingTransport(transport or httpx.AsyncHTTPTransport())
    out: dict[str, Any] = {"expected_ollama_version": sd.OLLAMA_VERSION, "models": {}}
    async with httpx.AsyncClient(
        base_url=endpoint, transport=observer, timeout=timeout_s
    ) as http:
        for m in models:
            try:
                obs = await sd.read_observed(http, observer, m, timeout_s)
            except sd.TransportFailure as exc:
                out["models"][m] = {"status": "unreachable", "problems": [str(exc)]}
                continue
            out["ollama_version"] = obs.ollama_version
            problems = sd.meta_problems(obs, m, reference)
            out["models"][m] = {
                "status": "ok" if not problems else "differs",
                "model_digest": obs.model_digest,
                "template_sha256": obs.template_sha256,
                "problems": problems,
            }
    if observer.n_chat:
        msg = "meta-only sent a chat request"
        raise RuntimeError(msg)
    out["n_chat"] = observer.n_chat
    out["version_ok"] = out.get("ollama_version") == sd.OLLAMA_VERSION
    out["all_ok"] = out["version_ok"] and all(
        v["status"] == "ok" for v in out["models"].values()
    )
    return out


# ------------------------------------------------------------ 入口


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stage", choices=(pl.STAGE_PILOT, pl.STAGE_MAIN))
    ap.add_argument("--run-dir", type=pathlib.Path)
    ap.add_argument("--endpoint", default=sd.DEFAULT_ENDPOINT)
    ap.add_argument("--gate", type=pathlib.Path, default=None)
    ap.add_argument("--meta-only", action="store_true")
    args = ap.parse_args(argv)
    try:
        models_bytes = read_models_bytes()
        reference = json.loads(models_bytes.decode("utf-8"))
        if args.meta_only:
            report = asyncio.run(meta_report(reference, endpoint=args.endpoint))
            print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))  # noqa: T201
            return EXIT_OK if report["all_ok"] else EXIT_META_DIFFERS
        if args.stage is None or args.run_dir is None:
            msg = "--stage and --run-dir are required (or --meta-only)"
            raise sd.PreflightError(msg)
        plan = plan_for(args.stage, args.gate, models_bytes)
        table = asyncio.run(
            run_stage3(
                args.stage,
                args.run_dir,
                plan.segments,
                endpoint=args.endpoint,
                reference=reference,
                preflight=plan.preflight,
            )
        )
    except sd.PreflightError as exc:
        print(f"[driver3] refused: {exc}", file=sys.stderr)  # noqa: T201
        return EXIT_REFUSED
    statuses = [v["status"] for v in table["segments"].values()]
    print(  # noqa: T201
        "[driver3] "
        + ", ".join(f"{s}={statuses.count(s)}" for s in sorted(set(statuses)))
    )
    return EXIT_OK if all(s == sd.S_COMPLETED for s in statuses) else EXIT_INCOMPLETE


if __name__ == "__main__":
    raise SystemExit(main())
