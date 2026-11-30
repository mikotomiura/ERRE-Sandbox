# ユビキタス言語定義

このプロジェクトで使用する用語を統一する。同じ概念を異なる言葉で呼ばないこと。
新しい概念を導入する際は必ずここに追加する。

## ドメイン用語

| 用語 (日本語) | 用語 (英語) | 定義 | 使用例 |
|---|---|---|---|
| ERRE フレームワーク | ERRE Framework | 偉人の認知習慣をソフトウェアに翻訳する4段階パイプライン: Extract → Reverify → Reimplement → Express | 「ERRE パイプラインを通してカントの散歩習慣を実装する」 |
| 認知習慣 | Cognitive Habit | 歴史的偉人が繰り返し行っていた思考・行動パターンで、認知神経科学的根拠を持つもの | 「カントの15:30の散歩は認知習慣として抽出される」 |
| 意図的非効率性 | Deliberate Inefficiency | タスク達成の効率を意図的に下げることで、発散的思考や創造性を促進する設計原理。DMN 活性化・productive failure に接続 | 「歩行モードでは意図的非効率性として温度を上げる」 |
| 身体的回帰 | Embodied Return | 抽象的思考から身体的行動 (歩行・座禅・茶) に戻ることで認知を再活性化する設計原理 | 「エージェントは2時間ごとに身体的回帰として peripatos に入る」 |
| 逍遥 / ペリパトス | Peripatos | アリストテレスのペリパトス学派に由来する歩行ゾーン。エージェントが歩きながら発散的思考を行う場所 | 「peripatos ゾーンでは DMN バイアスが高まる」 |
| 茶室 | Chashitsu | 利休の一期一会に由来する収束的思考ゾーン。注意を絞り込み、重要な記憶のみを検索する | 「chashitsu 入室時は温度 -0.2 で収束的生成」 |
| 守破離 | Shu-Ha-Ri | 日本の芸道における3段階のスキル獲得モデル。shu=型の遵守、ha=型からの逸脱、ri=型からの自由 | 「shu 段階では固定スクリプトのみ実行可能」 |
| ミラー・シム | Mirror-Sim | 他者の行動/情動を観察し、共有潜在を介して自己の行動/affinity を変調する inter-agent 機構の **functional analog**。SimToM 型の prompt-level self-other simulation として器官化する (M13 construction milestone-2 = M2 の Layer2、self-other latent alignment)。守破離「守＝模倣」の計算的類比。**✗「ミラーニューロン実装 / 神経機構再現」ではない** (過大主張ガード、citation-inaccurate)。予算ゼロ = prompt 先行、SOO LoRA fine-tuning は後段 defer | 「ミラー・シムの continuity gate = 他者観察を ablation すると自己変調が退化するかの boolean wiring (depends_on_other_observation ∈ {true,false})」 |
| 一期一会 | Ichigo-Ichie | 茶道の概念。一度きりの出会いとして各インタラクションを扱う。Relationship モデルの `ichigo_ichie_count` で計測 | 「茶室での対話は一期一会としてカウントされる」 |
| 間 | Ma | 日本文化における沈黙・余白の価値。エージェントの `ma_sense` 特性で沈黙への耐性を表現 | 「ma_sense が高いエージェントは対話中の沈黙を長く許容する」 |
| 侘寂 / 侘び | Wabi(-Sabi) | 不完全・簡素・未完成の中に美を見出す日本の美意識。エージェントの `wabi` 特性で不完全性への受容度を表現 | 「wabi が高いエージェントは不完全な解答でも満足する」 |
| 創発 | Emergence | エージェント個体の規則からは予測できない集団レベルの現象 (文化形成・儀式化等) | 「12時間シミュレーションで創発的な集会パターンが観察された」 |
| 儀式 | Ritual | 反復性 + 時空間規則性 + 集合性 + 非機能性 の4条件 AND 判定で操作的に定義される行動パターン | 「エージェントが毎朝同じ場所に集まる行動は儀式の候補」 |
| ペルソナドリフト | Persona Drift | 対話ターン数の増加に伴い、エージェントの言動が初期設定から乖離する現象。外部 AgentState + 記憶 + LoRA の三重冗長で緩和 | 「50ターン以降のペルソナ一貫性スコアを監視する」 |
| observability-triggered scaling | Observability-triggered Scaling | agent 数を増やす判断を「量先行 (4 体目を入れて困るか見る)」ではなく「観測者の認知資源限界を 3 metric で測り、解析的上限の % を割った瞬間に +1 起票」に置き換える ADR D2 採用方針。M8 spike (`scaling-bottleneck-profiling`) で実装 | 「pair_information_gain が log2(C(N,2)) の 30% を割ったので observability-triggered scaling の trigger が立った」 |

## 技術用語

| 用語 | 英語表記 | 定義 | 関連用語 |
|---|---|---|---|
| AgentState | AgentState | Pydantic v2 で定義されるエージェントの全状態オブジェクト。Biography / Traits / Physical / Emotion / ERREMode / Relationship を含む | schemas.py |
| Memory Stream | Memory Stream | Park et al. (2023) 由来の時系列記憶ストリーム。観察に重要度スコアを付与し、recency + importance + relevance で検索 | sqlite-vec, 反省 |
| 反省 | Reflection | 直近の記憶群から高次の洞察を LLM で生成するプロセス。importance 合計 > 150 または peripatos/chashitsu 入室でトリガー | Memory Stream, Semantic memory |
| CoALA | CoALA | Cognitive Architectures for Language Agents (Sumers et al. 2023)。memory × action × decision procedure の公理系。ERRE-Sandbox の認知アーキテクチャの基盤 | 認知サイクル |
| PIANO | PIANO | Project Sid 由来の5並列認知モジュール: memory, social, goal, action, speech | CoALA, 認知サイクル |
| DMN バイアス | DMN Bias | Default Mode Network に着想を得た発散的思考パラメータ。+1.0 = 最大発散 (idle/peripatetic)、-1.0 = 最大集中 (focused) | ERREMode, 意図的非効率性 |
| RadixAttention | RadixAttention | SGLang の KV キャッシュ共有機構。共有 system prompt + ペルソナカードの prefix KV を再利用し、マルチエージェント推論のスループットを最大化 | SGLang, Inference Layer |
| sqlite-vec | sqlite-vec | SQLite のベクトル検索拡張。単一 .db ファイルで埋め込みベクトルの格納・検索を行う。MIT ライセンス | Memory Layer |
| ControlEnvelope | ControlEnvelope | G-GEAR ↔ MacBook 間の WebSocket 通信で使用する統一メッセージスキーマ。`kind` フィールドでメッセージ種別を識別 | Gateway, FastAPI |
| tick | Tick | シミュレーションの最小時間単位。物理は 30Hz (33ms)、認知は 0.1Hz (10秒) | world/tick.py |
| ゾーン | Zone | ワールド内の5つの空間区分: study (書斎)、peripatos (歩行路)、chashitsu (茶室)、agora (広場)、garden (庭園) | world/zones.py |
| pair_information_gain | Pair Information Gain | 観測者が次の dialog_turn の (speaker, addressee) ペアから得る相互情報量 (bits/turn)。`H(pair) - H(pair | history_k=3)` で計算。値↓ = 観測者が次の pair を予測できる = relational saturation。解析的上限 `log2(C(N,2))` | M8 scaling spike, observability-triggered scaling |
| late_turn_fraction | Late Turn Fraction | dialog_turn のうち turn_index が dialog_turn_budget の半分 (=3) を超えた割合 ∈ [0,1]。値↑ = dialog 後半偏向 = 観測者の注意が turn 序盤で枯れている proxy | M8 scaling spike |
| zone_kl_from_uniform | Zone KL from Uniform | 全 agent の zone 占有時間分布と uniform prior の KL divergence (bits)。値↑ = zone 偏向 = bias 効いている、値↓ = uniform 化 = bias 失効 = scaling trigger。解析的上限 `log2(n_zones)` | M8 scaling spike, observability-triggered scaling |
| Burrows Δ | Burrows Delta | 文体距離 metric。最頻機能語の z-score プロファイル間距離 を取り、persona の identity drift を測る。M9-eval Tier-A | `evidence/tier_a/burrows.py` |
| MATTR | Moving Average Type-Token Ratio | 文長正規化された語彙多様性 metric。windowed unique-token ratio の平均。M9-eval Tier-A | `evidence/tier_a/mattr.py` |
| NLI claim-conservation | NLI Claim Conservation | reference text と発話の論理関係 (entailment / neutral / contradiction) を transformers pipeline で判定し、claim が persona から逸脱していないか測る | `evidence/tier_a/nli.py` |
| MPNet novelty | MPNet Semantic Novelty | sentence-transformers (MPNet) で発話を埋め込み、persona ごとの過去発話 corpus との最大類似度の補数を novelty score とする | `evidence/tier_a/novelty.py` |
| Empath proxy | Empath Proxy | Empath による語彙カテゴリ分布の secondary diagnostic。Big5 への直接 claim には使わない (M9-eval ADR ME-4 stage 2 close) | `evidence/tier_a/empath_proxy.py` |
| raw_dialog schema | Raw Dialog Schema | M9-eval DuckDB 内の **訓練 eligible** 行のスキーマ名。turn id / persona / mode / zone / utterance / timestamp のみ含み、metric 列は持たない (`contracts/eval_paths.py`) | M9-eval contamination defence |
| metrics schema | Metrics Schema | M9-eval DuckDB 内の **評価専用** 行のスキーマ名。Tier A/B/C スコアを `(run_id, persona_id, turn_idx)` でキーにする。LoRA 訓練側に漏れてはならない | M9-eval contamination defence |
| capture sidecar | Capture Sidecar | `<output>.duckdb` と並ぶ `<output>.duckdb.capture.json`。`status` (`complete` / `partial` / `fatal`) / `focal_observed` / `focal_target` / md5 receipt を保持し、`erre-eval-audit` の gate 判定の一次入力になる | M9-eval ME-9 ADR |
| eval_audit | Eval Audit Gate | M9-eval CLI gate (`python -m erre_sandbox.cli.eval_audit`)。capture sidecar + DuckDB を突合し PASS/FAIL を返す。batch mode (`--duckdb-glob`) の exit code は最悪 cell に揃う | M9-eval ME-9 ADR |
| trigger_event | Trigger Event Tag | M9-A で追加された `ReasoningTrace.trigger_event: TriggerEventTag | None`。Reflector → gateway → Godot ReasoningPanel まで貫通し、観測者が反省発火の理由を視認できる | event-boundary-observability |

## 計画中用語 (M10+、未実装)

下記は 2026-05-08 の認知深化 7-point 提案で確定した用語。実装は M9 完全終了後に
M10-0 → M11-C で段階投入される。
**実装着手まではこの section にのみ存在し、コード・schema には出現しない**。

| 用語 (日本語) | 用語 (英語) | 定義 | 関連 |
|---|---|---|---|
| 思想家ベース | PhilosopherBase | 一次史料由来の immutable inheritance 層。`cognitive_habits` / `default_sampling` / `preferred_zones` / `lora_adapter_id` を保持し drift 禁止。M9-B LoRA はこの層を学習する | M10-A、persona YAML wrapper |
| 個体プロファイル | IndividualProfile | PhilosopherBase の上に乗る mutable runtime 個体。`world_model` / `development_state` / `narrative_arc` / `personality_drift_offset` を持つ | M10-A、agent_id とは別 entity |
| 主観世界モデル | SubjectiveWorldModel | 5-axis (env / concept / self / norm / temporal) × bounded entries (上限 50/individual) の compressed 世界観。各 `WorldModelEntry` は `cited_memory_ids ≥ 1` 必須 | M10-A、AgentState 第一級 property |
| 世界モデル更新ヒント | WorldModelUpdateHint | LLMPlan に additive 追加される bounded primitive。`direction: Literal["strengthen", "weaken", "no_change"]` の 3 値 + `cited_memory_ids` 必須。free-form 禁止で ME-9 同型 risk を構造排除 | M10-C、LLMPlan minor bump |
| 発達状態 | DevelopmentState | S1_seed → S2_exploring → S3_consolidated の 3 段 + hidden `maturity_score` (continuous)。S4/S5 は M12+ gate。stage 遷移は Python indirect signal のみ駆動 | M11-B、shuhari_stage と axis 直交 |
| 物語アーク | NarrativeArc | structured trajectory (≤ 5 ArcSegment) + `coherence_score` (発話と SWM の cosine sim)。free-form prose ではない (M12+ defer) | M11-A、chashitsu reflection 拡張 |
| 成熟度スコア | Maturity Score | `[0, 1]` の連続値。DevelopmentState stage はこれの view であり、empirical evidence (memory volume + narrative coherence + belief stability の AND) で更新される | M11-B、preregister 必須 |
| 個体化 metric | Individualization Metric | Burrows ratio が base style retention 専用となる代わりに、個体化を測る別系統 (semantic centroid distance / belief variance / NarrativeArc drift / Agent Identity Evals 型 perturbation recovery) | M10-0、M9-eval sidecar 拡張 |

## M13 ECL (Embodied Cognition Loop) 用語

M13 construction arc 初の実コード器官。ライブ LLM 認知の move 決定を、連続物理 + 履歴依存
memory 幾何の上で実行する統合器官 (実装-design ADR FROZEN 2026-07-05、PR #53)。**construction で
あって measurement でない** (統計/floor/landscape 非再入)。

| 用語 (日本語) | 用語 (英語) | 定義 | 関連 |
|---|---|---|---|
| 統合器官 | ECL v0 (Embodied Cognition Loop v0) | LLM の zone 選択 (A) を、履歴依存目的地幾何 + 連続 step_kinematics + 決定性 harness (B) の上で回す単一 live loop 器官。v2 spine (resolution を cognition へ引き上げ) + v1 discipline graft の hybrid | 実装-design ADR、cognition/embodiment.py |
| 履歴依存目的地幾何 | history-dependent destination geometry | LLM が選んだ zone 内の *where* を、agent 自身の過去 memory の strength-weighted centroid → reflect-clamp → disc-jitter で決める幾何。frozen `running/policy.py` P-A 相当 1 形の写経 | policy grammar freeze、K_ECL=8 |
| policy grammar freeze | policy grammar freeze | LLM の裁量を `destination_zone ∈ {5 zones} + utterance/animation` のみに凍結し、座標・重み・zone 別 hand-weight を LLM から受けない契約。tune-to-pass 防止。allowed history features を閉列挙 | design §論点2、test_ecl_v0_policy_grammar_frozen |
| two-plane determinism | two-plane determinism | 器官内で発火した全 LLM call (Plane 2) を記録し replay で固定、幾何/物理/memory/RNG/clock/id (Plane 1) を完全 pin する決定性契約。同一 seed+Plane2 で trace_checksum byte 再現 | design §論点3、reflection は record mode で disable |
| continuity gate | continuity gate | memory→geometry→movement 接続を positive/negative control の座標決定的等価/相異のみで断定する construction 検査。exact oracle `target == reflect_clamp(centroid + fixed_jitter, Z)`。**floor 測定でない** (統計/landscape 不使用、verdict token なし) | design §論点4、DA-ECLIMPL-3 |
| ECL trace sink | ecl_trace_sink | `world/tick.py` に注入する `Callable\|None=None` の trace 出力口。live 時 None で no-op (byte 不変)、construction driver 時のみ physics-tick 後の trace 行を出す。既存 individual_trace_sink 写経 | design §論点1、world←注入 依存矢印 |
| cross-machine handoff | cross-machine handoff | G-GEAR (生成) → MacBook Godot (消費) の 2 拠点非同期を跨ぐ再生契約。manifest.json + ecl_trace.jsonl + decisions.jsonl + envelope_stream.jsonl + committed golden。主検証は G-GEAR 側 wire-schema conformance | design §論点5、EclReplayPlayer.gd (dev-only) |
| top-K over candidate pool | top-K over candidate pool | retrieval の tie-break 全順序 `(-strength, created_at, id)` は候補集合内の total order。候補集合は `_rank_scope` が **kind (episodic/semantic) × scope (agent/world) ごと**に `limit_candidates`(既定 50) 件 fetch した和集合であり、その pool 外の同 strength 古い memory は拾わない、という pinned 境界。silent cap 禁止で明記する契約 | determinism hardening ADR §3.4、Codex MEDIUM-3 + TASK-PRE LOW-1、`_rank_scope` |
| 反復 frozen-context bank | repetitive frozen-context bank | B SECONDARY entropy lever の実体。enriched substrate から live 器官が 1 pass で生成した凍結 (prompt, sampling) を、chat() へ M 回投入して 1-sample を M-sample marginal に変換する construction 装置。**H/MDE/divergence 非計算 = measurement でない**。凍結 context を K 個で bank | B impl-design ADR §I0、bank.py、[[bake-out]] |
| bake-out | bake-out (retrieve-count=0) | 凍結 (prompt, sampling) を full cycle を通さず chat() へ直投入する M-loop 方式。retriever/store/evidence を一切呼ばない (retrieve-count=0 は構造的) = 最強の continuity-gate。SPDM-channel 直接接続を型的に封鎖する | B impl-design ADR §I1.4/§I2、test_bank_mloop_retrieve_count_zero |
| provenance pass | substrate provenance pass | 凍結 context を hand-constructed 文字列でなく enriched substrate から canonical builder が render した実 prompt にする 1 full-cycle pass。T3 materiality + live-channel-conformance を担保。この 1 pass のみ EclDecisionRecord を生む (M-loop は BankLlmCallRecord) | B impl-design ADR §I1.3/§I3.4、DA-BIMPL-2 |
| pre-bias readout | pre-bias readout | M-loop の readout を `_bias_target_zone` (cycle.py:1643, ERRE_ZONE_BIAS_P) 適用前の parsed `LLMPlan.destination_zone` に固定する規約。lever の対称 preferred_zones と post-LLM bias の交絡を殺し「変動源 = qwen3 sampling のみ」を成立させる前件 | B impl-design ADR §I1.4、Codex 事実誤認 HIGH-1、DA-BIMPL-8 |
| competing-destination cue | competing-destination cue | zone-pick を LLM 本体が選ぶ (parse.py:63) 前提で、その prompt cue (affordance/zone_transition observation/persona) を競合 zone 集合 Z_comp に構造同型で対称構築した lever。memory location/zone は LLM 不可視ゆえ memory 幾何 lever (v1) は category error で破棄 | B impl-design ADR §I1.1、DA-BIMPL-1 |
| T3 materiality | T3 materiality criterion | 反復 bank それ自体は再入 candidate でなく基質改変必須、を担保する 4 点基準 (canonical inputs のみ編集 / bank-density 非根拠 / source-organic + bounded mutation / stimulus 判定=T3 fail→line-close)。criterion 4 = 機械 test 不能な human desk-audit gate | B impl-design ADR §I7、Codex HIGH-3/DA-BIMPL-9 |

## M13 live-loop closure / society-live 用語

PR #89/#90/#91 で land した live 双方向ループ閉包と、その follow-on である案 B
(ミラー/society Layer2 の live 化、FROZEN ADR `.steering/20260906-m13-society-live-closure/`) の用語。
**すべて construction (配線) の語彙であって measurement の語彙ではない**。

| 用語 (日本語) | 用語 (英語) | 定義 | 関連 |
|---|---|---|---|
| live 平面 | Plane L (live plane) | 本番 phase-wheel を使わず tick-synchronous な driven ループで摂動→cognition→movement を回す非計測の観察平面。**wall-clock real-time session ではない** (byte-parity のため ManualClock 固定) | live-loop closure ADR DA-1、live_loop.py |
| golden 平面 | Plane G (golden plane) | Plane L が吐いた capture を**無改変**の record-mode driver へ replay し 6 桁量子化 checksum の byte-parity を確認する regression guard。「ループが閉じた証明」ではない | live-loop closure ADR DA-4 W-golden |
| 到達性 witness | wiring reachability witness | 摂動の correlation-id が各 seam を通過したことだけを boolean で述べる witness。**reachability is not causation**。seam 粒度は非一様で、outbound 側 2 seam は tick-level co-occurrence | PR #89 HIGH-2、wiring_reachability_summary |
| runtime readiness barrier | runtime readiness barrier (`on_runtime_ready`) | driver が構築した `WorldRuntime` を、**最初の observation drain より前**に外部 (gateway 組み立て) へ渡し、await して起動完了を待つ additive な construction seam。`None` で byte-identical | 案 B ADR §4、Codex H-1/L-3 |
| construction exposure | construction exposure | runtime を外へ出す目的が gateway の `recv_envelope` / `layout_snapshot` に限られ、**hook は runtime を mutate しない**という契約。mutability surface を doc/test で縛る | 案 B ADR §4、Codex M-5 |
| consume 側 ledger | consume-side envelope ledger | outbound witness を `drain_envelopes()` の事後観測でなく **gateway が実際に fan-out したものの記録**から取る規約。broadcaster が同じ queue を消費するため事後観測は race-dependent になる | 案 B ADR §6 W-N3、Codex H-2 |
| cognition kind | cognition-kind envelope set | outbound 単一 owner 性を検査する対象 kind 集合 = `move` / `speech` / `animation` / `agent_update`。`dialog_*` は society 内部の第二の正当な生産者ゆえ gate から除外し plain count annotation に置く | 案 B ADR §6 W-N3、Codex H-3 |
| inbound routing ledger | inbound routing ledger | inbound 摂動を `pushed` / `dropped` (overflow) / `drained` / `injected` / `rejected` (unknown target) の 5 状態に分けて記録する台帳。到達性の母集団は **injected のみ** | 案 B ADR §5-6、Codex M-2 |
| prompt-level self-other context | prompt-level self-other context | M2 Layer2 ミラー・シムの user-facing 呼称。他 agent の直前 window の観測可能な振る舞いから作った transient prompt segment であって、心の理論でも内部状態の推定でもない | 案 B ADR §2、Codex L-1、M2 Layer2 mirror-sim |
| request conformance | request conformance | replay 側 spy が再構成した `(agent_id, window, system_prompt, user_prompt)` を committed record と照合する検査。replay の `used` は committed call なので prompt 一致は恒真になり、spy 無しでは prompt drift を検出できない。**`sampling` は照合対象外** (knob-on capture を knob-off replay するため) | 案 B ADR §6 W-N4、Codex H-4、I7 RequestConformance* |

## 論文 01 scorer circularity / G1 外部監査 用語

`scripts/es4_scorer_diag.py` (凍結済み内部監査) と、その外部監査
(`.steering/20260907-paper01-g1-external-audit/`) で使う語。
**すべて計測器の妥当性 (measurement validity) の語彙であって、創造性そのものの語彙ではない**。

| 用語 (日本語) | 用語 (英語) | 定義 | 関連 |
|---|---|---|---|
| anchor 集合 | anchor set (`R_object`) | 新規性スコアラが「ありふれている」の基準に使う参照テキスト集合。内部では「手 curated な common use 10 件/物体」∪「生成元モデル自身の高頻度 idea」を `cos ≥ REF_DEDUP` で dedupe し上限 `N_R_MAX` で切ったもの | `evidence/es4_actuator/reference.py` |
| leave-anchor-out 監査 | leave-anchor-out audit (LAO) | rarity を計算する前に、**その項目と近傍複製関係にある anchor** (`cos ≥ REF_DEDUP`) を参照集合から落とす監査操作。スコアラが「anchor 所属を見ているだけ」なら判別力が落ちる | `es4_scorer_diag.embed_rarity(leave_anchor_out=True)` |
| gold good-vs-common | gold good-vs-common contrast | **どちらも課題として妥当**な回答のうち「創造的 (good)」と「ありふれている (common)」を分ける人手ラベル対比。妥当性 (appropriateness) 軸は judge の担当であり、この対比には含めない | `data/adversarial_labeled.yaml` の `good` / `common_use_only` |
| 崩落 | collapse | `AUC_full ≥ AUC_FLOOR` かつ `AUC_LAO < AUC_FLOOR`。**見かけの判別力を持っていた候補が LAO で floor を割ること**。単なる AUC 低下ではない | 論文 01 Table 1 |
| eligibility ガード | eligibility guard | `AUC_full ≥ AUC_FLOOR` を満たす候補**だけ**を崩落判定の対象にする規律。元から判別力の無い候補 (内部の C1=0.555 / C2=0.6575) を「崩落した」と数えない | G1 ADR DA-G1-1 |
| 監査発火度 | audit potency | 採点対象のうち **`max_r sim(x, r) ≥ REF_DEDUP` を満たす項目の割合**。LAO が実際に何かを落とした割合であり、**0 なら監査は作動していない**。内部の C5-jaccard は実測 **1/41** で、閾値は 1 項目でしか発火せず AUC も動かなかった (potency>0 でも判定は動きうる) | G1 ADR DA-G1-1 / DA-G1-8 |
| 監査未作動 | `audit_not_engaged` | potency = 0 の候補に付ける印。**「崩落しなかった」でも「妥当だった」でもない**。verdict のどちらの証拠にも数えない | G1 ADR DA-G1-8 |
| anchor 所属 indicator | anchor-membership indicator | `1[max_r sim(x, r) ≥ REF_DEDUP]` という二値特徴。単独の AUC を記述的共変量として報告する。内部実測は 0.750 で `AUC_full`=0.990 を**説明しきらない**ため、主 estimand には**しない** | G1 ADR DA-G1-1 |
| 非循環 | free of evaluator-generator dependence | gold ラベルが、**評価対象のスコアラ** (埋め込み距離 / LLM 判定) と独立な出所を持つこと。G1 では外部コーパスの人手 rater が gold を与え、**我々は 1 ラベルも書かない**。**「anchor と gold の provenance が独立」までは主張しない** (下記 cross-fit を参照) | 論文 01 §1、G1 requirement.md |
| cross-fit | row-level cross-fit within one evaluation system | 同一コーパスを行単位で `split0` (anchor 構築) と `split1` (gold + 採点) に決定論的に分ける手続き。**外部・行分離ではあるが、rater プールは共通**なので **provenance 独立ではない**。この区別を潰さないための語 (Codex TASK-PRE HIGH-1) | G1 ADR DA-G1-19 |
| source-crossed | source-crossed sensitivity | anchor と gold を**別々の研究・別々の rater・別々の被験者**から取るアーム。G1 では `paperclip` が Cambridge と Ocsai の両方に存在することを使って 1 アームだけ構成できる。**provenance 独立が本当に成立する唯一のアーム**だが 1 物体のみで狭い | G1 ADR DA-G1-19 HIGH-1 |

## 論文 01 案 2 / scope condition 用語

G1 の後段 (`.steering/20260908-paper01-scope-condition/`) で使う語。
**参照集合の「作り方」に関する語彙であって、崩落の大きさを主張する語彙ではない**。

| 用語 (日本語) | 用語 (英語) | 定義 | 関連 |
|---|---|---|---|
| 適用条件 | scope condition | 「参照集合の構成が条件 C を満たすとき、埋め込み rarity スコアラは novelty ではなく reference-set membership を測っている」という形の C。**(a) 外部コーパスの実測で支持され (b) C を満たさない配置では崩落しないことも同じ実測で示せる**ときにだけ「書けた」と言う。**片側だけなら「特定できない」に倒す** | B-G1-10 (凍結) |
| 参照冗長性 | reference redundancy (ρ) | `ρ(R_o) = mean_{r∈R_o} max_{r'∈R_o, r'≠r} cos(r, r')` — 参照集合の**平均最近傍類似度**。「同じ用途の言い換えが何本入っているか」の尺度。**dedupe 閾値 (`REF_DEDUP`) とは別物**。**C0 と外部 ARM-A は 0.90 で dedupe 済だが C4 は raw curated (dedupe されていない)** — Codex HIGH-1 の訂正。いずれにせよ最大ペア間 cos は**単一の順序統計量**で、10-30 件の集合では 1 ペアの外れ値に支配されるため冗長性の尺度にならない (design-final §2.2) | DA-SC-1 |
| 間引き閾値 | thinning threshold (τ) | anchor プールを greedy 間引きするときの閾値。**LAO の閾値 `REF_DEDUP`=0.90 (凍結 apparatus `embed_rarity` の中) とは完全に別物で、そちらは一切触らない** | DA-SC-1 |
| 較正済み間引き閾値 | calibrated thinning threshold (τ\*) | 事前登録した τ グリッド上で `τ* = argmin_τ |ρ_ext(τ) − ρ_int|`。**ρ_int は内部 C4 (curated-only) から算出し、外部の verdict / AUC は一切見ない** | DA-SC-1 / DA-SC-2 |
| ARM-S | sparse-reference arm | τ\* で間引き `k*` 件に切った anchor で採点するアーム = **条件 C を満たす配置**。ARM-A (τ=0.90, k=30) が **C を満たさない配置** | design-final §Stage 2 |
| deflation 検定 | deflation test (Stage 1) | 「内部の崩落は gold 41 項目・有効ペア 25 の**小標本効果**である」という**最も deflating な対立仮説**を、外部 gold を内部と同じ形へ縮小抽出して先に潰す工程。**都合の良い仮説から測らないための順序規律** | requirement.md |
| 被覆損失 | coverage loss (CL) | `mean over engaged items of (rarity_LAO − rarity_full)` — LAO が実際にスコアをどれだけ動かしたか。**媒介量として報告するだけで、条件 C の定義には使わない** (使うと「LAO がスコアを大きく動かすと崩落する」という恒等式的主張に落ちる) | design-final §Stage 2 |

## 判別性 gate (ベンチマーク化) 用語

段 0〜2 の scoping ADR (`.steering/20261126-benchmark-discriminability-scoping/design-final.md`) と
段 3 の scoping ADR (`.steering/20261130-benchmark-stage3-scoping/design-final.md`) で使う語 (BL-5)。
**固定した schedule の上の得点の比較の語彙であって、能力 (時間推論など) を主張する語彙ではない**。

| 用語 (日本語) | 用語 (英語) | 定義 | 関連 |
|---|---|---|---|
| 判別性 | discriminability | 同じ battery・同じ割付の上で、登録したモデルの対の間に、事前に定めた最小幅 Δ_min を超える得点差が、同時区間と split-half で信頼性をもって出ること。結論は 3 分類 ((1) 確立 / (2) 較正した否定 / (3) 決着しない) | 段 2 prereg §F |
| 入場条件 | entry condition | 比較する母集団を限る条件。O_time の M0 (lookup の陽性対照) が凍結の PASS 規則を通り、pilot の ⊥ 率が登録の上限の内であること。**形式の検査ではなく、構成概念に近い能力で選別している**ことを明記する | 段 2 prereg §A・段 3-2 prereg §A |
| 交絡版 | confounded version | 記録の提示の位置と時期を揃えた並び (新しい記録が末尾)。Qiao et al. [73] の交絡の形を自前の生成器の中で作り直したもので、[73] の再現ではない | 段 3 ADR §1 |
| 揃え / 逆揃え | aligned / anti-aligned order | O_time の記録の 12 行を、単位ごとの基準順を日で安定分割して並べたもの。揃え = 古い日のブロック → 新しい日のブロック (時系列の log)、逆揃え = 2 ブロックを交換 (新しい順の feed)。日の中の順は両方で同じ | 段 3-0 (`scripts/benchmark_stage3_order.py`) |
| 提示順による得点の変化 | order effect on the score (P) | P(m) = (C_al(m) − C_anti(m)) / 2。両順の等重み平均 T = (C_al + C_anti) / 2 と組で使い、モデル対の得点差の変化は Δ(a, b) = P(a) − P(b)。**q の変化でも生じるので「位置への依存」とは呼ばない** | 段 3 ADR §1 |

## 略語

| 略語 | 正式名称 | 意味 |
|---|---|---|
| ERRE | Extract → Reverify → Reimplement → Express | 偉人認知習慣のソフトウェア翻訳パイプライン |
| AUT | Alternate Uses Task | 「レンガの変わった使い道を挙げよ」形式の発散的思考課題。論文 01 の task battery |
| LAO | Leave-Anchor-Out | 上表「leave-anchor-out 監査」を参照 |
| AUC | Area Under the ROC Curve | 二値判別の順位統計量。`evidence/es4_actuator/controls.auc` は Mann-Whitney U 実装 |
| DMN | Default Mode Network | 課題遂行時に代謝が下がる脳ネットワーク。創発的創造性と関連 |
| CoALA | Cognitive Architectures for Language Agents | LLM エージェントの認知アーキテクチャ公理系 |
| PIANO | (Project Sid 由来) | 5並列認知モジュール (memory, social, goal, action, speech) |
| RAG | Retrieval-Augmented Generation | 検索拡張生成。記憶検索 + LLM 生成の組み合わせ |
| KV | Key-Value | LLM の注意機構におけるキー・バリューキャッシュ |
| VRAM | Video RAM | GPU のメモリ。RTX 5060 Ti は 16GB |
| GGUF | GPT-Generated Unified Format | llama.cpp の量子化モデルフォーマット |
| Q5_K_M | 5-bit K-quant Medium | GGUF の量子化レベル。F16 比 +0.020-0.035 perplexity |
| PD | Public Domain | パブリックドメイン。著作権が消滅したテキスト |
| OSF | Open Science Framework | 研究の事前登録プラットフォーム |
| FDR | False Discovery Rate | 多重比較補正 (Benjamini-Hochberg 法) |
| ICC | Intraclass Correlation Coefficient | 評価者間信頼性の指標 |
| MVP | Minimum Viable Product | 最小実行可能製品 |

## 禁止用語

混乱を招くため使用しない用語と、代わりに使うべき用語。

| 禁止 | 代替 | 理由 |
|---|---|---|
| AI キャラクター | エージェント (Agent) | 本プロジェクトのエージェントは認知アーキテクチャを持つ自律存在であり、「キャラクター」は受動的な印象を与える |
| NPC | エージェント (Agent) | ゲーム開発向けドキュメントではNPCと対比して説明するが、本体のコード・ドキュメントでは「エージェント」を使用 |
| ボット | エージェント (Agent) | 同上 |
| チャットボット | エージェント (Agent) | 対話は認知サイクルの一部であり、チャットが主目的ではない |
| データベース (曖昧) | sqlite-vec / Memory Layer / erre.db | 具体的にどの DB を指すか明示する |
| AI モデル (曖昧) | ベースモデル / LLM / Qwen3-8B 等の具体名 | どのモデルを指すか明示する |
| サーバー (曖昧) | G-GEAR / SGLang server / FastAPI server | どのサーバーを指すか明示する |
| 効率的 | (文脈に応じて具体化) | 本プロジェクトは「意図的非効率性」を設計原理とするため、「効率的」を無批判に肯定語として使わない |

## 用語の追加・変更ルール

1. 新しい概念を導入する際は、まずここに追加してから実装する
2. コード内の変数名・クラス名はこの用語集の英語表記と一致させる
3. 既存用語の意味を変える場合は、変更履歴をコミットメッセージに残す
4. 論文引用に基づく用語には出典 (著者名 + 年) を定義に含める
