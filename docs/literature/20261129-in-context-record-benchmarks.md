# 文献カード: 文脈の記録 (規則・経験・時期) に選択が反応するかを測る先行研究 4 本

> **カード目的**: 判別性 gate の BL-6 (段 3 の前の全文精読)。段 0 の文献調査で近いとした 4 本の全文を読み、
> 次の 3 軸を本文が同時に満たすかを判定した。
> 3 軸 = (1) 同じ構成概念 (文脈の記録の属性に選択が向きをもって反応するか)・(2) 対の設計 (表面の方策を作り方から 0 にする対照)・
> (3) ≲14B の open モデルの間の判別。
> 段 2 の本走の記録は `experiments/20261126-benchmark-stage2-discriminability/` にある。
>
> 出典 SSOT = `docs/references.md` (本カードで [72]〜[75] を append)。索引 = `docs/literature/_index.md`。
> 全文は arXiv の PDF (版は各カードの key に記す) を pymupdf でテキスト化して読んだ。下の引用は、そのテキストとの文字列照合で 27/27 一致を確認した。

## 判定の一覧

| 文献 | (1) 構成概念 | (2) 対の設計 | (3) ≲14B 判別 |
|---|---|---|---|
| [72] Wang et al. | 部分 | なし | なし (≲14B の open モデル 0) |
| [73] Qiao et al. | あり (時期 / 更新の順序) | 部分 (端点の対比のみ。最新は常に末尾) | あり (記述のみ。seed 5 本の mean±sd、検定・CI なし) |
| [74] TextBandit | 部分 (成否の記録) | なし (良い腕の位置が固定) | あり (記述のみ。検定・CI なし) |
| [75] MemoryAgentBench | 部分 (新しい方に従う指示つき) | なし (shuffle のみ) | なし (≲14B の open な生成モデル 0) |

**3 軸を同時に満たすものは無い。** 判別性 gate の段 0 の判定 (閉じない) は全文でも変わらない (2026-11-29 user 裁定)。
ただし「≲14B の open モデルの間で得点に差が出ること」自体には、記述の水準の先例がある ([73] [74])。

---

# (A) [72] How Far Can LLMs Improve from Experience?

- **日付**: 2026-11-29
- **トピック**: in-context-record-benchmarks
- **出典**: [72] (docs/references.md)
- **key**: arXiv:2506.14448 (v2、2025-08-06)。本文に venue の記載なし

## 1. それはどんなもの?
test-time learning (経験から試験中に成績を上げる力) を測る評価。AIME 2025・Twenty Questions・Who is Undercover の 3 課題で、
「方針なし / 規則だけの方針 / 経験由来の方針 / 人間作成の方針」を比べ、人間とも比べる。
"the capacity to improve performance in experience- based, reasoning-intensive tasks during test time" (p1 Abstract)。

## 2. 先行研究と比べてどこがすごい?
静的な知識でなく、経験からの改善の速さを測る枠組みを出し、規則だけの方針と経験由来の方針を分けて比べた点。
人間の被験者との比較がある。

## 3. 技術や手法の肝はどこ?
過去 5 ラウンドの対話・報酬・自己反省から、モデル自身が方針文を導いて次のラウンドに与える。
""w/ Rule Policy" indicates that the model receives both the rules and a test-time policy based only on rules." (p6 Table 2)。

## 4. どうやって有効だと検証した?
gpt-4o・Claude 3.5 Sonnet・DeepSeek-V3 と思考モデル (o1・DeepSeek-R1 等) で、累積 50 ラウンドまでの成績の推移を比べた。
反復は "we sample each setting (with and without experience) three times and compute the cumulative average reward" (p4 §3.2.2) のみ。

## 5. 議論はあるか?
- 課題は自由生成の対話ゲームで、記録の中身を反転させる対はない。
  ラウンドの順は "For each evaluation setting, the order of test rounds is fixed to ensure consistency across trials." (p5 §4.1) と固定している。
- ≲14B の open モデルは評価していない。CI・検定もない。

## 6. 次に読むべき論文は?
本文の related work (ICRL・self-evolution・test-time training) に、3 軸の 2 つ以上を満たすものは見当たらない。

---
## やり残し (1 行)
> 「経験で上がるか」(with / without の差) は測るが、記録の属性を入れ替えたときに選択の向きが入れ替わるかは測っていない。

---

# (B) [73] Diagnosing Retrieval Bias Under Multiple In-Context Knowledge Updates

- **日付**: 2026-11-29
- **トピック**: in-context-record-benchmarks
- **出典**: [73] (docs/references.md)
- **key**: arXiv:2603.12271 (v1、2026-02-18)。本文に venue の記載なし

## 1. それはどんなもの?
同じ cue の値が文脈中で T 回 (合成 32〜512) 更新される列を与え、最初の値と最新の値を答えさせ、
その正答率の差 ELAG (earliest − latest) で、複数回の更新の下での想起の偏りを測る。
"modeling multi-updates of the same fact as a cue paired with a sequence of updated values, and assess models via end- point probing of the earliest (initial) and latest (current) states" (p1 Abstract)。

## 2. 先行研究と比べてどこがすごい?
1 回の更新を扱う既存の評価 ("most evaluations assume one update per query and rarely consider multi-updates"、p2) を、
認知心理の AB-AC パラダイムに沿って複数回の更新へ広げた。attention・hidden state・logit の内部の診断と、プロンプトの介入も行う。

## 3. 技術や手法の肝はどこ?
意味のない語の対で cue-value を作り、パラメトリックな知識の寄与を減らす ("we construct semantically arbitrary synthetic cue-value bindings"、p4 §3.1.3)。
端点 2 つを問う ("we adopt endpoint probing as a minimal controlled contrast of re- trieval under multi-updates"、p3 §3.1.2)。

## 4. どうやって有効だと検証した?
13 モデル。うち ≲14B の open モデルは Llama-3.1-8B・Qwen2.5-7B・Qwen2.5-14B (p12 Table 2)。
temperature 0.0、"Random Seed {0, 1, 2, 3, 4}"、"reported as mean over seeds" (p12)。
合成データ T = 32・介入なしの latest の正答率は、LLaMA3.1-8B 4.50 (sd 0.41)・Qwen2.5-7B 18.67 (0.47)・Qwen2.5-14B 27.00 (0.71) (p20 Table 3)。
"smaller models exhibit stronger retrieval bias, especially as the number of updates grows" (p6 §4.2)。

## 5. 議論はあるか?
- 最新の値 V(T) は常に列の末尾、最初の値 V(1) は常に先頭にある (p3 §3.1.1 の式 (1))。提示の順と時期を切り離す操作
  (順の入れ替え・日付の札・counterbalance) は本文に無い。したがって「末尾を答える」方策は latest の正答率 1、「先頭を答える」方策は earliest の正答率 1 になる。
  ELAG は位置の偏りと時期の利用を区別しない。
  実際、earliest はほぼ全モデルで天井 (98.33〜100、p20 Table 3)。
- モデルの間の差は記述で、検定・CI はない。
- 自己申告の限界: "we cannot directly measure the model’s abil- ity to track and retrospectively retrieve intermediate update states" (p9)。

## 6. 次に読むべき論文は?
本文の related work (ConflictBank・PAT-Questions・EvolveBench・DynamicQA 等) はいずれも 1 回の更新を扱い、3 軸の 2 つ以上を満たすものは本文からは見当たらない。

---
## やり残し (1 行)
> 時期の構成概念と ≲14B の間の差は示したが、時期と提示の位置が常に一致し、位置の方策を作り方から 0 にした対の上での判別にはなっていない。

---

# (C) [74] TextBandit

- **日付**: 2026-11-29
- **トピック**: in-context-record-benchmarks
- **出典**: [74] (docs/references.md)
- **key**: arXiv:2510.13878 (v1、2025-10-13)。本文に venue の記載なし

## 1. それはどんなもの?
数値を与えず、文章の成否 ("You earned a token" / "You did not earn a token") だけで多腕バンディット (2〜5 腕) を解かせ、
小型の open モデルを古典的な bandit のアルゴリズムと比べる。
"The challenge is that the models are not provided with explicit probabilities or numerical cues" (p3 §3)。

## 2. 先行研究と比べてどこがすごい?
言葉だけの成否の履歴からの確率的な意思決定を、小型の open モデル 4 つで直接比べた点。採点者は要らない (選んだ腕と報酬で決まる)。

## 3. 技術や手法の肝はどこ?
過去の選択と結果の履歴をプロンプトに入れ、次の腕の番号を出させる。2 腕では "a 30% win rate for slot machine 1 and a 65% win rate for slot machine 2" (p4 §4.4)。

## 4. どうやって有効だと検証した?
Qwen3-4B・Qwen3-8B・Llama-3.1-8B・Phi-2。500 run × 25 iteration。Thompson Sampling・UCB・Epsilon-Greedy・Random Choice と比べた。
best-arm selection rate は Qwen3-4B 89.2%、"Qwen3-8B (37.5%), Llama-3.1-8B (31.6%) and Phi-2 (25.4%)" (p7 §5.5)、Random-Choice 31.8% (p7 Table 2)。

## 5. 議論はあるか?
- 良い腕の位置が固定 ("over the objectively inferior machine (Slot machine 1)"、p4) で、位置やラベルを入れ替える対照はない。
- モデルの間の差に、反復の散らばり・検定・CI がない。
- Random-Choice の 31.8% は 2〜5 腕の chance 1/k の平均 (0.321) とほぼ一致する。率は腕数の構成をまとめた値と読める。ただし、まとめ方は本文に明記がない。
- 評価は "primally between 2.7B and 8B parameters" (p8 §7) に限られる。

## 6. 次に読むべき論文は?
本文の related work (arXiv 2505.09901・2404.02649・2503.04722・2502.01118) について、本文は 3 軸に関わる記述を与えていない。未読。

---
## やり残し (1 行)
> 成否の記録で選択が変わることは見るが、記録を反転させて選択の向きが反転するかの対はなく、位置が固定のまま。

---

# (D) [75] MemoryAgentBench — Evaluating Memory in LLM Agents via Incremental Multi-Turn Interactions

- **日付**: 2026-11-29
- **トピック**: in-context-record-benchmarks
- **出典**: [75] (docs/references.md)
- **key**: arXiv:2507.05257 (v4、2026-06-28)。"Published as a conference paper at ICLR 2026" (p1)

## 1. それはどんなもの?
記憶をもつエージェントの評価ベンチマーク。文脈をチャンクで少しずつ与え、
4 つの能力 (Accurate Retrieval・Test-Time Learning・Long-Range Understanding・Selective Forgetting) を測る。

## 2. 先行研究と比べてどこがすごい?
長文脈のエージェント・RAG・記憶エージェントを、同じ増分の対話の形式で横断して比べた。
FactConsolidation (反事実の編集対から作る新旧の衝突) で、新しい事実に従えるかを測る。

## 3. 技術や手法の肝はどこ?
FactConsolidation では "newer facts have larger serial numbers." (p7 §3.3)、
"Agents are prompted to prioritize later information in case of conflict and reason based on the fi- nal memory state." (p6 §3.1)。

## 4. どうやって有効だと検証した?
GPT-4o・GPT-4o-mini・GPT-4.1-mini・GPT-5-mini・Gemini-2.0-Flash・Claude-3.7-Sonnet と、
GPT-4o-mini を backbone とする RAG / 記憶エージェント群。採点は SubEM・accuracy・Recall@5、一部は GPT-4o による判定。

## 5. 議論はあるか?
- 新旧は番号で与え、「新しい方に従え」と指示する。記録の属性を反転させて選択の向きを見る対はない。
  対照に近い操作は "we concatenate all the sentences into a long context and shuffle them to prevent samples of the same type from being too concentrated" (p19 §B.2.2) だけ。
- ≲14B の open な生成モデルは評価していない。結果は単一値の表で、CI・検定はない。
- 自己申告の限界: "we could only conduct experiments on some relatively representative Memory Agents" (p10)。

## 6. 次に読むべき論文は?
FactConsolidation の元データは MQUAKE (arXiv 2305.14795)、比較の相手は LongMemEval・LoCoMo (arXiv 2402.17753)。どれも未読。本文からは 3 軸を満たすとは言えない。

---
## やり残し (1 行)
> 「新しい方に従う」を指示つき・番号つきで測り、指示も番号もない記録の時期そのものへの反応と、≲14B の open モデルの間の判別は測っていない。

---

## 総合 — 判別性 gate に持ち込むこと
- 新しいと言いうるのは次の 3 点までで、どれも「確認した範囲で先例を見つけていない」にとどまる。
  - 表面の方策を作り方から 0 にする対の上での判別。[73] の位置と時期の交絡、[74] の位置の固定は、この対で切れる。
  - 採点者の要らない判定と検定。4 本はどれも検定・CI を持たない。
  - 情報の種類を 1 つの系列に並べること。
- 構成概念そのものと、≲14B の間で差が出ることには、新規性を主張しない。
- 外部の参照点の候補: [73] の ELAG と、時期の battery の順位を、共通に取れる ≲14B モデル (Qwen2.5-7B/14B・Llama-3.1-8B) で比べる。
