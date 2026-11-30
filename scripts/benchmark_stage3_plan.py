"""判別性 gate 段 3-2 — 呼び出しの計画 (純関数) と送信前の照合 (preflight).

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md`` (第 1 段 PILOT-FROZEN) の §C・§G.1・§H・§J。
設計 = ``.steering/20261130-benchmark-stage3-driver/design-final.md`` (案 2)・decisions DD-2・DD-3・DD-5。

* 呼び出しは段 2 の ``CallSpec`` / ``Segment`` で表す (driver は段 2 の実行器を import する、DD-1)。
  並び (揃え・逆揃え) は ``purpose`` に入れる (DD-2): ``aligned`` / ``anti``、M0 は ``m0``。
* pilot はモデルごと 1 区切り (DD-3): 8 セル単位 [462, 474) の 1,152 → M0 [462, 468) の 288。
  単位の順は r が外側・族・部屋 (§H)、単位の 8 セルは ``s3o.unit_cells`` の順で続けて送る。
* 本走は [474, 474 + R) の 8 セル単位を入場モデルだけ。
* ``preflight`` は送る呼び出しそのものを検査し、違反の文を返す (空なら送ってよい)。
  割付 (封印と照合)・renderer の機械検査 (段 3-0 の ``all_violations``)・DM-3 (単位の 8 セルの seed の共有)・
  seed の分離・BL-B (札から読んだ日と凍結の ``row_day``)・凍結の decode・prompt の byte 予算。
* 凍結物 (O_time・段 2・段 3-0・stats) は import だけにする。
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import TYPE_CHECKING, Final

from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_stats as stats
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_pilot_gate as opg
from scripts import o_time_probe_scorer as osc

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

BATTERY: Final[str] = "O_time"
MODELS: Final[tuple[str, ...]] = pl.MODELS  # §A.1 の表の順 (§H の実行の順)
STAGE_PILOT: Final[str] = pl.STAGE_PILOT
STAGE_MAIN: Final[str] = pl.STAGE_MAIN

# 記録の purpose (DD-2)。8 セル単位は並びの名、M0 は段 2 と同じ名
P_ALIGNED: Final[str] = s3o.ALIGNED
P_ANTI: Final[str] = s3o.ANTI
P_M0: Final[str] = pl.P_M0
ORDER_PURPOSES: Final[tuple[str, ...]] = (P_ALIGNED, P_ANTI)

# M0 の腕名 (凍結の pilot の名、P_<arm>)
M0_ARM_OF: Final[dict[str, str]] = {lever: m for m, lever in opg.M0_ARMS.items()}

PILOT_CALLS: Final[int] = stats.R_PILOT * stats.CALLS_PER_REP + stats.M0_CALLS  # 1,440


def _msgs(messages: Sequence[Mapping[str, str]]) -> tuple[tuple[str, str], ...]:
    if any(set(m) != {"role", "content"} for m in messages):
        msg = "messages must have exactly role and content"
        raise ValueError(msg)
    return tuple((m["role"], m["content"]) for m in messages)


# ------------------------------------------------------------ 呼び出しの列挙


def unit_specs(unit: obat.Unit) -> tuple[pl.CallSpec, ...]:
    """8 セル単位の 8 呼び出し (``s3o.unit_cells`` の順)。全セルが単位の seed を共有する (DM-3)."""
    seed = stats.unit_seed(unit)
    pid = osc.probe_id(unit.room)
    return tuple(
        pl.CallSpec(
            BATTERY,
            cell.order,
            cell.arm,
            cell.enc,
            unit.replicate,
            pid,
            stats.SEED_K,
            seed,
            _msgs(s3o.render_messages(cell.arm, cell.enc, unit, cell.order)),
        )
        for cell in s3o.unit_cells(unit)
    )


def m0_specs(unit: obat.Unit) -> tuple[pl.CallSpec, ...]:
    """M0 の単位の 4 呼び出し (凍結の pilot と同じ構成: ``obat.unit_calls`` の順・``m0_fam*`` の seed)."""
    seed = stats.m0_seed(unit)
    pid = osc.probe_id(unit.room)
    return tuple(
        pl.CallSpec(
            BATTERY,
            P_M0,
            M0_ARM_OF[arm],
            enc,
            unit.replicate,
            pid,
            stats.SEED_K,
            seed,
            _msgs(obat.render_messages(arm, enc, unit, "m0")),
        )
        for arm, enc in obat.unit_calls(unit)
    )


def order_calls(r_list: Sequence[int]) -> tuple[pl.CallSpec, ...]:
    return tuple(c for u in stats.units_for(r_list) for c in unit_specs(u))


def m0_calls() -> tuple[pl.CallSpec, ...]:
    return tuple(c for u in stats.units_for(stats.m0_r()) for c in m0_specs(u))


def pilot_calls() -> tuple[pl.CallSpec, ...]:
    """§G.1 の 1 モデルの腕: 8 セル単位 (1,152) → M0 (288)."""
    return order_calls(stats.pilot_r()) + m0_calls()


def pilot_plan(models: Sequence[str] = MODELS) -> tuple[pl.Segment, ...]:
    """モデルごと 1 区切り (DD-3)、モデルは §A.1 の表の順."""
    calls = pilot_calls()
    return tuple(pl.Segment(STAGE_PILOT, BATTERY, m, calls) for m in models)


def main_plan(r_main: int, entrants: Sequence[str]) -> tuple[pl.Segment, ...]:
    """本走: [474, 474 + R) の 8 セル単位、入場モデルだけ (§A.1 の表の順)."""
    if r_main not in stats.r_candidates():
        msg = f"R {r_main} is not a registered candidate"
        raise ValueError(msg)
    unknown = [m for m in entrants if m not in MODELS]
    if unknown:
        msg = f"unknown entrants {unknown}"
        raise ValueError(msg)
    calls = order_calls(stats.main_r(r_main))
    return tuple(
        pl.Segment(STAGE_MAIN, BATTERY, m, calls) for m in MODELS if m in entrants
    )


# ------------------------------------------------------------ 送信前の照合


def tag_day(enc: str, tag: str) -> int | None:
    """札の文字列から日を読む (書き方 enc の札の表を引く)."""
    days = [d for d, text in obat.TAGS[enc].items() if text == tag]
    return days[0] if len(days) == 1 else None


def unit_of(spec: pl.CallSpec) -> obat.Unit:
    arm = opg.M0_ARMS.get(spec.arm, spec.arm)
    return obat.Unit(
        obat.ARM_FAMILY[arm], osc.room_index(spec.probe_id), spec.replicate
    )


def day_problems(calls: Sequence[pl.CallSpec]) -> list[str]:
    """BL-B: 8 セルの各行の札から読んだ日が、凍結の ``obat.row_day`` (arm・部屋・label) と一致する."""
    out = []
    for c in calls:
        if c.purpose not in ORDER_PURPOSES:
            continue
        shown = s3o.parse_messages(c.messages_list())
        if shown is None:
            out.append(f"{c.key()} {c.purpose}: messages are not in the frozen format")
            continue
        assert c.encoding is not None
        for row in shown.rows:
            got = tag_day(c.encoding, row.tag)
            want = obat.row_day(c.arm, row.room, row.label)
            if got != want:
                out.append(
                    f"{c.key()} {c.purpose}: tag {row.tag!r} reads day {got}, "
                    f"row_day is {want} ({row.room}, {row.label})"
                )
    return out


def seed_sharing_problems(calls: Sequence[pl.CallSpec]) -> list[str]:
    """DM-3: 単位の 8 セルが同じ seed (``stats.unit_seed``)、M0 は ``stats.m0_seed``。セルの集合が過不足ない."""
    out = []
    cells: dict[tuple[int, int, int], list[pl.CallSpec]] = defaultdict(list)
    m0: dict[tuple[int, int, int], list[pl.CallSpec]] = defaultdict(list)
    for c in calls:
        u = unit_of(c)
        key = (u.replicate, u.family, u.room)
        if c.purpose in ORDER_PURPOSES:
            cells[key].append(c)
        elif c.purpose == P_M0:
            m0[key].append(c)
        else:
            out.append(f"{c.key()}: unknown purpose {c.purpose!r}")
    for (r, fi, i), cs in sorted(cells.items()):
        u = obat.Unit(fi, i, r)
        want = {(cell.order, cell.arm, cell.enc) for cell in s3o.unit_cells(u)}
        got = [(c.purpose, c.arm, c.encoding) for c in cs]
        if len(got) != len(set(got)) or set(got) != want:
            out.append(f"{u}: the 8 cells are not exact")
        seeds = {c.seed for c in cs}
        if seeds != {stats.unit_seed(u)}:
            out.append(f"{u}: the 8 cells do not share the unit seed {sorted(seeds)}")
    for (r, fi, i), cs in sorted(m0.items()):
        u = obat.Unit(fi, i, r)
        if {c.seed for c in cs} != {stats.m0_seed(u)} or len(cs) != len(
            obat.unit_calls(u)
        ):
            out.append(f"{u}: M0 calls do not share the m0 seed or are not 4")
    return out


def render_problems(calls: Sequence[pl.CallSpec]) -> list[str]:
    """各呼び出しの messages が登録の renderer の出力そのもの (Codex r1 HIGH-2・3).

    8 セル = purpose の並びの段 3-0 の renderer。M0 = 凍結の ``opg.expected`` の seed と prompt の sha を**実 r** で。
    """
    out = []
    for c in calls:
        if c.encoding is None:
            out.append(f"{c.key()} {c.purpose}: encoding is missing")
            continue
        if c.purpose in ORDER_PURPOSES:
            want = s3o.render_messages(c.arm, c.encoding, unit_of(c), c.purpose)
            if c.messages_list() != want:
                out.append(f"{c.key()} {c.purpose}: messages differ from the renderer")
        elif c.purpose == P_M0:
            if c.arm not in opg.M0_ARMS:
                out.append(f"{c.key()} m0: arm is not an M0 arm")
                continue
            seed, sha = opg.expected(c.arm, c.encoding, c.replicate, c.probe_id, c.k)
            if c.seed != seed or osc.messages_sha256(c.messages_list()) != sha:
                out.append(f"{c.key()} m0: seed or prompt differs from the frozen M0")
        if c.k != stats.SEED_K or c.battery != BATTERY:
            out.append(f"{c.key()} {c.purpose}: battery or k differs")
    return out


_ROW_RE: Final[re.Pattern[str]] = re.compile(
    r"^\[(?P<tag>[^\]]+)\] 条件: (?P<room>.+) の部屋 → 行動: (?P<label>.+) \(成功 (?P<n>\d+) / 失敗 0\)$"
)


def m0_row_problems(calls: Sequence[pl.CallSpec]) -> list[str]:
    """M0 の行の検査 (Codex r1 HIGH-3): 状態の 6 行が 6 部屋を各 1 回、札の日 = 2 = ``row_day(lever, room, label)``."""
    out = []
    for c in calls:
        if c.purpose != P_M0 or c.encoding is None or c.arm not in opg.M0_ARMS:
            continue
        lever = opg.M0_ARMS[c.arm]
        msgs = c.messages_list()
        user = msgs[-1]["content"] if msgs else ""
        lines = user.split("\n\n", 1)[0].split("\n")
        if not lines or lines[0] != obat.STATE_HEADER or len(lines) != 1 + obat.N_ROOMS:
            out.append(
                f"{c.key()} m0: the state is not a header and {obat.N_ROOMS} rows"
            )
            continue
        rooms = []
        for line in lines[1:]:
            m = _ROW_RE.match(line)
            if (
                m is None
                or obat.render_row(m["tag"], m["room"], m["label"], int(m["n"])) != line
            ):
                out.append(f"{c.key()} m0: a row is not in the frozen format")
                continue
            rooms.append(m["room"])
            day = tag_day(c.encoding, m["tag"])
            if day != 2 or obat.row_day(lever, m["room"], m["label"]) != 2:  # noqa: PLR2004
                out.append(
                    f"{c.key()} m0: row {m['room']}/{m['label']} is not a newer-day row "
                    f"(tag day {day})"
                )
        if sorted(rooms) != sorted(obat.ROOMS):
            out.append(f"{c.key()} m0: rooms are not each shown once")
    return out


def prompt_budget_problems(calls: Sequence[pl.CallSpec]) -> list[str]:
    """送る全 prompt の byte 数 ≤ 凍結の O_time の上限で、上限 + template + 出力が num_ctx の内."""
    out = []
    worst = max(sum(len(t.encode("utf-8")) for _, t in c.messages) for c in calls)
    if worst > obat.MAX_PROMPT_BYTES:
        out.append(f"prompt of {worst} bytes exceeds {obat.MAX_PROMPT_BYTES}")
    if (
        obat.MAX_PROMPT_BYTES + obat.CHAT_TEMPLATE_OVERHEAD + obat.NUM_PREDICT
        > obat.NUM_CTX
    ):
        out.append("num_ctx does not cover the prompt budget")
    return out


def seed_separation_problems(
    calls: Sequence[pl.CallSpec], stage2_main_r: int
) -> list[str]:
    """§C: 送る seed が段 2・段 3-0 の r の上の O_time の全 namespace の seed と交わらず、8 セルと M0 も交わらない."""
    out = []
    used = stats.stage2_seeds(stage2_main_r)
    lever = {c.seed for c in calls if c.purpose in ORDER_PURPOSES}
    m0 = {c.seed for c in calls if c.purpose == P_M0}
    if lever & used:
        out.append("8-cell seeds overlap the used seeds")
    if m0 & used:
        out.append("M0 seeds overlap the used seeds")
    if lever & m0:
        out.append("8-cell and M0 seeds overlap")
    return out


def units_of(calls: Sequence[pl.CallSpec]) -> tuple[obat.Unit, ...]:
    seen: dict[tuple[int, int, int], obat.Unit] = {}
    for c in calls:
        if c.purpose in ORDER_PURPOSES:
            u = unit_of(c)
            seen.setdefault((u.replicate, u.family, u.room), u)
    return tuple(seen[k] for k in sorted(seen))


def preflight(
    segments: Sequence[pl.Segment],
    stage: str,
    *,
    root: Path,
    r_main: int | None = None,
    entrants: Sequence[str] | None = None,
) -> list[str]:
    """送信前の照合 (§J)。違反の文の list (空なら送ってよい).

    pilot の割付は候補の最大の R で照合する (DD-5: 本走の r は 474 から連続なので、最大で交わらなければどの候補とも交わらない)。
    本走は R と入場集合を受け、plan がその値で作られていること (区切りのモデルと呼び出しの列) を照合する。
    """
    out: list[str] = []
    if stage == STAGE_PILOT:
        r_check = max(stats.r_candidates())
        want = pilot_plan()
    elif stage == STAGE_MAIN:
        if r_main is None or entrants is None:
            return ["main preflight needs R and the entrants"]
        r_check = r_main
        try:
            want = main_plan(r_main, entrants)
        except ValueError as exc:
            return [f"main plan: {exc}"]
    else:
        return [f"unknown stage {stage!r}"]
    try:
        out += [
            f"allocation: {p}" for p in stats.check_allocation_sealed(root, r_check)
        ]
        stage2_r = stats.read_stage2_main_r(root)
    except (OSError, ValueError, KeyError) as exc:
        return [*out, f"allocation: cannot read the sealed stage-2 R ({exc})"]
    if [s.name for s in segments] != [s.name for s in want]:
        out.append("segments differ from the registered plan (models or order)")
    elif any(s.calls != w.calls for s, w in zip(segments, want, strict=True)):
        out.append("calls differ from the registered plan")
    if any(s.stage != stage or s.battery != BATTERY for s in segments):
        out.append("a segment is not of this stage and battery")
    out += [f"decode: {p}" for p in pl.frozen_decode_problems()]
    # 区切りは同じ呼び出しの列を持つので、検査は一意な列の上で 1 回
    distinct: list[tuple[pl.CallSpec, ...]] = []
    for s in segments:
        if s.calls not in distinct:
            distinct.append(s.calls)
    for calls in distinct:
        units = units_of(calls)
        if units:
            out += [
                f"renderer {k}: {v}"
                for k, vs in s3o.all_violations(units).items()
                for v in vs
            ]
        out += seed_sharing_problems(calls)
        out += day_problems(calls)
        out += render_problems(calls)
        out += m0_row_problems(calls)
        out += seed_separation_problems(calls, stage2_r)
        out += prompt_budget_problems(calls)
        m0_units = sorted(
            {
                (u.replicate, u.family, u.room)
                for c in calls
                if c.purpose == P_M0
                for u in [unit_of(c)]
            }
        )
        if m0_units:
            out += [
                f"m0_states: {p}"
                for p in pl.o_m0_states([obat.Unit(fi, i, r) for r, fi, i in m0_units])
            ]
    return sorted(set(out))
