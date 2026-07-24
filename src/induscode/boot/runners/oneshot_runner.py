"""Runner: ``oneshot`` — single non-interactive request to stdout.

Port of TS ``src/boot/runners/oneshot-runner.ts``. Drives the oneshot
channel: it assembles a :class:`~induscode.conductor.SessionConductor` for
the invocation, builds a :class:`~induscode.channels.ChannelContext` over the
process stdout (clean text, or a streamed NDJSON event log), runs every
prompt to settlement via :func:`~induscode.channels.run_oneshot`, and
resolves the channel exit code. The output shape is NDJSON when the
invocation carries a ``json`` flag, otherwise clean text.
"""

from __future__ import annotations

import sys
from typing import Final

from induscode.channels import (
    ChannelContext,
    OneshotRequest,
    OneshotShape,
    WritableLine,
    inert_dialog,
    ndjson_framer,
    run_oneshot,
)

from ..contract import BootContext, Invocation, Runner
from .session import build_session_conductor, oneshot_prompts

__all__ = ["oneshot_runner"]

#: Exit code returned when no request text was supplied to run.
_EXIT_NO_INPUT: Final[int] = 2


class _Stdout:
    """A :class:`~induscode.channels.WritableLine` backed by the process
    standard output stream (flushed per chunk so a parent capturing the pipe
    sees frames promptly)."""

    def write(self, chunk: str) -> object:
        sys.stdout.write(chunk)
        sys.stdout.flush()
        return True


#: The shared stdout sink.
STDOUT: Final[WritableLine] = _Stdout()


def _shape_of(inv: Invocation) -> OneshotShape:
    """Select the output shape: NDJSON when a ``json`` flag is set, else
    clean text."""
    raw = inv.flags.get("json")
    return "ndjson" if raw is True or raw == "true" else "text"


def _accepts(inv: Invocation) -> bool:
    return inv.mode == "oneshot"


async def _run(ctx: BootContext) -> int:
    """Assemble the conductor and channel context, then delegate the run to
    :func:`~induscode.channels.run_oneshot` and return its exit code. With no
    request text it writes a short notice and exits non-zero rather than
    mounting an empty run."""
    prompts = oneshot_prompts(ctx)
    if len(prompts) == 0:
        sys.stderr.write("oneshot: no request text supplied\n")
        return _EXIT_NO_INPUT

    conductor = await build_session_conductor(ctx)
    channel = ChannelContext(
        conductor=conductor,
        out=STDOUT,
        framer=ndjson_framer,
        dialog=inert_dialog,
    )
    request = OneshotRequest(shape=_shape_of(ctx.invocation), prompts=tuple(prompts))
    return await run_oneshot(channel, request)


#: The one-shot runner row: accepts invocations whose resolved mode is
#: ``oneshot``.
oneshot_runner: Final[Runner] = Runner(id="oneshot", accepts=_accepts, run=_run)
