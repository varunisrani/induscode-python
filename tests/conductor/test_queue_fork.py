"""Conductor queue + fork behavioral tests (M2 wave 2).

Port of the ``submit queue`` (3 cases) and ``fork`` (1 case) describes from
the TS ``src/conductor/conductor.test.ts``. Everything is hermetic: a
scripted ``AgentLike`` fake, an in-memory ``TranscriptStore``, no network and
no disk.

Port note (the one deliberate adaptation): the TS test fired
``conductor.submit("second")`` synchronously while the first turn was still
in flight — in TS an async function body runs synchronously up to its first
``await``, so the busy flag was already set. A Python coroutine does not
start until scheduled, so the fake agent's ``prompt`` yields once
(``await asyncio.sleep(0)``) and the test schedules the first submit as a
task, then yields, before submitting the second input. Behavior under test —
enqueue-while-busy, drain-in-order — is identical.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from indusagi.ai import AssistantMessage, TextContent, UserMessage, create_zero_usage

from induscode.conductor import (
    ConductorDeps,
    SessionConductorOptions,
    TranscriptStore,
    create_session_conductor,
)

# ---------------------------------------------------------------------------
# Test double
# ---------------------------------------------------------------------------


class FakeAgent:
    """A scripted ``AgentLike``: each ``prompt`` appends a user message then a
    stub assistant message, recording the prompt text in :attr:`prompts`. No
    network, no streaming — just enough surface for the conductor's turn loop
    to settle (TS ``fakeAgent()``)."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self._messages: list[Any] = []
        self._subscriber: Any = None

    def subscribe(self, fn: Any) -> Any:
        self._subscriber = fn

        def unsubscribe() -> None:
            if self._subscriber is fn:
                self._subscriber = None

        return unsubscribe

    async def prompt(self, input: str) -> None:
        # Yield once so a concurrently scheduled submit() observes the busy
        # flag mid-turn (see the module docstring's port note).
        await asyncio.sleep(0)
        self.prompts.append(input)
        self._messages.append(UserMessage(content=input, timestamp=0))
        self._messages.append(
            AssistantMessage(
                content=(TextContent(text=f"ack:{input}"),),
                api="anthropic-messages",
                provider="mock",
                model="m",
                usage=create_zero_usage(),
                stopReason="stop",
                timestamp=0,
            )
        )

    def abort(self) -> None:
        pass

    @property
    def state(self) -> Any:
        return SimpleNamespace(messages=self._messages, model=None, isStreaming=False)

    def replace_messages(self, messages: Any) -> None:
        self._messages[:] = list(messages)

    def set_model(self, model: Any) -> None:
        pass

    def set_system_prompt(self, prompt: str) -> None:
        pass

    def set_tools(self, tools: Any) -> None:
        pass


# ---------------------------------------------------------------------------
# submit queue
# ---------------------------------------------------------------------------


class TestSubmitQueue:
    async def test_enqueues_input_submitted_while_busy_and_drains_after_the_active_turn(
        self,
    ) -> None:
        agent = FakeAgent()
        store = TranscriptStore("queue-sess")
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m"),
            ConductorDeps(agent=agent, store=store),
        )

        # Submit a second input while the first turn is still in flight.
        first = asyncio.ensure_future(conductor.submit("first"))
        await asyncio.sleep(0)  # let the first turn start and set the busy flag
        assert conductor.is_busy()
        await conductor.submit("second")  # busy → enqueued, resolves immediately
        await first

        # Both ran, in order, each as its own prompt; the queue is empty again.
        assert agent.prompts == ["first", "second"]
        assert conductor.pending_count() == 0

    async def test_reports_restores_and_clears_pending_inputs(self) -> None:
        agent = FakeAgent()
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m"), ConductorDeps(agent=agent)
        )

        conductor.enqueue("a")
        conductor.enqueue("b", "steer")
        assert conductor.pending_count() == 2
        assert [q.text for q in conductor.pending_inputs()] == ["a", "b"]

        assert conductor.dequeue_last() == "b"
        assert conductor.pending_count() == 1

        conductor.clear_queue()
        assert conductor.pending_count() == 0

    def test_emits_a_queue_signal_when_the_pending_queue_changes(self) -> None:
        agent = FakeAgent()
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m"), ConductorDeps(agent=agent)
        )
        counts: list[int] = []

        def on_signal(signal: Any) -> None:
            if signal.kind == "queue":
                counts.append(signal.count)

        conductor.subscribe(on_signal)
        conductor.enqueue("x")
        conductor.enqueue("y")
        conductor.dequeue_last()
        conductor.clear_queue()
        assert counts == [1, 2, 1, 0]


# ---------------------------------------------------------------------------
# fork
# ---------------------------------------------------------------------------


class TestFork:
    async def test_branches_from_a_prior_node_and_rebinds_the_agent_to_that_path(
        self,
    ) -> None:
        agent = FakeAgent()
        store = TranscriptStore("fork-sess")
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="mock/m"),
            ConductorDeps(agent=agent, store=store),
        )

        await conductor.submit("one")
        after_first = store.head.leaf
        assert after_first is not None
        await conductor.submit("two")

        # Fork back to the first turn's leaf: the active branch shrinks to
        # its prefix.
        await conductor.fork(after_first)
        assert store.head.leaf == after_first
        assert list(conductor.messages()) == [e.content for e in store.path_to()]
