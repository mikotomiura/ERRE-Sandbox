"""tests/conftest.py の第 1 段の封印 test 1 件の deselect の条件 (code-reviewer M2).

PILOT-FROZEN の間・FROZEN でも第 2 段の封印が無い間は外さない。
FROZEN で封印が在るときだけ、その 1 件だけを外す。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

from tests import conftest as root_conftest

if TYPE_CHECKING:
    import pytest

_TESTS = Path(__file__).resolve().parents[1]
TARGET = (
    _TESTS / "test_benchmark_stage3_prereg" / "test_manifest.py",
    "test_committed_manifest_verifies",
)
OTHERS = (
    (
        _TESTS / "test_benchmark_stage3_prereg" / "test_manifest.py",
        "test_status_is_checked",
    ),
    (
        _TESTS / "test_benchmark_stage3_freeze" / "test_freeze.py",
        "test_committed_manifest_verifies",
    ),
    # 同じ末尾を持つ別の path (後方一致なら誤って外れる、Codex LOW-5)
    (
        _TESTS / "archive" / "test_benchmark_stage3_prereg" / "test_manifest.py",
        "test_committed_manifest_verifies",
    ),
)


def _item(path_name: tuple[Path, str]) -> SimpleNamespace:
    path, name = path_name
    return SimpleNamespace(path=path, name=name, nodeid=f"{path.as_posix()}::{name}")


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str, *, sealed: bool
) -> tuple[list[str], list[str]]:
    prereg = tmp_path / "prereg.md"
    prereg.write_text(f"# x\n\n{status}\n\n本文\n", encoding="utf-8")
    seal = tmp_path / "manifest_main.json"
    if sealed:
        seal.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(root_conftest, "_STAGE3_PREREG", prereg)
    monkeypatch.setattr(root_conftest, "_STAGE3_MANIFEST_MAIN", seal)
    dropped: list[str] = []
    config = SimpleNamespace(
        hook=SimpleNamespace(
            pytest_deselected=lambda items: dropped.extend(i.nodeid for i in items)
        )
    )
    items = [_item(x) for x in (TARGET, *OTHERS)]
    root_conftest.pytest_collection_modifyitems(config, items)  # type: ignore[arg-type]
    return [i.nodeid for i in items], dropped


def test_pilot_frozen_keeps_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, dropped = _run(
        tmp_path, monkeypatch, "- status: **PILOT-FROZEN**", sealed=True
    )
    assert kept == [_item(x).nodeid for x in (TARGET, *OTHERS)]
    assert dropped == []


def test_frozen_without_the_seal_keeps_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, dropped = _run(tmp_path, monkeypatch, "- status: **FROZEN**", sealed=False)
    assert kept == [_item(x).nodeid for x in (TARGET, *OTHERS)]
    assert dropped == []


def test_frozen_with_the_seal_drops_only_the_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, dropped = _run(tmp_path, monkeypatch, "- status: **FROZEN**", sealed=True)
    assert kept == [_item(x).nodeid for x in OTHERS]
    assert dropped == [_item(TARGET).nodeid]


def test_missing_prereg_keeps_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(root_conftest, "_STAGE3_PREREG", tmp_path / "none.md")
    assert not root_conftest._stage3_frozen()


def test_paths_point_at_the_real_experiment() -> None:
    exp = Path(__file__).resolve().parents[2] / (
        "experiments/20261130-benchmark-stage3-main"
    )
    assert exp / "prereg.md" == root_conftest._STAGE3_PREREG
    assert exp / "manifest_main.json" == root_conftest._STAGE3_MANIFEST_MAIN


def test_cli_seal_redirect_targets_only_the_one_test() -> None:
    cli = _TESTS / "test_benchmark_stage3_driver" / "test_cli.py"
    target = _item((cli, "test_scorer_main_write_fixtures_and_verdict"))
    assert root_conftest._is_stage3_cli_test(target)
    assert not root_conftest._is_stage3_cli_test(_item((cli, "test_other")))
    assert not root_conftest._is_stage3_cli_test(
        _item((_TESTS / "archive" / "test_cli.py", target.name))
    )


def test_redirect_makes_the_scorer_see_no_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """repo に封印が在る状態を模し、差し替えの後は理由が「missing」に戻る.

    code-reviewer r2 LOW-1 (差し替えの行を消す変異の witness)。
    """
    from scripts import benchmark_stage3_scorer as sc

    present = tmp_path / "present.json"
    present.write_text("{}", encoding="utf-8")
    kw = dict(sc.score.__kwdefaults__ or {})
    kw["seal_path"] = present
    monkeypatch.setattr(sc.score, "__kwdefaults__", kw)
    absent = tmp_path / "absent" / "manifest_main.json"
    root_conftest.redirect_stage3_scorer_seal(monkeypatch, absent)
    assert sc.score.__kwdefaults__["seal_path"] == absent
    assert sc.seal_problems(None, {}) == [
        "manifest_main.json (stage-2 seal) is missing"
    ]
    verdict = sc.score(
        tmp_path / "run",
        gate_path=tmp_path / "none-gate.json",
        models_json=tmp_path / "none-models.json",
    )
    assert "manifest_main.json (stage-2 seal) is missing" in verdict["reasons"]
