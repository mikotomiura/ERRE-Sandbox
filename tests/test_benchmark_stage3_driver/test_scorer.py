"""段 3-2 の scorer の test (§F の順・envelope・BL-A・fixture・封印・2 回の byte 一致、

Codex r1 HIGH-4・5・LOW-11).
"""

from __future__ import annotations

import copy
import hashlib
import json
from fractions import Fraction
from typing import TYPE_CHECKING, Any

import pytest
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_pilot_gate as pg
from scripts import benchmark_stage3_records as rc
from scripts import benchmark_stage3_scorer as sc
from scripts import benchmark_stage3_stats as stats
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_scorer as osc

from tests.test_benchmark_stage3_driver import fakes

if TYPE_CHECKING:
    import pathlib

ENT3 = ("qwen3:1.7b", "qwen3:8b", "gemma2:9b")
ENT4 = ("qwen3:1.7b", "qwen3:8b", "llama3.1:8b", "gemma2:9b")


def _split(_m: str, spec: pl.CallSpec) -> str:
    """単位ごとに w か foil (両並びで同じ) → 全モデルで P_u = 0、C は 0 の周り."""
    w, foil = fakes.w_and_foil(spec)
    h = hashlib.sha256(
        f"{spec.replicate}/{spec.probe_id}/{spec.arm[0]}".encode()
    ).digest()
    return w if h[0] % 2 else foil


def _bots(k: int) -> fakes.Answer:
    """揃えの AB・asc の r 474 の最初の k 部屋だけ ⊥ (群 (aligned, AB) の ⊥ が k)."""

    def answer(m: str, spec: pl.CallSpec) -> str:
        if (
            spec.purpose == "aligned"
            and spec.arm == "AB"
            and spec.encoding == "asc"
            and spec.replicate == 474
            and osc.room_index(spec.probe_id) < k
        ):
            return "わからない"
        return _split(m, spec)

    return answer


def _gate_info(r: int, entrants: tuple[str, ...], **env: Fraction) -> sc.GateInfo:
    envelopes = {
        m: env.get(m.replace(":", "_").replace(".", "_"), Fraction(1, 20))
        for m in entrants
    }
    return sc.GateInfo(r, entrants, stats.n_tests(len(entrants)), envelopes, 0.9)


def _main(
    tmp: pathlib.Path,
    answer: fakes.Answer,
    r: int,
    entrants: tuple[str, ...],
    **kw: Any,
) -> rc.RunRead:
    fakes.main_run(tmp / "run", answer, r, entrants, **kw)
    return rc.read_run(
        tmp / "run", "main", fakes.reference(), r_main=r, entrants=entrants
    )


@pytest.fixture(scope="module")
def fx6() -> dict[str, Any]:
    return sc.fixture_diffs_main(6)


def _verdict(
    run: rc.RunRead, gate: sc.GateInfo, fx: dict[str, Any], pre: list[str] | None = None
) -> dict[str, Any]:
    return sc.compute_verdict(
        run, gate, pre_problems=pre or [], fixtures=fx, inputs={"x": 1}
    )


# ------------------------------------------------------------ fixture と BL-A (§J)


def test_fixture_diffs_main_matches_the_registered_table_at_r24() -> None:
    """r の数が段 3-0 の表と同じ 24 では、

    prereg §I.3 の 237 / 300 対と一致し、BL-A の違反は無い.
    """
    fx = sc.fixture_diffs_main(24)
    assert len(fx["pairs_over_delta_min"]) == 237
    assert len(fx["pairs_over_delta_min_with_position"]) == 300
    assert fx["bl_a_violations"] == []
    assert fx["excluded_positive_controls"] == [
        "follow_newer",
        "follow_older",
        "newer_in_asc_only",
    ]
    assert len(fx["policy_P"]) == 29
    # 符号の向き (prereg §I.3 の表: match_first = −1、match_last = +1)
    assert fx["policy_P"]["match_first"] == -1.0
    assert fx["policy_P"]["match_last"] == 1.0
    n2 = 2 * fx["n_cells_per_order"]
    for p in fx["pairs_over_delta_min"]:
        assert p["diff_sum"] * 10 > n2  # 整数の比較 (丸めない)
        assert p["diff"] == p["diff_sum"] / n2
    names = sorted(fx["policy_P_sum"])
    want = {
        (a, b)
        for a in names
        for b in names
        if Fraction(fx["policy_P_sum"][a] - fx["policy_P_sum"][b], n2) > Fraction(1, 10)
    }
    assert {(p["high"], p["low"]) for p in fx["pairs_over_delta_min"]} == want


def _zero_cells(u: obat.Unit) -> dict[s3o.Cell, int]:
    return dict.fromkeys(s3o.unit_cells(u), 0)


def test_bl_a_checks_each_pair_not_the_unit_sum() -> None:
    u = obat.Unit(0, 0, 474)
    ok = _zero_cells(u)
    t1_only = _zero_cells(u)
    t1_only[s3o.Cell("aligned", "AB", "asc")] = 1
    t1_only[s3o.Cell("anti", "BA", "asc")] = -1
    t2_only = _zero_cells(u)
    t2_only[s3o.Cell("aligned", "AB", "asc")] = 1
    t2_only[s3o.Cell("anti", "BA", "ago")] = -1
    # 逆向きの 2 組の違反: 単位の和は 0 のまま
    cancel = _zero_cells(u)
    cancel[s3o.Cell("aligned", "AB", "asc")] = 1
    cancel[s3o.Cell("aligned", "BA", "asc")] = -1
    assert sum(cancel.values()) == 0
    theorem, violations = sc.bl_a(
        {"ok": [ok], "t1": [t1_only], "t2": [t2_only], "cancel": [cancel]}, [u]
    )
    assert theorem == {"ok": "both", "t1": "1", "t2": "2", "cancel": "none"}
    assert violations == ["BL-A: cancel: neither theorem's pairs sum to 0 per pair"]


def test_fixture_bl_a_violation_makes_invalid(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    run = _main(tmp_path, _split, 6, ENT3)
    fx = dict(fx6, bl_a_violations=["BL-A: x: broken"])
    v = _verdict(run, _gate_info(6, ENT3), fx)
    assert v["verdict"] == stats.VERDICT_INVALID
    assert v["reasons"] == ["BL-A: x: broken"]


# ------------------------------------------------------------ 判定の枝


def test_established_names_pairs_with_fixtures(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    answer = fakes.per_model(
        {"qwen3:1.7b": fakes.positional("w", "foil")}, default=_split
    )
    run = _main(tmp_path, answer, 6, ENT3)
    v = _verdict(run, _gate_info(6, ENT3), fx6)
    assert v["verdict"] == stats.VERDICT_ESTABLISHED
    assert v["established"] == [["qwen3:1.7b", "qwen3:8b"], ["qwen3:1.7b", "gemma2:9b"]]
    assert v["sensitivity_ok"] == v["established"]
    assert v["K"] == 6
    assert v["reporting"] == list(ENT3)
    assert v["required_text"] == list(sc.REQUIRED_TEXT)
    assert v["text"] == sc.TEXT_BY_VERDICT[stats.VERDICT_ESTABLISHED]
    d = v["describe"]
    assert d["models"]["qwen3:1.7b"]["P"] == 1.0
    assert d["models"]["qwen3:8b"]["P"] == 0.0
    assert len(d["pairs"]) == 6
    assert d["pairs"]["qwen3:1.7b|qwen3:8b"]["estimate"] == 1.0
    assert d["pairs"]["qwen3:1.7b|qwen3:8b"]["n_units"] == 72
    assert d["named"][0]["fixture_pairs"] == fx6["pairs_over_delta_min"]
    assert d["named"][0]["q_r_by_order"]["aligned"]["q_diff"] == 0.0
    assert d["ranks"]["C_al"][0] == "qwen3:1.7b"
    assert v["fixture_pairs_over_delta_min"] == fx6["pairs_over_delta_min"]
    assert v["concentration"] is None
    assert json.loads(sc.json_text(v)) == v  # 非有限の float が残らない


def test_calibrated_negative_and_subset(tmp_path: pathlib.Path) -> None:
    fx = sc.fixture_diffs_main(24)
    run = _main(tmp_path / "a", _split, 24, ENT3)
    v = _verdict(run, _gate_info(24, ENT3), fx)
    assert v["verdict"] == stats.VERDICT_NEGATIVE
    assert v["describe"]["models"]["qwen3:8b"]["P"] == 0.0
    # 4 本の入場のうち 1 本を envelope で外す → 報告集合 3 で ON_SUBSET (K は 12 のまま)
    answer = fakes.per_model({"llama3.1:8b": _bots(6)}, default=_split)
    run4 = _main(tmp_path / "b", answer, 24, ENT4)
    gate = _gate_info(24, ENT4, llama3_1_8b=Fraction(1, 288))
    v4 = _verdict(run4, gate, fx)
    assert v4["verdict"] == stats.VERDICT_NEGATIVE_SUBSET
    assert v4["K"] == 12
    assert v4["n_entered"] == 4
    assert v4["excluded"]["llama3.1:8b"]["reason"] == sc.EXCL_ENVELOPE
    assert v4["excluded"]["llama3.1:8b"]["bot_n"] == 288  # 12R (Codex r1 HIGH-4)


def test_envelope_boundary_is_strict(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    """群の分母は 12R = 72。⊥ が envelope ちょうど (1/72) は残り、2/72 は外れる."""
    gate = _gate_info(6, ENT4, qwen3_8b=Fraction(1, 72))
    keep = _main(
        tmp_path / "a", fakes.per_model({"qwen3:8b": _bots(1)}, default=_split), 6, ENT4
    )
    v = _verdict(keep, gate, fx6)
    assert "qwen3:8b" in v["reporting"]
    drop = _main(
        tmp_path / "b", fakes.per_model({"qwen3:8b": _bots(2)}, default=_split), 6, ENT4
    )
    v2 = _verdict(drop, gate, fx6)
    assert v2["excluded"]["qwen3:8b"]["reason"] == sc.EXCL_ENVELOPE
    assert v2["reporting"] == ["qwen3:1.7b", "llama3.1:8b", "gemma2:9b"]
    assert v2["K"] == 12


def test_model_exclusions_keep_k_and_not_qualified(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    target = p3_first_call(6)

    def fail(model: str, spec: pl.CallSpec | None, _n: int) -> bool:
        return model == "qwen3:8b" and spec == target

    run = _main(tmp_path, _split, 6, ENT3, fail=fail)
    run = _with_status(run, {"gemma2:9b": rc.R_INVALID_META})
    v = _verdict(run, _gate_info(6, ENT3), fx6)
    assert v["verdict"] == stats.VERDICT_NOT_QUALIFIED
    assert v["excluded"]["qwen3:8b"]["reason"] == sc.EXCL_NOT_COMPUTED
    assert v["excluded"]["gemma2:9b"]["reason"] == sc.EXCL_INVALID
    assert v["K"] == 6
    assert v["reporting"] == ["qwen3:1.7b"]


def p3_first_call(r: int) -> pl.CallSpec:
    from scripts import benchmark_stage3_plan as p3

    return p3.main_plan(r, ENT3)[0].calls[0]


def _with_status(run: rc.RunRead, changes: dict[str, str]) -> rc.RunRead:
    new = copy.copy(run)
    new.segments = {}
    for name, sr in run.segments.items():
        sr2 = copy.copy(sr)
        if sr.model in changes:
            sr2.status = changes[sr.model]
            sr2.rows = []
        new.segments[name] = sr2
    return new


def test_no_records_is_not_computed(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    run = _main(tmp_path, _split, 6, ENT3)
    run = _with_status(run, dict.fromkeys(ENT3, rc.R_NOT_COMPUTED))
    v = _verdict(run, _gate_info(6, ENT3), fx6)
    assert v["verdict"] == stats.VERDICT_NOT_COMPUTED
    assert set(v["excluded"]) == set(ENT3)


def test_invalid_reasons_come_first(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    run = _main(tmp_path, _split, 6, ENT3)
    v = _verdict(
        run,
        _gate_info(6, ENT3),
        fx6,
        pre=["manifest_main: gate_sha256 differs from the file in use"],
    )
    assert v["verdict"] == stats.VERDICT_INVALID
    assert v["reasons"] == ["manifest_main: gate_sha256 differs from the file in use"]
    bad = copy.copy(run)
    bad.violations = ["x: duplicate key"]
    assert _verdict(bad, _gate_info(6, ENT3), fx6)["reasons"] == ["x: duplicate key"]
    v_ent = _verdict(run, _gate_info(6, ENT4), fx6)
    assert v_ent["reasons"] == ["the main run's models differ from the pilot entrants"]
    whole = _with_status(run, dict.fromkeys(ENT3, rc.R_INVALID_VERSION))
    assert _verdict(whole, _gate_info(6, ENT3), fx6)["reasons"] == [
        "Ollama version differs on the whole run (§A.1)"
    ]


def test_renderer_checks_on_the_main_units(
    tmp_path: pathlib.Path, fx6: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _main(tmp_path, _split, 6, ENT3)
    seen: list[int] = []

    def fake(units: Any) -> dict[str, list[str]]:
        seen.append(len(units))
        return {"cells": ["broken"]}

    monkeypatch.setattr(s3o, "all_violations", fake)
    v = _verdict(run, _gate_info(6, ENT3), fx6)
    assert v["reasons"] == ["renderer cells: broken"]
    assert seen == [72]


# ------------------------------------------------------------ gate と封印


def _gate_json(r: int = 6, **over: Any) -> dict[str, Any]:
    models = {
        m: (
            {
                "status": stats.ENTERED,
                "bot_counts": [0] * 8,
                "bot_n": 144,
                "envelope": {"numerator": 1, "denominator": 20},
            }
            if m in ENT3
            else {"status": stats.REASON_LOOKUP}
        )
        for m in pl.MODELS
    }
    gate: dict[str, Any] = {
        "schema": pg.SCHEMA,
        "status": pg.STATUS_OK,
        "inputs": {"models_json_sha256": "sha"},
        "gate": stats.GATE_GO,
        "entrants": list(ENT3),
        "models": models,
        "R": r,
        "K": 6,
        "r_rows": [{"r": r, "p_negative": 0.91}],
    }
    gate.update(over)
    return gate


def test_scorer_read_gate_contract() -> None:
    info = sc.read_gate(_gate_json(), "sha")
    assert info == sc.GateInfo(6, ENT3, 6, dict.fromkeys(ENT3, Fraction(1, 20)), 0.91)
    bad_env = _gate_json()
    bad_env["models"]["qwen3:8b"]["envelope"] = {"numerator": 1, "denominator": 10}
    for gate, msg in (
        (bad_env, "envelope differs"),
        (_gate_json(K=30), "K differs"),
        (_gate_json(R=7), "not a registered candidate"),
        (_gate_json(gate=stats.GATE_STOP_POWER), "not GO"),
        (_gate_json(entrants=list(reversed(ENT3))), "entrants differ"),
        (_gate_json(status="STOP_RECORDS"), "not an OK pilot gate"),
    ):
        with pytest.raises(sc.ScorerInputError, match=msg):
            sc.read_gate(gate, "sha")
    with pytest.raises(sc.ScorerInputError, match="models_json_sha256"):
        sc.read_gate(_gate_json(), "other")


def test_seal_problems() -> None:
    shas = dict.fromkeys(sc.SEAL_KEYS, "a")
    assert sc.seal_problems(None, shas) == [
        "manifest_main.json (stage-2 seal) is missing"
    ]
    assert sc.seal_problems(json.dumps(shas).encode(), shas) == []
    bad = dict(shas, gate_sha256="b")
    assert sc.seal_problems(json.dumps(bad).encode(), shas) == [
        "manifest_main: gate_sha256 differs from the file in use"
    ]


def _files(tmp: pathlib.Path, fx: dict[str, Any]) -> dict[str, Any]:
    models = tmp / "models.json"
    models.write_text(json.dumps(fakes.reference()), encoding="utf-8")
    msha = hashlib.sha256(models.read_bytes()).hexdigest()
    gate = tmp / "gate.json"
    gate.write_text(
        json.dumps(_gate_json(inputs={"models_json_sha256": msha})), encoding="utf-8"
    )
    fixture = tmp / "fx.json"
    fixture.write_bytes(sc.json_text(sc._jsonable(fx)).encode("utf-8"))
    cert = fakes.write_cert(tmp)
    seal = tmp / "manifest_main.json"
    seal.write_text(
        json.dumps(
            {
                "gate_sha256": hashlib.sha256(gate.read_bytes()).hexdigest(),
                "fixture_diffs_main_sha256": hashlib.sha256(
                    fixture.read_bytes()
                ).hexdigest(),
                "certificate_sha256": hashlib.sha256(cert.read_bytes()).hexdigest(),
                "models_json_sha256": msha,
            }
        ),
        encoding="utf-8",
    )
    return {
        "gate_path": gate,
        "models_json": models,
        "fixture_path": fixture,
        "seal_path": seal,
        "certificate": cert,
        "root": tmp,
    }


def test_score_end_to_end_byte_identical(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    answer = fakes.per_model(
        {"qwen3:1.7b": fakes.positional("w", "foil")}, default=_split
    )
    fakes.main_run(tmp_path / "run", answer, 6, ENT3)
    files = _files(tmp_path, fx6)
    out = tmp_path / "verdict.json"
    v = sc.run_scorer(tmp_path / "run", out, **files)
    assert v["verdict"] == stats.VERDICT_ESTABLISHED
    assert out.read_text(encoding="utf-8") == sc.json_text(v)
    assert (
        v["inputs"]["gate_sha256"]
        == hashlib.sha256(files["gate_path"].read_bytes()).hexdigest()
    )
    with pytest.raises(FileExistsError):
        sc.run_scorer(tmp_path / "run", out, **files)


def test_score_invalid_on_seal_fixture_and_certificate(
    tmp_path: pathlib.Path, fx6: dict[str, Any]
) -> None:
    fakes.main_run(tmp_path / "run", _split, 6, ENT3)
    files = _files(tmp_path, fx6)
    files["seal_path"].unlink()
    v = sc.score(tmp_path / "run", **files)
    assert v["verdict"] == stats.VERDICT_INVALID
    assert v["reasons"] == ["manifest_main.json (stage-2 seal) is missing"]
    files = _files(tmp_path, dict(fx6, n_units=0))  # 封印は合うが再計算と違う fixture
    v = sc.score(tmp_path / "run", **files)
    assert v["reasons"] == ["fixture_diffs_main.json differs from the recomputation"]
    files = _files(tmp_path, fx6)
    (tmp_path / "scripts" / "benchmark_stage3_scorer.py").write_bytes(b"changed")
    v = sc.score(tmp_path / "run", **files)
    assert v["reasons"] == [
        "certificate: benchmark_stage3_scorer.py differs from the certified bytes"
    ]


def test_write_fixtures_once(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "fx.json"
    fx = sc.write_fixtures(6, out)
    assert out.read_bytes() == sc.json_text(
        sc._jsonable(sc.fixture_diffs_main(6))
    ).encode("utf-8")
    assert fx["R"] == 6
    with pytest.raises(FileExistsError):
        sc.write_fixtures(6, out)
