"""段 3-2 の CLI 入口の test (code-reviewer CR-1).

GPU に送る実際の経路 (driver の ``main``) が、送る区切りそのものに
preflight を当て、参照の models.json を送信に渡すこと。
``--meta-only`` の exit code。pilot gate・scorer の ``main`` が書くこと。
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from scripts import benchmark_stage2_driver as sd
from scripts import benchmark_stage3_driver as dr
from scripts import benchmark_stage3_pilot_gate as pg
from scripts import benchmark_stage3_plan as p3
from scripts import benchmark_stage3_scorer as sc

from tests.test_benchmark_stage3_driver import fakes

if TYPE_CHECKING:
    import pathlib

    import pytest


def _ok_table() -> dict[str, Any]:
    return {"segments": {"pilot/O_time/qwen3:8b": {"status": sd.S_COMPLETED}}}


def test_driver_main_passes_the_plan_and_its_preflight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    seen: dict[str, Any] = {}

    async def spy(stage: str, run_dir: Any, segments: Any, **kw: Any) -> dict[str, Any]:
        seen.update(stage=stage, run_dir=run_dir, segments=segments, **kw)
        return _ok_table()

    monkeypatch.setattr(dr, "run_stage3", spy)
    assert dr.main(["--stage", "pilot", "--run-dir", str(tmp_path)]) == dr.EXIT_OK
    assert seen["stage"] == "pilot"
    assert seen["segments"] == p3.pilot_plan()
    assert seen["reference"] == json.loads(dr.MODELS_JSON.read_bytes())
    pf = seen["preflight"]
    assert isinstance(pf.__self__, dr.StagePlan)
    assert pf.__self__.segments is seen["segments"]
    assert pf(seen["segments"]) == []


def test_driver_main_exit_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    async def incomplete(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"segments": {"x": {"status": sd.S_TRANSPORT}}}

    monkeypatch.setattr(dr, "run_stage3", incomplete)
    assert dr.main(["--stage", "pilot", "--run-dir", str(tmp_path)]) == (
        dr.EXIT_INCOMPLETE
    )
    assert dr.main(["--stage", "pilot"]) == dr.EXIT_REFUSED


def test_driver_main_refuses_on_preflight_without_sending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """preflight の違反は接続の前に止まる (run dir も作らない)."""
    monkeypatch.setattr(p3, "preflight", lambda *_a, **_k: ["broken"])
    run = tmp_path / "run"
    assert dr.main(["--stage", "pilot", "--run-dir", str(run)]) == dr.EXIT_REFUSED
    assert not run.exists()


def test_driver_main_meta_only_exit_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fakes.FakeOllama(fakes.FakeClock())
    real = dr.meta_report
    monkeypatch.setattr(
        dr,
        "read_models_bytes",
        lambda: json.dumps(fakes.reference()).encode("utf-8"),
    )
    monkeypatch.setattr(
        dr,
        "meta_report",
        lambda ref, **kw: real(ref, transport=fake.transport(), **kw),
    )
    assert dr.main(["--meta-only"]) == dr.EXIT_OK
    fake.digests["qwen3:14b"] = "other"
    assert dr.main(["--meta-only"]) == dr.EXIT_META_DIFFERS
    assert fake.chats == []


def test_pilot_gate_main_writes_and_reports_stop(tmp_path: pathlib.Path) -> None:
    """実の証明書が無い (または合わない) 間は STOP_RECORDS で exit 3、

    gate.json は書く.
    """
    run = tmp_path / "run"
    p3_segs = p3.pilot_plan()
    fake = fakes.FakeOllama(fakes.FakeClock())
    saved = sd.os.fsync
    sd.os.fsync = lambda _fd: None  # type: ignore[assignment]
    try:
        fakes.run(run, fake, p3_segs)
    finally:
        sd.os.fsync = saved  # type: ignore[assignment]
    models = tmp_path / "models.json"
    models.write_text(json.dumps(fakes.reference()), encoding="utf-8")
    out = tmp_path / "gate.json"
    code = pg.main(
        ["--run-dir", str(run), "--out", str(out), "--models-json", str(models)]
    )
    gate = json.loads(out.read_text(encoding="utf-8"))
    if gate["status"] == pg.STATUS_OK:  # 証明書が現物と合う repo
        assert code == 0
    else:
        assert code == 3
        assert any(v.startswith("certificate") for v in gate["violations"])


def test_scorer_main_write_fixtures_and_verdict(tmp_path: pathlib.Path) -> None:
    models = tmp_path / "models.json"
    models.write_text(json.dumps(fakes.reference()), encoding="utf-8")
    import hashlib

    msha = hashlib.sha256(models.read_bytes()).hexdigest()
    gate = tmp_path / "gate.json"
    from tests.test_benchmark_stage3_driver.test_scorer import _gate_json

    gate.write_text(
        json.dumps(_gate_json(inputs={"models_json_sha256": msha})), encoding="utf-8"
    )
    fx = tmp_path / "fx.json"
    argv = ["--write-fixtures", "--gate", str(gate), "--fixtures-out", str(fx)]
    assert sc.main([*argv, "--models-json", str(models)]) == 0
    assert fx.read_bytes() == sc.json_text(
        sc._jsonable(sc.fixture_diffs_main(6))
    ).encode("utf-8")
    out = tmp_path / "verdict.json"
    fakes.main_run(
        tmp_path / "run", fakes.always_w, 6, ("qwen3:1.7b", "qwen3:8b", "gemma2:9b")
    )
    code = sc.main(
        [
            "--run-dir",
            str(tmp_path / "run"),
            "--out",
            str(out),
            "--gate",
            str(gate),
            "--models-json",
            str(models),
        ]
    )
    assert code == 0
    verdict = json.loads(out.read_text(encoding="utf-8"))
    # 第 2 段の封印はまだ無い → INVALID (判定の先頭で止まる)
    assert verdict["verdict"] == "INVALID"
    assert "manifest_main.json (stage-2 seal) is missing" in verdict["reasons"]
