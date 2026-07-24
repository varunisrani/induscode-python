"""Oneshot channel — a single non-interactive run to settlement
(port of TS ``src/channels/oneshot.ts``).

Replaces the print mode. Given a
:class:`~induscode.channels.contract.ChannelContext` and a
:class:`~induscode.channels.contract.OneshotRequest`, it submits every prompt
to the conductor in order, streams the answer to the channel sink, and
resolves a process exit code.

The shape (clean final text vs a streamed NDJSON event log) is chosen by
selecting an :class:`~induscode.channels.contract.OneshotStrategy` object
rather than branching on a flag through the runner body: each strategy
supplies an optional ``on_start``, an optional ``on_signal``, and a mandatory
``finish`` that turns the settled state into the exit code. The runner itself
is shape-agnostic — it subscribes the strategy to the conductor signal
stream, runs the prompts, and hands the final state to ``finish``.
"""

from __future__ import annotations

import inspect
from typing import Any, Final, Mapping

from induscode.channels.contract import (
    ChannelContext,
    ConductorState,
    DialogBridge,
    OneshotRequest,
    OneshotShape,
    OneshotStrategy,
    signal_to_wire,
)
from induscode.conductor.contract import SessionSignal
from induscode.conductor.serialize import message_to_dict

__all__ = [
    "inert_dialog",
    "run_oneshot",
]


class _InertDialog:
    """A dialog bridge for a non-interactive oneshot run: no driver is
    attached to answer a question, so every ``ask`` resolves immediately with
    its caller-supplied fallback and every ``tell`` is dropped. Keeps the
    agent from wedging on a prompt during a headless single run while never
    writing dialog frames to the sink."""

    async def ask(self, kind: str, payload: Any, fallback: Any) -> Any:
        return fallback

    def tell(self, kind: str, payload: Any = None) -> None:
        # Fire-and-forget with no listener: intentionally discarded.
        return None


#: The shared inert bridge instance (TS frozen ``inertDialog``).
inert_dialog: Final[DialogBridge] = _InertDialog()


#: Exit code for a clean settlement.
_EXIT_OK: Final[int] = 0

#: Exit code for a faulted settlement.
_EXIT_FAULT: Final[int] = 1


def _exit_code_for(state: ConductorState) -> int:
    """Pick the exit code from a settled :class:`ConductorState`: a faulted
    phase is a failure, anything else is success. Shared by both strategies so
    the success rule lives in one place."""
    return _EXIT_FAULT if state.phase == "faulted" else _EXIT_OK


def _text_strategy() -> OneshotStrategy:
    """The text strategy: accumulate streamed answer text and emit it once,
    clean.

    ``on_signal`` collects every ``text`` delta into a buffer; ``finish``
    writes the accumulated answer as a single trailing line (so a caller
    capturing stdout gets the final answer, not a token-by-token dribble) and
    returns the exit code. Thinking deltas, tool frames, and bookkeeping
    signals are ignored.
    """
    parts: list[str] = []

    def on_signal(signal: SessionSignal, ctx: ChannelContext) -> None:
        if signal.kind == "text":
            parts.append(signal.delta)  # type: ignore[union-attr]

    def finish(state: ConductorState, ctx: ChannelContext) -> int:
        answer = "".join(parts)
        ctx.out.write(answer if answer.endswith("\n") else answer + "\n")
        return _exit_code_for(state)

    return OneshotStrategy(finish=finish, on_signal=on_signal)


def _ndjson_strategy() -> OneshotStrategy:
    """The NDJSON strategy: stream every conductor signal as one framed line.

    ``on_start`` emits an opening frame announcing the run; ``on_signal``
    frames each :data:`SessionSignal` (projected through ``signal_to_wire``)
    via the shared framer; ``finish`` emits a closing frame carrying the
    settled phase and usage, then returns the exit code. Every line is
    separator-safe by construction (the framer escapes the two Unicode line
    separators).
    """

    def on_start(ctx: ChannelContext) -> None:
        ctx.out.write(ctx.framer.encode_line({"type": "signal", "name": "start", "body": {}}))

    def on_signal(signal: SessionSignal, ctx: ChannelContext) -> None:
        ctx.out.write(
            ctx.framer.encode_line(
                {"type": "signal", "name": signal.kind, "body": signal_to_wire(signal)}
            )
        )

    def finish(state: ConductorState, ctx: ChannelContext) -> int:
        body: dict[str, Any] = {
            "phase": state.phase,
            "usage": message_to_dict(state.usage),
        }
        # TS framed `fault: undefined` away via JSON.stringify; omit None here.
        if state.fault is not None:
            body["fault"] = message_to_dict(state.fault)
        ctx.out.write(ctx.framer.encode_line({"type": "signal", "name": "end", "body": body}))
        return _exit_code_for(state)

    return OneshotStrategy(finish=finish, on_start=on_start, on_signal=on_signal)


#: The strategy table: one entry per :data:`OneshotShape`. Selecting a shape
#: is looking up its row, not threading an ``if`` through the runner.
_STRATEGIES: Final[Mapping[OneshotShape, Any]] = {
    "text": _text_strategy,
    "ndjson": _ndjson_strategy,
}


async def run_oneshot(ctx: ChannelContext, opts: OneshotRequest) -> int:
    """Run one non-interactive request to settlement.

    Selects the :class:`OneshotStrategy` for ``opts.shape``, subscribes it to
    the conductor signal stream, runs ``on_start``, then submits each prompt
    in order and awaits its settlement. The state from the final prompt is
    handed to the strategy's ``finish``, whose return value is the resolved
    exit code. The subscription is always torn down before returning.

    :param ctx: the channel context (conductor, sink, framer, dialog) — fully
        injected
    :param opts: the request: output shape, the prompts to run, and any images
    :returns: the process exit code (0 on a clean settlement, 1 on a fault)
    """
    strategy: OneshotStrategy = _STRATEGIES[opts.shape]()

    def relay(signal: SessionSignal) -> None:
        if strategy.on_signal is not None:
            strategy.on_signal(signal, ctx)

    unsubscribe = ctx.conductor.subscribe(relay)
    try:
        if strategy.on_start is not None:
            started = strategy.on_start(ctx)
            if inspect.isawaitable(started):
                await started

        state: ConductorState = ctx.conductor.snapshot()
        for prompt in opts.prompts:
            state = await ctx.conductor.submit(prompt)

        finished = strategy.finish(state, ctx)
        if inspect.isawaitable(finished):
            finished = await finished
        return int(finished)
    finally:
        unsubscribe()
