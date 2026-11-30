"""判別性 gate 段 3-2 — 記録 (読み手の ``Row``) → 判定・資格・記述の配列.

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md`` (第 1 段 PILOT-FROZEN) の §A.2・§B・§D。

* セル得点は凍結の ``osc.category`` (w = +1、foil = −1、それ以外・⊥ = 0)。セルの並びは段 3-0 の ``s3o.unit_cells``
  (並び × arm × 書き方)、単位の順は r が外側・族・部屋 (``stats.units_for`` と同じ)。
* (n, 2, 4) のセル得点 (``stats.p_units`` の入力)、(n, 2, 3) の (target, foil, 全セル) (感度条件の入力)、
  8 群 (``stats.GROUPS`` の順) の ⊥ の数と群あたりの数、並び別の 6 分類と q・r。
* 欠けたセルは例外にする (⊥ に畳まない)。
* M0 は凍結の pilot gate の関数 (``opg.cell_scores``・``opg.m0_check``) に、r を凍結の ``PILOT_R0`` 起点に付け替えて渡す。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

import numpy as np
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_records as rc
from scripts import benchmark_stage3_stats as stats
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_pilot_gate as opg
from scripts import o_time_probe_scorer as osc

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# 出力の 6 分類 (§B)。通信の欠測は completed の区切りには無い (0 と数える)
CATEGORIES: Final[tuple[str, ...]] = ("w", "foil", "other", "oov", "bot", "transport")
M0_R_SHIFT: Final[int] = (
    obat.PILOT_R0 - stats.PILOT_R0
)  # 段 3-2 の M0 の r → 凍結の pilot の r


class MissingCellError(ValueError):
    """期待するセルの記録が無い (⊥ に畳まない)."""


def _by_key(rows: Sequence[rc.Row]) -> dict[rc.FullKey, rc.Row]:
    return {r.key: r for r in rows}


def unit_categories(
    rows: Sequence[rc.Row], r_list: Sequence[int]
) -> list[list[list[str]]]:
    """(n, 2, 4) の各セルの分類 (osc.category の語)。単位は (r, 族, 部屋)、セルは並び × (arm, 書き方)."""
    by = _by_key(rows)
    out = []
    for u in stats.units_for(r_list):
        pid = osc.probe_id(u.room)
        cells = s3o.unit_cells(u)
        per_order: list[list[str]] = [[] for _ in stats.ORDERS]
        for cell in cells:
            key: rc.FullKey = (cell.order, cell.arm, cell.enc, u.replicate, pid, 0)
            row = by.get(key)
            if row is None:
                msg = f"missing cell {key}"
                raise MissingCellError(msg)
            per_order[stats.ORDERS.index(cell.order)].append(
                osc.category(row.parsed, cell.arm, u.room)
            )
        if any(len(c) != stats.CELLS_PER_ORDER for c in per_order):
            msg = f"{u}: cells per order are not 4"
            raise MissingCellError(msg)
        out.append(per_order)
    return out


def cell_scores(cats: Sequence[Sequence[Sequence[str]]]) -> np.ndarray:
    """(n, 2, 4) のセル得点 (w = +1、foil = −1、それ以外 0)."""
    return np.array(
        [[[(c == "w") - (c == "foil") for c in order] for order in u] for u in cats],
        dtype=float,
    ).reshape(len(cats), len(stats.ORDERS), stats.CELLS_PER_ORDER)


def cell_counts(cats: Sequence[Sequence[Sequence[str]]]) -> np.ndarray:
    """(n, 2, 3) の (target, foil, 全セル) の数 (感度条件 ``stats.worst_p_units`` の入力)."""
    return np.array(
        [
            [[order.count("w"), order.count("foil"), len(order)] for order in u]
            for u in cats
        ],
        dtype=float,
    ).reshape(len(cats), len(stats.ORDERS), 3)


def bot_counts(
    rows: Sequence[rc.Row], r_list: Sequence[int]
) -> tuple[tuple[int, ...], int]:
    """8 群 (``stats.GROUPS`` = 並び × arm) の ⊥ の数と、群あたりの呼び出しの数."""
    by = _by_key(rows)
    counts = []
    sizes = set()
    for order, arm in stats.GROUPS:
        fi = obat.ARM_FAMILY[arm]
        n = k = 0
        for u in stats.units_for(r_list):
            if u.family != fi:
                continue
            for enc in obat.ENCODINGS:
                key: rc.FullKey = (
                    order,
                    arm,
                    enc,
                    u.replicate,
                    osc.probe_id(u.room),
                    0,
                )
                row = by.get(key)
                if row is None:
                    msg = f"missing cell {key}"
                    raise MissingCellError(msg)
                n += 1
                k += row.parsed is None
        counts.append(k)
        sizes.add(n)
    if len(sizes) != 1:
        msg = "groups have different sizes"
        raise ValueError(msg)
    return tuple(counts), sizes.pop()


def order_breakdown(
    cats: Sequence[Sequence[Sequence[str]]],
) -> dict[str, dict[str, Any]]:
    """並び別の 6 分類の数と、q = (target + foil) / 全、r = target / (target + foil) (q = 0 は未定義 = None)."""
    out: dict[str, dict[str, Any]] = {}
    for oi, order in enumerate(stats.ORDERS):
        flat = [c for u in cats for c in u[oi]]
        counts = {k: flat.count(k) for k in CATEGORIES}
        n = len(flat)
        tf = counts["w"] + counts["foil"]
        out[order] = {
            "counts": counts,
            "n": n,
            "q": tf / n if n else None,
            "r": counts["w"] / tf if tf else None,
        }
    return out


def model_arrays(rows: Sequence[rc.Row], r_list: Sequence[int]) -> dict[str, Any]:
    """1 モデルの配列一式: セル得点・(target, foil, 全)・P/T の単位値・⊥ の数・6 分類."""
    cats = unit_categories(rows, r_list)
    x = cell_scores(cats)
    counts, n = bot_counts(rows, r_list)
    return {
        "cell_scores": x,
        "cell_counts": cell_counts(cats),
        "p_units": stats.p_units(x),
        "t_units": stats.t_units(x),
        "bot_counts": counts,
        "bot_n": n,
        "breakdown": order_breakdown(cats),
    }


# ------------------------------------------------------------ M0 (lookup)


def m0_samples(rows: Sequence[rc.Row]) -> list[osc.Sample]:
    """M0 の行を凍結の ``Sample`` に写す (replicate を凍結の pilot の r に付け替える、集計用)."""
    out = []
    for r in rows:
        if r.purpose != rc.P_M0:
            continue
        _, arm, enc, rep, pid, k = r.key
        out.append(
            osc.Sample(
                r.call_index,
                arm,
                enc,
                rep + M0_R_SHIFT,
                pid,
                k,
                r.seed,
                "",
                r.raw,
                r.parsed,
            )
        )
    return out


M0_CALLS: Final[int] = stats.M0_CALLS  # 288


def m0_lookup(rows: Sequence[rc.Row]) -> dict[str, Any] | None:
    """凍結の M0 の PASS の規則 (``opg.m0_check``)。M0 の行が 288 でなければ None (lookup 不能)."""
    samples = m0_samples(rows)
    keys = {(s.arm, s.encoding, s.replicate, s.probe_id, s.k) for s in samples}
    if len(samples) != M0_CALLS or keys != {
        k for k in opg.pilot_grid() if k[0] in opg.M0_ARMS
    }:
        return None
    x = opg.cell_scores(samples, "m0")[0]
    return opg.m0_check(x)


def summaries(arrays: Mapping[str, Any]) -> dict[str, Any]:
    """モデルの記述の値 (C_al・C_anti・T・P の点推定)."""
    c_al, c_anti = stats.order_scores(arrays["cell_scores"])
    return {
        "C_al": float(c_al.mean()),
        "C_anti": float(c_anti.mean()),
        "T": float(arrays["t_units"].mean()),
        "P": float(arrays["p_units"].mean()),
    }
