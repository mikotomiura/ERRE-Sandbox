# 判別性 gate 段 3-2 — 第 2 段 (本走) の凍結の記録 (prereg §J・§L)

- 日付: 2026-12-07
- prereg は status 行しか変えられないので (第 1 段の封印)、§L の「状態」の列を第 2 段の時点で埋めた表はここに書く。
  本 file は `manifest_main.json` に pin しない記録 (判定に使わない)。
- 第 2 段の封印 = `manifest_main.json` (`scripts/benchmark_stage3_freeze.py --write` が書き、`--verify` と
  `run.sh main-verify` が照合する。scorer は判定の前に封印の 4 key と証明書を照合する)。
- **本 file・第 2 段の凍結は GPU・本走・driver の実行を authorize しない** (本走は別の user 裁定)。

## §J の条件

| 条件 | 中身 | 根拠 |
|---|---|---|
| pilot が GO | **GO** (R 204・K 30・入場 6 モデル・n_sims 2000、2 回計算して byte 一致) | `results/pilot/gate.json` (PR #172、sha `d5337707…`) |
| certification が全 KILLED・meta-test 成立 (stats を含む) | 130/130 KILLED・meta-test ok (PR #171)。§J の witness はすべて含まれる: BL-A 組ごと (c01・c03)・BL-B `row_day` (p06)・DM-3 の seed 共有・送信前の `all_violations` と `check_allocation_sealed` | `experiments/20261130-benchmark-stage3-driver/results/driver_mutation.json` (sha `0f13555f…` = gate.json の記録と同一) |
| 見取り図を certify した stats で再計算し byte 一致 | `benchmark_stage3_manifest --verify --stage pilot --recompute-sketch` → `MANIFEST OK (stage pilot)`。封印の `sketch_sha256` は再計算の出力の sha | 本 file・`manifest_main.json` |
| fixture の差の再計算と claim の併記の規則 | `results/fixture_diffs_main.json` を本走の割付 (r [474, 678)・2,448 単位) と R 204 の上で計算。陽性対照を除く登録方策の対で \|ΔP\| > Δ_min (0.10) は **237 対** (位置の方策 3 つを加えると 300)。BL-A の違反 0。(1) で名指した対の claim には、これらの対の名を常に併記する | `results/fixture_diffs_main.json` |
| 送信前の照合で `check_allocation_sealed` を通す | 本走の plan (`main_plan(204, 入場 6)`) の `preflight` = 違反 0 (割付・`all_violations`・DM-3・BL-B・decode)。封印の `preflight` に記録、`--verify` が計算し直す | `manifest_main.json` |
| 計測台の gate 6 点の表 | 下の表 | 本 file |
| review で HIGH 0 | 本タスクの実装: code-reviewer (Opus) r1 HIGH 1 と Codex (gpt-6.2-astra/xhigh) 1 回 HIGH 2 → 全て反映 → code-reviewer r2 で HIGH 0・MEDIUM 0。prereg の第 1 段は Codex r1 + Claude reviewer (§N) | `.steering/20261207-benchmark-stage3-freeze/` (decisions DZ-6・DZ-7、`codex-review.md`) |
| user の ratify | 第 2 段 FROZEN への status 行の変更 | user 裁定 (AskUserQuestion) |
| `manifest_main.json` が第 1 段の封印を照合 | 第 1 段の `manifest.json` の sha が凍結の commit 69de10d の版 (`43c3c090…`) と一致し、第 1 段の照合の違反が status 行とその全体 sha の 2 件ちょうど (status 行を正規化した本文と 22 ファイルは不変) | `scripts/benchmark_stage3_freeze.py` |

## fixture の差 (本走の割付・R 204 の上の登録方策の P)

| P の水準 | 方策の数 | 方策 (先頭 5) |
|---|---|---|
| −1.0000 | 4 | majority_tag_first3, match_first, same_tag_as_first_row, tag_length[first] |
| +0.0000 | 13 | bigger_digit_if_later[first], digit_is_1, digit_is_2, digit_max, digit_min ほか |
| +0.0041 | 1 | label_position |
| +0.0116 | 2 | first_row, most_frequent[first] |
| +0.0178 | 2 | last_row, most_frequent[last] |
| +0.1701 | 1 | neighbor_copy |
| +0.5000 | 1 | bigger_digit_if_later[third] |
| +1.0000 | 5 | digit_plus_position, match_last, minority_tag_tail5, same_tag_as_last_row, tag_length[last] |

位置の方策: earlier_probe_row −1.0・last_record_row +0.0178・later_probe_row +1.0。
第 1 段の点検 (段 3-0 の r [900, 924) の上、§I.3) と同じく、対の数は 237 / 300。

## §L 計測台の hard gate 6 点 (状態 = 第 2 段の凍結の時点)

| gate | 本登録での中身 | 成り立たないときの扱い | 状態 (第 2 段) |
|---|---|---|---|
| 0 閉じた chain の登録 | §0 | 重なりを分離できなければ凍結しない | 済 (第 1 段) |
| 1 certification | renderer・driver・scorer・pilot gate・stats の変異試験 | 全 KILLED でなければ凍結しない | 済。130/130 KILLED (PR #171)。第 2 段の封印の module は証明書の外で、手の変異 18/18 KILLED |
| 2 前提の監査 | 並びの差し替えが Ω の表示位置・札・行数を変えない・8 セルの対応・単位の独立・parse | 揃え・逆揃えのどちらかが崩れたら止める | 済。本走の r の列 (R 204) の上で `all_violations` 0・DM-3・BL-B・割付の照合が違反 0 (`preflight`) |
| 3 雑音の根拠 + spike-in の OC | §G | OC が示せなければ STOP_POWER | 済。pilot gate = GO (rule `power_and_negative`、R 204 で (1) と (2) の OC に合格) |
| 4 形の見取り図 + 枝ごとの size | §I | size を守れない枝があれば凍結しない | 済。第 1 段で door-close でない・size 合格、第 2 段で certify した stats の再計算が byte 一致 |
| 5 bridge + Codex | §M・§I.3・§J・Codex review | HIGH が残る間は凍結しない | 済。fixture の差は 237 対 (claim に併記)、review は上の表のとおり HIGH 0 |

## 持ち越し

- CR-7 (driver の読み手は invalid_meta の区切りを driver の申告のまま受ける): 持ち越し。driver の変更は再 certify を要する。
  invalid_meta のモデルは入場から外れるだけで、判定の向きに影響しない (`.steering/20261130-benchmark-stage3-driver/blockers.md`)。
- 封印された test 2 件への環境側の対処 (`tests/conftest.py`、封印の外): 第 1 段の `test_committed_manifest_verifies` は FROZEN かつ封印ありのときだけ deselect (user 裁定)。
  証明書が束ねる `test_cli.py::test_scorer_main_write_fixtures_and_verdict` は、scorer の封印の既定の path を tmp の存在しない path に向けて元の意図のまま走らせる (Codex HIGH-2)。
- 本走は `--run-dir` を `experiments/20261130-benchmark-stage3-main/results` に固定して起動する (封印の書き手はこの dir の下の `main` しか見ない、r2 LOW-2)。
- 第 1 段の `run.sh verify` (`--stage pilot`) は FROZEN の後は status 行で落ちる (設計どおり)。第 2 段の照合は `run.sh main-verify`。
