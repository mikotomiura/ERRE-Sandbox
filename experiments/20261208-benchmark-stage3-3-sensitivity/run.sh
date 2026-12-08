#!/usr/bin/env bash
# 判別性 gate 段 3-3 — 段 2・段 3-2 本走の記録から、解析単位の感度と内訳を再計算する (CPU・記述)。2 回計算して byte 一致。
# 入力の sha256 は script の INPUT_SHA256 に固定。違えば、または verdict.json との照合が崩れれば exit 2 で結果を書かない。
# 使い方: bash experiments/20261208-benchmark-stage3-3-sensitivity/run.sh {run|verify}
set -euo pipefail
cd "$(dirname "$0")/../.."
D=experiments/20261208-benchmark-stage3-3-sensitivity
OUT="$D/results/sensitivity.json"
export PYTHONDONTWRITEBYTECODE=1
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
once() { uv run python -m scripts.benchmark_stage3_3_sensitivity --out "$1"; }
case "${1:-verify}" in
  run)
    if [ -e "$OUT" ]; then echo "refusing to overwrite $OUT" >&2; exit 2; fi
    mkdir -p "$D/results"
    once "$T/a.json"; once "$T/b.json"
    cmp "$T/a.json" "$T/b.json" || { echo "NOT REPRODUCIBLE" >&2; exit 2; }
    ( set -C; cat "$T/a.json" > "$OUT" )
    echo "REPRODUCED (byte-identical) -> $OUT"
    ;;
  verify)
    once "$T/a.json"
    cmp "$T/a.json" "$OUT" || { echo "DIFFERS from $OUT" >&2; exit 2; }
    echo "VERIFY OK (matches $OUT)"
    ;;
  *) echo "usage: run.sh {run|verify}" >&2; exit 2 ;;
esac
