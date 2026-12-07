"""Fixtures for tests/test_benchmark_stage3_freeze (判別性 gate 段 3-2 の第 2 段の封印).

``tree``: 第 1 段の封印物・prereg (status を FROZEN に)・manifest.json・
証明書とその照合が読むファイル・pilot の gate・models.json を tmp に写し、
``fixture_diffs_main.json`` を再計算で書いた repo の写し。
送信前の照合 (約 14 秒) と fixture の再計算 (約 4 秒) は session で 1 回だけ
実際に計算し、以後はその値を返す (負例はこの値を崩して作る)。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import benchmark_stage3_freeze as fz  # noqa: E402
from scripts import benchmark_stage3_manifest as man  # noqa: E402

# 差し替える前の実物 (送信前の照合を tree の上で実際に計算する test が使う)
REAL_MAIN_PREFLIGHT = fz.main_preflight


@pytest.fixture(scope="session")
def real_values() -> dict[str, object]:
    info, _, why = fz._gate_info(_REPO_ROOT)
    assert info is not None, why
    return {
        "R": info.r_main,
        "entrants": info.entrants,
        "preflight": fz.main_preflight(_REPO_ROOT, info.r_main, info.entrants),
        "fixture": fz.fixture_text(info.r_main),
    }


@pytest.fixture
def cached(
    monkeypatch: pytest.MonkeyPatch, real_values: dict[str, object]
) -> dict[str, object]:
    """送信前の照合と fixture の再計算を session の実値に差し替える.

    R (と入場集合) が実値のときだけ差し替え、それ以外は実際に計算する。
    """
    real_pre = fz.main_preflight
    real_fx = fz.fixture_text

    def pre(root: Path, r: int, entrants: tuple[str, ...]) -> list[str]:
        if r == real_values["R"] and entrants == real_values["entrants"]:
            return list(real_values["preflight"])  # type: ignore[call-overload]
        return real_pre(root, r, entrants)

    def fx(r: int) -> str:
        if r == real_values["R"]:
            return str(real_values["fixture"])
        return real_fx(r)

    monkeypatch.setattr(fz, "main_preflight", pre)
    monkeypatch.setattr(fz, "fixture_text", fx)
    # 見取り図の再計算 (約 8 分) は写した sketch.json の sha を返す関数に差し替える
    monkeypatch.setattr(fz, "recompute_sketch", fake_recompute)
    return real_values


def copy_into(root: Path, rels: list[str]) -> None:
    for rel in rels:
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_REPO_ROOT / rel, dst)


@pytest.fixture
def tree(tmp_path: Path, cached: dict[str, object]) -> Path:
    copy_into(
        tmp_path,
        [
            *man.FROZEN_FILES,
            man.PREREG,
            man.MANIFEST,
            fz.CERTIFICATE,
            *fz.certificate_inputs(_REPO_ROOT),
            fz.GATE,
            fz.MODELS_JSON,
            *fz.FREEZE_FILES,
            *fz.external_modules(_REPO_ROOT),
            *(
                p.relative_to(_REPO_ROOT).as_posix()
                for p in _REPO_ROOT.glob(fz.SEALS_GLOB)
                if p.relative_to(_REPO_ROOT).as_posix() != fz.MANIFEST_MAIN
            ),
        ],
    )
    p = tmp_path / man.PREREG
    text = p.read_bytes().decode("utf-8")
    assert man.STATUS_PILOT in text or fz.STATUS_MAIN in text
    p.write_bytes(text.replace(man.STATUS_PILOT, fz.STATUS_MAIN, 1).encode("utf-8"))
    (tmp_path / fz.FIXTURE_MAIN).write_bytes(str(cached["fixture"]).encode("utf-8"))
    return tmp_path


def fake_recompute(root: Path) -> str:
    """見取り図の再計算 (約 8 分) の代わり: 写した sketch.json の sha を返す."""
    return fz.sha256_bytes((root / man.SKETCH).read_bytes())
