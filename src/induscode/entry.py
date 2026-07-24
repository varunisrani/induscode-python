"""Process entry point — the console script ``pindus`` / ``induscode``
launches (port of TS ``src/entry.ts``).

Responsibilities, in order:

1. Install exactly one logging filter that suppresses the transport-layer
   ``[MCP]`` noise the MCP stack emits (unless the brand's debug env var is
   set, in which case nothing is filtered).
2. Hand the sliced ``argv`` to :func:`induscode.boot.boot` and adopt its
   resolved exit code.

Port notes
----------
- The TS entry set ``process.title`` to the primary bin name; Python has no
  portable process titling without a third-party dependency
  (``setproctitle``), so it is deliberately skipped (same decision as the
  framework port).
- The TS ``import.meta`` program-entry guard (so importing the module does
  not boot) is the console-script boundary here: importing
  :mod:`induscode.entry` runs nothing; only the ``[project.scripts]`` shim
  :func:`run` boots.
- The TS console filter wrapped ``console.log`` / ``console.error``; the
  Python entry installs a :class:`logging.Filter` on the root logger instead
  (no monkey-patching). Stream-level chatter during ``--mcp`` connects is
  scope-silenced by the session assembly
  (:mod:`induscode.boot.runners.session`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from collections.abc import Sequence
from typing import Final

from induscode.workspace import BRAND

__all__ = ["main", "run"]

#: Substring marking a transport-layer MCP log line we filter from the logs.
_MCP_NOISE_MARKER: Final[str] = "[MCP]"


class _McpNoiseFilter(logging.Filter):
    """Drops any log record whose rendered message carries the
    :data:`_MCP_NOISE_MARKER`, keeping the user's terminal clean of MCP
    transport chatter."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            return _MCP_NOISE_MARKER not in record.getMessage()
        except Exception:
            return True


#: One-shot guard so repeated calls (or a re-import) install the filter once.
_noise_filter_installed: bool = False


def _install_mcp_noise_filter() -> None:
    """Install the single, idempotent ``[MCP]`` log-noise filter on the root
    logger. When the brand's debug env var is set the install is a no-op
    (everything passes), so diagnostics are never hidden during debugging."""
    global _noise_filter_installed
    if _noise_filter_installed:
        return
    _noise_filter_installed = True

    if os.environ.get(BRAND.env_debug):
        return
    logging.getLogger().addFilter(_McpNoiseFilter())


def main(argv: Sequence[str] | None = None) -> int:
    """Process-level entry. Returns the exit code instead of raising
    ``SystemExit`` so tests can call it directly.

    :param argv: the already-sliced argument vector; defaults to
        ``sys.argv[1:]``
    """
    args = list(argv) if argv is not None else sys.argv[1:]
    _install_mcp_noise_filter()

    # Imported here (not at module top) so `import induscode.entry` stays
    # side-effect-light; the boot package pulls in the full launch surface.
    from induscode.boot import boot

    return asyncio.run(boot(args))


def run() -> None:
    """The ``[project.scripts]`` shim — translate :func:`main` into an exit.

    A ``BrokenPipeError`` (the reader of our stdout — e.g. ``| head`` — went
    away) is treated as a clean early-terminated run, matching the Node
    entry's silent-EPIPE behavior: stdout is parked on ``/dev/null`` so the
    interpreter's shutdown flush cannot re-raise, and the process exits 0.
    """
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        code = 0
    sys.exit(code)
