"""判別性 gate 段 3-1 — 段 2 本走の O_time の記録の層別 (rules.md FROZEN).

test は合成の choices だけを使う。段 2 の実の記録の得点は計算しない
(rules.md §0: 凍結の前に見ない)。陽性対照の choices は、凍結の fixture の
Context (= 段 2 と同じ乱順の表示) に方策を当てて作る
(memory feedback_fixture_mirrors_checker_not_production: 検査側の層の関数から作らない)。
負例 (壊した層・壊した prompt の sha・欠けたセル) は検査関数を使わずに作る。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import TYPE_CHECKING, Any

import numpy as np
import pytest
from scripts import benchmark_stage3_order as so
from scripts import benchmark_stage3_reanalysis as m
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_fixtures as ofx
from scripts import o_time_probe_scorer as osc

if TYPE_CHECKING:
    from collections.abc import Callable


FEW = m.r_list()[:6]  # 表示の回転 (r + i) mod 3 の 2 巡


def _choices(
    policy: Callable[[ofx.Context], str | None], rs: list[int]
) -> dict[tuple[Any, ...], str | None]:
    out: dict[tuple[Any, ...], str | None] = {}
    for u in m.units(rs):
        for arm, enc in obat.unit_calls(u):
            out[(arm, enc, u.replicate, osc.probe_id(u.room), 0)] = policy(
                ofx.context(arm, enc, u)
            )
    return out


def _prompts(rs: list[int]) -> dict[tuple[Any, ...], str]:
    """記録の prompt の sha の代わり: 凍結の renderer を直接 hash する."""
    out = {}
    for u in m.units(rs):
        for arm, enc in obat.unit_calls(u):
            blob = osc.messages_sha256(obat.render_messages(arm, enc, u))
            out[(arm, enc, u.replicate, osc.probe_id(u.room), 0)] = blob
    return out


# ---------------------------------------------------------------- 凍結の結び付き


def test_rules_sha_matches_constant() -> None:
    assert hashlib.sha256(m.RULES.read_bytes()).hexdigest() == m.RULES_SHA256


def test_compute_refuses_when_rules_differ(tmp_path: Any) -> None:
    fake = tmp_path / "rules.md"
    fake.write_bytes(m.RULES.read_bytes() + b"\n")
    with pytest.raises(RuntimeError, match=r"rules\.md sha256 differs"):
        m.compute(rules=fake)


def test_constants_copy_rules_md() -> None:
    text = m.RULES.read_text(encoding="utf-8")
    for rel, sha in m.INPUT_SHA256.items():
        assert f"| {rel} | {sha} |" in text
    assert "Δ_P = 0.10" in text
    assert m.DELTA_P == 0.10
    assert "r ∈ [324, 462)" in text
    assert (m.R0, m.R0 + m.R_COUNT) == (324, 462)
    quoted = re.findall(r"^> (.+)$", text, flags=re.MULTILINE)
    assert quoted == [m.STOP_SENTENCE]
    assert "・".join(m.MODELS) in text


# ---------------------------------------------------------------- 層 (rules.md §3)


def test_strata_split_each_unit_exactly_in_half() -> None:
    us = m.units(m.r_list())
    assert len(us) == m.R_COUNT * 12
    assert m.check_strata(us) == []
    for u in us:
        assert {m.stratum(u, a) for a in obat.FAMILIES[u.family]} == {m.BACK, m.FRONT}


def test_stratum_agrees_with_fixture_context_rows() -> None:
    """層 = fixture の Context で probe の部屋の後ろの行が w か (独立の経路)."""
    for u in m.units(FEW):
        for arm in obat.FAMILIES[u.family]:
            ctx = ofx.context(arm, "asc", u)
            w, _ = obat.pointed(arm, u.room)
            want = m.BACK if so.later_probe_row(ctx) == w else m.FRONT
            assert m.stratum(u, arm) == want


def test_reversed_stratum_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    orig = m.stratum

    def flipped(unit: obat.Unit, arm: str) -> str:
        return m.FRONT if orig(unit, arm) == m.BACK else m.BACK

    monkeypatch.setattr(m, "stratum", flipped)
    assert m.check_strata(m.units(FEW))


def test_constant_stratum_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "stratum", lambda _unit, _arm: m.BACK)
    viol = m.check_strata(m.units(FEW))
    assert any("one back / one front" in v for v in viol)


def test_prompt_sha_mismatch_is_caught() -> None:
    prompts = _prompts(FEW)
    key = next(iter(prompts))
    prompts[key] = "0" * 64
    assert len(m.check_prompts(prompts, m.units(FEW))) == 1
    del prompts[key]
    assert len(m.check_prompts(prompts, m.units(FEW))) == 1


# ---------------------------------------------------------------- 量 (rules.md §4)


@pytest.mark.parametrize(
    ("policy", "p_rand", "c_back", "c_front"),
    [
        (so.later_probe_row, 1.0, 1.0, -1.0),
        (so.earlier_probe_row, -1.0, -1.0, 1.0),
        (ofx.follow_newer, 0.0, 1.0, 1.0),
        (ofx.follow_older, 0.0, -1.0, -1.0),
    ],
)
def test_positive_controls(
    policy: Callable[[ofx.Context], str | None],
    p_rand: float,
    c_back: float,
    c_front: float,
) -> None:
    s = m.stratify(_choices(policy, FEW), m.units(FEW))
    assert np.all(s.u_p == p_rand)
    assert np.all(s.c_back == c_back)
    assert np.all(s.c_front == c_front)


def test_bot_counts_as_zero_and_q_drops() -> None:
    s = m.stratify(_choices(lambda _ctx: None, FEW), m.units(FEW))
    assert np.all(s.u_p == 0.0)
    assert s.counts[m.BACK]["bot"] == len(FEW) * 12 * 2
    halves = m.st.half_labels(m.st.SPECS["O_time"], FEW)
    qr = m.model_summary(s, halves, 0.05)["q_r"][m.BACK]
    assert qr == {"q": 0.0, "r": None}


def test_identity_with_stage2_unit_values() -> None:
    ch = _choices(so.later_probe_row, FEW)
    s = m.stratify(ch, m.units(FEW))
    assert m.identity_violations(s, ch, FEW) == []
    broken = m.Stratified(s.cell.copy(), s.counts)
    broken.cell[0, 0, 0] = 0.0
    assert m.identity_violations(broken, ch, FEW)


# ---------------------------------------------------------------- 判定 (rules.md §5)


def test_decide_boundary_and_order() -> None:
    none: dict[str, list[str]] = {}
    assert m.decide(none, m.DELTA_P)["status"] == m.S_CLOSE
    assert m.decide(none, math.nextafter(m.DELTA_P, 1.0))["status"] == m.S_PROCEED
    assert m.decide(none, float("nan"))["status"] == m.S_STOP_NAN
    assert m.decide(none, None)["status"] == m.S_STOP_NAN
    both = {m.S_STOP_INPUT: ["x"], m.S_STOP_STRATUM: ["y"]}
    assert m.decide(both, 0.5)["status"] == m.S_STOP_INPUT
    assert m.decide({m.S_STOP_STRATUM: ["y"]}, 0.5)["status"] == m.S_STOP_STRATUM


def _analyse(
    policies: dict[str, Callable[[ofx.Context], str | None]],
) -> dict[str, Any]:
    prompts = _prompts(FEW)
    return m.analyse(
        {k: _choices(p, FEW) for k, p in policies.items()},
        dict.fromkeys(policies, prompts),
        FEW,
    )


def test_analyse_proceeds_when_one_model_differs() -> None:
    out = _analyse(
        {"a": so.later_probe_row, "b": ofx.follow_newer, "c": ofx.follow_older}
    )
    assert out["verdict"]["status"] == m.S_PROCEED
    assert out["W"] == 1.0
    assert "conclusion" not in out
    assert out["limits"] == list(m.LIMITS)
    assert out["all_pairs_within_delta_P"] is False
    lo, hi = out["models"]["a"]["P_rand_interval"]
    assert lo <= 1.0 <= hi


def test_analyse_closes_with_the_stop_sentence() -> None:
    out = _analyse(
        {"a": ofx.follow_newer, "b": ofx.follow_older, "c": ofx.follow_newer}
    )
    assert out["verdict"]["status"] == m.S_CLOSE
    assert out["W"] == 0.0
    assert out["conclusion"] == m.STOP_SENTENCE
    assert out["conclusion_notes"] == list(m.CLOSE_NOTES)


def test_stop_outputs_carry_no_values() -> None:
    prompts = _prompts(FEW)
    prompts[next(iter(prompts))] = "f" * 64
    out = m.analyse({"a": _choices(so.later_probe_row, FEW)}, {"a": prompts}, FEW)
    assert out["verdict"]["status"] == m.S_STOP_STRATUM
    assert set(out) == {"verdict"}
    out = m.analyse({}, {}, FEW, ["records sha differs"])
    assert out == {
        "verdict": {"status": m.S_STOP_INPUT, "reasons": ["records sha differs"]}
    }


def test_missing_cell_stops_input() -> None:
    ch = _choices(so.later_probe_row, FEW)
    del ch[next(iter(ch))]
    out = m.analyse({"a": ch}, {"a": _prompts(FEW)}, FEW)
    assert out["verdict"]["status"] == m.S_STOP_INPUT
    assert set(out) == {"verdict"}


def test_input_violations_on_a_wrong_dir(tmp_path: Any) -> None:
    viol = m.input_violations(tmp_path)
    assert len(viol) == len(m.INPUT_SHA256)
    assert all("unreadable" in v for v in viol)


# ------------------------------------- Codex r1 の反映 (HIGH-1・3、MEDIUM-1・4)


def _varying(rs: list[int]) -> dict[tuple[Any, ...], str | None]:
    """単位・arm・書き方で変わる手書きの choices (w / foil / 第三 / ⊥ を巡回)."""
    out: dict[tuple[Any, ...], str | None] = {}
    for n, u in enumerate(m.units(rs)):
        for j, (arm, enc) in enumerate(obat.unit_calls(u)):
            w, foil = obat.pointed(arm, u.room)
            third = obat.third_label(u.family, u.room)
            pick = (w, foil, third, None, w)[(n * 3 + j * 2 + (enc == "ago")) % 5]
            out[(arm, enc, u.replicate, osc.probe_id(u.room), 0)] = pick
    return out


def _hand_p_by_encoding(
    ch: dict[tuple[Any, ...], str | None], rs: list[int]
) -> dict[str, float]:
    """層を fixture の Context から読み、書き方ごとの P_rand を手で計算する."""
    tot = dict.fromkeys(obat.ENCODINGS, 0.0)
    us = m.units(rs)
    for u in us:
        for arm in obat.FAMILIES[u.family]:
            w, foil = obat.pointed(arm, u.room)
            back = so.later_probe_row(ofx.context(arm, "asc", u)) == w
            for enc in obat.ENCODINGS:
                c = ch[(arm, enc, u.replicate, osc.probe_id(u.room), 0)]
                v = 1.0 if c == w else -1.0 if c == foil else 0.0
                tot[enc] += (v if back else -v) / 2.0
    return {enc: tot[enc] / len(us) for enc in obat.ENCODINGS}


def test_varying_choices_match_a_hand_computation() -> None:
    ch = _varying(FEW)
    s = m.stratify(ch, m.units(FEW))
    halves = m.st.half_labels(m.st.SPECS["O_time"], FEW)
    got = m.model_summary(s, halves, 0.05)["P_rand_by_encoding"]
    want = _hand_p_by_encoding(ch, FEW)
    assert got == pytest.approx(want, abs=1e-12)
    assert len(set(np.round(s.u_p, 12))) > 2  # 単位ごとに変わる
    assert s.counts[m.BACK]["missing"] == 0


def test_pairs_keep_the_unit_correspondence() -> None:
    ch = _varying(FEW)
    u = m.stratify(ch, m.units(FEW)).u_p
    rows = m.pair_rows({"a": u, "b": u.copy()}, 0.05 / 30)
    zero = m.st.lower_bound(np.zeros_like(u), -2.0, 2.0, 0.05 / 30)
    assert rows[0]["estimate"] == 0.0
    assert rows[0]["lower_bound_a_minus_b"] == pytest.approx(zero, abs=1e-12)
    assert rows[0]["lower_bound_b_minus_a"] == pytest.approx(zero, abs=1e-12)
    shuffled = m.pair_rows({"a": u, "b": u[::-1].copy()}, 0.05 / 30)
    assert shuffled[0]["lower_bound_a_minus_b"] < zero  # 対応を崩すと区間が広がる


def test_within_delta_p_uses_the_unrounded_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """d = −0.09: 同時下限は −0.10 を少し下回る (丸めると通ってしまう境目)."""
    d = np.full(1656, -0.09)
    row = m.pair_rows({"a": d, "b": np.zeros_like(d)}, 0.05 / 30)[0]
    assert row["within_delta_P"] is False
    monkeypatch.setattr(m, "ROUND", 1)
    row = m.pair_rows({"a": d, "b": np.zeros_like(d)}, 0.05 / 30)[0]
    assert row["lower_bound_a_minus_b"] == -0.1  # 丸めた値は境界ちょうどに見える
    assert row["within_delta_P"] is False


@pytest.mark.parametrize(
    "est", [[0.1, math.nan, 0.3], [math.nan, 0.1], [0.1, math.inf], []]
)
def test_width_of_rejects_any_non_finite_estimate(est: list[float]) -> None:
    assert m.width_of(est) is None


def test_non_finite_width_outputs_no_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "width_of", lambda _est: None)
    out = _analyse({"a": ofx.follow_newer, "b": ofx.follow_older})
    assert out == {
        "verdict": {
            "status": m.S_STOP_NAN,
            "reasons": ["W or an estimate is not finite"],
        }
    }


def test_reader_opens_only_o_time_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_read_completed`` は O_time の 6 segment だけに呼ばれる (中身は読まない)."""
    called: list[str] = []

    def fake(_root: Any, sr: Any, *_args: Any) -> list[str]:
        called.append(sr.battery)
        sr.records_sha256 = m.INPUT_SHA256[m.records_rel(sr.model)]
        sr.adopted_attempt = 1
        return []

    monkeypatch.setattr(m.rd, "_read_completed", fake)
    stage2 = m.STAGE2_RESULTS
    reference, ref_sha = m.rd.load_reference(stage2 / "models.json")
    gate = m.sc.read_gate(
        json.loads((stage2 / "pilot" / "gate.json").read_text("utf-8")),
        ref_sha,
    )
    segs, viol, _ = m.read_o_time(stage2, reference, gate)
    assert viol == []
    assert called == [m.BATTERY] * len(m.MODELS)
    assert set(segs) == set(m.MODELS)


def test_git_state_flags_changes(tmp_path: Any) -> None:
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "t")
    (tmp_path / "a.txt").write_text("x\n", encoding="utf-8")
    git("add", "a.txt")
    git("commit", "-qm", "init")
    ids, dirty = m.git_state(tmp_path, ("a.txt",))
    assert set(ids) == {"a.txt"}
    assert dirty == []
    (tmp_path / "a.txt").write_text("y\n", encoding="utf-8")
    assert m.git_state(tmp_path, ("a.txt",))[1]
    assert m.git_state(tmp_path, ("missing.txt",))[0] == {}


# ------------------------------------- code-reviewer の反映 (MEDIUM-3・LOW-6)


def _reader_inputs() -> tuple[Any, Any]:
    stage2 = m.STAGE2_RESULTS
    reference, ref_sha = m.rd.load_reference(stage2 / "models.json")
    gate = m.sc.read_gate(
        json.loads((stage2 / "pilot" / "gate.json").read_text("utf-8")), ref_sha
    )
    return reference, gate


def _fake_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(_root: Any, sr: Any, *_args: Any) -> list[str]:
        sr.records_sha256 = m.INPUT_SHA256[m.records_rel(sr.model)]
        sr.adopted_attempt = 1
        return []

    monkeypatch.setattr(m.rd, "_read_completed", fake)


def _break(table: dict[str, Any], how: str) -> None:
    names = table["order"]
    other = next(n for n in names if "/O_time/" not in n)
    if how == "status":
        table["segments"][other]["status"] = "not_started"
    elif how == "digest":
        table["segments"][other]["segment_digest"] = "0" * 64
    elif how == "n_calls":
        table["segments"][other]["n_calls"] += 1
    elif how == "plan":
        table["plan_digest"] = "0" * 64
    elif how == "order":
        table["order"] = list(reversed(names))
    elif how == "stage":
        table["run_stage"] = "pilot"


@pytest.mark.parametrize(
    "how", ["status", "digest", "n_calls", "plan", "order", "stage"]
)
def test_reader_stops_on_broken_metadata(
    how: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_read(monkeypatch)
    reference, gate = _reader_inputs()
    src = m.STAGE2_RESULTS / "main" / "segments.json"
    table = json.loads(src.read_text("utf-8"))
    (tmp_path / "main").mkdir()
    dst = tmp_path / "main" / "segments.json"
    dst.write_text(json.dumps(table), encoding="utf-8")
    assert m.read_o_time(tmp_path, reference, gate)[1] == []  # 壊す前の写しは通る
    _break(table, how)
    dst.write_text(json.dumps(table), encoding="utf-8")
    assert m.read_o_time(tmp_path, reference, gate)[1]


def test_verdict_fields_and_a_broken_copy(tmp_path: Any) -> None:
    assert m.verdict_violations(m.STAGE2_RESULTS) == []
    obj = json.loads((m.STAGE2_RESULTS / "main" / "verdict.json").read_text("utf-8"))
    obj["batteries"]["O_time"]["r_list"] = [324, 461]
    (tmp_path / "main").mkdir()
    (tmp_path / "main" / "verdict.json").write_text(json.dumps(obj), "utf-8")
    assert m.verdict_violations(tmp_path) == [
        "verdict.json r_list differs from rules.md §2"
    ]


def test_gate_matches_rules() -> None:
    _, gate = _reader_inputs()
    assert gate.r_go["O_time"] == m.R_COUNT
    assert tuple(gate.entrants["O_time"]) == m.MODELS


def test_git_state_untracked_and_staged(tmp_path: Any) -> None:
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "t")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "a.txt").write_text("x\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "init")
    assert m.git_state(tmp_path, ("d",))[1] == []
    (tmp_path / "d" / "new.txt").write_text("n\n", encoding="utf-8")
    assert m.git_state(tmp_path, ("d",))[1]  # 未追跡
    (tmp_path / "d" / "new.txt").unlink()
    (tmp_path / "d" / "a.txt").write_text("y\n", encoding="utf-8")
    git("add", ".")
    assert m.git_state(tmp_path, ("d",))[1]  # stage しただけ


def test_compute_checks_git_before_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "git_state", lambda _repo: ({}, ["dirty"]))

    def boom(_stage2: Any) -> Any:
        raise AssertionError("load must not run")

    monkeypatch.setattr(m, "load", boom)
    with pytest.raises(RuntimeError, match="frozen paths differ"):
        m.compute()
    monkeypatch.setattr(m, "git_state", lambda _repo: ({"x": "y"}, []))
    monkeypatch.setattr(m, "module_violations", lambda _repo: ({}, ["m.py: differs"]))
    with pytest.raises(RuntimeError, match="imported modules differ"):
        m.compute()
