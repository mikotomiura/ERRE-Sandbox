"""Shared pytest fixtures for ERRE-Sandbox (T08 test-schemas onward).

Callable factories let tests customise any field of ``AgentState`` /
``PersonaSpec`` / ``ControlEnvelope`` while convenience fixtures cover the
most common case (Kant in ``study`` at tick 0). Phase P tests (T10-T14)
reuse this baseline to avoid re-inventing construction boilerplate.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import pytest

from erre_sandbox.schemas import (
    AgentState,
    AgentUpdateMsg,
    AnimationMsg,
    CognitiveHabit,
    ControlEnvelope,
    DialogCloseMsg,
    DialogInitiateMsg,
    DialogTurnMsg,
    ErrorMsg,
    HabitFlag,
    HandshakeMsg,
    MoveMsg,
    PersonalityTraits,
    PersonaSpec,
    SpeechMsg,
    WorldTickMsg,
    Zone,
)

MakeAgentState = Callable[..., AgentState]
MakePersonaSpec = Callable[..., PersonaSpec]
MakeEnvelope = Callable[..., ControlEnvelope]


def _deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``overrides`` into ``base``.

    Nested dicts are merged key-by-key so callers can override only the
    fields they care about (e.g. ``make_agent_state(position={"zone": "peripatos"})``
    keeps the default ``x/y/z`` coordinates).
    """
    merged = dict(base)
    for key, value in overrides.items():
        existing = merged.get(key)
        if isinstance(value, dict) and isinstance(existing, dict):
            merged[key] = _deep_merge(existing, value)
        else:
            merged[key] = value
    return merged


# ---------- AgentState ---------------------------------------------------


@pytest.fixture
def make_agent_state() -> MakeAgentState:
    """Factory: Kant in ``study`` / ``deep_work`` at tick 0 by default.

    Any field can be overridden. ``overrides`` are shallow-merged into a
    base dict passed to ``AgentState.model_validate``, so nested values
    should be supplied as full sub-dicts.
    """

    def _factory(**overrides: Any) -> AgentState:
        base: dict[str, Any] = {
            "agent_id": "a_kant_001",
            "persona_id": "kant",
            "tick": 0,
            "position": {"x": 0.0, "y": 0.0, "z": 0.0, "zone": "study"},
            "erre": {"name": "deep_work", "entered_at_tick": 0},
        }
        return AgentState.model_validate(_deep_merge(base, overrides))

    return _factory


@pytest.fixture
def agent_state_kant(make_agent_state: MakeAgentState) -> AgentState:
    """Convenience: Kant in ``study`` / ``deep_work`` at tick 0."""
    return make_agent_state()


# ---------- PersonaSpec --------------------------------------------------


@pytest.fixture
def make_persona_spec() -> MakePersonaSpec:
    """Factory: minimal Kant-shaped ``PersonaSpec`` (fact flag, study+peripatos)."""

    def _factory(**overrides: Any) -> PersonaSpec:
        base: dict[str, Any] = {
            "persona_id": "kant",
            "display_name": "Immanuel Kant",
            "era": "1724-1804",
            "primary_corpus_refs": ["kuehn2001"],
            "personality": PersonalityTraits(
                conscientiousness=0.95,
                openness=0.85,
            ).model_dump(),
            "cognitive_habits": [
                CognitiveHabit(
                    description="15:30 daily walk",
                    source="kuehn2001",
                    flag=HabitFlag.FACT,
                    mechanism="DMN activation via rhythmic locomotion",
                    trigger_zone=Zone.PERIPATOS,
                ).model_dump(mode="json"),
            ],
            "preferred_zones": ["study", "peripatos"],
        }
        return PersonaSpec.model_validate(_deep_merge(base, overrides))

    return _factory


# ---------- ControlEnvelope ---------------------------------------------


@pytest.fixture
def make_envelope() -> MakeEnvelope:
    """Factory: generate any ``ControlEnvelope`` member by ``kind``.

    Supported kinds: ``handshake``, ``agent_update``, ``speech``, ``move``,
    ``animation``, ``world_tick``, ``error``. Unknown kinds raise ``ValueError``.
    Required payload for each kind can be overridden; sensible defaults mirror
    the ``fixtures/control_envelope/*.json`` scenario (tick 42, Kant).
    """

    def _factory(kind: str, **overrides: Any) -> ControlEnvelope:
        tick = overrides.pop("tick", 0 if kind == "handshake" else 42)
        builder = _ENVELOPE_BUILDERS.get(kind)
        if builder is None:
            msg = f"unknown envelope kind: {kind!r}"
            raise ValueError(msg)
        envelope = builder(tick, overrides)
        if overrides:
            msg = (
                f"unexpected overrides for {kind!r}: {sorted(overrides)} "
                f"— this is likely a typo."
            )
            raise ValueError(msg)
        return envelope

    return _factory


def _build_handshake(tick: int, overrides: dict[str, Any]) -> HandshakeMsg:
    return HandshakeMsg(
        tick=tick,
        peer=overrides.pop("peer", "g-gear"),
        capabilities=overrides.pop(
            "capabilities",
            ["handshake", "agent_update", "speech"],
        ),
    )


def _build_agent_update(tick: int, overrides: dict[str, Any]) -> AgentUpdateMsg:
    state = overrides.pop("agent_state", None)
    if state is None:
        msg = "agent_update requires agent_state (use make_agent_state)"
        raise ValueError(msg)
    return AgentUpdateMsg(tick=tick, agent_state=state)


def _build_speech(tick: int, overrides: dict[str, Any]) -> SpeechMsg:
    return SpeechMsg(
        tick=tick,
        agent_id=overrides.pop("agent_id", "a_kant_001"),
        utterance=overrides.pop("utterance", "..."),
        zone=overrides.pop("zone", Zone.PERIPATOS),
    )


def _build_move(tick: int, overrides: dict[str, Any]) -> MoveMsg:
    return MoveMsg(
        tick=tick,
        agent_id=overrides.pop("agent_id", "a_kant_001"),
        target=overrides.pop(
            "target",
            {"x": 1.0, "y": 0.0, "z": 0.0, "zone": "peripatos"},
        ),
        speed=overrides.pop("speed", 1.3),
    )


def _build_animation(tick: int, overrides: dict[str, Any]) -> AnimationMsg:
    return AnimationMsg(
        tick=tick,
        agent_id=overrides.pop("agent_id", "a_kant_001"),
        animation_name=overrides.pop("animation_name", "walk"),
        loop=overrides.pop("loop", True),
    )


def _build_world_tick(tick: int, overrides: dict[str, Any]) -> WorldTickMsg:
    return WorldTickMsg(tick=tick, active_agents=overrides.pop("active_agents", 1))


def _build_error(tick: int, overrides: dict[str, Any]) -> ErrorMsg:
    return ErrorMsg(
        tick=tick,
        code=overrides.pop("code", "UNKNOWN_KIND"),
        detail=overrides.pop("detail", "test error"),
    )


def _build_dialog_initiate(tick: int, overrides: dict[str, Any]) -> DialogInitiateMsg:
    return DialogInitiateMsg(
        tick=tick,
        initiator_agent_id=overrides.pop("initiator_agent_id", "a_kant_001"),
        target_agent_id=overrides.pop("target_agent_id", "a_nietzsche_001"),
        zone=overrides.pop("zone", Zone.PERIPATOS),
    )


def _build_dialog_turn(tick: int, overrides: dict[str, Any]) -> DialogTurnMsg:
    return DialogTurnMsg(
        tick=tick,
        dialog_id=overrides.pop("dialog_id", "d_kant_nietzsche_0001"),
        speaker_id=overrides.pop("speaker_id", "a_kant_001"),
        addressee_id=overrides.pop("addressee_id", "a_nietzsche_001"),
        utterance=overrides.pop("utterance", "..."),
        turn_index=overrides.pop("turn_index", 0),
    )


def _build_dialog_close(tick: int, overrides: dict[str, Any]) -> DialogCloseMsg:
    return DialogCloseMsg(
        tick=tick,
        dialog_id=overrides.pop("dialog_id", "d_kant_nietzsche_0001"),
        reason=overrides.pop("reason", "completed"),
    )


_ENVELOPE_BUILDERS: dict[str, Callable[[int, dict[str, Any]], ControlEnvelope]] = {
    "handshake": _build_handshake,
    "agent_update": _build_agent_update,
    "speech": _build_speech,
    "move": _build_move,
    "animation": _build_animation,
    "world_tick": _build_world_tick,
    "error": _build_error,
    "dialog_initiate": _build_dialog_initiate,
    "dialog_turn": _build_dialog_turn,
    "dialog_close": _build_dialog_close,
}


# ---------------------------------------------------------------------------
# Closed-chain split (.steering/20261013-ci-closed-chain-split)
# ---------------------------------------------------------------------------
# The top-level test directories whose every file is sha256-sealed by a closed
# research chain: an ``experiments/*/manifest*.json`` (the first seven) or a
# driver certificate ``experiments/*/results/driver_mutation.json`` (the four
# ``*_driver`` ones). Sealed bytes cannot carry a marker, so the selection is
# made here, outside every seal, one directory at a time.
#
# CI runs the suite as two legs per OS (``--closed-chains=exclude`` and
# ``--closed-chains=only``, ``.github/workflows/ci.yml``); the default
# ``include`` collects everything, so ``uv run pytest -m "..."`` with no option
# is still the union of both legs (REPRODUCING.md section 3). The list is not
# trusted by hand: ``tests/test_architecture/test_closed_chain_selection.py``
# derives it from the seals and proves the two legs partition the suite.
#
# The option is a command-line flag and never an environment variable:
# sealed tests launch child pytest processes with a copy of ``os.environ``
# against trees that do not load this conftest, where an inherited
# ``PYTEST_ADDOPTS=--closed-chains=...`` would be an unknown option.
# The mode only governs directory traversal: initial conftest discovery still
# imports the sealed directories' ``conftest.py`` in every mode, and a path
# passed explicitly on the command line is collected regardless.
CLOSED_CHAIN_DIRS: Final[frozenset[str]] = frozenset(
    {
        "test_skill_lever",
        "test_skill_experience",
        "test_closed_loop",
        "test_closed_loop_v5",
        "test_body_walk",
        "test_generalization_probe",
        "test_o_time_probe",
        "test_benchmark_stage2",
        "test_benchmark_stage3_prereg",
        "test_skill_lever_driver",
        "test_skill_experience_driver",
        "test_closed_loop_driver",
        "test_closed_loop_v5_driver",
        "test_benchmark_stage2_driver",
        "test_benchmark_stage3_driver",
        "test_benchmark_stage3_freeze",
    }
)
CLOSED_CHAIN_MODES: Final[tuple[str, ...]] = ("include", "exclude", "only")
_TESTS_ROOT: Final = Path(__file__).resolve().parent


def closed_chain_ignored(collection_path: Path | str, mode: str) -> bool | None:
    """Return ``True`` to skip ``collection_path`` under ``mode``, else ``None``.

    ``None`` (never ``False``) because ``pytest_ignore_collect`` is a
    first-result hook: ``False`` would stop pytest's own ``--ignore`` and
    ``collect_ignore`` handling from running. Paths outside ``tests/`` (or on
    another drive) and ``tests/`` itself are never skipped.
    """
    if mode not in CLOSED_CHAIN_MODES:
        msg = f"unknown --closed-chains mode {mode!r}; expected {CLOSED_CHAIN_MODES}"
        raise ValueError(msg)
    if mode == "include":
        return None
    try:
        relative = os.path.relpath(
            os.path.normcase(Path(collection_path).resolve()),
            os.path.normcase(_TESTS_ROOT),
        )
    except ValueError:
        return None
    parts = Path(relative).parts
    if not parts or parts[0] in (os.curdir, os.pardir):
        return None
    in_closed_chain = parts[0] in CLOSED_CHAIN_DIRS
    if mode == "exclude":
        return True if in_closed_chain else None
    return None if in_closed_chain else True


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--closed-chains",
        choices=CLOSED_CHAIN_MODES,
        default="include",
        help=(
            "include (default): collect everything; exclude: skip the sealed "
            "closed-chain test directories; only: collect nothing else"
        ),
    )


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    return closed_chain_ignored(collection_path, config.getoption("closed_chains"))


# 判別性 gate 段 3-2 の第 2 段の凍結 (2026-12-07、user 裁定):
# 第 1 段で封印した ``test_committed_manifest_verifies`` は実 repo の prereg が
# PILOT-FROZEN であることを要求し、status を FROZEN にした後は設計どおり必ず
# 落ちる (封印のため test 側は編集できない)。prereg が FROZEN で第 2 段の封印
# (manifest_main.json) が在るときだけこの 1 件を外す。代替は
# tests/test_benchmark_stage3_freeze/test_freeze.py の
# ``test_committed_stage1_check_fails_only_on_the_status_line`` (第 1 段の照合の
# 違反が status 行とその全体 sha の 2 件ちょうど = 本文と封印したファイルは不変)
# と ``test_committed_manifest_main_verifies``。
_STAGE3_PREREG: Final = (
    _TESTS_ROOT.parent / "experiments" / "20261130-benchmark-stage3-main" / "prereg.md"
)
# 対象は file の絶対 path と test 名の完全一致で選ぶ (後方一致にしない、Codex LOW-5)
_STAGE3_STAGE1_TEST_FILE: Final = (
    _TESTS_ROOT / "test_benchmark_stage3_prereg" / "test_manifest.py"
)
_STAGE3_STAGE1_TEST_NAME: Final[str] = "test_committed_manifest_verifies"
_STAGE3_STAGE1_TEST_RESOLVED: Final = _STAGE3_STAGE1_TEST_FILE.resolve()


def _is_stage3_stage1_test(item: Any) -> bool:
    path = getattr(item, "path", None)
    return (
        path is not None
        and Path(path).resolve() == _STAGE3_STAGE1_TEST_RESOLVED
        and getattr(item, "name", None) == _STAGE3_STAGE1_TEST_NAME
    )


def _stage3_frozen() -> bool:
    try:
        lines = _STAGE3_PREREG.read_text(encoding="utf-8").split("\n")
    except OSError:
        return False
    status = next((ln for ln in lines if ln.startswith("- status: ")), None)
    return status == "- status: **FROZEN**"


_STAGE3_MANIFEST_MAIN: Final = _STAGE3_PREREG.parent / "manifest_main.json"


def stage3_stage1_test_deselected() -> bool:
    """FROZEN で、かつ第 2 段の封印が在るときだけ外す.

    封印が無ければ第 1 段の test は走って落ちる。
    """
    return _stage3_frozen() and _STAGE3_MANIFEST_MAIN.is_file()


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if not stage3_stage1_test_deselected():
        return
    keep, drop = [], []
    for item in items:
        (drop if _is_stage3_stage1_test(item) else keep).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep


# 証明書が束ねる ``tests/test_benchmark_stage3_driver/test_cli.py`` の
# ``test_scorer_main_write_fixtures_and_verdict`` は、tmp の gate・models.json で
# scorer の CLI を回し「第 2 段の封印が無い → INVALID」を確かめる。scorer は封印を
# 既定で repo の ``manifest_main.json`` から読むので、第 2 段の封印を置いた後は
# 理由が sha の不一致に変わり落ちる (Codex HIGH-2、封印のため test は編集できない)。
# この 1 件だけ、scorer の封印の既定の path を tmp の存在しない path に向け、
# 元の意図 (封印の欠けを検出する) のまま走らせる。
_STAGE3_CLI_TEST_FILE: Final = (
    _TESTS_ROOT / "test_benchmark_stage3_driver" / "test_cli.py"
)
_STAGE3_CLI_TEST_NAME: Final[str] = "test_scorer_main_write_fixtures_and_verdict"
_STAGE3_CLI_TEST_RESOLVED: Final = _STAGE3_CLI_TEST_FILE.resolve()


def _is_stage3_cli_test(item: Any) -> bool:
    path = getattr(item, "path", None)
    return (
        path is not None
        and Path(path).resolve() == _STAGE3_CLI_TEST_RESOLVED
        and getattr(item, "name", None) == _STAGE3_CLI_TEST_NAME
    )


@pytest.fixture(autouse=True)
def _stage3_cli_test_reads_no_seal(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> None:
    if not _is_stage3_cli_test(request.node):
        return
    absent = tmp_path_factory.mktemp("no-seal") / "manifest_main.json"
    redirect_stage3_scorer_seal(request.getfixturevalue("monkeypatch"), absent)


def redirect_stage3_scorer_seal(monkeypatch: pytest.MonkeyPatch, seal: Path) -> None:
    """scorer の ``score`` が既定で読む封印の path を ``seal`` に向ける.

    monkeypatch なので test ごとに戻る。
    """
    from scripts import benchmark_stage3_scorer as sc

    kw = dict(sc.score.__kwdefaults__ or {})
    assert "seal_path" in kw, "scorer.score lost its seal_path keyword"
    kw["seal_path"] = seal
    monkeypatch.setattr(sc.score, "__kwdefaults__", kw)
