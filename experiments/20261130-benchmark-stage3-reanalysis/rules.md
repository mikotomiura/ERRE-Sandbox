# 段 3-1 の読み方の規則 — 段 2 本走の O_time の記録の層別 (判別性 gate・CPU・探索用)

- status: **FROZEN r1** (2026-11-30。集計の前に凍結。Codex r1 = Revise の HIGH 3・MEDIUM 4・LOW 2 を反映した版)
  - r1 の時点で、層別の集計 (層ごとの C・P_rand・q・r) は実行も表示もしていない。Codex も記録を開いていない (codex-raw.log)。
  - 凍結後に変えるときは r2 として版を上げ、変えた時点で集計を実行していたかを明記する。
- 上位: `.steering/20261130-benchmark-stage3-scoping/design-final.md` (FROZEN r3) の §1・§2.1・§3 段 3-1・§8
- 認可: 2026-11-30 user 裁定 DU-2 (段 3-1 を起こすこと、段 2 本走の記録をこの探索に二次利用すること)。段 3-2 の認可ではない。
- 実装: `scripts/benchmark_stage3_reanalysis.py`。定数はこの文書の写しで、食い違えばこの文書が正しい。
  script はこの文書の sha256 を定数に持ち、一致しなければ記録を読まない。
- 起票: `.steering/20261130-benchmark-stage3-reanalysis/` (DU-1 = Δ_P、DU-2 = v3 を省く、DU-3 = review の構成、DM-* = main の判断)

## 0. 用途の限定と、既知・未知

- 探索だけに使う。段 2 の verdict を再判定しない。書き換えない。段 3-2 の確認データにしない
  (段 3-2 は seed の namespace と割付を分けた新しい記録で判定する)。
- 既知の値 (この規則を作る前から知っていた): 段 2 の `verdict.json` の O_time の各モデルの C (乱順・対の上)・区間・q・r・arm 別の 6 分類・書き方別の 6 分類・⊥ の数。
- 未知の値 (この規則で初めて計算する): 単位ごとの「後ろ」「前」の層の得点 (C_後ろ・C_前)・P_rand・層別の q・r・6 分類・モデル対の P_rand の差。
  - arm 別の 6 分類が既知でも、層は単位ごとに arm を入れ替える (同じ arm が単位によって後ろにも前にもなる) ので、層別の値は既知の値から決まらない。
- 既知の値から見込まれていた枝: 段 2 の verdict で O_time の 6 モデルはすべて報告集合に入り (除外 0)、記録の違反は無かった。
  STOP_INPUT の枝に当たらないことは、照合を通す前から見込まれていた (見込みであって検査の代わりではない)。

## 1. 入力 (read-only。sha256 を実行時に照合し、不一致なら STOP_INPUT)

段 2 の dir = `experiments/20261126-benchmark-stage2-discriminability/results/`。

| key | path (段 2 の dir から) | sha256 |
|---|---|---|
| records gemma2:9b | main/O_time/gemma2_9b/attempt-1/records.jsonl | 470106fa92edd0343779126ea29ecde19e3fc9b2d674700b2ca8282fb4fc6ffd |
| records llama3.1:8b | main/O_time/llama3.1_8b/attempt-1/records.jsonl | 94af24798918c3237c17a0702c45a346f28788b2d86d07f65a842c7cda11985c |
| records qwen3:1.7b | main/O_time/qwen3_1.7b/attempt-1/records.jsonl | 1d440bf298a676096519cb8b6eb1bd734a2813476770fa5c038c2bf5b6fa3441 |
| records qwen3:14b | main/O_time/qwen3_14b/attempt-1/records.jsonl | 1ffa8d645cb78ef8e8e19d8fbab8af43848c3aa81f17debc6c514aee33aa6b35 |
| records qwen3:4b-q4_K_M | main/O_time/qwen3_4b-q4_K_M/attempt-1/records.jsonl | 3b012999b87131f346fb228125e348c86eed65d51e44b54c9a30524381bda1b8 |
| records qwen3:8b | main/O_time/qwen3_8b/attempt-1/records.jsonl | 7f2f98f8fd1b972d117ba69e438a13b8632f79881f09a1986b9bc532cc570509 |
| models.json | models.json | d4215ee25ca65b35b4e6b10f89afeb2c2fddce3b44d49497ccdc6fa1a9c6e236 |
| gate | pilot/gate.json | e83b8bdf84acdda31c7555a1b426e4a59e5d80f56e3daf6bc41ca506eedeeeac |
| segments | main/segments.json | a370013bc525f78e16251d435e40417f5dce767c41b197a2414b354550326081 |
| verdict | main/verdict.json | fed772f7260815867a4a8086b63f3f180d05674dce193d7ad30d93261e9eca5a |

- records の 6 本の sha256 は、段 2 の `verdict.json` の `inputs.segments` の値と一致する (起票時に確認)。実行時は verdict.json の sha の固定で間接に担保する (直接は比べない)。
- 読みは段 2 の読み手 `benchmark_stage2_records.read_run` の照合を写した `read_o_time` を通す (Codex r1 HIGH-1)。
  - メタデータ: segments.json の全体の順・全 segment が completed・各 segment の digest と呼び出し数・plan digest。
  - 記録本体を開くのは O_time の 6 segment だけ。段 2 の `_read_completed` (凍結の割付・seed・prompt の sha・key の重複と範囲と順・欠けたセル) を通し、
    採用した attempt が 1 で、その records の sha256 が上の表と一致することを確かめる。v2・v3 の records.jsonl は開かない。
  - r の数と入場モデルは `benchmark_stage2_scorer.read_gate` で gate.json から読む。
  - 照合の違反が 1 つでもあれば STOP_INPUT。
- verdict.json から読む欄は O_time の `report_set`・`excluded`・`r_list` だけ (得点の欄は読まない)。§2 と食い違えば STOP_INPUT。

## 2. 単位・r・モデル集合

- r ∈ [324, 462) (R = 138、段 2 の本走)。単位 = (r, 族, 部屋) = `benchmark_stage2_units.unit_ids("O_time", r_list)` の順。1,656 単位。
- 単位の 4 セル = (arm, 書き方) ∈ 族の 2 arm × {asc, ago} (`obat.unit_calls`)。4 セルは同じ decoding の seed を共有する (段 2 の割付)。
- モデル集合 = 段 2 の O_time の報告集合 6 本 (除外 0): qwen3:1.7b・qwen3:4b-q4_K_M・qwen3:8b・qwen3:14b・llama3.1:8b・gemma2:9b。

## 3. 層の規則 (ADR §2.1)

- 単位 (fi, i, r) と、族 fi の arm a について: 部屋 = `obat.ROOMS[i]`、(w, foil) = `obat.pointed(a, i)` (新しい日の行動・古い日の行動)。
- `obat.entry_order(fi, i, r)` の中で、slot (部屋, w) の添字が slot (部屋, foil) の添字より大きければ、arm a はその単位で「後ろ」(新しい行が後ろ)、小さければ「前」。
- 照合 (1 つでも崩れたら STOP_STRATUM。値は出さない):
  - (a) `obat.row_day(a, 部屋, w) == 2`、`obat.row_day(a, 部屋, foil) == 1`。
  - (b) 族の 2 arm は、各単位で、ちょうど 1 つが後ろ、1 つが前。
  - (c) 全単位・全 4 セルで、凍結の `obat.render_messages(a, 書き方, 単位)` の sha256 (`osc.messages_sha256`) が、各モデルの記録の `prompt_sha256` と一致する。
  - (d) その messages を段 3-0 の `benchmark_stage3_order.parse_messages` で分解し、表示した行のうち部屋の行の 2 行の label の順から読んだ層が、(a)〜(b) で entry_order から導いた層と一致する。
    (d) が独立に保証するのは「割付で指定した部屋の、w と foil の 2 label の表示順」まで。表示した probe がその部屋を問うことと、札の日は (c) の prompt の sha が担う (Codex r1 LOW-1)。

## 4. 量 (段 2 と同じ採点、全出力を分母)

- セルの分類は段 2 の `benchmark_stage2_units.category` (w / foil / other / oov / bot)。セルの値 = +1 (w)・−1 (foil)・0 (それ以外)。
- 単位の値: C_後ろ(u) = 後ろの arm の 2 書き方のセルの値の平均、C_前(u) = 前の arm の同じもの。u_P(u) = [C_後ろ(u) − C_前(u)] / 2 ∈ [−1, 1]。
- P_rand(m) = u_P の 1,656 単位の平均。C_後ろ(m)・C_前(m) も単位平均で併記する。恒等式 C_後ろ + C_前 = 2 × (段 2 の単位の値の平均) を検査する (崩れたら STOP_STRATUM)。
- 区間 (継ぐもの (b) = 段 2 prereg §D の、有界な単位差の betting 区間。再標本化ではない):
  - P_rand(m): `benchmark_stage2_stats.lower_bound`・`upper_bound` を [−1, 1] で、6 モデル同時の両側 95% (片側の水準 0.05 / 12)。
  - モデル対 (継ぐもの (a) = 単位の内の結合とモデル間の対応): d(u) = u_P(a, u) − u_P(b, u) ∈ [−2, 2]、同じ単位で対応させる。
    15 の非順序対の両方向 = 30 の順序対の同時下限 (片側の水準 0.05 / 30)。記述に使う。
  - 「乱順の中で実質同等」と書いてよいのは、30 の順序対すべてで「平均 ≤ −Δ_P」を `benchmark_stage2_stats.rejects_lower` が水準 0.05 / 30 で棄却するときだけ。
    丸めた下限との比較はしない (表示の丸めは JSON の値だけ。Codex r1 MEDIUM-1)。
- 併記 (記述): 層ごとの q・r (`benchmark_stage2_units.q_and_r`。q = 0 なら r は未定義)・層ごとの 6 分類 (段 2 の `CLASSES` = target・foil・other・oov・bot・missing。ok の segment では missing = 0)・
  split-half (`benchmark_stage2_stats.half_labels`) の P_rand・書き方ごとの P_rand。

## 5. 進む規則と判定の順

- Δ_P = 0.10 (DU-1。段 2 の Δ_min と同じ値。§1 の恒等式で Δ = P(a) − P(b) は得点差の変化そのものなので、段 3-2 の Δ_min の案と揃える)。記録を見て動かさない。
- W = max_m P̂_rand(m) − min_m P̂_rand(m) (6 モデルの点推定)。
- 判定 (上から順):
  1. STOP_INPUT: §1 の照合のどれかが崩れた。
  2. STOP_STRATUM: §3 の照合、または §4 の恒等式が崩れた。
  3. STOP_NAN: 6 モデルの点推定のどれか、または W が有限でない (点推定を個別に検査する。Python の max・min は NaN を拾わない。Codex r1 HIGH-3)。
  4. `PROCEED_TO_3_2_PREREG`: W > Δ_P。段 3-2 の事前登録を起こす候補 (起こすかと実行は、それぞれ別の user 裁定)。
  5. `CLOSE_BUDGET`: W ≤ Δ_P。
- STOP (1〜3) のときは、判定と理由だけを出し、点推定・区間・層別の値は出さない (区間を計算する前に止める)。
- W には、雑音で広がる向きの選択が入る (6 つの点推定の最大と最小)。探索の基準にだけ使い、検定とは呼ばない。

## 6. 停止文 (CLOSE_BUDGET のとき、結論はこの文まで。verbatim)

> 凍結の乱順で観測した幅が、事前に定めた GPU 移行の基準に届かなかった。揃え・逆揃えの差は未測定

- 付記 (必ず併記): ADR §1 の問いは**未回答**のまま残る。結論の 3 分類の (2) (較正した否定) には当たらない。段 3 は「予算の判断で GPU に進まずに終了」とする。
- 揃え・逆揃えの結果を予測する文 (「交絡版で比較が変わる見込みが薄い」など) は書かない。
  日ごとにまとまった書式のときだけ後ろを選ぶモデルは、乱順の P_rand が小さくても、揃え・逆揃えで大きく動きうる。

## 7. 受け入れ済みの限界 (どちらの判定でも結論に併記)

- 探索だけ。段 2 の verdict を再判定しない。段 3-2 の確認データにしない。
- PROCEED のときも、揃え・逆揃えの P を予測しない。P_rand は乱順の中の層の差で、揃え・逆揃えの P とは別の量である。
- P (P_rand も) は r の変化だけでなく、q の変化 (Ω 内の第三の選択・Ω 外・⊥) でも生じる。「位置への依存」「位置の方策」とは呼ばない (ADR §1)。
- 乱順の中の層は、probe の部屋の 2 行の相対位置だけで分けている。他の行の配置 (記録の末尾の行など) は層の内で釣り合っているとは限らない。
- 継ぐものは 2 つ: (a) 単位の内の結合とモデル間の対応、(b) 区間の計算法 (段 2 prereg §D の betting 区間)。

## 8. v3 (DU-2)

- v3 の層別の記述は**省く**。理由: v3 の probe は状態に無い held-out の signature で、「probe に対応する成功の行」が凍結の関数の import だけでは一意に定まらない
  (同じ天候の成功の行が複数の block にある)。層を定義するには新しい設計判断が要り、記録を見る前に新しい自由度を足すことになる。
- ADR の「行の位置を import だけで復元できない場合は省き、その理由を書く」の条件は、行の位置ではなく**対応する行**が定まらない形で当たる。blockers に送る。

## 9. 公式の実行と再現 (Codex r1 HIGH-2・MEDIUM-2・MEDIUM-3)

- 凍結 commit: この文書 (r1)・script・test・run.sh を 1 つの commit (以下 F) にし、集計の前に push する。
  - F の id は、公式の実行の**前に**別の commit で `experiments/20261130-benchmark-stage3-reanalysis/freeze.md` に記録し、push する
    (F と記録の commit が remote にあってから実行する。code-reviewer MEDIUM-1。`.steering/` は git の外なので記録先にしない)。
  - 公式の実行は F の内容の checkout で行う。notes.md で、結果の `frozen_git_objects` を `git rev-parse F:<path>` と path ごとに照合して示す。
- 公式の実行は、その commit の checkout で 1 回だけ行う。script は次のどれかが崩れたら記録を読まない (例外で止まる)。
  - この文書の sha256 = script の定数 `RULES_SHA256`。
  - 凍結の path (この文書・run.sh・script・直接 import する module・test の dir・uv.lock、script の `FROZEN_PATHS`) が `git status` で HEAD と同じ (変更・未追跡なし)。
  - 読み込んだ `scripts.*` の全 module (import の先の先まで) の実ファイルの `git hash-object` が `HEAD:<path>` と同じで、skip-worktree・assume-unchanged の印がない。
  - 結果 JSON に、凍結の path ごとの HEAD の git object id (`git rev-parse HEAD:<path>`、中身で決まる) を書く。
    notes.md で、凍結 commit の object id と一致することを示す (結果の commit・squash merge の後も同じ値になる)。
- `bash experiments/20261130-benchmark-stage3-reanalysis/run.sh run`: 2 回計算して byte 一致 → `results/stage3_1.json`。
  結果が既にあれば上書きを拒否する (run.sh の存在の検査と noclobber の書き込み、Python の排他的作成)。
  終了コード: 0 = 再現一致かつ PROCEED / CLOSE、3 = STOP、2 = 計算の失敗・再現の崩れ・上書きの拒否。
- 照合だけなら `run.sh verify` (凍結の path が変わっていない checkout なら、結果の commit の後でも byte 一致する)。
- 改行: `*.py`・`*.md`・`*.sh` は `.gitattributes` で LF。sha は LF の bytes で取る。
