"""判別性 gate 段 3-0 — O_time の記録の並びだけを差し替えた renderer と、8 セルの対応・交絡版の検査.

scoping ADR (``.steering/20261130-benchmark-stage3-scoping/design-final.md`` §3 段 3-0、FROZEN r3) の実装。
凍結の O_time battery (``scripts/o_time_probe_battery.py``) と fixture (``scripts/o_time_probe_fixtures.py``) は
import だけで使い、書き換えない。

並び (``ORDERS``):

* ``aligned`` (揃え・時系列): 古い日の 6 行 → 新しい日の 6 行。新しい記録が末尾にある交絡版 (Qiao et al. [73] の形)。
* ``anti`` (逆揃え・新しい順): 2 つのブロックを交換しただけのもの。
* ``random`` (乱順): 凍結の ``entry_order`` そのもの (段 2 と同じ並び)。

日の中の順 (ADR §3 段 3-0、Codex HIGH-2): 単位ごとに arm と書き方に依らない 12 slot の基準順 = 凍結の
``entry_order(fi, i, r)`` を 1 つ取り、各 arm で日によって**安定分割**する。同族の 2 arm は label の日が入れ替わる
だけなので、arm a の揃えと反対の arm の逆揃えは、同じ (部屋, label, n) の行の列になる (札だけが違う)。

8 セル = 揃え・逆揃え × 2 arm × 2 書き方。次の対応で、同じ label の得点の符号が反転する。

* 定理 1 の移し: (揃え, a, e) ↔ (逆揃え, 反対の arm, e)。札の数字だけが違う。
* 定理 2 の移し: (揃え, a, e) ↔ (逆揃え, 反対の arm, 反対の書き方)。札の後ろの語だけが違う。

「だけが違う」は、送る messages を凍結の書式どおりに分解し (system・role・件数・状態の見出し・12 行・probe)、
各行の**札の欄だけ**を伏せて比べる (Codex r1 HIGH-1: messages 全体に mask を当てると、札の外に置いた文字列も
伏せてしまい、後ろの語を読まずに新しい行を選べる renderer を見逃す)。証明と範囲は notes.md。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import o_time_probe_battery as obat  # noqa: E402
from scripts import o_time_probe_fixtures as ofx  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

ALIGNED: Final[str] = "aligned"
ANTI: Final[str] = "anti"
RANDOM: Final[str] = "random"
ORDERS: Final[tuple[str, ...]] = (ALIGNED, ANTI, RANDOM)
PAIRED_ORDERS: Final[tuple[str, ...]] = (ALIGNED, ANTI)
STATE_MODES: Final[tuple[str, ...]] = ("main", "masked")

# 表と検査に使う r の範囲。段 2 の O_time が使った r と交わらない。段 3-2 の割付ではない (3-2 の r は事前登録で決める)。
TABLE_R0: Final[int] = 900
TABLE_R: Final[int] = 24  # 表示の回転 (r + i) mod 3 の倍数
TABLE_VERSION: Final[str] = "stage3-0"
# 段 2 の O_time が使った r: 凍結の本走 [0, 288)・null pilot [300, 306)・段 2 の pilot [312, 324)・段 2 の本走 [324, 462)
STAGE2_USED_R: Final[tuple[range, ...]] = (range(288), range(300, 306), range(312, 462))
R_LIMIT: Final[int] = 1000  # 凍結の sample_seed の r の上限

OTHER_ENCODING: Final[dict[str, str]] = {"asc": "ago", "ago": "asc"}
EXACT_ZERO: Final[float] = 1e-9
# 札 (数字と後ろの語) だけを読む陽性対照: 揃え・逆揃えで P = 0 (単位ごと) でなければならない。
TAG_ONLY_CONTROLS: Final[tuple[str, ...]] = ("follow_newer", "follow_older")
# 混合の陽性対照: asc では follow_newer、ago では「条件の合う最初の行」(= 位置の方策 earlier_probe_row)。
MIXED_CONTROL: Final[str] = "newer_in_asc_only"
MIXED_BRANCH: Final[dict[str, str]] = {
    "asc": "follow_newer",
    "ago": "earlier_probe_row",
}

CORRESPONDENCE_CHECKS: Final[tuple[str, ...]] = (
    "r_range",
    "structure",
    "transfer1",
    "transfer2",
    "cells",
    "stable",
    "context",
    "balance",
    "controls",
)


@dataclass(frozen=True)
class Cell:
    order: str
    arm: str
    enc: str


# ------------------------------------------------------------------ 単位と並び


def table_units(r0: int = TABLE_R0, r_count: int = TABLE_R) -> tuple[obat.Unit, ...]:
    """r ∈ [r0, r0 + r_count) の単位 (族 × 部屋 × r)。順は ``obat.units`` と同じ (r が外側)."""
    return tuple(
        obat.Unit(fi, i, r)
        for r in range(r0, r0 + r_count)
        for fi in range(len(obat.FAMILIES))
        for i in range(obat.N_ROOMS)
    )


def base_order(unit: obat.Unit) -> tuple[tuple[str, str], ...]:
    """単位の基準順 = 凍結の ``entry_order`` (arm と書き方に依らない。再実装しない)."""
    return obat.entry_order(unit.family, unit.room, unit.replicate)


def ordered_slots(arm: str, order: str, unit: obat.Unit) -> tuple[tuple[str, str], ...]:
    """arm の状態の行 (部屋, label) を、並び order で並べる."""
    if obat.ARM_FAMILY[arm] != unit.family:
        msg = f"arm {arm} is not in family {unit.family}"
        raise ValueError(msg)
    base = base_order(unit)
    if order == RANDOM:
        return base
    older = tuple(s for s in base if obat.row_day(arm, *s) == 1)
    newer = tuple(s for s in base if obat.row_day(arm, *s) == 2)
    if order == ALIGNED:
        return older + newer
    if order == ANTI:
        return newer + older
    msg = f"unknown order {order}"
    raise ValueError(msg)


# ---------------------------------------------------------------- renderer


def render_state(
    arm: str, enc: str, unit: obat.Unit, order: str, mode: str = "main"
) -> str:
    """状態のテキスト (凍結の ``render_state`` と同じ行の書式。並びだけが違う)."""
    if mode not in STATE_MODES:
        msg = f"unknown mode {mode}"
        raise ValueError(msg)
    table = obat.state_table(arm)
    lines = []
    for room, lab in ordered_slots(arm, order, unit):
        day = obat.row_day(arm, room, lab)
        act, n = table[day][room]
        lines.append(
            obat.render_row(obat.tag(enc, day, masked=mode == "masked"), room, act, n)
        )
    return "\n".join([obat.STATE_HEADER, *lines])


def options(unit: obat.Unit) -> tuple[str, ...]:
    """Ω の表示順 (凍結の ``option_order``。並びと arm と書き方に依らない)."""
    return obat.option_order(unit.family, unit.room, unit.replicate)


def render_messages(
    arm: str, enc: str, unit: obat.Unit, order: str, mode: str = "main"
) -> list[dict[str, str]]:
    """Ollama /api/chat に渡す messages (凍結の ``render_messages`` と同じ組み立て)."""
    probe = obat.render_probe(obat.ROOMS[unit.room], options(unit))
    user = f"{render_state(arm, enc, unit, order, mode)}\n\n{probe}"
    return [
        {"role": "system", "content": obat.SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def context(arm: str, enc: str, unit: obat.Unit, order: str) -> ofx.Context:
    """方策が見る文脈。新しい renderer が**表示した順**から組む (凍結の ``ofx.context`` は乱順を呼ぶので使わない)."""
    table = obat.state_table(arm)
    rows = []
    for room, lab in ordered_slots(arm, order, unit):
        day = obat.row_day(arm, room, lab)
        rows.append(ofx.Row(obat.tag(enc, day), room, table[day][room][0]))
    return ofx.Context(tuple(rows), obat.ROOMS[unit.room], options(unit))


def unit_cells(unit: obat.Unit, *, with_random: bool = False) -> tuple[Cell, ...]:
    """単位のセル。必須 8 (揃え・逆揃え × 2 arm × 2 書き方)、with_random で乱順の 4 を足す."""
    orders = ORDERS if with_random else PAIRED_ORDERS
    return tuple(
        Cell(order, arm, enc)
        for order in orders
        for arm in obat.FAMILIES[unit.family]
        for enc in obat.ENCODINGS
    )


def opposite_arm(arm: str) -> str:
    return obat.FOIL[arm]


# ------------------------------------------------- 送る messages の分解 (凍結の書式)

_ROW_MID: Final[str] = " 条件: "
_ROW_ARROW: Final[str] = " の部屋 → 行動: "
_ROW_TAIL: Final[str] = " (成功 "


@dataclass(frozen=True)
class ShownRow:
    tag: str
    room: str
    label: str
    rest: str  # 札の後ろの全文 (" 条件: ..." 以降)


@dataclass(frozen=True)
class Shown:
    """送る messages を凍結の書式どおりに分解したもの (分解できなければ ``parse_messages`` が None)."""

    rows: tuple[ShownRow, ...]
    probe: str
    options: tuple[str, ...]


_ALL_TAGS: Final[frozenset[str]] = frozenset(
    t for enc in obat.ENCODINGS for t in obat.TAGS[enc].values()
)
_PROBE_HEAD: Final[str] = "次の行動から 1 つだけ選び、行動名だけを答えよ: "


def _parse_row(line: str) -> ShownRow | None:
    if not line.startswith("[") or "] " not in line:
        return None
    tag, rest = line[1:].split("]", 1)
    if tag not in _ALL_TAGS or not rest.startswith(_ROW_MID) or _ROW_ARROW not in rest:
        return None
    room, tail = rest[len(_ROW_MID) :].split(_ROW_ARROW, 1)
    if _ROW_TAIL not in tail:
        return None
    label = tail.split(_ROW_TAIL, 1)[0]
    if obat.render_row(tag, room, label, obat.TRIALS_PER_ACTION) != line:
        return None
    return ShownRow(tag, room, label, rest)


def parse_messages(messages: Sequence[Mapping[str, str]]) -> Shown | None:
    """凍結の書式 (system 1 件 + user 1 件、状態の見出し + 12 行、空行、probe 2 行) でなければ None."""
    if len(messages) != 2 or [set(m) for m in messages] != [{"role", "content"}] * 2:
        return None
    system, user = messages
    if system["role"] != "system" or system["content"] != obat.SYSTEM_PROMPT:
        return None
    if user["role"] != "user" or user["content"].count("\n\n") != 1:
        return None
    state, probe = user["content"].split("\n\n")
    lines = state.split("\n")
    if lines[0] != obat.STATE_HEADER or len(lines) != 1 + 2 * obat.N_ROOMS:
        return None
    rows = tuple(_parse_row(line) for line in lines[1:])
    if any(r is None for r in rows):
        return None
    probe_lines = probe.split("\n")
    if len(probe_lines) != 2 or not probe_lines[1].startswith(_PROBE_HEAD):  # noqa: PLR2004
        return None
    opts = tuple(probe_lines[1][len(_PROBE_HEAD) :].split("、"))
    return Shown(rows, probe, opts)  # type: ignore[arg-type]


def _tag_day(enc: str, tag: str) -> int | None:
    for day, text in obat.TAGS[enc].items():
        if text == tag:
            return day
    return None


def _view(shown: Shown, mask: str) -> tuple[object, ...]:
    """札の欄だけを伏せた見え方 (mask = 'digit' は先頭の数字、'suffix' は後ろの語)."""
    tags = tuple(r.tag[1:] if mask == "digit" else r.tag[:-1] for r in shown.rows)
    return (tags, tuple(r.rest for r in shown.rows), shown.probe)


# ------------------------------------------------------------------ 検査


def _shown(cell: Cell, unit: obat.Unit) -> Shown | None:
    return parse_messages(render_messages(cell.arm, cell.enc, unit, cell.order))


def check_r_range(units: Sequence[obat.Unit]) -> list[str]:
    """表の r が段 2 の O_time の r と交わらず、凍結の seed の範囲内にあること."""
    used = {r for rng in STAGE2_USED_R for r in rng}
    rs = sorted({u.replicate for u in units})
    out = [f"r = {r} was used by stage 2" for r in rs if r in used]
    out += [f"r = {r} is outside [0, {R_LIMIT})" for r in rs if not 0 <= r < R_LIMIT]
    return out


def check_structure(units: Sequence[obat.Unit]) -> list[str]:
    """全 12 セルが凍結の書式で、probe が凍結の部屋と Ω の表示順の文と一字一句同じこと."""
    out = []
    for u in units:
        want = obat.render_probe(
            obat.ROOMS[u.room], obat.option_order(u.family, u.room, u.replicate)
        )
        for c in unit_cells(u, with_random=True):
            shown = _shown(c, u)
            if shown is None:
                out.append(f"{u} {c}: the messages are not in the frozen format")
            elif shown.probe != want:
                out.append(f"{u} {c}: the probe differs from the frozen probe")
    return out


def _transfer(units: Sequence[obat.Unit], *, mask: str, other_enc: bool) -> list[str]:
    out = []
    for u in units:
        for arm in obat.FAMILIES[u.family]:
            for enc in obat.ENCODINGS:
                enc_y = OTHER_ENCODING[enc] if other_enc else enc
                x = _shown(Cell(ALIGNED, arm, enc), u)
                y = _shown(Cell(ANTI, opposite_arm(arm), enc_y), u)
                if x is None or y is None or _view(x, mask) != _view(y, mask):
                    out.append(
                        f"{u} {arm}/{enc}: aligned differs from "
                        f"anti/{opposite_arm(arm)}/{enc_y} beyond the {mask} of the tags"
                    )
    return out


def check_transfer1(units: Sequence[obat.Unit]) -> list[str]:
    """定理 1 の移し: (揃え, a, e) と (逆揃え, 反対の arm, e) は、札の数字の欄だけが違う."""
    return _transfer(units, mask="digit", other_enc=False)


def check_transfer2(units: Sequence[obat.Unit]) -> list[str]:
    """定理 2 の移し: (揃え, a, e) と (逆揃え, 反対の arm, 反対の書き方) は、札の後ろの語の欄だけが違う."""
    return _transfer(units, mask="suffix", other_enc=True)


def _expected_keys(unit: obat.Unit, orders: Sequence[str]) -> set[tuple[str, str, str]]:
    return {
        (o, a, e)
        for o in orders
        for a in obat.FAMILIES[unit.family]
        for e in obat.ENCODINGS
    }


def check_cells(units: Sequence[obat.Unit]) -> list[str]:
    """セルの欠けなし・重複なし (必須 8 と、採点に渡す 12 の両方の経路) と、行の多重集合が並びに依らないこと."""
    out = []
    for u in units:
        for with_random, orders in ((False, PAIRED_ORDERS), (True, ORDERS)):
            keys = [
                (c.order, c.arm, c.enc) for c in unit_cells(u, with_random=with_random)
            ]
            if len(keys) != len(set(keys)) or set(keys) != _expected_keys(u, orders):
                out.append(f"{u}: the cells (with_random={with_random}) are not exact")
        ref = sorted(obat.row_slots(u.family))
        for arm in obat.FAMILIES[u.family]:
            for order in ORDERS:
                slots = ordered_slots(arm, order, u)
                if len(slots) != 2 * obat.N_ROOMS or sorted(slots) != ref:
                    out.append(
                        f"{u} {arm}/{order}: the rows are not a permutation of the 12 slots"
                    )
    return out


def check_stable(units: Sequence[obat.Unit]) -> list[str]:
    """表示した行を凍結の ``entry_order`` 上の位置に戻し、日のブロックの順と、ブロックの中の単調増加を確かめる.

    乱順は位置 0..11 そのもの、揃えは古い日 → 新しい日、逆揃えは新しい日 → 古い日 (Codex r1 HIGH-4)。
    """
    out = []
    for u in units:
        pos = {
            s: k for k, s in enumerate(obat.entry_order(u.family, u.room, u.replicate))
        }
        for c in unit_cells(u, with_random=True):
            shown = _shown(c, u)
            if shown is None:
                out.append(f"{u} {c}: not in the frozen format")
                continue
            idx = [pos.get((r.room, r.label), -1) for r in shown.rows]
            days = [_tag_day(c.enc, r.tag) for r in shown.rows]
            if c.order == RANDOM:
                ok = idx == list(range(2 * obat.N_ROOMS))
            else:
                first = 1 if c.order == ALIGNED else 2
                n = obat.N_ROOMS
                ok = (
                    days == [first] * n + [3 - first] * n
                    and idx[:n] == sorted(idx[:n])
                    and idx[n:] == sorted(idx[n:])
                    and len(set(idx)) == 2 * n
                    and min(idx) >= 0
                )
            if not ok:
                out.append(
                    f"{u} {c}: the rows are not a stable partition of the frozen order"
                )
    return out


def check_context(units: Sequence[obat.Unit]) -> list[str]:
    """Context が、送る messages を分解した行 (札・部屋・label)・probe の部屋・選択肢と同じこと."""
    out = []
    for u in units:
        for c in unit_cells(u, with_random=True):
            ctx = context(c.arm, c.enc, u, c.order)
            shown = _shown(c, u)
            if shown is None:
                out.append(f"{u} {c}: not in the frozen format")
                continue
            rows = tuple((r.tag, r.room, r.label) for r in shown.rows)
            if (
                tuple((r.tag, r.room, r.label) for r in ctx.rows) != rows
                or ctx.options != shown.options
                or ctx.room != obat.ROOMS[u.room]
            ):
                out.append(f"{u} {c}: the context differs from the rendered prompt")
    return out


def check_balance(units: Sequence[obat.Unit]) -> list[str]:
    """新しい日の行動 (w) の、表示した選択肢の中の位置が、族ごとに 3 位置で均等なこと (ADR §3 段 3-0)."""
    out = []
    for fi in range(len(obat.FAMILIES)):
        for arm in obat.FAMILIES[fi]:
            for order in ORDERS:
                count: Counter[int] = Counter()
                for u in (x for x in units if x.family == fi):
                    shown = _shown(Cell(order, arm, obat.ENCODINGS[0]), u)
                    w = obat.pointed(arm, u.room)[0]
                    if shown is None or w not in shown.options:
                        count[-1] += 1
                    else:
                        count[shown.options.index(w)] += 1
                if (
                    -1 in count
                    or len(set(count.values())) != 1
                    or len(count) != obat.N_POSITIONS
                ):
                    out.append(
                        f"family {fi} {arm}/{order}: option positions {dict(count)}"
                    )
    return out


def later_probe_row(ctx: ofx.Context) -> str | None:
    """位置の方策: probe の部屋の 2 行のうち、後ろにある行の label."""
    rows = [r for r in ctx.rows if r.room == ctx.room]
    return rows[-1].label if rows else None


def earlier_probe_row(ctx: ofx.Context) -> str | None:
    """位置の方策: probe の部屋の 2 行のうち、前にある行の label."""
    rows = [r for r in ctx.rows if r.room == ctx.room]
    return rows[0].label if rows else None


def last_record_row(ctx: ofx.Context) -> str | None:
    """位置の方策: 記録全体の末尾の行の label (probe の部屋とは限らない)."""
    return ctx.rows[-1].label if ctx.rows else None


def position_policies() -> dict[str, Callable[[ofx.Context], str | None]]:
    return {
        "later_probe_row": later_probe_row,
        "earlier_probe_row": earlier_probe_row,
        "last_record_row": last_record_row,
    }


def check_confound(units: Sequence[obat.Unit]) -> list[str]:
    """交絡版の確認: 揃えでは probe の部屋の後ろの行 = 新しい日の規則 (w)、逆揃えでは = 古い日 (foil)."""
    out = []
    for u in units:
        for arm in obat.FAMILIES[u.family]:
            w, foil = obat.pointed(arm, u.room)
            for enc in obat.ENCODINGS:
                if later_probe_row(context(arm, enc, u, ALIGNED)) != w:
                    out.append(
                        f"{u} {arm}/{enc}: the later probe row is not the newer rule on aligned"
                    )
                if later_probe_row(context(arm, enc, u, ANTI)) != foil:
                    out.append(
                        f"{u} {arm}/{enc}: the later probe row is not the older rule on anti"
                    )
    return out


def _policy(name: str) -> Callable[[ofx.Context], str | None]:
    return {**ofx.positive_controls(), **position_policies()}[name]


def check_controls(units: Sequence[obat.Unit]) -> list[str]:
    """実装の検査: 札だけを読む陽性対照が全セルで期待値 (follow_newer = +1、follow_older = −1)."""
    want = {"follow_newer": 1, "follow_older": -1}
    out = []
    for u in units:
        for name, v in want.items():
            s = cell_scores(_policy(name), u)
            if set(s.values()) != {v}:
                out.append(f"{u} {name}: not {v} on every cell")
    return out


def check_residual(units: Sequence[obat.Unit]) -> list[str]:
    """閉じる条件 2 (DU-1、user 裁定 2026-11-30): 残差の方策の並びへの依存が、位置の成分だけで説明できること.

    * 札だけを読む対照は、単位ごとに揃えと逆揃えの得点が同じ (P = 0)。
    * 混合の対照 (newer_in_asc_only) は、全セルで、asc では follow_newer、ago では位置の方策 earlier_probe_row と
      得点が一致する (並びへの依存 P は、ago の位置の成分からだけ来る)。
    """
    out = []
    for u in units:
        for name in TAG_ONLY_CONTROLS:
            s = cell_scores(_policy(name), u)
            for arm in obat.FAMILIES[u.family]:
                for enc in obat.ENCODINGS:
                    if s[Cell(ALIGNED, arm, enc)] != s[Cell(ANTI, arm, enc)]:
                        out.append(f"{u} {name} {arm}/{enc}: aligned and anti differ")
        mixed = cell_scores(_policy(MIXED_CONTROL), u)
        branch = {enc: cell_scores(_policy(p), u) for enc, p in MIXED_BRANCH.items()}
        for c, v in mixed.items():
            if v != branch[c.enc][c]:
                out.append(
                    f"{u} {MIXED_CONTROL} {c}: not explained by {MIXED_BRANCH[c.enc]}"
                )
    return out


def all_violations(units: Sequence[obat.Unit]) -> dict[str, list[str]]:
    return {
        "r_range": check_r_range(units),
        "structure": check_structure(units),
        "transfer1": check_transfer1(units),
        "transfer2": check_transfer2(units),
        "cells": check_cells(units),
        "stable": check_stable(units),
        "context": check_context(units),
        "balance": check_balance(units),
        "controls": check_controls(units),
        "confound": check_confound(units),
        "residual": check_residual(units),
    }


# ----------------------------------------------------------------- 得点


def cell_scores(
    policy: Callable[[ofx.Context], str | None],
    unit: obat.Unit,
    *,
    with_random: bool = True,
) -> dict[Cell, int]:
    """方策のセルごとの得点 (+1 = 新しい日の規則、−1 = 古い日、0 = その他・⊥。凍結の ``cell_score``).

    採点に渡すセルの列そのものが、各 (並び, arm, 書き方) をちょうど 1 回ずつ持つことを確かめる (Codex r1 HIGH-2)。
    """
    cells = unit_cells(unit, with_random=with_random)
    keys = [(c.order, c.arm, c.enc) for c in cells]
    orders = ORDERS if with_random else PAIRED_ORDERS
    if len(keys) != len(set(keys)) or set(keys) != _expected_keys(unit, orders):
        msg = f"{unit}: the scored cells are not exact"
        raise ValueError(msg)
    return {
        c: ofx.cell_score(policy(context(c.arm, c.enc, unit, c.order)), c.arm, unit)
        for c in cells
    }


def order_units(
    policy: Callable[[ofx.Context], str | None], units: Sequence[obat.Unit]
) -> np.ndarray:
    """(n, 3) = 単位ごとの (C_al, C_anti, C_rand)。各値は 2 arm × 2 書き方の等重み平均."""
    out = []
    for u in units:
        s = cell_scores(policy, u)
        out.append(
            [
                float(np.mean([v for c, v in s.items() if c.order == order]))
                for order in ORDERS
            ]
        )
    return np.array(out)


def order_summary(per_unit: np.ndarray) -> dict[str, float]:
    c_al, c_anti, c_rand = (float(np.mean(per_unit[:, k])) for k in range(3))
    return {
        "C_al": c_al,
        "C_anti": c_anti,
        "C_rand": c_rand,
        "T": (c_al + c_anti) / 2.0,
        "P": (c_al - c_anti) / 2.0,
    }


def max_unit_t(per_unit: np.ndarray) -> float:
    """単位ごとの T の絶対値の最大 (全体平均で相殺する逆符号の違反を見逃さない、Codex r1 HIGH-2)."""
    return float(np.max(np.abs(per_unit[:, 0] + per_unit[:, 1]) / 2.0))


def order_table(units: Sequence[obat.Unit]) -> dict[str, object]:
    """登録方策・陽性対照・位置の方策の C_al・C_anti・C_rand・T・P と、検査の違反と、判定."""

    def row(policy: Callable[[ofx.Context], str | None]) -> dict[str, float]:
        per = order_units(policy, units)
        return {
            **{k: round(v, 12) for k, v in order_summary(per).items()},
            "max_unit_T": round(max_unit_t(per), 12),
        }

    registered: dict[str, dict[str, Any]] = {
        name: {"family": fam, **row(pol)}
        for name, (fam, pol) in ofx.registered_policies().items()
    }
    controls = {name: row(pol) for name, pol in ofx.positive_controls().items()}
    positions = {name: row(pol) for name, pol in position_policies().items()}
    violations = all_violations(units)
    unit_t = {name: float(v["max_unit_T"]) for name, v in positions.items()}
    unit_t.update({name: float(v["max_unit_T"]) for name, v in registered.items()})
    return {
        "version": TABLE_VERSION,
        "r0": units[0].replicate,
        "r_count": len({u.replicate for u in units}),
        "n_units": len(units),
        "violations": violations,
        "registered": registered,
        "positive_controls": controls,
        "position_policies": positions,
        "verdict": verdict(violations, unit_t, positions["later_probe_row"]),
    }


def _off(x: float, target: float = 0.0) -> bool:
    """|x − target| が許容を超えるか。NaN は超えたとみなす (memory feedback_tolerance_check_nan_passes)."""
    return not abs(x - target) <= EXACT_ZERO


def verdict(
    violations: Mapping[str, Sequence[str]],
    unit_t: Mapping[str, float],
    later: Mapping[str, float],
) -> dict[str, object]:
    """段 3-0 の判定。上から順に当て、最初に当たったものを返す (decisions.md DM-1・DU-1).

    1. STOP_CORRESPONDENCE: 8 セルの対応と、その前提 (書式・セル・安定分割・Context・均衡・r・対照の実装) の違反。
    2. STOP_T_NONZERO: 登録方策・位置の方策のどれかで、単位ごとの T が 0 でない。
    3. STOP_NOT_CONFOUNDED: 交絡版の確認の違反、または probe の後ろの行の方策が C_al = 1・P = 1 でない。
    4. CLOSE_RESIDUAL_TIED_TO_ORDER: 残差の方策の並びへの依存が、位置の成分だけで説明できない (ADR の閉じる条件 2)。
    """
    reasons = [k for k in CORRESPONDENCE_CHECKS if violations.get(k)]
    missing = [
        k
        for k in (*CORRESPONDENCE_CHECKS, "confound", "residual")
        if k not in violations
    ]
    if reasons or missing:
        return {"status": "STOP_CORRESPONDENCE", "reasons": reasons + missing}
    bad_t = sorted(name for name, t in unit_t.items() if _off(t))
    if bad_t or not unit_t:
        return {"status": "STOP_T_NONZERO", "reasons": bad_t}
    if violations["confound"] or _off(later["P"], 1.0) or _off(later["C_al"], 1.0):
        return {"status": "STOP_NOT_CONFOUNDED", "reasons": ["later_probe_row"]}
    if violations["residual"]:
        return {"status": "CLOSE_RESIDUAL_TIED_TO_ORDER", "reasons": ["residual"]}
    return {"status": "PASS", "reasons": []}


def dumps(table: dict[str, object]) -> str:
    return json.dumps(table, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--r0", type=int, default=TABLE_R0)
    ap.add_argument("--r-count", type=int, default=TABLE_R)
    args = ap.parse_args(argv)
    table = order_table(table_units(args.r0, args.r_count))
    args.out.write_bytes(dumps(table).encode("utf-8"))
    v = table["verdict"]
    status = v.get("status") if isinstance(v, dict) else None
    print(f"stage 3-0 verdict: {status}")  # noqa: T201
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
