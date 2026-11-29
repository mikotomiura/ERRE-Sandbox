# 判別性 gate 段 3-0 — 揃え・逆揃えの renderer と、8 セルの対応・交絡版の点検

- 根拠: scoping ADR (`.steering/20261130-benchmark-stage3-scoping/design-final.md` §1・§3 段 3-0、FROZEN r3)。
- 認可: 2026-11-30 user 裁定 (段 3-0 だけ。段 3-1 の記録の層別・段 3-2 の GPU 本走は別の裁定)。
- CPU だけ。実モデル・GPU・段 2 の記録は使わない。凍結の O_time battery・fixture は import だけで、書き換えていない。
- 判定の順と閉じる条件 2 の操作的な定義は `.steering/20261130-benchmark-stage3-order/decisions.md` (DU-1・DM-1)。

## 判定 = PASS

`results/order_table.json` (`run.sh table` で 2 回計算して byte 一致)。r ∈ [900, 924) の 288 単位。
段 2 の O_time の r とは交わらない。段 3-2 の割付ではない。

ADR の閉じる条件は 2 つ (対応が崩れる・残差の方策が並びと結び付き位置の方策と区別できない)。点検項目 (定理・交絡版の確認) が崩れた場合も止める (DM-1)。

| 判定の段 (上から順) | 結果 |
|---|---|
| 閉じる条件 1 と前提: r の範囲・書式 (system・件数・12 行・probe の一字一句)・定理 1・2 の移し (札の欄だけを伏せた比較)・セル (必須 8 と採点の 12)・安定分割・Context と表示の一致・w の表示位置の均衡・陽性対照の実装 | 違反 0 |
| 点検: 登録 29 方策・位置の方策 3 つで、単位ごとの T = 0 | 全単位で 0 (test は `== 0.0`、表は 12 桁に丸めて 0) |
| 点検: 交絡版の確認 (揃えでは probe の部屋の後ろの行 = 新しい日の規則) | 違反 0。`later_probe_row`: C_al = 1・C_anti = −1・C_rand = 0・P = 1 |
| 閉じる条件 2 (DU-1): 残差の方策の並びへの依存が位置の成分だけで説明できるか | 説明できる。札だけを読む対照は全単位で P = 0。`newer_in_asc_only` は全セルで、asc では `follow_newer`、ago では `earlier_probe_row` と得点が一致 (P = −0.5 は ago の位置の成分から来る)。**ただし、凍結の対照に対しては定義上成り立つ** (下の「読み方と限界」) |

## 定理 (単位ごとの T = 0) と、その範囲

- 前提 (検査で確かめたもの): 単位の 8 セルについて、
  - (揃え, a, e) と (逆揃え, 反対の arm, e) の messages は、凍結の書式で、各行の札の数字の欄だけが違う (`check_transfer1`)。
  - (揃え, a, e) と (逆揃え, 反対の arm, 反対の書き方) の messages は、各行の札の後ろの語の欄だけが違う (`check_transfer2`)。
  - 反対の arm では、新しい日の行動 (w) と古い日の行動 (foil) が入れ替わる (凍結の `pointed`)。
- 証明: 札の数字を見ない、決定的な方策 f を考える。対応する 2 セルで f が見るものは同じなので、同じ選択を返す。
  その選択が w なら片方で +1・もう片方で −1、foil なら逆、それ以外 (第 3 の選択・⊥) ならどちらも 0。
  したがって 4 組の和は 0 で、T = (C_al + C_anti) / 2 は単位ごとに 0。後ろの語を見ない方策も、定理 2 の移しで同じ。
- 範囲外 (T = 0 を保証しない方策):
  - 札の数字と後ろの語の両方を読む方策 (例: 陽性対照 `follow_newer`。T = 1)。これが測りたい成分である。
  - 共有 seed の下でも非決定的に応答する方策 (期待値の主張にとどまる)。seed の共有は段 3-2 の driver で扱う (DM-2)。
- P = (C_al − C_anti) / 2 は 0 とは限らない。位置の方策は P = ±1、登録方策の多く (例: `match_first`・`same_tag_as_first_row` は −1、`match_last` は +1) も P ≠ 0。
  段 2 では対で 0 だった位置の方策が、揃え・逆揃えでは P に現れる。設計どおりで、T は 0 のまま。

## 読み方と限界

- 札だけを読む陽性対照の値 (全セルで ±1) は、renderer が札を保つことの**実装の検査**であって、経験的な発見ではない。
- 閉じる条件 2 (`check_residual`) も、凍結の対照に対しては**定義上成り立つ** (code-reviewer の反映確認 HIGH)。
  - 札だけを読む対照の P = 0 は、先に当てる `check_controls` (全セルで ±1) から従う。
  - 凍結の `newer_in_asc_only` は、asc では `follow_newer`、ago では条件の合う最初の行を返す関数で、後者は `earlier_probe_row` と同じ選び方である。
  - したがって CLOSE に届くのは、方策がこれらと違うときだけで、renderer の誤りでは届かない (renderer の誤りは閉じる条件 1 と前提の検査で止まる)。
  - 段 3-0 の PASS は「残差の方策が並びと結び付かないことを経験的に示した」ではない。
    「この renderer の上で、登録した残差の方策の並びへの依存が、作りどおり位置の成分だけに分かれる」までである。
    モデルの出力について P がどう分かれるかは、段 3-2 が測る問い (ADR §1) である。
- `last_record_row` (記録全体の末尾の行) は probe の部屋の後ろの行とは別物で、P = 1/144。交絡版の確認は probe の部屋の行に限る (scoping の Codex HIGH-2)。
- 負例は検査関数を使わずに作った: scoping の Codex HIGH-2 の反例 (日ごとに別の部屋順)・ブロックの交換を外したもの・
  実装の Codex r1 HIGH-1〜4 の反例 (system に札の形の文字列・採点の経路だけのセルの欠け・r 1 つの日程・ブロックの先頭 2 行の交換)。
- `check_cells` の期待のセルの集合は、凍結の `FAMILIES`・`ENCODINGS` から作る。検査が捕まえるのは `unit_cells` の誤りまでで、凍結の定数自体の誤りは O_time の凍結の manifest が担う。
- 表の値は、この r の範囲の上での方策の得点である。モデルの得点ではない (段 3-0 はモデルを呼ばない)。

## certification

- `results/order_mutation.json`: 変異 77 / 77 KILLED・meta-test 2 件が期待どおり落ちた・原状復帰。
  harness = `scripts/benchmark_stage3_order_mutation_check.py` (段 2 の harness の枠組みを写した)。
  証明書には対象・witness の test・凍結の依存ファイル (`o_time_probe_battery.py`・`o_time_probe_fixtures.py`・`tests/conftest.py`) の sha256 を残す。
- review: Codex r1 (Revise、HIGH 4) と code-reviewer (Opus、HIGH 2) をすべて反映した (`.steering/20261130-benchmark-stage3-order/codex-review.md`・decisions.md)。

## 次

- 段 3-1 (段 2 本走の O_time の記録の層別、CPU・探索用) を起こすかは、別の user 裁定。
  起こす場合は、二次利用の許可と、見る前に固定するもの (records の sha256・層の規則・P_rand・Δ_P・進む規則・停止文) を先に起票する (ADR §3 段 3-1)。
