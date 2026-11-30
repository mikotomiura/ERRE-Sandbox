"""段 3-2 の units (記録 → 配列) の test: 既知解・欠けの例外・M0 の lookup

(§A.2・§B・§D).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest
from scripts import benchmark_stage3_records as rc
from scripts import benchmark_stage3_stats as stats
from scripts import benchmark_stage3_units as un
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_scorer as osc

from tests.test_benchmark_stage3_driver import fakes

if TYPE_CHECKING:
    import pathlib

    from scripts import benchmark_stage2_plan as pl

PILOT_R = list(range(462, 474))


def _rows(
    tmp: pathlib.Path, answer: fakes.Answer, model: str = "qwen3:8b"
) -> list[rc.Row]:
    fakes.pilot_run(tmp / "run", answer)
    run = rc.read_run(tmp / "run", "pilot", fakes.reference())
    assert run.violations == []
    return run.by_model()[model].rows


@pytest.fixture(scope="module")
def mixed_rows(tmp_path_factory: pytest.TempPathFactory) -> list[rc.Row]:
    """セルごとに w / foil / 第三の行動 / Ω 外 / ⊥ を混ぜた記録."""

    def answer(_m: str, spec: pl.CallSpec) -> str:
        w, foil = fakes.w_and_foil(spec)
        if spec.purpose == "m0":
            return w
        fam = obat.ARM_FAMILY[fakes.lever_arm(spec)]
        other = next(a for a in obat.family_actions(fam) if a not in (w, foil))
        oov = next(a for a in obat.ACTIONS if a not in obat.family_actions(fam))
        k = (spec.replicate + osc.room_index(spec.probe_id) + len(spec.purpose)) % 5
        return [w, foil, other, oov, "わからない"][k]

    return _rows(tmp_path_factory.mktemp("u"), answer)


def test_known_solution_positional(tmp_path: pathlib.Path) -> None:
    a = un.model_arrays(_rows(tmp_path, fakes.positional("w", "foil")), PILOT_R)
    assert a["cell_scores"].shape == (144, 2, 4)
    assert un.summaries(a) == {"C_al": 1.0, "C_anti": -1.0, "T": 0.0, "P": 1.0}
    assert a["bot_counts"] == (0,) * 8
    assert a["bot_n"] == 144
    assert a["breakdown"]["aligned"]["r"] == 1.0
    assert a["breakdown"]["anti"]["r"] == 0.0
    assert a["breakdown"]["anti"]["q"] == 1.0


def test_known_solution_reversed_and_flat(tmp_path: pathlib.Path) -> None:
    a = un.model_arrays(_rows(tmp_path, fakes.positional("foil", "w")), PILOT_R)
    assert un.summaries(a)["P"] == -1.0
    b = un.model_arrays(_rows(tmp_path / "b", fakes.always_w), PILOT_R)
    assert un.summaries(b) == {"C_al": 1.0, "C_anti": 1.0, "T": 1.0, "P": 0.0}


def test_cells_match_the_frozen_category(mixed_rows: list[rc.Row]) -> None:
    """セル得点・数・6 分類が、凍結の ``osc.category`` で行を直接数えた値と一致する."""
    a = un.model_arrays(mixed_rows, PILOT_R)
    by = {r.key: r for r in mixed_rows}
    units = stats.units_for(PILOT_R)
    for n, u in enumerate(units):
        for oi, order in enumerate(stats.ORDERS):
            ci = 0
            for arm in obat.FAMILIES[u.family]:
                for enc in obat.ENCODINGS:
                    row = by[(order, arm, enc, u.replicate, osc.probe_id(u.room), 0)]
                    cat = osc.category(row.parsed, arm, u.room)
                    assert a["cell_scores"][n, oi, ci] == (cat == "w") - (cat == "foil")
                    ci += 1
    counts = {o: dict.fromkeys(un.CATEGORIES, 0) for o in stats.ORDERS}
    for r in mixed_rows:
        if r.purpose in stats.ORDERS:
            counts[r.purpose][
                osc.category(r.parsed, r.key[1], osc.room_index(r.key[4]))
            ] += 1
    for order in stats.ORDERS:
        br = a["breakdown"][order]
        assert br["counts"] == counts[order]
        assert br["n"] == 576
        tf = counts[order]["w"] + counts[order]["foil"]
        assert br["q"] == tf / 576
        assert br["r"] == counts[order]["w"] / tf
    np.testing.assert_array_equal(
        a["cell_counts"][..., 0], (a["cell_scores"] == 1).sum(axis=-1)
    )
    np.testing.assert_array_equal(
        a["cell_counts"][..., 1], (a["cell_scores"] == -1).sum(axis=-1)
    )
    assert set(a["cell_counts"][..., 2].ravel()) == {4.0}
    np.testing.assert_allclose(a["p_units"], stats.p_units(a["cell_scores"]))


def test_bot_counts_by_group(mixed_rows: list[rc.Row]) -> None:
    counts, n = un.bot_counts(mixed_rows, PILOT_R)
    assert n == 144
    want = []
    for order, arm in stats.GROUPS:
        want.append(
            sum(
                1
                for r in mixed_rows
                if r.purpose == order and r.key[1] == arm and r.parsed is None
            )
        )
    assert list(counts) == want
    assert sum(counts) > 0


def test_missing_cell_raises(mixed_rows: list[rc.Row]) -> None:
    rows = [r for r in mixed_rows if r.call_index != 3]
    with pytest.raises(un.MissingCellError):
        un.unit_categories(rows, PILOT_R)
    with pytest.raises(un.MissingCellError):
        un.bot_counts(rows, PILOT_R)


def test_m0_lookup_pass_fail_and_incomplete(
    tmp_path: pathlib.Path, mixed_rows: list[rc.Row]
) -> None:
    res = un.m0_lookup(mixed_rows)
    assert res is not None
    assert res["passed"] is True
    assert res["n_units"] == 72
    m0_rows = [r for r in mixed_rows if r.purpose == "m0"]
    assert len(m0_rows) == 288
    assert {s.replicate for s in un.m0_samples(mixed_rows)} == set(range(300, 306))
    # 1 行欠けると lookup 不能 (0 で埋めて合否を出さない、Codex r1 MEDIUM-7)
    assert un.m0_lookup([r for r in mixed_rows if r is not m0_rows[0]]) is None

    def foil_m0(_m: str, spec: pl.CallSpec) -> str:
        w, foil = fakes.w_and_foil(spec)
        return foil if spec.purpose == "m0" else w

    bad = un.m0_lookup(_rows(tmp_path, foil_m0))
    assert bad is not None
    assert bad["passed"] is False
