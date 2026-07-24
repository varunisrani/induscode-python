"""Link driver — the generated client over the JSON-RPC link
(port of TS ``src/channels/link/driver.ts``).

The driver is the mirror of the server: it writes framed requests and reads
framed replies. Crucially it is *generated*, not hand-written — there is no
per-op client method. The TS ``Proxy`` becomes a ``__getattr__`` trap: any
attribute access on the client yields a thunk that frames ``{id, method,
params} -> awaits {id, result | error}``, so the client mirrors whatever op
registry the server dispatches with a single body. Adding an op to the
registry adds a callable method to the driver for free.

The driver owns the single reader over the inbound stream. Every decoded
frame is one of: a correlated reply (settles the pending request under its
id), an uncorrelated signal (fanned out to the ``on_signal`` hook), or an ask
(handed to the ``on_ask`` answerer that posts an answer back). One reader,
three routes — no competing consumers of the transport.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Callable, Coroutine

from induscode.channels.contract import (
    PROTOCOL_VERSION,
    REQUEST_ID_PREFIX,
    Ask,
    ChannelTimings,
    NdjsonFramer,
    OpError,
    ReadableChunks,
    RequestId,
    Signal,
    WritableLine,
    mint_wire_id,
    resolve_timings,
)
from induscode.channels.framer import ndjson_framer

__all__ = [
    "LinkClient",
    "LinkDriverHandle",
    "LinkDriverIo",
    "LinkRequestError",
    "create_link_driver",
]


# ---------------------------------------------------------------------------
# Transport seams
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LinkDriverIo:
    """The injectable transport pair the driver writes to and reads from.

    (TS named the inbound field ``in``; that is a Python keyword, hence
    ``in_``.)
    """

    #: Sink the driver writes framed requests to (the child stdin in production).
    out: WritableLine
    #: Source the driver reads framed replies / signals from (the child stdout).
    in_: ReadableChunks


@dataclass(frozen=True, slots=True)
class _PendingRequest:
    """A pending request awaiting its correlated reply."""

    future: asyncio.Future[Any]
    timer: asyncio.TimerHandle


class LinkRequestError(Exception):
    """A failed reply turned into a raisable error that carries the wire code."""

    def __init__(self, error: OpError) -> None:
        super().__init__(error.message)
        #: The JSON-RPC error code from the :class:`OpError`.
        self.code: int = error.code
        #: The structured detail, when the server supplied any.
        self.data: Any = error.data


# ---------------------------------------------------------------------------
# Frame classification
# ---------------------------------------------------------------------------


def _is_reply_frame(frame: Any) -> bool:
    """Whether a decoded frame is a correlated reply."""
    return (
        isinstance(frame, Mapping)
        and "id" in frame
        and ("result" in frame or "error" in frame)
    )


def _is_signal_frame(frame: Any) -> bool:
    """Whether a decoded frame is an uncorrelated signal."""
    return isinstance(frame, Mapping) and frame.get("type") == "signal"


def _is_ask_frame(frame: Any) -> bool:
    """Whether a decoded frame is a server-initiated ask."""
    return (
        isinstance(frame, Mapping)
        and frame.get("type") == "ask"
        and isinstance(frame.get("id"), str)
    )


# ---------------------------------------------------------------------------
# Generated client
# ---------------------------------------------------------------------------


class LinkClient:
    """The generated client: every attribute access is a request thunk.

    The TS ``Proxy`` trap becomes ``__getattr__``: reading attribute ``m``
    yields a thunk ``(params=None) -> awaitable result`` that round-trips the
    method named ``m`` through the link. No method is hand-written; the op
    registry on the server side is the single source of the callable surface
    (an unregistered name simply rejects with the JSON-RPC ``unknownOp``
    error, exactly as the TS proxy did).
    """

    __slots__ = ("_request",)

    def __init__(
        self, request: Callable[[str, Any], Coroutine[Any, Any, Any]]
    ) -> None:
        object.__setattr__(self, "_request", request)

    def __getattr__(self, name: str) -> Callable[..., Coroutine[Any, Any, Any]]:
        if name.startswith("_"):
            raise AttributeError(name)
        request = self._request

        def thunk(params: Any = None) -> Coroutine[Any, Any, Any]:
            return request(name, params)

        thunk.__name__ = name
        return thunk


# ---------------------------------------------------------------------------
# Driver handle
# ---------------------------------------------------------------------------


class LinkDriverHandle:
    """A live driver: the generated client plus its lifecycle.

    ``client`` is the ``__getattr__``-generated :class:`LinkClient`; ``done``
    resolves when the inbound stream ends; :meth:`close` rejects every
    still-pending request and stops accepting replies.
    """

    __slots__ = ("client", "done", "_close")

    def __init__(
        self,
        client: LinkClient,
        done: asyncio.Task[None],
        close: Callable[[str], None],
    ) -> None:
        #: The generated, registry-mirroring client.
        self.client = client
        #: Resolves when the reader loop drains (the inbound stream ended).
        self.done = done
        self._close = close

    def close(self, reason: str = "link driver closed by caller") -> None:
        """Reject all pending requests with ``reason`` and stop accepting
        replies."""
        self._close(reason)


def create_link_driver(
    io: LinkDriverIo,
    *,
    framer: NdjsonFramer | None = None,
    timings: Mapping[str, int] | None = None,
    on_signal: Callable[[Signal], None] | None = None,
    on_ask: Callable[[Ask], Any] | None = None,
) -> LinkDriverHandle:
    """Build a :class:`LinkDriverHandle` over an injected transport.

    The returned ``client`` generates a thunk per attribute access: calling
    ``client.m(params)`` mints an id (prefixed with
    :data:`REQUEST_ID_PREFIX`), writes the framed request, and resolves when
    the matching reply arrives (or raises on an error reply or timeout). The
    reader loop classifies inbound frames into replies, signals, and asks and
    routes each. Must be called with a running event loop (the pump task
    starts immediately).

    :param io: the injected request sink + reply source
    :param framer: override the NDJSON framer (defaults to the shared one)
    :param timings: override any subset of the channel timings
    :param on_signal: invoked for every uncorrelated signal the server streams
    :param on_ask: invoked when the server asks a question; returns the answer
        value (sync or awaitable). When omitted the driver dismisses every ask
        (posts ``None``), so a non-interactive driver never wedges the server.
    """
    the_framer = framer if framer is not None else ndjson_framer
    the_timings: ChannelTimings = resolve_timings(timings)

    pending: dict[RequestId, _PendingRequest] = {}
    state = {"seq": 0, "closed": False}

    def next_id() -> str:
        state["seq"] += 1
        return mint_wire_id(REQUEST_ID_PREFIX, int(time.time() * 1000), state["seq"])

    async def request(method: str, params: Any = None) -> Any:
        if state["closed"]:
            raise RuntimeError("link driver is closed")
        request_id = next_id()
        frame: dict[str, Any] = {"jsonrpc": PROTOCOL_VERSION, "id": request_id, "method": method}
        if params is not None:  # JSON.stringify dropped the undefined params
            frame["params"] = params

        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()

        def on_timeout() -> None:
            pending.pop(request_id, None)
            if not future.done():
                future.set_exception(TimeoutError(f"link request timed out: {method}"))

        timer = loop.call_later(the_timings.requestMs / 1000, on_timeout)
        pending[request_id] = _PendingRequest(future=future, timer=timer)
        io.out.write(the_framer.encode_line(frame))
        return await future

    def settle_reply(reply: Mapping[str, Any]) -> None:
        entry = pending.pop(reply["id"], None)
        if entry is None:
            return
        entry.timer.cancel()
        if entry.future.done():
            return
        if "result" in reply:
            entry.future.set_result(reply["result"])
        else:
            error = reply.get("error")
            wire = error if isinstance(error, Mapping) else {}
            entry.future.set_exception(
                LinkRequestError(
                    OpError(
                        code=int(wire.get("code", 0)),
                        message=str(wire.get("message", "")),
                        data=wire.get("data"),
                    )
                )
            )

    async def answer_ask(frame: Mapping[str, Any]) -> None:
        ask = Ask(id=frame["id"], kind=str(frame.get("kind", "")), payload=frame.get("payload"))
        value: Any = None
        if on_ask is not None:
            value = on_ask(ask)
            if inspect.isawaitable(value):
                value = await value
        io.out.write(the_framer.encode_line({"type": "answer", "id": ask.id, "value": value}))

    def reject_all(reason: str) -> None:
        for entry in pending.values():
            entry.timer.cancel()
            if not entry.future.done():
                entry.future.set_exception(RuntimeError(reason))
        pending.clear()

    async def pump() -> None:
        try:
            async for frame in the_framer.decode_lines(io.in_):
                if _is_reply_frame(frame):
                    settle_reply(frame)
                    continue
                if _is_signal_frame(frame):
                    if on_signal is not None:
                        on_signal(Signal(name=str(frame.get("name", "")), body=frame.get("body")))
                    continue
                if _is_ask_frame(frame):
                    await answer_ask(frame)
                    continue
                # Unknown frame shape: forward-compatible no-op.
        finally:
            state["closed"] = True
            reject_all("link closed before reply")

    def close(reason: str) -> None:
        state["closed"] = True
        reject_all(reason)

    return LinkDriverHandle(
        client=LinkClient(request),
        done=asyncio.create_task(pump()),
        close=close,
    )
