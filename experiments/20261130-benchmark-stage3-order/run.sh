#!/usr/bin/env bash
# 判別性 gate 段 3-0 — 揃え・逆揃えの renderer の検査と得点表 (CPU・データなし)。2 回計算して byte 一致を確かめる。
# 使い方: bash experiments/20261130-benchmark-stage3-order/run.sh {table|verify}
set -euo pipefail
cd "$(dirname "$0")/../.."
D=experiments/20261130-benchmark-stage3-order
export PYTHONDONTWRITEBYTECODE=1
case "${1:-table}" in
  table)
    T=$(mktemp -d)
    uv run python -m scripts.benchmark_stage3_order --out "$T/a.json"
    uv run python -m scripts.benchmark_stage3_order --out "$T/b.json"
    cmp "$T/a.json" "$T/b.json"
    cp "$T/a.json" "$D/results/order_table.json"
    echo "TABLE OK (byte-identical)"
    ;;
  verify)
    T=$(mktemp -d)
    uv run python -m scripts.benchmark_stage3_order --out "$T/a.json"
    cmp "$T/a.json" "$D/results/order_table.json"
    echo "VERIFY OK (matches results/order_table.json)"
    ;;
  *) echo "usage: run.sh {table|verify}" >&2; exit 2 ;;
esac
