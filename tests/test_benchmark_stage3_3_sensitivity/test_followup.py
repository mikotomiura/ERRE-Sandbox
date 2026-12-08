"""判別性 gate 段 3-3 — 追加の記述 (q/r の寄与の分解・replicate の内の相関と SD)."""

from __future__ import annotations

import numpy as np
import pytest
from scripts import benchmark_stage3_3_followup as f


@pytest.mark.parametrize(
    ("qa", "ra", "qb", "rb"),
    [(0.9, 0.7, 0.8, 0.55), (1.0, 0.5, 0.6, 0.2), (0.75, 0.45, 0.97, 0.61)],
)
def test_decomposition_is_exact(qa: float, ra: float, qb: float, rb: float) -> None:
    d = f.decompose(qa, ra, qb, rb)
    assert d["delta_C"] == pytest.approx(qa * (2 * ra - 1) - qb * (2 * rb - 1))
    assert d["q_part"] + d["r_part"] == pytest.approx(d["delta_C"], abs=1e-12)


def test_decomposition_q_part_vanishes_at_half() -> None:
    """r̄ = 0.5 なら q の差は C の差に寄与しない."""
    d = f.decompose(0.9, 0.6, 0.5, 0.4)
    assert d["q_part"] == pytest.approx(0.0, abs=1e-12)


def test_deff_near_one_without_clustering() -> None:
    rng = np.random.default_rng(0)
    x = rng.normal(size=12 * 4000)
    got = f.deff(x, 12)["deff"]
    assert got is not None
    assert 0.9 < got < 1.1


def test_deff_near_m_when_replicates_are_constant() -> None:
    rng = np.random.default_rng(1)
    reps = rng.normal(size=500)
    x = np.repeat(reps, 12)
    out = f.deff(x, 12)
    assert out["deff"] == pytest.approx(12.0, rel=0.02)
    assert out["icc"] == pytest.approx(1.0, abs=0.02)


def test_deff_none_for_constant_units() -> None:
    assert f.deff(np.ones(24), 12)["deff"] is None


def test_recomputation_matches_committed_result() -> None:
    body, problems = f.compute()
    assert problems == []
    assert f.sens.text(body).encode("utf-8") == f.OUT_JSON.read_bytes()


def test_parser_check_reproduces_committed_sample_and_compare() -> None:
    """標本 (blind・key・shapes) を記録から作り直すと commit したものと一致する.

    照合の結果 (不一致の行) も再現する。
    """
    import json

    from scripts import benchmark_stage3_3_parser_check as pc
    from scripts import benchmark_stage3_3_sensitivity as sens

    rs = pc.rows()
    picked = pc.sample(rs)
    key = {r["id"]: r["parsed"] for r in picked}
    assert sens.text(key).encode("utf-8") == (pc.DIR / "key.json").read_bytes()
    assert (
        sens.text(pc.shapes(rs)).encode("utf-8")
        == (pc.DIR / "shapes.json").read_bytes()
    )
    reading = json.loads((pc.DIR / "main_reading.json").read_text(encoding="utf-8"))
    assert set(reading) == set(key)
    disagree = [
        i for i in key if key[i] != (None if reading[i] == "none" else reading[i])
    ]
    committed = json.loads((pc.DIR / "compare.json").read_text(encoding="utf-8"))
    assert sorted(disagree) == sorted(committed["disagree"])
