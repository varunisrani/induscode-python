"""Conductor M2 wave-1 — contract + signal-hub + skill-parse behavioral tests.

Ports the pure, framework-independent cases of TS ``conductor.test.ts``: the
framework-event → product-signal projector (8), the immutable state reducer
(4), the typed fault constructor (2), the signal fan-out hub (2), and the
re-derived skill-block parser (3). The submit-queue and fork cases exercise
the wave-2 ``conductor.py`` turn loop and live in its suite.

On top of the direct ports, this file pins the exhaustiveness the TS
compiler enforced with a mapped type: :data:`TRANSLATOR_TABLE` must cover
exactly the ``type`` tags of every framework ``AgentEvent`` union member
(exhaustiveness moved compiler → test, plan rule 1).

Where the TS suite built events as loose ``Record`` casts, these tests
construct the *real* framework event dataclasses
(``indusagi.agent.AgentStartEvent`` …) — verifying the translator against
the live Python event shapes, including the dict-shaped
``MessageUpdateEvent.assistantMessageEvent`` payload (analysis 01 risk-2)
and both dict- and dataclass-shaped ``message`` payloads.
"""

from __future__ import annotations

from dataclasses import replace
from typing import get_args

from indusagi.agent import (
    AgentEndEvent,
    AgentEvent,
    AgentStartEvent,
    MessageEndEvent,
    MessageStartEvent,
    MessageUpdateEvent,
    ToolExecutionEndEvent,
    ToolExecutionStartEvent,
    TurnEndEvent,
    TurnStartEvent,
)
from indusagi.ai import UserMessage, create_zero_usage

from induscode.conductor import (
    TRANSLATOR_TABLE,
    ConductorFault,
    ConductorState,
    FaultAction,
    FaultSignal,
    IdleSignal,
    PhaseAction,
    PromptSignal,
    SessionHead,
    SessionSignal,
    SettledAction,
    SignalHub,
    TextSignal,
    ThinkingSignal,
    ToolEndSignal,
    ToolStartSignal,
    TurnEndSignal,
    UsageAction,
    conductor_fault,
    parse_skill_invocation,
    reduce_state,
    translate_agent_event,
)

# ---------------------------------------------------------------------------
# translate_agent_event
# ---------------------------------------------------------------------------


class TestTranslateAgentEvent:
    def test_projects_a_tool_execution_start_to_one_tool_start_signal(self) -> None:
        out = translate_agent_event(
            ToolExecutionStartEvent(toolCallId="t1", toolName="bash", args=None)
        )
        assert out == [ToolStartSignal(id="t1", name="bash")]

    def test_projects_a_tool_execution_end_to_a_tool_end_with_ok_not_is_error(self) -> None:
        assert translate_agent_event(
            ToolExecutionEndEvent(toolCallId="t1", toolName="bash", result=None, isError=False)
        ) == [ToolEndSignal(id="t1", ok=True)]
        assert translate_agent_event(
            ToolExecutionEndEvent(toolCallId="t2", toolName="bash", result=None, isError=True)
        ) == [ToolEndSignal(id="t2", ok=False)]

    def test_projects_a_streaming_text_delta_to_a_text_signal(self) -> None:
        # The framework forwards assistantMessageEvent as a best-effort dict.
        out = translate_agent_event(
            MessageUpdateEvent(
                message=None,
                assistantMessageEvent={"type": "text_delta", "delta": "hello"},
            )
        )
        assert out == [TextSignal(delta="hello")]

    def test_projects_a_streaming_thinking_delta_to_a_thinking_signal(self) -> None:
        out = translate_agent_event(
            MessageUpdateEvent(
                message=None,
                assistantMessageEvent={"type": "thinking_delta", "delta": "hmm"},
            )
        )
        assert out == [ThinkingSignal(delta="hmm")]

    def test_projects_turn_end_to_a_turn_end_signal_carrying_usage(self) -> None:
        usage = create_zero_usage()
        out = translate_agent_event(
            TurnEndEvent(message={"role": "assistant", "usage": usage}, toolResults=())
        )
        assert out == [TurnEndSignal(usage=usage)]

    def test_maps_loop_bookkeeping_events_to_no_signals(self) -> None:
        bookkeeping: list[AgentEvent] = [
            AgentStartEvent(),
            AgentEndEvent(messages=()),
            TurnStartEvent(),
            MessageStartEvent(message=None),
        ]
        for event in bookkeeping:
            assert translate_agent_event(event) == []
        # A message_end with no settled message carries nothing product-visible.
        assert translate_agent_event(MessageEndEvent(message=None)) == []

    def test_projects_a_user_message_end_to_a_prompt_signal(self) -> None:
        assert translate_agent_event(
            MessageEndEvent(message={"role": "user", "content": "hi there"})
        ) == [PromptSignal(text="hi there")]
        # Block-array content is flattened to its text; non-text blocks
        # contribute nothing.
        assert translate_agent_event(
            MessageEndEvent(
                message={
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "a"},
                        {"type": "image"},
                        {"type": "text", "text": "b"},
                    ],
                }
            )
        ) == [PromptSignal(text="ab")]
        # The live loop settles a frozen dataclass message — the attribute
        # read path must project identically to the dict path.
        assert translate_agent_event(
            MessageEndEvent(message=UserMessage(content="hi there", timestamp=0))
        ) == [PromptSignal(text="hi there")]

    def test_projects_an_errored_assistant_message_end_to_a_model_fault(self) -> None:
        assert translate_agent_event(
            MessageEndEvent(message={"role": "assistant", "errorMessage": "boom"})
        ) == [FaultSignal(fault=conductor_fault("model", "boom"))]

    def test_translator_table_covers_exactly_the_framework_event_tags(self) -> None:
        # TS enforced this with a mapped type at compile time; the Python
        # port asserts the same exhaustiveness here (plan rule 1).
        expected = {variant.type for variant in get_args(AgentEvent)}
        assert len(expected) == 10
        assert set(TRANSLATOR_TABLE) == expected


# ---------------------------------------------------------------------------
# reduce_state
# ---------------------------------------------------------------------------


def _base_state() -> ConductorState:
    return ConductorState(
        phase="idle",
        head=SessionHead(sessionId="s1", leaf=None),
        usage=create_zero_usage(),
        contextTokens=0,
        modelId="mock/m",
    )


class TestReduceState:
    def test_returns_a_fresh_object_and_never_mutates_the_input(self) -> None:
        base = _base_state()
        next_state = reduce_state(base, PhaseAction(phase="streaming"))
        assert next_state.phase == "streaming"
        assert base.phase == "idle"  # unchanged
        assert next_state is not base

    def test_records_a_fault_and_flips_to_faulted(self) -> None:
        base = _base_state()
        fault = conductor_fault("model", "boom")
        next_state = reduce_state(base, FaultAction(fault=fault))
        assert next_state.phase == "faulted"
        assert next_state.fault == fault

    def test_settled_clears_a_prior_fault_and_returns_to_idle(self) -> None:
        base = _base_state()
        faulted = reduce_state(base, FaultAction(fault=conductor_fault("tool", "x")))
        settled = reduce_state(faulted, SettledAction())
        assert settled.phase == "idle"
        assert settled.fault is None

    def test_usage_action_records_the_latest_turns_context_tokens(self) -> None:
        base = _base_state()
        after1 = reduce_state(
            base,
            UsageAction(
                usage=replace(create_zero_usage(), input=100, totalTokens=150),
                contextTokens=150,
            ),
        )
        assert after1.contextTokens == 150

        after2 = reduce_state(
            after1,
            UsageAction(
                usage=replace(create_zero_usage(), input=300, totalTokens=400),
                contextTokens=250,
            ),
        )
        # Context occupancy reflects the latest turn (250), NOT 150 + 250 —
        # while the cumulative usage total keeps growing (400). This is the
        # ctx:% fix.
        assert after2.contextTokens == 250
        assert after2.usage.totalTokens == 400


# ---------------------------------------------------------------------------
# conductor_fault
# ---------------------------------------------------------------------------


class TestConductorFault:
    def test_mints_a_typed_fault_with_no_cause_when_absent(self) -> None:
        fault = conductor_fault("aborted", "cancelled")
        assert fault == ConductorFault(kind="aborted", message="cancelled")
        assert fault.cause is None

    def test_includes_cause_when_provided(self) -> None:
        cause = RuntimeError("inner")
        fault = conductor_fault("model", "failed", cause)
        assert fault == ConductorFault(kind="model", message="failed", cause=cause)
        assert fault.cause is cause


# ---------------------------------------------------------------------------
# SignalHub
# ---------------------------------------------------------------------------


class TestSignalHub:
    def test_fans_signals_to_subscribers_in_order_and_supports_unsubscribe(self) -> None:
        hub = SignalHub()
        seen: list[SessionSignal] = []
        off = hub.subscribe(seen.append)
        hub.emit(TextSignal(delta="a"))
        hub.emit(IdleSignal())
        assert seen == [TextSignal(delta="a"), IdleSignal()]
        off()
        hub.emit(TextSignal(delta="b"))
        assert len(seen) == 2  # no delivery after unsubscribe
        assert hub.size == 0

    def test_isolates_a_throwing_handler_so_others_still_receive(self) -> None:
        errs: list[Exception] = []
        hub = SignalHub(on_handler_error=lambda error, _signal: errs.append(error))
        got: list[str] = []

        def bad(_signal: SessionSignal) -> None:
            raise RuntimeError("bad")

        def good(signal: SessionSignal) -> None:
            if isinstance(signal, TextSignal):
                got.append(signal.delta)

        hub.subscribe(bad)
        hub.subscribe(good)
        hub.emit(TextSignal(delta="z"))
        assert got == ["z"]
        assert len(errs) == 1


# ---------------------------------------------------------------------------
# parse_skill_invocation
# ---------------------------------------------------------------------------


class TestParseSkillInvocation:
    def test_parses_a_leading_skill_block_into_name_args_body(self) -> None:
        out = parse_skill_invocation(
            '<skill name="commit-helper" location="/p/SKILL.md">\ntidy the diff\n</skill>'
        )
        assert out is not None
        assert out.name == "commit-helper"
        assert out.args["location"] == "/p/SKILL.md"
        assert out.body == "tidy the diff"

    def test_returns_none_for_ordinary_text(self) -> None:
        assert parse_skill_invocation("just a normal prompt") is None

    def test_returns_none_for_a_skill_block_missing_a_name(self) -> None:
        assert parse_skill_invocation('<skill location="/p">body</skill>') is None
