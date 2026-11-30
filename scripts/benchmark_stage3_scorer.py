"""判別性 gate 段 3-2 — 本走の判定 (§F の順に当て、2 回計算して byte 一致の ``results/verdict.json`` を書く).

規則の SSOT は ``experiments/20261130-benchmark-stage3-main/prereg.md`` の §B・§D・§E・§F・§J・§M。

順 (§F、Codex r1 HIGH-5)
1. **INVALID** (run 全体): 第 2 段の封印 ``manifest_main.json`` の照合 (gate・fixture_diffs_main・証明書・models.json の sha)・
   証明書・読み手の違反・renderer の機械検査 (本走の r の列で ``all_violations``)・
   ``fixture_diffs_main.json`` の再計算との byte 照合・BL-A (組ごとの定理の検査)・run 全体の版の違い。
2. **not_computed** (run 全体): どのモデルにも記録が無い。
3. モデル単位の除外 (理由を列挙。K と集中の分母は pilot の入場数のまま): meta の違反 (INVALID)・completed でない
   (not_computed)・⊥ 率が envelope を厳密に超える (``stats.envelope_exceeded``、群の分母は 12R、Codex r1 HIGH-4)。
4. ``stats.decide(n_entered=...)`` (資格不足・(1)・(2)・(3))。
5. 記述 (判定に使わない) と §M の必須の文言。

fixture の差 (§J): 登録した方策 (段 3-0 の表の方策の全体、陽性対照を除く) の P を本走の割付・gate の R の上で
再計算する。|ΔP| > Δ_min は丸め前の得点和の整数比較 (Codex r1 LOW-11)。BL-A は定理 1 (反対 arm・同じ書き方) と
定理 2 (反対 arm・反対の書き方) の移しの組ごとに得点の和が 0 であることを方策ごとに検査し、どちらの組でも成り立たない
方策があれば INVALID (単位の和だけでは逆向きの 2 組の違反が相殺される)。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING, Any, Final

import numpy as np
from scripts import benchmark_stage2_stats as s2
from scripts import benchmark_stage3_order as s3o
from scripts import benchmark_stage3_pilot_gate as pg
from scripts import benchmark_stage3_records as rc
from scripts import benchmark_stage3_stats as stats
from scripts import benchmark_stage3_units as un
from scripts import o_time_probe_battery as obat
from scripts import o_time_probe_fixtures as ofx

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

_REPO_ROOT: Final[pathlib.Path] = pathlib.Path(__file__).resolve().parent.parent
EXP: Final[pathlib.Path] = pg.EXP
SEAL: Final[pathlib.Path] = EXP / "manifest_main.json"
FIXTURE_MAIN: Final[pathlib.Path] = EXP / "results" / "fixture_diffs_main.json"
VERDICT_JSON: Final[pathlib.Path] = EXP / "results" / "verdict.json"
GATE_JSON: Final[pathlib.Path] = pg.GATE_JSON
MODELS_JSON: Final[pathlib.Path] = pg.MODELS_JSON

SCHEMA: Final[str] = "benchmark_stage3_verdict/1"
FIXTURE_SCHEMA: Final[str] = "benchmark_stage3_fixture_diffs_main/1"
SEAL_KEYS: Final[tuple[str, ...]] = (
    "gate_sha256",
    "fixture_diffs_main_sha256",
    "certificate_sha256",
    "models_json_sha256",
)
DELTA_MIN_FR: Final[Fraction] = Fraction(str(stats.DELTA_MIN))  # 1/10

EXCL_INVALID: Final[str] = "INVALID"
EXCL_NOT_COMPUTED: Final[str] = "not_computed"
EXCL_ENVELOPE: Final[str] = "envelope_exceeded"

# §M の必須の文言 ((1)・(2)・(3) のどれでも)
REQUIRED_TEXT: Final[tuple[str, ...]] = (
    "O_time のこの schedule (layout・表示順・書き方・揃え / 逆揃えの並び) に条件付けた。"
    "事前に固定した seed の列は decoding の乱数の標本とみなした。"
    "新しい layout・新しい項目・新しい並びへの一般化は示さない。",
    "この着座の下で。母集団は O_time の M0 で限ったものである"
    " (同じ battery の M0 を lookup に使ったので、選別された母集団の上の結果である)。",
    "揃えと逆揃えで札の読みやすさが違う効果 (例: 時系列の書式でだけ札を正しく読む) も P に含まれ、"
    "この比較では位置の方策と切り分けられない。",
)
TEXT_BY_VERDICT: Final[dict[str, str]] = {
    stats.VERDICT_ESTABLISHED: (
        "O_time のこの schedule・この着座で、提示の位置と時期を揃えた交絡版と、両順の等重み平均とで、"
        "≲14B の登録した入場モデルの、名指しした対の符号付きの得点差が Δ_min を超えて変わった。"
        "登録した方策の対でも、同じ向きに Δ_min を超える差が生じうる (fixture_pairs に列挙)。"
        "r の差まで言うのは §B の感度条件を満たす対 (sensitivity_ok) だけで、"
        "名指した対の並び別の q と r の差を常に併記する。"
    ),
    stats.VERDICT_NEGATIVE: (
        "報告集合の全対で、得点差の変化が同等域 ±0.10 の内に収まった。"
        "これは対の設計に効果がないことではない (各モデルの P の水準を併記)。"
    ),
    stats.VERDICT_NEGATIVE_SUBSET: (
        "報告集合 (入場集合より小さい) の全対で、得点差の変化が同等域 ±0.10 の内に収まった。"
        "外したモデルの数と理由を併記する。対の設計に効果がないことではない。"
    ),
    stats.VERDICT_INCONCLUSIVE: (
        "決着しない。登録したモデル・予算で、得点差の変化を確立できずに終了した。"
        "「差が無い」「並びに依らない」とは書かない。"
    ),
    stats.VERDICT_NOT_QUALIFIED: "資格不足 (報告集合が 3 未満)。判定しない。",
    stats.VERDICT_NOT_COMPUTED: "not_computed (記録が無い)。判定しない。",
    stats.VERDICT_INVALID: "INVALID (照合・機械検査の違反)。判定しない。",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _jsonable(x: object) -> object:
    return pg._jsonable(x)  # noqa: SLF001 — 同じ chain の同じ規則 (非有限の float を文字列に)


def json_text(obj: object) -> str:
    return (
        json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        + "\n"
    )


# ------------------------------------------------------------ fixture の差と BL-A (§J)


def policies() -> dict[str, Callable[[ofx.Context], str | None]]:
    """登録方策 (段 3-0 の表の ``registered``) と位置の方策 (別枠)。陽性対照は含めない."""
    reg = {name: pol for name, (_fam, pol) in ofx.registered_policies().items()}
    return {**reg, **s3o.position_policies()}


def policy_cell_scores(
    units: Sequence[obat.Unit],
) -> dict[str, list[dict[s3o.Cell, int]]]:
    """方策 → 単位ごとの 8 セルの得点 (文脈は単位のセルごとに 1 回だけ組む)."""
    pols = policies()
    out: dict[str, list[dict[s3o.Cell, int]]] = {name: [] for name in pols}
    for u in units:
        cells = s3o.unit_cells(u)
        ctxs = {c: s3o.context(c.arm, c.enc, u, c.order) for c in cells}
        for name, pol in pols.items():
            out[name].append({c: ofx.cell_score(pol(ctxs[c]), c.arm, u) for c in cells})
    return out


def _pair_sums(s: Mapping[s3o.Cell, int], u: obat.Unit, other_enc: bool) -> list[int]:
    out = []
    for arm in obat.FAMILIES[u.family]:
        for enc in obat.ENCODINGS:
            enc_y = s3o.OTHER_ENCODING[enc] if other_enc else enc
            out.append(
                s[s3o.Cell(s3o.ALIGNED, arm, enc)]
                + s[s3o.Cell(s3o.ANTI, s3o.opposite_arm(arm), enc_y)]
            )
    return out


def bl_a(
    scores: Mapping[str, Sequence[Mapping[s3o.Cell, int]]], units: Sequence[obat.Unit]
) -> tuple[dict[str, str], list[str]]:
    """BL-A: 方策ごとに、全単位で定理 1 の組 (反対 arm・同じ書き方) の和がすべて 0、または定理 2 の組
    (反対 arm・反対の書き方) の和がすべて 0。どちらでもない方策は違反 (単位の和で相殺させない)."""
    by_policy: dict[str, str] = {}
    out: list[str] = []
    for name, per_unit in scores.items():
        t1 = all(
            all(v == 0 for v in _pair_sums(s, u, other_enc=False))
            for s, u in zip(per_unit, units, strict=True)
        )
        t2 = all(
            all(v == 0 for v in _pair_sums(s, u, other_enc=True))
            for s, u in zip(per_unit, units, strict=True)
        )
        by_policy[name] = "both" if t1 and t2 else "1" if t1 else "2" if t2 else "none"
        if not (t1 or t2):
            out.append(f"BL-A: {name}: neither theorem's pairs sum to 0 per pair")
    return by_policy, out


def fixture_diffs_main(r_main: int) -> dict[str, Any]:
    """本走の割付・R の上の方策の P と |ΔP| > Δ_min の対 (§J)。BL-A の結果を含む."""
    units = stats.units_for(stats.main_r(r_main))
    scores = policy_cell_scores(units)
    n_cells = len(units) * stats.CELLS_PER_ORDER  # 各並びのセルの総数
    sums: dict[str, int] = {}
    for name, per_unit in scores.items():
        al = sum(v for s in per_unit for c, v in s.items() if c.order == s3o.ALIGNED)
        anti = sum(v for s in per_unit for c, v in s.items() if c.order == s3o.ANTI)
        sums[name] = al - anti  # P = sums / (2 n_cells)
    reg = sorted(ofx.registered_policies())
    pos = sorted(s3o.position_policies())

    def pairs(names: Sequence[str]) -> list[dict[str, Any]]:
        # |ΔP| > Δ_min ⟺ ΔS > Δ_min · 2 n_cells (整数・有理数の比較、丸めない)
        bound = DELTA_MIN_FR * 2 * n_cells
        return [
            {
                "high": a,
                "low": b,
                "diff": (sums[a] - sums[b]) / (2 * n_cells),
                "diff_sum": sums[a] - sums[b],
            }
            for a in names
            for b in names
            if a != b and sums[a] - sums[b] > bound
        ]

    theorem, violations = bl_a(scores, units)
    return {
        "schema": FIXTURE_SCHEMA,
        "delta_min": stats.DELTA_MIN,
        "R": r_main,
        "r_range": [stats.MAIN_R0, stats.MAIN_R0 + r_main],
        "n_units": len(units),
        "n_cells_per_order": n_cells,
        "excluded_positive_controls": sorted(ofx.positive_controls()),
        "policy_P": {n: sums[n] / (2 * n_cells) for n in reg},
        "policy_P_sum": {n: sums[n] for n in reg},
        "pairs_over_delta_min": pairs(reg),
        "position_policy_P": {n: sums[n] / (2 * n_cells) for n in pos},
        "pairs_over_delta_min_with_position": pairs([*reg, *pos]),
        "bl_a_theorem": theorem,
        "bl_a_violations": violations,
    }


# ------------------------------------------------------------ gate と封印


class ScorerInputError(ValueError):
    """gate・封印・fixture の入力が契約に合わない (INVALID の理由)."""


@dataclass(frozen=True)
class GateInfo:
    r_main: int
    entrants: tuple[str, ...]
    k_tests: int
    envelopes: dict[str, Fraction]
    p_negative: float | None


def read_gate(gate: Mapping[str, Any], models_json_sha256: str) -> GateInfo:
    """gate.json (pilot gate の出力) を検査して読む。envelope は保存の ⊥ の数から復元して照合する."""
    if gate.get("schema") != pg.SCHEMA or gate.get("status") != pg.STATUS_OK:
        raise ScorerInputError("gate.json: not an OK pilot gate")
    inputs = gate.get("inputs")
    if (
        not isinstance(inputs, dict)
        or inputs.get("models_json_sha256") != models_json_sha256
    ):
        raise ScorerInputError("gate.json: models_json_sha256 differs")
    if gate.get("gate") != stats.GATE_GO:
        raise ScorerInputError(f"gate.json: gate is {gate.get('gate')!r}, not GO")
    models = gate.get("models")
    entrants = gate.get("entrants")
    if not isinstance(models, dict) or not isinstance(entrants, list):
        raise ScorerInputError("gate.json: models or entrants malformed")
    want = [
        m
        for m in rc.MODELS
        if isinstance(models.get(m), dict) and models[m].get("status") == stats.ENTERED
    ]
    if entrants != want or len(want) < stats.MIN_ENTRANTS:
        raise ScorerInputError("gate.json: entrants differ from the entered models")
    r = gate.get("R")
    if type(r) is not int or r not in stats.r_candidates() or not stats.budget_ok(r):
        raise ScorerInputError(f"gate.json: R {r!r} is not a registered candidate")
    k = gate.get("K")
    if type(k) is not int or k != stats.n_tests(len(want)):
        raise ScorerInputError("gate.json: K differs from the entrants")
    envelopes = {}
    for m in want:
        counts, n, env = (
            models[m].get("bot_counts"),
            models[m].get("bot_n"),
            models[m].get("envelope"),
        )
        if (
            not isinstance(counts, list)
            or len(counts) != len(stats.GROUPS)
            or not all(type(c) is int and 0 <= c <= pg.PILOT_BOT_N for c in counts)
            or n != pg.PILOT_BOT_N
            or not isinstance(env, dict)
        ):
            raise ScorerInputError(f"gate.json: {m}: bot counts malformed")
        ok, want_env = stats.parse_rule(counts, n)
        if (
            not ok
            or Fraction(env.get("numerator", 0), env.get("denominator", 1)) != want_env
        ):
            raise ScorerInputError(
                f"gate.json: {m}: envelope differs from the bot counts"
            )
        envelopes[m] = want_env
    p_neg = None
    for row in gate.get("r_rows", []):
        if isinstance(row, dict) and row.get("r") == r:
            p_neg = row.get("p_negative")
    return GateInfo(r, tuple(want), k, envelopes, p_neg)


def seal_problems(
    seal_bytes: bytes | None, shas: Mapping[str, str | None]
) -> list[str]:
    """第 2 段の封印 (``manifest_main.json``) が、読む gate・fixture・証明書・models.json の sha と一致する."""
    if seal_bytes is None:
        return ["manifest_main.json (stage-2 seal) is missing"]
    try:
        seal = json.loads(seal_bytes.decode("utf-8"))
    except ValueError:
        return ["manifest_main.json is not JSON"]
    if not isinstance(seal, dict):
        return ["manifest_main.json is not an object"]
    out = []
    for key in SEAL_KEYS:
        if shas.get(key) is None or seal.get(key) != shas[key]:
            out.append(f"manifest_main: {key} differs from the file in use")
    return out


# ------------------------------------------------------------ 判定


def _two_sided(u: np.ndarray, lo: float, hi: float) -> list[float]:
    """記述の両側区間 (各側 α/2、多重性の補正なし。判定に使わない)."""
    level = stats.ALPHA / 2.0
    return [s2.lower_bound(u, lo, hi, level), s2.upper_bound(u, lo, hi, level)]


def _ranks(values: Mapping[str, float]) -> list[str]:
    return sorted(values, key=lambda m: (-values[m], rc.MODELS.index(m)))


def describe(
    reporting: Sequence[str],
    arrays: Mapping[str, Mapping[str, Any]],
    decision: stats.Decision,
    fixtures: Mapping[str, Any],
) -> dict[str, Any]:
    pu = {m: arrays[m]["p_units"] for m in reporting}
    models: dict[str, Any] = {}
    for m in reporting:
        a = arrays[m]
        c_al, c_anti = stats.order_scores(a["cell_scores"])
        models[m] = {
            **un.summaries(a),
            "P_interval": _two_sided(a["p_units"], -1.0, 1.0),
            "T_interval": _two_sided(a["t_units"], -1.0, 1.0),
            "C_al_interval": _two_sided(c_al, -1.0, 1.0),
            "C_anti_interval": _two_sided(c_anti, -1.0, 1.0),
            "breakdown": a["breakdown"],
            "bot_counts": list(a["bot_counts"]),
            "bot_n": a["bot_n"],
        }
    pairs = {}
    for a_i, b_i in s2.ordered_pairs(len(reporting)):
        a, b = reporting[a_i], reporting[b_i]
        d = pu[a] - pu[b]
        pairs[f"{a}|{b}"] = {
            "estimate": float(d.mean()),
            "lower_bound": decision.lower_bounds[f"{a_i}-{b_i}"],
            "n_units": int(d.size),
        }
    named = []
    for a_i, b_i in decision.established:
        a, b = reporting[a_i], reporting[b_i]
        diffs = {}
        for order in stats.ORDERS:
            qa, qb = (arrays[x]["breakdown"][order] for x in (a, b))
            diffs[order] = {
                "q_diff": qa["q"] - qb["q"],
                "r_diff": None
                if qa["r"] is None or qb["r"] is None
                else qa["r"] - qb["r"],
            }
        named.append(
            {
                "pair": [a, b],
                "sensitivity_ok": (a_i, b_i) in decision.sensitivity_ok,
                "q_r_by_order": diffs,
                "fixture_pairs": fixtures["pairs_over_delta_min"],
            }
        )
    c_al_pt = {m: models[m]["C_al"] for m in reporting}
    t_pt = {m: models[m]["T"] for m in reporting}
    return {
        "models": models,
        "pairs": pairs,
        "named": named,
        "p_unit_correlations": stats.describe_pairs(pu),
        "ranks": {"C_al": _ranks(c_al_pt), "T": _ranks(t_pt)},
        "pair_orientation": {
            f"{a}|{b}": {"C_al": c_al_pt[a] > c_al_pt[b], "T": t_pt[a] > t_pt[b]}
            for a_i, b_i in s2.ordered_pairs(len(reporting))
            for a, b in [(reporting[a_i], reporting[b_i])]
        },
    }


def invalid(reasons: Sequence[str], inputs: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "verdict": stats.VERDICT_INVALID,
        "reasons": sorted(set(reasons)),
        "text": TEXT_BY_VERDICT[stats.VERDICT_INVALID],
        "inputs": dict(inputs),
    }


def compute_verdict(
    run: rc.RunRead,
    gate: GateInfo,
    *,
    pre_problems: Sequence[str],
    fixtures: Mapping[str, Any],
    inputs: Mapping[str, Any],
) -> dict[str, Any]:
    """§F を順に当てる。pre_problems = 封印・証明書・gate・fixture の照合の違反 (呼び出し側が集める)."""
    reasons = [*pre_problems, *run.violations, *fixtures.get("bl_a_violations", [])]
    if not reasons:
        units = stats.units_for(stats.main_r(gate.r_main))
        reasons += [
            f"renderer {k}: {v}"
            for k, vs in s3o.all_violations(units).items()
            for v in vs
        ]
    by_model = run.by_model()
    if not reasons and set(by_model) != set(gate.entrants):
        reasons.append("the main run's models differ from the pilot entrants")
    if (
        not reasons
        and by_model
        and all(sr.status == rc.R_INVALID_VERSION for sr in by_model.values())
    ):
        reasons.append("Ollama version differs on the whole run (§A.1)")
    if reasons:
        return invalid(reasons, inputs)
    n_entered = len(gate.entrants)
    excluded: dict[str, dict[str, Any]] = {}
    arrays: dict[str, dict[str, Any]] = {}
    group_n = len(obat.ENCODINGS) * obat.N_ROOMS * gate.r_main  # 12R (§F-3)
    for m in gate.entrants:
        sr = by_model[m]
        if sr.status in (rc.R_INVALID_META, rc.R_INVALID_VERSION):
            excluded[m] = {
                "reason": EXCL_INVALID,
                "detail": f"{sr.status}: {sr.reason}",
            }
            continue
        if sr.status != rc.R_OK:
            excluded[m] = {
                "reason": EXCL_NOT_COMPUTED,
                "detail": sr.reason or sr.status,
            }
            continue
        a = un.model_arrays(sr.rows, stats.main_r(gate.r_main))
        if a["bot_n"] != group_n:
            msg = f"{m}: group size {a['bot_n']} != 12R = {group_n}"
            raise ValueError(msg)
        if stats.envelope_exceeded(a["bot_counts"], a["bot_n"], gate.envelopes[m]):
            env = gate.envelopes[m]
            excluded[m] = {
                "reason": EXCL_ENVELOPE,
                "detail": f"a group's ⊥ rate exceeds {env.numerator}/{env.denominator}",
                "bot_counts": list(a["bot_counts"]),
                "bot_n": a["bot_n"],
            }
            continue
        arrays[m] = a
    reporting = [m for m in gate.entrants if m in arrays]
    any_records = any(sr.status == rc.R_OK for sr in by_model.values())
    halves = stats.half_labels(stats.main_r(gate.r_main))
    if not any_records:
        decision = stats.decide(
            np.empty((0, 0, 2, 4)),
            gate.k_tests,
            halves,
            n_entered=n_entered,
            not_computed=True,
        )
    else:
        x = (
            np.stack([arrays[m]["cell_scores"] for m in reporting])
            if reporting
            else np.empty((0, 0, 2, 4))
        )
        cnt = (
            np.stack([arrays[m]["cell_counts"] for m in reporting])
            if reporting
            else None
        )
        decision = stats.decide(
            x, gate.k_tests, halves, n_entered=n_entered, cell_counts=cnt
        )
    out: dict[str, Any] = {
        "schema": SCHEMA,
        "verdict": decision.verdict,
        "reasons": [],
        "entrants": list(gate.entrants),
        "n_entered": n_entered,
        "K": gate.k_tests,
        "R": gate.r_main,
        "reporting": reporting,
        "excluded": excluded,
        "established": [[reporting[a], reporting[b]] for a, b in decision.established],
        "sensitivity_ok": [
            [reporting[a], reporting[b]] for a, b in decision.sensitivity_ok
        ],
        "concentration": decision.concentration,
        "concentration_text": (
            "登録した集中の条件を検出した"
            if decision.concentration is not None
            else "登録した集中の条件を検出しなかった (真の非集中とは読まない)"
        ),
        "p_negative_at_R": gate.p_negative,
        "text": TEXT_BY_VERDICT[decision.verdict],
        "required_text": list(REQUIRED_TEXT),
        "resends": rc.resend_summary(run),
        "fixture_pairs_over_delta_min": fixtures["pairs_over_delta_min"],
        "inputs": dict(inputs),
    }
    if reporting and decision.verdict not in (
        stats.VERDICT_NOT_QUALIFIED,
        stats.VERDICT_NOT_COMPUTED,
    ):
        out["describe"] = describe(reporting, arrays, decision, fixtures)
    elif reporting:
        out["describe"] = {
            "models": {m: un.summaries(arrays[m]) for m in reporting},
        }
    return _jsonable(out)  # type: ignore[return-value]


# ------------------------------------------------------------ 入口


def _read(path: pathlib.Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def score(
    run_dir: pathlib.Path,
    *,
    gate_path: pathlib.Path = GATE_JSON,
    models_json: pathlib.Path = MODELS_JSON,
    fixture_path: pathlib.Path = FIXTURE_MAIN,
    seal_path: pathlib.Path = SEAL,
    certificate: pathlib.Path = pg.CERTIFICATE,
    root: pathlib.Path = _REPO_ROOT,
) -> dict[str, Any]:
    """1 回の判定 (読み手・照合・判定)。照合の違反は INVALID の理由に集める (例外にしない)."""
    models_bytes = _read(models_json)
    gate_bytes = _read(gate_path)
    fixture_bytes = _read(fixture_path)
    cert_bytes = _read(certificate)
    inputs: dict[str, Any] = {
        "models_json_sha256": None if models_bytes is None else _sha(models_bytes),
        "gate_sha256": None if gate_bytes is None else _sha(gate_bytes),
        "fixture_diffs_main_sha256": None
        if fixture_bytes is None
        else _sha(fixture_bytes),
        "certificate_sha256": None if cert_bytes is None else _sha(cert_bytes),
    }
    pre = seal_problems(_read(seal_path), inputs)
    pre += pg.certificate_problems(certificate, root)
    if models_bytes is None or gate_bytes is None:
        return invalid([*pre, "models.json or gate.json is missing"], inputs)
    try:
        gate = read_gate(
            json.loads(gate_bytes.decode("utf-8")), inputs["models_json_sha256"]
        )
    except (ScorerInputError, ValueError) as exc:
        return invalid([*pre, str(exc)], inputs)
    fixtures = fixture_diffs_main(gate.r_main)
    if fixture_bytes != json_text(_jsonable(fixtures)).encode("utf-8"):
        pre.append("fixture_diffs_main.json differs from the recomputation")
    reference = json.loads(models_bytes.decode("utf-8"))
    run = rc.read_run(
        run_dir, rc.STAGE_MAIN, reference, r_main=gate.r_main, entrants=gate.entrants
    )
    inputs.update(run.inputs)
    return compute_verdict(
        run, gate, pre_problems=pre, fixtures=fixtures, inputs=inputs
    )


def run_scorer(
    run_dir: pathlib.Path, out: pathlib.Path, **kwargs: Any
) -> dict[str, Any]:
    """2 回計算して byte 一致を確かめてから書く (§K)."""
    texts = [json_text(score(run_dir, **kwargs)) for _ in range(2)]
    if texts[0] != texts[1]:
        msg = "verdict differs between two computations"
        raise RuntimeError(msg)
    if out.exists():
        msg = f"refusing to overwrite {out}"
        raise FileExistsError(msg)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(texts[0].encode("utf-8"))
    return json.loads(texts[0])  # type: ignore[no-any-return]


def write_fixtures(r_main: int, out: pathlib.Path = FIXTURE_MAIN) -> dict[str, Any]:
    """``fixture_diffs_main.json`` を書く (pilot の R が決まってから、第 2 段の凍結の前)。2 回計算して byte 一致."""
    texts = [json_text(_jsonable(fixture_diffs_main(r_main))) for _ in range(2)]
    if texts[0] != texts[1]:
        msg = "fixture_diffs_main differs between two computations"
        raise RuntimeError(msg)
    fx = json.loads(texts[0])
    if fx["bl_a_violations"]:
        msg = f"BL-A violations: {fx['bl_a_violations'][:3]}"
        raise RuntimeError(msg)
    if out.exists():
        msg = f"refusing to overwrite {out}"
        raise FileExistsError(msg)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(texts[0].encode("utf-8"))
    return fx  # type: ignore[no-any-return]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-dir", type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path, default=VERDICT_JSON)
    ap.add_argument("--gate", type=pathlib.Path, default=GATE_JSON)
    ap.add_argument("--write-fixtures", action="store_true")
    ap.add_argument("--fixtures-out", type=pathlib.Path, default=FIXTURE_MAIN)
    ap.add_argument("--models-json", type=pathlib.Path, default=MODELS_JSON)
    args = ap.parse_args(argv)
    if args.write_fixtures:
        gate_bytes = args.gate.read_bytes()
        models_sha = _sha(args.models_json.read_bytes())
        gate = read_gate(json.loads(gate_bytes.decode("utf-8")), models_sha)
        fx = write_fixtures(gate.r_main, args.fixtures_out)
        print(  # noqa: T201
            f"[scorer3] fixture_diffs_main R={gate.r_main}: "
            f"{len(fx['pairs_over_delta_min'])} registered pairs over Δ_min"
        )
        return 0
    if args.run_dir is None:
        ap.error("--run-dir is required")
    verdict = run_scorer(
        args.run_dir, args.out, gate_path=args.gate, models_json=args.models_json
    )
    print(f"[scorer3] {verdict['verdict']}")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
