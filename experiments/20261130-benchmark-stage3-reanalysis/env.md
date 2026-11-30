# 実行環境

- Python 3.11、`uv.lock` で固定。追加依存なし (numpy のみ)。実モデル・GPU は使わない (段 3-1 は CPU だけ)。
- マシン: G-GEAR (Windows native、Git Bash から run.sh)。
- 入力: 段 2 本走の記録 (`experiments/20261126-benchmark-stage2-discriminability/results/`)。sha256 は rules.md §1。
- 集計: `bash experiments/20261130-benchmark-stage3-reanalysis/run.sh run` (2 回計算して byte 一致 → `results/stage3_1.json`。既にあれば上書きを拒否)。
  照合だけなら `run.sh verify`。
