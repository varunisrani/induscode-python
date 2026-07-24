"""Runtime-bridge — behavioral tests (M2 wave 2; port of TS
``src/runtime-bridge/runtime-bridge.test.ts``, all 17 cases).

Exercises the provider-routing layer end to end with **no real CLI
spawned**: every external exchange is driven over a hand-written fake
``ChildTransport`` that replays scripted ``ChildMessage``\\ s. Four
properties are pinned:

1. the single ``BridgeEventSink`` maps a ``NormalizedEvent`` sequence onto
   the right framework ``AssistantMessageEvent``\\ s;
2. the ``claude-cli`` ``RuntimeBridge``, driven over a fake transport,
   produces a text + finish event stream;
3. ``RuntimeBroker.route`` (and the dispatch half, ``exchange``) picks the
   external bridge for a model carrying an ``ExternalRuntimeSpec`` and the
   framework path otherwise;
4. ``requires_credential`` reflects the spec's ``authMode``.

Plus the plan-mandated exhaustiveness pin (PLAN §5 rule 1): the
``NormalizedEvent`` kinds cover the sink dispatch table.

Async-translation note: the TS fake replays messages on a microtask
(``queueMicrotask``); the Python fake replays via ``loop.call_soon``. Where
the TS test relied on a settled microtask queue, the port flushes with
``await asyncio.sleep(0)`` (PLAN §5 rule 3).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from indusagi.ai import (
    AssistantMessageEventStream,
    Context,
    Model,
    ModelCost,
    ToolCall,
)

from induscode.runtime_bridge import (
    NORMALIZED_EVENT_KINDS,
    RUNTIME_LINK_ENTRY,
    BridgeFailure,
    BridgeMessageSeed,
    ChildMessage,
    ChildRequest,
    ExchangeOptions,
    ExternalRuntimeSpec,
    FailedEvent,
    FinishEvent,
    NormalizedEvent,
    ResumeEvent,
    RuntimeBrokerDeps,
    RuntimeLink,
    TextEvent,
    ThinkingEvent,
    ToolCallEvent,
    claude_cli_bridge,
    create_bridge_sink,
    create_runtime_broker,
    with_runtime_endpoint,
)
from induscode.runtime_bridge.broker import runtime_source_key
from induscode.runtime_bridge.sink import _EMIT_DISPATCH

# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class FakeTransport:
    """A scripted fake transport (TS ``fakeTransport``). It records every
    ``ChildRequest`` sent, and on the first ``send`` replays the canned
    message list to all subscribers — so a bridge parser runs end to end
    without any real process. ``close`` is idempotent."""

    def __init__(self, messages: list[Any]) -> None:
        self._messages = list(messages)
        self._listeners: dict[Callable[[ChildMessage], None], None] = {}
        self.sent: list[Any] = []
        self.closed = False

    async def send(self, request: ChildRequest) -> None:
        self.sent.append(request.body)

        # Replay scripted messages on the next loop tick so subscribers
        # (attached synchronously after send returns the stream) all observe
        # them (TS queueMicrotask).
        def replay() -> None:
            for payload in self._messages:
                for listener in list(self._listeners):
                    listener(ChildMessage(payload=payload))

        asyncio.get_running_loop().call_soon(replay)

    def on_message(self, listener: Callable[[ChildMessage], None]) -> Callable[[], None]:
        self._listeners[listener] = None

        def unsubscribe() -> None:
            self._listeners.pop(listener, None)

        return unsubscribe

    async def close(self) -> None:
        self.closed = True
        self._listeners.clear()


def make_model(**overrides: Any) -> Model:
    """Build a minimal framework ``Model`` for routing/seed tests."""
    fields: dict[str, Any] = {
        "id": "test-model",
        "name": "Test Model",
        "api": "mock-ai",
        "provider": "mock",
        "baseUrl": "https://api.example.test/v1",
        "reasoning": False,
        "input": ("text",),
        "cost": ModelCost(input=0, output=0, cacheRead=0, cacheWrite=0),
        "contextWindow": 8192,
        "maxTokens": 1024,
    }
    fields.update(overrides)
    return Model(**fields)


def empty_context() -> Context:
    """An empty conversation context."""
    return Context(messages=[])


async def collect(stream: AssistantMessageEventStream) -> list[Any]:
    """Collect every event a populated stream emits, in order."""
    return [event async for event in stream]


def types(events: list[Any]) -> list[str]:
    """The event-type sequence, for compact assertions."""
    return [event.type for event in events]


def find(events: list[Any], event_type: str) -> Any:
    return next(event for event in events if event.type == event_type)


# ---------------------------------------------------------------------------
# (1) BridgeEventSink -> framework events
# ---------------------------------------------------------------------------


class TestBridgeEventSink:
    async def test_maps_a_normalized_event_sequence_to_the_right_framework_events(self) -> None:
        sink = create_bridge_sink(
            BridgeMessageSeed(api="mock-ai", provider="mock", model="test-model")
        )

        sink.emit(TextEvent(delta="Hel"))
        sink.emit(TextEvent(delta="lo"))
        sink.emit(ToolCallEvent(call=ToolCall(id="c1", name="bash", arguments={"cmd": "ls"})))
        sink.emit(FinishEvent(reason="toolUse"))

        events = await collect(sink.stream)

        assert types(events) == [
            "start",
            "text_start",
            "text_delta",
            "text_delta",
            "text_end",
            "toolcall_start",
            "toolcall_delta",
            "toolcall_end",
            "done",
        ]

        # The accumulated text block carries the concatenated deltas.
        assert find(events, "text_end").content == "Hello"

        # The tool call is surfaced whole.
        assert find(events, "toolcall_end").toolCall.name == "bash"

        # The terminal done carries the finish reason.
        assert find(events, "done").reason == "toolUse"

    async def test_opens_a_thinking_block_then_closes_it_before_text_and_finishes_on_error(
        self,
    ) -> None:
        sink = create_bridge_sink(
            BridgeMessageSeed(api="mock-ai", provider="mock", model="test-model")
        )
        sink.emit(ThinkingEvent(delta="hmm"))
        sink.emit(TextEvent(delta="answer"))
        sink.emit(FailedEvent(error=BridgeFailure(message="boom", aborted=False)))

        events = await collect(sink.stream)

        assert types(events) == [
            "start",
            "thinking_start",
            "thinking_delta",
            "thinking_end",
            "text_start",
            "text_delta",
            "text_end",
            "error",
        ]
        assert find(events, "error").reason == "error"

    async def test_treats_a_resume_event_as_a_stream_no_op(self) -> None:
        sink = create_bridge_sink(
            BridgeMessageSeed(api="mock-ai", provider="mock", model="test-model")
        )
        sink.emit(ResumeEvent(resumeToken="sess-1"))
        sink.emit(TextEvent(delta="hi"))
        sink.emit(FinishEvent(reason="stop"))

        events = await collect(sink.stream)
        # No event corresponds to the resume; it is informational only.
        assert types(events) == ["start", "text_start", "text_delta", "text_end", "done"]


# ---------------------------------------------------------------------------
# Exhaustiveness pin (PLAN §5 rule 1): NormalizedEvent kinds == sink dispatch
# ---------------------------------------------------------------------------


def test_normalized_event_kinds_cover_the_sink_dispatch() -> None:
    import typing

    members = typing.get_args(NormalizedEvent)
    assert tuple(member.kind for member in members) == NORMALIZED_EVENT_KINDS
    assert set(_EMIT_DISPATCH) == set(NORMALIZED_EVENT_KINDS)


# ---------------------------------------------------------------------------
# (2) claude-cli bridge over a fake transport
# ---------------------------------------------------------------------------


class TestClaudeCliBridgeRunExchange:
    async def test_produces_a_text_plus_finish_event_stream_from_scripted_stream_json(
        self,
    ) -> None:
        transport = FakeTransport(
            [
                {"type": "system", "subtype": "init", "session_id": "sess-abc"},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello "}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "world"}},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
                {"type": "message_stop"},
            ]
        )

        model = make_model(provider="anthropic", id="claude-test")
        stream = claude_cli_bridge.run_exchange(model, empty_context(), ExchangeOptions(), transport)
        events = await collect(stream)

        assert types(events) == [
            "start",
            "text_start",
            "text_delta",
            "text_delta",
            "text_end",
            "done",
        ]

        assert find(events, "text_end").content == "Hello world"
        assert find(events, "done").reason == "stop"

        # The bridge drove the injected transport (sent the opening request,
        # then tore it down) — no real binary was spawned. (The async close
        # task needs one loop-tick flush; TS ran it synchronously.)
        await asyncio.sleep(0)
        assert len(transport.sent) == 1
        assert transport.closed is True

    async def test_surfaces_a_tool_call_and_settles_on_a_tool_use_stop_reason(self) -> None:
        transport = FakeTransport(
            [
                {
                    "type": "content_block_start",
                    "content_block": {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "edit",
                        "input": {"path": "a.ts"},
                    },
                },
                {"type": "message_delta", "delta": {"stop_reason": "tool_use"}},
                {"type": "result"},
            ]
        )

        stream = claude_cli_bridge.run_exchange(
            make_model(), empty_context(), ExchangeOptions(), transport
        )
        events = await collect(stream)

        assert types(events) == [
            "start",
            "toolcall_start",
            "toolcall_delta",
            "toolcall_end",
            "done",
        ]
        assert find(events, "done").reason == "toolUse"


# ---------------------------------------------------------------------------
# (3) RuntimeBroker.route + dispatch
# ---------------------------------------------------------------------------


class FakeFrameworkStream:
    """A framework-stream stub that records its calls and emits a one-shot
    text (TS ``fakeFrameworkStream``)."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(
        self, model: Model, context: Context, opts: ExchangeOptions
    ) -> AssistantMessageEventStream:
        sink = create_bridge_sink(
            BridgeMessageSeed(api=model.api, provider=str(model.provider), model=model.id)
        )
        sink.emit(TextEvent(delta="framework"))
        sink.emit(FinishEvent(reason="stop"))
        self.calls += 1
        return sink.stream


class TestRuntimeBrokerRoute:
    def test_routes_a_runtime_annotated_model_to_the_external_bridge(self) -> None:
        broker = create_runtime_broker(RuntimeBrokerDeps(bridges=(claude_cli_bridge,)))
        spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="external-cli")
        annotated = with_runtime_endpoint(make_model(), spec)

        route = broker.route(annotated, empty_context(), ExchangeOptions())
        assert route.target == "external"
        assert route.bridge is claude_cli_bridge
        assert route.spec.adapter == "claude-cli"

    def test_routes_a_plain_http_provider_model_to_the_framework_path(self) -> None:
        broker = create_runtime_broker(RuntimeBrokerDeps(bridges=(claude_cli_bridge,)))
        route = broker.route(make_model(), empty_context(), ExchangeOptions())
        assert route.target == "framework"

    def test_routes_externally_only_when_a_matching_bridge_is_registered(self) -> None:
        broker = create_runtime_broker()  # no bridges registered
        spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="external-cli")
        annotated = with_runtime_endpoint(make_model(), spec)
        # Spec resolves, but with no registered bridge the broker falls through.
        assert broker.route(annotated, empty_context(), ExchangeOptions()).target == "framework"

        broker.register(claude_cli_bridge)
        assert broker.route(annotated, empty_context(), ExchangeOptions()).target == "external"


class TestRuntimeBrokerExchange:
    async def test_drives_the_external_bridge_over_the_injected_transport(self) -> None:
        transport = FakeTransport(
            [
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "bridged"}},
                {"type": "message_stop"},
            ]
        )
        framework = FakeFrameworkStream()
        broker = create_runtime_broker(
            RuntimeBrokerDeps(
                bridges=(claude_cli_bridge,),
                frameworkStream=framework,
                transportFactory=lambda ctx: transport,
            )
        )

        spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="external-cli")
        annotated = with_runtime_endpoint(make_model(provider="anthropic"), spec)

        events = await collect(broker.exchange(annotated, empty_context(), ExchangeOptions()))
        assert find(events, "text_end").content == "bridged"
        # The framework stream was NOT consulted — the external path produced the turn.
        assert framework.calls == 0
        assert len(transport.sent) == 1

    async def test_falls_through_to_the_framework_stream_for_a_plain_model(self) -> None:
        framework = FakeFrameworkStream()
        broker = create_runtime_broker(
            RuntimeBrokerDeps(
                bridges=(claude_cli_bridge,),
                frameworkStream=framework,
                transportFactory=lambda ctx: FakeTransport([]),
            )
        )

        events = await collect(broker.exchange(make_model(), empty_context(), ExchangeOptions()))
        assert find(events, "text_end").content == "framework"
        assert framework.calls == 1

    async def test_falls_through_to_the_framework_path_when_no_transport_factory_is_wired(
        self,
    ) -> None:
        framework = FakeFrameworkStream()
        broker = create_runtime_broker(
            RuntimeBrokerDeps(bridges=(claude_cli_bridge,), frameworkStream=framework)
        )
        spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="external-cli")
        annotated = with_runtime_endpoint(make_model(), spec)

        await collect(broker.exchange(annotated, empty_context(), ExchangeOptions()))
        # External route decided, but with no transport seam the broker cannot
        # drive a child, so the framework stream produces the turn.
        assert framework.calls == 1

    async def test_persists_the_surfaced_resume_token_as_the_renamed_link_entry(self) -> None:
        saved: list[RuntimeLink] = []

        class LinkStore:
            def save(self, link: RuntimeLink) -> None:
                saved.append(link)

            def find(self, source_key: str) -> str | None:
                return None

        transport = FakeTransport(
            [
                {"type": "system", "subtype": "init", "session_id": "sess-persist"},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "ok"}},
                {"type": "message_stop"},
            ]
        )
        broker = create_runtime_broker(
            RuntimeBrokerDeps(
                bridges=(claude_cli_bridge,),
                transportFactory=lambda ctx: transport,
                linkStore=LinkStore(),
            )
        )
        spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="external-cli")
        annotated = with_runtime_endpoint(make_model(provider="anthropic", id="claude-x"), spec)

        await collect(broker.exchange(annotated, empty_context(), ExchangeOptions()))

        assert len(saved) == 1
        link = saved[0]
        assert link.source == "anthropic"
        assert link.bridge == "claude-cli"
        assert link.resumeToken == "sess-persist"
        assert isinstance(link.at, str)
        # The persisted tag is this build's own resume-link vocabulary.
        assert RUNTIME_LINK_ENTRY == "external-runtime-link"

    async def test_reattaches_a_persisted_resume_token_via_the_composite_source_key(
        self,
    ) -> None:
        model = make_model(provider="anthropic", id="claude-y")
        key = runtime_source_key("anthropic", "claude-y", "claude-cli")

        class LinkStore:
            def save(self, link: RuntimeLink) -> None:
                return None

            def find(self, source_key: str) -> str | None:
                return "prior-session" if source_key == key else None

        transport = FakeTransport([{"type": "message_stop"}])
        seen_resume: list[Any] = []

        def transport_factory(ctx: Any) -> FakeTransport:
            seen_resume.append(ctx.resume)
            return transport

        broker = create_runtime_broker(
            RuntimeBrokerDeps(
                bridges=(claude_cli_bridge,),
                linkStore=LinkStore(),
                transportFactory=transport_factory,
            )
        )
        spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="external-cli")
        annotated = with_runtime_endpoint(model, spec)

        await collect(broker.exchange(annotated, empty_context(), ExchangeOptions()))
        assert seen_resume == ["prior-session"]
        # The opening request carried the reattach token, too.
        body = transport.sent[0]
        assert body["resume"] == "prior-session"


# ---------------------------------------------------------------------------
# (4) requires_credential reflects authMode
# ---------------------------------------------------------------------------


class TestRequiresCredential:
    external_spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="external-cli")
    api_key_spec = ExternalRuntimeSpec(adapter="claude-cli", authMode="api-key")

    def test_is_false_for_an_external_cli_spec(self) -> None:
        # The child owns its own auth.
        assert claude_cli_bridge.requires_credential(self.external_spec) is False

    def test_is_true_for_an_api_key_spec(self) -> None:
        # A key is resolved from the vault.
        assert claude_cli_bridge.requires_credential(self.api_key_spec) is True

    def test_is_mirrored_by_the_broker_for_registered_and_unregistered_adapters(self) -> None:
        broker = create_runtime_broker(RuntimeBrokerDeps(bridges=(claude_cli_bridge,)))
        assert broker.requires_credential(self.external_spec) is False
        assert broker.requires_credential(self.api_key_spec) is True

        # With no bridge registered the broker falls back to the spec's authMode.
        bare = create_runtime_broker()
        assert bare.requires_credential(self.external_spec) is False
        assert bare.requires_credential(self.api_key_spec) is True

    def test_exposes_the_exchange_options_shape_callers_thread_through(self) -> None:
        opts = ExchangeOptions(sessionId="s1", cwd="/tmp", resume="r1")
        assert opts.sessionId == "s1"
