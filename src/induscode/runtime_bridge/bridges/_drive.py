"""Shared exchange driver — the transport-wiring half every bridge reuses
(port of TS ``src/runtime-bridge/bridges/_drive.ts``).

A bridge is meant to be *only* a per-dialect parser. Two concerns are common
to all three shipped bridges and are factored here so a bridge never repeats
them:

1. The lifecycle wiring: subscribe to the
   :class:`~induscode.runtime_bridge.contract.ChildTransport`, forward each
   inbound :class:`~induscode.runtime_bridge.contract.ChildMessage` to the
   bridge's parser, settle the sink on a terminal parser result, honour the
   caller's :class:`~indusagi._internal.cancel.CancelToken` (the port-wide
   ``AbortSignal`` replacement), and always dispose the subscription +
   transport on the way out.
2. The seed: deriving the
   :class:`~induscode.runtime_bridge.sink.BridgeMessageSeed` the sink stamps
   onto the accumulated message from the bound model.

A bridge supplies a :data:`ChildParser` (pure: child payload -> parser
result) and an opening :class:`~induscode.runtime_bridge.contract.ChildRequest`;
:func:`drive_exchange` does the rest and returns the populated
``AssistantMessageEventStream``.

Crucially this module touches the transport only through the injected
interface — no subprocess module, no spawn. A test hands a fake transport
and drives the parser end-to-end with zero real binaries.

Async-translation notes (TS -> Python):

- TS ``queueMicrotask`` (the pre-aborted settle, deliberately off-stack so
  the caller receives the stream before the error lands) becomes
  ``loop.call_soon``.
- TS ``void transport.send(request).catch(...)`` / ``void transport.close()``
  become fire-and-forget asyncio tasks tracked in a module-level set (never
  bare, so they are not garbage-collected mid-flight) with exceptions routed
  to the settle path / swallowed respectively.
- The driver therefore requires a **running event loop** at call time — the
  Python analogue of the always-present JS microtask queue.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, TypeAlias

from induscode.runtime_bridge.contract import (
    AssistantMessageEventStream,
    BridgeEventSink,
    BridgeFailure,
    ChildMessage,
    ChildRequest,
    ChildTransport,
    ExchangeOptions,
    Model,
)
from induscode.runtime_bridge.sink import BridgeMessageSeed, create_bridge_sink

__all__ = [
    "CONTINUE",
    "ChildParser",
    "DONE",
    "ParseStep",
    "as_record",
    "drive_exchange",
    "error_text",
    "seed_from_model",
    "str_field",
]


# ---------------------------------------------------------------------------
# Parser surface
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParseStep:
    """The outcome a parser reports for one inbound child payload (TS
    ``ParseStep``). A parser maps a single child payload to the normalized
    events it produced and whether that payload terminated the exchange.

    - ``"continue"`` — zero or more events were emitted; the stream stays
      open.
    - ``"done"`` — the exchange settled (the parser already emitted the
      ``finish`` / ``failed`` event, or the driver should finish with the
      default reason). No further payloads are processed.
    """

    status: Literal["continue", "done"]


#: A ``continue`` parse step (no terminal payload).
CONTINUE: Final = ParseStep(status="continue")
#: A ``done`` parse step (the payload ended the exchange).
DONE: Final = ParseStep(status="done")

#: A per-dialect parser: interpret one inbound child payload, drive the sink
#: with whatever normalized events it yields, and report whether the exchange
#: is over (TS ``ChildParser``). The parser owns *interpretation* only; it
#: never touches the framework stream directly — it calls sink methods
#: (``text`` / ``thinking`` / ``tool_call`` / ``emit`` / ``finish_success`` /
#: ``finish_error``). Returning :data:`DONE` tells the driver to stop and (if
#: the sink is not already settled) finish successfully.
ChildParser: TypeAlias = Callable[[ChildMessage, BridgeEventSink], ParseStep]


def seed_from_model(model: Model) -> BridgeMessageSeed:
    """Derive the message seed the sink stamps onto its accumulated message."""
    return BridgeMessageSeed(
        api=str(_model_field(model, "api")),
        provider=str(_model_field(model, "provider")),
        model=str(_model_field(model, "id")),
    )


def _model_field(model: Any, key: str) -> Any:
    """Tolerant model-field read: framework ``Model`` dataclasses (the live
    path) and plain mappings (test/catalog sources) both work, mirroring JS
    property access."""
    if isinstance(model, Mapping):
        return model.get(key)
    return getattr(model, key, None)


# ---------------------------------------------------------------------------
# Fire-and-forget task bookkeeping
# ---------------------------------------------------------------------------

#: Live fire-and-forget tasks (send / close). Held so the event loop cannot
#: garbage-collect them mid-flight; a done-callback prunes each on settle.
_PENDING_TASKS: set[asyncio.Task[None]] = set()


def _spawn(loop: asyncio.AbstractEventLoop, coro: Any) -> None:
    task = loop.create_task(coro)
    _PENDING_TASKS.add(task)
    task.add_done_callback(_PENDING_TASKS.discard)


async def _close_quietly(transport: ChildTransport) -> None:
    try:
        await transport.close()
    except Exception:
        # best-effort: a close failure must not mask the streamed outcome.
        pass


# ---------------------------------------------------------------------------
# The driver
# ---------------------------------------------------------------------------


def drive_exchange(
    model: Model,
    opts: ExchangeOptions,
    transport: ChildTransport,
    request: ChildRequest,
    parse: ChildParser,
) -> AssistantMessageEventStream:
    """Drive a full exchange over an injected transport (TS
    ``driveExchange``).

    Returns the sink's ``AssistantMessageEventStream`` synchronously; the
    stream is populated asynchronously as the child emits. The driver:

    - subscribes the parser to inbound messages;
    - sends the opening request;
    - settles + tears down on a terminal parse step, transport closure,
      cancellation, or thrown parser error.

    :param model: the bound model (seeds the sink identity)
    :param opts: per-exchange options (only ``signal`` is consulted here)
    :param transport: the injected child boundary
    :param request: the opening request to send once subscribed
    :param parse: the per-dialect parser
    """
    sink = create_bridge_sink(seed_from_model(model))
    loop = asyncio.get_running_loop()

    finished = False
    unsubscribe: Callable[[], None] | None = None

    def teardown() -> None:
        nonlocal unsubscribe
        if unsubscribe is not None:
            unsubscribe()
            unsubscribe = None
        _spawn(loop, _close_quietly(transport))

    def settle_success() -> None:
        nonlocal finished
        if finished:
            return
        finished = True
        sink.finish_success()
        teardown()

    def settle_error(message: str, aborted: bool, cause: Any = None) -> None:
        nonlocal finished
        if finished:
            return
        finished = True
        sink.finish_error(BridgeFailure(message=message, aborted=aborted, cause=cause))
        teardown()

    signal = getattr(opts, "signal", None)
    if signal is not None:
        if signal.cancelled:
            # Already cancelled before we started: surface an aborted failure
            # off-stack (TS queueMicrotask -> loop.call_soon, so the caller
            # holds the stream before the error lands) and make no transport
            # calls beyond teardown.
            loop.call_soon(lambda: settle_error("exchange aborted", True))
            return sink.stream
        # CancelToken.add_callback mirrors addEventListener("abort", …,
        # {once: true}); settle_error is idempotent via the finished flag.
        signal.add_callback(lambda: settle_error("exchange aborted", True))

    def on_message(message: ChildMessage) -> None:
        if finished:
            return
        try:
            step = parse(message, sink)
            if step.status == "done":
                settle_success()
        except Exception as cause:
            settle_error(error_text(cause), False, cause)

    unsubscribe = transport.on_message(on_message)

    # Send the opening request; a send failure ends the exchange in error.
    async def _send() -> None:
        try:
            await transport.send(request)
        except Exception as cause:
            settle_error(error_text(cause), False, cause)

    _spawn(loop, _send())

    return sink.stream


def error_text(cause: Any) -> str:
    """Best-effort single-line message for an unknown thrown value (TS
    ``errorText``)."""
    if isinstance(cause, BaseException):
        return str(cause)
    if isinstance(cause, str):
        return cause
    return "external runtime error"


# ---------------------------------------------------------------------------
# Payload-shape helpers (shared by the dialect parsers)
# ---------------------------------------------------------------------------


def as_record(value: Any) -> Mapping[str, Any] | None:
    """Narrow an opaque payload to a string-keyed record (or ``None``)."""
    return value if isinstance(value, Mapping) else None


def str_field(record: Mapping[str, Any], key: str) -> str | None:
    """Read a string field off a record, or ``None`` when absent/non-string."""
    value = record.get(key)
    return value if isinstance(value, str) else None
