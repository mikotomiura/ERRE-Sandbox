# 実行環境

- Python 3.11、`uv.lock` で固定。追加依存なし (numpy のみ)。実モデル・GPU は使わない (CPU の再計算だけ)。
- マシン: G-GEAR (Windows native、Git Bash から run.sh)。1 回の計算は約 6 秒。
- 集計: `bash experiments/20261208-benchmark-stage3-3-sensitivity/run.sh run` (2 回計算して byte 一致 → `results/sensitivity.json`。既にあれば上書きを拒否)。
  照合だけなら `run.sh verify`。
