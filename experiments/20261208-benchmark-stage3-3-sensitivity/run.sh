#!/usr/bin/env bash
# 判別性 gate 段 3-3 — 段 2・段 3-2 本走の記録から、解析単位の感度と内訳を再計算する (CPU・記述)。2 回計算して byte 一致。
# 入力の sha256 は script の INPUT_SHA256 に固定。違えば、または verdict.json との照合が崩れれば exit 2 で結果を書かない。
# 使い方: bash experiments/20261208-benchmark-stage3-3-sensitivity/run.sh {run|verify|run-followup}
# run-followup = 追加の記述 (q/r の寄与の分解・replicate の内の相関と SD、user 裁定 DU-7) を results/followup.json に。verify は両方を照合する。
set -euo pipefail
cd "$(dirname "$0")/../.."
D=experiments/20261208-benchmark-stage3-3-sensitivity
OUT="$D/results/sensitivity.json"
OUT2="$D/results/followup.json"
export PYTHONDONTWRITEBYTECODE=1
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
once() { uv run python -m scripts.benchmark_stage3_3_sensitivity --out "$1"; }
once2() { uv run python -m scripts.benchmark_stage3_3_followup --out "$1"; }
case "${1:-verify}" in
  run)
    if [ -e "$OUT" ]; then echo "refusing to overwrite $OUT" >&2; exit 2; fi
    mkdir -p "$D/results"
    once "$T/a.json"; once "$T/b.json"
    cmp "$T/a.json" "$T/b.json" || { echo "NOT REPRODUCIBLE" >&2; exit 2; }
    ( set -C; cat "$T/a.json" > "$OUT" )
    echo "REPRODUCED (byte-identical) -> $OUT"
    ;;
  run-followup)
    if [ -e "$OUT2" ]; then echo "refusing to overwrite $OUT2" >&2; exit 2; fi
    once2 "$T/c.json"; once2 "$T/d.json"
    cmp "$T/c.json" "$T/d.json" || { echo "NOT REPRODUCIBLE" >&2; exit 2; }
    ( set -C; cat "$T/c.json" > "$OUT2" )
    echo "REPRODUCED (byte-identical) -> $OUT2"
    ;;
  verify)
    once "$T/a.json"
    cmp "$T/a.json" "$OUT" || { echo "DIFFERS from $OUT" >&2; exit 2; }
    echo "VERIFY OK (matches $OUT)"
    if [ -e "$OUT2" ]; then
      once2 "$T/c.json"
      cmp "$T/c.json" "$OUT2" || { echo "DIFFERS from $OUT2" >&2; exit 2; }
      echo "VERIFY OK (matches $OUT2)"
    fi
    ;;
  *) echo "usage: run.sh {run|verify|run-followup}" >&2; exit 2 ;;
esac
