"""Runner: ``link`` — headless JSON-RPC link for a driving parent process.

Port of TS ``src/boot/runners/link-runner.ts``. Drives the link channel: it
assembles a :class:`~induscode.conductor.SessionConductor` for the invocation
and serves the declarative :data:`~induscode.channels.SESSION_OPS` registry
over the process stdio pair via
:func:`~induscode.channels.create_link_server`. Every framed request is
dispatched through the registry (data-driven, not a command switch) and the
reply is framed back; the runner resolves the success exit code once the
inbound stream ends.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator
from typing import Final

from induscode.channels import SESSION_OPS, WritableLine, create_link_server
from induscode.channels.link import LinkServerIo

from ..contract import BootContext, Invocation, Runner
from .session import build_session_conductor

__all__ = ["link_runner"]

#: Exit code returned once the link stream ends cleanly.
_EXIT_OK: Final[int] = 0


class _Stdout:
    """A :class:`~induscode.channels.WritableLine` backed by the process
    standard output stream (flushed per frame — a driving parent reads the
    pipe line by line)."""

    def write(self, chunk: str) -> object:
        sys.stdout.write(chunk)
        sys.stdout.flush()
        return True


#: The shared stdout sink.
STDOUT: Final[WritableLine] = _Stdout()


async def _stdin_chunks() -> AsyncIterator[bytes]:
    """The process stdin as an async chunk stream (the
    :data:`~induscode.channels.ReadableChunks` shape). Blocking reads are
    pushed onto the default executor so the event loop — and with it the
    concurrently-dispatched request handlers — keeps running between
    frames."""
    loop = asyncio.get_running_loop()
    stdin = sys.stdin.buffer
    while True:
        chunk = await loop.run_in_executor(None, stdin.read1, 65536)
        if not chunk:
            return
        yield chunk


def _accepts(inv: Invocation) -> bool:
    return inv.mode == "link"


async def _run(ctx: BootContext) -> int:
    """Assemble the conductor, start a link server reading framed requests
    from stdin and writing framed replies to stdout, and resolve the success
    exit code when the inbound stream is exhausted."""
    conductor = await build_session_conductor(ctx)
    server = create_link_server(
        SESSION_OPS,
        conductor,
        LinkServerIo(in_=_stdin_chunks(), out=STDOUT),
    )
    await server.done
    return _EXIT_OK


#: The headless-link runner row: accepts invocations whose resolved mode is
#: ``link``.
link_runner: Final[Runner] = Runner(id="link", accepts=_accepts, run=_run)
