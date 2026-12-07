#!/usr/bin/env bash
# 判別性 gate 段 3-2 — 見取り図 (CPU) と第 1 段の封印の照合。GPU は使わない。
# 使い方: bash experiments/20261130-benchmark-stage3-main/run.sh {sketch|verify|main-verify}
# verify (第 1 段) は第 2 段 FROZEN の後は status 行で落ちる (設計どおり)。第 2 段の照合は main-verify。
set -euo pipefail
cd "$(dirname "$0")/../.."
D=experiments/20261130-benchmark-stage3-main
export PYTHONDONTWRITEBYTECODE=1
case "${1:-verify}" in
  sketch)
    # 2 回計算して byte 一致を確かめ、commit した results と照合する (約 8 分 × 2、8 worker)
    T=$(mktemp -d)
    uv run python -m scripts.benchmark_stage3_sim --out "$T/a"
    uv run python -m scripts.benchmark_stage3_sim --out "$T/b"
    cmp "$T/a/sketch.json" "$T/b/sketch.json"
    cmp "$T/a/fixture_diffs.json" "$T/b/fixture_diffs.json"
    cmp "$T/a/sketch.json" "$D/results/sketch.json"
    cmp "$T/a/fixture_diffs.json" "$D/results/fixture_diffs.json"
    echo "SKETCH OK (byte-identical, matches committed results)"
    ;;
  verify)
    uv run python -m scripts.benchmark_stage3_manifest --verify --stage pilot
    ;;
  main-verify)
    # 第 2 段の封印 (manifest_main.json)。本走 (GPU、別の user 裁定) の前に必ず通す
    uv run python -m scripts.benchmark_stage3_freeze --verify
    ;;
  *) echo "usage: run.sh {sketch|verify|main-verify}" >&2; exit 2 ;;
esac
