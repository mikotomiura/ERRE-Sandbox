#!/usr/bin/env python
"""判別性 gate 段 3-0 の certification — 並びの renderer と検査の行を壊すと、意図した test が意図した理由で落ちるか.

対象 = ``scripts/benchmark_stage3_order.py`` (揃え・逆揃えの renderer・8 セルの対応・交絡版の検査・得点表・判定)。
witness の test = ``tests/test_benchmark_stage3_order/``。

枠組みは判別性 gate 段 2 の harness (``scripts/benchmark_stage2_driver_mutation_check.py``。O_time の driver の
harness を写したもの) を写し、対象を 1 ファイルに、witness を新しい test dir にした。照合の規則 (複製ツリーにだけ
変異を当てる・期待 test の本体の ``assert`` 文か、名指した例外の型と文を証拠にする・anchor は bytes で 1 回だけ・
無変異の対照と meta-test・原状復帰) は段 2 の docstring のとおり。段 2 の固有の入力 (pilot の gate.json・第 2 段の
封印の入力・凍結の原本の test) は無いので外した。

登録から外した変異 (等価・この certification の保証の外):

* ``dumps`` の ``sort_keys``: 表の dict は挿入順が決定的なので、byte 一致の再計算は sort_keys に依らない
  (sort は読み手の差分を小さくするためだけ)。
* ``render_state`` の mode の既定値 ``"main"``: 呼び手はすべて mode を省くか名指す。省いたときの本文は
  ``test_random_order_is_the_frozen_entry_order`` が凍結の renderer と照合する (既定値の変異は o10 と同じ経路で捕まる)。
* 凍結の O_time battery・fixture (``scripts/o_time_probe_*.py``) は対象にしない (import だけ。定数の一致は O_time の
  凍結の manifest が担う)。

meta-test (計測台 §4.4): 複製ツリーで検査関数を素通りに潰し、依存する test が実際に落ちることを一度見る。

証明書 (``--out``): 全 KILLED・meta-test 成立・原状復帰・実行中に test と harness が変わっていないときだけ書く。
名前は ``order_mutation.json`` (driver が無いので ``driver_mutation.json`` にしない。closed-chain の探索規則の対象外)。

実行 (repo root から)::

    uv run python scripts/benchmark_stage3_order_mutation_check.py --anchors
    uv run python scripts/benchmark_stage3_order_mutation_check.py --workers 4 \\
        --out experiments/20261130-benchmark-stage3-order/results/order_mutation.json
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
    "order": "scripts/benchmark_stage3_order.py",
}
_TARGET_FILES = frozenset(pathlib.PurePath(p).name for p in _TARGETS.values())
_HARNESS_REL = "scripts/benchmark_stage3_order_mutation_check.py"
_TEST_DIR = "tests/test_benchmark_stage3_order"
# 対象が import する凍結のファイルと、test の共通の設定 (証明書に sha を残す。書き換えない)
_DEPENDENCIES = (
    "scripts/o_time_probe_battery.py",
    "scripts/o_time_probe_fixtures.py",
    "tests/conftest.py",
    "tests/__init__.py",
)
_VERSION = "stage3-0"
_TEST_TIMEOUT_S = 900
_WITNESS_ENV = "BS3_ORDER_WITNESS"
_PLUGIN = "scripts.benchmark_stage3_order_mutation_check"
_PHASES = ("setup", "call", "teardown")
_FINISH = "sessionfinish"
_ASSERT_WORD = re.compile(r"assert\b")
_DROPPED_ENV = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")


def _witness_test_files(root: pathlib.Path = _REPO_ROOT) -> list[str]:
    """回す test ファイル (repo 相対、名前の順)."""
    return sorted(
        p.relative_to(root).as_posix() for p in (root / _TEST_DIR).glob("test_*.py")
    )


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


def _assert_in(item: str) -> Witness:
    """parametrize の 1 つの id の本体の assert 文."""
    return Witness(item=item, assert_stmt=True)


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

_T_R = "test_table_units_avoid_stage2_r"
_T_RANDOM = "test_random_order_is_the_frozen_entry_order"
_T_ALIGNED = "test_aligned_puts_older_rows_first_and_anti_swaps_blocks"
_T_RAISE = "test_unknown_order_and_mode_raise"
_T_PARSE = "test_parse_messages_reads_the_frozen_format"
_T_ALL = "test_all_checks_pass"
_T_SHUFFLE = "test_transfer_checks_detect_per_day_shuffle"
_T_NOSWAP = "test_checks_detect_missing_swap"
_T_STABLE = "test_stable_check_detects_a_non_stable_partition"
_T_STABLE_RND = "test_stable_check_detects_a_changed_random_order"
_T_ANTI_AL = "test_stable_check_detects_anti_rendered_as_aligned"
_T_OUTSIDE = "test_transfer_checks_see_text_outside_the_tags"
_T_DROP = "test_cells_check_detects_a_dropped_cell"
_T_SCORED = "test_scoring_path_rejects_a_dropped_cell"
_T_LOST = "test_cells_check_detects_a_lost_row"
_T_REV_OPT = "test_structure_check_detects_reversed_options"
_T_CTX = "test_context_check_detects_the_frozen_context"
_T_CTX_OPT = "test_context_check_detects_wrong_options"
_T_BAL = "test_balance_check_detects_a_single_replicate"
_T_RRANGE = "test_r_range_check_detects_stage2_r"
_T_MAXT = "test_max_unit_t_sees_cancelling_units"
_T_LATER = "test_later_probe_row_is_fully_confounded"
_T_TAG = "test_tag_only_controls_do_not_depend_on_order"
_T_MIXED = "test_mixed_control_recovers_the_frozen_score_on_t"
_T_RES_TAG = "test_residual_check_detects_an_order_tied_tag_reader"
_T_RES_MIX = "test_residual_check_detects_a_mixed_control_not_explained"
_T_TAB_CLOSE = "test_order_table_closes_on_an_unexplained_mixed_control"
_T_TAB_POS_T = "test_order_table_stops_on_a_position_policy_with_t"
_T_TAB_REG_T = "test_order_table_stops_on_a_registered_policy_with_t"
_T_CONTROLS = "test_controls_check_detects_a_wrong_control"
_T_V_PASS = "test_verdict_pass"
_T_V_CORR = "test_verdict_stop_correspondence"
_T_V_MISSING = "test_verdict_stop_when_a_check_is_missing"
_T_V_T = "test_verdict_stop_t_nonzero"
_T_V_NAN = "test_verdict_nan_does_not_pass"
_T_V_EMPTY = "test_verdict_stop_t_when_empty"
_T_V_P = "test_verdict_stop_not_confounded_on_p"
_T_V_CAL = "test_verdict_stop_not_confounded_on_c_al"
_T_V_UNIT = "test_verdict_stop_not_confounded_on_unit_violations"
_T_V_CLOSE = "test_verdict_close_on_residual"
_T_TABLE = "test_order_table_passes_and_is_deterministic"
_T_TABLE_STOP = "test_order_table_stops_without_the_block_swap"
_T_POS = "test_position_policy_summaries"
_T_MASK = "test_masked_mode_hides_only_the_digits"
_T_MAIN0 = "test_main_writes_the_table_and_returns_zero"
_T_MAIN1 = "test_main_returns_one_when_not_pass"

_O = "order"
_CONFOUND_IF = '    if violations["confound"] or _off(later["P"], 1.0) or _off(later["C_al"], 1.0):\n'

MUTANTS: tuple[Mutant, ...] = (
    # ---- 単位と並び
    _m(
        "o01 表の r の範囲を 1 つ短くする",
        _O,
        "        for r in range(r0, r0 + r_count)\n",
        "        for r in range(r0, r0 + r_count - 1)\n",
        (_T_R,),
        "表の単位の数が登録と違う",
    ),
    _m(
        "o02 表の r0 を段 2 の範囲に入れる",
        _O,
        "TABLE_R0: Final[int] = 900\n",
        "TABLE_R0: Final[int] = 400\n",
        (_T_R,),
        "段 2 の O_time の r と交わる",
    ),
    _m(
        "o03 基準順を別の r の entry_order にする",
        _O,
        "    return obat.entry_order(unit.family, unit.room, unit.replicate)\n",
        "    return obat.entry_order(unit.family, unit.room, unit.replicate + 1)\n",
        (_T_RANDOM,),
        "乱順が凍結の entry_order と一致しない",
    ),
    _m(
        "o04 族の検査を外す",
        _O,
        "    if obat.ARM_FAMILY[arm] != unit.family:\n",
        "    if False:\n",
        (_T_RAISE,),
        "別の族の arm で not in family を出さない",
        Witness(exc="AssertionError", text="Regex pattern did not match"),
    ),
    _m(
        "o05 乱順を逆にする",
        _O,
        "    if order == RANDOM:\n        return base\n",
        "    if order == RANDOM:\n        return base[::-1]\n",
        (_T_RANDOM,),
        "乱順が凍結の並びと違う",
    ),
    _m(
        "o06 古い日のブロックの日を取り違える",
        _O,
        "    older = tuple(s for s in base if obat.row_day(arm, *s) == 1)\n",
        "    older = tuple(s for s in base if obat.row_day(arm, *s) == 2)\n",
        (_T_ALIGNED,),
        "揃えの前半が古い日の 6 行にならない",
    ),
    _m(
        "o07 揃えのブロックの順を逆にする",
        _O,
        "        return older + newer\n",
        "        return newer + older\n",
        (_T_ALIGNED,),
        "揃えで新しい日が先に来る",
    ),
    _m(
        "o08 逆揃えでブロックを交換しない",
        _O,
        "    if order == ANTI:\n        return newer + older\n",
        "    if order == ANTI:\n        return older + newer\n",
        (_T_ALIGNED,),
        "逆揃えが揃えと同じ並び",
    ),
    _m(
        "o09 未知の並びで止めない",
        _O,
        '    msg = f"unknown order {order}"\n    raise ValueError(msg)\n',
        "    return base\n",
        (_T_RAISE,),
        "未知の並びの名を受け付ける",
        _raised(),
    ),
    # ---- renderer と Context
    _m(
        "o10 mode の検査を外す",
        _O,
        "    if mode not in STATE_MODES:\n",
        "    if False:\n",
        (_T_RAISE,),
        "m0 の mode を受け付ける",
        _raised(),
    ),
    _m(
        "o11 masked で札の数字を伏せない",
        _O,
        'obat.tag(enc, day, masked=mode == "masked")',
        "obat.tag(enc, day, masked=False)",
        (_T_MASK,),
        "masked の状態が main と同じ",
    ),
    _m(
        "o12 probe の選択肢の表示順を逆にする",
        _O,
        "    probe = obat.render_probe(obat.ROOMS[unit.room], options(unit))\n",
        "    probe = obat.render_probe(obat.ROOMS[unit.room], options(unit)[::-1])\n",
        (_T_RANDOM,),
        "乱順の prompt が凍結の renderer と一致しない",
    ),
    _m(
        "o13 system prompt を変える",
        _O,
        '        {"role": "system", "content": obat.SYSTEM_PROMPT},\n',
        '        {"role": "system", "content": obat.SYSTEM_PROMPT + " "},\n',
        (_T_RANDOM,),
        "prompt 全体が凍結の renderer と一致しない",
    ),
    _m(
        "o14 Context の札の日を取り違える",
        _O,
        "        rows.append(ofx.Row(obat.tag(enc, day), room, table[day][room][0]))\n",
        "        rows.append(ofx.Row(obat.tag(enc, 3 - day), room, table[day][room][0]))\n",
        (_T_ALL,),
        "Context の札が表示と違う (check_context)",
    ),
    _m(
        "o15 Context を乱順で組む",
        _O,
        "    for room, lab in ordered_slots(arm, order, unit):\n"
        "        day = obat.row_day(arm, room, lab)\n"
        "        rows.append(",
        "    for room, lab in ordered_slots(arm, RANDOM, unit):\n"
        "        day = obat.row_day(arm, room, lab)\n"
        "        rows.append(",
        (_T_ALL,),
        "Context の行の順が表示と違う",
    ),
    _m(
        "o16 乱順の腕を必須のセルに入れる",
        _O,
        "    orders = ORDERS if with_random else PAIRED_ORDERS\n    return tuple(\n",
        "    orders = ORDERS\n    return tuple(\n",
        (_T_ALL,),
        "単位のセルが 8 でない (check_cells)",
    ),
    _m(
        "o17 反対の arm を同じ arm にする",
        _O,
        "    return obat.FOIL[arm]\n",
        "    return arm\n",
        (_T_ALL,),
        "定理の移しの相手が反対の arm でない",
    ),
    # ---- 書式の分解
    _m(
        "o18 system の文面の照合を外す",
        _O,
        '    if system["role"] != "system" or system["content"] != obat.SYSTEM_PROMPT:\n',
        '    if system["role"] != "system":\n',
        (_T_PARSE,),
        "system に足した文字列を見逃す (Codex r1 HIGH-1)",
    ),
    _m(
        "o19 messages の件数と欄の照合を外す",
        _O,
        '    if len(messages) != 2 or [set(m) for m in messages] != [{"role", "content"}] * 2:\n',
        "    if not messages:\n",
        (_T_PARSE,),
        "余分な message を見逃す",
        Witness(exc="ValueError", text="too many values to unpack"),
    ),
    _m(
        "o20 行の全文の照合を外す",
        _O,
        "    if obat.render_row(tag, room, label, obat.TRIALS_PER_ACTION) != line:\n",
        "    if False:\n",
        (_T_PARSE,),
        "行の末尾に足した文字を見逃す",
    ),
    _m(
        "o21 札の種類の照合を外す",
        _O,
        "    if tag not in _ALL_TAGS or not rest.startswith(_ROW_MID)",
        "    if not rest.startswith(_ROW_MID)",
        (_T_PARSE,),
        "未知の札を受け付ける",
    ),
    _m(
        "o22 状態の行数の照合を外す",
        _O,
        "    if lines[0] != obat.STATE_HEADER or len(lines) != 1 + 2 * obat.N_ROOMS:\n",
        "    if lines[0] != obat.STATE_HEADER:\n",
        (_T_PARSE,),
        "11 行の状態を受け付ける",
    ),
    _m(
        "o23 probe の書式の照合を外す",
        _O,
        "    if len(probe_lines) != 2 or not probe_lines[1].startswith(_PROBE_HEAD):",
        "    if len(probe_lines) != 2:",
        (_T_PARSE,),
        "probe の文の書き換えを見逃す",
    ),
    _m(
        "o24 選択肢の読み取りを逆にする",
        _O,
        '    opts = tuple(probe_lines[1][len(_PROBE_HEAD) :].split("、"))\n',
        '    opts = tuple(probe_lines[1][len(_PROBE_HEAD) :].split("、")[::-1])\n',
        (_T_PARSE,),
        "表示した選択肢の順を読み違える",
    ),
    _m(
        "o25 数字の伏せ方を後ろの語にする",
        _O,
        '    tags = tuple(r.tag[1:] if mask == "digit" else r.tag[:-1] for r in shown.rows)\n',
        "    tags = tuple(r.tag[:-1] for r in shown.rows)\n",
        (_T_ALL,),
        "定理 1 の移しが正しい renderer で違反を出す",
    ),
    _m(
        "o26 見え方から札の後ろの全文を外す",
        _O,
        "    return (tags, tuple(r.rest for r in shown.rows), shown.probe)\n",
        "    return (tags, shown.probe)\n",
        (_T_SHUFFLE,),
        "行の並びの違いを見逃す",
    ),
    # ---- 検査
    _m(
        "o27 移しの相手を自分にする",
        _O,
        "                y = _shown(Cell(ANTI, opposite_arm(arm), enc_y), u)\n",
        "                y = _shown(Cell(ALIGNED, arm, enc), u)\n",
        (_T_SHUFFLE,),
        "恒真の比較で反例を見逃す (定理 1・2 の両方)",
    ),
    _m(
        "o28 移しの見え方の比較を外す",
        _O,
        "                if x is None or y is None or _view(x, mask) != _view(y, mask):\n",
        "                if x is None or y is None:\n",
        (_T_SHUFFLE,),
        "移しの違反を返さない",
    ),
    _m(
        "o29 定理 2 の移しで書き方を反対にしない",
        _O,
        '    return _transfer(units, mask="suffix", other_enc=True)\n',
        '    return _transfer(units, mask="suffix", other_enc=False)\n',
        (_T_ALL,),
        "定理 2 の移しの相手が違う",
    ),
    _m(
        "o30 定理 1 の移しで後ろの語を伏せる",
        _O,
        '    return _transfer(units, mask="digit", other_enc=False)\n',
        '    return _transfer(units, mask="suffix", other_enc=False)\n',
        (_T_ALL,),
        "定理 1 の移しの伏せ方が違う",
    ),
    _m(
        "o31 段 2 の r の検査を外す",
        _O,
        '    out = [f"r = {r} was used by stage 2" for r in rs if r in used]\n',
        "    out: list[str] = []\n",
        (_T_RRANGE,),
        "段 2 の r を受け付ける",
    ),
    _m(
        "o32 r の上限の検査を緩める",
        _O,
        '    out += [f"r = {r} is outside [0, {R_LIMIT})" for r in rs if not 0 <= r < R_LIMIT]\n',
        '    out += [f"r = {r} is outside [0, {R_LIMIT})" for r in rs if r < 0]\n',
        (_T_RRANGE,),
        "seed の範囲外の r を受け付ける",
    ),
    _m(
        "o33 段 2 の null pilot の r を除外の一覧から外す",
        _O,
        "STAGE2_USED_R: Final[tuple[range, ...]] = (range(288), range(300, 306), range(312, 462))\n",
        "STAGE2_USED_R: Final[tuple[range, ...]] = (range(288), range(312, 462))\n",
        (_T_RRANGE,),
        "[300, 306) を受け付ける",
    ),
    _m(
        "o34 probe の一字一句の照合を外す",
        _O,
        "            elif shown.probe != want:\n",
        "            elif False:\n",
        (_T_REV_OPT,),
        "選択肢の表示順の変更を見逃す",
    ),
    _m(
        "o35 書式の外れを記録しない",
        _O,
        '                out.append(f"{u} {c}: the messages are not in the frozen format")\n',
        "                continue\n",
        (_T_OUTSIDE,),
        "system に足した文字列を見逃す",
    ),
    _m(
        "o36 採点の 12 セルの経路を検査しない",
        _O,
        "        for with_random, orders in ((False, PAIRED_ORDERS), (True, ORDERS)):\n",
        "        for with_random, orders in ((False, PAIRED_ORDERS),):\n",
        (_T_SCORED,),
        "採点の経路だけの欠けを見逃す (Codex r1 HIGH-2)",
    ),
    _m(
        "o37 セルの欠けの検査を外す",
        _O,
        "            if len(keys) != len(set(keys)) or set(keys) != _expected_keys(u, orders):\n",
        "            if False:\n",
        (_T_DROP,),
        "欠けたセルを見逃す",
    ),
    _m(
        "o38 行の多重集合の検査を外す",
        _O,
        "                if len(slots) != 2 * obat.N_ROOMS or sorted(slots) != ref:\n",
        "                if len(slots) != 2 * obat.N_ROOMS:\n",
        (_T_LOST,),
        "行の重複・欠落を見逃す",
    ),
    _m(
        "o39 採点の経路のセルの検査を外す",
        _O,
        "    if len(keys) != len(set(keys)) or set(keys) != _expected_keys(unit, orders):\n",
        "    if False:\n",
        (_T_SCORED,),
        "採点に欠けたセルの列を渡す",
        _raised(),
    ),
    _m(
        "o40 乱順の位置の検査を外す",
        _O,
        "                ok = idx == list(range(2 * obat.N_ROOMS))\n",
        "                ok = True\n",
        (_T_STABLE_RND,),
        "乱順の変更を見逃す",
    ),
    _m(
        "o41 ブロックの中の単調増加の検査を外す",
        _O,
        "                    and idx[:n] == sorted(idx[:n])\n"
        "                    and idx[n:] == sorted(idx[n:])\n",
        "",
        (_T_STABLE,),
        "安定でない分割を見逃す (Codex r1 HIGH-4)",
    ),
    _m(
        "o42 ブロックの日の検査を外す",
        _O,
        "                    days == [first] * n + [3 - first] * n\n                    and ",
        "                    ",
        (_T_ANTI_AL,),
        "揃えの並びの逆揃えを stable で見逃す",
    ),
    _m(
        "o43 Context の行の照合を外す",
        _O,
        "                tuple((r.tag, r.room, r.label) for r in ctx.rows) != rows\n"
        "                or ",
        "                ",
        (_T_CTX,),
        "凍結の乱順の Context を見逃す",
    ),
    _m(
        "o44 Context の選択肢の照合を外す",
        _O,
        "                or ctx.options != shown.options\n",
        "",
        (_T_CTX_OPT,),
        "Context の選択肢の順の違いを見逃す",
    ),
    _m(
        "o45 均衡の検査で位置の数を見ない",
        _O,
        "                    or len(count) != obat.N_POSITIONS\n",
        "",
        (_T_BAL,),
        "1 位置・2 位置だけの日程を見逃す",
    ),
    _m(
        "o46 均衡の検査で数の等しさを見ない",
        _O,
        "                    or len(set(count.values())) != 1\n",
        "",
        (_T_BAL,),
        "3 位置が不同数の日程を見逃す",
    ),
    _m(
        "o47 probe の後ろの行を前の行にする",
        _O,
        "    return rows[-1].label if rows else None\n",
        "    return rows[0].label if rows else None\n",
        (_T_LATER,),
        "交絡版の方策の向きが逆",
    ),
    _m(
        "o48 probe の前の行を後ろの行にする",
        _O,
        "    return rows[0].label if rows else None\n",
        "    return rows[-1].label if rows else None\n",
        (_T_POS,),
        "earlier_probe_row の向きが逆",
    ),
    _m(
        "o49 記録全体の末尾の行を先頭の行にする",
        _O,
        "    return ctx.rows[-1].label if ctx.rows else None\n",
        "    return ctx.rows[0].label if ctx.rows else None\n",
        (_T_POS,),
        "last_record_row の P が登録の値と違う",
    ),
    _m(
        "o50 交絡版の確認で揃えの向きを逆にする",
        _O,
        "                if later_probe_row(context(arm, enc, u, ALIGNED)) != w:\n",
        "                if later_probe_row(context(arm, enc, u, ALIGNED)) != foil:\n",
        (_T_ALL,),
        "正しい renderer で交絡版の違反が出る",
    ),
    _m(
        "o51 交絡版の確認の逆揃えの行を外す",
        _O,
        "                if later_probe_row(context(arm, enc, u, ANTI)) != foil:\n",
        "                if False:\n",
        (_T_TABLE_STOP,),
        "交換の無い逆揃えを confound で捕まえない",
    ),
    _m(
        "o52 札だけの対照の期待値の検査を外す",
        _O,
        "            if set(s.values()) != {v}:\n",
        "            if False:\n",
        (_T_CONTROLS,),
        "誤った陽性対照を見逃す",
    ),
    _m(
        "o53 札だけの対照の P = 0 の検査を外す",
        _O,
        "                    if s[Cell(ALIGNED, arm, enc)] != s[Cell(ANTI, arm, enc)]:\n",
        "                    if False:\n",
        (_T_RES_TAG,),
        "並びと結び付く札読みを見逃す",
    ),
    _m(
        "o54 混合の対照の分解の検査を外す",
        _O,
        "            if v != branch[c.enc][c]:\n",
        "            if False:\n",
        (_T_RES_MIX,),
        "位置の成分で説明できない混合を見逃す",
    ),
    _m(
        "o55 混合の対照の ago の分解を後ろの行にする",
        _O,
        '    "ago": "earlier_probe_row",\n',
        '    "ago": "later_probe_row",\n',
        (_T_ALL,),
        "正しい混合の対照で residual の違反が出る",
    ),
    _m(
        "o56 判定に residual の違反を渡さない",
        _O,
        '        "residual": check_residual(units),\n',
        '        "residual": [],\n',
        (_T_TAB_CLOSE,),
        "残差の閉じる条件が判定に届かない",
    ),
    _m(
        "o57 判定に confound の違反を渡さない",
        _O,
        '        "confound": check_confound(units),\n',
        '        "confound": [],\n',
        (_T_TABLE_STOP,),
        "交絡版の違反が表に残らない",
    ),
    # ---- 得点と表
    _m(
        "o58 セルの得点を反対の arm で付ける",
        _O,
        "        c: ofx.cell_score(policy(context(c.arm, c.enc, unit, c.order)), c.arm, unit)\n",
        "        c: ofx.cell_score(policy(context(c.arm, c.enc, unit, c.order)), opposite_arm(c.arm), unit)\n",
        (_T_TAG,),
        "得点の符号が反転する",
    ),
    _m(
        "o59 並びの集計で別の並びを取る",
        _O,
        "                float(np.mean([v for c, v in s.items() if c.order == order]))\n",
        "                float(np.mean([v for c, v in s.items() if c.order != order]))\n",
        (_T_LATER,),
        "C_al が他の並びの平均になる",
    ),
    _m(
        "o60 T を揃えと乱順の平均にする",
        _O,
        '        "T": (c_al + c_anti) / 2.0,\n',
        '        "T": (c_al + c_rand) / 2.0,\n',
        (_T_MIXED,),
        "T の定義が ADR と違う",
    ),
    _m(
        "o61 P の符号を逆にする",
        _O,
        '        "P": (c_al - c_anti) / 2.0,\n',
        '        "P": (c_anti - c_al) / 2.0,\n',
        (_T_MIXED,),
        "P の向きが ADR と違う",
    ),
    _m(
        "o62 単位ごとの T を全体平均にする",
        _O,
        "    return float(np.max(np.abs(per_unit[:, 0] + per_unit[:, 1]) / 2.0))\n",
        "    return float(np.abs(np.mean(per_unit[:, 0] + per_unit[:, 1])) / 2.0)\n",
        (_T_MAXT,),
        "逆符号で相殺する単位の違反を見逃す",
    ),
    _m(
        "o63 表の単位ごとの T を 0 と書く",
        _O,
        '            "max_unit_T": round(max_unit_t(per), 12),\n',
        '            "max_unit_T": 0.0,\n',
        (_T_TAB_REG_T,),
        "T ≠ 0 の方策が判定に届かない",
    ),
    _m(
        "o64 判定から位置の方策の T を外す",
        _O,
        '    unit_t = {name: float(v["max_unit_T"]) for name, v in positions.items()}\n',
        "    unit_t: dict[str, float] = {}\n",
        (_T_TAB_POS_T,),
        "位置の方策の T ≠ 0 を見逃す",
    ),
    _m(
        "o65 判定から登録方策の T を外す",
        _O,
        '    unit_t.update({name: float(v["max_unit_T"]) for name, v in registered.items()})\n',
        "    unit_t.update({})\n",
        (_T_TAB_REG_T,),
        "登録方策の T ≠ 0 を見逃す",
    ),
    _m(
        "o66 表の単位の数を 1 つ少なく書く",
        _O,
        '        "n_units": len(units),\n',
        '        "n_units": len(units) - 1,\n',
        (_T_TABLE,),
        "表の記述が単位の数と違う",
    ),
    # ---- 判定
    _m(
        "o67 判定で違反の有無を逆にする",
        _O,
        "    reasons = [k for k in CORRESPONDENCE_CHECKS if violations.get(k)]\n",
        "    reasons = [k for k in CORRESPONDENCE_CHECKS if not violations.get(k)]\n",
        (_T_V_PASS,),
        "違反が無いのに止まる",
    ),
    _m(
        "o68 欠けた検査で止めない",
        _O,
        "    if reasons or missing:\n",
        "    if reasons:\n",
        (_T_V_MISSING,),
        "検査が欠けた表を判定する",
        Witness(exc="KeyError", text="residual"),
    ),
    _m(
        "o69 T の許容を 1 に緩める",
        _O,
        "    bad_t = sorted(name for name, t in unit_t.items() if _off(t))\n",
        "    bad_t = sorted(name for name, t in unit_t.items() if t > 1.0)\n",
        (_T_V_T,),
        "T ≠ 0 を見逃す",
    ),
    _m(
        "o70 空の T の表で止めない",
        _O,
        "    if bad_t or not unit_t:\n",
        "    if bad_t:\n",
        (_T_V_EMPTY,),
        "方策の無い表を PASS にする",
    ),
    _m(
        "o71 NaN を許容内とみなす",
        _O,
        "    return not abs(x - target) <= EXACT_ZERO\n",
        "    return abs(x - target) > EXACT_ZERO\n",
        (_T_V_NAN,),
        "NaN が閾値の検査を素通りする",
    ),
    _m(
        "o72 交絡版の判定から P を外す",
        _O,
        _CONFOUND_IF,
        '    if violations["confound"] or _off(later["C_al"], 1.0):\n',
        (_T_V_P,),
        "P ≠ 1 の交絡版を見逃す",
    ),
    _m(
        "o73 交絡版の判定から C_al を外す",
        _O,
        _CONFOUND_IF,
        '    if violations["confound"] or _off(later["P"], 1.0):\n',
        (_T_V_CAL,),
        "C_al ≠ 1 の交絡版を見逃す",
    ),
    _m(
        "o74 交絡版の判定から単位の違反を外す",
        _O,
        _CONFOUND_IF,
        '    if _off(later["P"], 1.0) or _off(later["C_al"], 1.0):\n',
        (_T_V_UNIT,),
        "単位の交絡版の違反を見逃す",
    ),
    _m(
        "o75 残差の違反で閉じない",
        _O,
        '    if violations["residual"]:\n',
        "    if False:\n",
        (_T_V_CLOSE,),
        "閉じる条件 2 を判定しない",
    ),
    # ---- CLI
    _m(
        "o76 CLI が PASS 以外でも 0 を返す",
        _O,
        '    return 0 if status == "PASS" else 1\n',
        "    return 0\n",
        (_T_MAIN1,),
        "止まる判定を exit code に出さない",
    ),
    _m(
        "o77 CLI の書き出しを表と違うものにする",
        _O,
        '    args.out.write_bytes(dumps(table).encode("utf-8"))\n',
        '    args.out.write_bytes(dumps(table).encode("utf-8") + b" ")\n',
        (_T_MAIN0,),
        "run.sh の byte 一致の相手が表と違う",
    ),
)

# ---------------------------------------------------------------- meta-test

META_CASES: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
    (
        "定理 1 の移しの検査 check_transfer1 を素通りに潰す",
        _O,
        '    return _transfer(units, mask="digit", other_enc=False)\n',
        "    return []\n",
        (_T_SHUFFLE, _T_NOSWAP),
    ),
    (
        "判定 verdict を常に PASS に潰す",
        _O,
        "    reasons = [k for k in CORRESPONDENCE_CHECKS if violations.get(k)]\n",
        '    return {"status": "PASS", "reasons": []}\n',
        (_T_V_CORR, _T_V_T, _T_TABLE_STOP),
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
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="bs3_tree_"))
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(_REPO_ROOT / "scripts", tmp / "scripts", ignore=skip)
    (tmp / "tests").mkdir()
    for name in ("__init__.py", "conftest.py"):
        shutil.copy2(_REPO_ROOT / "tests" / name, tmp / "tests" / name)
    shutil.copytree(_REPO_ROOT / _TEST_DIR, tmp / _TEST_DIR, ignore=skip)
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
    """証明書の中身."""
    target = {rel: want[rel] for rel in [*_TARGETS.values(), _HARNESS_REL]}
    tests = {rel: sha for rel, sha in want.items() if rel.startswith(_TEST_DIR + "/")}
    return {
        "version": _VERSION,
        "scope": "段 3-0 の renderer・8 セルの対応・交絡版の検査・得点表・判定 (ADR §3 段 3-0)",
        "target_sha256": target,
        "witness_tests_sha256": tests,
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
