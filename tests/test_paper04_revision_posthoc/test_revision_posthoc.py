"""論文04 本文の直し — 見た後の再計算 (``scripts/paper04_revision_posthoc.py``).

分類と Δ_min の差し替えは手で組んだ値で照合する (参照値を実装から写さない)。
再計算の再現は commit した結果と byte で比べる。
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from scripts import benchmark_stage2_stats as st
from scripts import benchmark_stage3_stats as s3
from scripts import paper04_revision_posthoc as m

if TYPE_CHECKING:
    from pathlib import Path


# ---------------------------------------------------------------- 方策の族の分類


def test_breakdown_counts_by_number_of_partial_readers() -> None:
    family = {
        "a": "outcome_blind",
        "b": "outcome_blind",
        "c": "row_after_success",
        "d": "most_success_label",
    }
    pairs = [
        {"high": "a", "low": "b"},
        {"high": "c", "low": "a"},
        {"high": "c", "low": "d"},
        {"high": "d", "low": "b"},
    ]
    out = m._breakdown("v3", pairs, family)
    assert out["both_blind"] == 1
    assert out["one_reads_part"] == 2
    assert out["both_read_part"] == 1
    assert out["with_a_policy_that_reads_part"] == 3
    assert out["total"] == 4


def test_o_time_tag_relative_counts_as_blind_and_literal_as_partial() -> None:
    assert m._kind("O_time", "tag_relative") == "blind"
    assert m._kind("O_time", "tag_blind") == "blind"
    assert m._kind("O_time", "tag_literal") == "reads_part"
    assert m._kind("O_time", m.POSITION_EXTRA) == "blind"


def test_policy_pairs_over_counts_strictly_greater() -> None:
    # 差 0.10 ちょうどは数えない (fixture の |diff| > Δ_min と同じ)
    assert m._n_policy_pairs_over([0.0, 0.1, 0.25], 0.1) == 2


# ---------------------------------------------------------------- Δ_min の差し替え


def test_delta_min_context_patches_and_restores() -> None:
    before = (st.DELTA_MIN, s3.DELTA_MIN)
    with m.delta_min(0.05):
        assert (st.DELTA_MIN, s3.DELTA_MIN) == (0.05, 0.05)
    assert before == (st.DELTA_MIN, s3.DELTA_MIN)


def test_delta_min_context_restores_on_error() -> None:
    before = (st.DELTA_MIN, s3.DELTA_MIN)
    try:
        with m.delta_min(0.2):
            raise RuntimeError
    except RuntimeError:
        pass
    assert before == (st.DELTA_MIN, s3.DELTA_MIN)


# ---------------------------------------------------------------- 入力の固定


def test_pinned_set_equals_expected_paths() -> None:
    assert set(m.INPUT_SHA256) == set(m.input_paths())


def test_fixture_pin_matches_stage2_verdict_input() -> None:
    v = json.loads((m.S2 / "main" / "verdict.json").read_text(encoding="utf-8"))
    name = m.FIX1.relative_to(m._REPO_ROOT).as_posix()
    assert m.INPUT_SHA256[name] == v["inputs"]["fixture_diffs_main_sha256"]


def test_compute_refuses_on_wrong_pin() -> None:
    pinned = dict(m.INPUT_SHA256)
    first = sorted(pinned)[0]
    pinned[first] = "0" * 64
    body, problems = m.compute(pinned)
    assert body == {}
    assert any(first in p for p in problems)


# ---------------------------------------------------------------- 結果の再現


def test_recomputation_matches_committed_result() -> None:
    """記録から再計算し、照合の違反 0 かつ commit した結果と byte 一致."""
    body, problems = m.compute()
    assert problems == []
    assert m.text(body).encode("utf-8") == m.OUT_JSON.read_bytes()


def test_committed_ladder_moves_with_delta_min() -> None:
    """差し替えが判定関数に届いていること (届かなければ 3 つの値で同じ数になる)."""
    body = json.loads(m.OUT_JSON.read_text(encoding="utf-8"))
    named = {
        k: v["steps_experiment1"]["named"] for k, v in body["delta_min_sweep"].items()
    }
    assert named == {"0.05": 36, "0.10": 28, "0.15": 25}
    assert body["delta_min_sweep"]["0.10"]["steps_experiment1"] == {
        "named": 28,
        "no_policy_pair": 16,
        "worst_case": 10,
        "replicate": 0,
    }


def test_main_refuses_to_overwrite(tmp_path: Path) -> None:
    out = tmp_path / "x.json"
    out.write_text("keep", encoding="utf-8")
    assert m.main(["--out", str(out)]) == 2
    assert out.read_text(encoding="utf-8") == "keep"
