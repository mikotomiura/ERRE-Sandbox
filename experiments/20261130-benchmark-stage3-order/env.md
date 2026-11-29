# 実行環境

- Python 3.11、`uv.lock` で固定。追加依存なし (numpy のみ)。実モデル・GPU・記録は使わない (段 3-0 は CPU だけ)。
- マシン: G-GEAR (Windows native)。
- 得点表: `bash experiments/20261130-benchmark-stage3-order/run.sh table` (2 回計算して byte 一致 → `results/order_table.json`)。
  照合だけなら `run.sh verify`。
- 変異試験: `uv run python scripts/benchmark_stage3_order_mutation_check.py --workers 4 --out experiments/20261130-benchmark-stage3-order/results/order_mutation.json`。
