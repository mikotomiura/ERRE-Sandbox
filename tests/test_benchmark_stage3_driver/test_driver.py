"""段 3-2 の driver の test (偽の Ollama、GPU なし。

§A.1・§F-2・§H、Codex r1 HIGH-1・2・MEDIUM-8).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import TYPE_CHECKING, Any

import pytest
from scripts import benchmark_stage2_driver as sd
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_driver as dr
from scripts import benchmark_stage3_plan as p3
from scripts import benchmark_stage3_stats as stats

from tests.test_benchmark_stage3_driver import fakes

if TYPE_CHECKING:
    import pathlib
    from collections.abc import Sequence

N = 4  # 区切りごとの呼び出し数 (pilot の区切りの先頭を切って使う)


@pytest.fixture(autouse=True)
def _no_fsync(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sd.os, "fsync", lambda _fd: None)


def _segs(
    models: Sequence[str] = ("qwen3:1.7b", "qwen3:8b"), n: int = N
) -> tuple[pl.Segment, ...]:
    full = p3.pilot_plan()[0].calls
    return tuple(pl.Segment("pilot", "O_time", m, full[:n]) for m in models)


def _status(table: dict[str, Any]) -> dict[str, str]:
    return {k: v["status"] for k, v in table["segments"].items()}


def _adir(tmp: pathlib.Path, seg: pl.Segment, attempt: int = 1) -> pathlib.Path:
    root = tmp / "run" / "pilot"
    return sd.attempt_dir(sd.segment_dir(root, "pilot", seg), attempt)


def _rows(path: pathlib.Path) -> list[dict[str, Any]]:
    text = path.read_bytes().decode("ascii")
    return [json.loads(x) for x in text.split("\n")[:-1]]


def _run(
    tmp: pathlib.Path,
    fake: fakes.FakeOllama,
    segs: Sequence[pl.Segment],
    **kw: Any,
) -> dict[str, Any]:
    return fakes.run(tmp / "run", fake, segs, **kw)


# ------------------------------------------------------------ 順・公開


def test_runs_in_order_and_publishes_attempt_1_only(tmp_path: pathlib.Path) -> None:
    fake = fakes.FakeOllama(fakes.FakeClock())
    segs = _segs()
    table = _run(tmp_path, fake, segs)
    assert table["order"] == [s.name for s in segs]
    assert set(_status(table).values()) == {sd.S_COMPLETED}
    want = [pl.body_for(c, s.model) for s in segs for c in s.calls]
    assert len(fake.chats) == len(want)
    assert all(sd.same(a, b) for a, b in zip(fake.chats, want, strict=True))
    for seg in segs:
        entry = table["segments"][seg.name]
        assert entry["adopted_attempt"] == 1
        assert entry["attempts_run"] == 1
        rows = _rows(_adir(tmp_path, seg) / sd.RECORDS_NAME)
        assert [r["purpose"] for r in rows] == [c.purpose for c in seg.calls]
        assert [r["seed"] for r in rows] == [c.seed for c in seg.calls]
        assert not _adir(tmp_path, seg, 2).exists()


def test_resend_resolves_within_three(tmp_path: pathlib.Path) -> None:
    clock = fakes.FakeClock()
    fake = fakes.FakeOllama(clock, fail=lambda _m, _s, n: n < 3)
    segs = _segs(models=("qwen3:8b",))
    table = _run(tmp_path, fake, segs)
    assert _status(table) == {segs[0].name: sd.S_COMPLETED}
    rows = _rows(_adir(tmp_path, segs[0]) / sd.RECORDS_NAME)
    assert [r["n_sends"] for r in rows] == [4, 1, 1, 1]
    assert all(sd.same(fake.chats[i], fake.chats[0]) for i in range(4))
    attempts = _rows(_adir(tmp_path, segs[0]) / sd.ATTEMPTS_NAME)
    assert [a["outcome"] for a in attempts[:4]] == ["transport_failure"] * 3 + ["ok"]


def test_unresolved_segment_is_not_rerun(tmp_path: pathlib.Path) -> None:
    """解けない区切りは not_computed_transport のまま次のモデルへ。

    モデル単位の再実行をしない (§F-2).
    """
    segs = _segs(models=("qwen3:1.7b", "qwen3:8b", "gemma2:9b"))
    bad = segs[1]

    def fail(model: str, spec: pl.CallSpec | None, _n: int) -> bool:
        return model == bad.model and spec == bad.calls[2]

    fake = fakes.FakeOllama(fakes.FakeClock(), fail=fail)
    table = _run(tmp_path, fake, segs)
    assert _status(table) == {
        segs[0].name: sd.S_COMPLETED,
        bad.name: sd.S_TRANSPORT,
        segs[2].name: sd.S_COMPLETED,
    }
    entry = table["segments"][bad.name]
    assert entry["adopted_attempt"] is None
    assert entry["attempts_run"] == 1
    # 送信の総数 = 区切り 0 と 2 の全呼び出し
    #   + 区切り 1 の 2 呼び出し + 解けない呼び出しの 4 送信
    assert len(fake.chats) == N + (2 + 4) + N
    assert not _adir(tmp_path, bad, 2).exists()
    acc = json.loads(
        (tmp_path / "run" / "pilot" / sd.ACCOUNTING_NAME).read_text(encoding="utf-8")
    )
    assert acc["sends"][sd.C_RETRY] == 0


def test_late_success_after_the_deadline_is_not_adopted(tmp_path: pathlib.Path) -> None:
    """最後の chat が期限を越えて正常に返っても採用しない (Codex r1 HIGH-1)."""
    segs = _segs(models=("qwen3:1.7b", "qwen3:8b"))
    clock = fakes.FakeClock()
    fake = fakes.FakeOllama(clock, chat_dt=1.0)
    deadline = 2 * N - 0.5  # 区切り 1 の最後の chat の応答が期限を 0.5 越える
    table = _run(tmp_path, fake, segs, deadline_s=deadline)
    assert _status(table) == {
        segs[0].name: sd.S_COMPLETED,
        segs[1].name: sd.S_TIMEOUT,
    }
    assert len(fake.chats) == 2 * N  # 追加の送信なし
    assert not (_adir(tmp_path, segs[1]) / sd.RECORDS_NAME).exists()
    assert table["segments"][segs[0].name]["adopted_attempt"] == 1


def test_deadline_leaves_later_models_not_started(tmp_path: pathlib.Path) -> None:
    segs = _segs(models=("qwen3:1.7b", "qwen3:8b", "gemma2:9b"))
    fake = fakes.FakeOllama(fakes.FakeClock())
    table = _run(tmp_path, fake, segs, deadline_s=N + 1.5)
    assert _status(table) == {
        segs[0].name: sd.S_COMPLETED,
        segs[1].name: sd.S_TIMEOUT,
        segs[2].name: sd.S_NOT_STARTED,
    }
    assert table["segments"][segs[2].name]["attempts_run"] == 0


def test_stage_deadlines_are_registered() -> None:
    assert dr.DEADLINE_S == {"pilot": 6 * 3600.0, "main": 36 * 3600.0}


# ------------------------------------------------------------ meta (§A.1)


def test_version_mismatch_sends_no_chat(tmp_path: pathlib.Path) -> None:
    fake = fakes.FakeOllama(fakes.FakeClock(), version="0.99.0")
    table = _run(tmp_path, fake, _segs())
    assert set(_status(table).values()) == {sd.S_INVALID_VERSION}
    assert fake.chats == []
    # どの区切りも走り始めない (attempt の dir・meta を作らない)
    assert {v["attempts_run"] for v in table["segments"].values()} == {0}
    assert not (tmp_path / "run" / "pilot" / "O_time").exists()


def test_meta_difference_refuses_before_the_first_chat(tmp_path: pathlib.Path) -> None:
    """2 つ目のモデルだけ digest が違っても、最初の chat の前に止まる

    (Codex r1 MEDIUM-8).
    """
    fake = fakes.FakeOllama(fakes.FakeClock())
    fake.digests["qwen3:8b"] = "other"
    with pytest.raises(sd.PreflightError, match="meta differs before the first chat"):
        _run(tmp_path, fake, _segs())
    assert fake.chats == []


def test_meta_change_mid_run_invalidates_only_that_model(
    tmp_path: pathlib.Path,
) -> None:
    segs = _segs(models=("qwen3:1.7b", "qwen3:8b", "gemma2:9b"))
    fake = fakes.FakeOllama(fakes.FakeClock())

    def fail(_m: str, _s: pl.CallSpec | None, n: int) -> bool:
        if n == 0:  # 最初の chat の後に qwen3:8b の digest が変わる
            fake.digests["qwen3:8b"] = "other"
        return False

    fake.fail = fail
    table = _run(tmp_path, fake, segs)
    assert _status(table) == {
        segs[0].name: sd.S_COMPLETED,
        segs[1].name: sd.S_INVALID_META,
        segs[2].name: sd.S_COMPLETED,
    }


# ---------------------------------------------- preflight (Codex r1 HIGH-2)


def test_preflight_violation_sends_no_chat(tmp_path: pathlib.Path) -> None:
    fake = fakes.FakeOllama(fakes.FakeClock())
    seen: list[tuple[pl.Segment, ...]] = []

    def preflight(segs: Sequence[pl.Segment]) -> list[str]:
        seen.append(tuple(segs))
        return ["broken"]

    segs = _segs()
    with pytest.raises(sd.PreflightError, match="preflight: 1 violations: broken"):
        _run(tmp_path, fake, segs, preflight=preflight)
    assert fake.chats == []
    assert seen == [segs]  # 送ろうとした同じ区切りを検査した
    assert not (tmp_path / "run" / "pilot").exists()


def test_stage_plan_preflight_checks_the_segments_sent() -> None:
    plan = dr.plan_for("pilot", None, b"{}", root=fakes.ROOT)
    assert plan.segments == p3.pilot_plan()
    assert plan.preflight(plan.segments) == []
    assert plan.preflight(plan.segments[:2]) == [
        "segments differ from the registered plan (models or order)"
    ]


def test_check_segments_rejects_other_stages() -> None:
    seg = pl.Segment("main", "O_time", "qwen3:8b", ())
    with pytest.raises(ValueError, match="does not belong to stage pilot"):
        dr.check_segments("pilot", [seg])
    with pytest.raises(ValueError, match="unknown stage"):
        dr.check_segments("replay", [])


# ------------------------------------------------------------ --meta-only (DD-6)


def test_meta_report_sends_no_chat_and_flags_differences() -> None:
    fake = fakes.FakeOllama(fakes.FakeClock())
    ok = asyncio.run(
        dr.meta_report(
            fakes.reference(), transport=fake.transport(), endpoint="http://f"
        )
    )
    assert ok["all_ok"] is True
    assert ok["n_chat"] == 0
    fake.digests["gemma2:9b"] = "other"
    bad = asyncio.run(
        dr.meta_report(
            fakes.reference(), transport=fake.transport(), endpoint="http://f"
        )
    )
    assert bad["all_ok"] is False
    assert bad["models"]["gemma2:9b"]["status"] == "differs"
    assert bad["models"]["qwen3:8b"]["status"] == "ok"
    assert fake.chats == []


def test_meta_report_flags_the_version() -> None:
    fake = fakes.FakeOllama(fakes.FakeClock(), version="0.99.0")
    rep = asyncio.run(
        dr.meta_report(
            fakes.reference(), transport=fake.transport(), endpoint="http://f"
        )
    )
    assert rep["version_ok"] is False
    assert rep["all_ok"] is False


# ------------------------------------------------------------ models.json と gate


def test_models_json_must_match_the_stage2_seal(tmp_path: pathlib.Path) -> None:
    models = tmp_path / "models.json"
    models.write_bytes(b'{"models": {}}')
    seal = tmp_path / "manifest_main.json"
    seal.write_text(
        json.dumps(
            {"models_json_sha256": hashlib.sha256(b'{"models": {}}').hexdigest()}
        ),
        encoding="utf-8",
    )
    assert dr.read_models_bytes(models, seal) == b'{"models": {}}'
    models.write_bytes(b'{"models": {"x": 1}}')
    with pytest.raises(
        sd.PreflightError, match="differs from the stage-2 manifest_main"
    ):
        dr.read_models_bytes(models, seal)


def test_real_models_json_matches_the_stage2_seal() -> None:
    assert dr.read_models_bytes() == dr.MODELS_JSON.read_bytes()


def _gate(**over: Any) -> dict[str, Any]:
    ent = ["qwen3:1.7b", "qwen3:8b", "gemma2:9b"]
    gate: dict[str, Any] = {
        "schema": dr.GATE_SCHEMA,
        "status": "OK",
        "inputs": {"models_json_sha256": "sha"},
        "gate": stats.GATE_GO,
        "entrants": ent,
        "models": {
            m: {"status": stats.ENTERED if m in ent else "parse"} for m in pl.MODELS
        },
        "R": 6,
        "K": 6,
    }
    gate.update(over)
    return gate


def test_read_gate_contract() -> None:
    assert dr.read_gate(_gate(), "sha") == (6, ("qwen3:1.7b", "qwen3:8b", "gemma2:9b"))
    for bad, msg in (
        (_gate(status="STOP_RECORDS"), "not an OK pilot gate"),
        (_gate(gate=stats.GATE_STOP_POWER), "not GO"),
        (_gate(R=7), "not a registered candidate"),
        (_gate(R=210), "not a registered candidate"),
        (_gate(K=30), "K differs"),
        (_gate(entrants=["qwen3:8b", "qwen3:1.7b", "gemma2:9b"]), "entrants differ"),
    ):
        with pytest.raises(sd.PreflightError, match=msg):
            dr.read_gate(bad, "sha")
    with pytest.raises(sd.PreflightError, match="models_json_sha256 differs"):
        dr.read_gate(_gate(), "other")


def test_plan_for_main_reads_the_gate(tmp_path: pathlib.Path) -> None:
    gate = tmp_path / "gate.json"
    gate.write_text(
        json.dumps(
            _gate(inputs={"models_json_sha256": hashlib.sha256(b"m").hexdigest()})
        ),
        encoding="utf-8",
    )
    plan = dr.plan_for("main", gate, b"m", root=fakes.ROOT)
    assert [s.model for s in plan.segments] == ["qwen3:1.7b", "qwen3:8b", "gemma2:9b"]
    assert plan.preflight(plan.segments) == []
    with pytest.raises(sd.PreflightError, match="requires --gate"):
        dr.plan_for("main", None, b"m")
