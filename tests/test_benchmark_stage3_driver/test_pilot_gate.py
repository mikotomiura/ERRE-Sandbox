"""段 3-2 の pilot gate の test

(§G.2 の順・各枝・2 回の byte 一致、Codex r1 HIGH-5・MEDIUM-6).
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from typing import TYPE_CHECKING, Any

import numpy as np
import pytest
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_pilot_gate as pg
from scripts import benchmark_stage3_records as rc
from scripts import benchmark_stage3_stats as stats

from tests.test_benchmark_stage3_driver import fakes

if TYPE_CHECKING:
    import pathlib

N_SIMS = 100
CANDS = (24, 48)


def _foil_m0(_m: str, spec: pl.CallSpec) -> str:
    w, foil = fakes.w_and_foil(spec)
    return foil if spec.purpose == "m0" else w


def _bot_one_arm(_m: str, spec: pl.CallSpec) -> str:
    """揃えの AB だけ ⊥ (群の ⊥ 率 1 > 1/5)."""
    w, _ = fakes.w_and_foil(spec)
    if spec.purpose == "aligned" and spec.arm == "AB":
        return "わからない"
    return w


@pytest.fixture(scope="module")
def go_run(tmp_path_factory: pytest.TempPathFactory) -> rc.RunRead:
    d = tmp_path_factory.mktemp("g") / "run"
    fakes.pilot_run(d, fakes.always_w)
    return rc.read_run(d, "pilot", fakes.reference())


@pytest.fixture(scope="module")
def mixed_run(tmp_path_factory: pytest.TempPathFactory) -> rc.RunRead:
    d = tmp_path_factory.mktemp("m") / "run"
    answer = fakes.per_model(
        {
            "qwen3:1.7b": _foil_m0,
            "qwen3:4b-q4_K_M": _foil_m0,
            "qwen3:8b": _bot_one_arm,
            "qwen3:14b": _foil_m0,
        }
    )
    fakes.pilot_run(d, answer)
    return rc.read_run(d, "pilot", fakes.reference())


def _gate(run: rc.RunRead, **kw: Any) -> dict[str, Any]:
    return pg.compute_gate(
        run,
        models_json_sha256="sha",
        cert_problems=kw.pop("cert_problems", []),
        n_sims=N_SIMS,
        candidates=CANDS,
        **kw,
    )


# ------------------------------------------------------------ GO


def test_go_gate_contents_and_byte_identical(go_run: rc.RunRead) -> None:
    g1 = _gate(go_run)
    g2 = _gate(go_run)
    assert pg.gate_text(g1) == pg.gate_text(g2)
    assert g1["status"] == pg.STATUS_OK
    assert g1["gate"] == stats.GATE_GO
    assert g1["R"] == 24
    assert g1["rule"] == stats.R_RULE_BOTH
    assert g1["entrants"] == list(pl.MODELS)
    assert g1["K"] == 30
    assert g1["budget_ok"] is True
    assert g1["n_sims"] == N_SIMS
    m = g1["models"]["qwen3:8b"]
    assert m["status"] == stats.ENTERED
    assert m["bot_counts"] == [0] * 8
    assert m["bot_n"] == 144
    assert m["envelope"] == {"numerator": 1, "denominator": 20}
    assert m["lookup"]["passed"] is True
    row = g1["r_rows"][0]
    assert row["r"] == 24
    assert len(row["realized_pair_means"]) == 30
    assert len(g1["pair_order"]) == 30
    assert len(g1["worst_pair"]) == 2
    assert g1["resends"]["qwen3:8b"]["n_resent_cells"] == 0
    assert g1["observed"]["qwen3:8b"]["model_digest"] == "digest-qwen3:8b"
    # driver の gate の読み手が受け入れる (本走の R と入場集合)
    from scripts import benchmark_stage3_driver as dr

    assert dr.read_gate(g1, "sha") == (24, tuple(pl.MODELS))


def test_select_r_receives_the_entrants_p_units(
    go_run: rc.RunRead, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    real = stats.select_r

    def spy(pilot_p: Any, k: int, **kw: Any) -> stats.RSelection:
        seen["shape"] = pilot_p.shape
        seen["k"] = k
        return real(pilot_p, k, **kw)

    monkeypatch.setattr(stats, "select_r", spy)
    _gate(go_run)
    assert seen == {"shape": (6, 144), "k": 30}


def test_realized_means_must_match_the_row(
    go_run: rc.RunRead, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = stats.spike_negative_equal
    calls = {"n": 0}

    def drift(*a: Any, **kw: Any) -> stats.NegativeOC:
        calls["n"] += 1
        neg = real(*a, **kw)
        if calls["n"] > 1:  # 再評価だけ違う値
            return stats.NegativeOC(neg.p / 2, *list(vars(neg).values())[1:])
        return neg

    monkeypatch.setattr(stats, "spike_negative_equal", drift)
    with pytest.raises(ValueError, match="re-evaluated negative OC differs"):
        _gate(go_run)


# ------------------------------------------------------------ STOP (records)


def test_certificate_problems_stop_first(go_run: rc.RunRead) -> None:
    g = _gate(go_run, cert_problems=["certificate: not all mutants KILLED"])
    assert g["status"] == pg.STATUS_STOP_RECORDS
    assert g["violations"] == ["certificate: not all mutants KILLED"]
    assert "models" not in g


def test_reader_violations_stop(go_run: rc.RunRead) -> None:
    run = copy.copy(go_run)
    run.violations = ["x: records sha differs from segments.json"]
    g = _gate(run)
    assert g["status"] == pg.STATUS_STOP_RECORDS
    assert g["violations"] == ["x: records sha differs from segments.json"]


def test_renderer_violations_stop(
    go_run: rc.RunRead, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []

    def fake(units: Any) -> dict[str, list[str]]:
        seen.append(len(units))
        return {"stable": ["broken"]}

    monkeypatch.setattr(s3o, "all_violations", fake)
    g = _gate(go_run)
    assert g["status"] == pg.STATUS_STOP_RECORDS
    assert g["violations"] == ["renderer stable: broken"]
    assert seen == [144]


# ------------------------------------------------------------ 入場


def test_lookup_and_parse_failures_and_not_qualified(mixed_run: rc.RunRead) -> None:
    g = _gate(mixed_run)
    st = {m: e["status"] for m, e in g["models"].items()}
    assert st == {
        "qwen3:1.7b": stats.REASON_LOOKUP,
        "qwen3:4b-q4_K_M": stats.REASON_LOOKUP,
        "qwen3:8b": stats.REASON_PARSE,
        "qwen3:14b": stats.REASON_LOOKUP,
        "llama3.1:8b": stats.ENTERED,
        "gemma2:9b": stats.ENTERED,
    }
    assert g["models"]["qwen3:8b"]["bot_counts"] == [144, 0, 0, 0, 0, 0, 0, 0]
    assert "envelope" not in g["models"]["qwen3:8b"]
    assert g["gate"] == pg.G_NOT_QUALIFIED
    assert g["K"] == 0
    assert g["R"] is None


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


def test_invalid_not_computed_and_lookup_not_computed(go_run: rc.RunRead) -> None:
    run = _with_status(
        go_run,
        {"qwen3:1.7b": rc.R_INVALID_META, "qwen3:4b-q4_K_M": rc.R_NOT_COMPUTED},
    )
    sr = next(s for s in run.segments.values() if s.model == "qwen3:8b")
    sr.rows = [r for r in sr.rows if r.call_index != 1439]  # M0 の 1 行欠け
    g = _gate(run)
    st = {m: e["status"] for m, e in g["models"].items()}
    assert st["qwen3:1.7b"] == pg.M_INVALID
    assert st["qwen3:4b-q4_K_M"] == pg.M_NOT_COMPUTED
    assert st["qwen3:8b"] == pg.M_LOOKUP_NOT_COMPUTED
    assert g["entrants"] == ["qwen3:14b", "llama3.1:8b", "gemma2:9b"]
    assert g["K"] == 6
    assert g["gate"] == stats.GATE_GO


def test_all_models_without_records_is_not_computed(go_run: rc.RunRead) -> None:
    run = _with_status(go_run, dict.fromkeys(pl.MODELS, rc.R_NOT_COMPUTED))
    g = _gate(run)
    assert g["gate"] == pg.G_NOT_COMPUTED
    assert g["entrants"] == []


# ------------------------------------------------------------ 証明書の照合


def _cert(tmp: pathlib.Path, **over: Any) -> pathlib.Path:
    return fakes.write_cert(tmp, **over)


def test_certificate_problems(tmp_path: pathlib.Path) -> None:
    assert pg.certificate_problems(_cert(tmp_path), tmp_path) == []
    assert pg.certificate_problems(_cert(tmp_path, all_killed=False), tmp_path) == [
        "certificate: not all mutants KILLED"
    ]
    assert pg.certificate_problems(
        _cert(tmp_path, meta_test=[{"status": "PASSED"}]), tmp_path
    ) == ["certificate: meta-test did not hold"]
    assert pg.certificate_problems(_cert(tmp_path, version="pre_main"), tmp_path) == [
        "certificate: version is not pre_pilot"
    ]
    path = _cert(tmp_path)
    dep = "deps/scripts/benchmark_stage2_driver.py"
    (tmp_path / dep.removeprefix("deps/")).write_bytes(b"changed")
    assert pg.certificate_problems(path, tmp_path) == [
        f"certificate: {dep} differs from the certified bytes"
    ]
    (tmp_path / pg.CERT_TESTS_DIR / "test_x.py").unlink()
    assert "certificate: tests/test_x.py is missing" in pg.certificate_problems(
        path, tmp_path
    )
    assert pg.certificate_problems(tmp_path / "none.json", tmp_path) == [
        "certificate unreadable (FileNotFoundError)"
    ]


def test_certificate_must_hold_every_key(tmp_path: pathlib.Path) -> None:
    """key が 1 つの証明書・test dir の .py を欠く証明書は通らない (CR-3)."""
    path = _cert(tmp_path)
    cert = json.loads(path.read_text(encoding="utf-8"))
    cert["target_sha256"] = {
        k: v
        for k, v in cert["target_sha256"].items()
        if k == "benchmark_stage3_driver.py"
    }
    path.write_text(json.dumps(cert), encoding="utf-8")
    problems = pg.certificate_problems(path, tmp_path)
    assert any(p.startswith("certificate: keys differ (missing [") for p in problems)
    path = _cert(tmp_path)
    (tmp_path / pg.CERT_TESTS_DIR / "test_new.py").write_bytes(b"x")
    assert pg.certificate_problems(path, tmp_path) == [
        "certificate: keys differ (missing ['tests/test_new.py'], extra [])"
    ]


def test_run_gate_writes_once(tmp_path: pathlib.Path) -> None:
    d = tmp_path / "run"
    fakes.pilot_run(d, fakes.always_w)
    models = tmp_path / "models.json"
    models.write_text(json.dumps(fakes.reference()), encoding="utf-8")
    out = tmp_path / "gate.json"
    g = pg.run_gate(
        d,
        out,
        models,
        certificate=_cert(tmp_path),
        root=tmp_path,
        n_sims=N_SIMS,
        candidates=CANDS,
    )
    assert out.read_text(encoding="utf-8") == pg.gate_text(g)
    acc = json.loads((d / "pilot" / "accounting.json").read_text(encoding="utf-8"))
    assert g["accounting"] == acc
    assert (
        g["inputs"]["models_json_sha256"]
        == hashlib.sha256(models.read_bytes()).hexdigest()
    )
    assert "certificate_sha256" in g["inputs"]
    with pytest.raises(FileExistsError):
        pg.run_gate(d, out, models, certificate=_cert(tmp_path), root=tmp_path)


# ------------------------------------------------------------ 縮退しない GO (CR-2)

VARIED = {
    "qwen3:1.7b": 0.1,
    "qwen3:4b-q4_K_M": 0.2,
    "qwen3:8b": 0.3,
    "qwen3:14b": 0.15,
    "llama3.1:8b": 0.25,
    "gemma2:9b": 0.05,
}
VARIED_CANDS = (24, 48, 96)


def _anti_foil_share(share: float) -> fakes.Answer:
    """単位の hash が share 未満の単位だけ、逆揃えで foil

    (P_u = 1/2 の単位の割合がモデルで違う).
    """

    def answer(_m: str, spec: pl.CallSpec) -> str:
        w, foil = fakes.w_and_foil(spec)
        key = f"{spec.replicate}/{spec.probe_id}/{spec.arm[0]}".encode()
        h = hashlib.sha256(key).digest()[0] / 256
        return foil if spec.purpose == "anti" and h < share else w

    return answer


@pytest.fixture(scope="module")
def varied_run(tmp_path_factory: pytest.TempPathFactory) -> rc.RunRead:
    d = tmp_path_factory.mktemp("v") / "run"
    fakes.pilot_run(
        d, fakes.per_model({m: _anti_foil_share(s) for m, s in VARIED.items()})
    )
    return rc.read_run(d, "pilot", fakes.reference())


def test_varied_go_matches_independent_computation(varied_run: rc.RunRead) -> None:
    from scripts import benchmark_stage2_stats as s2
    from scripts import benchmark_stage3_units as un

    g = pg.compute_gate(
        varied_run,
        models_json_sha256="sha",
        cert_problems=[],
        n_sims=N_SIMS,
        candidates=VARIED_CANDS,
    )
    assert g["gate"] == stats.GATE_GO
    assert g["rule"] == stats.R_RULE_BOTH
    by = varied_run.by_model()
    pu = np.stack(
        [un.model_arrays(by[m].rows, list(rc.pilot_r()))["p_units"] for m in pl.MODELS]
    )
    assert g["pilot_P"] == {m: float(pu[i].mean()) for i, m in enumerate(pl.MODELS)}
    assert len(set(g["pilot_P"].values())) == 6
    a, b = s2.worst_pair(pu)
    assert g["worst_pair"] == [pl.MODELS[a], pl.MODELS[b]]
    sel = stats.select_r(pu, 30, n_sims=N_SIMS, candidates=VARIED_CANDS)
    assert g["R"] == sel.r
    want_rows = [pg._jsonable(dataclasses.asdict(r)) for r in sel.rows]
    got_rows = [
        {k: v for k, v in r.items() if k != "realized_pair_means"} for r in g["r_rows"]
    ]
    assert got_rows == want_rows
    for row in g["r_rows"]:
        neg = stats.spike_negative_equal(
            pu, 30, row["r"], np.random.default_rng([stats.NEG_SEED, row["r"]]), N_SIMS
        )
        want = list(neg.realized_pair_means) if neg.calibrated else None
        assert row["realized_pair_means"] == want


# ------------------------------------------------------------ CR-6・CR-9


def test_whole_run_version_mismatch_stops(go_run: rc.RunRead) -> None:
    run = _with_status(go_run, dict.fromkeys(pl.MODELS, rc.R_INVALID_VERSION))
    g = _gate(run)
    assert g["status"] == pg.STATUS_STOP_RECORDS
    assert g["violations"] == ["Ollama version differs on the whole run (§A.1)"]


def test_accounting_is_copied_into_the_gate(go_run: rc.RunRead) -> None:
    acc = {"sends_total": 8640, "cost_8b_h_total_float": 1.3}
    assert _gate(go_run, accounting=acc)["accounting"] == acc
    assert _gate(go_run)["accounting"] is None
