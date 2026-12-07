"""判別性 gate 段 3-2 の第 2 段の封印 (``manifest_main.json``).

正例・各検査の負例・書き手の拒否・実 repo の照合。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import benchmark_stage3_freeze as fz
from scripts import benchmark_stage3_manifest as man
from scripts import benchmark_stage3_scorer as sc

from tests.conftest import _stage3_frozen
from tests.test_benchmark_stage3_freeze.conftest import (
    REAL_MAIN_PREFLIGHT,
    fake_recompute,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _written(tree: Path) -> dict[str, object]:
    fz.write_manifest(tree)
    return json.loads((tree / fz.MANIFEST_MAIN).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _flip(path: Path) -> None:
    """末尾の 1 byte を足して sha を変える."""
    path.write_bytes(path.read_bytes() + b" ")


# ------------------------------------------------------------ 正例


def test_written_seal_verifies(tree: Path) -> None:
    m = _written(tree)
    assert fz.verify(tree) == []
    assert m["stage"] == "main"
    assert m["R"] == 204
    assert m["preflight"] == []
    assert set(m) == set(fz.KEYS)


def test_seal_carries_the_scorer_keys(tree: Path) -> None:
    """scorer の seal_problems が、この封印を読む 4 key の sha と一致と見る."""
    m = _written(tree)
    shas = {
        "gate_sha256": fz.sha256_bytes((tree / fz.GATE).read_bytes()),
        "fixture_diffs_main_sha256": fz.sha256_bytes(
            (tree / fz.FIXTURE_MAIN).read_bytes()
        ),
        "certificate_sha256": fz.sha256_bytes((tree / fz.CERTIFICATE).read_bytes()),
        "models_json_sha256": fz.sha256_bytes((tree / fz.MODELS_JSON).read_bytes()),
    }
    seal = json.dumps(m).encode("utf-8")
    assert sc.seal_problems(seal, shas) == []


def test_stage1_check_fails_only_on_the_status_line(tree: Path) -> None:
    stage1 = json.loads((tree / man.MANIFEST).read_text(encoding="utf-8"))
    assert tuple(man.violations(tree, stage1)) == fz.STAGE1_STATUS_ONLY


# ------------------------------------------------------------ 負例 (検査ごとに 1 項目)


def test_not_an_object(tree: Path) -> None:
    assert fz.violations(tree, []) == ["manifest_main: not an object"]


def test_missing_manifest(tree: Path) -> None:
    assert fz.verify(tree) == ["manifest_main.json: unreadable (FileNotFoundError)"]


def test_key_set(tree: Path) -> None:
    m = _written(tree)
    m["extra"] = 1
    assert "manifest_main: the key set differs" in fz.violations(tree, m)


def test_freeze_file_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / "scripts/benchmark_stage3_freeze.py")
    assert fz.verify(tree) == [
        "scripts/benchmark_stage3_freeze.py: sha256 differs from the seal"
    ]


def test_freeze_file_set(tree: Path) -> None:
    m = _written(tree)
    del m["files"]["tests/test_benchmark_stage3_freeze/test_freeze.py"]  # type: ignore[attr-defined]
    assert fz.violations(tree, m) == ["manifest_main: the sealed file set differs"]


def test_stage(tree: Path) -> None:
    m = _written(tree)
    m["stage"] = "pilot"
    assert fz.violations(tree, m) == ["manifest_main: stage is not main"]


def test_prereg_status_back_to_pilot(tree: Path) -> None:
    _written(tree)
    p = tree / man.PREREG
    p.write_bytes(
        p.read_bytes()
        .decode("utf-8")
        .replace(fz.STATUS_MAIN, man.STATUS_PILOT, 1)
        .encode("utf-8")
    )
    errs = fz.verify(tree)
    assert "prereg: status is not FROZEN" in errs
    assert "prereg: sha256 differs" in errs


def test_prereg_body_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / man.PREREG)
    errs = fz.verify(tree)
    assert "prereg: sha256 differs" in errs
    assert any(
        e.startswith("stage-1 check is not exactly the status line") for e in errs
    )


def test_stage1_manifest_rewritten(tree: Path) -> None:
    _written(tree)
    _flip(tree / man.MANIFEST)
    assert "stage-1 manifest.json differs from the frozen seal" in fz.verify(tree)


def test_stage1_manifest_rewritten_and_resealed(tree: Path) -> None:
    """作り直した第 1 段の manifest を記録ごと差し替えても落ちる.

    凍結時の定数と違うため (段 2 の CX-H5)。
    """
    m = _written(tree)
    _flip(tree / man.MANIFEST)
    m["stage1_manifest_sha256"] = fz.sha256_bytes((tree / man.MANIFEST).read_bytes())
    assert "stage-1 manifest.json differs from the frozen seal" in fz.violations(
        tree, m
    )


def test_stage1_frozen_file_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / "scripts/benchmark_stage3_sim.py")
    errs = fz.verify(tree)
    assert any(
        e.startswith("stage-1 check is not exactly the status line")
        and "benchmark_stage3_sim.py: sha256 differs" in e
        for e in errs
    )


def test_certificate_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / fz.CERTIFICATE)
    errs = fz.verify(tree)
    assert "certificate: sha256 differs from the seal" in errs
    assert "certificate: differs from the one the pilot gate recorded" in errs


def test_certified_target_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / "scripts/benchmark_stage3_driver.py")
    errs = fz.verify(tree)
    assert any(
        e.startswith("certificate: ")
        and "benchmark_stage3_driver.py differs from the certified bytes" in e
        for e in errs
    )


def test_gate_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / fz.GATE)
    errs = fz.verify(tree)
    assert "gate: sha256 differs from the seal" in errs
    assert "gate: differs from the pilot gate of commit 0ff364e" in errs


def test_gate_changed_before_the_seal(tree: Path) -> None:
    """封印の前に gate の中身が変わる (r_rows を消す) と書けない (Codex HIGH-1).

    記録は書く時の現物から作るので、凍結時の定数との照合だけが捕まえる。
    """
    p = tree / fz.GATE
    gate = json.loads(p.read_text(encoding="utf-8"))
    gate["r_rows"] = []
    p.write_text(json.dumps(gate), encoding="utf-8")
    with pytest.raises(
        fz.ManifestMainError, match="differs from the pilot gate of commit 0ff364e"
    ):
        fz.write_manifest(tree)
    assert not (tree / fz.MANIFEST_MAIN).exists()


def test_gate_not_an_object(tree: Path) -> None:
    _written(tree)
    (tree / fz.GATE).write_text("[]", encoding="utf-8")
    assert "gate: gate.json is not an object with inputs" in fz.verify(tree)


def test_gate_constant_is_the_committed_one() -> None:
    assert fz.sha256_bytes((_REPO_ROOT / fz.GATE).read_bytes()) == (
        fz.GATE_PILOT_SHA256
    )


def test_gate_unreadable(tree: Path) -> None:
    _written(tree)
    (tree / fz.GATE).unlink()
    errs = fz.verify(tree)
    assert "gate.json or models.json is missing" in errs
    assert "gate: sha256 differs from the seal" in errs


def test_models_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / fz.MODELS_JSON)
    errs = fz.verify(tree)
    assert "models.json: sha256 differs from the seal" in errs
    assert "gate: gate.json: models_json_sha256 differs" in errs


def test_r_in_seal(tree: Path) -> None:
    m = _written(tree)
    m["R"] = 216
    assert fz.violations(tree, m) == ["gate: R or entrants differ from the seal"]


def test_entrants_in_seal(tree: Path) -> None:
    m = _written(tree)
    m["entrants"] = m["entrants"][:-1]  # type: ignore[index]
    assert fz.violations(tree, m) == ["gate: R or entrants differ from the seal"]


def test_fixture_changed_and_resealed(tree: Path) -> None:
    """fixture を書き換えて封印の sha も合わせても、再計算と違えば落ちる."""
    m = _written(tree)
    _flip(tree / fz.FIXTURE_MAIN)
    assert "fixture_diffs_main: sha256 differs from the seal" in fz.violations(tree, m)
    m["fixture_diffs_main_sha256"] = fz.sha256_bytes(
        (tree / fz.FIXTURE_MAIN).read_bytes()
    )
    assert fz.violations(tree, m) == [
        "fixture_diffs_main: differs from the recomputation"
    ]


def test_fixture_bl_a_violation(
    tree: Path, monkeypatch: pytest.MonkeyPatch, cached: dict[str, object]
) -> None:
    m = _written(tree)
    fx = json.loads(str(cached["fixture"]))
    fx["bl_a_violations"] = ["BL-A: x: neither theorem's pairs sum to 0 per pair"]
    text = sc.json_text(fx)
    monkeypatch.setattr(fz, "fixture_text", lambda _r: text)
    (tree / fz.FIXTURE_MAIN).write_bytes(text.encode("utf-8"))
    m["fixture_diffs_main_sha256"] = fz.sha256_bytes(text.encode("utf-8"))
    assert fz.violations(tree, m) == ["fixture_diffs_main: BL-A violations"]


def test_pair_count_in_seal(tree: Path) -> None:
    m = _written(tree)
    m["n_pairs_over_delta_min"] = 0
    assert fz.violations(tree, m) == [
        "fixture_diffs_main: the number of pairs differs from the seal"
    ]


def test_preflight_recomputed(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """記録の preflight が空でも、計算し直した送信前の照合に違反があれば落ちる."""
    _written(tree)
    monkeypatch.setattr(
        fz,
        "main_preflight",
        lambda _root, _r, _e: ["allocation: pilot and main overlap"],
    )
    assert fz.verify(tree) == ["preflight: ['allocation: pilot and main overlap']"]


def test_preflight_in_seal(tree: Path) -> None:
    m = _written(tree)
    m["preflight"] = ["x"]
    assert fz.violations(tree, m) == ["preflight: ['x']"]


def test_preflight_sees_the_stage2_seal(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """封印の照合が送信前の照合を tree の root で実際に計算する (code-reviewer M1).

    段 2 の gate を壊すと割付の照合が落ちる (root が repo のままなら通ってしまう)。
    """
    _written(tree)
    monkeypatch.setattr(fz, "main_preflight", REAL_MAIN_PREFLIGHT)
    stage2 = "experiments/20261126-benchmark-stage2-discriminability"
    _flip(tree / stage2 / "results/pilot/gate.json")
    errs = fz.verify(tree)
    assert any(
        e.startswith("preflight: ")
        and "allocation: cannot read the sealed stage-2 R" in e
        for e in errs
    )


def test_external_module_changed(tree: Path) -> None:
    _written(tree)
    rel = "scripts/skill_lever_scorer.py"
    _flip(tree / rel)
    assert fz.verify(tree) == [f"external modules: {rel} differs from the record"]


def test_external_module_set(tree: Path) -> None:
    m = _written(tree)
    del m["external_sha256"]["scripts/skill_lever_scorer.py"]  # type: ignore[attr-defined]
    assert fz.violations(tree, m) == [
        "external modules: the set differs from the import closure"
    ]


def test_write_refuses_an_external_module_off_its_seal(tree: Path) -> None:
    rel = "scripts/skill_lever_scorer.py"
    _flip(tree / rel)
    with pytest.raises(fz.ManifestMainError, match="differs from the seal"):
        fz.write_manifest(tree)
    assert not (tree / fz.MANIFEST_MAIN).exists()


def test_write_refuses_an_external_module_without_a_seal(tree: Path) -> None:
    for p in tree.glob(fz.SEALS_GLOB):
        text = p.read_text(encoding="utf-8")
        if "skill_lever_scorer.py" in text:
            p.write_text(
                text.replace("skill_lever_scorer.py", "renamed.py"), encoding="utf-8"
            )
    with pytest.raises(fz.ManifestMainError, match="is not in any chain seal"):
        fz.write_manifest(tree)


def test_external_modules_are_the_known_set() -> None:
    """閉包の外の module の現在の集合 (増えたら封印の範囲を見直す)."""
    assert fz.external_modules(_REPO_ROOT) == [
        "scripts/benchmark_stage2_manifest.py",
        "scripts/generalization_probe_battery.py",
        "scripts/generalization_probe_fixtures.py",
        "scripts/generalization_probe_pilot_gate.py",
        "scripts/generalization_probe_scorer.py",
        "scripts/skill_experience_battery.py",
        "scripts/skill_experience_scorer.py",
        "scripts/skill_lever_battery.py",
        "scripts/skill_lever_scorer.py",
        "scripts/stage_b_battery.py",
        "scripts/stage_b_scorer.py",
    ]


def test_sketch_changed(tree: Path) -> None:
    _written(tree)
    _flip(tree / man.SKETCH)
    errs = fz.verify(tree)
    assert "sketch: sha256 differs from the recomputed one in the seal" in errs


def test_none_is_never_a_match() -> None:
    assert not fz._same(None, None)
    assert not fz._same("a", None)
    assert fz._same("a", "a")


# ------------------------------------------------------------ 書き手の拒否


def test_write_refuses_pilot_status(tree: Path) -> None:
    p = tree / man.PREREG
    p.write_bytes(
        p.read_bytes()
        .decode("utf-8")
        .replace(fz.STATUS_MAIN, man.STATUS_PILOT, 1)
        .encode("utf-8")
    )
    with pytest.raises(fz.ManifestMainError, match="status is not FROZEN"):
        fz.write_manifest(tree)
    assert not (tree / fz.MANIFEST_MAIN).exists()


def test_write_refuses_after_the_main_run(tree: Path) -> None:
    (tree / fz.MAIN_RUN_DIR).mkdir(parents=True)
    with pytest.raises(fz.ManifestMainError, match="a main-run directory exists"):
        fz.write_manifest(tree)


def test_write_refuses_a_main_run_under_another_run_dir(tree: Path) -> None:
    """--run-dir を変えた本走の記録 (<run-dir>/main) も拒む (code-reviewer M3)."""
    (tree / fz.EXP / "results_elsewhere" / "main" / "O_time").mkdir(parents=True)
    with pytest.raises(fz.ManifestMainError, match="a main-run directory exists"):
        fz.write_manifest(tree)


def test_write_refuses_a_missing_prereg(tree: Path) -> None:
    (tree / man.PREREG).unlink()
    with pytest.raises(fz.ManifestMainError, match="prereg: unreadable"):
        fz.write_manifest(tree)


def test_write_refuses_an_unreadable_chain_seal(tree: Path) -> None:
    """他の chain の封印が壊れていたら traceback でなく理由の文で拒む (r2 LOW-4)."""
    seal = next(
        p for p in tree.glob(fz.SEALS_GLOB) if "skill_lever" in p.read_text("utf-8")
    )
    seal.write_text("{not json", encoding="utf-8")
    with pytest.raises(fz.ManifestMainError, match="unreadable"):
        fz.write_manifest(tree)


def test_write_refuses_an_unreadable_fixture(tree: Path) -> None:
    (tree / fz.FIXTURE_MAIN).write_text("{not json", encoding="utf-8")
    with pytest.raises(fz.ManifestMainError, match="fixture_diffs_main: unreadable"):
        fz.write_manifest(tree)


def test_write_refuses_to_overwrite(tree: Path) -> None:
    _written(tree)
    with pytest.raises(fz.ManifestMainError, match="refusing to overwrite"):
        fz.write_manifest(tree)


def test_write_refuses_a_sketch_recomputation_mismatch(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def bad(_root: Path) -> str:
        raise fz.ManifestMainError(["sketch: recomputation differs from sketch.json"])

    monkeypatch.setattr(fz, "recompute_sketch", bad)

    with pytest.raises(fz.ManifestMainError, match="recomputation differs"):
        fz.write_manifest(tree)
    assert not (tree / fz.MANIFEST_MAIN).exists()


def test_write_records_the_observed_sketch_sha(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """記録する sha は再計算が返した値 (観測)。現物と違えば書かない."""
    monkeypatch.setattr(fz, "recompute_sketch", lambda _root: "0" * 64)
    with pytest.raises(fz.ManifestMainError, match="sketch: sha256 differs"):
        fz.write_manifest(tree)


def test_write_refuses_a_main_run_that_appears_during_recompute(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """再計算の間に本走の記録が現れたら書かない (Codex MEDIUM-4)."""

    def appear(root: Path) -> str:
        (root / fz.MAIN_RUN_DIR / "O_time").mkdir(parents=True)
        return fake_recompute(root)

    monkeypatch.setattr(fz, "recompute_sketch", appear)
    with pytest.raises(fz.ManifestMainError, match="a main-run directory appeared"):
        fz.write_manifest(tree)
    assert not (tree / fz.MANIFEST_MAIN).exists()


def test_write_has_no_recompute_bypass() -> None:
    """公開の書き手は見取り図の再計算を省く引数を持たない (Codex MEDIUM-3)."""
    import inspect

    assert list(inspect.signature(fz.write_manifest).parameters) == ["root"]


def test_write_refuses_a_bad_fixture(tree: Path) -> None:
    _flip(tree / fz.FIXTURE_MAIN)
    with pytest.raises(fz.ManifestMainError, match="differs from the recomputation"):
        fz.write_manifest(tree)
    assert not (tree / fz.MANIFEST_MAIN).exists()


# ------------------------------------------------------------ 実 repo (FROZEN の後)

# conftest の deselect と同じ status の判定に揃える (FROZEN なら manifest_main が
# 無いだけで落ちる。「走らなかった」を「通った」に数えない、code-reviewer H1)
frozen_repo = pytest.mark.skipif(
    not _stage3_frozen(),
    reason="prereg is not FROZEN yet (before the stage-2 freeze)",
)


@frozen_repo
def test_committed_manifest_main_verifies() -> None:
    assert fz.verify(_REPO_ROOT) == []


@frozen_repo
def test_committed_stage1_check_fails_only_on_the_status_line() -> None:
    """deselect した第 1 段の test (test_committed_manifest_verifies) の代替.

    違反は status 行とその全体の sha だけ。
    """
    stage1 = json.loads((_REPO_ROOT / man.MANIFEST).read_text(encoding="utf-8"))
    assert tuple(man.violations(_REPO_ROOT, stage1)) == fz.STAGE1_STATUS_ONLY


@frozen_repo
def test_scorer_accepts_the_committed_seal() -> None:
    shas = {
        "gate_sha256": fz.sha256_bytes((_REPO_ROOT / fz.GATE).read_bytes()),
        "fixture_diffs_main_sha256": fz.sha256_bytes(
            (_REPO_ROOT / fz.FIXTURE_MAIN).read_bytes()
        ),
        "certificate_sha256": fz.sha256_bytes(
            (_REPO_ROOT / fz.CERTIFICATE).read_bytes()
        ),
        "models_json_sha256": fz.sha256_bytes(
            (_REPO_ROOT / fz.MODELS_JSON).read_bytes()
        ),
    }
    assert sc.seal_problems((_REPO_ROOT / fz.MANIFEST_MAIN).read_bytes(), shas) == []
    assert sc.SEAL == _REPO_ROOT / fz.MANIFEST_MAIN
    assert sc.FIXTURE_MAIN == _REPO_ROOT / fz.FIXTURE_MAIN
    assert sc.GATE_JSON == _REPO_ROOT / fz.GATE
    assert sc.MODELS_JSON == _REPO_ROOT / fz.MODELS_JSON


def test_paths_agree_with_the_certified_modules() -> None:
    from scripts import benchmark_stage3_pilot_gate as pg

    assert pg.CERTIFICATE == _REPO_ROOT / fz.CERTIFICATE
    assert pg.GATE_JSON == _REPO_ROOT / fz.GATE
    assert pg.MODELS_JSON == _REPO_ROOT / fz.MODELS_JSON
    assert sc.SEAL == _REPO_ROOT / fz.MANIFEST_MAIN


def test_stage1_manifest_constant_is_the_committed_one() -> None:
    assert (
        fz.sha256_bytes((_REPO_ROOT / man.MANIFEST).read_bytes())
        == fz.STAGE1_MANIFEST_SHA256
    )
