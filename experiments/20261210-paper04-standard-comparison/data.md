# 入力

読むだけ。書き換えない。sha256 は `scripts/paper04_standard_comparison.py` の `INPUT_SHA256` に固定 (違えば exit 2)。

- 前例 `experiments/20261208-benchmark-stage3-3-sensitivity/` と同じ 29 本 (段 2 本走の records 18 本・models.json・segments.json・
  verdict.json、段 3-2 本走の records 6 本・segments.json・verdict.json)。
- 段 2 の `results/fixture_diffs_main.json` (方策対の検査の出所。sha は段 2 の verdict.json の `inputs.fixture_diffs_main_sha256` と同じ)。
- 照合 (1 つでも崩れれば結果を書かない): 段 2 は全 15 対の estimate・両向きの下限・split-half の両半分、梯子の段 Ld = verdict の名指し
  (向きまで)、各 task で集中が検出されていないこと、2Δacc = ΔC + Δq の恒等式。段 3-2 は各モデルの C_al・C_anti・T・P と P の単位値。
