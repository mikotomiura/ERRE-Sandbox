# 入力

読むだけ。書き換えない。sha256 は `scripts/benchmark_stage3_3_sensitivity.py` の `INPUT_SHA256` に固定 (違えば exit 2)。

- 段 2 本走 (`experiments/20261126-benchmark-stage2-discriminability/results/`): `models.json`・`main/segments.json`・`main/verdict.json`・
  `main/{v2,v3,O_time}/<モデル>/attempt-1/records.jsonl` (18 本)。records の sha は段 2 の `verdict.json` の `inputs.segments` と同じ値。
- 段 3-2 本走 (`experiments/20261130-benchmark-stage3-main/results/`): `main/segments.json`・`verdict.json`・`main/O_time/<モデル>/attempt-1/records.jsonl` (6 本)。
- 再計算が同じものを読んだ照合: 段 2 は全 15 対の estimate・名指しの下限・各モデルの q と r・v2/v3 の replicate 下限、
  段 3-2 は各モデルの C_al・C_anti・T・P と両側区間・名指しの対の下限を verdict.json と比べる (絶対誤差 1e-9)。
