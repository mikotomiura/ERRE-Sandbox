"""段 3-2 の test の共通部品: 偽の Ollama

(``httpx.MockTransport``)・偽の時計・偽の run の生成 (GPU なし).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import pathlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx
from scripts import benchmark_stage2_driver as sd
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_driver as dr
from scripts import benchmark_stage3_plan as p3
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_pilot_gate as opg
from scripts import o_time_probe_scorer as osc

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = pathlib.Path(__file__).resolve().parents[2]


def template(model: str) -> str:
    return f"{{{{ .Prompt }}}} template of {model}"


def reference() -> dict[str, Any]:
    return {
        "ollama_version": sd.OLLAMA_VERSION,
        "models": {
            m: {
                "model_digest": f"digest-{m}",
                "template_sha256": hashlib.sha256(template(m).encode()).hexdigest(),
            }
            for m in pl.MODELS
        },
    }


@dataclass
class FakeClock:
    t: float = 0.0
    slept: list[float] = field(default_factory=list)

    def now(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s

    def clock(self) -> sd.Clock:
        return sd.Clock(now=self.now, sleep=self.sleep)


# body → content の写像 (spec と model から決める)
Answer = Callable[[str, pl.CallSpec], str]


def spec_index(segments: Sequence[pl.Segment]) -> dict[tuple[str, str], pl.CallSpec]:
    """(model, body の canonical) → spec (偽の Ollama が呼び出しを同定する)."""
    out = {}
    for s in segments:
        for c in s.calls:
            out[(s.model, _canon(pl.body_for(c, s.model)))] = c
    return out


def _canon(body: dict[str, Any]) -> str:
    return json.dumps(body, sort_keys=True, ensure_ascii=True)


@dataclass
class FakeOllama:
    """``/api/version``・``/api/tags``・``/api/show``・``/api/chat``。

    chat は fail(model, spec, n) が真なら 503.
    """

    clock: FakeClock
    index: dict[tuple[str, str], pl.CallSpec] = field(default_factory=dict)
    answer: Answer = lambda _m, _s: "A"
    version: str = sd.OLLAMA_VERSION
    digests: dict[str, str] = field(
        default_factory=lambda: {m: f"digest-{m}" for m in pl.MODELS}
    )
    fail: Callable[[str, pl.CallSpec | None, int], bool] = lambda _m, _s, _n: False
    chat_dt: float = 1.0
    chats: list[dict[str, Any]] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": self.version})
        if path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": m, "model": m, "digest": d}
                        for m, d in self.digests.items()
                    ]
                },
            )
        if path == "/api/show":
            model = json.loads(request.content)["model"]
            return httpx.Response(200, json={"template": template(model)})
        if path == "/api/chat":
            body = json.loads(request.content)
            n = len(self.chats)
            self.chats.append(body)
            self.clock.t += self.chat_dt
            spec = self.index.get((body["model"], _canon(body)))
            if self.fail(body["model"], spec, n):
                return httpx.Response(503, text="busy")
            content = "A" if spec is None else self.answer(body["model"], spec)
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"role": "assistant", "content": content},
                    "done_reason": "stop",
                    "prompt_eval_count": 17,
                    "eval_count": 2,
                },
            )
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def run(
    run_dir: pathlib.Path,
    fake: FakeOllama,
    segs: Sequence[pl.Segment],
    *,
    stage: str = pl.STAGE_PILOT,
    deadline_s: float | None = None,
    preflight: Callable[[Sequence[pl.Segment]], list[str]] | None = None,
) -> dict[str, Any]:
    if not fake.index:
        fake.index = spec_index(segs)
    return asyncio.run(
        dr.run_stage3(
            stage,
            run_dir,
            segs,
            transport=fake.transport(),
            endpoint="http://fake",
            reference=reference(),
            clock=fake.clock.clock(),
            deadline_s=deadline_s,
            preflight=preflight,
        )
    )


# ------------------------------------------------------------ 答えの方策 (合成の記録)


def lever_arm(spec: pl.CallSpec) -> str:
    return opg.M0_ARMS.get(spec.arm, spec.arm)


def w_and_foil(spec: pl.CallSpec) -> tuple[str, str]:
    return obat.pointed(lever_arm(spec), osc.room_index(spec.probe_id))


def always_w(_m: str, spec: pl.CallSpec) -> str:
    """新しい日の規則を答える (M0 も PASS する)."""
    return w_and_foil(spec)[0]


def positional(p_al: str, p_anti: str) -> Answer:
    """揃えで p_al ('w' / 'foil' / 'bot')、逆揃えで p_anti を答え、M0 は w

    (lookup を通す).
    """

    def pick(kind: str, spec: pl.CallSpec) -> str:
        w, foil = w_and_foil(spec)
        return {"w": w, "foil": foil, "bot": "わからない"}[kind]

    def answer(_m: str, spec: pl.CallSpec) -> str:
        if spec.purpose == p3.P_ALIGNED:
            return pick(p_al, spec)
        if spec.purpose == p3.P_ANTI:
            return pick(p_anti, spec)
        return pick("w", spec)

    return answer


def pilot_run(
    run_dir: pathlib.Path,
    answer: Answer,
    *,
    fail: Callable[[str, pl.CallSpec | None, int], bool] | None = None,
) -> dict[str, Any]:
    """全 pilot (6 モデル × 1,440) を偽の Ollama で回す (fsync を止める)."""
    segs = p3.pilot_plan()
    fake = FakeOllama(FakeClock(), answer=answer)
    if fail is not None:
        fake.fail = fail
    saved = sd.os.fsync
    sd.os.fsync = lambda _fd: None  # type: ignore[assignment]
    try:
        return run(run_dir, fake, segs)
    finally:
        sd.os.fsync = saved  # type: ignore[assignment]


def main_run(
    run_dir: pathlib.Path,
    answer: Answer,
    r_main: int,
    entrants: Sequence[str],
    *,
    fail: Callable[[str, pl.CallSpec | None, int], bool] | None = None,
) -> dict[str, Any]:
    segs = p3.main_plan(r_main, entrants)
    fake = FakeOllama(FakeClock(), answer=answer)
    if fail is not None:
        fake.fail = fail
    saved = sd.os.fsync
    sd.os.fsync = lambda _fd: None  # type: ignore[assignment]
    try:
        return run(run_dir, fake, segs, stage=pl.STAGE_MAIN)
    finally:
        sd.os.fsync = saved  # type: ignore[assignment]


def per_model(answers: dict[str, Answer], default: Answer = always_w) -> Answer:
    def answer(model: str, spec: pl.CallSpec) -> str:
        return answers.get(model, default)(model, spec)

    return answer


def write_cert(tmp: pathlib.Path, **over: Any) -> pathlib.Path:
    """``tmp`` を root とする合成の証明書

    (必須の key をすべて持ち、各ファイルの中身は key 名).
    """
    from scripts import benchmark_stage3_pilot_gate as pg

    files: dict[str, pathlib.Path] = {}
    for name in pg.CERT_TARGETS:
        files[name] = tmp / "scripts" / name
    for rel in pg.CERT_DEPS:
        files[f"deps/{rel}"] = tmp / rel
    files["tests/test_x.py"] = tmp / pg.CERT_TESTS_DIR / "test_x.py"
    shas = {}
    for key, path in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(key.encode())
        shas[key] = hashlib.sha256(key.encode()).hexdigest()
    cert: dict[str, Any] = {
        "version": pg.CERT_VERSION,
        "all_killed": True,
        "meta_test": [{"status": "FAILED_AS_EXPECTED"}],
        "target_sha256": shas,
    }
    cert.update(over)
    path = tmp / "cert.json"
    path.write_text(json.dumps(cert), encoding="utf-8")
    return path
