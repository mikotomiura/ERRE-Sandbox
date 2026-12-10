# 実行環境

- Python 3.11、`uv.lock` で固定。追加依存なし (numpy のみ)。実モデル・GPU は使わない。
- マシン: G-GEAR (Windows native、Git Bash から run.sh)。1 回の計算は数秒。
- 集計: `bash experiments/20261211-paper04-revision-posthoc/run.sh run` (2 回計算して byte 一致 → `results/posthoc.json`。既にあれば上書きを拒否)。
  照合だけなら `run.sh verify`。
