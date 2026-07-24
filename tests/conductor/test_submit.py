"""Conductor ``submit()``/``resume()`` BEHAVIORAL tests (M2 wave 2) — the
full port of TS ``src/conductor/submit.test.ts`` (all 11 cases).

These exercise the live turn loop of :func:`create_session_conductor`
end-to-end, but with zero network and zero disk. Everything heavy is
injected:

- a scripted fake ``AgentLike`` (:class:`ScriptedAgent`) whose ``prompt()``
  drives a pre-recorded sequence of framework ``AgentEvent`` dataclasses
  through the conductor's stored subscriber and mutates its own
  ``state.messages`` (so the persist tail has nodes to commit);
- an in-memory ``TranscriptStore`` (default :func:`memory_backend`, no disk);
- a fresh ``SignalHub``;
- a ``ModelMatcher`` over a ``ModelCatalog`` built from a stub
  ``CatalogSource`` so ``options.modelId`` resolves;
- ``deps.sleep`` stubbed to a (counted) no-op so retry backoff never
  actually waits.

The four behaviors covered (per the TS Phase 2 plan):

1. multi-turn tool loop — ordered text/tool_start/tool_end/turn_end signals,
   settled ``idle`` state with accumulated usage, persisted transcript nodes
   (+ ``new_session`` and manual ``condense`` with ``force=True``).
2. fault + retry — transient streaming error auto-retries then settles; a
   hard model fault lands ``faulted`` with a typed ``ConductorFault`` and a
   ``fault`` signal; a streaming ``error`` sub-event dispatches a model
   fault without a raise.
3. branch / resume — a second conductor over the same store resumes the
   session and reconstructs the persisted branch (head/leaf); an unknown id
   faults with ``persistence``.
4. compaction — autoCompact + a tiny compactAt + a scripted condense fn fire
   a ``compacted`` signal and invoke condense; no fire below the threshold or
   when autoCompact is off.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from indusagi.agent import (
    AgentEvent,
    MessageUpdateEvent,
    ToolExecutionEndEvent,
    ToolExecutionStartEvent,
    TurnEndEvent,
)
from indusagi.ai import (
    AssistantMessage,
    TextContent,
    ToolResultMessage,
    Usage,
    UsageCost,
    UserMessage,
)

from induscode.conductor import (
    AgentMessage,
    AgentTool,
    CatalogSource,
    ConductorDeps,
    ModelCatalog,
    ModelMatcher,
    SessionConductorOptions,
    SessionSignal,
    SignalHub,
    TranscriptStore,
    create_session_conductor,
    memory_backend,
)

# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


def usage(input: int, output: int) -> Usage:
    """Build a minimal but structurally-complete framework ``Usage``."""
    return Usage(
        input=input,
        output=output,
        cacheRead=0,
        cacheWrite=0,
        totalTokens=input + output,
        cost=UsageCost(input=0, output=0, cacheRead=0, cacheWrite=0, total=0),
    )


def fake_model(id: str, provider: str = "mock") -> dict[str, Any]:
    """A throwaway framework ``Model`` record. Only the fields the catalog
    gate + the conductor touch need to be present; the rest are filled with
    inert defaults (the TS test cast a plain object the same way)."""
    return {
        "id": id,
        "name": id,
        "api": "anthropic-messages",
        "provider": provider,
        "baseUrl": "https://mock.invalid",
        "reasoning": False,
        "input": ["text"],
        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
        "contextWindow": 200_000,
        "maxTokens": 8192,
    }


def stub_catalog_source() -> CatalogSource:
    """A stub ``CatalogSource`` exposing a single provider/model so a
    ``ModelMatcher`` over it resolves ``options.modelId`` (here
    ``"mock/m"``)."""
    model = fake_model("m")
    return CatalogSource(
        providers=lambda: ["mock"],
        models=lambda provider: [model] if provider == "mock" else [],
    )


def stub_matcher() -> ModelMatcher:
    """A matcher over the stub catalog — passed to the conductor as
    ``deps.matcher``."""
    return ModelMatcher(ModelCatalog(stub_catalog_source()))


def assistant_message(text: str, u: Usage) -> AgentMessage:
    """A framework assistant ``AgentMessage`` carrying the given usage."""
    return AssistantMessage(
        content=(TextContent(text=text),),
        api="anthropic-messages",
        provider="mock",
        model="m",
        usage=u,
        stopReason="stop",
        timestamp=int(time.time() * 1000),
    )


def user_message(text: str) -> AgentMessage:
    """A framework user ``AgentMessage``."""
    return UserMessage(content=text, timestamp=int(time.time() * 1000))


def tool_result_message(tool_call_id: str, tool_name: str) -> AgentMessage:
    """A framework toolResult ``AgentMessage``."""
    return ToolResultMessage(
        toolCallId=tool_call_id,
        toolName=tool_name,
        content=(TextContent(text="ok"),),
        isError=False,
        timestamp=int(time.time() * 1000),
    )


# One scripted step in a fake turn: either a framework event to dispatch to
# the conductor's subscriber, a message to append to the agent's own
# ``state.messages``, or a raise to simulate a streaming/transport fault from
# ``prompt()`` (the TS ``Step`` union).


@dataclass(frozen=True)
class Emit:
    event: AgentEvent


@dataclass(frozen=True)
class Append:
    message: AgentMessage


@dataclass(frozen=True)
class Throw:
    error: BaseException


Step = Emit | Append | Throw


class ScriptedAgent:
    """A scripted fake ``AgentLike``. Each ``prompt()`` consumes the next
    scripted turn: it appends the turn's messages to its mutable
    ``state.messages`` and pushes the turn's events through whatever
    subscriber the conductor registered. A :class:`Throw` step makes
    ``prompt()`` raise (the transport/streaming-fault path)."""

    def __init__(
        self, turns: list[list[Step]], model: Any | None = None
    ) -> None:
        self._turns = turns
        self._turn_index = 0
        self._model = model if model is not None else fake_model("m")
        self._messages: list[AgentMessage] = []
        self._subscriber: Any = None
        #: Tools last set via :meth:`set_tools` — observable for assertions.
        self.tools: list[AgentTool] = []
        #: System prompt last set — observable for assertions.
        self.system_prompt = ""
        #: How many times :meth:`abort` was called.
        self.aborts = 0

    def subscribe(self, fn: Any) -> Any:
        self._subscriber = fn

        def unsubscribe() -> None:
            if self._subscriber is fn:
                self._subscriber = None

        return unsubscribe

    async def prompt(self, _input: str) -> None:
        steps = self._turns[self._turn_index] if self._turn_index < len(self._turns) else []
        self._turn_index += 1
        for step in steps:
            if isinstance(step, Throw):
                raise step.error
            if isinstance(step, Append):
                self._messages.append(step.message)
                continue
            if self._subscriber is not None:
                self._subscriber(step.event)

    def abort(self) -> None:
        self.aborts += 1

    @property
    def state(self) -> Any:
        return SimpleNamespace(
            messages=self._messages, model=self._model, isStreaming=False
        )

    def replace_messages(self, messages: Any) -> None:
        self._messages[:] = list(messages)

    def set_model(self, _model: Any) -> None:
        pass  # no-op for the scripted fake

    def set_system_prompt(self, prompt: str) -> None:
        self.system_prompt = prompt

    def set_tools(self, tools: Any) -> None:
        self.tools = list(tools)


def record_signals(conductor: Any) -> list[SessionSignal]:
    """Collect every signal a conductor emits, in order, for later
    assertions."""
    seen: list[SessionSignal] = []
    conductor.subscribe(seen.append)
    return seen


def kinds(signals: list[SessionSignal]) -> list[str]:
    """The ``kind``s of a recorded signal list, in order."""
    return [s.kind for s in signals]


async def no_sleep(_ms: float) -> None:
    """The injected no-wait sleep."""


# ---------------------------------------------------------------------------
# 1. MULTI-TURN TOOL LOOP
# ---------------------------------------------------------------------------


class TestSubmitMultiTurnToolLoop:
    async def test_projects_signals_in_order_settles_idle_accumulates_usage_persists_nodes(
        self,
    ) -> None:
        turn_usage = usage(10, 5)
        # The scripted turn: append a user + assistant + toolResult message
        # (so the tail has nodes to persist), and stream the matching
        # framework events.
        agent = ScriptedAgent(
            [
                [
                    Append(user_message("do X")),
                    Emit(
                        MessageUpdateEvent(
                            message=None,
                            assistantMessageEvent={"type": "text_delta", "delta": "working "},
                        )
                    ),
                    Emit(ToolExecutionStartEvent(toolCallId="t1", toolName="bash", args={})),
                    Append(assistant_message("working ", turn_usage)),
                    Emit(
                        ToolExecutionEndEvent(
                            toolCallId="t1", toolName="bash", result={}, isError=False
                        )
                    ),
                    Append(tool_result_message("t1", "bash")),
                    Emit(
                        TurnEndEvent(
                            message=assistant_message("done", turn_usage), toolResults=()
                        )
                    ),
                ]
            ]
        )

        store = TranscriptStore("sess-1", backend=memory_backend())
        hub = SignalHub()

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent, store=store, hub=hub, matcher=stub_matcher(), sleep=no_sleep
            ),
        )

        signals = record_signals(conductor)
        state = await conductor.submit("do X")

        # The product signals appear in the expected order. Tool tracking is
        # keyed off the raw events; the projector emits text -> tool_start ->
        # tool_end -> turn_end, then persistence emits `persisted` per node,
        # then `idle`.
        k = kinds(signals)
        text_at = k.index("text")
        tool_start_at = k.index("tool_start")
        tool_end_at = k.index("tool_end")
        turn_end_at = k.index("turn_end")
        assert text_at >= 0
        assert tool_start_at > text_at
        assert tool_end_at > tool_start_at
        assert turn_end_at > tool_end_at

        # Settled cleanly.
        assert state.phase == "idle"
        assert state.fault is None
        assert k[-1] == "idle"

        # Usage accumulated from the turn_end signal.
        assert state.usage.input == turn_usage.input
        assert state.usage.output == turn_usage.output
        assert state.usage.totalTokens == turn_usage.totalTokens

        # The tail (user + assistant + toolResult = 3) was persisted to the
        # store.
        persisted = [s for s in signals if s.kind == "persisted"]
        assert len(persisted) == 3
        assert store.size == 3

        # State head advanced to the store's leaf.
        assert state.head.leaf == store.head.leaf
        assert state.head.leaf is not None

    async def test_accumulates_usage_across_two_submit_turns(self) -> None:
        u1 = usage(10, 5)
        u2 = usage(7, 3)
        agent = ScriptedAgent(
            [
                [
                    Append(user_message("turn 1")),
                    Append(assistant_message("a1", u1)),
                    Emit(TurnEndEvent(message=assistant_message("a1", u1), toolResults=())),
                ],
                [
                    Append(user_message("turn 2")),
                    Append(assistant_message("a2", u2)),
                    Emit(TurnEndEvent(message=assistant_message("a2", u2), toolResults=())),
                ],
            ]
        )

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent,
                store=TranscriptStore("sess-2"),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
            ),
        )

        await conductor.submit("turn 1")
        state = await conductor.submit("turn 2")

        assert state.phase == "idle"
        assert state.usage.input == u1.input + u2.input
        assert state.usage.output == u1.output + u2.output
        assert state.usage.totalTokens == u1.totalTokens + u2.totalTokens

    async def test_new_session_clears_the_conversation_and_opens_a_fresh_session_id(
        self,
    ) -> None:
        u = usage(10, 5)
        agent = ScriptedAgent(
            [
                [
                    Append(user_message("turn 1")),
                    Append(assistant_message("a1", u)),
                    Emit(TurnEndEvent(message=assistant_message("a1", u), toolResults=())),
                ]
            ]
        )
        store = TranscriptStore("sess-old", backend=memory_backend())
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent, store=store, hub=SignalHub(), matcher=stub_matcher(), sleep=no_sleep
            ),
        )

        await conductor.submit("turn 1")
        # The turn populated the conversation, the store, and the usage tally.
        assert len(conductor.messages()) > 0
        assert store.size > 0
        assert conductor.snapshot().usage.totalTokens == u.totalTokens
        old_session_id = store.session_id

        signals = record_signals(conductor)
        await conductor.new_session()

        # Conversation dropped, a brand-new (different) session id opened,
        # usage zeroed, head rewound, and settled idle — with an idle pulse so
        # a subscribed UI re-renders the now-empty view.
        assert list(conductor.messages()) == []
        assert store.size == 0
        assert store.session_id != old_session_id
        assert conductor.snapshot().phase == "idle"
        assert conductor.snapshot().usage.totalTokens == 0
        assert conductor.snapshot().head.leaf is None
        assert "idle" in kinds(signals)

    async def test_condense_forces_compaction_and_rebinds_the_agent_to_the_shorter_branch(
        self,
    ) -> None:
        u = usage(3, 2)
        agent = ScriptedAgent(
            [
                [
                    Append(user_message("turn 1")),
                    Append(assistant_message("a1", u)),
                    Emit(TurnEndEvent(message=assistant_message("a1", u), toolResults=())),
                ]
            ]
        )
        received_force: bool | None = None

        # A condense hook that drops the head — records the force flag the
        # manual path passes and shrinks the branch so the conductor rebinds.
        def condense(messages: Any, force: bool = False) -> Any:
            nonlocal received_force
            received_force = force
            return messages[1:]

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent,
                store=TranscriptStore("sess-cmp", backend=memory_backend()),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
                condense=condense,
            ),
        )

        await conductor.submit("turn 1")
        before = len(conductor.messages())
        signals = record_signals(conductor)
        await conductor.condense()

        assert received_force is True  # manual /compact forces aggressive compaction
        assert len(conductor.messages()) < before  # rebound to the shorter list
        assert "compacted" in kinds(signals)


# ---------------------------------------------------------------------------
# 2. FAULT + RETRY
# ---------------------------------------------------------------------------


class TestSubmitFaultAndRetry:
    async def test_auto_retries_a_transient_model_fault_then_settles_cleanly(self) -> None:
        u = usage(4, 2)
        sleeps = 0
        # First prompt raises a transient (retryable) error; second succeeds.
        agent = ScriptedAgent(
            [
                [Throw(Exception("503 service unavailable"))],
                [
                    Append(user_message("retry me")),
                    Append(assistant_message("recovered", u)),
                    Emit(
                        TurnEndEvent(
                            message=assistant_message("recovered", u), toolResults=()
                        )
                    ),
                ],
            ]
        )

        async def counted_sleep(_ms: float) -> None:
            nonlocal sleeps
            sleeps += 1

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent,
                store=TranscriptStore("sess-retry"),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=counted_sleep,
            ),
        )

        signals = record_signals(conductor)
        state = await conductor.submit("retry me")

        # Backoff slept once (one retry) without actually waiting.
        assert sleeps == 1
        # A transient fault signal was emitted for the retry, but the turn
        # settled.
        faults = [s for s in signals if s.kind == "fault"]
        assert len(faults) == 1
        assert faults[0].fault.kind == "model"
        assert state.phase == "idle"
        assert state.fault is None
        assert state.usage.totalTokens == u.totalTokens

    async def test_lands_faulted_with_a_typed_conductor_fault_on_a_hard_model_fault(
        self,
    ) -> None:
        # A non-transient raise: not classified as retryable, so it surfaces a
        # terminal `model` fault and the turn stays faulted.
        agent = ScriptedAgent([[Throw(Exception("invalid request: bad schema"))]])

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent,
                store=TranscriptStore("sess-hard"),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
            ),
        )

        signals = record_signals(conductor)
        state = await conductor.submit("boom")

        assert state.phase == "faulted"
        assert state.fault is not None
        assert state.fault.kind == "model"

        fault_signals = [s for s in signals if s.kind == "fault"]
        assert len(fault_signals) == 1
        assert fault_signals[0].fault.kind == "model"
        # Faulted turns do not persist a partial tail.
        assert not any(s.kind == "persisted" for s in signals)

    async def test_surfaces_a_streaming_error_sub_event_as_a_model_fault_on_the_signal_stream(
        self,
    ) -> None:
        # The framework can carry a fault as a streaming `error` event (no
        # raise). The translator mints a `model` fault; the conductor
        # dispatches it.
        agent = ScriptedAgent(
            [
                [
                    Emit(
                        MessageUpdateEvent(
                            message=None,
                            assistantMessageEvent={
                                "type": "error",
                                "error": {"errorMessage": "stream blew up"},
                            },
                        )
                    )
                ]
            ]
        )

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent,
                store=TranscriptStore("sess-stream"),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
            ),
        )

        signals = record_signals(conductor)
        state = await conductor.submit("go")

        assert state.phase == "faulted"
        assert state.fault is not None
        assert state.fault.kind == "model"
        fault_signals = [s for s in signals if s.kind == "fault"]
        assert len(fault_signals) == 1
        assert fault_signals[0].fault.message == "stream blew up"


# ---------------------------------------------------------------------------
# 3. BRANCH / RESUME
# ---------------------------------------------------------------------------


class TestResumeRestoresAPersistedBranch:
    async def test_a_second_conductor_over_the_same_store_reconstructs_the_head_leaf_and_path(
        self,
    ) -> None:
        u = usage(3, 1)
        # A shared backend so the persisted NDJSON survives across stores.
        backend = memory_backend()
        session_id = "sess-resume"

        agent1 = ScriptedAgent(
            [
                [
                    Append(user_message("first turn")),
                    Append(assistant_message("first reply", u)),
                    Emit(
                        TurnEndEvent(
                            message=assistant_message("first reply", u), toolResults=()
                        )
                    ),
                ]
            ]
        )
        store1 = TranscriptStore(session_id, backend=backend)
        conductor1 = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent1, store=store1, hub=SignalHub(), matcher=stub_matcher(), sleep=no_sleep
            ),
        )

        write_state = await conductor1.submit("first turn")
        assert store1.size == 2
        assert write_state.head.leaf is not None
        expected_path = [e.id for e in store1.path_to()]

        # A fresh agent + a fresh store over the SAME backend; resume
        # rehydrates it.
        agent2 = ScriptedAgent([])
        store2 = TranscriptStore(session_id, backend=backend)
        conductor2 = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent2, store=store2, hub=SignalHub(), matcher=stub_matcher(), sleep=no_sleep
            ),
        )

        await conductor2.resume(session_id)
        resumed = conductor2.snapshot()

        assert resumed.phase == "idle"
        assert resumed.head.sessionId == session_id
        assert resumed.head.leaf == write_state.head.leaf

        # The restored branch path matches the original, and the agent was
        # rehydrated with the branch messages (head/leaf reconstructed).
        assert [e.id for e in store2.path_to()] == expected_path
        assert len(agent2.state.messages) == 2

    async def test_faults_with_a_persistence_fault_when_resuming_an_unknown_session(
        self,
    ) -> None:
        agent = ScriptedAgent([])
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=agent,
                store=TranscriptStore("present", backend=memory_backend()),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
            ),
        )

        signals = record_signals(conductor)
        await conductor.resume("does-not-exist")
        state = conductor.snapshot()

        assert state.phase == "faulted"
        assert state.fault is not None
        assert state.fault.kind == "persistence"
        assert any(s.kind == "fault" for s in signals)


# ---------------------------------------------------------------------------
# 4. COMPACTION
# ---------------------------------------------------------------------------


class TestSubmitAutoCompaction:
    async def test_fires_a_compacted_signal_and_invokes_the_scripted_condense_fn_past_threshold(
        self,
    ) -> None:
        u = usage(1, 1)
        # compactAt = 2: after one turn appends 2 nodes (user + assistant),
        # the branch length reaches the threshold and condense fires.
        agent = ScriptedAgent(
            [
                [
                    Append(user_message("grow")),
                    Append(assistant_message("a", u)),
                    Emit(TurnEndEvent(message=assistant_message("a", u), toolResults=())),
                ]
            ]
        )

        condense_calls = 0
        saw_at_least = 0

        def condense(messages: Any, force: bool = False) -> Any:
            nonlocal condense_calls, saw_at_least
            condense_calls += 1
            saw_at_least = len(messages)
            # Shrink: drop the first message so the agent context is rebound.
            return messages[1:]

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=True),
            ConductorDeps(
                agent=agent,
                store=TranscriptStore("sess-compact"),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
                compactAt=2,
                condense=condense,
            ),
        )

        signals = record_signals(conductor)
        state = await conductor.submit("grow")

        assert condense_calls == 1
        assert saw_at_least >= 2
        assert any(s.kind == "compacted" for s in signals)
        # After a shrinking condense, the agent's context was rebound (1
        # message left).
        assert len(agent.state.messages) == 1
        # The turn still settles to idle (condense did not fault).
        assert state.phase == "idle"

    async def test_does_not_compact_below_the_threshold_or_when_auto_compact_is_off(
        self,
    ) -> None:
        u = usage(1, 1)

        # Below threshold: compactAt large.
        below_agent = ScriptedAgent(
            [
                [
                    Append(user_message("x")),
                    Append(assistant_message("y", u)),
                    Emit(TurnEndEvent(message=assistant_message("y", u), toolResults=())),
                ]
            ]
        )
        below_condense = 0

        def below_hook(messages: Any, force: bool = False) -> Any:
            nonlocal below_condense
            below_condense += 1
            return messages

        below = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=True),
            ConductorDeps(
                agent=below_agent,
                store=TranscriptStore("sess-below"),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
                compactAt=1000,
                condense=below_hook,
            ),
        )
        below_signals = record_signals(below)
        await below.submit("x")
        assert below_condense == 0
        assert not any(s.kind == "compacted" for s in below_signals)

        # autoCompact off: even past the threshold, no condense.
        off_agent = ScriptedAgent(
            [
                [
                    Append(user_message("x")),
                    Append(assistant_message("y", u)),
                    Emit(TurnEndEvent(message=assistant_message("y", u), toolResults=())),
                ]
            ]
        )
        off_condense = 0

        def off_hook(messages: Any, force: bool = False) -> Any:
            nonlocal off_condense
            off_condense += 1
            return messages

        off = create_session_conductor(
            SessionConductorOptions(modelId="mock/m", autoCompact=False),
            ConductorDeps(
                agent=off_agent,
                store=TranscriptStore("sess-off"),
                hub=SignalHub(),
                matcher=stub_matcher(),
                sleep=no_sleep,
                compactAt=1,
                condense=off_hook,
            ),
        )
        off_signals = record_signals(off)
        await off.submit("x")
        assert off_condense == 0
        assert not any(s.kind == "compacted" for s in off_signals)
