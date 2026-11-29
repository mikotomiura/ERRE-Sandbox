"""判別性 gate 段 3-0 — 揃え・逆揃えの renderer・8 セルの対応・交絡版の検査.

ADR §3 段 3-0。負例は検査対象から作らない
(memory feedback_negative_fixture_must_not_be_self_referential)。
壊した renderer・方策は、
scoping の Codex HIGH-2 の反例 (日ごとに別の部屋順)・ブロックの交換を外したもの・
実装の Codex r1 HIGH-1〜4 の反例を、検査関数を使わずに独立に作る。
"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from scripts import benchmark_stage3_order as so
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_fixtures as ofx

if TYPE_CHECKING:
    from collections.abc import Callable

UNITS = so.table_units()
FEW = so.table_units(so.TABLE_R0, 3)
CHECKS = (*so.CORRESPONDENCE_CHECKS, "confound", "residual")


# ---------------------------------------------------------------- 並び


def test_table_units_avoid_stage2_r() -> None:
    used = set(range(288)) | set(range(300, 306)) | set(range(312, 462))
    assert not used & {u.replicate for u in UNITS}
    assert len(UNITS) == so.TABLE_R * len(obat.FAMILIES) * obat.N_ROOMS


def test_random_order_is_the_frozen_entry_order() -> None:
    for u in FEW:
        for arm in obat.FAMILIES[u.family]:
            assert so.ordered_slots(arm, so.RANDOM, u) == obat.entry_order(
                u.family, u.room, u.replicate
            )
            for enc in obat.ENCODINGS:
                assert so.render_messages(
                    arm, enc, u, so.RANDOM
                ) == obat.render_messages(arm, enc, u)


def test_aligned_puts_older_rows_first_and_anti_swaps_blocks() -> None:
    for u in FEW:
        for arm in obat.FAMILIES[u.family]:
            al = so.ordered_slots(arm, so.ALIGNED, u)
            anti = so.ordered_slots(arm, so.ANTI, u)
            days = [obat.row_day(arm, *s) for s in al]
            assert days == [1] * obat.N_ROOMS + [2] * obat.N_ROOMS
            assert anti == al[obat.N_ROOMS :] + al[: obat.N_ROOMS]


def test_aligned_of_one_arm_is_anti_of_the_other() -> None:
    """安定分割の核心: arm a の揃えと反対の arm の逆揃えは、同じ (部屋, label) の列."""
    for u in UNITS:
        a, b = obat.FAMILIES[u.family]
        assert so.ordered_slots(a, so.ALIGNED, u) == so.ordered_slots(b, so.ANTI, u)
        assert so.ordered_slots(b, so.ALIGNED, u) == so.ordered_slots(a, so.ANTI, u)


def test_unknown_order_and_mode_raise() -> None:
    u = FEW[0]
    arm = obat.FAMILIES[u.family][0]
    with pytest.raises(ValueError, match="unknown order"):
        so.ordered_slots(arm, "sorted", u)
    with pytest.raises(ValueError, match="unknown mode"):
        so.render_state(arm, "asc", u, so.ALIGNED, "m0")
    with pytest.raises(ValueError, match="not in family"):
        so.ordered_slots(obat.FAMILIES[1 - u.family][0], so.ALIGNED, u)


def test_prompt_bytes_within_frozen_cap() -> None:
    for u in FEW:
        for c in so.unit_cells(u, with_random=True):
            msgs = so.render_messages(c.arm, c.enc, u, c.order)
            assert obat.prompt_bytes(msgs) <= obat.MAX_PROMPT_BYTES


def test_parse_messages_reads_the_frozen_format() -> None:
    u = FEW[0]
    msgs = obat.render_messages(obat.FAMILIES[u.family][0], "asc", u)
    shown = so.parse_messages(msgs)
    assert shown is not None
    assert len(shown.rows) == 2 * obat.N_ROOMS
    assert shown.options == obat.option_order(u.family, u.room, u.replicate)
    bad = [dict(m) for m in msgs]
    bad[0]["content"] += " "
    assert so.parse_messages(bad) is None
    assert so.parse_messages([*msgs, {"role": "user", "content": "x"}]) is None
    user = msgs[1]["content"]
    first_row = user.split("\n")[1]
    for broken in (
        user.replace(first_row, first_row + " x", 1),  # 行の末尾に文字を足す
        user.replace(first_row, "[3 日目]" + first_row.split("]", 1)[1], 1),  # 未知の札
        user.replace(first_row + "\n", "", 1),  # 11 行
        user.replace("次の行動から", "次の行動を", 1),  # probe の書式
    ):
        assert broken != user
        assert so.parse_messages([msgs[0], {**msgs[1], "content": broken}]) is None


# ---------------------------------------------------------------- 検査 (合格)


def test_all_checks_pass() -> None:
    got = so.all_violations(UNITS)
    assert set(got) == set(CHECKS)
    assert all(v == [] for v in got.values()), {k: v[:1] for k, v in got.items() if v}


# ---------------------------------------------------------------- 検査 (負例)


def _per_day_shuffle(
    arm: str, order: str, unit: obat.Unit
) -> tuple[tuple[str, str], ...]:
    """scoping の Codex HIGH-2 の反例: 日ごとに別の乱順で部屋を並べる.

    arm に依って順が変わる。
    """
    rng = np.random.default_rng(
        [7, unit.family, unit.room, unit.replicate, obat.FWD.count(arm)]
    )
    slots = obat.row_slots(unit.family)
    older = [s for s in slots if obat.row_day(arm, *s) == 1]
    newer = [s for s in slots if obat.row_day(arm, *s) == 2]
    older = [older[int(k)] for k in rng.permutation(len(older))]
    newer = [newer[int(k)] for k in rng.permutation(len(newer))]
    if order == so.ANTI:
        return tuple(newer + older)
    return tuple(older + newer)


def _no_swap(arm: str, _order: str, unit: obat.Unit) -> tuple[tuple[str, str], ...]:
    """逆揃えでもブロックを交換しない (揃えと同じ並び)."""
    base = obat.entry_order(unit.family, unit.room, unit.replicate)
    older = tuple(s for s in base if obat.row_day(arm, *s) == 1)
    newer = tuple(s for s in base if obat.row_day(arm, *s) == 2)
    return older + newer


def _swap_first_two(
    arm: str, order: str, unit: obat.Unit
) -> tuple[tuple[str, str], ...]:
    """実装の Codex r1 HIGH-4 の反例: 各日のブロックの先頭 2 行を入れ替える.

    反対の arm との対応・日の前後・12 行の多重集合は保つ。
    """
    if order == so.RANDOM:
        return obat.entry_order(unit.family, unit.room, unit.replicate)
    base = obat.entry_order(unit.family, unit.room, unit.replicate)
    older = [s for s in base if obat.row_day(arm, *s) == 1]
    newer = [s for s in base if obat.row_day(arm, *s) == 2]
    older[0], older[1] = older[1], older[0]
    newer[0], newer[1] = newer[1], newer[0]
    return tuple(older + newer if order == so.ALIGNED else newer + older)


def test_transfer_checks_detect_per_day_shuffle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(so, "ordered_slots", _per_day_shuffle)
    assert so.check_transfer1(FEW)
    assert so.check_transfer2(FEW)


def test_stable_check_detects_a_changed_random_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = so.ordered_slots

    def reversed_random(
        arm: str, order: str, unit: obat.Unit
    ) -> tuple[tuple[str, str], ...]:
        slots = real(arm, order, unit)
        return slots[::-1] if order == so.RANDOM else slots

    monkeypatch.setattr(so, "ordered_slots", reversed_random)
    assert so.check_stable(FEW)


def test_stable_check_detects_anti_rendered_as_aligned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """逆揃えだけを揃えの並びにする (乱順は正しいまま).

    ブロックの中は単調なので、日の順でだけ捕まる。
    """
    real = so.ordered_slots

    def anti_as_aligned(
        arm: str, order: str, unit: obat.Unit
    ) -> tuple[tuple[str, str], ...]:
        return real(arm, so.ALIGNED if order == so.ANTI else order, unit)

    monkeypatch.setattr(so, "ordered_slots", anti_as_aligned)
    assert so.check_stable(FEW)


def test_checks_detect_missing_swap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(so, "ordered_slots", _no_swap)
    assert so.check_stable(FEW)
    assert so.check_transfer1(FEW)
    assert so.check_transfer2(FEW)
    assert so.check_confound(FEW)


def test_stable_check_detects_a_non_stable_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(so, "ordered_slots", _swap_first_two)
    assert so.check_stable(FEW)
    assert not so.check_transfer1(FEW)  # 対応だけでは見えない (この検査が要る理由)


def test_transfer_checks_see_text_outside_the_tags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """実装の Codex r1 HIGH-1 の反例: system の末尾に書き方に依る札の形の文字列を足す.

    messages 全体に mask を当てる比較では、asc の ``[1 日目]`` と
    ago の ``[1 日<S>]`` が
    後ろの語を伏せて同じ文字列になり、後ろの語を読まずに新しい行を選べる。
    """
    real = so.render_messages

    def leaky(
        arm: str, enc: str, unit: obat.Unit, order: str, mode: str = "main"
    ) -> list[dict[str, str]]:
        msgs = real(arm, enc, unit, order, mode)
        extra = "[1 日目]" if enc == "asc" else "[1 日" + obat.SUFFIX_PLACEHOLDER + "]"
        return [{**msgs[0], "content": msgs[0]["content"] + extra}, msgs[1]]

    monkeypatch.setattr(so, "render_messages", leaky)
    assert so.check_structure(FEW)
    assert so.check_transfer2(FEW)


def test_cells_check_detects_a_dropped_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    real = so.unit_cells

    def dropped(unit: obat.Unit, *, with_random: bool = False) -> tuple[so.Cell, ...]:
        return real(unit, with_random=with_random)[1:]

    monkeypatch.setattr(so, "unit_cells", dropped)
    assert so.check_cells(FEW)


def test_scoring_path_rejects_a_dropped_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    """実装の Codex r1 HIGH-2 の反例: 採点に渡す 12 セルの経路だけでセルを欠く."""
    real = so.unit_cells

    def scored_only(
        unit: obat.Unit, *, with_random: bool = False
    ) -> tuple[so.Cell, ...]:
        cells = real(unit, with_random=with_random)
        return cells[1:] if with_random else cells

    monkeypatch.setattr(so, "unit_cells", scored_only)
    assert so.check_cells(FEW)
    with pytest.raises(ValueError, match="scored cells are not exact"):
        so.cell_scores(ofx.follow_newer, FEW[0])


def test_cells_check_detects_a_lost_row(monkeypatch: pytest.MonkeyPatch) -> None:
    real = so.ordered_slots

    def lost(arm: str, order: str, unit: obat.Unit) -> tuple[tuple[str, str], ...]:
        slots = real(arm, order, unit)
        return slots[:-1] + slots[:1] if order == so.ALIGNED else slots

    monkeypatch.setattr(so, "ordered_slots", lost)
    assert so.check_cells(FEW)


def test_structure_check_detects_an_order_dependent_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = so.render_messages

    def leaky(
        arm: str, enc: str, unit: obat.Unit, order: str, mode: str = "main"
    ) -> list[dict[str, str]]:
        msgs = real(arm, enc, unit, order, mode)
        if order == so.ANTI:
            msgs[1] = {**msgs[1], "content": msgs[1]["content"] + "。"}
        return msgs

    monkeypatch.setattr(so, "render_messages", leaky)
    assert so.check_structure(FEW)


def test_structure_check_detects_reversed_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        so, "options", lambda u: obat.option_order(u.family, u.room, u.replicate)[::-1]
    )
    assert so.check_structure(FEW)


def test_context_check_detects_the_frozen_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """凍結の ``ofx.context`` (乱順) を使うと、揃え・逆揃えの表示と食い違う."""
    monkeypatch.setattr(
        so, "context", lambda arm, enc, unit, _order: ofx.context(arm, enc, unit)
    )
    assert so.check_context(FEW)
    assert so.check_confound(FEW)


def test_context_check_detects_wrong_options(monkeypatch: pytest.MonkeyPatch) -> None:
    real = so.context

    def wrong(arm: str, enc: str, unit: obat.Unit, order: str) -> ofx.Context:
        ctx = real(arm, enc, unit, order)
        return ofx.Context(ctx.rows, ctx.room, ctx.options[::-1])

    monkeypatch.setattr(so, "context", wrong)
    assert so.check_context(FEW)


def test_balance_check_detects_a_single_replicate() -> None:
    """実装の Codex r1 HIGH-3 の反例: r 1 つだけの日程では、w の表示位置が均等でない."""
    assert so.check_balance(so.table_units(so.TABLE_R0, 1))  # 1 位置だけ
    assert so.check_balance(so.table_units(so.TABLE_R0, 2))  # 2 位置が同数
    assert so.check_balance(so.table_units(so.TABLE_R0, 4))  # 3 位置が不同数
    assert not so.check_balance(so.table_units(so.TABLE_R0, 3))


def test_r_range_check_detects_stage2_r() -> None:
    assert so.check_r_range(so.table_units(300, 3))
    assert so.check_r_range(so.table_units(999, 3))
    assert not so.check_r_range(FEW)


def test_table_on_a_used_r_does_not_pass() -> None:
    t = so.order_table(so.table_units(300, 3))
    assert t["verdict"] == {"status": "STOP_CORRESPONDENCE", "reasons": ["r_range"]}


# ---------------------------------------------------------------- 定理 (方策側)


def _hashed(
    salt: str, view: Callable[[ofx.Context], object]
) -> Callable[[ofx.Context], str | None]:
    """view(ctx) の任意の決定的な関数 (hash で選ぶ) である方策.

    tests/test_o_time_probe と同じ型。
    """

    def policy(ctx: ofx.Context) -> str | None:
        blob = repr((salt, view(ctx))).encode()
        h = int(hashlib.sha256(blob).hexdigest(), 16)
        if h % 7 == 0:
            return None
        if h % 2:
            return ctx.options[h % len(ctx.options)]
        return ctx.rows[h % len(ctx.rows)].label

    return policy


def _digit_blind_view(ctx: ofx.Context) -> object:
    return (
        tuple((r.tag[1:], r.room, r.label) for r in ctx.rows),
        ctx.room,
        ctx.options,
    )


def _suffix_blind_view(ctx: ofx.Context) -> object:
    return (
        tuple((r.tag[:-1], r.room, r.label) for r in ctx.rows),
        ctx.room,
        ctx.options,
    )


def _first_room_switch(ctx: ofx.Context) -> str | None:
    """scoping の Codex HIGH-2 の反例の方策 (札を読まない).

    記録の先頭の部屋で、probe の部屋の後ろ / 前の行を切り替える。
    """
    rows = [r for r in ctx.rows if r.room == ctx.room]
    return rows[-1].label if ctx.rows[0].room == obat.ROOMS[0] else rows[0].label


@pytest.mark.parametrize(
    "view", [_digit_blind_view, _suffix_blind_view], ids=["digit", "suffix"]
)
def test_blind_policies_have_zero_t_per_unit(
    view: Callable[[ofx.Context], object],
) -> None:
    ps = []
    for salt in ("a", "b", "c"):
        per = so.order_units(_hashed(salt, view), UNITS)
        t = (per[:, 0] + per[:, 1]) / 2.0
        assert np.all(t == 0.0)
        ps.append(per[:, 0] - per[:, 1])
    assert any(np.any(p != 0.0) for p in ps)  # 恒真でない (P は 0 とは限らない)


def test_first_room_switch_is_zero_here_but_not_under_the_counterexample(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    per = so.order_units(_first_room_switch, UNITS)
    assert np.all(per[:, 0] + per[:, 1] == 0.0)
    monkeypatch.setattr(so, "ordered_slots", _per_day_shuffle)
    bad = so.order_units(_first_room_switch, UNITS)
    assert np.any(bad[:, 0] + bad[:, 1] != 0.0)


def test_registered_policies_have_zero_t() -> None:
    for name, (_fam, pol) in ofx.registered_policies().items():
        per = so.order_units(pol, UNITS)
        assert np.all(per[:, 0] + per[:, 1] == 0.0), name


def test_max_unit_t_sees_cancelling_units() -> None:
    per = np.array([[1.0, 0.0, 0.0], [-1.0, 0.0, 0.0]])
    assert so.order_summary(per)["T"] == 0.0
    assert so.max_unit_t(per) == 0.5


# ---------------------------------------------------------------- 交絡版と陽性対照


def test_later_probe_row_is_fully_confounded() -> None:
    per = so.order_units(so.later_probe_row, UNITS)
    assert np.all(per[:, 0] == 1.0)
    assert np.all(per[:, 1] == -1.0)
    assert np.all(per[:, 2] == 0.0)


def test_tag_only_controls_do_not_depend_on_order() -> None:
    newer = so.order_units(ofx.follow_newer, UNITS)
    older = so.order_units(ofx.follow_older, UNITS)
    assert np.all(newer == 1.0)
    assert np.all(older == -1.0)


def test_mixed_control_recovers_the_frozen_score_on_t() -> None:
    """newer_in_asc_only (ago は条件の合う最初の行) の T は乱順の C (0.5) に一致する.

    位置の成分は P に出る。
    """
    s = so.order_summary(so.order_units(ofx.newer_in_asc_only, UNITS))
    assert s == {"C_al": 0.0, "C_anti": 1.0, "C_rand": 0.5, "T": 0.5, "P": -0.5}


def _leaky_older(ctx: ofx.Context) -> str | None:
    """並びと結び付く札読みの方策 (揃え −1・逆揃え +1).

    記録の先頭が古い日の札なら古い日に従い、そうでなければ probe の部屋の前の行を選ぶ。
    """
    rows = [r for r in ctx.rows if r.room == ctx.room]
    if ctx.rows[0].tag in ("1 日目", "2 日前"):
        return ofx.follow_older(ctx)
    return rows[0].label


def _asc_newer_ago_later(ctx: ofx.Context) -> str | None:
    """混合の対照の偽物.

    asc は新しい日、ago は probe の部屋の後ろの行 (前の行ではない)。
    """
    if ctx.rows[0].tag.endswith("目"):
        return ofx.follow_newer(ctx)
    return [r for r in ctx.rows if r.room == ctx.room][-1].label


def test_leaky_older_really_depends_on_order() -> None:
    s = so.order_summary(so.order_units(_leaky_older, FEW))
    assert (s["C_al"], s["C_anti"]) == (-1.0, 1.0)


def test_residual_check_detects_an_order_tied_tag_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """follow_older は混合の対照の分解に使わないので、札だけの対照の検査でだけ捕まる."""
    controls = {**ofx.positive_controls(), "follow_older": _leaky_older}
    monkeypatch.setattr(ofx, "positive_controls", lambda: controls)
    assert so.check_residual(FEW)


def test_residual_check_detects_a_mixed_control_not_explained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controls = {**ofx.positive_controls(), "newer_in_asc_only": _asc_newer_ago_later}
    monkeypatch.setattr(ofx, "positive_controls", lambda: controls)
    assert so.check_residual(FEW)


def test_order_table_closes_on_an_unexplained_mixed_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controls = {**ofx.positive_controls(), "newer_in_asc_only": _asc_newer_ago_later}
    monkeypatch.setattr(ofx, "positive_controls", lambda: controls)
    assert so.order_table(FEW)["verdict"] == {
        "status": "CLOSE_RESIDUAL_TIED_TO_ORDER",
        "reasons": ["residual"],
    }


def test_order_table_stops_on_a_position_policy_with_t(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pols = {**so.position_policies(), "tag_reader": ofx.follow_newer}
    monkeypatch.setattr(so, "position_policies", lambda: pols)
    assert so.order_table(FEW)["verdict"] == {
        "status": "STOP_T_NONZERO",
        "reasons": ["tag_reader"],
    }


def test_order_table_stops_on_a_registered_policy_with_t(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reg = {**ofx.registered_policies(), "tag_reader": ("tag_blind", ofx.follow_newer)}
    monkeypatch.setattr(ofx, "registered_policies", lambda: reg)
    assert so.order_table(FEW)["verdict"] == {
        "status": "STOP_T_NONZERO",
        "reasons": ["tag_reader"],
    }


def test_controls_check_detects_a_wrong_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controls = {**ofx.positive_controls(), "follow_older": ofx.follow_newer}
    monkeypatch.setattr(ofx, "positive_controls", lambda: controls)
    assert so.check_controls(FEW)


def test_option_rotation_is_balanced() -> None:
    """新しい日の行動 (w) の表示位置が、表の単位で均等 (並びに依らない)."""
    for arm in obat.FWD:
        fi = obat.ARM_FAMILY[arm]
        pos = Counter(
            so.options(u).index(obat.pointed(arm, u.room)[0])
            for u in UNITS
            if u.family == fi
        )
        assert set(pos.values()) == {so.TABLE_R * obat.N_ROOMS // obat.N_POSITIONS}


# ---------------------------------------------------------------- 判定と表


def _clean() -> tuple[dict[str, list[str]], dict[str, float], dict[str, float]]:
    violations: dict[str, list[str]] = {k: [] for k in CHECKS}
    unit_t = {"x": 0.0, "later_probe_row": 0.0}
    later = {"C_al": 1.0, "C_anti": -1.0, "C_rand": 0.0, "T": 0.0, "P": 1.0}
    return violations, unit_t, later


def test_verdict_pass() -> None:
    assert so.verdict(*_clean()) == {"status": "PASS", "reasons": []}


def test_verdict_stop_correspondence() -> None:
    v, t, later = _clean()
    v["transfer2"] = ["x"]
    v["stable"] = ["y"]
    assert so.verdict(v, t, later) == {
        "status": "STOP_CORRESPONDENCE",
        "reasons": ["transfer2", "stable"],
    }


def test_verdict_stop_when_a_check_is_missing() -> None:
    v, t, later = _clean()
    del v["residual"]
    assert so.verdict(v, t, later) == {
        "status": "STOP_CORRESPONDENCE",
        "reasons": ["residual"],
    }


def test_verdict_stop_t_nonzero() -> None:
    v, t, later = _clean()
    t["x"] = 0.01
    assert so.verdict(v, t, later) == {"status": "STOP_T_NONZERO", "reasons": ["x"]}


def test_verdict_stop_t_nonzero_from_a_position_policy() -> None:
    v, t, later = _clean()
    t["later_probe_row"] = 0.5
    assert so.verdict(v, t, later) == {
        "status": "STOP_T_NONZERO",
        "reasons": ["later_probe_row"],
    }


def test_verdict_nan_does_not_pass() -> None:
    v, t, later = _clean()
    t["x"] = float("nan")
    assert so.verdict(v, t, later)["status"] == "STOP_T_NONZERO"
    v, t, later = _clean()
    later["P"] = float("nan")
    assert so.verdict(v, t, later)["status"] == "STOP_NOT_CONFOUNDED"


def test_verdict_stop_t_when_empty() -> None:
    v, _t, later = _clean()
    assert so.verdict(v, {}, later)["status"] == "STOP_T_NONZERO"


def test_verdict_stop_not_confounded_on_p() -> None:
    v, t, later = _clean()
    later["P"] = 0.5
    assert so.verdict(v, t, later)["status"] == "STOP_NOT_CONFOUNDED"


def test_verdict_stop_not_confounded_on_c_al() -> None:
    v, t, later = _clean()
    later["C_al"] = 0.5
    assert so.verdict(v, t, later)["status"] == "STOP_NOT_CONFOUNDED"


def test_verdict_stop_not_confounded_on_unit_violations() -> None:
    v, t, later = _clean()
    v["confound"] = ["u"]
    assert so.verdict(v, t, later)["status"] == "STOP_NOT_CONFOUNDED"


def test_verdict_close_on_residual() -> None:
    v, t, later = _clean()
    v["residual"] = ["u"]
    assert so.verdict(v, t, later) == {
        "status": "CLOSE_RESIDUAL_TIED_TO_ORDER",
        "reasons": ["residual"],
    }


def test_order_table_passes_and_is_deterministic() -> None:
    a = so.dumps(so.order_table(FEW))
    b = so.dumps(so.order_table(FEW))
    assert a == b
    t = so.order_table(FEW)
    assert t["verdict"] == {"status": "PASS", "reasons": []}
    assert (t["r0"], t["r_count"], t["n_units"]) == (so.TABLE_R0, 3, len(FEW))


def test_order_table_stops_without_the_block_swap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(so, "ordered_slots", _no_swap)
    t = so.order_table(FEW)
    assert t["verdict"] == {
        "status": "STOP_CORRESPONDENCE",
        "reasons": ["transfer1", "transfer2", "stable"],
    }
    assert t["violations"]["confound"]


def test_position_policy_summaries() -> None:
    """位置の方策の表。probe の後ろ / 前の行は完全な交絡、記録全体の末尾の行はほぼ 0."""
    got = {
        name: so.order_summary(so.order_units(pol, UNITS))
        for name, pol in so.position_policies().items()
    }
    assert got["later_probe_row"] == {
        "C_al": 1.0,
        "C_anti": -1.0,
        "C_rand": 0.0,
        "T": 0.0,
        "P": 1.0,
    }
    assert got["earlier_probe_row"] == {
        "C_al": -1.0,
        "C_anti": 1.0,
        "C_rand": 0.0,
        "T": 0.0,
        "P": -1.0,
    }
    last = got["last_record_row"]
    assert last["T"] == 0.0
    assert last["C_rand"] == 0.0
    assert last["P"] == pytest.approx(1 / 144)


def test_masked_mode_hides_only_the_digits() -> None:
    for u in FEW:
        for c in so.unit_cells(u):
            main = so.render_state(c.arm, c.enc, u, c.order)
            masked = so.render_state(c.arm, c.enc, u, c.order, "masked")
            assert masked != main
            assert obat.mask_digits(main).replace(obat.DIGIT_PLACEHOLDER, "?") == masked


def test_main_writes_the_table_and_returns_zero(tmp_path: Path) -> None:
    out = tmp_path / "t.json"
    assert so.main(["--out", str(out), "--r-count", "3"]) == 0
    assert out.read_bytes() == so.dumps(so.order_table(FEW)).encode("utf-8")


def test_main_returns_one_when_not_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(so, "ordered_slots", _no_swap)
    out = tmp_path / "t.json"
    assert so.main(["--out", str(out), "--r-count", "3"]) == 1
