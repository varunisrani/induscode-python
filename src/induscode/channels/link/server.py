"""Link server — the data-driven JSON-RPC 2.0 dispatch loop
(port of TS ``src/channels/link/server.ts``).

The server owns the single reader over the inbound stream. For each framed
line it decides what the frame is and routes it: a request frame is
dispatched through the :data:`~induscode.channels.contract.OpRegistry` (a map
lookup, not a command switch) and its outcome is framed back as a reply; an
inbound answer frame is routed to the dialog bridge to settle a suspended
``ask``. One round of the protocol is ``{id, method, params} -> {id,
result | error}``.

Everything that touches the outside world is injected: the request source,
the reply sink, the framer, and the conductor all arrive through the context
and options, so a test serves the link over an in-memory pipe pair with no
stdio. The dispatch itself is delegated to
:func:`~induscode.channels.ops.dispatch` from the ops module, so the server
holds no per-method knowledge.

Concurrency pin (plan rule 8): a request handler may itself suspend on a
dialog ``ask``, whose answer arrives as a later inbound frame **on this very
stream**. So requests are dispatched as concurrent ``asyncio`` tasks (tracked
in a set, gathered at stream end) rather than awaited in line — otherwise the
reader would block on a handler that needs the reader to make progress,
deadlocking the round trip. Answer frames are always delivered immediately so
a suspended ``ask`` can settle.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from induscode.channels.contract import (
    OP_ERROR,
    PROTOCOL_VERSION,
    AskAnswer,
    ChannelContext,
    NdjsonFramer,
    OpError,
    OpRegistry,
    ReadableChunks,
    RequestId,
    SessionConductor,
    WritableLine,
    resolve_timings,
)
from induscode.channels.framer import ndjson_framer
from induscode.channels.link.dialog import (
    DialogBridgeDeps,
    LinkedDialogBridge,
    create_dialog_bridge,
)
from induscode.channels.ops import UnknownOpError, dispatch

__all__ = [
    "LinkServer",
    "LinkServerIo",
    "create_link_server",
]


# ---------------------------------------------------------------------------
# Transport seams
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LinkServerIo:
    """The injectable transport pair the server reads from and writes to.

    Bundles the inbound request source and the outbound reply/signal sink so
    tests pass in-memory pipes and production passes stdin / stdout adapters.
    (TS named the inbound field ``in``; that is a Python keyword, hence
    ``in_``.)
    """

    #: Framed inbound request / answer lines (stdin in production).
    in_: ReadableChunks
    #: Framed outbound reply / signal / dialog sink (stdout in production).
    out: WritableLine


@dataclass(frozen=True, slots=True)
class LinkServer:
    """A running server: a task that settles when the inbound stream ends."""

    #: Resolves when the request stream is exhausted and the loop has drained.
    done: asyncio.Task[None]
    #: The dialog bridge the running server feeds inbound answers to.
    dialog: LinkedDialogBridge


# ---------------------------------------------------------------------------
# Frame classification
# ---------------------------------------------------------------------------


def _is_request_frame(frame: Any) -> bool:
    """Whether a decoded frame looks like a JSON-RPC request (``method``
    present as a string)."""
    return isinstance(frame, Mapping) and isinstance(frame.get("method"), str)


def _is_answer_frame(frame: Any) -> bool:
    """Whether a decoded frame is an inbound answer to a suspended ``ask``."""
    return (
        isinstance(frame, Mapping)
        and frame.get("type") == "answer"
        and isinstance(frame.get("id"), str)
    )


def _to_op_error(error: BaseException) -> OpError:
    """Map a raised exception to a framed :class:`OpError`, preserving a
    known code."""
    if isinstance(error, UnknownOpError):
        return OpError(code=error.code, message=str(error), data={"method": error.method})
    return OpError(code=OP_ERROR["handlerFailed"], message=str(error))


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------


def create_link_server(
    registry: OpRegistry,
    conductor: SessionConductor,
    io: LinkServerIo,
    *,
    framer: NdjsonFramer | None = None,
    timings: Mapping[str, int] | None = None,
) -> LinkServer:
    """Start a link server over an op registry, a conductor, and an injected
    transport.

    Builds the shared :class:`ChannelContext` (conductor + framer + the
    freshly wired dialog bridge), then consumes the inbound stream with a
    single ``async for`` loop. Each frame is classified:

    - an answer frame is delivered to the dialog bridge;
    - a request frame is dispatched through ``registry`` as a concurrent
      task; a request carrying an ``id`` gets exactly one correlated reply
      (result or error); a notification (no ``id``) is dispatched for its
      effect and never replied to;
    - any other frame is ignored (a forward-compatible no-op).

    Must be called with a running event loop (the pump task starts
    immediately — the analogue of the TS promise returned by ``pump()``).

    :param registry: the frozen :data:`OpRegistry` that drives dispatch
    :param conductor: the session every op delegates to
    :param io: the injected request source + reply sink
    :param framer: override the NDJSON framer (defaults to the shared one)
    :param timings: override any subset of the channel timings
    :returns: a handle whose ``done`` resolves when the inbound stream ends
    """
    the_framer = framer if framer is not None else ndjson_framer
    the_timings = resolve_timings(timings)

    dialog = create_dialog_bridge(
        DialogBridgeDeps(out=io.out, framer=the_framer, timings=the_timings)
    )

    ctx = ChannelContext(conductor=conductor, out=io.out, framer=the_framer, dialog=dialog)

    def write_reply(reply: Mapping[str, Any]) -> None:
        io.out.write(the_framer.encode_line(reply))

    def reply_ok(request_id: RequestId, result: Any) -> None:
        write_reply({"jsonrpc": PROTOCOL_VERSION, "id": request_id, "result": result})

    def reply_err(request_id: RequestId, error: OpError) -> None:
        wire_error: dict[str, Any] = {"code": error.code, "message": error.message}
        if error.data is not None:
            wire_error["data"] = error.data
        write_reply({"jsonrpc": PROTOCOL_VERSION, "id": request_id, "error": wire_error})

    async def handle_request(frame: Mapping[str, Any]) -> None:
        wants_reply = "id" in frame
        try:
            result = await dispatch(registry, frame["method"], frame.get("params"), ctx)
            if wants_reply:
                reply_ok(frame["id"], result)
        except Exception as error:  # noqa: BLE001 — every handler fault frames as a reply
            if wants_reply:
                reply_err(frame["id"], _to_op_error(error))

    async def pump() -> None:
        # A request handler may itself suspend on a dialog `ask`, whose answer
        # arrives as a later inbound frame on this very stream. So requests
        # are dispatched concurrently (their tasks tracked) rather than
        # awaited in line — otherwise the reader would block on a handler
        # that needs the reader to make progress, deadlocking the round trip.
        # Answer frames are always delivered immediately so a suspended `ask`
        # can settle.
        inflight: set[asyncio.Task[None]] = set()
        try:
            async for frame in the_framer.decode_lines(io.in_):
                if _is_answer_frame(frame):
                    dialog.deliver(AskAnswer(id=frame["id"], value=frame.get("value")))
                    continue
                if _is_request_frame(frame):
                    task = asyncio.create_task(handle_request(frame))
                    inflight.add(task)
                    task.add_done_callback(inflight.discard)
                    continue
                # Unknown frame shape: forward-compatible no-op.
            # Let any still-running handlers settle before the loop reports done.
            if inflight:
                await asyncio.gather(*inflight)
        finally:
            dialog.drain()

    return LinkServer(done=asyncio.create_task(pump()), dialog=dialog)
