#!/usr/bin/env python
"""判別性 gate 段 3-2 の certification — driver・scorer・pilot gate・stats の行を壊すと、意図した test が意図した理由で落ちるか.

対象 (7 ファイル、prereg §J・decisions DD-7・DC-10) = ``scripts/benchmark_stage3_{plan,driver,records,units,pilot_gate,
scorer,stats}.py``。witness の test = ``tests/test_benchmark_stage3_driver/`` の全 test と、stats の既知解の test
``tests/test_benchmark_stage3_prereg/test_stats.py`` (第 1 段で凍結した witness。stats の変異はここでも捕まえる)。

枠組みは段 3-0 の harness (``scripts/benchmark_stage3_order_mutation_check.py``) を写し、対象を 7 ファイルに、
witness を 2 つの dir にした。照合の規則 (複製ツリーにだけ変異を当てる・期待 test の本体の ``assert`` 文か、名指した
例外の型と文を証拠にする・anchor は bytes で 1 回だけ・無変異の対照と meta-test・原状復帰) は段 3-0 と同じ。
KILLED は登録した証拠だけで数え、collection error・異常終了・sha の不一致を数えない。

複製ツリーには、test が読む凍結の入力 (段 2 の ``manifest_main.json``・``results/models.json``・
``results/pilot/gate.json``) を写す (DC-10)。

証明書 (``--out``、version ``pre_pilot``): ``target_sha256`` の key は closed-chain の探索規則に合わせる
(``tests/conftest.py`` の ``CLOSED_CHAIN_DIRS``・``tests/test_architecture/test_closed_chain_selection.py``):
対象と harness は basename (``*_driver.py`` の top-level key はちょうど 1 つ)、witness の dir の全 .py は ``tests/<name>``、
依存 (段 2 の driver・plan・records・stats、凍結の O_time、段 3-0 の renderer、段 2 の封印の入力、stats の witness) は
``deps/<repo 相対>``。pilot gate と scorer はこの key で現物と照合する (``benchmark_stage3_pilot_gate.certificate_problems``)。

実行 (repo root から)::

    uv run python scripts/benchmark_stage3_driver_mutation_check.py --anchors
    uv run python scripts/benchmark_stage3_driver_mutation_check.py --workers 4 \\
        --out experiments/20261130-benchmark-stage3-driver/results/driver_mutation.json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import getpass
import hashlib
import json
import os
import pathlib
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from dataclasses import dataclass
from typing import Any

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_TARGETS: dict[str, str] = {
    "plan": "scripts/benchmark_stage3_plan.py",
    "driver": "scripts/benchmark_stage3_driver.py",
    "records": "scripts/benchmark_stage3_records.py",
    "units": "scripts/benchmark_stage3_units.py",
    "pilot_gate": "scripts/benchmark_stage3_pilot_gate.py",
    "scorer": "scripts/benchmark_stage3_scorer.py",
    "stats": "scripts/benchmark_stage3_stats.py",
}
_TARGET_FILES = frozenset(pathlib.PurePath(p).name for p in _TARGETS.values())
_HARNESS_REL = "scripts/benchmark_stage3_driver_mutation_check.py"
_TEST_DIR = "tests/test_benchmark_stage3_driver"
_STATS_DIR = "tests/test_benchmark_stage3_prereg"
_STATS_WITNESS = f"{_STATS_DIR}/test_stats.py"
_CERT_TEST = "test_certificate.py"
_STAGE2 = "experiments/20261126-benchmark-stage2-discriminability"
# test が読む凍結の入力 (複製ツリーに写す)
_INPUTS = (
    f"{_STAGE2}/manifest_main.json",
    f"{_STAGE2}/results/models.json",
    f"{_STAGE2}/results/pilot/gate.json",
)
# 対象が import する凍結のファイル・test の共通の設定・凍結の入力 (証明書に sha を残す。書き換えない)
_DEPENDENCIES = (
    "scripts/benchmark_stage2_driver.py",
    "scripts/benchmark_stage2_plan.py",
    "scripts/benchmark_stage2_records.py",
    "scripts/benchmark_stage2_stats.py",
    "scripts/benchmark_stage2_manifest_main.py",
    "scripts/benchmark_stage3_order.py",
    "scripts/o_time_probe_battery.py",
    "scripts/o_time_probe_scorer.py",
    "scripts/o_time_probe_pilot_gate.py",
    "scripts/o_time_probe_fixtures.py",
    # tests/conftest.py は固定しない (後の chain の封印で CLOSED_CHAIN_DIRS が増える共有のファイル。複製ツリーには写す)
    "tests/__init__.py",
    f"{_STATS_DIR}/__init__.py",
    f"{_STATS_DIR}/conftest.py",
    _STATS_WITNESS,
    *_INPUTS,
)
_VERSION = "pre_pilot"
_TEST_TIMEOUT_S = 1200
_WITNESS_ENV = "BS3_DRIVER_WITNESS"
_PLUGIN = "scripts.benchmark_stage3_driver_mutation_check"
_PHASES = ("setup", "call", "teardown")
_FINISH = "sessionfinish"
_ASSERT_WORD = re.compile(r"assert\b")
_DROPPED_ENV = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")


def _witness_test_files(root: pathlib.Path = _REPO_ROOT) -> list[str]:
    """回す test ファイル (repo 相対、名前の順): driver の test dir の test_*.py と stats の witness.

    証明書の読み手 (``test_certificate.py``) は回さない (変異中は証明書と現在のファイルの一致が必ず崩れる)。
    """
    files = [
        p.relative_to(root).as_posix()
        for p in (root / _TEST_DIR).glob("test_*.py")
        if p.name != _CERT_TEST
    ]
    return sorted([*files, _STATS_WITNESS])


_TEST_FILE_NAMES = frozenset(pathlib.PurePath(p).name for p in _witness_test_files())


@dataclass(frozen=True)
class Witness:
    """変異が落とすべき証拠 (段 2 の harness と同じ照合。``via`` は対象ファイルのフレームの関数名)."""

    item: str | None = None
    when: str = "call"
    exc: str | None = None
    text: str | None = None
    via: str | None = None
    assert_stmt: bool = False

    def as_dict(self) -> dict[str, object]:
        return {k: v for k, v in vars(self).items() if v is not None}


_ASSERTED = Witness(assert_stmt=True)
_NOT_RAISED = "DID NOT RAISE"


def _raised(item: str | None = None, text: str = _NOT_RAISED) -> Witness:
    """``pytest.raises`` が上がらなかった (Failed: DID NOT RAISE ...) という証拠."""
    return Witness(item=item, exc="Failed", text=text)


def _exc(kind: str, text: str | None = None, via: str | None = None) -> Witness:
    """名指した例外 (型と文、任意で対象のフレームの関数名) の証拠."""
    return Witness(exc=kind, text=text, via=via)


@dataclass(frozen=True)
class Mutant:
    label: str
    target: str
    old: str
    new: str
    expect: frozenset[str]
    why: str
    witness: Witness = _ASSERTED


def _m(
    label: str,
    target: str,
    old: str,
    new: str,
    expect: tuple[str, ...],
    why: str,
    witness: Witness = _ASSERTED,
) -> Mutant:
    return Mutant(label, target, old, new, frozenset(expect), why, witness)


# ------------------------------------------------------------ test の名前

# test_driver.py
_T_ORDER = "test_runs_in_order_and_publishes_attempt_1_only"
_T_RESEND = "test_resend_resolves_within_three"
_T_NO_RERUN = "test_unresolved_segment_is_not_rerun"
_T_LATE = "test_late_success_after_the_deadline_is_not_adopted"
_T_DEADLINE = "test_deadline_leaves_later_models_not_started"
_T_DEADLINES = "test_stage_deadlines_are_registered"
_T_VERSION = "test_version_mismatch_sends_no_chat"
_T_PREMETA = "test_meta_difference_refuses_before_the_first_chat"
_T_MIDMETA = "test_meta_change_mid_run_invalidates_only_that_model"
_T_PF_NOCHAT = "test_preflight_violation_sends_no_chat"
_T_PF_PLAN = "test_stage_plan_preflight_checks_the_segments_sent"
_T_CHECK_SEGS = "test_check_segments_rejects_other_stages"
_T_METAREP = "test_meta_report_sends_no_chat_and_flags_differences"
_T_METAREP_V = "test_meta_report_flags_the_version"
_T_MODELS_SEAL = "test_models_json_must_match_the_stage2_seal"
_T_DR_GATE = "test_read_gate_contract"
_T_PLAN_MAIN = "test_plan_for_main_reads_the_gate"
# test_plan.py
_T_P_SHAPE = "test_pilot_plan_shape_and_order"
_T_P_M0 = "test_m0_calls_equal_the_frozen_m0"
_T_P_SEED = "test_unit_cells_share_the_unit_seed"
_T_P_MAIN = "test_main_plan_only_entrants_in_table_order"
_T_P_CLEAN = "test_preflight_clean_pilot_and_main"
_T_P_SWAP = "test_preflight_rejects_swapped_order_messages"
_T_P_OWNSEED = "test_preflight_rejects_a_cell_with_its_own_seed"
_T_P_BLB = "test_bl_b_reads_the_day_from_the_tag"
_T_P_M0ROW = "test_m0_rows_newer_day_only"
_T_P_M0FZ = "test_preflight_rejects_m0_not_frozen"
_T_P_MORDER = "test_preflight_rejects_a_changed_model_order"
_T_P_CORDER = "test_preflight_rejects_reordered_calls"
_T_P_MAINPF = "test_preflight_main_needs_matching_r_and_entrants"
_T_P_ALLOC = "test_preflight_checks_allocation_against_the_sealed_r"
_T_P_MAXR = "test_preflight_allocation_uses_the_largest_candidate"
_T_P_SEEDS = "test_preflight_rejects_seeds_overlapping_used"
_T_P_RENDER = "test_preflight_runs_the_renderer_checks"
_T_P_BUDGET = "test_preflight_checks_the_prompt_budget"
_T_P_DECODE = "test_preflight_checks_the_frozen_decode"
_T_P_TAG = "test_tag_day_reads_both_encodings"
# test_records.py
_T_R_EXPECT = "test_expected_calls_agree_with_the_plan"
_T_R_ACCEPT = "test_reader_accepts_driver_output"
_T_R_RESENT = "test_resent_cells_are_listed"
_T_R_PARTIAL = "test_transport_segment_is_not_computed_with_partial_sends"
_T_R_SHA = "test_records_sha_mismatch_is_a_violation"
_T_R_ADOPT2 = "test_adopted_attempt_2_is_a_violation"
_T_R_RUN2 = "test_attempts_run_2_is_a_violation"
_T_R_DIR2 = "test_a_second_attempt_dir_is_a_violation"
_T_R_SEED = "test_seed_and_prompt_are_rechecked"
_T_R_PURPOSE = "test_purpose_swap_is_outside_the_order"
_T_R_ORDER = "test_call_order_is_checked"
_T_R_ATTLOG = "test_attempts_log_must_match_n_sends"
_T_R_SENDS = "test_sends_problems_rules"
_T_R_DIGEST = "test_segment_digest_and_order_are_checked"
_T_R_META = "test_meta_is_checked"
_T_R_NOTSTART = "test_not_started_must_have_no_attempt"
_T_R_VERSION = "test_partial_invalid_version_is_a_violation"
# test_units.py
_T_U_POS = "test_known_solution_positional"
_T_U_FLAT = "test_known_solution_reversed_and_flat"
_T_U_CELLS = "test_cells_match_the_frozen_category"
_T_U_BOT = "test_bot_counts_by_group"
_T_U_MISSING = "test_missing_cell_raises"
_T_U_M0 = "test_m0_lookup_pass_fail_and_incomplete"


_PF = "plan"
_DR = "driver"
_RC = "records"
_UN = "units"

MUTANTS_1: tuple[Mutant, ...] = (
    # ---- driver
    _m(
        "d01 期限後の応答を採用する (応答の後の期限の見直しを外す)",
        _DR,
        "        if self.deadline.remaining() <= 0:\n            raise sd.DeadlineReachedError\n        return reply, n_sends\n",
        "        return reply, n_sends\n",
        (_T_LATE,),
        "Codex r1 HIGH-1: 期限を越えて返った最後の応答が公開される",
    ),
    _m(
        "d02 モデル単位の再実行を戻す (段 2 の run() を使う)",
        _DR,
        "    async def run(self) -> dict[str, Any]:\n        self.started",
        "    async def _unused_run(self) -> dict[str, Any]:\n        self.started",
        (_T_NO_RERUN,),
        "§F-2・§H: 解けない区切りを attempt-2 で置き換える",
    ),
    _m(
        "d03 attempt の番号を 2 にする",
        _DR,
        "ATTEMPT: Final[int] = 1",
        "ATTEMPT: Final[int] = 2",
        (_T_ORDER,),
        "採用の attempt は 1 だけ",
    ),
    _m(
        "d04 pilot の期限を 12 時間にする",
        _DR,
        "    pl.STAGE_PILOT: 6 * 3600.0,",
        "    pl.STAGE_PILOT: 12 * 3600.0,",
        (_T_DEADLINES,),
        "§H: pilot の実時間の停止は 6 時間",
    ),
    _m(
        "d05 期限の引数を無視する",
        _DR,
        "clock.now() + (DEADLINE_S[stage] if deadline_s is None else deadline_s),",
        "clock.now() + DEADLINE_S[stage],",
        (_T_DEADLINE,),
        "期限 (test の短い期限) が効かない",
    ),
    _m(
        "d06 preflight を呼ばない",
        _DR,
        "    if preflight is not None:\n        problems = preflight(segments)\n",
        "    if False:\n        problems = preflight(segments)\n",
        (_T_PF_NOCHAT,),
        "Codex r1 HIGH-2: 送る区切りを照合しない",
        _raised(),
    ),
    _m(
        "d07 meta の事前照合を外す",
        _DR,
        '            if problems:\n                msg = (\n                    "meta differs before the first chat',
        '            if False:\n                msg = (\n                    "meta differs before the first chat',
        (_T_PREMETA,),
        "Codex r1 MEDIUM-8: 6 本目の違いを途中で知る",
        _raised(),
    ),
    _m(
        "d08 事前照合の digest の照合を外す",
        _DR,
        "        out += sd.meta_problems(obs, m, reference)\n    return out\n",
        "    return out\n",
        (_T_PREMETA,),
        "Codex r1 MEDIUM-8: digest の違いを事前に見ない",
        _raised(),
    ),
    _m(
        "d09 版が違っても chat を送る",
        _DR,
        "        if version != sd.OLLAMA_VERSION:\n            # §A.1",
        "        if False:\n            # §A.1",
        (_T_VERSION,),
        "§A.1: 版の違いは全モデル INVALID・chat 0",
    ),
    _m(
        "d10 区切りの stage を見ない",
        _DR,
        "        if seg.stage != stage or seg.battery != p3.BATTERY:\n",
        "        if seg.battery != p3.BATTERY:\n",
        (_T_CHECK_SEGS,),
        "他の stage の区切りを受ける",
        _raised(),
    ),
    _m(
        "d11 meta-only で template の違いを見ない",
        _DR,
        '                "status": "ok" if not problems else "differs",',
        '                "status": "ok",',
        (_T_METAREP,),
        "§A.1 の裁定の材料が違いを示さない",
    ),
    _m(
        "d12 meta-only の版の判定を常に真に",
        _DR,
        '    out["version_ok"] = out.get("ollama_version") == sd.OLLAMA_VERSION',
        '    out["version_ok"] = True',
        (_T_METAREP_V,),
        "版の違いを報告しない",
    ),
    _m(
        "d13 models.json の封印の照合を外す",
        _DR,
        '    if not isinstance(sealed, dict) or sha256_bytes(data) != sealed.get(\n        "models_json_sha256"\n    ):',
        "    if not isinstance(sealed, dict):",
        (_T_MODELS_SEAL,),
        "段 2 の封印と違う models.json を使う",
        _raised(),
    ),
    _m(
        "d14 gate の K を照合しない",
        _DR,
        "    if type(k) is not int or k != stats.n_tests(len(entrants)):",
        "    if type(k) is not int:",
        (_T_DR_GATE,),
        "入場集合と K の整合",
        _raised(),
    ),
    _m(
        "d15 gate の R の候補を照合しない",
        _DR,
        "    if type(r) is not int or r not in stats.r_candidates() or not stats.budget_ok(r):",
        "    if type(r) is not int:",
        (_T_DR_GATE,),
        "登録外の R で本走する",
        _raised(),
    ),
    _m(
        "d16 GO でない gate で本走する",
        _DR,
        '    if gate.get("gate") != stats.GATE_GO:',
        "    if False:",
        (_T_DR_GATE,),
        "STOP_POWER で本走を回さない",
        _raised(),
    ),
    _m(
        "d17 入場集合の照合を外す",
        _DR,
        "        or len(entrants) < stats.MIN_ENTRANTS\n    ):",
        "        and len(entrants) < stats.MIN_ENTRANTS\n    ):",
        (_T_DR_GATE,),
        "入場集合と models の status の一致",
        _raised(),
    ),
    _m(
        "d18 本走の plan を gate の R で作らない",
        _DR,
        "        segs = p3.main_plan(r_main, entrants)",
        "        segs = p3.main_plan(6, p3.MODELS[:3])",
        (_T_PLAN_MAIN,),
        "本走の区切りが gate の入場集合と違う",
    ),
    # ---- plan
    _m(
        "p01 8 セルの並びの purpose を入れ替える",
        _PF,
        "            _msgs(s3o.render_messages(cell.arm, cell.enc, unit, cell.order)),",
        "            _msgs(s3o.render_messages(cell.arm, cell.enc, unit, s3o.ALIGNED)),",
        (_T_P_CLEAN,),
        "逆揃えのセルに揃えの messages",
    ),
    _m(
        "p02 M0 を 8 セルの前に送る",
        _PF,
        "    return order_calls(stats.pilot_r()) + m0_calls()",
        "    return m0_calls() + order_calls(stats.pilot_r())",
        (_T_P_SHAPE,),
        "§G.1・§H: 8 セル単位 → M0 の順",
    ),
    _m(
        "p03 M0 の seed を 8 セルの namespace に",
        _PF,
        "    seed = stats.m0_seed(unit)",
        "    seed = stats.unit_seed(unit)",
        (_T_P_M0,),
        "M0 は凍結の m0_fam の seed",
    ),
    _m(
        "p04 本走の入場モデルの順を入力の順にする",
        _PF,
        "        pl.Segment(STAGE_MAIN, BATTERY, m, calls) for m in MODELS if m in entrants\n",
        "        pl.Segment(STAGE_MAIN, BATTERY, m, calls) for m in entrants\n",
        (_T_P_MAIN,),
        "§H: モデルは §A.1 の表の順",
    ),
    _m(
        "p05 本走の R の候補を照合しない",
        _PF,
        '    if r_main not in stats.r_candidates():\n        msg = f"R {r_main} is not a registered candidate"',
        '    if False:\n        msg = f"R {r_main} is not a registered candidate"',
        (_T_P_MAIN,),
        "登録外の R",
        _raised(),
    ),
    _m(
        "p06 BL-B の日の照合を外す",
        _PF,
        '            if got != want:\n                out.append(\n                    f"{c.key()} {c.purpose}: tag',
        '            if False:\n                out.append(\n                    f"{c.key()} {c.purpose}: tag',
        (_T_P_BLB,),
        "BL-B: 札の日と row_day",
    ),
    _m(
        "p07 札の日を書き方を見ずに読む",
        _PF,
        "    days = [d for d, text in obat.TAGS[enc].items() if text == tag]",
        '    days = [d for d, text in obat.TAGS["asc"].items() if text == tag]',
        (_T_P_TAG,),
        "ago の札を読めない",
    ),
    _m(
        "p08 8 セルの seed の共有を見ない",
        _PF,
        "        if seeds != {stats.unit_seed(u)}:",
        "        if len(seeds) > 8:",
        (_T_P_OWNSEED,),
        "DM-3: 単位の 8 セルの seed の共有",
    ),
    _m(
        "p09 renderer との一致を見ない (8 セル)",
        _PF,
        '            if c.messages_list() != want:\n                out.append(f"{c.key()} {c.purpose}: messages differ from the renderer")',
        '            if False:\n                out.append(f"{c.key()} {c.purpose}: messages differ from the renderer")',
        (_T_P_SWAP,),
        "Codex r1 HIGH-2: 揃えのセルに逆揃えの messages",
    ),
    _m(
        "p10 M0 の凍結の照合を外す",
        _PF,
        "            if c.seed != seed or osc.messages_sha256(c.messages_list()) != sha:",
        "            if False:",
        (_T_P_M0FZ,),
        "Codex r1 HIGH-3: M0 の seed・prompt",
    ),
    _m(
        "p11 M0 の行の日の照合を外す",
        _PF,
        '            if day != 2 or obat.row_day(lever, m["room"], m["label"]) != 2:',
        "            if False:",
        (_T_P_M0ROW,),
        "Codex r1 HIGH-3: M0 の行は新しい日だけ",
    ),
    _m(
        "p12 M0 の行数を見ない",
        _PF,
        "        if not lines or lines[0] != obat.STATE_HEADER or len(lines) != 1 + obat.N_ROOMS:",
        "        if not lines or lines[0] != obat.STATE_HEADER:",
        (_T_P_M0ROW,),
        "M0 の 6 部屋",
    ),
    _m(
        "p13 区切りの名前の照合を外す",
        _PF,
        "    if [s.name for s in segments] != [s.name for s in want]:",
        "    if len(segments) != len(want):",
        (_T_P_MORDER,),
        "モデルの順・集合",
    ),
    _m(
        "p14 呼び出しの列の照合を外す",
        _PF,
        "    elif any(s.calls != w.calls for s, w in zip(segments, want, strict=True)):",
        "    elif False:",
        (_T_P_CORDER,),
        "呼び出しの順",
    ),
    _m(
        "p15 pilot の割付を最小の候補で照合する",
        _PF,
        "        r_check = max(stats.r_candidates())",
        "        r_check = min(stats.r_candidates())",
        (_T_P_MAXR,),
        "DD-5: 最大の候補で照合",
    ),
    _m(
        "p16 割付の違反を捨てる",
        _PF,
        '            f"allocation: {p}" for p in stats.check_allocation_sealed(root, r_check)\n',
        '            f"allocation: {p}" for p in stats.check_allocation_sealed(root, r_check)[:0]\n',
        (_T_P_ALLOC,),
        "§C: 使用済みの r と交わる",
    ),
    _m(
        "p17 seed の分離を見ない",
        _PF,
        "    if lever & used:\n",
        "    if False:\n",
        (_T_P_SEEDS,),
        "§C: 段 2 の seed と交わる",
    ),
    _m(
        "p18 renderer の機械検査を外す",
        _PF,
        '        if units:\n            out += [\n                f"renderer {k}: {v}"',
        '        if False:\n            out += [\n                f"renderer {k}: {v}"',
        (_T_P_RENDER,),
        "§J: all_violations を本登録の r の列で",
    ),
    _m(
        "p19 prompt の予算を見ない",
        _PF,
        "    if worst > obat.MAX_PROMPT_BYTES:",
        "    if False:",
        (_T_P_BUDGET,),
        "num_ctx の予算",
    ),
    _m(
        "p20 凍結の decode の照合を外す",
        _PF,
        '    out += [f"decode: {p}" for p in pl.frozen_decode_problems()]\n',
        "",
        (_T_P_DECODE,),
        "凍結の decode",
    ),
    _m(
        "p21 本走の preflight が R と入場を要らない",
        _PF,
        '        if r_main is None or entrants is None:\n            return ["main preflight needs R and the entrants"]',
        '        if False:\n            return ["main preflight needs R and the entrants"]',
        (_T_P_MAINPF,),
        "本走の plan は gate の値で照合",
    ),
    # ---- records
    _m(
        "r01 attempt 2 を採用する",
        _RC,
        "ADOPTED_ATTEMPT: Final[int] = 1",
        "ADOPTED_ATTEMPT: Final[int] = 2",
        (_T_R_ACCEPT,),
        "§F-2: attempt 1 だけ",
    ),
    _m(
        "r02 採用 attempt の照合を外す",
        _RC,
        "    if not _is_int(attempt) or attempt != ADOPTED_ATTEMPT:",
        "    if not _is_int(attempt):",
        (_T_R_ADOPT2,),
        "attempt 2 の記録を読む",
    ),
    _m(
        "r03 attempts_run を見ない",
        _RC,
        '    if entry.get("attempts_run") != ADOPTED_ATTEMPT:\n        return',
        "    if False:\n        return",
        (_T_R_RUN2,),
        "再実行の痕跡",
    ),
    _m(
        "r04 attempt-2 の dir を見ない",
        _RC,
        "        if mdir.exists() and sorted(x.name for x in mdir.iterdir()) not in (",
        "        if False and sorted(x.name for x in mdir.iterdir()) not in (",
        (_T_R_DIR2,),
        "Codex r1 MEDIUM-7: 余分な attempt",
    ),
    _m(
        "r05 records の sha を照合しない",
        _RC,
        '    if _sha(rec_bytes) != entry.get("records_sha256"):',
        "    if False:",
        (_T_R_SHA,),
        "状態表と bytes",
    ),
    _m(
        "r06 seed を照合しない",
        _RC,
        '        if obj["seed"] != exp.seed:',
        "        if False:",
        (_T_R_SEED,),
        "登録の seed",
    ),
    _m(
        "r07 prompt を照合しない",
        _RC,
        '        if obj["prompt_sha256"] != exp.prompt_sha256:',
        "        if False:",
        (_T_R_SEED, _T_R_PURPOSE),
        "登録の renderer",
    ),
    _m(
        "r08 順を照合しない",
        _RC,
        "    if ranks != sorted(ranks):",
        "    if False:",
        (_T_R_ORDER,),
        "§H の順",
    ),
    _m(
        "r09 送信の記録を照合しない",
        _RC,
        "    out += sends_problems(name, good, attempts)\n",
        "",
        (_T_R_ATTLOG,),
        "§D: 再送の記録",
    ),
    _m(
        "r10 成功が 2 回の送信を許す",
        _RC,
        '        if outcomes != ["transport_failure"] * (n - 1) + ["ok"]:',
        '        if outcomes[-1:] != ["ok"]:',
        (_T_R_SENDS,),
        "失敗の後だけ再送",
    ),
    _m(
        "r11 再送の一覧を落とす",
        _RC,
        "        if r.n_sends > 1\n",
        "        if r.n_sends > 4\n",
        (_T_R_RESENT,),
        "§A.1・§D: 再送したセル",
    ),
    _m(
        "r12 途中の区切りの送信を記述しない",
        _RC,
        '            sr.partial_sends = partial_sends(mdir / f"attempt-{ADOPTED_ATTEMPT}")',
        "            sr.partial_sends = None",
        (_T_R_PARTIAL,),
        "Codex r1 MEDIUM-7: 途中終了の送信の記述",
    ),
    _m(
        "r13 digest を照合しない",
        _RC,
        '        if entry.get("segment_digest") != dig or entry.get("n_calls") != len(calls):',
        '        if entry.get("n_calls") != len(calls):',
        (_T_R_DIGEST,),
        "区切りの digest",
    ),
    _m(
        "r14 meta の照合を捨てる",
        _RC,
        '    out += [\n        f"{name}: {v}"\n        for v in rd.meta_violations(',
        '    _ = [\n        f"{name}: {v}"\n        for v in rd.meta_violations(',
        (_T_R_META,),
        "§A.1 の meta",
    ),
    _m(
        "r15 走り始めた区切りの attempts_run を見ない",
        _RC,
        '            if entry.get("attempts_run") not in want_run:',
        "            if False:",
        (_T_R_NOTSTART, "test_started_segments_need_attempts_run_1"),
        "CR-5: 状態別の attempts_run",
    ),
    _m(
        "r16 一部だけの invalid_version を許す",
        _RC,
        "    if R_INVALID_VERSION in statuses and statuses != {R_INVALID_VERSION}:",
        "    if False:",
        (_T_R_VERSION,),
        "§A.1: 版は run 全体",
    ),
    _m(
        "r17 8 セルの期待の seed を M0 の namespace に",
        _RC,
        '        seed = obat.sample_seed(f"fam{u.family}", u.replicate, u.room, 0)',
        '        seed = obat.sample_seed(f"m0_fam{u.family}", u.replicate, u.room, 0)',
        (_T_R_EXPECT,),
        "独立な列挙の seed",
    ),
    _m(
        "r18 期待の 8 セルの並びを揃えに固定する",
        _RC,
        "                s3o.render_messages(cell.arm, cell.enc, u, cell.order)",
        "                s3o.render_messages(cell.arm, cell.enc, u, s3o.ALIGNED)",
        (_T_R_EXPECT,),
        "独立な列挙の prompt",
    ),
    _m(
        "r19 本走の r の始点をずらす",
        _RC,
        "    return range(stats.MAIN_R0, stats.MAIN_R0 + r_main)",
        "    return range(stats.MAIN_R0 + 6, stats.MAIN_R0 + 6 + r_main)",
        (_T_R_EXPECT,),
        "本走の r",
    ),
    _m(
        "r20 parse を凍結の関数でしない",
        _RC,
        '                osc.parse_choice(obj["raw"]),',
        '                obj["raw"],',
        (_T_U_BOT,),
        "凍結の parse",
    ),
    # ---- units
    _m(
        "u01 セル得点の foil を 0 に",
        _UN,
        '        [[[(c == "w") - (c == "foil") for c in order] for order in u] for u in cats],',
        '        [[[(c == "w") * 1 for c in order] for order in u] for u in cats],',
        (_T_U_POS,),
        "w = +1・foil = −1",
    ),
    _m(
        "u02 揃えと逆揃えを入れ替える",
        _UN,
        "            per_order[stats.ORDERS.index(cell.order)].append(",
        "            per_order[1 - stats.ORDERS.index(cell.order)].append(",
        (_T_U_POS,),
        "P の符号",
    ),
    _m(
        "u03 欠けたセルを ⊥ に畳む",
        _UN,
        '            row = by.get(key)\n            if row is None:\n                msg = f"missing cell {key}"\n                raise MissingCellError(msg)\n            per_order',
        '            row = by.get(key)\n            if row is None:\n                per_order[stats.ORDERS.index(cell.order)].append("bot")\n                continue\n            per_order',
        (_T_U_MISSING,),
        "欠けは例外 (⊥ に畳まない)",
        _raised(),
    ),
    _m(
        "u04 target の数に foil を足す",
        _UN,
        '            [[order.count("w"), order.count("foil"), len(order)] for order in u]',
        '            [[order.count("w") + order.count("foil"), order.count("foil"), len(order)] for order in u]',
        (_T_U_CELLS,),
        "感度条件の入力",
        _exc("AssertionError", "Arrays are not equal"),
    ),
    _m(
        "u05 ⊥ の数を 1 書き方だけ",
        _UN,
        "            for enc in obat.ENCODINGS:\n                key: rc.FullKey = (",
        "            for enc in obat.ENCODINGS[:1]:\n                key: rc.FullKey = (",
        (_T_U_BOT, _T_U_POS),
        "群の分母 (Codex r1 HIGH-4)",
    ),
    _m(
        "u06 群を並びで分けない",
        _UN,
        "                key: rc.FullKey = (\n                    order,\n",
        "                key: rc.FullKey = (\n                    stats.ORDERS[0],\n",
        (_T_U_BOT,),
        "8 群 = 並び × arm",
    ),
    _m(
        "u07 q を全セルでなく target で割る",
        _UN,
        '            "q": tf / n if n else None,',
        '            "q": tf / (n + 1) if n else None,',
        (_T_U_CELLS, _T_U_POS),
        "q = (target + foil) / 全",
    ),
    _m(
        "u08 r を q で割らない",
        _UN,
        '            "r": counts["w"] / tf if tf else None,',
        '            "r": counts["w"] / n if tf else None,',
        (_T_U_CELLS,),
        "r = target / (target + foil)",
    ),
    _m(
        "u09 M0 の r を付け替えない",
        _UN,
        "                rep + M0_R_SHIFT,",
        "                rep,",
        (_T_U_M0,),
        "凍結の pilot の r に付け替える",
    ),
    _m(
        "u10 M0 の欠けを許す",
        _UN,
        "    if len(samples) != M0_CALLS or keys != {",
        "    if len(samples) < 200 or keys > {",
        (_T_U_M0,),
        "Codex r1 MEDIUM-7: 1 行欠けで lookup 不能",
    ),
)

# test_pilot_gate.py
_T_G_GO = "test_go_gate_contents_and_byte_identical"
_T_G_SPY = "test_select_r_receives_the_entrants_p_units"
_T_G_REAL = "test_realized_means_must_match_the_row"
_T_G_CERT1 = "test_certificate_problems_stop_first"
_T_G_RDR = "test_reader_violations_stop"
_T_G_RND = "test_renderer_violations_stop"
_T_G_LOOK = "test_lookup_and_parse_failures_and_not_qualified"
_T_G_STAT = "test_invalid_not_computed_and_lookup_not_computed"
_T_G_NONE = "test_all_models_without_records_is_not_computed"
_T_G_CERT = "test_certificate_problems"
_T_G_KEYS = "test_certificate_must_hold_every_key"
_T_G_WRITE = "test_run_gate_writes_once"
_T_G_VARIED = "test_varied_go_matches_independent_computation"
_T_G_VER = "test_whole_run_version_mismatch_stops"
_T_G_ACC = "test_accounting_is_copied_into_the_gate"
# test_scorer.py
_T_S_FX24 = "test_fixture_diffs_main_matches_the_registered_table_at_r24"
_T_S_BLA = "test_bl_a_checks_each_pair_not_the_unit_sum"
_T_S_BLA_INV = "test_fixture_bl_a_violation_makes_invalid"
_T_S_EST = "test_established_names_pairs_with_fixtures"
_T_S_NEG = "test_calibrated_negative_and_subset"
_T_S_ENV = "test_envelope_boundary_is_strict"
_T_S_EXCL = "test_model_exclusions_keep_k_and_not_qualified"
_T_S_NOREC = "test_no_records_is_not_computed"
_T_S_INV = "test_invalid_reasons_come_first"
_T_S_RND = "test_renderer_checks_on_the_main_units"
_T_S_GATE = "test_scorer_read_gate_contract"
_T_S_SEAL = "test_seal_problems"
_T_S_E2E = "test_score_end_to_end_byte_identical"
_T_S_INV_FILES = "test_score_invalid_on_seal_fixture_and_certificate"
# test_stats.py (第 1 段の witness)
_T_ST_UNIT = "test_unit_values_known_solution"
_T_ST_WORST = "test_worst_p_units_signs"
_T_ST_SENS = "test_sensitivity_uses_a_low_b_high"
_T_ST_EST = "test_decide_established"
_T_ST_NEG = "test_decide_calibrated_negative_and_subset"
_T_ST_NQ = "test_decide_not_qualified_below_three"
_T_ST_CONC = "test_decide_concentration_floor_and_ceiling"
_T_ST_K = "test_decide_k_consistency_value_errors"
_T_ST_PARSE = "test_parse_rule_boundaries_exact_fractions"
_T_ST_FAM = "test_parse_rule_uses_each_family_pair"
_T_ST_QUAL = "test_qualify_order"
_T_ST_NT = "test_n_tests"
_T_ST_CAND = "test_r_candidates_and_budget"
_T_ST_ALLOC = "test_allocation_negative_cases"
_T_ST_BOTH = "test_select_r_both"
_T_ST_PONLY = "test_select_r_power_only"
_T_ST_STOP = "test_select_r_stop_power"
_T_ST_SKEW = "test_negative_injection_skewed_clip_keeps_pair_means_zero"
_T_ST_SEAL = "test_read_stage2_main_r_checks_seal"

_PG = "pilot_gate"
_SC = "scorer"
_ST = "stats"

MUTANTS_2: tuple[Mutant, ...] = (
    # ---- pilot gate
    _m(
        "g01 証明書が全 KILLED でなくても通す",
        _PG,
        '    if cert.get("all_killed") is not True:',
        "    if False:",
        (_T_G_CERT,),
        "HIGH-5: 証明書の照合",
    ),
    _m(
        "g02 証明書の version を見ない",
        _PG,
        '    if cert.get("version") != CERT_VERSION:',
        "    if False:",
        (_T_G_CERT,),
        "版 pre_pilot",
    ),
    _m(
        "g03 証明書の key の集合を見ない",
        _PG,
        "    if set(shas) != want_keys:",
        "    if not set(shas) <= want_keys:",
        (_T_G_KEYS,),
        "CR-3: key が 1 つの証明書",
    ),
    _m(
        "g04 証明書の sha を照合しない",
        _PG,
        "        if got != want:\n",
        "        if False:\n",
        (_T_G_CERT,),
        "変わった依存",
    ),
    _m(
        "g05 証明書の違反で止めない",
        _PG,
        "    violations = [*cert_problems, *run.violations]",
        "    violations = [*run.violations]",
        (_T_G_CERT1,),
        "§G.2-1: STOP (records)",
    ),
    _m(
        "g06 run 全体の版の違いで止めない",
        _PG,
        "    if not violations and statuses == {rc.R_INVALID_VERSION}:",
        "    if False:",
        (_T_G_VER,),
        "CR-6",
    ),
    _m(
        "g07 renderer の機械検査を外す",
        _PG,
        "            for k, vs in s3o.all_violations(units).items()\n            for v in vs\n        ]\n    if violations:\n        return stop_records(",
        "            for k, vs in {}.items()\n            for v in vs\n        ]\n    if violations:\n        return stop_records(",
        (_T_G_RND,),
        "§G.2-1: renderer の検査",
    ),
    _m(
        "g08 invalid を not_computed と数える",
        _PG,
        '        return {"status": M_INVALID, "reason": f"{sr.status}: {sr.reason}"}, None',
        '        return {"status": M_NOT_COMPUTED, "reason": f"{sr.status}: {sr.reason}"}, None',
        (_T_G_STAT,),
        "§F-1 のモデル単位の INVALID",
    ),
    _m(
        "g09 M0 の欠けを不合格に数える",
        _PG,
        '        return {"status": M_LOOKUP_NOT_COMPUTED, "reason": "M0 rows incomplete"}, None',
        '        return {"status": stats.REASON_LOOKUP, "reason": "M0 rows incomplete"}, None',
        (_T_G_STAT,),
        "M0 の欠けは lookup 不能 (不合格と分ける)",
    ),
    _m(
        "g10 lookup の合否を常に真に",
        _PG,
        '        lookup_ok=lookup["passed"] is True,',
        "        lookup_ok=True,",
        (_T_G_LOOK,),
        "§A.2-1: M0 の lookup",
    ),
    _m(
        "g11 envelope を pilot の最大にする",
        _PG,
        "        env = stats.parse_rule(mp.bot_counts, mp.bot_n)[1]",
        "        env = stats.parse_rule(mp.bot_counts, mp.bot_n)[1] * 2",
        (_T_G_GO,),
        "§F-3: min(1/5, 最大 + 1/20)",
    ),
    _m(
        "g12 entrants を逆順に stack する",
        _PG,
        "    pilot_p = np.stack([p_by_model[m] for m in entrants])",
        "    pilot_p = np.stack([p_by_model[m] for m in reversed(entrants)])",
        (_T_G_VARIED,),
        "CR-2: worst_pair の名前",
    ),
    _m(
        "g13 worst_pair の添字を入れ替える",
        _PG,
        '    out["worst_pair"] = [entrants[sel.pair[0]], entrants[sel.pair[1]]]',
        '    out["worst_pair"] = [entrants[sel.pair[1]], entrants[sel.pair[0]]]',
        (_T_G_VARIED,),
        "CR-2",
    ),
    _m(
        "g14 (2) の再評価の乱数をずらす",
        _PG,
        "        pilot_p, k_tests, row.r, np.random.default_rng([stats.NEG_SEED, row.r]), n_sims",
        "        pilot_p, k_tests, row.r, np.random.default_rng([stats.NEG_SEED, row.r + 1]), n_sims",
        (_T_G_VARIED,),
        "MEDIUM-6: 同じ乱数で再評価",
    ),
    _m(
        "g15 再評価の不一致を見ない",
        _PG,
        "    if neg.calibrated != row.neg_calibrated or neg.p != row.p_negative:",
        "    if False:",
        (_T_G_REAL,),
        "監査値の整合",
        _raised(),
    ),
    _m(
        "g16 入場 < 3 を NOT_QUALIFIED にしない",
        _PG,
        '        out["gate"] = G_NOT_QUALIFIED if computed else G_NOT_COMPUTED',
        '        out["gate"] = G_NOT_COMPUTED',
        (_T_G_LOOK,),
        "§G.2-3",
    ),
    _m(
        "g17 全欠測を NOT_QUALIFIED にする",
        _PG,
        '        models[m]["status"] not in (M_NOT_COMPUTED, M_INVALID) for m in rc.MODELS',
        '        models[m]["status"] not in (M_INVALID,) for m in rc.MODELS',
        (_T_G_NONE,),
        "§F-2: 全欠測は not_computed",
    ),
    _m(
        "g18 K を入場数で数えない",
        _PG,
        '        "K": stats.n_tests(len(entrants)),',
        '        "K": stats.n_tests(len(rc.MODELS)),',
        (_T_G_STAT,),
        "§D: K = M(M − 1)",
    ),
    _m(
        "g19 accounting を写さない",
        _PG,
        '        "accounting": None if accounting is None else dict(accounting),',
        '        "accounting": None,',
        (_T_G_ACC,),
        "CR-9",
    ),
    _m(
        "g20 gate.json を 2 回計算しない (上書きを許す)",
        _PG,
        '    if out.exists():\n        msg = f"refusing to overwrite {out}"\n        raise FileExistsError(msg)\n    out.parent.mkdir(parents=True, exist_ok=True)\n    out.write_bytes(texts[0]',
        "    out.parent.mkdir(parents=True, exist_ok=True)\n    out.write_bytes(texts[0]",
        (_T_G_WRITE,),
        "gate を上書きしない",
        _raised(),
    ),
    _m(
        "g21 pilot の群の分母の照合を外す",
        _PG,
        "PILOT_BOT_N: Final[int] = stats.R_PILOT * obat.N_ROOMS * len(obat.ENCODINGS)",
        "PILOT_BOT_N: Final[int] = stats.R_PILOT * obat.N_ROOMS",
        (_T_G_GO,),
        "HIGH-4: pilot の群は 144",
        _exc("ValueError", "group size 144 != 72", "model_entry"),
    ),
    # ---- scorer
    _m(
        "c01 BL-A を単位の和で検査する",
        _SC,
        "            all(v == 0 for v in _pair_sums(s, u, other_enc=False))",
        "            sum(_pair_sums(s, u, other_enc=False)) == 0",
        (_T_S_BLA,),
        "BL-A: 組ごと (Codex r1 LOW-11)",
    ),
    _m(
        "c02 定理 2 の組を同じ書き方で作る",
        _SC,
        "            enc_y = s3o.OTHER_ENCODING[enc] if other_enc else enc",
        "            enc_y = enc",
        (_T_S_BLA,),
        "定理 2 = 反対の書き方",
    ),
    _m(
        "c03 BL-A の違反を出さない",
        _SC,
        "        if not (t1 or t2):",
        "        if False:",
        (_T_S_BLA,),
        "BL-A の違反",
    ),
    _m(
        "c04 fixture の差を ≥ で数える",
        _SC,
        "            if a != b and sums[a] - sums[b] > bound",
        "            if a != b and sums[a] - sums[b] > 0",
        (_T_S_FX24,),
        "|ΔP| > Δ_min (整数の比較)",
    ),
    _m(
        "c05 fixture に陽性対照を混ぜる",
        _SC,
        "    reg = sorted(ofx.registered_policies())",
        "    reg = sorted(ofx.registered_policies())[:-1]",
        (_T_S_FX24,),
        "登録方策の全体 (29)",
    ),
    _m(
        "c06 P の和の符号を逆に",
        _SC,
        "        sums[name] = al - anti  # P = sums / (2 n_cells)",
        "        sums[name] = anti - al  # P = sums / (2 n_cells)",
        (_T_S_FX24,),
        "P = (C_al − C_anti) / 2",
    ),
    _m(
        "c07 gate の envelope を照合しない",
        _SC,
        '            or Fraction(env.get("numerator", 0), env.get("denominator", 1)) != want_env',
        "            or False",
        (_T_S_GATE,),
        "envelope を ⊥ の数から復元して照合",
        _raised(),
    ),
    _m(
        "c08 gate の K を照合しない",
        _SC,
        "    if type(k) is not int or k != stats.n_tests(len(want)):",
        "    if type(k) is not int:",
        (_T_S_GATE,),
        "K",
        _raised(),
    ),
    _m(
        "c09 封印の key を照合しない",
        _SC,
        "        if shas.get(key) is None or seal.get(key) != shas[key]:",
        "        if shas.get(key) is None:",
        (_T_S_SEAL,),
        "HIGH-5: 第 2 段の封印",
    ),
    _m(
        "c10 封印が無くても通す",
        _SC,
        '        return ["manifest_main.json (stage-2 seal) is missing"]',
        "        return []",
        (_T_S_SEAL,),
        "封印の欠け",
    ),
    _m(
        "c11 fixture の再計算と照合しない",
        _SC,
        '    if fixture_bytes != json_text(_jsonable(fixtures)).encode("utf-8"):',
        "    if False:",
        (_T_S_INV_FILES,),
        "§J: fixture_diffs_main の byte 照合",
    ),
    _m(
        "c12 証明書の照合を外す",
        _SC,
        "    pre += pg.certificate_problems(certificate, root)\n",
        "",
        (_T_S_INV_FILES,),
        "HIGH-5",
    ),
    _m(
        "c13 本走の renderer の検査を外す",
        _SC,
        "            for k, vs in s3o.all_violations(units).items()\n            for v in vs\n        ]\n    by_model = run.by_model()",
        "            for k, vs in {}.items()\n            for v in vs\n        ]\n    by_model = run.by_model()",
        (_T_S_RND,),
        "§F-1: renderer の検査",
    ),
    _m(
        "c14 入場集合との一致を見ない",
        _SC,
        "    if not reasons and set(by_model) != set(gate.entrants):",
        "    if False:",
        (_T_S_INV,),
        "本走のモデル = 入場集合",
        _exc("KeyError", "llama3.1:8b", "compute_verdict"),
    ),
    _m(
        "c15 run 全体の版の違いを INVALID にしない",
        _SC,
        "        and all(sr.status == rc.R_INVALID_VERSION for sr in by_model.values())",
        "        and False",
        (_T_S_INV,),
        "§A.1",
    ),
    _m(
        "c16 群の分母を pilot の 144 にする",
        _SC,
        "    group_n = len(obat.ENCODINGS) * obat.N_ROOMS * gate.r_main  # 12R (§F-3)",
        "    group_n = 144",
        (_T_S_ENV,),
        "HIGH-4: 12R",
        _exc("ValueError", "group size 72 != 12R = 144", "compute_verdict"),
    ),
    _m(
        "c17 envelope の除外を外す",
        _SC,
        '        if stats.envelope_exceeded(a["bot_counts"], a["bot_n"], gate.envelopes[m]):',
        "        if False:",
        (_T_S_NEG,),
        "§F-3",
    ),
    _m(
        "c18 envelope をちょうどでも外す",
        _SC,
        '        if stats.envelope_exceeded(a["bot_counts"], a["bot_n"], gate.envelopes[m]):',
        '        if any(k * gate.envelopes[m].denominator >= gate.envelopes[m].numerator * a["bot_n"] for k in a["bot_counts"]):',
        (_T_S_ENV,),
        "厳密に超えたときだけ外す",
    ),
    _m(
        "c20 全欠測を資格不足にする",
        _SC,
        "            n_entered=n_entered,\n            not_computed=True,",
        "            n_entered=n_entered,\n            not_computed=False,",
        (_T_S_NOREC,),
        "§F-2: 全モデルの記録が無ければ not_computed",
    ),
    _m(
        "c21 感度条件の入力を渡さない",
        _SC,
        "            x, gate.k_tests, halves, n_entered=n_entered, cell_counts=cnt",
        "            x, gate.k_tests, halves, n_entered=n_entered, cell_counts=None",
        (_T_S_EST,),
        "§B の感度条件",
    ),
    _m(
        "c22 split-half の半分を本走の r で作らない",
        _SC,
        "    halves = stats.half_labels(stats.main_r(gate.r_main))",
        "    halves = np.zeros(len(stats.main_r(gate.r_main)) * stats.UNITS_PER_REP, dtype=int)",
        ("test_scorer_passes_the_main_run_halves",),
        "§E: split-half",
        _exc("AssertionError", "Arrays are not equal"),
    ),
    _m(
        "c23 §M の必須の文言を落とす",
        _SC,
        '        "required_text": list(REQUIRED_TEXT),',
        '        "required_text": list(REQUIRED_TEXT[:2]),',
        (_T_S_EST,),
        "§M",
    ),
    _m(
        "c24 名指した対に fixture を併記しない",
        _SC,
        '                "fixture_pairs": fixtures["pairs_over_delta_min"],',
        '                "fixture_pairs": [],',
        (_T_S_EST,),
        "§J の併記",
    ),
    _m(
        "c25 verdict を上書きする",
        _SC,
        '    if out.exists():\n        msg = f"refusing to overwrite {out}"\n        raise FileExistsError(msg)\n    out.parent.mkdir(parents=True, exist_ok=True)\n    out.write_bytes(texts[0].encode("utf-8"))\n    return json.loads',
        '    out.parent.mkdir(parents=True, exist_ok=True)\n    out.write_bytes(texts[0].encode("utf-8"))\n    return json.loads',
        (_T_S_E2E,),
        "判定を上書きしない",
        _raised(),
    ),
    # ---- stats (第 1 段で凍結の witness と本 dir の test で捕まえる)
    _m(
        "s01 P の単位値の符号を逆に",
        _ST,
        "    return (c_al - c_anti) / 2.0\n\n\ndef t_units",
        "    return (c_anti - c_al) / 2.0\n\n\ndef t_units",
        (_T_ST_UNIT,),
        "P = (C_al − C_anti) / 2",
    ),
    _m(
        "s02 感度条件の符号を逆に",
        _ST,
        "            d = worst_p_units(cell_counts[a], -1.0, 1.0) - worst_p_units(",
        "            d = worst_p_units(cell_counts[a], 1.0, -1.0) - worst_p_units(",
        (_T_ST_SENS, "test_sensitivity_fails_when_outside_cells_can_flip"),
        "a の揃え・b の逆揃えの対外を −1",
    ),
    _m(
        "s03 split-half を見ない",
        _ST,
        "        rep.append(all(d[halves == h].mean() > DELTA_MIN for h in (0, 1)))",
        "        rep.append(True)",
        ("test_split_half_blocks_a_one_sided_difference",),
        "§E",
    ),
    _m(
        "s04 同等域を Δ_min で",
        _ST,
        "        equiv.append(s2.rejects_lower(d, -EQUIV, -2.0, level))",
        "        equiv.append(s2.rejects_lower(d, -EQUIV / 2, -2.0, level))",
        (_T_ST_NEG,),
        "同等域 ±0.10",
    ),
    _m(
        "s05 集中の分母を K に",
        _ST,
        "    level = ALPHA / (4 * n_entered)",
        "    level = ALPHA / 4",
        ("test_concentration_level_depends_on_the_entrants",),
        "§E: 各側 α / (4 n_entered)",
    ),
    _m(
        "s06 K の整合を検査しない",
        _ST,
        "        n_entered >= MIN_ENTRANTS and k_tests < n_entered * (n_entered - 1)",
        "        n_entered >= MIN_ENTRANTS and k_tests < 0",
        (_T_ST_K,),
        "§F: K ≥ n_entered (n_entered − 1)",
        _raised(),
    ),
    _m(
        "s07 parse の上限を ≤ でなく <",
        _ST,
        "    ok = top <= s2.BOT_MAX_FR and gap < s2.BOT_FAMILY_GAP_FR",
        "    ok = top < s2.BOT_MAX_FR and gap < s2.BOT_FAMILY_GAP_FR",
        (_T_ST_PARSE,),
        "§A.2-2",
    ),
    _m(
        "s08 族の対を並びをまたいで作る",
        _ST,
        "FAMILY_GROUPS: Final[tuple[tuple[int, int], ...]] = ((0, 1), (2, 3), (4, 5), (6, 7))",
        "FAMILY_GROUPS: Final[tuple[tuple[int, int], ...]] = ((0, 4), (1, 5), (2, 6), (3, 7))",
        (_T_ST_FAM, _T_ST_PARSE),
        "同じ並びの族内",
    ),
    _m(
        "s09 qualify の順を逆に",
        _ST,
        "    if not mp.lookup_ok:\n        return REASON_LOOKUP\n    if not parse_rule(mp.bot_counts, mp.bot_n)[0]:\n        return REASON_PARSE\n",
        "    if not parse_rule(mp.bot_counts, mp.bot_n)[0]:\n        return REASON_PARSE\n    if not mp.lookup_ok:\n        return REASON_LOOKUP\n",
        (_T_ST_QUAL,),
        "§A.2 の順",
    ),
    _m(
        "s10 K を対の片方向だけ",
        _ST,
        "    return n_entered * (n_entered - 1) if n_entered >= MIN_ENTRANTS else 0",
        "    return n_entered * (n_entered - 1) // 2 if n_entered >= MIN_ENTRANTS else 0",
        (_T_ST_NT,),
        "§D: 順序対",
    ),
    _m(
        "s11 R の候補を 3 の倍数に",
        _ST,
        "    step = 2 * CYCLE\n",
        "    step = CYCLE\n",
        (_T_ST_CAND,),
        "R は 6 の倍数",
    ),
    _m(
        "s12 pilot と本走の重なりを見ない",
        _ST,
        "    if set(p) & set(mn):\n",
        "    if False:\n",
        (_T_ST_ALLOC,),
        "§C",
    ),
    _m(
        "s13 (1) だけで power_and_negative",
        _ST,
        "        if row.spike.ok and row.negative_ok:",
        "        if row.spike.ok:",
        (_T_ST_PONLY,),
        "DU-3 の枝",
    ),
    _m(
        "s14 (2) の注入で clip の後の較正をしない",
        _ST,
        "    shifts = [_solve_shift_p(resid[i], st_p, st_m, target) for i in range(m)]",
        "    shifts = [target - float(resid[i].mean()) for i in range(m)]",
        (_T_ST_SKEW,),
        "Codex r1 HIGH-1 (第 1 段)",
    ),
    _m(
        "s15 段 2 の gate の封印を照合しない",
        _ST,
        '    if digest != sealed["gate_sha256"]:',
        "    if False:",
        (_T_ST_SEAL,),
        "LOW-7",
        _raised(),
    ),
    _m(
        "s16 (2) の OC の合格を MCSE なしで",
        _ST,
        "    ok = neg.calibrated and neg.p - 2.0 * mcse >= POWER_NEG",
        "    ok = neg.calibrated and neg.p >= POWER_NEG",
        ("test_negative_oc_needs_two_mcse_margin",),
        "P((2)) − 2·MCSE ≥ 0.8",
    ),
)

MUTANTS: tuple[Mutant, ...] = MUTANTS_1 + MUTANTS_2

# ---------------------------------------------------------------- meta-test

META_CASES: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
    (
        "送信前の照合 preflight を素通りに潰す",
        "plan",
        "    out: list[str] = []\n    if stage == STAGE_PILOT:",
        "    return []\n    out: list[str] = []\n    if stage == STAGE_PILOT:",
        (
            "test_preflight_rejects_swapped_order_messages",
            "test_preflight_checks_allocation_against_the_sealed_r",
        ),
    ),
    (
        "読み手の completed の検査を素通りに潰す",
        "records",
        '    name = sr.name\n    attempt = entry.get("adopted_attempt")',
        '    return []\n    name = sr.name\n    attempt = entry.get("adopted_attempt")',
        (
            "test_seed_and_prompt_are_rechecked",
            "test_records_sha_mismatch_is_a_violation",
        ),
    ),
)

# ------------------------------------------------- 証拠の記録 (pytest の plugin)


def _exception_text(exc: BaseException) -> str:
    try:
        return str(exc)
    except Exception:  # noqa: BLE001 — 文を作れない例外も記録する
        return f"<unprintable {type(exc).__name__}>"


def _chain(exc: BaseException) -> list[dict[str, object]]:
    """例外の chain (先頭 → ``__cause__`` / ``__context__``)。各例外の型の完全名・文・フレーム (ファイル名, 関数名)."""
    out: list[dict[str, object]] = []
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        frames = [
            [pathlib.PurePath(f.filename).name, f.name]
            for f in traceback.extract_tb(cur.__traceback__)
        ]
        kind = type(cur)
        out.append(
            {
                "type": f"{kind.__module__}.{kind.__qualname__}",
                "text": _exception_text(cur),
                "frames": frames,
            }
        )
        if cur.__cause__ is not None:
            cur = cur.__cause__
        else:
            cur = None if cur.__suppress_context__ else cur.__context__
    return out


def _assert_stmt(exc: BaseException, function: str) -> bool:
    """先頭の例外が witness の test ファイルの ``assert`` 文 (pytest が書き換えたもの) から出た AssertionError か.

    最後のフレームの関数名が test の関数 (``function``) と一致することも求める (B-2: test の helper の assert は数えない)。
    """
    if not isinstance(exc, AssertionError):
        return False
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return False
    last = frames[-1]
    line = (last.line or "").lstrip()
    return (
        pathlib.PurePath(last.filename).name in _TEST_FILE_NAMES
        and last.name == function
        and bool(_ASSERT_WORD.match(line))
    )


def pytest_exception_interact(node: object, call: object) -> None:
    """pytest の hook (``-p`` で harness を読み込ませたときだけ働く): 失敗ごとに証拠の記録を 1 行書く."""
    out = os.environ.get(_WITNESS_ENV)
    excinfo = getattr(call, "excinfo", None)
    if not out or excinfo is None:
        return
    exc = excinfo.value
    function = getattr(node, "originalname", None) or getattr(node, "name", "")
    _append(
        out,
        {
            "function": function,
            "param": getattr(getattr(node, "callspec", None), "id", None),
            "when": getattr(call, "when", None),
            "assert_stmt": _assert_stmt(exc, str(function)),
            "chain": _chain(exc),
        },
    )


_FINISHED_ITEMS: list[str] = []


def pytest_runtest_logfinish(nodeid: str) -> None:
    """item の setup・call・teardown が走りきるたびに呼ばれる pytest の hook."""
    _FINISHED_ITEMS.append(nodeid)


def pytest_sessionfinish(session: object, exitstatus: object) -> None:
    """session の終わりを 1 行書く pytest の hook (exitstatus・選ばれた item の数・走りきった数・打ち切りの印)."""
    out = os.environ.get(_WITNESS_ENV)
    if not out:
        return
    items = getattr(session, "items", None)
    _append(
        out,
        {
            "when": _FINISH,
            "exitstatus": int(exitstatus) if isinstance(exitstatus, int) else None,
            "collected": getattr(session, "testscollected", None),
            "failed": getattr(session, "testsfailed", None),
            "items": len(items) if isinstance(items, list) else None,
            "ran": len(_FINISHED_ITEMS),
            "stopped": bool(getattr(session, "shouldstop", False))
            or bool(getattr(session, "shouldfail", False)),
        },
    )


def _append(out: str, row: dict[str, object]) -> None:
    with pathlib.Path(out).open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=True) + "\n")


def read_records(path: pathlib.Path) -> list[dict[str, Any]]:
    """証拠の記録を読む (ensure_ascii で書いたので、行は LF だけで切れる)."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.split("\n") if line]


# ---------------------------------------------------------------- 実行


def run_env(
    env: dict[str, str], witness: pathlib.Path, cache: pathlib.Path
) -> dict[str, str]:
    """各 run の env: 証拠の置き場所・空の bytecode の置き場所・書き込みの停止 (計測を変える env は外す)."""
    out = {k: v for k, v in env.items() if k not in _DROPPED_ENV}
    out.update(
        {
            _WITNESS_ENV: str(witness),
            "PYTHONPYCACHEPREFIX": str(cache),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    return out


_DEF = re.compile(r"^(?:async )?def (test_\w+)\(", re.MULTILINE)


def index_tests(root: pathlib.Path = _REPO_ROOT) -> dict[str, str]:
    """witness の test の関数名 → test ファイル (repo 相対)。同じ名前が 2 つのファイルにあれば誤り."""
    out: dict[str, str] = {}
    for rel in _witness_test_files(root):
        for name in _DEF.findall((root / rel).read_text(encoding="utf-8")):
            if name in out:
                msg = f"test name {name} defined twice ({out[name]}, {rel})"
                raise ValueError(msg)
            out[name] = rel
    return out


def _files_for(expect: frozenset[str], index: dict[str, str]) -> list[str]:
    missing = sorted(n for n in expect if n not in index)
    if missing:
        msg = f"expected tests not found: {missing}"
        raise KeyError(msg)
    return sorted({index[n] for n in expect})


def _run_tests(
    env: dict[str, str], files: list[str], root: pathlib.Path = _REPO_ROOT
) -> tuple[int, set[str], bool, list[dict[str, Any]]]:
    """test ファイルを、harness を plugin として読み込ませて実行する.

    返り値 = (exit code, 落ちた test (関数名), collection error, 証拠の記録)。
    """
    fd, name = tempfile.mkstemp(prefix="bs3_witness_", suffix=".jsonl")
    os.close(fd)
    witness = pathlib.Path(name)
    cache = pathlib.Path(tempfile.mkdtemp(prefix="bs3_pycache_"))
    try:
        proc = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-rfE",
                "-p",
                "no:cacheprovider",
                "-p",
                _PLUGIN,
                *files,
            ],
            cwd=str(root),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=run_env(env, witness, cache),
            check=False,
            timeout=_TEST_TIMEOUT_S,
        )
        records = read_records(witness)
    finally:
        witness.unlink(missing_ok=True)
        shutil.rmtree(cache, ignore_errors=True)
    out = proc.stdout or ""
    failed = {str(r.get("function")) for r in records if r.get("when") in _PHASES}
    collect_error = (
        "ERROR collecting" in out
        or "Interrupted" in out
        or any(r.get("when") == "collect" for r in records)
    )
    return proc.returncode, failed, collect_error, records


# 公開の certification に、手元の path (OS のユーザー名を含む) とメモリの address を残さない (O_time と同じ)
_LOCAL_TEXT = (
    (
        re.compile(
            r"(?:[A-Za-z]:)?[\\/]+(?:Users|home)[\\/]+"
            r"(?:[^\\/'\"\n]*?[^\\/'\"\s](?=[\\/])|[^\\/'\"\s]+)",
            re.IGNORECASE,
        ),
        "<home>",
    ),
    (re.compile(r"/root(?=[\\/'\"\s]|$)"), "<home>"),
    (re.compile(r"pytest-of-[^\\/'\"\s]+"), "pytest-of-<user>"),
    (re.compile(r"(?<= at )0x[0-9A-Fa-f]{8,}"), "0x?"),
    (re.compile(r"(?<=\.\.\.)[0-9A-Fa-f]{6,}(?=>)"), "?"),
)
_PATH_END = r"(?![\w.-])"


def _local_names() -> list[tuple[str, str]]:
    bs = chr(92)
    found: list[tuple[str, str]] = []
    for get, placeholder in (
        (tempfile.gettempdir, "<tmp>"),
        (lambda: str(pathlib.Path.home()), "<home>"),
    ):
        try:
            found.append((get(), placeholder))
        except (OSError, RuntimeError, KeyError):
            continue
    pairs: dict[str, str] = {}
    for path, placeholder in found:
        for form in (path, path.replace(bs, "/"), path.replace(bs, bs + bs)):
            if len(form) > 3:  # noqa: PLR2004 — ドライブだけの path は消さない
                pairs.setdefault(form, placeholder)
    return sorted(pairs.items(), key=lambda kv: len(kv[0]), reverse=True)


def _local_user() -> str:
    try:
        user = getpass.getuser()
    except (OSError, KeyError, ImportError):
        return ""
    return user if len(user) >= 3 else ""  # noqa: PLR2004


def redact(text: str) -> str:
    """要約に書く文から、手元の tmp・home の path・ユーザー名・メモリの address を消す."""
    for name, placeholder in _local_names():
        text = re.sub(
            re.escape(name) + _PATH_END, placeholder, text, flags=re.IGNORECASE
        )
    user = _local_user()
    if user:
        text = re.sub(
            rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])",
            "<user>",
            text,
            flags=re.IGNORECASE,
        )
    for pattern, placeholder in _LOCAL_TEXT:
        text = pattern.sub(placeholder, text)
    return text


def _summary(record: dict[str, Any], link: dict[str, Any]) -> dict[str, object]:
    """照合に使った証拠 (DD-12 H4: 証明書の読み手が登録の条件と ``failed`` への所属を検査し直せる形).

    ``assert_stmt`` は記録の判定、``frames`` は照合した例外の (ファイル名, 関数名) の列 (``via`` の照合に使う)。
    要約の文は先頭 300 字 (登録の ``text`` はどれも先頭にある)。
    """
    return {
        "function": record.get("function"),
        "param": record.get("param"),
        "when": record.get("when"),
        "assert_stmt": record.get("assert_stmt") is True,
        "type": link.get("type"),
        "text": redact(str(link.get("text", "")))[:300],
        "frames": [list(f) for f in link.get("frames") or ()],
    }


def witnessed(
    w: Witness, expect: frozenset[str], records: list[dict[str, Any]]
) -> dict[str, object] | None:
    """期待 test の記録に ``w`` の証拠があれば、その要約を返す (無ければ None)."""
    for record in records:
        if record.get("function") not in expect or record.get("when") != w.when:
            continue
        if w.item is not None and record.get("param") != w.item:
            continue
        if w.item is None and not w.assert_stmt and record.get("param") is not None:
            continue
        chain = record.get("chain") or []
        if w.assert_stmt:
            head = chain[0] if chain else {}
            if record.get("assert_stmt") is True and (
                w.text is None or w.text in str(head.get("text", ""))
            ):
                return _summary(record, head)
            continue
        for link in chain:
            kind = str(link.get("type", ""))
            frames = [list(f) for f in link.get("frames") or ()]
            if (
                (w.exc is None or kind == w.exc or kind.endswith("." + w.exc))
                and (w.text is None or w.text in str(link.get("text", "")))
                and (
                    w.via is None
                    or any(f[0] in _TARGET_FILES and f[1] == w.via for f in frames)
                )
            ):
                return _summary(record, link)
    return None


def finished_with_failures(code: int, records: list[dict[str, Any]]) -> bool:
    """Test の失敗 (exit 1) で pytest が最後まで走ったか (session の終わりの記録がちょうど 1 つ・打ち切りなし)."""
    finish = [r for r in records if r.get("when") == _FINISH]
    if code != 1 or len(finish) != 1:
        return False
    done = finish[0]
    items, ran = done.get("items"), done.get("ran")
    return (
        done.get("exitstatus") == 1
        and done.get("stopped") is False
        and type(items) is int
        and items == ran
    )


def status_of(
    mut: Mutant,
    code: int,
    failed: set[str],
    records: list[dict[str, Any]],
    *,
    collect: bool,
) -> str:
    """変異の判定 (3 通り): SURVIVED / 理由が違う (WRONG_REASON ほか) / KILLED."""
    if code == -1:
        return "TIMEOUT"
    if code == 0:
        return "SURVIVED"
    if collect:
        return "COLLECTION_ERROR"
    if not finished_with_failures(code, records):
        return "ABNORMAL_EXIT"
    if not failed:
        return "NO_FAILURE_RECORD"
    return (
        "KILLED"
        if witnessed(mut.witness, mut.expect, records) is not None
        else "WRONG_REASON"
    )


def anchor_problems(sources: dict[str, str]) -> list[str]:
    """全変異と meta-test の置換前文字列が対象に 1 回ずつ現れ、置換で内容が変わり、置換後も構文が通ること."""
    out = []
    cases = [(m.label, m.target, m.old, m.new) for m in MUTANTS]
    cases += [(f"meta: {c[0]}", c[1], c[2], c[3]) for c in META_CASES]
    for label, target, old, new in cases:
        if target not in sources:
            out.append(f"{label}: unknown target {target!r}")
            continue
        src = sources[target]
        n = src.count(old)
        if n != 1 or old == new:
            out.append(f"{label}: {'NO_OP' if old == new else f'ANCHOR x{n}'}")
            continue
        try:
            compile(src.replace(old, new, 1), _TARGETS[target], "exec")
        except SyntaxError as exc:
            out.append(f"{label}: SYNTAX {exc}")
    labels = [m.label for m in MUTANTS] + [c[0] for c in META_CASES]
    if len(set(labels)) != len(labels):
        out.append("labels are not unique")
    try:
        index = index_tests()
        for m in MUTANTS:
            _files_for(m.expect, index)
        for c in META_CASES:
            _files_for(frozenset(c[4]), index)
    except (KeyError, ValueError) as exc:
        out.append(f"tests: {exc}")
    return out


def _sources(root: pathlib.Path = _REPO_ROOT) -> dict[str, str]:
    """対象の文 (bytes をそのまま decode。``read_text`` は CRLF を LF に変えて worker の置換と食い違う)."""
    return {k: (root / rel).read_bytes().decode("utf-8") for k, rel in _TARGETS.items()}


def crlf_files(root: pathlib.Path = _REPO_ROOT) -> list[str]:
    """CRLF を含む固定対象 (証明書の sha は LF の checkout と一致しなければならない)."""
    return [rel for rel in pinned_files() if b"\r\n" in (root / rel).read_bytes()]


def _copy_tree() -> pathlib.Path:
    """複製ツリー (repo の外の一時 dir): scripts・test・pytest の設定."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="bs3d_tree_"))
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(_REPO_ROOT / "scripts", tmp / "scripts", ignore=skip)
    (tmp / "tests").mkdir()
    for name in ("__init__.py", "conftest.py"):
        shutil.copy2(_REPO_ROOT / "tests" / name, tmp / "tests" / name)
    shutil.copytree(_REPO_ROOT / _TEST_DIR, tmp / _TEST_DIR, ignore=skip)
    (tmp / _STATS_DIR).mkdir()
    for name in ("__init__.py", "conftest.py", "test_stats.py"):
        shutil.copy2(_REPO_ROOT / _STATS_DIR / name, tmp / _STATS_DIR / name)
    for rel in _INPUTS:
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_REPO_ROOT / rel, tmp / rel)
    shutil.copy2(_REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    return tmp


def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pinned_files() -> list[str]:
    """写しの一致を見るファイル: 対象・witness の test dir の全 .py・harness."""
    tests = sorted(
        p.relative_to(_REPO_ROOT).as_posix()
        for p in (_REPO_ROOT / _TEST_DIR).glob("*.py")
    )
    return [*_TARGETS.values(), *tests, *_DEPENDENCIES, _HARNESS_REL]


class WorkerError(RuntimeError):
    """worker の複製が使えない (写しが repo と違う・対照が緑でない)。変異の判定をしない."""


def run_meta(env: dict[str, str]) -> list[dict[str, object]]:
    """複製ツリーで検査関数を素通りに潰し、依存する test が実際に落ちることを見る."""
    rows: list[dict[str, object]] = []
    tmp = _copy_tree()
    try:
        files = _witness_test_files(tmp)
        code, failed, collect_error, _ = _run_tests(env, files, tmp)
        if code != 0 or collect_error:
            msg = f"meta-test の対照 (無変異の複製) が緑でない: {sorted(failed)}"
            raise RuntimeError(msg)
        for label, target, old, new, expect in META_CASES:
            path = tmp / _TARGETS[target]
            original = path.read_bytes()
            src = original.decode("utf-8")
            if src.count(old) != 1:
                msg = f"meta anchor not unique: {label}"
                raise RuntimeError(msg)
            path.write_bytes(src.replace(old, new, 1).encode("utf-8"))
            try:
                code, failed, collect_error, records = _run_tests(env, files, tmp)
            finally:
                path.write_bytes(original)
            ok = (
                finished_with_failures(code, records)
                and not collect_error
                and set(expect) <= set(failed)
            )
            rows.append(
                {
                    "label": label,
                    "target": _TARGETS[target],
                    "status": "FAILED_AS_EXPECTED" if ok else "NOT_AS_EXPECTED",
                    "expected_all_of": sorted(expect),
                    "failed": sorted(failed),
                }
            )
            print(f"meta: {label:56s} {rows[-1]['status']}", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rows


def run_controls(env: dict[str, str], mutants: list[Mutant]) -> list[list[str]]:
    """変異の run が回す test ファイルの組それぞれを、無変異の複製で単独に回して緑を確かめる.

    対照の全ファイルの run が緑でも、部分集合を単独で回すと順序依存で落ちる test は、無変異でも落ちて
    偽の KILLED になる (code-reviewer MEDIUM)。返り値は確かめた組の一覧 (証明書に残す)。
    """
    tmp = _copy_tree()
    try:
        index = index_tests(tmp)
        sets = sorted({tuple(_files_for(m.expect, index)) for m in mutants})
        for files in sets:
            code, failed, collect, _ = _run_tests(env, list(files), tmp)
            if code != 0 or collect:
                msg = f"対照 (無変異) の組 {list(files)} が単独で緑でない: {sorted(failed)}"
                raise WorkerError(msg)
            print(f"control: {' '.join(files)} green", flush=True)
        return [list(f) for f in sets]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _mutant_row(
    mut: Mutant,
    code: int,
    failed: set[str],
    records: list[dict[str, Any]],
    *,
    collect: bool,
) -> dict[str, object]:
    return {
        "label": mut.label,
        "target": _TARGETS[mut.target],
        "status": status_of(mut, code, failed, records, collect=collect),
        "expected_any_of": sorted(mut.expect),
        "expected_witness": mut.witness.as_dict(),
        "why": mut.why,
        "failed": sorted(failed),
        "witnessed_by": witnessed(mut.witness, mut.expect, records),
    }


def _discovery(records: list[dict[str, Any]]) -> list[str]:
    out = []
    for r in records:
        if r.get("when") not in _PHASES:
            continue
        head = (r.get("chain") or [{}])[0]
        out.append(
            f"    {r.get('function')}[{r.get('param')}] {r.get('when')} "
            f"assert={r.get('assert_stmt')} {head.get('type')}: "
            f"{redact(str(head.get('text', '')))[:140]!r}"
        )
    return out


def _worker(
    env: dict[str, str],
    todo: queue.Queue[Mutant],
    originals: dict[str, bytes],
    want: dict[str, str],
    rows: dict[str, dict[str, object]],
    *,
    discover: bool,
) -> None:
    """1 つの複製ツリーで、対照 (無変異) → queue の変異を 1 つずつ.

    変異は複製の対象にだけ書き、各 run の後に元の bytes に戻す。repo のファイルは書き換えない。
    """
    tmp = _copy_tree()
    try:
        copied = {rel: _sha(tmp / rel) for rel in want}
        if copied != want:
            msg = (
                f"複製が repo と違う: {sorted(k for k in want if copied[k] != want[k])}"
            )
            raise WorkerError(msg)
        code, failed, collect, _ = _run_tests(env, _witness_test_files(tmp), tmp)
        if code != 0 or collect:
            msg = f"対照 (無変異の複製) が緑でない: {sorted(failed)}"
            raise WorkerError(msg)
        index = index_tests(tmp)
        while True:
            try:
                mut = todo.get_nowait()
            except queue.Empty:
                return
            target = tmp / _TARGETS[mut.target]
            original = originals[mut.target]
            src = original.decode("utf-8")
            if src.count(mut.old) != 1:
                # 置換が起きないまま走らせると無変異の run を SURVIVED と数える (CRLF の作業ツリーで起きた)
                msg = f"{mut.label}: anchor x{src.count(mut.old)} in the bytes"
                raise WorkerError(msg)
            target.write_bytes(src.replace(mut.old, mut.new, 1).encode("utf-8"))
            try:
                try:
                    files = _files_for(mut.expect, index)
                except KeyError:
                    if not discover:
                        raise
                    files = _witness_test_files(
                        tmp
                    )  # 開発用: まだ無い test は全ファイルで探す
                code, failed, collect, records = _run_tests(env, files, tmp)
            except subprocess.TimeoutExpired:
                code, failed, collect, records = -1, set(), False, []
            finally:
                target.write_bytes(original)
            row = _mutant_row(mut, code, failed, records, collect=collect)
            rows[mut.label] = row
            lines = [f"{mut.label:60s} {row['status']}"]
            if discover:
                lines += _discovery(records)
            print("\n".join(lines), flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_mutants(
    env: dict[str, str],
    mutants: list[Mutant],
    originals: dict[str, bytes],
    want: dict[str, str],
    workers: int,
    *,
    discover: bool = False,
) -> list[dict[str, object]]:
    """変異を ``workers`` 個の複製ツリーで並列に判定する。返り値は登録の順."""
    todo: queue.Queue[Mutant] = queue.Queue()
    for mut in mutants:
        todo.put(mut)
    rows: dict[str, dict[str, object]] = {}
    n = max(1, min(workers, len(mutants)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
        futures = [
            pool.submit(_worker, env, todo, originals, want, rows, discover=discover)
            for _ in range(n)
        ]
        errors = [f.exception() for f in futures]
    problems = [e for e in errors if e is not None]
    if problems:
        raise problems[0]
    missing = [m.label for m in mutants if m.label not in rows]
    if missing:
        msg = f"判定されなかった変異がある: {missing}"
        raise WorkerError(msg)
    return [rows[m.label] for m in mutants]


def certificate(
    want: dict[str, str],
    meta: list[dict[str, object]],
    rows: list[dict[str, object]],
    controls: list[list[str]],
) -> dict[str, object]:
    """証明書の中身 (key の形は module の docstring)."""
    target = {
        pathlib.PurePath(rel).name: want[rel]
        for rel in [*_TARGETS.values(), _HARNESS_REL]
    }
    target.update(
        {
            "tests/" + rel.removeprefix(_TEST_DIR + "/"): sha
            for rel, sha in want.items()
            if rel.startswith(_TEST_DIR + "/")
        }
    )
    target.update({f"deps/{rel}": want[rel] for rel in _DEPENDENCIES})
    return {
        "version": _VERSION,
        "scope": (
            "段 3-2 の plan・driver・records・units・pilot gate・scorer・stats "
            "(prereg §J、本走前の certification)"
        ),
        "target_sha256": target,
        "witness_tests_sha256": {
            rel: sha
            for rel, sha in want.items()
            if rel.startswith(_TEST_DIR + "/") or rel == _STATS_WITNESS
        },
        "dependencies_sha256": {rel: want[rel] for rel in _DEPENDENCIES},
        "targets": dict(_TARGETS),
        "meta_test": meta,
        "control_file_sets": controls,
        "mutants": rows,
        "all_killed": all(r["status"] == "KILLED" for r in rows),
    }


def main(argv: list[str] | None = None) -> int:  # noqa: C901, PLR0912, PLR0915
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=pathlib.Path, default=None)
    ap.add_argument(
        "--only", default=None, help="label の接頭辞 (カンマ区切り、開発用)"
    )
    ap.add_argument("--anchors", action="store_true", help="置換前文字列の検査だけ")
    ap.add_argument(
        "--discover",
        action="store_true",
        help="失敗の記録を出す (開発用、証明書は書かない)",
    )
    ap.add_argument("--workers", type=int, default=4, help="複製ツリーの数")
    args = ap.parse_args(argv)
    # Windows の端末 (cp932) で ≥ 等を出して落ちない (log は UTF-8 で残す)
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    problems = anchor_problems(_sources())
    problems += [f"{rel}: CRLF (LF にしてから回す)" for rel in crlf_files()]
    if args.discover and not args.anchors:
        problems = [p for p in problems if not p.startswith("tests: ")]
    if args.anchors or problems:
        for p in problems:
            print(p)
        n = len(MUTANTS) + len(META_CASES)
        print(f"anchors: {n - len(problems)} / {n} OK")
        return 1 if problems else 0

    env = dict(os.environ, PYTHONUTF8="1")
    originals = {k: (_REPO_ROOT / rel).read_bytes() for k, rel in _TARGETS.items()}
    want = {rel: _sha(_REPO_ROOT / rel) for rel in pinned_files()}

    prefixes = () if args.only is None else tuple(args.only.split(","))
    mutants = [m for m in MUTANTS if args.only is None or m.label.startswith(prefixes)]
    try:
        meta = run_meta(env) if args.only is None and not args.discover else []
        controls = run_controls(env, mutants)
        rows = run_mutants(
            env, mutants, originals, want, args.workers, discover=args.discover
        )
    except (WorkerError, RuntimeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    restored = all(_sha(_REPO_ROOT / rel) == want[rel] for rel in _TARGETS.values())
    unchanged = all(_sha(_REPO_ROOT / rel) == sha for rel, sha in want.items())
    survived = [r for r in rows if r["status"] == "SURVIVED"]
    wrong = [r for r in rows if r["status"] not in ("KILLED", "SURVIVED")]
    meta_ok = bool(meta) and all(m["status"] == "FAILED_AS_EXPECTED" for m in meta)
    print("---- 判定 (3 通り)")
    print("対照 (無変異): 緑")
    print(f"変異が捕まらなかった (SURVIVED): {len(survived)}")
    for r in survived:
        print(f"  {r['label']}")
    print(
        "落ちたが理由が違う (WRONG_REASON / COLLECTION_ERROR / TIMEOUT / "
        f"ABNORMAL_EXIT / NO_FAILURE_RECORD): {len(wrong)}"
    )
    for r in wrong:
        print(f"  {r['label']} {r['status']} failed={r['failed']}")
    print(f"KILLED: {len(rows) - len(survived) - len(wrong)} / {len(rows)}")
    print(f"meta-test: {'ok' if meta_ok else 'NOT ok'}")
    print(f"source restored (sha256 match): {restored}")
    print(f"test / harness unchanged during the run: {unchanged}")
    all_killed = not survived and not wrong and meta_ok
    if args.out is not None:
        if args.only is not None or args.discover:
            print("ERROR: --only / --discover の結果は certification にしない")
            return 2
        if not (all_killed and restored and unchanged):
            print(
                "certification を書かない (全 KILLED・meta-test 成立・原状復帰のときだけ書く)"
            )
        else:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(
                certificate(want, meta, rows, controls), indent=2, ensure_ascii=False
            )
            args.out.write_bytes((text + "\n").encode("utf-8"))
            print(f"wrote {args.out}")
    print("MUTATION CHECK DONE", flush=True)  # completion marker (log の先頭に探す)
    if not restored:
        print("ERROR: 対象ファイルが原状復帰していない")
        return 2
    if not unchanged:
        print("ERROR: 実行中に test または harness が変わった")
        return 2
    if args.only is not None or args.discover:
        return 0 if not survived and not wrong else 1
    return 0 if all_killed else 1


if __name__ == "__main__":
    sys.exit(main())
