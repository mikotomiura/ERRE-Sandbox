# 入力

読むだけ。書き換えない。sha256 は `scripts/paper04_revision_posthoc.py` の `INPUT_SHA256` に固定 (違えば exit 2)。

- 前例 `experiments/20261208-benchmark-stage3-3-sensitivity/` と同じ 29 本 (段 2・段 3-2 の本走の records・segments・verdict・models.json)。
- 段 2 の `results/fixture_diffs_main.json` (実験 1 の方策の族と方策の C)。
- 段 3-2 の `results/fixture_diffs.json` (実験 2 の 237 対・位置の方策を加えた 300 対・方策の P)。
- 照合 (1 つでも崩れれば結果を書かない): Δ_min = 0.10 で凍結の判定関数を記録に当て直した結果が、段 2 の verdict の名指し・感度・
  replicate の下限 (v2・v3) と、段 3-2 の verdict の名指し・感度に一致すること。
