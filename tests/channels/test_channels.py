"""Channels — behavioral tests (port of TS ``src/channels/channels.test.ts``,
all 8 cases).

Three independent surfaces, all driven over in-memory pipes with a scripted
conductor and zero real stdio:

1. the NDJSON framer round-trips a value carrying the two Unicode line
   separators (the regression), and ``decode_lines`` reassembles a payload
   split across arbitrary chunk boundaries — including a UTF-8 rune split
   across *byte* chunks (the Python incremental-decoder pin, plan rule 8);
2. the oneshot channel produces the expected text and NDJSON output from a
   scripted conductor (two strategy objects, one runner);
3. the link server and the generated driver round-trip a request over a pipe
   pair, and an unknown method yields a JSON-RPC error reply.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, replace
from typing import Any, Callable

import pytest
from indusagi.ai import create_zero_usage

from induscode.channels.contract import (
    ChannelContext,
    ConductorState,
    LinkSnapshot,
    OneshotRequest,
)
from induscode.channels.framer import decode_lines, encode_line, ndjson_framer
from induscode.channels.link.driver import (
    LinkDriverIo,
    LinkRequestError,
    create_link_driver,
)
from induscode.channels.link.server import LinkServerIo, create_link_server
from induscode.channels.oneshot import inert_dialog, run_oneshot
from induscode.channels.session_ops import SESSION_OPS, project_snapshot
from induscode.conductor.contract import (
    SessionHead,
    SessionSignal,
    SignalHandler,
    TextSignal,
    ToolStartSignal,
    TurnEndSignal,
)

LINE_SEP = chr(0x2028)
PARA_SEP = chr(0x2029)


# ---------------------------------------------------------------------------
# In-memory transport helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Pipe:
    """A push/pull pipe: a writable sink feeding an async chunk source."""

    sink: Any
    source: Any
    #: Signal end-of-stream so a reader loop over ``source`` can drain.
    end: Callable[[], None]


def make_pipe() -> Pipe:
    """Build an unbounded, single-producer/single-consumer pipe. Written
    chunks queue up; the async iterable yields them in order and suspends
    when the queue is empty until more arrive or the pipe is ended."""
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    class _Sink:
        def write(self, chunk: str) -> bool:
            queue.put_nowait(chunk)
            return True

    async def _source() -> Any:
        while True:
            chunk = await queue.get()
            if chunk is None:
                return
            yield chunk

    return Pipe(sink=_Sink(), source=_source(), end=lambda: queue.put_nowait(None))


async def _from_chunks(chunks: list[str] | list[bytes]) -> Any:
    """Yield each element of ``chunks`` as its own stream chunk."""
    for chunk in chunks:
        yield chunk


async def _collect(stream: Any) -> list[Any]:
    return [value async for value in decode_lines(stream)]


# ---------------------------------------------------------------------------
# Scripted conductor
# ---------------------------------------------------------------------------


def state_of(phase: str, model_id: str = "mock/m") -> ConductorState:
    """Build an immutable conductor state with the given phase and model."""
    return ConductorState(
        phase=phase,  # type: ignore[arg-type]
        head=SessionHead(sessionId="sess-1", leaf=None),
        usage=create_zero_usage(),
        contextTokens=0,
        modelId=model_id,
    )


class ScriptedConductor:
    """A scripted conductor: each ``submit`` emits the next script of signals
    to the subscribers, then resolves to the configured settle state. No
    framework agent, no network, no disk. (Implements only the surface the
    channels exercise — Python duck typing stands in for the TS structural
    interface.)"""

    def __init__(
        self,
        scripts: list[list[SessionSignal]],
        settle: ConductorState | None = None,
    ) -> None:
        self._scripts = scripts
        self._settle = settle
        self._handlers: list[SignalHandler] = []
        self._turn = 0
        self._current = state_of("idle")

    def _emit(self, signal: SessionSignal) -> None:
        for handler in list(self._handlers):
            handler(signal)

    async def submit(self, input: str) -> ConductorState:
        script = self._scripts[self._turn] if self._turn < len(self._scripts) else []
        self._turn += 1
        for signal in script:
            self._emit(signal)
        self._current = self._settle if self._settle is not None else state_of("idle")
        return self._current

    def subscribe(self, handler: SignalHandler) -> Callable[[], None]:
        self._handlers.append(handler)

        def unsubscribe() -> None:
            if handler in self._handlers:
                self._handlers.remove(handler)

        return unsubscribe

    def abort(self) -> None:
        self._current = state_of("faulted")

    def snapshot(self) -> ConductorState:
        return self._current

    async def resume(self, sessionId: str) -> None:
        return None

    def cycle_model(self, id: str) -> None:
        self._current = replace(self._current, modelId=id)


class CaptureSink:
    """A writable sink that records every written chunk into a list."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, chunk: str) -> bool:
        self.lines.append(chunk)
        return True


# ---------------------------------------------------------------------------
# 1. NDJSON framer
# ---------------------------------------------------------------------------


class TestNdjsonFramer:
    async def test_round_trips_a_value_containing_u2028_and_u2029(self) -> None:
        """The regression: U+2028/U+2029 are legal in a JSON string but break
        a naive line splitter — Python ``json.dumps`` does NOT escape them."""
        value = {"text": f"before{LINE_SEP}middle{PARA_SEP}after"}
        line = encode_line(value)

        # The encoded line carries no raw separators, one trailing newline.
        assert LINE_SEP not in line
        assert PARA_SEP not in line
        assert line.endswith("\n")
        assert line.index("\n") == len(line) - 1

        # It decodes back to the original value, separators intact.
        decoded = await _collect(_from_chunks([line]))
        assert decoded == [value]

    async def test_reassembles_a_value_split_across_chunk_boundaries(self) -> None:
        a = encode_line({"n": 1, "s": f"alpha{LINE_SEP}omega"})
        b = encode_line({"n": 2, "s": "plain"})
        whole = a + b

        # Slice the combined stream into tiny 3-char chunks (mid-line splits).
        chunks = [whole[i : i + 3] for i in range(0, len(whole), 3)]
        decoded = await _collect(_from_chunks(chunks))
        assert decoded == [
            {"n": 1, "s": f"alpha{LINE_SEP}omega"},
            {"n": 2, "s": "plain"},
        ]

        # Python pin (plan rule 8): byte chunks sliced mid-rune are
        # reassembled by the incremental UTF-8 decoder, not corrupted.
        c = encode_line({"emoji": "héllo→🚀"})
        data = c.encode("utf-8")
        byte_chunks = [data[i : i + 3] for i in range(0, len(data), 3)]
        decoded_bytes = await _collect(_from_chunks(byte_chunks))
        assert decoded_bytes == [{"emoji": "héllo→🚀"}]


# ---------------------------------------------------------------------------
# 2. Oneshot channel
# ---------------------------------------------------------------------------


def _context_for(conductor: ScriptedConductor) -> tuple[ChannelContext, list[str]]:
    sink = CaptureSink()
    ctx = ChannelContext(
        conductor=conductor,  # type: ignore[arg-type]
        out=sink,
        framer=ndjson_framer,
        dialog=inert_dialog,
    )
    return ctx, sink.lines


class TestOneshotChannel:
    async def test_text_strategy_emits_the_accumulated_answer_as_one_clean_line(self) -> None:
        conductor = ScriptedConductor(
            scripts=[
                [
                    TextSignal(delta="Hello, "),
                    TextSignal(delta="world"),
                    TurnEndSignal(usage=create_zero_usage()),
                ]
            ],
            settle=state_of("idle"),
        )
        ctx, lines = _context_for(conductor)

        code = await run_oneshot(ctx, OneshotRequest(shape="text", prompts=("hi",)))

        assert code == 0
        assert lines == ["Hello, world\n"]

    async def test_text_strategy_returns_exit_code_1_on_a_faulted_settlement(self) -> None:
        conductor = ScriptedConductor(
            scripts=[[TextSignal(delta="partial")]],
            settle=state_of("faulted"),
        )
        ctx, lines = _context_for(conductor)

        code = await run_oneshot(ctx, OneshotRequest(shape="text", prompts=("go",)))

        assert code == 1
        assert lines == ["partial\n"]

    async def test_ndjson_strategy_streams_start_signal_and_end_frames(self) -> None:
        conductor = ScriptedConductor(
            scripts=[
                [
                    TextSignal(delta="x"),
                    ToolStartSignal(id="t1", name="bash"),
                ]
            ],
            settle=state_of("idle"),
        )
        ctx, lines = _context_for(conductor)

        code = await run_oneshot(ctx, OneshotRequest(shape="ndjson", prompts=("run",)))

        assert code == 0
        frames = [json.loads(line) for line in lines]
        assert [frame["name"] for frame in frames] == ["start", "text", "tool_start", "end"]
        assert all(frame["type"] == "signal" for frame in frames)
        assert frames[1]["body"] == {"kind": "text", "delta": "x"}


# ---------------------------------------------------------------------------
# 3. Link server <-> generated driver
# ---------------------------------------------------------------------------


def _connect(conductor: ScriptedConductor) -> tuple[Any, Any, Callable[[], Any]]:
    """Wire a server and a driver back to back over two in-memory pipes."""
    to_server = make_pipe()  # driver.out -> server.in
    to_driver = make_pipe()  # server.out -> driver.in

    server = create_link_server(
        SESSION_OPS,
        conductor,  # type: ignore[arg-type]
        LinkServerIo(in_=to_server.source, out=to_driver.sink),
    )
    driver = create_link_driver(LinkDriverIo(in_=to_driver.source, out=to_server.sink))

    async def shutdown() -> None:
        to_server.end()
        await server.done
        to_driver.end()
        driver.close()
        await driver.done

    return server, driver, shutdown


class TestLinkServerDriver:
    async def test_driver_submit_round_trips_through_the_server_op(self) -> None:
        settle = state_of("idle", "mock/m")
        conductor = ScriptedConductor(scripts=[[]], settle=settle)
        _server, driver, shutdown = _connect(conductor)

        snapshot: LinkSnapshot = await driver.client.submit({"input": "do a thing"})

        assert snapshot == project_snapshot(settle)
        await shutdown()

    async def test_snapshot_op_round_trips_with_no_params(self) -> None:
        conductor = ScriptedConductor(scripts=[], settle=state_of("idle"))
        _server, driver, shutdown = _connect(conductor)

        snapshot: LinkSnapshot = await driver.client.snapshot()

        # The scripted conductor reports its initial idle state until a turn runs.
        assert snapshot == project_snapshot(state_of("idle"))
        await shutdown()

    async def test_an_unknown_method_yields_a_json_rpc_error_reply(self) -> None:
        conductor = ScriptedConductor(scripts=[], settle=state_of("idle"))
        _server, driver, shutdown = _connect(conductor)

        with pytest.raises(LinkRequestError):
            await driver.client.noSuchMethod({})
        with pytest.raises(LinkRequestError) as failure:
            await driver.client.noSuchMethod({})
        assert failure.value.code == -32601

        await shutdown()
