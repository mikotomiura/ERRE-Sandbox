"""判別性 gate 段 3-2 の第 1 段の manifest: 改変・status・見取り図の結論の検出."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from scripts import benchmark_stage3_manifest as man

_REPO_ROOT = Path(__file__).resolve().parents[2]

needs_results = pytest.mark.skipif(
    not (_REPO_ROOT / man.SKETCH).is_file(), reason="sketch.json not generated"
)

PREREG_TEXT = f"# prereg\n\n{man.STATUS_PILOT}\n\n本文\n"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for f in man.FROZEN_FILES:
        dst = tmp_path / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_REPO_ROOT / f, dst)
    p = tmp_path / man.PREREG
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(PREREG_TEXT.encode("utf-8"))
    assert man.write_manifest(tmp_path) == []
    return tmp_path


def _verify(root: Path) -> list[str]:
    return man.violations(
        root, json.loads((root / man.MANIFEST).read_text(encoding="utf-8"))
    )


@needs_results
def test_roundtrip_ok(tree: Path) -> None:
    assert _verify(tree) == []
    assert man.main(["--verify", "--stage", "pilot", "--root", str(tree)]) == 0


@needs_results
def test_frozen_set_has_the_registered_dependencies() -> None:
    names = set(man.FROZEN_FILES)
    for need in (
        "scripts/benchmark_stage3_stats.py",
        "scripts/benchmark_stage3_sim.py",
        "scripts/benchmark_stage3_manifest.py",
        "scripts/benchmark_stage3_order.py",
        "scripts/o_time_probe_battery.py",
        "scripts/o_time_probe_fixtures.py",
        "scripts/o_time_probe_pilot_gate.py",
        "scripts/o_time_probe_scorer.py",
        "scripts/benchmark_stage2_stats.py",
        "scripts/benchmark_stage2_sim.py",
        "scripts/benchmark_stage1_reanalysis.py",
        man.SKETCH,
        man.FIXTURE_DIFFS,
        man.ORDER_TABLE,
    ):
        assert need in names


@needs_results
def test_detects_tampered_file(tree: Path) -> None:
    p = tree / "scripts/benchmark_stage3_stats.py"
    p.write_bytes(p.read_bytes() + b"\n")
    assert "scripts/benchmark_stage3_stats.py: sha256 differs" in _verify(tree)


@needs_results
def test_detects_prereg_body_change(tree: Path) -> None:
    p = tree / man.PREREG
    p.write_bytes(p.read_bytes() + b"x")
    errs = _verify(tree)
    assert "prereg: body differs" in errs
    assert "prereg: sha256 differs" in errs


@needs_results
def test_status_only_change_keeps_body(tree: Path) -> None:
    text = (tree / man.PREREG).read_text(encoding="utf-8")
    other = text.replace(man.STATUS_PILOT, "- status: **FROZEN**", 1)
    assert man.prereg_body_sha256(other) == man.prereg_body_sha256(text)
    (tree / man.PREREG).write_bytes(other.encode("utf-8"))
    errs = _verify(tree)
    assert "prereg: status is not PILOT-FROZEN" in errs
    assert "prereg: body differs" not in errs


@needs_results
def test_refuses_draft(tree: Path) -> None:
    p = tree / man.PREREG
    p.write_bytes(
        p.read_bytes().replace(man.STATUS_PILOT.encode(), b"- status: DRAFT", 1)
    )
    assert man.write_manifest(tree) == ["prereg: status is not PILOT-FROZEN"]


@needs_results
def test_detects_door_close_sketch(tree: Path) -> None:
    p = tree / man.SKETCH
    sk = json.loads(p.read_text(encoding="utf-8"))
    sk["door_close_any"] = True
    p.write_bytes(json.dumps(sk).encode("utf-8"))
    assert any("door-close" in e for e in _verify(tree))


@needs_results
def test_detects_size_failure(tree: Path) -> None:
    p = tree / man.SKETCH
    sk = json.loads(p.read_text(encoding="utf-8"))
    sk["size_ok"] = False
    p.write_bytes(json.dumps(sk).encode("utf-8"))
    assert any("size" in e for e in _verify(tree))


@needs_results
def test_detects_fixture_source_change(tree: Path) -> None:
    p = tree / man.ORDER_TABLE
    p.write_bytes(p.read_bytes() + b" ")
    errs = _verify(tree)
    assert "fixture_diffs: source differs from the frozen table" in errs
    assert f"{man.ORDER_TABLE}: sha256 differs" in errs


@needs_results
def test_detects_missing_and_extra_files(tree: Path) -> None:
    m = json.loads((tree / man.MANIFEST).read_text(encoding="utf-8"))
    m["files"]["extra.txt"] = "0" * 64
    errs = man.violations(tree, m)
    assert "manifest: the frozen file set differs" in errs
    assert "extra.txt: missing" in errs


def test_missing_manifest(tmp_path: Path) -> None:
    assert man.main(["--verify", "--stage", "pilot", "--root", str(tmp_path)]) == 1


def test_missing_prereg_fails_with_reason(tmp_path: Path) -> None:
    assert man.write_manifest(tmp_path) == [
        "prereg: missing (prereg.md is written before the manifest)"
    ]
    (tmp_path / man.MANIFEST).parent.mkdir(parents=True)
    (tmp_path / man.MANIFEST).write_text("{}", encoding="utf-8")
    assert any("prereg: missing" in e for e in man.violations(tmp_path, {}))


@needs_results
def test_committed_results_are_consistent() -> None:
    assert man.sketch_violations(_REPO_ROOT) == []


def test_committed_manifest_verifies() -> None:
    """Commit した第 1 段の封印が repo の現物と一致する (凍結の後の改変を止める)."""
    assert (_REPO_ROOT / man.MANIFEST).is_file()
    assert _verify(_REPO_ROOT) == []
