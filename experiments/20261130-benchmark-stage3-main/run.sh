#!/usr/bin/env bash
# 判別性 gate 段 3-2 — 見取り図 (CPU) と第 1 段の封印の照合。GPU は使わない。
# 使い方: bash experiments/20261130-benchmark-stage3-main/run.sh {sketch|verify}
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
  *) echo "usage: run.sh {sketch|verify}" >&2; exit 2 ;;
esac
