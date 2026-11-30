"""判別性 gate 段 3-2 — pilot gate (§G.2 の順に当てて ``results/pilot/gate.json`` を書く).

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md`` (第 1 段 PILOT-FROZEN) の §A.2・§G.2・§H。
pilot の記録は入場・σ・R の選定・速度だけに使う (判定に使わない、§C)。

順 (§G.2)
1. **STOP (records)**: certification (証明書が全 KILLED で、対象の sha が現物と一致、Codex r1 HIGH-5)・
   読み手の違反 (meta・schema・構造・digest・送信の記録)・renderer の機械検査 (段 3-0 の ``all_violations``)。
2. モデルごと: invalid_meta / invalid_version → INVALID、completed でない → not_computed、
   M0 の欠け → lookup_not_computed (不合格と分ける)、それ以外 → ``stats.qualify`` (lookup → parse)。
3. 入場 < 3 → NOT_QUALIFIED (全モデルに記録が無ければ NOT_COMPUTED)。K = ``stats.n_tests``。
4. ``stats.select_r`` (入場モデルの pilot の P の単位値 M × 144)。各 R の行の全監査値と、(2) の注入の
   ``realized_pair_means`` を同じ入力で再評価して残す (Codex r1 MEDIUM-6)。
5. ``stats.budget_ok`` (選んだ R)。

出力は 2 回計算して byte 一致する (乱数は stats の固定 seed)。
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import pathlib
import sys
from typing import TYPE_CHECKING, Any, Final

import numpy as np
from scripts import benchmark_stage2_stats as s2
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_records as rc
from scripts import benchmark_stage3_stats as stats
from scripts import benchmark_stage3_units as un
from scripts import o_time_probe_battery as obat

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

_REPO_ROOT: Final[pathlib.Path] = pathlib.Path(__file__).resolve().parent.parent
EXP: Final[pathlib.Path] = _REPO_ROOT / "experiments" / "20261130-benchmark-stage3-main"
GATE_JSON: Final[pathlib.Path] = EXP / "results" / "pilot" / "gate.json"
MODELS_JSON: Final[pathlib.Path] = (
    _REPO_ROOT / stats.STAGE2_DIR / "results" / "models.json"
)
CERTIFICATE: Final[pathlib.Path] = (
    _REPO_ROOT
    / "experiments"
    / "20261130-benchmark-stage3-driver"
    / "results"
    / "driver_mutation.json"
)
CERT_TESTS_DIR: Final[str] = "tests/test_benchmark_stage3_driver"
CERT_VERSION: Final[str] = "pre_pilot"
# 証明書が必ず持つ key (harness の登録の写し。一致は test_certificate が見る、CR-3)
CERT_TARGETS: Final[tuple[str, ...]] = (
    "benchmark_stage3_plan.py",
    "benchmark_stage3_driver.py",
    "benchmark_stage3_records.py",
    "benchmark_stage3_units.py",
    "benchmark_stage3_pilot_gate.py",
    "benchmark_stage3_scorer.py",
    "benchmark_stage3_stats.py",
    "benchmark_stage3_driver_mutation_check.py",
)
_STAGE2: Final[str] = "experiments/20261126-benchmark-stage2-discriminability"
CERT_DEPS: Final[tuple[str, ...]] = (
    "scripts/benchmark_stage2_driver.py",
    "scripts/benchmark_stage2_plan.py",
    "scripts/benchmark_stage2_records.py",
    "scripts/benchmark_stage2_stats.py",
    "scripts/benchmark_stage2_manifest_main.py",
    "scripts/benchmark_stage3_order.py",
    "scripts/o_time_probe_battery.py",
    "scripts/o_time_probe_scorer.py",
    "scripts/o_time_probe_pilot_gate.py",
    "scripts/o_time_probe_fixtures.py",
    # tests/conftest.py は固定しない (harness と同じ、後の chain の封印で変わる共有のファイル)
    "tests/__init__.py",
    "tests/test_benchmark_stage3_prereg/__init__.py",
    "tests/test_benchmark_stage3_prereg/conftest.py",
    "tests/test_benchmark_stage3_prereg/test_stats.py",
    f"{_STAGE2}/manifest_main.json",
    f"{_STAGE2}/results/models.json",
    f"{_STAGE2}/results/pilot/gate.json",
)

SCHEMA: Final[str] = "benchmark_stage3_pilot_gate/1"
STATUS_OK: Final[str] = "OK"
STATUS_STOP_RECORDS: Final[str] = "STOP_RECORDS"

M_ENTERED: Final[str] = stats.ENTERED
M_NOT_COMPUTED: Final[str] = "not_computed"
M_LOOKUP_NOT_COMPUTED: Final[str] = "lookup_not_computed"  # M0 の欠け (不合格ではない)
M_INVALID: Final[str] = "INVALID"

G_NOT_QUALIFIED: Final[str] = stats.VERDICT_NOT_QUALIFIED
G_NOT_COMPUTED: Final[str] = stats.VERDICT_NOT_COMPUTED

# 群あたりの呼び出しの数 (12 r × 6 部屋 × 2 書き方、Codex r1 HIGH-4: 本走は 12R)
PILOT_BOT_N: Final[int] = stats.R_PILOT * obat.N_ROOMS * len(obat.ENCODINGS)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------ 証明書 (Codex r1 HIGH-5)


def certificate_problems(
    path: pathlib.Path = CERTIFICATE, root: pathlib.Path = _REPO_ROOT
) -> list[str]:
    """証明書が全 KILLED・meta-test 成立で、記録した sha が現物と一致すること (違いの文の list)."""
    try:
        cert = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"certificate unreadable ({type(exc).__name__})"]
    if not isinstance(cert, dict):
        return ["certificate is not an object"]
    out = []
    if cert.get("all_killed") is not True:
        out.append("certificate: not all mutants KILLED")
    meta = cert.get("meta_test")
    if (
        not isinstance(meta, list)
        or not meta
        or any(
            not isinstance(m, dict) or m.get("status") != "FAILED_AS_EXPECTED"
            for m in meta
        )
    ):
        out.append("certificate: meta-test did not hold")
    if cert.get("version") != CERT_VERSION:
        out.append(f"certificate: version is not {CERT_VERSION}")
    shas = cert.get("target_sha256")
    if not isinstance(shas, dict) or not shas:
        return [*out, "certificate: no target_sha256"]
    want_keys = {
        *CERT_TARGETS,
        *(f"deps/{rel}" for rel in CERT_DEPS),
        *(f"tests/{p.name}" for p in (root / CERT_TESTS_DIR).glob("*.py")),
    }
    if set(shas) != want_keys:
        missing = sorted(want_keys - set(shas))
        extra = sorted(set(shas) - want_keys)
        out.append(f"certificate: keys differ (missing {missing}, extra {extra})")
    for key, want in sorted(shas.items()):
        if key.startswith("tests/"):
            file = root / CERT_TESTS_DIR / key.removeprefix("tests/")
        elif key.startswith("deps/"):
            file = root / key.removeprefix("deps/")
        elif "/" in key:
            file = root / key
        else:
            file = root / "scripts" / key
        try:
            got = _sha(file.read_bytes())
        except OSError:
            out.append(f"certificate: {key} is missing")
            continue
        if got != want:
            out.append(f"certificate: {key} differs from the certified bytes")
    return out


# ------------------------------------------------------------ モデルごと


def _jsonable(x: object) -> object:
    if isinstance(x, float) and not math.isfinite(x):
        return str(x)
    if isinstance(x, np.floating):
        return _jsonable(float(x))
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_jsonable(v) for v in x]
    return x


def model_entry(
    sr: rc.SegmentRead,
) -> tuple[dict[str, Any], np.ndarray | None]:
    """1 モデルの資格の判定と記述。入場なら P の単位値 (144,) も返す."""
    if sr.status in (rc.R_INVALID_META, rc.R_INVALID_VERSION):
        return {"status": M_INVALID, "reason": f"{sr.status}: {sr.reason}"}, None
    if sr.status != rc.R_OK:
        return {"status": M_NOT_COMPUTED, "reason": sr.reason or sr.status}, None
    lookup = un.m0_lookup(sr.rows)
    if lookup is None:
        return {"status": M_LOOKUP_NOT_COMPUTED, "reason": "M0 rows incomplete"}, None
    arrays = un.model_arrays(sr.rows, list(rc.pilot_r()))
    if arrays["bot_n"] != PILOT_BOT_N:
        msg = f"{sr.model}: group size {arrays['bot_n']} != {PILOT_BOT_N}"
        raise ValueError(msg)
    mp = stats.ModelPilot(
        lookup_ok=lookup["passed"] is True,
        bot_counts=tuple(arrays["bot_counts"]),
        bot_n=arrays["bot_n"],
    )
    status = stats.qualify(mp)
    entry: dict[str, Any] = {
        "status": status,
        "lookup": lookup,
        "bot_counts": list(mp.bot_counts),
        "bot_n": mp.bot_n,
        "summary": un.summaries(arrays),
        "breakdown": arrays["breakdown"],
    }
    if status == M_ENTERED:
        env = stats.parse_rule(mp.bot_counts, mp.bot_n)[1]
        entry["envelope"] = {"numerator": env.numerator, "denominator": env.denominator}
        return entry, arrays["p_units"]
    return entry, None


# ------------------------------------------------------------ R の選定の監査値


def r_row_json(row: stats.RRow, realized: Sequence[float] | None) -> dict[str, Any]:
    d = dataclasses.asdict(row)
    d["realized_pair_means"] = None if realized is None else list(realized)
    return d  # type: ignore[no-any-return]


def realized_means(
    pilot_p: np.ndarray, k_tests: int, row: stats.RRow, n_sims: int
) -> tuple[float, ...] | None:
    """(2) の注入を同じ入力・N・``[NEG_SEED, R]`` で再評価し、行の値と照合して MC の対差の平均を返す."""
    neg = stats.spike_negative_equal(
        pilot_p, k_tests, row.r, np.random.default_rng([stats.NEG_SEED, row.r]), n_sims
    )
    if neg.calibrated != row.neg_calibrated or neg.p != row.p_negative:
        msg = f"R {row.r}: re-evaluated negative OC differs from the selection row"
        raise ValueError(msg)
    return neg.realized_pair_means if neg.calibrated else None


# ------------------------------------------------------------ gate


def stop_records(
    violations: Sequence[str], inputs: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "status": STATUS_STOP_RECORDS,
        "violations": sorted(set(violations)),
        "inputs": dict(inputs),
    }


def compute_gate(
    run: rc.RunRead,
    *,
    models_json_sha256: str,
    cert_problems: Sequence[str],
    accounting: Mapping[str, Any] | None = None,
    n_sims: int = stats.N_SPIKE,
    candidates: Sequence[int] | None = None,
) -> dict[str, Any]:
    """§G.2 を順に当てた gate.json の中身."""
    inputs = {"models_json_sha256": models_json_sha256, **run.inputs}
    violations = [*cert_problems, *run.violations]
    statuses = {sr.status for sr in run.segments.values()}
    if not violations and statuses == {rc.R_INVALID_VERSION}:
        # §A.1・§G.2-1: 版の違いは run 全体の meta の違反 (scorer の INVALID と対称、CR-6)
        violations.append("Ollama version differs on the whole run (§A.1)")
    if not violations:
        units = stats.units_for(rc.pilot_r())
        violations += [
            f"renderer {k}: {v}"
            for k, vs in s3o.all_violations(units).items()
            for v in vs
        ]
    if violations:
        return stop_records(violations, inputs)
    by_model = run.by_model()
    models: dict[str, Any] = {}
    p_by_model: dict[str, np.ndarray] = {}
    for m in rc.MODELS:
        entry, pu = model_entry(by_model[m])
        models[m] = entry
        if pu is not None:
            p_by_model[m] = pu
    entrants = [m for m in rc.MODELS if models[m]["status"] == M_ENTERED]
    computed = any(
        models[m]["status"] not in (M_NOT_COMPUTED, M_INVALID) for m in rc.MODELS
    )
    out: dict[str, Any] = {
        "schema": SCHEMA,
        "status": STATUS_OK,
        "violations": [],
        "models": models,
        "entrants": entrants,
        "n_entered": len(entrants),
        "K": stats.n_tests(len(entrants)),
        "gate": None,
        "R": None,
        "rule": None,
        "resends": rc.resend_summary(run),
        # 再送・途中終了を含む pilot 全体の実送信と 8B 換算 (§H の 2 時間との比較の記述、CR-9)
        "accounting": None if accounting is None else dict(accounting),
        "observed": {
            sr.model: {
                k: sr.meta.get(k)
                for k in ("ollama_version", "model_digest", "template_sha256")
            }
            for sr in run.segments.values()
            if sr.meta is not None
        },
        "inputs": inputs,
    }
    if len(entrants) < stats.MIN_ENTRANTS:
        out["gate"] = G_NOT_QUALIFIED if computed else G_NOT_COMPUTED
        return _jsonable(out)  # type: ignore[return-value]
    pilot_p = np.stack([p_by_model[m] for m in entrants])
    k_tests = out["K"]
    sel = stats.select_r(pilot_p, k_tests, n_sims=n_sims, candidates=candidates)
    out["worst_pair"] = [entrants[sel.pair[0]], entrants[sel.pair[1]]]
    out["pilot_P"] = {m: float(p_by_model[m].mean()) for m in entrants}
    out["r_rows"] = [
        r_row_json(row, realized_means(pilot_p, k_tests, row, n_sims))
        for row in sel.rows
    ]
    out["pair_order"] = [
        [entrants[a], entrants[b]] for a, b in s2.ordered_pairs(len(entrants))
    ]
    out["gate"] = sel.gate
    out["R"] = sel.r
    out["rule"] = sel.rule
    if sel.r is not None:
        out["budget_ok"] = stats.budget_ok(sel.r)
        out["cost_8b_s"] = {k: str(v) for k, v in stats.cost_seconds(sel.r).items()}
        if not out["budget_ok"]:
            msg = (
                f"selected R {sel.r} is over the budget (candidates must not allow it)"
            )
            raise ValueError(msg)
    out["n_sims"] = n_sims
    return _jsonable(out)  # type: ignore[return-value]


def gate_text(gate: Mapping[str, Any]) -> str:
    return (
        json.dumps(gate, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        + "\n"
    )


def run_gate(
    run_dir: pathlib.Path,
    out: pathlib.Path,
    models_json: pathlib.Path = MODELS_JSON,
    *,
    certificate: pathlib.Path = CERTIFICATE,
    root: pathlib.Path = _REPO_ROOT,
    n_sims: int = stats.N_SPIKE,
    candidates: Sequence[int] | None = None,
) -> dict[str, Any]:
    """読み手 → gate を 2 回計算して byte 一致を確かめてから書く."""
    reference, ref_sha = rc.load_reference(models_json)
    texts = []
    gate: dict[str, Any] = {}
    for _ in range(2):
        run = rc.read_run(run_dir, rc.STAGE_PILOT, reference)
        acc = run_dir / rc.STAGE_PILOT / "accounting.json"
        if acc.exists():
            run.inputs["accounting_json_sha256"] = _sha(acc.read_bytes())
            accounting = json.loads(acc.read_text(encoding="utf-8"))
        else:
            accounting = None
        cert = certificate_problems(certificate, root)
        if certificate.exists():
            run.inputs["certificate_sha256"] = _sha(certificate.read_bytes())
        gate = compute_gate(
            run,
            models_json_sha256=ref_sha,
            cert_problems=cert,
            accounting=accounting,
            n_sims=n_sims,
            candidates=candidates,
        )
        texts.append(gate_text(gate))
    if texts[0] != texts[1]:
        msg = "gate.json differs between two computations"
        raise RuntimeError(msg)
    if out.exists():
        msg = f"refusing to overwrite {out}"
        raise FileExistsError(msg)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(texts[0].encode("utf-8"))
    return gate


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-dir", type=pathlib.Path, required=True)
    ap.add_argument("--out", type=pathlib.Path, default=GATE_JSON)
    ap.add_argument("--models-json", type=pathlib.Path, default=MODELS_JSON)
    args = ap.parse_args(argv)
    gate = run_gate(args.run_dir, args.out, args.models_json)
    if gate["status"] != STATUS_OK:
        print(  # noqa: T201
            f"[pilot-gate3] {gate['status']}: {len(gate['violations'])} violations",
            file=sys.stderr,
        )
        return 3
    print(  # noqa: T201
        f"[pilot-gate3] entrants={gate['n_entered']} K={gate['K']} "
        f"gate={gate['gate']} R={gate['R']} rule={gate['rule']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
