"""段 3-2 の plan と送信前の照合 (preflight) の test

(§C・§G.1・§H・§J、Codex r1 HIGH-2・3).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_plan as p3
from scripts import benchmark_stage3_stats as stats
from scripts import o_time_probe_battery as obat

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def pilot() -> tuple[pl.Segment, ...]:
    return p3.pilot_plan()


def _replace_call(
    segs: tuple[pl.Segment, ...], index: int, **changes: object
) -> tuple[pl.Segment, ...]:
    calls = list(segs[0].calls)
    calls[index] = dataclasses.replace(calls[index], **changes)  # type: ignore[arg-type]
    return (dataclasses.replace(segs[0], calls=tuple(calls)), *segs[1:])


def _with_user(spec: pl.CallSpec, user: str) -> pl.CallSpec:
    return dataclasses.replace(spec, messages=(spec.messages[0], ("user", user)))


# ------------------------------------------------------------ 計画


def test_pilot_plan_shape_and_order(pilot: tuple[pl.Segment, ...]) -> None:
    assert [s.model for s in pilot] == list(pl.MODELS)
    assert all(s.stage == "pilot" and s.battery == "O_time" for s in pilot)
    assert all(s.calls == pilot[0].calls for s in pilot)
    calls = pilot[0].calls
    assert len(calls) == p3.PILOT_CALLS == 1440
    order = [c for c in calls if c.purpose in p3.ORDER_PURPOSES]
    m0 = [c for c in calls if c.purpose == p3.P_M0]
    assert calls[:1152] == tuple(order)
    assert calls[1152:] == tuple(m0)
    assert len(m0) == 288
    # 単位の順 (r が外側・族・部屋)、単位の 8 セルは s3o.unit_cells の順で続けて送る
    units = stats.units_for(stats.pilot_r())
    want = [
        (c.order, c.arm, c.enc, u.replicate, u.room)
        for u in units
        for c in s3o.unit_cells(u)
    ]
    got = [
        (c.purpose, c.arm, c.encoding, c.replicate, int(c.probe_id[1:])) for c in order
    ]
    assert got == want
    assert {c.replicate for c in order} == set(range(462, 474))
    assert {c.replicate for c in m0} == set(range(462, 468))


def test_m0_calls_equal_the_frozen_m0(pilot: tuple[pl.Segment, ...]) -> None:
    m0 = pilot[0].calls[1152:]
    want = tuple(
        c
        for u in stats.units_for(stats.m0_r())
        for c in pl._o_unit_specs(u, "m0")  # 段 2 の凍結の M0 の組み立て
    )
    assert m0 == want


def test_unit_cells_share_the_unit_seed(pilot: tuple[pl.Segment, ...]) -> None:
    calls = pilot[0].calls
    for i in range(0, 1152, 8):
        block = calls[i : i + 8]
        u = p3.unit_of(block[0])
        assert {c.seed for c in block} == {stats.unit_seed(u)}
        assert {p3.unit_of(c) for c in block} == {u}


def test_main_plan_only_entrants_in_table_order() -> None:
    segs = p3.main_plan(6, ("gemma2:9b", "qwen3:1.7b", "qwen3:8b"))
    assert [s.model for s in segs] == ["qwen3:1.7b", "qwen3:8b", "gemma2:9b"]
    assert len(segs[0].calls) == 6 * stats.CALLS_PER_REP
    assert {c.replicate for c in segs[0].calls} == set(range(474, 480))
    with pytest.raises(ValueError, match="registered candidate"):
        p3.main_plan(7, ("qwen3:8b",))
    with pytest.raises(ValueError, match="unknown entrants"):
        p3.main_plan(6, ("qwen9:1b",))


# ------------------------------------------------------------ preflight


def test_preflight_clean_pilot_and_main(pilot: tuple[pl.Segment, ...]) -> None:
    assert p3.preflight(pilot, "pilot", root=ROOT) == []
    ent = ("qwen3:1.7b", "qwen3:8b", "gemma2:9b")
    assert (
        p3.preflight(p3.main_plan(6, ent), "main", root=ROOT, r_main=6, entrants=ent)
        == []
    )


def test_preflight_rejects_swapped_order_messages(
    pilot: tuple[pl.Segment, ...],
) -> None:
    """揃えのセルに逆揃えの messages (正しい札・row_day) を載せた区切りを拒否する

    (Codex r1 HIGH-2).
    """
    calls = pilot[0].calls
    a = calls[0]
    anti = next(
        c
        for c in calls[:8]
        if c.purpose == p3.P_ANTI and c.arm == a.arm and c.encoding == a.encoding
    )
    bad = _replace_call(pilot, 0, messages=anti.messages)
    # 札と row_day は整合したまま (BL-B だけでは捕まらない)
    assert p3.day_problems(bad[0].calls[:1]) == []
    problems = p3.preflight(bad, "pilot", root=ROOT)
    assert any("aligned: messages differ from the renderer" in p for p in problems)


def test_preflight_rejects_a_cell_with_its_own_seed(
    pilot: tuple[pl.Segment, ...],
) -> None:
    bad = _replace_call(pilot, 3, seed=pilot[0].calls[3].seed + 1)
    problems = p3.preflight(bad, "pilot", root=ROOT)
    assert any("do not share the unit seed" in p for p in problems)


def test_bl_b_reads_the_day_from_the_tag(pilot: tuple[pl.Segment, ...]) -> None:
    """BL-B: 札の日を入れ替えた行は ``row_day`` と食い違う."""
    c = pilot[0].calls[0]
    assert p3.day_problems([c]) == []
    user = c.messages[1][1]
    enc = c.encoding
    assert enc is not None
    t1, t2 = obat.TAGS[enc][1], obat.TAGS[enc][2]
    swapped = user.replace(f"[{t1}]", "[@@]", 1).replace(f"[{t2}]", f"[{t1}]", 1)
    swapped = swapped.replace("[@@]", f"[{t2}]", 1)
    problems = p3.day_problems([_with_user(c, swapped)])
    assert len(problems) == 2
    assert all("row_day is" in p for p in problems)


def test_m0_rows_newer_day_only(pilot: tuple[pl.Segment, ...]) -> None:
    """正常な M0 は通り、1 行の札を古い日にした M0 は拒否する (Codex r1 HIGH-3)."""
    m0 = pilot[0].calls[1152:]
    assert p3.m0_row_problems(m0) == []
    c = m0[0]
    enc = c.encoding
    assert enc is not None
    user = c.messages[1][1].replace(
        f"[{obat.TAGS[enc][2]}]", f"[{obat.TAGS[enc][1]}]", 1
    )
    problems = p3.m0_row_problems([_with_user(c, user)])
    assert len(problems) == 1
    assert "is not a newer-day row (tag day 1)" in problems[0]
    # 1 行を消すと部屋の数が合わない
    lines = c.messages[1][1].split("\n")
    short = "\n".join(lines[:1] + lines[2:])
    assert any(
        "header and 6 rows" in p for p in p3.m0_row_problems([_with_user(c, short)])
    )


def test_preflight_rejects_m0_not_frozen(pilot: tuple[pl.Segment, ...]) -> None:
    bad = _replace_call(pilot, 1152, seed=pilot[0].calls[1152].seed + 1)
    problems = p3.preflight(bad, "pilot", root=ROOT)
    assert any("m0: seed or prompt differs from the frozen M0" in p for p in problems)


def test_preflight_rejects_a_changed_model_order(pilot: tuple[pl.Segment, ...]) -> None:
    bad = (pilot[1], pilot[0], *pilot[2:])
    problems = p3.preflight(bad, "pilot", root=ROOT)
    assert "segments differ from the registered plan (models or order)" in problems


def test_preflight_rejects_reordered_calls(pilot: tuple[pl.Segment, ...]) -> None:
    calls = list(pilot[0].calls)
    calls[0], calls[1] = calls[1], calls[0]
    bad = (dataclasses.replace(pilot[0], calls=tuple(calls)), *pilot[1:])
    assert "calls differ from the registered plan" in p3.preflight(
        bad, "pilot", root=ROOT
    )


def test_preflight_main_needs_matching_r_and_entrants() -> None:
    ent = ("qwen3:1.7b", "qwen3:8b", "gemma2:9b")
    segs = p3.main_plan(6, ent)
    assert p3.preflight(segs, "main", root=ROOT) == [
        "main preflight needs R and the entrants"
    ]
    problems = p3.preflight(segs, "main", root=ROOT, r_main=12, entrants=ent)
    assert "calls differ from the registered plan" in problems
    problems = p3.preflight(segs, "main", root=ROOT, r_main=6, entrants=ent[:2])
    assert "segments differ from the registered plan (models or order)" in problems
    assert p3.preflight(segs, "main", root=ROOT, r_main=7, entrants=ent)[0].startswith(
        "main plan:"
    )
    assert p3.preflight(segs, "replay", root=ROOT) == ["unknown stage 'replay'"]


def test_preflight_checks_allocation_against_the_sealed_r(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """段 2 の R が大きければ使用済みの r が段 3-2 の r と交わる

    (DD-5: 最大の候補で照合).
    """
    monkeypatch.setattr(stats, "read_stage2_main_r", lambda _root: 200)
    problems = p3.preflight(pilot, "pilot", root=ROOT)
    assert "allocation: pilot: r range overlaps used records" in problems
    assert "allocation: main: r range overlaps used records" in problems


def test_preflight_allocation_uses_the_largest_candidate(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []

    def spy(_root: Path, r_main: int) -> list[str]:
        seen.append(r_main)
        return []

    monkeypatch.setattr(stats, "check_allocation_sealed", spy)
    assert p3.preflight(pilot, "pilot", root=ROOT) == []
    assert seen == [max(stats.r_candidates())]


def test_preflight_rejects_seeds_overlapping_used(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    used = {pilot[0].calls[0].seed, pilot[0].calls[1152].seed}
    monkeypatch.setattr(stats, "stage2_seeds", lambda _r: used)
    problems = p3.preflight(pilot, "pilot", root=ROOT)
    assert "8-cell seeds overlap the used seeds" in problems
    assert "M0 seeds overlap the used seeds" in problems


def test_preflight_runs_the_renderer_checks(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []

    def fake(units: object) -> dict[str, list[str]]:
        seen.append(len(units))  # type: ignore[arg-type]
        return {"transfer1": ["broken"]}

    monkeypatch.setattr(s3o, "all_violations", fake)
    problems = p3.preflight(pilot, "pilot", root=ROOT)
    assert "renderer transfer1: broken" in problems
    assert seen == [144]  # 一意な呼び出しの列の上で 1 回、8 セル単位だけ


def test_preflight_checks_the_prompt_budget(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(obat, "MAX_PROMPT_BYTES", 100)
    problems = p3.preflight(pilot, "pilot", root=ROOT)
    assert any(
        p.startswith("prompt of ") and p.endswith("exceeds 100") for p in problems
    )


def test_preflight_checks_the_frozen_decode(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pl, "frozen_decode_problems", lambda: ["THINK differs"])
    assert "decode: THINK differs" in p3.preflight(pilot, "pilot", root=ROOT)


def test_tag_day_reads_both_encodings() -> None:
    for enc in obat.ENCODINGS:
        for day in obat.DAYS:
            assert p3.tag_day(enc, obat.TAGS[enc][day]) == day
        assert p3.tag_day(enc, "nope") is None


# ------------------------------------------------------------ CR-4 の負例


def test_m0_row_with_an_older_label_under_a_newer_tag(
    pilot: tuple[pl.Segment, ...],
) -> None:
    """札は新しい日のまま、label を古い日の行動にした行は row_day 側で拒む."""
    c = pilot[0].calls[1152]
    lever = p3.opg.M0_ARMS[c.arm]
    table = obat.state_table(lever)
    lines = c.messages[1][1].split("\n")
    room = obat.ROOMS[0]
    new_act = table[2][room][0]
    old_act = table[1][room][0]
    assert new_act != old_act
    i = next(k for k, ln in enumerate(lines) if f"条件: {room} の部屋" in ln)
    lines[i] = lines[i].replace(f"行動: {new_act} ", f"行動: {old_act} ")
    problems = p3.m0_row_problems([_with_user(c, "\n".join(lines))])
    assert problems == [
        f"{c.key()} m0: row {room}/{old_act} is not a newer-day row (tag day 2)"
    ]


def test_m0_rooms_each_once(pilot: tuple[pl.Segment, ...]) -> None:
    c = pilot[0].calls[1152]
    lines = c.messages[1][1].split("\n")
    lines[2] = lines[1]  # 6 行のまま、1 部屋が 2 回・1 部屋が 0 回
    problems = p3.m0_row_problems([_with_user(c, "\n".join(lines))])
    assert f"{c.key()} m0: rooms are not each shown once" in problems


def test_m0_calls_must_share_the_m0_seed() -> None:
    m0 = list(p3.m0_calls()[:4])
    m0[1] = dataclasses.replace(m0[1], seed=m0[1].seed + 1)
    u = p3.unit_of(m0[0])
    assert p3.seed_sharing_problems(m0) == [
        f"{u}: M0 calls do not share the m0 seed or are not 4"
    ]


def test_order_and_m0_seeds_must_not_overlap(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stats, "stage2_seeds", lambda _r: set())
    calls = list(pilot[0].calls)
    calls[1152] = dataclasses.replace(calls[1152], seed=calls[0].seed)
    assert "8-cell and M0 seeds overlap" in p3.seed_separation_problems(calls, 138)


def test_prompt_budget_needs_num_ctx(
    pilot: tuple[pl.Segment, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(obat, "NUM_CTX", 1000)
    assert p3.prompt_budget_problems(pilot[0].calls) == [
        "num_ctx does not cover the prompt budget"
    ]
