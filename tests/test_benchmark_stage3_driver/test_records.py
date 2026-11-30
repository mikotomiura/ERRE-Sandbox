"""段 3-2 の独立な読み手の test (DD-4、Codex r1 MEDIUM-7)."""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from scripts import benchmark_stage2_driver as sd
from scripts import benchmark_stage2_plan as pl
from scripts import benchmark_stage3_plan as p3
from scripts import benchmark_stage3_records as rc

from tests.test_benchmark_stage3_driver import fakes

if TYPE_CHECKING:
    import pathlib

MODEL = "qwen3:8b"


@pytest.fixture(scope="module")
def pilot_dir(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    d = tmp_path_factory.mktemp("rc") / "run"
    fakes.pilot_run(d, fakes.positional("w", "foil"))
    return d


@pytest.fixture
def run_copy(pilot_dir: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    dst = tmp_path / "run"
    shutil.copytree(pilot_dir, dst)
    return dst


def _seg_dir(run: pathlib.Path, model: str = MODEL) -> pathlib.Path:
    return run / "pilot" / "O_time" / model.replace(":", "_") / "attempt-1"


def _table(run: pathlib.Path) -> dict[str, Any]:
    return json.loads((run / "pilot" / "segments.json").read_text(encoding="utf-8"))


def _write_table(run: pathlib.Path, table: dict[str, Any]) -> None:
    (run / "pilot" / "segments.json").write_text(json.dumps(table), encoding="utf-8")


def _rewrite_records(run: pathlib.Path, edit: Any) -> None:
    """records.jsonl を書き換え、状態表の sha を合わせる

    (sha の照合ではなく中身の照合を試す).
    """
    path = _seg_dir(run) / "records.jsonl"
    rows = [json.loads(x) for x in path.read_text("ascii").split("\n")[:-1]]
    rows = edit(rows)
    data = "".join(sd.record_line(r) + "\n" for r in rows).encode("ascii")
    path.write_bytes(data)
    table = _table(run)
    table["segments"][f"pilot/O_time/{MODEL}"]["records_sha256"] = hashlib.sha256(
        data
    ).hexdigest()
    _write_table(run, table)


def _read(run: pathlib.Path) -> rc.RunRead:
    return rc.read_run(run, "pilot", fakes.reference())


# ------------------------------------------------------------ 独立性・期待する呼び出し


def test_reader_does_not_import_plan_or_driver() -> None:
    tree = ast.parse(Path(rc.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
    banned = {
        "scripts.benchmark_stage3_plan",
        "scripts.benchmark_stage3_driver",
        "scripts.benchmark_stage2_plan",
        "scripts.benchmark_stage2_driver",
    }
    assert "scripts.benchmark_stage3_order" in names  # 走査が import を拾っている
    assert not names & banned


def test_expected_calls_agree_with_the_plan() -> None:
    """plan と読み手は凍結の関数から独立に列挙し、

    同じ key・seed・prompt の sha になる.
    """
    for stage, calls in (
        ("pilot", p3.pilot_plan()[0].calls),
        ("main", p3.main_plan(6, (MODEL,))[0].calls),
    ):
        exp = rc.expected_calls(stage, 6 if stage == "main" else None)
        assert [rc.full_key(e) for e in exp] == [
            (c.purpose, *c.key()[1:]) for c in calls
        ]
        assert [e.seed for e in exp] == [c.seed for c in calls]
        assert [e.prompt_sha256 for e in exp] == [
            pl.messages_sha256(c.messages_list()) for c in calls
        ]
    with pytest.raises(ValueError, match="positive R"):
        rc.expected_calls("main")


# ------------------------------------------------------------ 正常


def test_reader_accepts_driver_output(pilot_dir: pathlib.Path) -> None:
    run = _read(pilot_dir)
    assert run.violations == []
    assert set(run.by_model()) == set(pl.MODELS)
    for sr in run.segments.values():
        assert sr.status == rc.R_OK
        assert len(sr.rows) == 1440
        assert sr.resent == []
        assert sr.attempts_sha256 is not None
    summary = rc.resend_summary(run)
    assert summary[MODEL]["n_sends"] == 1440
    assert summary[MODEL]["n_resent_cells"] == 0


def test_resent_cells_are_listed(tmp_path: pathlib.Path) -> None:
    target = p3.pilot_plan()[0].calls[5]
    n_fail = {"n": 0}

    def fail(model: str, spec: pl.CallSpec | None, _n: int) -> bool:
        if model == MODEL and spec == target and n_fail["n"] < 2:
            n_fail["n"] += 1
            return True
        return False

    fakes.pilot_run(tmp_path / "run", fakes.always_w, fail=fail)
    run = _read(tmp_path / "run")
    assert run.violations == []
    sr = run.by_model()[MODEL]
    assert sr.resent == [
        {
            "call_index": 5,
            "purpose": target.purpose,
            "arm": target.arm,
            "encoding": target.encoding,
            "replicate": target.replicate,
            "probe_id": target.probe_id,
            "n_sends": 3,
        }
    ]
    assert rc.resend_summary(run)[MODEL]["n_sends"] == 1442


def test_transport_segment_is_not_computed_with_partial_sends(
    tmp_path: pathlib.Path,
) -> None:
    target = p3.pilot_plan()[0].calls[7]

    def fail(model: str, spec: pl.CallSpec | None, _n: int) -> bool:
        return model == MODEL and spec == target

    fakes.pilot_run(tmp_path / "run", fakes.always_w, fail=fail)
    run = _read(tmp_path / "run")
    assert run.violations == []
    sr = run.by_model()[MODEL]
    assert sr.status == rc.R_NOT_COMPUTED
    assert sr.rows == []
    assert sr.partial_sends == {
        "n_sends": 7 + 4,
        "n_transport_failures": 4,
        "n_ok_not_adopted": 0,
        "resent_calls": [7],
    }
    assert rc.resend_summary(run)[MODEL]["partial_sends"]["n_transport_failures"] == 4


# ------------------------------------------------------------ STOP (records)


def test_records_sha_mismatch_is_a_violation(run_copy: pathlib.Path) -> None:
    path = _seg_dir(run_copy) / "records.jsonl"
    path.write_bytes(path.read_bytes() + b"")
    table = _table(run_copy)
    table["segments"][f"pilot/O_time/{MODEL}"]["records_sha256"] = "0" * 64
    _write_table(run_copy, table)
    assert (
        f"pilot/O_time/{MODEL}: records sha differs from segments.json"
        in _read(run_copy).violations
    )


def test_adopted_attempt_2_is_a_violation(run_copy: pathlib.Path) -> None:
    table = _table(run_copy)
    table["segments"][f"pilot/O_time/{MODEL}"]["adopted_attempt"] = 2
    table["segments"][f"pilot/O_time/{MODEL}"]["attempts_run"] = 2
    _write_table(run_copy, table)
    assert any("adopted_attempt is not 1" in v for v in _read(run_copy).violations)


def test_attempts_run_2_is_a_violation(run_copy: pathlib.Path) -> None:
    table = _table(run_copy)
    table["segments"][f"pilot/O_time/{MODEL}"]["attempts_run"] = 2
    _write_table(run_copy, table)
    assert any("attempts_run is not 1" in v for v in _read(run_copy).violations)


def test_a_second_attempt_dir_is_a_violation(run_copy: pathlib.Path) -> None:
    (_seg_dir(run_copy).parent / "attempt-2").mkdir()
    assert any(
        "attempt dirs other than attempt-1" in v for v in _read(run_copy).violations
    )


def test_seed_and_prompt_are_rechecked(run_copy: pathlib.Path) -> None:
    def edit(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows[0]["seed"] += 1
        rows[1]["prompt_sha256"] = "0" * 64
        return rows

    _rewrite_records(run_copy, edit)
    v = _read(run_copy).violations
    assert any("seed differs from the registered schedule" in x for x in v)
    assert any("prompt differs from the registered renderer" in x for x in v)


def test_purpose_swap_is_outside_the_order(run_copy: pathlib.Path) -> None:
    """揃えと逆揃えの purpose を入れ替えた記録は、順か prompt の照合で止まる (DD-2)."""

    def edit(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows[0]["purpose"], rows[4]["purpose"] = rows[4]["purpose"], rows[0]["purpose"]
        return rows

    _rewrite_records(run_copy, edit)
    v = _read(run_copy).violations
    assert any("prompt differs from the registered renderer" in x for x in v)


def test_call_order_is_checked(run_copy: pathlib.Path) -> None:
    def edit(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows[0], rows[1] = rows[1], rows[0]
        for i, r in enumerate(rows):
            r["call_index"] = i
        return rows

    _rewrite_records(run_copy, edit)
    assert any(
        "call order differs from the registered order" in x
        for x in _read(run_copy).violations
    )


def test_attempts_log_must_match_n_sends(run_copy: pathlib.Path) -> None:
    path = _seg_dir(run_copy) / "attempts.jsonl"
    lines = path.read_text("ascii").split("\n")[:-1]
    path.write_text("\n".join(lines[1:]) + "\n", encoding="ascii")
    v = _read(run_copy).violations
    assert any("attempts.jsonl calls differ from the records" in x for x in v)


def test_sends_problems_rules() -> None:
    rows = [{"call_index": 0, "n_sends": 2}]
    ok = [
        {"call_index": 0, "send": 0, "outcome": "transport_failure"},
        {"call_index": 0, "send": 1, "outcome": "ok"},
    ]
    assert rc.sends_problems("s", rows, ok) == []
    two_ok = [dict(ok[0], outcome="ok"), ok[1]]
    assert rc.sends_problems("s", rows, two_ok) == ["s: call 0: send outcomes differ"]
    assert rc.sends_problems("s", rows, ok[:1]) == [
        "s: call 0: sends differ from n_sends"
    ]


def test_segment_digest_and_order_are_checked(run_copy: pathlib.Path) -> None:
    table = _table(run_copy)
    table["segments"][f"pilot/O_time/{MODEL}"]["segment_digest"] = "0" * 64
    _write_table(run_copy, table)
    assert any("segment digest differs" in v for v in _read(run_copy).violations)
    table["order"] = list(reversed(table["order"]))
    _write_table(run_copy, table)
    assert _read(run_copy).violations[-1] == "segments.json order differs from §H"


def test_meta_is_checked(run_copy: pathlib.Path) -> None:
    path = _seg_dir(run_copy) / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["model_digest"] = "other"
    data = sd.json_text(meta).encode("utf-8")
    path.write_bytes(data)
    table = _table(run_copy)
    table["segments"][f"pilot/O_time/{MODEL}"]["meta_sha256"] = hashlib.sha256(
        data
    ).hexdigest()
    _write_table(run_copy, table)
    assert any(
        "meta model_digest differs from models.json" in v
        for v in _read(run_copy).violations
    )


def test_not_started_must_have_no_attempt(run_copy: pathlib.Path) -> None:
    table = _table(run_copy)
    entry = table["segments"][f"pilot/O_time/{MODEL}"]
    entry.update(status=sd.S_NOT_STARTED, adopted_attempt=None, attempts_run=1)
    _write_table(run_copy, table)
    run = _read(run_copy)
    assert (
        f"pilot/O_time/{MODEL}: attempts_run is not (0,) for not_started"
        in run.violations
    )


@pytest.mark.parametrize("status", [sd.S_TRANSPORT, sd.S_TIMEOUT, sd.S_INVALID_META])
def test_started_segments_need_attempts_run_1(
    run_copy: pathlib.Path, status: str
) -> None:
    """走り始めた区切りの attempts_run は 1 (0 も 2 も違反、CR-5)."""
    table = _table(run_copy)
    entry = table["segments"][f"pilot/O_time/{MODEL}"]
    entry.update(status=status, adopted_attempt=None, attempts_run=0)
    _write_table(run_copy, table)
    want = f"pilot/O_time/{MODEL}: attempts_run is not (1,) for {status}"
    assert want in _read(run_copy).violations


def test_partial_invalid_version_is_a_violation(run_copy: pathlib.Path) -> None:
    table = _table(run_copy)
    entry = table["segments"][f"pilot/O_time/{MODEL}"]
    entry.update(status=sd.S_INVALID_VERSION, adopted_attempt=None)
    _write_table(run_copy, table)
    assert (
        "invalid_version on some segments only (§A.1: the whole run)"
        in _read(run_copy).violations
    )


# ------------------------------------------------------------ CR-5 の負例


def _set(rows: list[dict[str, Any]], i: int, **kw: Any) -> list[dict[str, Any]]:
    rows[i].update(kw)
    return rows


@pytest.mark.parametrize(
    ("edit", "want"),
    [
        (
            lambda rows: _set(rows, 2, model="qwen3:14b"),
            "line 2: stage/battery/model/attempt/call_index/response_model differ",
        ),
        (
            lambda rows: _set(rows, 2, response_model="other"),
            "line 2: stage/battery/model/attempt/call_index/response_model differ",
        ),
        (lambda rows: [*rows[:3], rows[2], *rows[3:]], "duplicate key"),
        (lambda rows: _set(rows, 2, replicate=999), "key outside the registered grid"),
        (lambda rows: _set(rows, 2, n_sends=5), "n_sends out of range"),
        (lambda rows: rows[:-1], "1 rows missing in a completed segment"),
    ],
    ids=["ident", "response_model", "duplicate", "grid", "n_sends", "missing"],
)
def test_record_rows_are_checked(run_copy: pathlib.Path, edit: Any, want: str) -> None:
    _rewrite_records(run_copy, edit)
    assert any(want in v for v in _read(run_copy).violations)


def test_table_level_checks(run_copy: pathlib.Path) -> None:
    table = _table(run_copy)
    table["expected_ollama_version"] = "0.0.1"
    table["plan_digest"] = "0" * 64
    _write_table(run_copy, table)
    v = _read(run_copy).violations
    assert "segments.json expected_ollama_version differs from models.json" in v
    assert "segments.json plan_digest differs from the registered schedule" in v


def test_adopted_attempt_on_a_non_completed_segment(run_copy: pathlib.Path) -> None:
    table = _table(run_copy)
    entry = table["segments"][f"pilot/O_time/{MODEL}"]
    entry.update(status=sd.S_TRANSPORT, adopted_attempt=1, attempts_run=1)
    _write_table(run_copy, table)
    assert (
        f"pilot/O_time/{MODEL}: adopted_attempt on a non-completed segment"
        in _read(run_copy).violations
    )


def test_partial_sends_counts_a_late_ok_not_adopted(tmp_path: pathlib.Path) -> None:
    """期限を越えて返った ok (採用しなかった応答) を別に数える (CR-11)."""
    segs = tuple(
        pl.Segment("pilot", "O_time", m, p3.pilot_plan()[0].calls[:3])
        for m in ("qwen3:1.7b",)
    )
    fake = fakes.FakeOllama(fakes.FakeClock())
    saved = sd.os.fsync
    sd.os.fsync = lambda _fd: None  # type: ignore[assignment]
    try:
        table = fakes.run(tmp_path / "run", fake, segs, deadline_s=2.5)
    finally:
        sd.os.fsync = saved  # type: ignore[assignment]
    assert table["segments"][segs[0].name]["status"] == sd.S_TIMEOUT
    adir = tmp_path / "run" / "pilot" / "O_time" / "qwen3_1.7b" / "attempt-1"
    assert rc.partial_sends(adir) == {
        "n_sends": 3,
        "n_transport_failures": 0,
        "n_ok_not_adopted": 1,
        "resent_calls": [],
    }
