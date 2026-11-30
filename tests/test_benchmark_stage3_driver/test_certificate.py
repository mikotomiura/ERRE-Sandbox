"""段 3-2 の本走前の certification の証明書の読み手 (prereg §J、decisions DD-7・DC-10).

証明書 = ``experiments/20261130-benchmark-stage3-driver/results/
driver_mutation.json`` (``scripts/benchmark_stage3_driver_mutation_check.py
--out`` が、全 KILLED・meta-test 成立・原状復帰のときだけ書く)。
7 対象・test・harness・依存の sha、全変異の label・期待 test・witness・
判定、meta-test を、現在のファイルと harness の登録に照合する。
pilot gate と scorer の照合 (``certificate_problems``) がこの証明書で
通ることも見る。

本 file は変異の run では回さない (証明書と現在のファイルの一致は、変異中は必ず崩れる)。
harness の判定器の負例 (``test_judge_*``) も本 file が pin する。
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any

import pytest
from scripts import benchmark_stage3_driver_mutation_check as mc
from scripts import benchmark_stage3_pilot_gate as pg

REPO = pathlib.Path(__file__).resolve().parents[2]
CERT = (
    REPO / "experiments/20261130-benchmark-stage3-driver/results/driver_mutation.json"
)
STAGE2_CERT = (
    REPO / "experiments/20261126-benchmark-stage2-driver/results/driver_mutation.json"
)


def _sha(rel: str) -> str:
    return hashlib.sha256((REPO / rel).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def cert() -> dict[str, Any]:
    return json.loads(CERT.read_text(encoding="utf-8"))


def test_certificate_is_the_pre_pilot_version(cert: dict[str, Any]) -> None:
    assert cert["version"] == "pre_pilot"
    assert cert["targets"] == mc._TARGETS
    assert set(mc._TARGETS) == {
        "plan",
        "driver",
        "records",
        "units",
        "pilot_gate",
        "scorer",
        "stats",
    }
    assert cert["all_killed"] is True


def test_certificate_binds_the_current_files(cert: dict[str, Any]) -> None:
    want = {
        pathlib.PurePath(rel).name: _sha(rel)
        for rel in [*mc._TARGETS.values(), mc._HARNESS_REL]
    }
    for path in sorted((REPO / mc._TEST_DIR).glob("*.py")):
        want["tests/" + path.name] = _sha(path.relative_to(REPO).as_posix())
    want.update({f"deps/{rel}": _sha(rel) for rel in mc._DEPENDENCIES})
    assert cert["target_sha256"] == want
    drivers = [k for k in want if "/" not in k and k.endswith("_driver.py")]
    assert drivers == ["benchmark_stage3_driver.py"]  # closed-chain の探索規則


def test_pilot_gate_and_scorer_accept_the_certificate() -> None:
    assert pg.CERTIFICATE == CERT
    assert pg.CERT_TESTS_DIR == mc._TEST_DIR
    assert pg.certificate_problems() == []


def test_stage2_modules_are_the_stage2_certified_bytes(cert: dict[str, Any]) -> None:
    """依存の段 2 の driver・plan・records・stats は、

    段 2 の証明書が認証した bytes と同じ

    (DC-10).
    """
    stage2 = json.loads(STAGE2_CERT.read_text(encoding="utf-8"))["target_sha256"]
    for name in (
        "benchmark_stage2_driver.py",
        "benchmark_stage2_plan.py",
        "benchmark_stage2_records.py",
        "benchmark_stage2_stats.py",
    ):
        assert cert["target_sha256"][f"deps/scripts/{name}"] == stage2[name], name


def evidence_problems(row: dict[str, Any], mut: mc.Mutant) -> list[str]:  # noqa: C901
    """証明書の 1 行の証拠が KILLED と登録に整合しない点

    (判定器の判定を読み手が検査し直す).
    """
    out: list[str] = []
    w = mut.witness
    if row.get("status") != "KILLED":
        out.append("status is not KILLED")
    seen = row.get("witnessed_by")
    if not isinstance(seen, dict):
        return [*out, "no witnessed_by"]
    if seen.get("function") not in mut.expect:
        out.append("witness function is not an expected test")
    if seen.get("function") not in (row.get("failed") or []):
        out.append("witness function is not in failed")
    if seen.get("when") != w.when:
        out.append("when differs")
    if w.item is not None and seen.get("param") != w.item:
        out.append("param differs from the registered item")
    if w.item is None and not w.assert_stmt and seen.get("param") is not None:
        out.append("a parametrized record for a witness without item")
    kind = str(seen.get("type", "")).split(".")[-1]
    if w.assert_stmt and (
        seen.get("assert_stmt") is not True or kind != "AssertionError"
    ):
        out.append("not an assert statement of the test")
    if w.exc is not None and kind != w.exc:
        out.append("exception type differs")
    if w.text is not None and w.text not in str(seen.get("text", "")):
        out.append("text differs")
    frames = seen.get("frames")
    if not isinstance(frames, list):
        out.append("no frames")
    elif w.via is not None and not any(
        isinstance(f, list) and f[:1] and f[0] in mc._TARGET_FILES and f[1:2] == [w.via]
        for f in frames
    ):
        out.append("no frame of the registered via")
    return out


def test_certificate_lists_every_registered_mutant_as_killed(
    cert: dict[str, Any],
) -> None:
    rows = cert["mutants"]
    assert [r["label"] for r in rows] == [m.label for m in mc.MUTANTS]
    for row, mut in zip(rows, mc.MUTANTS, strict=True):
        assert row["target"] == mc._TARGETS[mut.target]
        assert row["expected_any_of"] == sorted(mut.expect)
        assert row["expected_witness"] == mut.witness.as_dict()
        assert row["why"] == mut.why
        assert evidence_problems(row, mut) == [], row["label"]


def test_evidence_reader_rejects_contradicting_rows(cert: dict[str, Any]) -> None:
    mut = next(m for m in mc.MUTANTS if m.witness.assert_stmt)
    row = next(r for r in cert["mutants"] if r["label"] == mut.label)

    def broken(**kw: Any) -> list[str]:
        r = json.loads(json.dumps(row))
        for k, v in kw.items():
            if k == "failed":
                r["failed"] = v
            else:
                r["witnessed_by"][k] = v
        return evidence_problems(r, mut)

    assert broken(failed=[]) == ["witness function is not in failed"]
    assert broken(type="builtins.ValueError") == ["not an assert statement of the test"]
    assert broken(assert_stmt=False) == ["not an assert statement of the test"]
    assert broken(function="test_nothing") == [
        "witness function is not an expected test",
        "witness function is not in failed",
    ]


def test_certificate_controls_cover_every_file_set(cert: dict[str, Any]) -> None:
    index = mc.index_tests()
    want = sorted({tuple(mc._files_for(m.expect, index)) for m in mc.MUTANTS})
    assert cert["control_file_sets"] == [list(f) for f in want]


def test_certificate_meta_tests_failed_as_expected(cert: dict[str, Any]) -> None:
    meta = cert["meta_test"]
    assert [m["label"] for m in meta] == [c[0] for c in mc.META_CASES]
    for row, case in zip(meta, mc.META_CASES, strict=True):
        assert row["status"] == "FAILED_AS_EXPECTED"
        assert row["target"] == mc._TARGETS[case[1]]
        assert set(case[4]) <= set(row["failed"])


def test_anchors_are_unique_and_compile() -> None:
    assert mc.anchor_problems(mc._sources()) == []


def test_pinned_files_are_lf() -> None:
    """証明書の sha は LF の checkout の bytes (作業ツリーの CRLF は CI と食い違う)."""
    assert mc.crlf_files() == []


def test_every_target_has_mutants() -> None:
    assert {m.target for m in mc.MUTANTS} == set(mc._TARGETS)


def test_witness_files_exclude_this_reader() -> None:
    files = mc._witness_test_files()
    assert mc._STATS_WITNESS in files
    assert all(not f.endswith("/test_certificate.py") for f in files)


# ------------------------------------------------------------ 判定器の負例


def _finish(**kw: Any) -> dict[str, Any]:
    row = {"when": "sessionfinish", "exitstatus": 1, "items": 3, "ran": 3}
    row["stopped"] = False
    row.update(kw)
    return row


def _fail(
    function: str, *, param: str | None = None, assert_stmt: bool = True, **link: Any
) -> dict[str, Any]:
    head = {"type": "builtins.AssertionError", "text": "", "frames": []}
    head.update(link)
    return {
        "function": function,
        "param": param,
        "when": "call",
        "assert_stmt": assert_stmt,
        "chain": [head],
    }


_MUT = mc.Mutant("x", "driver", "a", "b", frozenset({"test_a"}), "why")


def test_judge_kills_only_with_the_witness_of_an_expected_test() -> None:
    def status(records: list[dict[str, Any]], code: int = 1) -> str:
        return mc.status_of(_MUT, code, {"test_a"}, records, collect=False)

    assert status([_fail("test_a"), _finish()]) == "KILLED"
    assert status([_fail("test_b"), _finish()]) == "WRONG_REASON"
    assert status([_fail("test_a", assert_stmt=False), _finish()]) == "WRONG_REASON"
    assert status([_fail("test_a"), _finish(stopped=True)]) == "ABNORMAL_EXIT"
    assert status([_fail("test_a"), _finish(ran=2)]) == "ABNORMAL_EXIT"
    assert status([_fail("test_a")]) == "ABNORMAL_EXIT"
    assert status([_fail("test_a"), _finish()], code=2) == "ABNORMAL_EXIT"
    assert status([], code=0) == "SURVIVED"
    assert status([], code=-1) == "TIMEOUT"
    assert mc.status_of(_MUT, 1, set(), [_finish()], collect=False) == (
        "NO_FAILURE_RECORD"
    )
    assert mc.status_of(_MUT, 1, {"test_a"}, [_finish()], collect=True) == (
        "COLLECTION_ERROR"
    )


def test_judge_matches_type_text_and_frame() -> None:
    w = mc.Witness(exc="PreflightError", text="meta differs", via="run_stage3")
    expect = frozenset({"test_a"})
    rec = _fail(
        "test_a",
        assert_stmt=False,
        type="scripts.benchmark_stage2_driver.PreflightError",
        text="meta differs before the first chat",
        frames=[["benchmark_stage3_driver.py", "run_stage3"]],
    )
    assert mc.witnessed(w, expect, [rec]) is not None
    other = {**rec, "chain": [{**rec["chain"][0], "frames": [["x.py", "run_stage3"]]}]}
    assert mc.witnessed(w, expect, [other]) is None
    text = {**rec, "chain": [{**rec["chain"][0], "text": "other"}]}
    assert mc.witnessed(w, expect, [text]) is None


def test_judge_assert_statement_must_come_from_a_witness_test_file(
    tmp_path: pathlib.Path,
) -> None:
    def raise_from(name: str, line: str) -> AssertionError:
        (tmp_path / name).write_text(line + "\n", encoding="utf-8")
        code = compile(line + "\n", str(tmp_path / name), "exec")
        try:
            exec(code, {})  # noqa: S102 — 判定器の負例 (固定の文)
        except AssertionError as exc:
            return exc
        raise AssertionError  # pragma: no cover

    top = "<module>"
    assert mc._assert_stmt(raise_from("test_driver.py", "assert 1 == 2"), top)
    assert mc._assert_stmt(raise_from("test_stats.py", "assert 1 == 2"), top)
    assert not mc._assert_stmt(raise_from("other.py", "assert 1 == 2"), top)
    assert not mc._assert_stmt(raise_from("test_units.py", "raise AssertionError"), top)
    assert not mc._assert_stmt(ValueError("x"), top)
    assert not mc._assert_stmt(
        raise_from("test_driver.py", "assert 1 == 2"), "test_something"
    )


def test_redact_removes_local_paths_and_addresses() -> None:
    text = r"C:\Users\someone\AppData\x.py at 0x00000195CF8963E0"
    out = mc.redact(text)
    assert "someone" not in out
    assert "0x00000195CF8963E0" not in out


def test_gate_required_keys_mirror_the_harness() -> None:
    """pilot gate・scorer が要求する key の一覧は harness の登録と同じ (CR-3)."""
    assert set(pg.CERT_TARGETS) == {
        pathlib.PurePath(rel).name for rel in [*mc._TARGETS.values(), mc._HARNESS_REL]
    }
    assert pg.CERT_DEPS == mc._DEPENDENCIES
    assert pg.CERT_VERSION == mc._VERSION
