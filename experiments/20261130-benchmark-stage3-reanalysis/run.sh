#!/usr/bin/env bash
# 判別性 gate 段 3-1 — 段 2 本走の O_time の記録の層別 (CPU・探索用)。2 回計算して byte 一致を確かめる。
# 規則 = rules.md (FROZEN)。script は rules.md の sha256 が一致し、凍結の path が HEAD と同じでなければ記録を読まない。
# 使い方: bash experiments/20261130-benchmark-stage3-reanalysis/run.sh {run|verify}
# 終了コード: 0 = 再現一致かつ判定が PROCEED / CLOSE、3 = 判定が STOP、2 = 計算の失敗・再現が崩れた・使い方・上書きの拒否。
set -euo pipefail
cd "$(dirname "$0")/../.."
D=experiments/20261130-benchmark-stage3-reanalysis
OUT="$D/results/stage3_1.json"
export PYTHONDONTWRITEBYTECODE=1
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

once() {  # $1 = 出力先。判定の終了コード (0 / 3) を返す。それ以外 (例外など) は計算の失敗
  local rc=0
  uv run python -m scripts.benchmark_stage3_reanalysis --out "$1" || rc=$?
  if { [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; } || [ ! -s "$1" ]; then echo "computation failed (exit $rc)" >&2; exit 2; fi
  return "$rc"
}

case "${1:-verify}" in
  run)
    if [ -e "$OUT" ]; then echo "refusing to overwrite $OUT" >&2; exit 2; fi
    mkdir -p "$D/results"
    rc_a=0; once "$T/a.json" || rc_a=$?
    rc_b=0; once "$T/b.json" || rc_b=$?
    cmp "$T/a.json" "$T/b.json" || { echo "NOT REPRODUCIBLE" >&2; exit 2; }
    [ "$rc_a" -eq "$rc_b" ] || { echo "exit codes differ" >&2; exit 2; }
    ( set -C; cat "$T/a.json" > "$OUT" )  # 排他的作成 (noclobber)
    echo "REPRODUCED (byte-identical) -> $OUT"
    [ "$rc_a" -eq 0 ] && echo "VERDICT: PROCEED or CLOSE (see JSON)" || echo "VERDICT: STOP (see JSON)"
    exit "$rc_a"
    ;;
  verify)
    rc=0; once "$T/a.json" || rc=$?
    cmp "$T/a.json" "$OUT" || { echo "DIFFERS from $OUT" >&2; exit 2; }
    echo "VERIFY OK (matches $OUT)"
    exit "$rc"
    ;;
  *) echo "usage: run.sh {run|verify}" >&2; exit 2 ;;
esac
