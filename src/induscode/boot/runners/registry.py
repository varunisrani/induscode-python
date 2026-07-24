"""Runner registry — the table-driven replacement for a mode ``if/else``
ladder.

Port of TS ``src/boot/runners/registry.ts``. The boot pipeline ends by
handing the resolved :class:`~..contract.Invocation` to exactly one
:class:`~..contract.Runner`. Rather than branch on the mode string at the
call site, dispatch is data: :data:`RUNNERS` lists every available runner in
priority order, and :func:`select_runner` returns the first whose
``accepts`` predicate matches. Adding or reordering modes is a one-line edit
to the table, never a change to control flow.

The interactive REPL is both first in the table and the guaranteed fallback:
if no runner claims an invocation, :func:`select_runner` returns it, so a
bare command line lands in the interactive session.
"""

from __future__ import annotations

from typing import Final

from ..contract import Invocation, Runner
from .link_runner import link_runner
from .oneshot_runner import oneshot_runner
from .repl_runner import repl_runner

__all__ = ["RUNNERS", "select_runner"]


#: Every runner the boot layer can dispatch to, in match-priority order.
#: :func:`select_runner` scans this list front-to-back and returns the first
#: accepting runner; ``repl_runner`` leads the list and also serves as the
#: default.
RUNNERS: Final[tuple[Runner, ...]] = (repl_runner, oneshot_runner, link_runner)


def select_runner(inv: Invocation) -> Runner:
    """Choose the runner for a parsed invocation.

    Returns the first runner in :data:`RUNNERS` that accepts the invocation;
    if none does, falls back to the interactive REPL runner so dispatch is
    total and a runner is always returned.
    """
    for runner in RUNNERS:
        if runner.accepts(inv):
            return runner
    return repl_runner
