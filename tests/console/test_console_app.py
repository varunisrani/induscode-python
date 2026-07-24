"""ConsoleApp — the Textual rewrite of TS ``TerminalConsole.tsx`` (M5 wave 3).

Pins the surface's *decisions* against a scripted conductor (a fake
satisfying the ``SessionConductor`` protocol, reusing the channels/commands
fake pattern), with no network and no sleeps:

1. the BINDINGS table is derived from the pure ``INTENT_TABLE`` (cross-
   cutting rule 1: data-driven dispatch gets a key-coverage test);
2. the pure projection helpers — ``project_snapshot`` (ctx:% from the latest
   turn's ``contextTokens``, never the cumulative spend; phase mapping; the
   guarded autoCompact read), ``read_double_escape_action`` (legacy value
   mapping + fault collapse), ``read_branch`` (non-repo → None),
   ``fresh_row_id``;
3. the conductor signal→reducer projection over a mounted app: streaming
   deltas grow ONE ledger row in place; ``tool_start`` ends the narration
   segment so post-tool text opens a FRESH row (the TS run-on / first-delta-
   clipping regression, pinned structurally); tool rows patch to done;
   faults flip busy off and surface the message; the live tail clears on
   ``turn_end`` — all verified through ``stream_parity_report`` (the
   analysis-02 risk-2 parity check: ledger rows must match what the retained
   widgets were fed);
4. submit routing verbatim: ``!``/``!!`` bash escape (note row +
   excludeFromContext), slash resolution (Handled / Prompt / unknown-toast),
   plain prompts;
5. the repl runner's default mount seam now resolves to the real console
   mount, projecting ``ReplServices`` onto ``OverlayServices``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

import pytest

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.events import MouseDown, MouseMove, MouseUp
from textual.widgets import Static

from indusagi.react_ink import TaskPanel

from indusagi.ai import (
    AssistantMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    create_zero_usage,
)

from induscode.conductor import (
    BashOutcome,
    ConductorDeps,
    ConductorState,
    FaultSignal,
    IdleSignal,
    ModelCardRef,
    PersistedSignal,
    PromptSignal,
    QueuedInput,
    QueueSignal,
    SessionConductorOptions,
    SessionHead,
    SessionStats,
    TextSignal,
    ThinkingSignal,
    TokenTally,
    ToolEndSignal,
    ToolStartSignal,
    TurnEndSignal,
    conductor_fault,
    create_session_conductor,
)
from induscode.console.app import (
    FALLBACK_CONTEXT_WINDOW,
    TOOL_CARD_EXPANDED_LINES,
    TOOL_CARD_PREVIEW_LINES,
    ConsoleApp,
    _resolve_context_window,
    fresh_row_id,
    project_snapshot,
    read_branch,
    read_double_escape_action,
    summarize_tool_args,
    tool_card_text,
)
from induscode.console.contract import OverlayServices
from induscode.console.input import INTENT_TABLE
from induscode.console.theme import resolve_theme
from induscode.console_slash import (
    Handled,
    Prompt,
    SlashCommand,
    SlashContext,
    SlashOutcome,
    build_registry,
)

# ---------------------------------------------------------------------------
# The scripted conductor (the SessionConductor protocol, recorded)
# ---------------------------------------------------------------------------

REFS: tuple[ModelCardRef, ...] = (
    ModelCardRef(
        id="anthropic/claude-x-1",
        provider="anthropic",
        modelId="claude-x-1",
        name="Claude X 1",
        reasoning=True,
    ),
    ModelCardRef(
        id="openai/gpt-q",
        provider="openai",
        modelId="gpt-q",
        name="GPT Q",
        reasoning=False,
    ),
)

#: The deltas a scripted turn streams, and the settled text they spell.
SCRIPT_DELTAS: tuple[str, ...] = ("Hello", " from", " the scripted conductor.")
SCRIPT_TEXT = "".join(SCRIPT_DELTAS)


class ScriptedConductor:
    """A deterministic ``SessionConductor``: ``submit`` streams a scripted
    signal sequence synchronously on the app's loop and appends the settled
    framework messages; every driving call is recorded."""

    def __init__(self, refs: tuple[ModelCardRef, ...] = REFS) -> None:
        self._handlers: list[Any] = []
        self._messages: list[Any] = []
        self._stamp = 1_000_000
        self._state = ConductorState(
            phase="idle",
            head=SessionHead(sessionId="sess-test", leaf=None),
            usage=create_zero_usage(),
            contextTokens=0,
            modelId="anthropic/claude-x-1",
        )
        self.refs = list(refs)
        self.selected: list[str] = []
        self.cycled: list[str] = []
        self.bash_calls: list[tuple[str, Any]] = []
        self.submitted: list[str] = []
        self.abort_calls = 0
        self.queue: list[QueuedInput] = []
        self._busy = False
        self._thinking = "medium"
        self._name: str | None = None
        # Scenario knobs.
        self.hang = False
        self.streaming_started = asyncio.Event()
        self._parked: asyncio.Future[None] | None = None

    # -- helpers ------------------------------------------------------------

    def _next_stamp(self) -> int:
        self._stamp += 1
        return self._stamp

    def emit(self, signal: Any) -> None:
        for handler in list(self._handlers):
            handler(signal)

    # -- the protocol ---------------------------------------------------------

    def subscribe(self, handler: Any) -> Any:
        self._handlers.append(handler)

        def off() -> None:
            if handler in self._handlers:
                self._handlers.remove(handler)

        return off

    def snapshot(self) -> ConductorState:
        return self._state

    def messages(self) -> list[Any]:
        return list(self._messages)

    def model(self) -> Any:
        return None

    def is_busy(self) -> bool:
        return self._busy

    def available_models(self) -> list[ModelCardRef]:
        return list(self.refs)

    def select_model(self, id: str) -> None:
        self.selected.append(id)

    def cycle_model(self, id: str) -> None:
        self.cycled.append(id)

    def pending_count(self) -> int:
        return len(self.queue)

    def pending_inputs(self) -> list[QueuedInput]:
        return list(self.queue)

    def enqueue(self, input: str, mode: str = "followUp") -> None:
        self.queue.append(QueuedInput(mode=cast(Any, mode), text=input))
        self.emit(QueueSignal(count=len(self.queue)))

    def clear_queue(self) -> None:
        self.queue.clear()
        self.emit(QueueSignal(count=0))

    def dequeue_last(self) -> str | None:
        if not self.queue:
            return None
        popped = self.queue.pop()
        self.emit(QueueSignal(count=len(self.queue)))
        return popped.text

    def stats(self) -> SessionStats:
        users = sum(1 for m in self._messages if getattr(m, "role", None) == "user")
        assistants = sum(
            1 for m in self._messages if getattr(m, "role", None) == "assistant"
        )
        return SessionStats(
            sessionId="sess-test",
            userMessages=users,
            assistantMessages=assistants,
            toolCalls=0,
            toolResults=0,
            totalMessages=len(self._messages),
            tokens=TokenTally(input=0, output=0, cacheRead=0, cacheWrite=0, total=0),
            cost=0.0,
        )

    def thinking_level(self) -> Any:
        return self._thinking

    def set_thinking_level(self, level: Any) -> None:
        self._thinking = level

    def cycle_thinking_level(self) -> Any:
        self._thinking = "high"
        return self._thinking

    def session_name(self) -> str | None:
        return self._name

    def set_session_name(self, name: str) -> None:
        self._name = name

    def abort(self) -> None:
        self.abort_calls += 1
        if self._parked is not None and not self._parked.done():
            self._parked.set_result(None)
        self._state = replace(self._state, phase="idle")
        self.emit(FaultSignal(fault=conductor_fault("aborted", "turn aborted by caller")))
        self.emit(IdleSignal())

    async def submit(self, input: str) -> ConductorState:
        if self._busy:
            self.enqueue(input)
            return self._state
        self._busy = True
        self.submitted.append(input)
        try:
            self.emit(PromptSignal(text=input))
            self._messages.append(UserMessage(content=input, timestamp=self._next_stamp()))
            self._state = replace(self._state, phase="streaming")
            if self.hang:
                self.emit(TextSignal(delta="thinking"))
                self.streaming_started.set()
                self._parked = asyncio.get_running_loop().create_future()
                await self._parked
                self._state = replace(self._state, phase="idle")
                return self._state
            for delta in SCRIPT_DELTAS:
                self.emit(TextSignal(delta=delta))
            self._messages.append(
                AssistantMessage(
                    content=(TextContent(text=SCRIPT_TEXT),),
                    api="scripted",
                    provider="scripted",
                    model=self._state.modelId,
                    usage=create_zero_usage(),
                    stopReason="stop",
                    timestamp=self._next_stamp(),
                )
            )
            self._state = replace(self._state, phase="idle")
            self.emit(TurnEndSignal(usage=create_zero_usage()))
            self.emit(PersistedSignal(entryId="entry-1"))
            self.emit(IdleSignal())
        finally:
            self._busy = False
        return self._state

    async def execute_bash(self, command: str, opts: Any = None) -> BashOutcome:
        self.bash_calls.append((command, opts))
        return BashOutcome(output="hi\n", exitCode=0)

    async def condense(self) -> None:
        pass

    async def fork(self, entryId: str) -> None:
        pass

    async def navigate_tree(self, nodeId: str) -> None:
        pass

    async def resume(self, sessionId: str) -> None:
        pass

    async def new_session(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def build_app(
    conductor: ScriptedConductor | None = None,
    *,
    commands: tuple[SlashCommand, ...] = (),
    services: OverlayServices | None = None,
    cwd: str | None = None,
    initial_input: str | None = None,
) -> tuple[ConsoleApp, ScriptedConductor]:
    """A fresh app over a fresh scripted conductor — every test gets its own
    pair. The registry holds only the commands a scenario needs."""
    scripted = conductor if conductor is not None else ScriptedConductor()
    app = ConsoleApp(
        cast(Any, scripted),
        theme=resolve_theme(None),
        slash=build_registry(commands),
        services=services,
        initial_input=initial_input,
        cwd=cwd,
    )
    return app, scripted


class _RaisingSettings:
    def get(self, key: str) -> Any:
        raise RuntimeError("settings store unreadable")


@dataclass
class _MapSettings:
    values: dict[str, Any]

    def get(self, key: str) -> Any:
        return self.values[key]


def make_services(settings: Any) -> OverlayServices:
    """An OverlayServices whose non-settings handles are inert stubs — the
    pure helpers under test only consult ``settings``."""

    async def start_login(*args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        raise AssertionError("not driven")

    async def open_url(url: str) -> bool:  # pragma: no cover
        return True

    return OverlayServices(
        conductor=cast(Any, ScriptedConductor()),
        settings=cast(Any, settings),
        sessions=cast(Any, None),
        list_login_providers=lambda: [],
        start_oauth_login=cast(Any, start_login),
        open_login_url=open_url,
        vault=cast(Any, None),
    )


# ---------------------------------------------------------------------------
# (1) BINDINGS are derived from INTENT_TABLE
# ---------------------------------------------------------------------------


class TestBindingsTable:
    def test_every_intent_chord_is_bound(self) -> None:
        bound = {
            binding.key: binding
            for binding in ConsoleApp.BINDINGS
            if isinstance(binding, Binding)
        }
        # Every INTENT_TABLE chord routes through the one parameterised
        # dispatcher; the only non-intent binding is the ``left`` drill-in
        # (editor-delegated unless ``check_action`` opens the agents view).
        assert set(bound) == set(INTENT_TABLE) | {"left"}
        for key, binding in bound.items():
            if key == "left":
                assert binding.action == "drill_in_agents"
                continue
            assert binding.action == f"intent({key!r})"

    def test_priority_claims_only_the_editor_consumed_chords(self) -> None:
        # ctrl+u is editor-consumed (deleteToLineStart) below priority and
        # ctrl+c must shadow App's built-in quit; ``left`` is priority so it can
        # intercept ← for the drill-in agents view BEFORE the focused editor —
        # its ``check_action`` gate then forwards it back to the caret unless
        # the prompt is empty with a running sub-agent. Nothing else is priority
        # (it would steal keys from the editor's own pipeline).
        priority = {
            binding.key
            for binding in ConsoleApp.BINDINGS
            if isinstance(binding, Binding) and binding.priority
        }
        assert priority == {"ctrl+c", "ctrl+u", "left"}


# ---------------------------------------------------------------------------
# (2) Pure projection helpers
# ---------------------------------------------------------------------------


class TestProjectSnapshot:
    def test_context_percent_uses_latest_turn_not_cumulative_spend(self) -> None:
        scripted = ScriptedConductor()
        scripted._state = replace(scripted._state, contextTokens=50_000)
        snap = project_snapshot(cast(Any, scripted), None, [], "/work")
        # No model → the fallback 200k window; 50k of it is 25%.
        assert snap.contextUsage is not None
        assert snap.contextUsage.tokens == 50_000
        assert snap.contextUsage.contextWindow == 200_000
        assert snap.contextUsage.percent == 25.0

    def test_phase_maps_onto_the_three_activity_flags(self) -> None:
        scripted = ScriptedConductor()
        for phase, field in (
            ("streaming", "isStreaming"),
            ("condensing", "isCompacting"),
            ("tooling", "isBashRunning"),
        ):
            scripted._state = replace(scripted._state, phase=cast(Any, phase))
            snap = project_snapshot(cast(Any, scripted), None, [], "/work")
            assert getattr(snap, field) is True

    def test_auto_compact_reads_the_preference_and_tolerates_faults(self) -> None:
        scripted = ScriptedConductor()
        off = make_services(_MapSettings({"autoCompact": False}))
        assert project_snapshot(cast(Any, scripted), off, [], ".").autoCompactEnabled is False
        # A read fault (and an absent bundle) keeps the default-on behaviour.
        faulty = make_services(_RaisingSettings())
        assert project_snapshot(cast(Any, scripted), faulty, [], ".").autoCompactEnabled is True
        assert project_snapshot(cast(Any, scripted), None, [], ".").autoCompactEnabled is True

    def test_session_identity_and_pending_count_are_threaded(self) -> None:
        scripted = ScriptedConductor()
        scripted.set_session_name("ridge survey")
        scripted.queue.append(QueuedInput(mode="followUp", text="later"))
        snap = project_snapshot(cast(Any, scripted), None, [], "/work")
        assert snap.sessionId == "sess-test"
        assert snap.sessionName == "ridge survey"
        assert snap.pendingMessageCount == 1
        assert snap.cwd == "/work"

    @pytest.mark.parametrize(
        ("model_id", "want_window"),
        [
            # Curated models AND fallback-catalog models alike must report
            # their REAL per-model window, never a fixed denominator. haiku's
            # real window genuinely IS 200k (it happens to equal the fallback);
            # opus-4-8 is 1M, gpt-5.x its own window, gemini > 1M — proving the
            # denominator tracks the model, not a constant.
            ("claude-haiku-4-5", 200_000),
            ("claude-sonnet-4", 200_000),
            ("claude-opus-4-8", 1_000_000),
            ("gpt-5.2", 400_000),
            ("gpt-4o", 128_000),
            ("gemini-2.5-pro", 1_048_576),
        ],
    )
    def test_context_window_is_the_real_per_model_window(
        self, model_id: str, want_window: int
    ) -> None:
        # End-to-end through the SAME live path the CLI uses: a real conductor
        # over the framework catalog (no injected agent/matcher), so the bound
        # model carries the framework's contextWindow.
        conductor = create_session_conductor(
            SessionConductorOptions(modelId=model_id),
            ConductorDeps(),
        )
        snap = project_snapshot(cast(Any, conductor), None, [], "/work")
        assert snap.contextUsage is not None
        assert snap.contextUsage.contextWindow == want_window

    def test_percent_is_used_over_the_real_window(self) -> None:
        # opus-4-8 has a 1M window; 100k of latest-turn occupancy is 10%, NOT
        # the 50% a 200k fallback denominator would have wrongly reported.
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="claude-opus-4-8"),
            ConductorDeps(),
        )
        conductor._state = replace(conductor._state, contextTokens=100_000)
        snap = project_snapshot(cast(Any, conductor), None, [], "/work")
        assert snap.contextUsage is not None
        assert snap.contextUsage.contextWindow == 1_000_000
        assert snap.contextUsage.tokens == 100_000
        assert snap.contextUsage.percent == 10.0

    def test_by_id_net_recovers_window_when_bound_model_omits_it(self) -> None:
        # A model object that carries no contextWindow (a stub / partial record)
        # must NOT collapse onto the fallback for a real catalog id: the by-id
        # net looks the true window up across the FULL framework catalog.
        class _StubModel:
            def __init__(self, model_id: str) -> None:
                self.id = model_id  # deliberately no contextWindow attribute

        assert _resolve_context_window(_StubModel("claude-haiku-4-5"), "claude-haiku-4-5") == 200_000
        assert _resolve_context_window(_StubModel("claude-opus-4-8"), "claude-opus-4-8") == 1_000_000
        assert _resolve_context_window(_StubModel("gpt-5.2"), "gpt-5.2") == 400_000

    def test_genuinely_unknown_id_falls_back(self) -> None:
        # Only a model id with no catalog entry at all reaches the fallback.
        class _StubModel:
            id = "no-such-model-anywhere-xyz"

        assert (
            _resolve_context_window(_StubModel(), "no-such-model-anywhere-xyz")
            == FALLBACK_CONTEXT_WINDOW
        )
        # A None model (headless / no selection) likewise uses the fallback.
        assert _resolve_context_window(None, "") == FALLBACK_CONTEXT_WINDOW


class TestReadDoubleEscapeAction:
    def test_canonical_and_legacy_values_map_onto_surface_behaviours(self) -> None:
        for raw, want in (
            ("tree", "tree"),
            ("branch", "tree"),
            ("fork", "fork"),
            ("rewind", "fork"),
            ("clear", "clear"),
            ("nonsense", "clear"),
        ):
            services = make_services(_MapSettings({"doubleEscapeAction": raw}))
            assert read_double_escape_action(services) == want

    def test_faults_and_absence_collapse_to_clear(self) -> None:
        assert read_double_escape_action(None) == "clear"
        assert read_double_escape_action(make_services(_RaisingSettings())) == "clear"


class TestReadBranch:
    def test_returns_none_outside_a_repository(self, tmp_path: Path) -> None:
        assert read_branch(str(tmp_path)) is None


class TestFreshRowId:
    def test_ids_are_unique_and_row_prefixed(self) -> None:
        ids = {fresh_row_id(seed) for seed in range(50)}
        assert len(ids) == 50
        assert all(item.startswith("row-") for item in ids)


# ---------------------------------------------------------------------------
# (2b) Tool cards (defect 2): arg summary + clamp + ctrl+o tail — pure
# ---------------------------------------------------------------------------


def _adapter() -> Any:
    return resolve_theme(None).adapter


class TestSummarizeToolArgs:
    def test_absent_and_empty_args_collapse_to_blank(self) -> None:
        assert summarize_tool_args(None) == ""
        assert summarize_tool_args({}) == ""

    def test_args_become_the_88_char_single_line_preview(self) -> None:
        # The TS fallbackSummary: previewText(safeStringify(args), 88).
        assert summarize_tool_args({"path": "."}) == '{ "path": "." }'
        long = summarize_tool_args({"command": "x" * 300})
        # preview_text clamps to max_length - 1 chars plus the "..." marker.
        assert long.endswith("...")
        assert len(long) == 90


class TestToolCardText:
    def test_running_card_is_header_plus_running_marker(self) -> None:
        text = tool_card_text(
            _adapter(),
            name="ls",
            args_summary='{ "path": "." }',
            output="",
            status="running",
            expanded=False,
        ).plain
        assert text.splitlines() == ['[tool ls] { "path": "." }', "  running…"]

    def test_collapsed_card_clamps_to_the_preview_budget_with_the_expand_tail(
        self,
    ) -> None:
        output = "\n".join(f"line-{i}" for i in range(40))
        lines = tool_card_text(
            _adapter(),
            name="ls",
            args_summary="",
            output=output,
            status="success",
            expanded=False,
        ).plain.splitlines()
        assert lines[0] == "[tool ls]"
        body = lines[1:-1]
        assert body == [f"  line-{i}" for i in range(TOOL_CARD_PREVIEW_LINES)]
        hidden = 40 - TOOL_CARD_PREVIEW_LINES
        assert lines[-1] == f"  … (+{hidden} lines, ctrl+o to expand)"

    def test_expanded_card_caps_at_the_expanded_budget_with_a_collapse_tail(
        self,
    ) -> None:
        # Ctrl+O reveals far more than the collapsed preview, but the expanded
        # view is STILL capped (~20) so a long dump can't flood the surface —
        # the overflow stays behind a ``ctrl+o to collapse`` tail.
        output = "\n".join(f"line-{i}" for i in range(40))
        lines = tool_card_text(
            _adapter(),
            name="ls",
            args_summary="",
            output=output,
            status="success",
            expanded=True,
        ).plain.splitlines()
        assert lines[0] == "[tool ls]"
        assert lines[1:-1] == [f"  line-{i}" for i in range(TOOL_CARD_EXPANDED_LINES)]
        hidden = 40 - TOOL_CARD_EXPANDED_LINES
        assert lines[-1] == f"  … (+{hidden} lines, ctrl+o to collapse)"

    def test_expanded_card_within_budget_drops_the_tail(self) -> None:
        # An output that fits inside the expanded budget shows in full, tail-free.
        output = "\n".join(f"line-{i}" for i in range(TOOL_CARD_EXPANDED_LINES))
        lines = tool_card_text(
            _adapter(),
            name="ls",
            args_summary="",
            output=output,
            status="success",
            expanded=True,
        ).plain.splitlines()
        assert lines == [
            "[tool ls]",
            *(f"  line-{i}" for i in range(TOOL_CARD_EXPANDED_LINES)),
        ]

    def test_collapsed_cap_is_a_tight_few_line_preview(self) -> None:
        # The collapsed budget is small (a few lines of context), well under the
        # expanded budget — a >3-line output collapses to the preview + tail.
        assert TOOL_CARD_PREVIEW_LINES == 3
        assert TOOL_CARD_PREVIEW_LINES < TOOL_CARD_EXPANDED_LINES
        output = "\n".join(f"line-{i}" for i in range(10))
        collapsed = tool_card_text(
            _adapter(),
            name="ls",
            args_summary="",
            output=output,
            status="success",
            expanded=False,
        ).plain.splitlines()
        assert collapsed[1:-1] == [f"  line-{i}" for i in range(3)]
        assert collapsed[-1] == "  … (+7 lines, ctrl+o to expand)"
        expanded = tool_card_text(
            _adapter(),
            name="ls",
            args_summary="",
            output=output,
            status="success",
            expanded=True,
        ).plain.splitlines()
        # 10 lines fits the expanded budget: full, tail-free, and <= 20 body rows.
        assert expanded[1:] == [f"  line-{i}" for i in range(10)]
        assert len(expanded[1:]) <= TOOL_CARD_EXPANDED_LINES

    def test_short_output_needs_no_tail(self) -> None:
        lines = tool_card_text(
            _adapter(),
            name="read",
            args_summary="",
            output="only line",
            status="success",
            expanded=False,
        ).plain.splitlines()
        assert lines == ["[tool read]", "  only line"]

    def test_settled_empty_output_shows_the_no_output_marker(self) -> None:
        for status in ("success", "error"):
            lines = tool_card_text(
                _adapter(),
                name="bash",
                args_summary="",
                output="   ",
                status=status,  # type: ignore[arg-type]
                expanded=False,
            ).plain.splitlines()
            assert lines == ["[tool bash]", "  (no output)"]


# ---------------------------------------------------------------------------
# (3) Signal projection over a mounted app (the risk-2 redesign, pinned)
# ---------------------------------------------------------------------------


class TestSignalProjection:
    async def test_streaming_deltas_grow_one_ledger_row_in_parity(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            for delta in SCRIPT_DELTAS:
                scripted.emit(TextSignal(delta=delta))
            await pilot.pause()
            await pilot.pause()

            answers = [row for row in app.console_state.rows if row.kind == "answer"]
            assert len(answers) == 1
            assert answers[0].text == SCRIPT_TEXT
            # The parity check: the ledger row matches what the retained
            # StreamingMarkdown was fed.
            assert app.stream_parity_report() == []
            # The live tail holds exactly one streaming widget.
            assert len(app.query_one("#live-tail", VerticalScroll).children) == 1

    async def test_tool_start_opens_a_fresh_segment_for_later_text(
        self, tmp_path: Path
    ) -> None:
        # The TS regression class: text after a tool call must start a FRESH
        # row (no run-on into the prior narration, no clipped first delta).
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            scripted.emit(TextSignal(delta="Before the tool."))
            scripted.emit(ToolStartSignal(id="t1", name="echo"))
            scripted.emit(TextSignal(delta="After"))
            scripted.emit(TextSignal(delta=" the tool."))
            scripted.emit(ToolEndSignal(id="t1", ok=True))
            await pilot.pause()
            await pilot.pause()

            rows = app.console_state.rows
            answers = [row for row in rows if row.kind == "answer"]
            assert [row.text for row in answers] == ["Before the tool.", "After the tool."]
            tools = [row for row in rows if row.kind == "toolRun"]
            assert len(tools) == 1
            assert tools[0].run_id == "t1"
            assert tools[0].text == "done"  # patched on tool_end
            assert app._tool_executions["t1"].status == "success"
            assert app.stream_parity_report() == []

    async def test_thinking_deltas_are_ledgered_but_unpainted_by_default(
        self, tmp_path: Path
    ) -> None:
        # show_reasoning defaults off: the reason row lands in the ledger
        # (exactly as TS dispatched it) but no live widget paints it.
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            scripted.emit(ThinkingSignal(delta="pondering"))
            await pilot.pause()

            reasons = [row for row in app.console_state.rows if row.kind == "reason"]
            assert [row.text for row in reasons] == ["pondering"]
            assert len(app.query_one("#live-tail", VerticalScroll).children) == 0
            assert app.stream_parity_report() == []

    async def test_turn_end_clears_the_live_tail_and_busy(self, tmp_path: Path) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            scripted.emit(TextSignal(delta="streamed"))
            await pilot.pause()
            assert len(app.query_one("#live-tail", VerticalScroll).children) == 1
            scripted.emit(TurnEndSignal(usage=create_zero_usage()))
            scripted.emit(IdleSignal())
            await pilot.pause()
            await pilot.pause()

            assert app.console_state.busy is False
            assert len(app.query_one("#live-tail", VerticalScroll).children) == 0
            assert app.stream_parity_report() == []

    async def test_fault_surfaces_the_message_and_unbusies(self, tmp_path: Path) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            scripted.emit(
                FaultSignal(fault=conductor_fault("model", "the model fell over"))
            )
            await pilot.pause()

            assert app.console_state.busy is False
            status = app.console_state.status
            assert status is not None
            assert status.kind == "error"
            assert status.text == "the model fell over"

    async def test_compacted_surfaces_the_condense_notice(self, tmp_path: Path) -> None:
        from induscode.conductor import CompactedSignal

        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            scripted.emit(CompactedSignal())
            await pilot.pause()
            status = app.console_state.status
            assert status is not None
            assert status.kind == "info"
            assert status.text == "Conversation condensed."


# ---------------------------------------------------------------------------
# (3b) Tool executions render as clamped cards, not raw dumps (defect 2)
# ---------------------------------------------------------------------------

#: A 40-line tool output — well past the collapsed preview budget.
LONG_TOOL_OUTPUT = "\n".join(f"file-{i}.txt" for i in range(40))


def _seed_tool_turn(scripted: ScriptedConductor) -> None:
    """Append the settled tool-call/result messages the real agent would have
    written before emitting tool_start/tool_end."""
    scripted._messages.append(  # noqa: SLF001 — scripted fixture seam
        AssistantMessage(
            content=(
                TextContent(text="Let me list the files."),
                ToolCall(id="t1", name="ls", arguments={"path": "."}),
            ),
            api="scripted",
            provider="scripted",
            model="claude-x-1",
            usage=create_zero_usage(),
            stopReason="toolUse",
            timestamp=2_000_000,
        )
    )
    scripted._messages.append(  # noqa: SLF001
        ToolResultMessage(
            toolCallId="t1",
            toolName="ls",
            content=(TextContent(text=LONG_TOOL_OUTPUT),),
            isError=False,
            timestamp=2_000_001,
        )
    )


def _tool_card_statics(app: ConsoleApp) -> list[Static]:
    return [
        w
        for w in app.query_one("#live-tail", VerticalScroll).children
        if isinstance(w, Static) and w.has_class("tool-card")
    ]


class TestToolCards:
    async def test_tool_start_mounts_a_running_card_with_the_arg_summary(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            _seed_tool_turn(scripted)
            scripted.emit(ToolStartSignal(id="t1", name="ls"))
            await pilot.pause()

            cards = _tool_card_statics(app)
            assert len(cards) == 1
            text = str(cards[0].render())
            assert text.splitlines() == ['[tool ls] { "path": "." }', "  running…"]
            # The arg summary also reaches the TaskPanel execution state.
            assert app._tool_executions["t1"].argsText == '{ "path": "." }'

    async def test_tool_end_settles_the_card_clamped_with_the_expand_tail(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            _seed_tool_turn(scripted)
            scripted.emit(ToolStartSignal(id="t1", name="ls"))
            scripted.emit(ToolEndSignal(id="t1", ok=True))
            await pilot.pause()
            await pilot.pause()

            (card,) = _tool_card_statics(app)
            lines = str(card.render()).splitlines()
            assert lines[0] == '[tool ls] { "path": "." }'
            # Clamped: the preview budget, then the ctrl+o tail — never the
            # full 40-line dump.
            assert lines[1:-1] == [
                f"  file-{i}.txt" for i in range(TOOL_CARD_PREVIEW_LINES)
            ]
            hidden = 40 - TOOL_CARD_PREVIEW_LINES
            assert lines[-1] == f"  … (+{hidden} lines, ctrl+o to expand)"
            # The real output also reaches the TaskPanel execution state.
            assert app._tool_executions["t1"].outputText == LONG_TOOL_OUTPUT

    async def test_ctrl_o_toggles_the_card_between_expanded_and_collapsed(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            _seed_tool_turn(scripted)
            scripted.emit(ToolStartSignal(id="t1", name="ls"))
            scripted.emit(ToolEndSignal(id="t1", ok=True))
            await pilot.pause()

            app.action_intent("ctrl+o")
            await pilot.pause()
            (card,) = _tool_card_statics(app)
            lines = str(card.render()).splitlines()
            # Expanded: the expanded budget (~20) of the 40-line output is
            # shown, still capped so the dump can't flood the tail, with the
            # collapse hint. The body never exceeds the expanded budget.
            assert lines[0] == '[tool ls] { "path": "." }'
            assert lines[1:-1] == [
                f"  file-{i}.txt" for i in range(TOOL_CARD_EXPANDED_LINES)
            ]
            assert len(lines[1:-1]) <= TOOL_CARD_EXPANDED_LINES
            hidden_expanded = 40 - TOOL_CARD_EXPANDED_LINES
            assert lines[-1] == f"  … (+{hidden_expanded} lines, ctrl+o to collapse)"

            app.action_intent("ctrl+o")
            await pilot.pause()
            (card,) = _tool_card_statics(app)
            lines = str(card.render()).splitlines()
            # Collapsed again: a tight 3-line preview + the expand tail.
            assert lines[1:-1] == [
                f"  file-{i}.txt" for i in range(TOOL_CARD_PREVIEW_LINES)
            ]
            hidden = 40 - TOOL_CARD_PREVIEW_LINES
            assert lines[-1] == f"  … (+{hidden} lines, ctrl+o to expand)"

    async def test_turn_end_drops_the_live_cards_with_the_tail(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            _seed_tool_turn(scripted)
            scripted.emit(ToolStartSignal(id="t1", name="ls"))
            scripted.emit(ToolEndSignal(id="t1", ok=True))
            scripted.emit(TurnEndSignal(usage=create_zero_usage()))
            scripted.emit(IdleSignal())
            await pilot.pause()
            await pilot.pause()

            # The settled MessageList owns the turn now; the live cards are gone.
            assert _tool_card_statics(app) == []
            assert app._tool_cards == {}

    async def test_failed_tool_settles_an_error_card(self, tmp_path: Path) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            scripted.emit(ToolStartSignal(id="t9", name="bash"))
            scripted.emit(ToolEndSignal(id="t9", ok=False))
            await pilot.pause()
            await pilot.pause()

            (card,) = _tool_card_statics(app)
            lines = str(card.render()).splitlines()
            # No seeded messages: no args, no result text — but the card still
            # renders a header + the empty-output marker (never a raw dump).
            assert lines == ["[tool bash]", "  (no output)"]
            assert app._tool_executions["t9"].status == "error"

    async def test_tool_activity_panel_feed_is_gated_off(
        self, tmp_path: Path
    ) -> None:
        """With SHOW_TOOL_ACTIVITY False the live "Tool Activity" rows are never
        fed into the TaskPanel: the bookkeeping dict still tracks the execution
        (the live tail card and drill-in machinery read it / conductor.messages
        ()), but ``_refresh_view`` pushes the panel an EMPTY tool_executions map,
        so the running-tool rows never render. (TS ``SHOW_TOOL_ACTIVITY``.)"""
        from induscode.console.app import SHOW_TOOL_ACTIVITY

        assert SHOW_TOOL_ACTIVITY is False
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            _seed_tool_turn(scripted)
            scripted.emit(ToolStartSignal(id="t1", name="ls"))
            await pilot.pause()

            # The bookkeeping dict still tracks the running execution …
            assert app._tool_executions["t1"].status == "running"
            # … but the TaskPanel was fed an empty activity map (gated off).
            tasks = app.query_one("#tasks", TaskPanel)
            assert tasks.tool_executions == {}


# ---------------------------------------------------------------------------
# (3c) Mouse text-selection is off (defect 1: the screen.py drag assertion)
# ---------------------------------------------------------------------------


def _mouse_kwargs(app: ConsoleApp, x: int, y: int, button: int) -> dict[str, Any]:
    return {
        "widget": app.screen,
        "x": x,
        "y": y,
        "delta_x": 0,
        "delta_y": 0,
        "button": button,
        "shift": False,
        "meta": False,
        "ctrl": False,
        "screen_x": x,
        "screen_y": y,
    }


class TestMouseSelectionDisabled:
    def test_allow_select_is_pinned_off(self) -> None:
        # The Ink console had no mouse text-selection; the app-level gate is
        # what keeps Textual's selection drag (and its
        # `assert isinstance(content_widget.parent, Widget)` crash on a drag
        # resolving to the Screen) permanently unreachable.
        assert ConsoleApp.ALLOW_SELECT is False

    async def test_mouse_drag_over_the_screen_does_not_start_selection_or_crash(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            screen = app.screen
            # The crash sequence from the owner's trace: press at one spot,
            # drag with button 1 held across the screen, release.
            screen._forward_event(MouseDown(**_mouse_kwargs(app, 10, 5, 1)))
            await pilot.pause()
            for x, y in ((12, 6), (20, 9), (40, 20)):
                screen._forward_event(MouseMove(**_mouse_kwargs(app, x, y, 1)))
                await pilot.pause()
            screen._forward_event(MouseUp(**_mouse_kwargs(app, 40, 20, 1)))
            await pilot.pause()

            # The gate held: no selection state was ever opened, and the app
            # survived the drag.
            assert screen._select_state is None
            assert screen._selecting is False
            assert app.is_running


# ---------------------------------------------------------------------------
# (3d) The saffron slash menu (2-column suggestion grid) — defect-5 restyle
# ---------------------------------------------------------------------------


@dataclass
class _FakeSuggestion:
    """A minimal stand-in for the framework ``AutocompleteItem`` carried by a
    ``SuggestionsChanged`` message (only ``label`` / ``description`` are read
    by the grid renderer)."""

    value: str
    label: str
    description: str | None = None


class _FakeSuggestionsChanged:
    """A lightweight ``PromptEditor.SuggestionsChanged`` stand-in: the handler
    only reads ``items`` / ``selected_index`` and calls ``stop()``."""

    def __init__(self, items: list[_FakeSuggestion], selected_index: int) -> None:
        self.items = items
        self.selected_index = selected_index
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


#: The saffron accent (▸ marker) and teal customMessage (command names) the
#: default scheme paints, used to assert the grid carries the right colours.
def _scheme_colour(key: str) -> str:
    text = resolve_theme(None).adapter.color(key, "x")
    # The adapter may carry the colour on the whole-Text ``.style`` (single
    # fragment) or as a span — normalise to the colour either way.
    style = text.spans[0].style if text.spans else text.style
    return style.color.triplet.hex  # type: ignore[union-attr]


class TestSaffronSlashMenu:
    def _styled_with(self, text: Any, hex_colour: str) -> bool:
        return any(
            span.style is not None
            and span.style.color is not None
            and span.style.color.triplet is not None
            and span.style.color.triplet.hex == hex_colour
            for span in text.spans
        )

    async def test_grid_marks_the_selected_row_in_accent_and_names_in_teal(
        self, tmp_path: Path
    ) -> None:
        from induscode.console.app import suggestion_grid

        app, _ = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            items = [
                _FakeSuggestion("/model", "/model", "switch the active model"),
                _FakeSuggestion("/clear", "/clear", "clear the conversation"),
                _FakeSuggestion("/help", "/help", "list the commands"),
            ]
            message = _FakeSuggestionsChanged(items, selected_index=1)
            app.on_prompt_editor_suggestions_changed(cast(Any, message))
            await pilot.pause()

            assert message.stopped is True
            panel = app.query_one("#suggestions", Static)
            assert panel.display is True
            lines = str(panel.render()).splitlines()

            # Three rows, the SELECTED one (index 1) carries the ▸ marker; the
            # unselected rows lead with two pad cells, no marker.
            assert len(lines) == 3
            assert lines[1].startswith("▸ /clear")
            assert "▸" not in lines[0]
            assert "▸" not in lines[2]
            assert lines[0].startswith("  /model")

            # The two-column grid lines the descriptions up under one column.
            assert "switch the active model" in lines[0]
            assert "clear the conversation" in lines[1]

            # The styled source the panel was handed: the ▸ marker is the
            # saffron accent and the command names are the teal customMessage
            # tone (asserted on the Text the renderer produced — the rendered
            # widget flattens styling into a Content object).
            grid = suggestion_grid(app.console_theme.adapter, items, 1)
            assert self._styled_with(grid, _scheme_colour("accent"))
            assert self._styled_with(grid, _scheme_colour("customMessage"))

    async def test_empty_suggestions_hide_the_panel(self, tmp_path: Path) -> None:
        app, _ = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            app.on_prompt_editor_suggestions_changed(
                cast(Any, _FakeSuggestionsChanged([], selected_index=0))
            )
            await pilot.pause()
            assert app.query_one("#suggestions", Static).display is False

    async def test_input_row_carries_the_prompt_marker_and_send_hint(
        self, tmp_path: Path
    ) -> None:
        from induscode.console.app import input_prompt_row

        app, _ = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            hint = app.query_one("#prompt-hint", Static)
            text = str(hint.render())
            # Teal "› " prompt marker pinned left, dim "↵ send" pinned right.
            assert text.startswith("› ")
            assert text.rstrip().endswith("↵ send")
            # The teal prompt marker on the styled source row.
            row = input_prompt_row(app.console_theme.adapter, max(1, app.size.width))
            assert self._styled_with(row, _scheme_colour("customMessage"))

    def test_suggestion_grid_clamps_long_names_and_caps_the_column(self) -> None:
        from induscode.console.app import _NAME_COLUMN_CAP, suggestion_grid

        adapter = resolve_theme(None).adapter
        items = [
            _FakeSuggestion("/x", "/a-deliberately-long-command-name-here", "first"),
            _FakeSuggestion("/y", "/short", "second"),
        ]
        lines = suggestion_grid(adapter, items, 0).plain.splitlines()
        # The over-long name is clamped to the cap with a trailing ellipsis.
        assert "…" in lines[0]
        # Both description columns start at the same offset (aligned grid).
        assert lines[0].index("first") == lines[1].index("second")
        # The name column never exceeds the cap (+2 marker cells, +2 gap).
        assert lines[0].index("first") <= _NAME_COLUMN_CAP + 4


# ---------------------------------------------------------------------------
# (4) Submit routing (the TS submit callback, verbatim order)
# ---------------------------------------------------------------------------


def _command(name: str, outcome: SlashOutcome, **extra: Any) -> SlashCommand:
    async def run(ctx: SlashContext) -> SlashOutcome:
        run.calls.append(ctx.args)  # type: ignore[attr-defined]
        return outcome

    run.calls = []  # type: ignore[attr-defined]
    return SlashCommand(name=name, summary=f"{name} test row", run=run, **extra)


class TestSubmitRouting:
    async def test_plain_prompt_submits_and_ledgers_the_turn(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("hello there")
            await pilot.pause()
            await pilot.pause()

            assert scripted.submitted == ["hello there"]
            prompts = [row for row in app.console_state.rows if row.kind == "prompt"]
            assert [row.text for row in prompts] == ["hello there"]
            assert app.console_state.busy is False  # turn settled

    async def test_bash_escape_runs_the_command_with_a_note_row(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("!echo hi")
            await pilot.pause()

            assert len(scripted.bash_calls) == 1
            command, opts = scripted.bash_calls[0]
            assert command == "echo hi"
            assert opts is not None and opts.excludeFromContext is False
            notes = [row for row in app.console_state.rows if row.kind == "notice"]
            assert [row.text for row in notes] == ["! echo hi"]
            status = app.console_state.status
            assert status is not None
            assert status.kind == "info"
            assert status.text == "Shell exited 0."
            # The shell never became a model turn.
            assert scripted.submitted == []

    async def test_double_bang_excludes_the_output_from_context(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("!!ls -la")
            await pilot.pause()
            command, opts = scripted.bash_calls[0]
            assert command == "ls -la"
            assert opts is not None and opts.excludeFromContext is True

    async def test_bare_bang_is_a_no_op(self, tmp_path: Path) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("!   ")
            await pilot.pause()
            assert scripted.bash_calls == []
            assert scripted.submitted == []

    async def test_matched_slash_command_runs_with_its_args(
        self, tmp_path: Path
    ) -> None:
        ping = _command("ping", Handled(), takes_args=True)
        app, scripted = build_app(commands=(ping,), cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("/ping one two")
            await pilot.pause()
            assert ping.run.calls == ["one two"]  # type: ignore[attr-defined]
            assert scripted.submitted == []  # handled, never a prompt

    async def test_prompt_outcome_chains_into_a_turn(self, tmp_path: Path) -> None:
        expand = _command("expand", Prompt(text="the expanded prompt"))
        app, scripted = build_app(commands=(expand,), cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("/expand")
            await pilot.pause()
            await pilot.pause()
            assert scripted.submitted == ["the expanded prompt"]

    async def test_unknown_slash_token_warns_instead_of_submitting(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("/definitelynotacommand")
            await pilot.pause()
            status = app.console_state.status
            assert status is not None
            assert status.kind == "warning"
            assert status.text == "Unknown command: /definitelynotacommand"
            assert scripted.submitted == []

    async def test_path_shaped_line_is_a_normal_prompt(self, tmp_path: Path) -> None:
        # /usr/local/bin is not hijacked as a command (the TS non-hijack pin).
        app, scripted = build_app(cwd=str(tmp_path))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("/usr/local/bin")
            await pilot.pause()
            await pilot.pause()
            assert scripted.submitted == ["/usr/local/bin"]


# ---------------------------------------------------------------------------
# (5) The repl runner's default mount seam resolves to the real console
# ---------------------------------------------------------------------------


class TestReplRunnerWiring:
    async def test_default_mount_projects_services_and_forwards(
        self, monkeypatch: Any, tmp_path: Path
    ) -> None:
        import importlib

        repl = importlib.import_module("induscode.boot.runners.repl_runner")
        mount_module = importlib.import_module("induscode.console.mount")

        received: dict[str, Any] = {}

        async def fake_mount(
            conductor: Any, services: Any = None, **kwargs: Any
        ) -> int:
            received["conductor"] = conductor
            received["services"] = services
            received["initial_input"] = kwargs.get("initial_input")
            return 0

        monkeypatch.setattr(mount_module, "mount_console", fake_mount)

        scripted = ScriptedConductor()
        settings = _MapSettings({"colourScheme": "midnight"})

        async def start_login(*args: Any, **kwargs: Any) -> Any:  # pragma: no cover
            raise AssertionError("not driven")

        async def open_url(url: str) -> bool:  # pragma: no cover
            return True

        bundle = repl.ReplServices(
            conductor=cast(Any, scripted),
            settings=cast(Any, settings),
            sessions=cast(Any, None),
            list_login_providers=lambda: [],
            start_oauth_login=cast(Any, start_login),
            open_login_url=open_url,
            vault=cast(Any, None),
        )

        code = await repl._default_console_mount(cast(Any, scripted), bundle, "seed turn")

        assert code == 0
        assert received["conductor"] is scripted
        assert received["initial_input"] == "seed turn"
        services = received["services"]
        assert isinstance(services, OverlayServices)
        # Field-for-field projection of the boot bundle.
        assert services.conductor is scripted
        assert services.settings is settings
        assert services.open_login_url is open_url

    def test_seam_default_is_the_real_console_mount(self) -> None:
        import importlib

        repl = importlib.import_module("induscode.boot.runners.repl_runner")
        # set_console_mount(None) restores the console-backed default.
        repl.set_console_mount(None)
        assert repl._console_mount is repl._default_console_mount
