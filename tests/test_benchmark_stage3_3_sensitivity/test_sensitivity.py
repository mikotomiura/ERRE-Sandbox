"""判別性 gate 段 3-3 — 解析単位の感度の再計算 (記述).

束ねの reshape は、単位の順を凍結の単位の列 (``un.unit_ids``・``s3.units_for``)
から作った合成の値で確かめる (memory feedback_fixture_mirrors_checker_not_production:
束ねの関数の側から期待値を作らない)。入力の sha の固定は、段 2 の verdict.json が
記録した records の sha と照合する (自己言及にしない)。
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import numpy as np
import pytest
from scripts import benchmark_stage2_stats as st
from scripts import benchmark_stage2_units as un
from scripts import benchmark_stage3_3_sensitivity as m
from scripts import benchmark_stage3_stats as s3

if TYPE_CHECKING:
    from pathlib import Path

# ---------------------------------------------------------------- 束ね


@pytest.mark.parametrize("battery", ["v2", "v3", "O_time"])
def test_bundle_groups_units_by_item_type_in_stage2_order(battery: str) -> None:
    """単位の値 = 型の番号 (r・k に依らない) なら、束ねた値は型の番号の列になる."""
    rs = [7, 8, 9]
    ids = un.unit_ids(battery, rs)
    if battery == "O_time":
        type_of = [fi * 6 + i for _, fi, i in ids]
    else:
        type_of = [qi for _, qi, _ in ids]
    x = np.array([type_of], dtype=float)
    got = m.bundle(x, len(rs), un.UNITS_PER_REP[battery], m.TYPE_GROUP[battery])
    n_types = max(type_of) + 1
    assert got.shape == (1, n_types)
    assert got[0].tolist() == list(range(n_types))


@pytest.mark.parametrize("battery", ["v2", "v3"])
def test_bundle_does_not_mix_r_into_types(battery: str) -> None:
    """値 = r なら、どの型も r の平均になる (r を型と取り違えると崩れる)."""
    rs = [0, 1, 2, 3]
    ids = un.unit_ids(battery, rs)
    x = np.array([[float(r) for r, _, _ in ids]])
    got = m.bundle(x, len(rs), un.UNITS_PER_REP[battery], m.TYPE_GROUP[battery])
    assert np.allclose(got, 1.5)


def test_bundle_stage3_unit_order() -> None:
    rs = s3.main_r(3)
    x = np.array(
        [[u.family * 6 + u.room + 100 * u.replicate for u in s3.units_for(rs)]]
    )
    got = m.bundle(x, 3, s3.UNITS_PER_REP, 1)
    want = [t + 100 * float(np.mean(rs)) for t in range(12)]
    assert np.allclose(got[0], want)


def test_bundle_rejects_wrong_shape() -> None:
    with pytest.raises(ValueError, match="shape"):
        m.bundle(np.zeros((2, 25)), 2, 12, 1)
    with pytest.raises(ValueError, match="shape"):
        m.bundle(np.zeros((2, 120)), 2, 60, 7)


def test_by_replicate_means_within_r() -> None:
    x = np.array([[1, 1, 3, 3, 5, 5]], dtype=float)
    assert m.by_replicate(x, 3, 2).tolist() == [[1.0, 3.0, 5.0]]


# ---------------------------------------------------------------- 天井と要る型の数


def test_n_needed_is_the_smallest_n() -> None:
    level = st.ALPHA / 30
    n = m.n_needed(0.3, level)
    assert n is not None
    assert m.lower(np.full(n, 0.3), level) >= st.DELTA_MIN
    assert m.lower(np.full(n - 1, 0.3), level) < st.DELTA_MIN


def test_n_needed_none_when_mean_not_over_delta_min() -> None:
    assert m.n_needed(st.DELTA_MIN, st.ALPHA / 30) is None
    assert m.n_needed(0.0, st.ALPHA / 30) is None


def test_ceiling_is_lower_bound_of_constant_series() -> None:
    d = np.array([0.1, 0.5, 0.9])
    level = st.ALPHA / 120
    assert m.ceiling(d, level) == m.lower(np.full(3, 0.5), level)


# ---------------------------------------------------------------- 入力の固定


def test_pinned_set_equals_expected_paths() -> None:
    assert set(m.INPUT_SHA256) == set(m.input_paths())


def test_stage2_pins_match_stage2_verdict_inputs() -> None:
    """records の固定値 = 段 2 の verdict.json が記録した sha.

    固定を実物から写したことの照合。
    """
    v = json.loads((m.S2 / "main" / "verdict.json").read_text(encoding="utf-8"))
    segs = v["inputs"]["segments"]
    root = "experiments/20261126-benchmark-stage2-discriminability/results/main"
    for key, seg in segs.items():
        _, battery, model = key.split("/")
        name = f"{root}/{battery}/{model.replace(':', '_')}/attempt-1/records.jsonl"
        assert m.INPUT_SHA256[name] == seg["records_sha256"]
    assert len(segs) == 18
    assert (
        v["inputs"]["models_json_sha256"]
        == m.INPUT_SHA256[
            "experiments/20261126-benchmark-stage2-discriminability/results/models.json"
        ]
    )


def test_check_inputs_flags_tampered_missing_and_unreadable(tmp_path: Path) -> None:
    a = tmp_path / "a.txt"
    a.write_bytes(b"x")
    good = m._sha(a)
    assert m.check_inputs({"a": a}, {"a": good}) == []
    assert any("sha256" in p for p in m.check_inputs({"a": a}, {"a": "0" * 64}))
    assert any("pinned input set" in p for p in m.check_inputs({"a": a}, {}))
    assert any(
        "unreadable" in p for p in m.check_inputs({"a": tmp_path / "no"}, {"a": good})
    )


def test_compute_refuses_on_wrong_pin() -> None:
    pinned = dict(m.INPUT_SHA256)
    first = sorted(pinned)[0]
    pinned[first] = "0" * 64
    body, problems = m.compute(pinned)
    assert body == {}
    assert any(first in p for p in problems)


# ---------------------------------------------------------------- 結果の再現


def test_recomputation_matches_committed_result() -> None:
    """記録から再計算し、照合の違反 0 かつ commit した結果と byte 一致 (約 6 秒)."""
    body, problems = m.compute()
    assert problems == []
    assert m.text(body).encode("utf-8") == m.OUT_JSON.read_bytes()
