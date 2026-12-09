# 実行環境

- Python 3.11、`uv.lock` で固定。追加依存なし (numpy のみ。t 分布の p は有限和で自前に計算し scipy を使わない)。実モデル・GPU は使わない。
- マシン: G-GEAR (Windows native、Git Bash から run.sh)。1 回の計算は約 7 秒。
- 集計: `bash experiments/20261210-paper04-standard-comparison/run.sh run` (2 回計算して byte 一致 → `results/comparison.json`。既にあれば上書きを拒否)。
  照合だけなら `run.sh verify`。
