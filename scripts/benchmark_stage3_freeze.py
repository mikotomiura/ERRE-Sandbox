"""判別性 gate 段 3-2 — 第 2 段 (stage main) の封印 ``manifest_main.json`` の write / verify (prereg §J・§K).

- ``--write``: prereg の status が FROZEN・本走の記録 (``results/main``) が無い・見取り図を certify した
  stats module で再計算して ``results/sketch.json`` と byte 一致・``fixture_diffs_main.json`` が再計算と byte 一致・
  本走の送信前の照合 (``benchmark_stage3_plan.preflight``) が実の R と入場集合で空、を確かめてから
  ``manifest_main.json`` を排他的に作る。
- ``--verify``: ``violations`` が空なら ``MANIFEST OK (stage main)``。

設計 (`.steering/20261207-benchmark-stage3-freeze/`、v2・user 裁定 2026-12-07):
証明書の対象 (plan・driver・records・units・pilot_gate・scorer・stats・harness) は変えない。コードの束縛は証明書を根にし
(``pilot_gate.certificate_problems``)、本 module は証明書の外に置く。scorer は本封印の 4 key
(``SEAL_KEYS``) を判定の前に照合する。第 1 段の照合 (``benchmark_stage3_manifest``) は FROZEN の後は status の
1 件だけで落ちる (設計どおり)。本 module はその違反が**ちょうど** status の 1 件であることを要求する。

root は CLI では本 module の repo に固定する (``--root`` を持たない。段 2 の CR-H1)。

使い方: ``python -m scripts.benchmark_stage3_freeze --verify``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Final

from scripts import benchmark_stage2_manifest_main as mm2
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_manifest as man
from scripts import benchmark_stage3_pilot_gate as pg
from scripts import benchmark_stage3_plan as p3
from scripts import benchmark_stage3_scorer as sc

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent

EXP: Final[str] = man.EXP
MANIFEST_MAIN: Final[str] = f"{EXP}/manifest_main.json"
GATE: Final[str] = f"{EXP}/results/pilot/gate.json"
FIXTURE_MAIN: Final[str] = f"{EXP}/results/fixture_diffs_main.json"
# 本走の --run-dir (driver は <run-dir>/main に書く)。本走のタスクの run.sh はこの値を使う
MAIN_RUN_PARENT: Final[str] = f"{EXP}/results"
MAIN_RUN_DIR: Final[str] = f"{MAIN_RUN_PARENT}/main"
MODELS_JSON: Final[str] = (
    "experiments/20261126-benchmark-stage2-discriminability/results/models.json"
)
CERTIFICATE: Final[str] = (
    "experiments/20261130-benchmark-stage3-driver/results/driver_mutation.json"
)
# 第 1 段の封印 (PR #170、commit 69de10d の版。`git show 69de10d:<MANIFEST>` の sha256 で確かめた)
STAGE1_MANIFEST_SHA256: Final[str] = (
    "43c3c090f7a494916bae3957588615ce63152ac885b21135319414250d4dddac"
)
# pilot で確定した gate (PR #172、commit 0ff364e の版。`git show 0ff364e:<GATE>` の sha256 で確かめた。
# 封印の前に gate の中身 (r_rows 等) が変わっても書けないように、記録と別の期待値として照合する。Codex HIGH-1)
GATE_PILOT_SHA256: Final[str] = (
    "d5337707dca2c719d8fba2476f91ad93c38748f614494938fe5cabb82459a8c3"
)
STATUS_MAIN: Final[str] = "- status: **FROZEN**"
# FROZEN の後の第 1 段の照合の違反のすべて: status 行と、それを含む全体の sha だけ。
# status 行を正規化した本文の sha (prereg_body_sha256) と封印した 22 ファイルは一致のまま (= 違反に出ない)
STAGE1_STATUS_ONLY: Final[tuple[str, ...]] = (
    "prereg: status is not PILOT-FROZEN",
    "prereg: sha256 differs",
)
OK_LINE: Final[str] = "MANIFEST OK (stage main)"
# 本 module と第 2 段の test (証明書の外なので、ここで sha を封じる。tests/ の key は
# CI の閉じた chain の振り分け (tests/test_architecture/test_closed_chain_selection.py) も読む)
FREEZE_FILES: Final[tuple[str, ...]] = (
    "scripts/benchmark_stage3_freeze.py",
    "tests/test_benchmark_stage3_freeze/__init__.py",
    "tests/test_benchmark_stage3_freeze/conftest.py",
    "tests/test_benchmark_stage3_freeze/test_deselect.py",
    "tests/test_benchmark_stage3_freeze/test_freeze.py",
)
KEYS: Final[tuple[str, ...]] = (
    "stage",
    "files",
    *sc.SEAL_KEYS,
    "stage1_manifest_sha256",
    "prereg_sha256",
    "sketch_sha256",
    "R",
    "entrants",
    "preflight",
    "n_pairs_over_delta_min",
    "external_sha256",
)
# driver・scorer・本 module から import で届く module のうち、証明書・第 1 段・本封印が束ねないものは、
# 既存の chain の封印 (experiments/*/manifest*.json) の sha と一致することを書き手が確かめ、記録する (段 2 の検査 9)
ENTRY_MODULES: Final[tuple[str, ...]] = (
    "scripts/benchmark_stage3_driver.py",
    "scripts/benchmark_stage3_scorer.py",
    "scripts/benchmark_stage3_freeze.py",
)
SEALS_GLOB: Final[str] = "experiments/*/manifest*.json"


class ManifestMainError(ValueError):
    """封印を書けない (理由の文の list を持つ)."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str | None:
    try:
        return sha256_bytes(path.read_bytes())
    except OSError:
        return None


def _same(a: object, b: object) -> bool:
    """片方でも None なら一致としない."""
    return a is not None and b is not None and a == b


def certificate_inputs(root: Path) -> list[str]:
    """証明書の照合が読むファイル (repo 相対)。test の tmp tree はこれを写す."""
    try:
        cert = json.loads((root / CERTIFICATE).read_text(encoding="utf-8"))
        keys = list(cert["target_sha256"])
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out = []
    for key in keys:
        if key.startswith("tests/"):
            out.append(f"{pg.CERT_TESTS_DIR}/{key.removeprefix('tests/')}")
        elif key.startswith("deps/"):
            out.append(key.removeprefix("deps/"))
        elif "/" in key:
            out.append(key)
        else:
            out.append(f"scripts/{key}")
    return out


def external_modules(root: Path) -> list[str]:
    """入口の import の閉包のうち、証明書・第 1 段・本封印が束ねない module (repo 相対)."""
    bound = {*certificate_inputs(root), *man.FROZEN_FILES, *FREEZE_FILES}
    return sorted(mm2.import_closure(root, ENTRY_MODULES) - bound)


def _seal_entries(obj: object) -> list[tuple[str, object]]:
    if isinstance(obj, dict):
        out: list[tuple[str, object]] = []
        for k, v in obj.items():
            if isinstance(v, str) and k.endswith(".py"):
                out.append((k, v))
            out.extend(_seal_entries(v))
        return out
    if isinstance(obj, list):
        return [e for v in obj for e in _seal_entries(v)]
    return []


def external_seal_problems(root: Path) -> list[str]:
    """外の module が、既存の chain の封印に記録された sha と一致する (1 つ以上・全部)."""
    seals: dict[str, list[tuple[str, object]]] = {}
    for p in sorted(root.glob(SEALS_GLOB)):
        if p.relative_to(root).as_posix() == MANIFEST_MAIN:
            continue  # 本 module が書く記録そのもの
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            msg = f"chain seal {p.relative_to(root).as_posix()} unreadable ({exc})"
            raise ManifestMainError([msg]) from exc
        for rel, sha in _seal_entries(obj):
            seals.setdefault(rel, []).append((p.relative_to(root).as_posix(), sha))
    out: list[str] = []
    for rel in external_modules(root):
        cur = _sha_file(root / rel)
        found = seals.get(rel, [])
        if not found:
            out.append(f"external modules: {rel} is not in any chain seal")
        out.extend(
            f"external modules: {rel} differs from the seal {m}"
            for m, sha in found
            if sha != cur
        )
    return out


def main_preflight(root: Path, r_main: int, entrants: tuple[str, ...]) -> list[str]:
    """本走の送信前の照合を、実の R と入場集合で計算し直す (§J: 割付・all_violations・DM-3・BL-B・decode)."""
    try:
        segments = p3.main_plan(r_main, entrants)
    except ValueError as exc:
        return [f"main plan: {exc}"]
    return p3.preflight(
        segments, pl.STAGE_MAIN, root=root, r_main=r_main, entrants=entrants
    )


def _gate_info(root: Path) -> tuple[sc.GateInfo | None, dict[str, Any] | None, str]:
    """gate を scorer の読み手で読む (読めなければ理由の文)."""
    gate_bytes = (root / GATE).read_bytes() if (root / GATE).is_file() else None
    models_sha = _sha_file(root / MODELS_JSON)
    if gate_bytes is None or models_sha is None:
        return None, None, "gate.json or models.json is missing"
    try:
        gate = json.loads(gate_bytes.decode("utf-8"))
        if not isinstance(gate, dict) or not isinstance(gate.get("inputs"), dict):
            return None, None, "gate: gate.json is not an object with inputs"
        return sc.read_gate(gate, models_sha), gate, ""
    except (sc.ScorerInputError, ValueError) as exc:
        return None, None, f"gate: {exc}"


def fixture_text(r_main: int) -> str:
    return sc.json_text(sc._jsonable(sc.fixture_diffs_main(r_main)))  # noqa: SLF001


def build(root: Path, *, sketch_sha256: str) -> dict[str, Any]:
    """封印の中身 (純粋。sketch_sha256 は呼び手が再計算の出力から観測した値)."""
    info, _, why = _gate_info(root)
    if info is None:
        raise ManifestMainError([why])
    try:
        fx = json.loads((root / FIXTURE_MAIN).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestMainError([f"fixture_diffs_main: unreadable ({exc})"]) from exc
    return {
        "stage": "main",
        "files": {f: _sha_file(root / f) for f in FREEZE_FILES},
        "gate_sha256": _sha_file(root / GATE),
        "fixture_diffs_main_sha256": _sha_file(root / FIXTURE_MAIN),
        "certificate_sha256": _sha_file(root / CERTIFICATE),
        "models_json_sha256": _sha_file(root / MODELS_JSON),
        "stage1_manifest_sha256": _sha_file(root / man.MANIFEST),
        "prereg_sha256": _sha_file(root / man.PREREG),
        "sketch_sha256": sketch_sha256,
        "R": info.r_main,
        "entrants": list(info.entrants),
        "preflight": main_preflight(root, info.r_main, info.entrants),
        "n_pairs_over_delta_min": len(fx["pairs_over_delta_min"]),
        "external_sha256": {
            rel: _sha_file(root / rel) for rel in external_modules(root)
        },
    }


def violations(root: Path, manifest: object) -> list[str]:  # noqa: C901, PLR0912
    """第 2 段の封印と repo の現物の違い (空なら本走・判定の入口を通ってよい)."""
    if not isinstance(manifest, dict):
        return ["manifest_main: not an object"]
    out: list[str] = []
    if set(manifest) != set(KEYS):
        out.append("manifest_main: the key set differs")
    # 1. stage・prereg
    if manifest.get("stage") != "main":
        out.append("manifest_main: stage is not main")
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != set(FREEZE_FILES):
        out.append("manifest_main: the sealed file set differs")
    else:
        for f in FREEZE_FILES:
            if not _same(files[f], _sha_file(root / f)):
                out.append(f"{f}: sha256 differs from the seal")
    prereg = root / man.PREREG
    text = prereg.read_text(encoding="utf-8") if prereg.is_file() else ""
    if man.status_line(text) != STATUS_MAIN:
        out.append("prereg: status is not FROZEN")
    if not _same(manifest.get("prereg_sha256"), _sha_file(prereg)):
        out.append("prereg: sha256 differs")
    # 2. 第 1 段の封印 (本文と封印したファイルは不変、違反は status の 1 件だけ)
    stage1_sha = _sha_file(root / man.MANIFEST)
    if not (
        _same(manifest.get("stage1_manifest_sha256"), stage1_sha)
        and stage1_sha == STAGE1_MANIFEST_SHA256
    ):
        out.append("stage-1 manifest.json differs from the frozen seal")
    else:
        try:
            stage1 = json.loads((root / man.MANIFEST).read_text(encoding="utf-8"))
            got = man.violations(root, stage1)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            got = [f"unreadable ({type(exc).__name__})"]
        if tuple(got) != STAGE1_STATUS_ONLY:
            out.append(f"stage-1 check is not exactly the status line: {got}")
    # 3. 証明書 (コードの束縛の根。pilot の gate が記録した版と同一)
    cert_sha = _sha_file(root / CERTIFICATE)
    if not _same(manifest.get("certificate_sha256"), cert_sha):
        out.append("certificate: sha256 differs from the seal")
    cert_problems = pg.certificate_problems(root / CERTIFICATE, root)
    if cert_problems:
        out.append(f"certificate: {cert_problems}")
    # 4・5. gate と models.json
    info, gate, why = _gate_info(root)
    gate_sha = _sha_file(root / GATE)
    if not _same(manifest.get("gate_sha256"), gate_sha):
        out.append("gate: sha256 differs from the seal")
    if gate_sha != GATE_PILOT_SHA256:
        out.append("gate: differs from the pilot gate of commit 0ff364e")
    if not _same(manifest.get("models_json_sha256"), _sha_file(root / MODELS_JSON)):
        out.append("models.json: sha256 differs from the seal")
    if info is None or gate is None:
        out.append(why)
    else:
        if not _same(gate["inputs"].get("certificate_sha256"), cert_sha):
            out.append("certificate: differs from the one the pilot gate recorded")
        if manifest.get("R") != info.r_main or manifest.get("entrants") != list(
            info.entrants
        ):
            out.append("gate: R or entrants differ from the seal")
        # 6. fixture の差 (本走の割付・gate の R の上の再計算と byte 一致、BL-A の違反なし)
        fx_bytes = (
            (root / FIXTURE_MAIN).read_bytes()
            if (root / FIXTURE_MAIN).is_file()
            else None
        )
        if not _same(
            manifest.get("fixture_diffs_main_sha256"),
            None if fx_bytes is None else sha256_bytes(fx_bytes),
        ):
            out.append("fixture_diffs_main: sha256 differs from the seal")
        want = fixture_text(info.r_main)
        if fx_bytes != want.encode("utf-8"):
            out.append("fixture_diffs_main: differs from the recomputation")
        fx = json.loads(want)
        if fx["bl_a_violations"]:
            out.append("fixture_diffs_main: BL-A violations")
        if manifest.get("n_pairs_over_delta_min") != len(fx["pairs_over_delta_min"]):
            out.append("fixture_diffs_main: the number of pairs differs from the seal")
        # 8. 送信前の照合 (計算し直して空)
        pre = main_preflight(root, info.r_main, info.entrants)
        if pre or manifest.get("preflight") != []:
            out.append(f"preflight: {pre or manifest.get('preflight')}")
    # 10. 外の module (封印の記録と一致)
    ext = manifest.get("external_sha256")
    if not isinstance(ext, dict) or sorted(ext) != external_modules(root):
        out.append("external modules: the set differs from the import closure")
    else:
        out.extend(
            f"external modules: {rel} differs from the record"
            for rel, sha in sorted(ext.items())
            if not _same(sha, _sha_file(root / rel))
        )
    # 7. 見取り図 (記録は certify した stats で再計算した出力の sha)
    if not _same(manifest.get("sketch_sha256"), _sha_file(root / man.SKETCH)):
        out.append("sketch: sha256 differs from the recomputed one in the seal")
    return out


def recompute_sketch(root: Path) -> str:
    """見取り図を certify した stats module で再計算し、byte 一致なら出力の sha を返す (重い).

    封印の ``sketch_sha256`` は書いた時のこの観測値。verify は現物の sha と比べるだけで再計算しない
    (sketch.json は第 1 段の封印でも束ねられ、第 1 段の照合がその sha を毎回見る)。
    """
    from scripts import benchmark_stage3_sim as sim  # noqa: PLC0415

    committed = (root / man.SKETCH).read_bytes()
    n_sims = int(json.loads(committed.decode("utf-8"))["params"]["n_sims"])
    again = sim.dumps(sim.sketch(n_sims, workers=8)).encode("utf-8")
    if again != committed:
        raise ManifestMainError(["sketch: recomputation differs from sketch.json"])
    return sha256_bytes(again)


def main_run_dirs(root: Path) -> list[str]:
    """実験 dir の下の本走の記録の dir (driver の ``<run-dir>/main``、--run-dir の場所を問わない)."""
    base = root / EXP
    return sorted(
        p.relative_to(root).as_posix() for p in base.rglob("main") if p.is_dir()
    )


def write_manifest(root: Path) -> dict[str, Any]:
    """条件がそろったときだけ manifest_main.json を排他的に作る.

    見取り図の再計算 (``recompute_sketch``) を省く引数は持たない (Codex MEDIUM-3。test は module の関数を差し替える)。
    """
    pre: list[str] = []
    try:
        text = (root / man.PREREG).read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestMainError([f"prereg: unreadable ({exc})"]) from exc
    if man.status_line(text) != STATUS_MAIN:
        pre.append("prereg: status is not FROZEN")
    if main_run_dirs(root):
        pre.append(
            f"a main-run directory exists {main_run_dirs(root)} "
            "(the seal must precede the main run)"
        )
    if (root / MANIFEST_MAIN).exists():
        pre.append("manifest_main.json exists (refusing to overwrite)")
    pre += external_seal_problems(root)
    if pre:
        raise ManifestMainError(pre)
    body = build(root, sketch_sha256=recompute_sketch(root))
    errs = violations(root, body)
    # 再計算 (約 8 分) の間に本走の記録が現れていないか、書く直前にもう一度見る (Codex MEDIUM-4)
    if main_run_dirs(root):
        errs.append(f"a main-run directory appeared {main_run_dirs(root)}")
    if errs:
        raise ManifestMainError(errs)
    text_out = json.dumps(body, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    with (root / MANIFEST_MAIN).open("xb") as fh:
        fh.write(text_out.encode("utf-8"))
    return body


def verify(root: Path) -> list[str]:
    path = root / MANIFEST_MAIN
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"manifest_main.json: unreadable ({type(exc).__name__})"]
    return violations(root, manifest)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--verify", action="store_true")
    args = ap.parse_args(argv)
    if args.write:
        try:
            write_manifest(_REPO_ROOT)
        except ManifestMainError as exc:
            errs = exc.problems
        else:
            errs = verify(_REPO_ROOT)
    else:
        errs = verify(_REPO_ROOT)
    for e in errs:
        print(f"VIOLATION: {e}")  # noqa: T201
    if errs:
        return 1
    print(OK_LINE if args.verify else "MANIFEST WRITTEN (stage main)")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
