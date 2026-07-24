"""Shared slash-command helpers — the small, pure toolkit every command group
is written against.

Port of TS ``src/console/slash/commands/shared.ts``. The console's slash
catalog is split into topic groups (transcript control, the workbench
pickers, the integration bridges — they land with M5). Each group is its own
module exporting a ``list[SlashCommand]``; this file holds the handful of
helpers they all lean on so the groups stay free of duplicated wiring and
the family sub-command dispatch lives in exactly one place.

Two stances every group keeps:

1. **Handlers are thin.** A ``run(ctx)`` never reaches into the TUI, the
   filesystem, or a provider SDK; every effect goes through the injected
   :class:`~induscode.console_slash.contract.SlashContext`. The handler
   decides *which* effect to raise.
2. **Families are tables, not ladders.** A command with sub-verbs (e.g.
   ``/memory status|on|off``) is built from a :class:`SubCommand` table via
   :func:`family_runner`, never a hand-written ``if``-chain.

Per the locked calling convention, every generated ``run`` — including a
:class:`SubCommand`'s — is ``async`` and awaited by the dispatcher.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final, NamedTuple

from indusagi.react_ink import StatusMessage

from .contract import Handled, SlashContext, SlashOutcome, SlashRun

__all__ = [
    "FAMILY",
    "FamilyLabels",
    "HANDLED",
    "SubCommand",
    "VerbSplit",
    "family_runner",
    "info",
    "split_verb",
    "warn",
]


# ---------------------------------------------------------------------------
# Family labels
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FamilyLabels:
    """The family labels the catalog groups commands under for ``/help`` and
    completion. Named constants (not bare strings scattered across rows) so
    the grouping a command declares and the grouping the help view renders
    cannot drift apart."""

    composio: str = "composio"
    memory: str = "memory"
    scoped_models: str = "models-for"
    # parity: `theme` is declared but the TS catalog ships no /theme command
    # (the scheme picker is reached via the settings overlay). Kept verbatim.
    theme: str = "theme"


#: The one shared label record (TS ``FAMILY``).
FAMILY: Final = FamilyLabels()


# ---------------------------------------------------------------------------
# Outcome + status helpers
# ---------------------------------------------------------------------------


#: The settled "command ran, nothing more to do" outcome.
HANDLED: Final[SlashOutcome] = Handled()


def info(text: str) -> StatusMessage:
    """Mint an info-tone status toast."""
    return StatusMessage(kind="info", text=text)


def warn(text: str) -> StatusMessage:
    """Mint a warning-tone status toast (used for usage hints on bad args)."""
    return StatusMessage(kind="warning", text=text)


# ---------------------------------------------------------------------------
# Family sub-command dispatch (table, not ladder)
# ---------------------------------------------------------------------------


class VerbSplit(NamedTuple):
    """The (verb, rest) pair :func:`split_verb` returns; unpacks in place."""

    verb: str
    rest: str


#: First-whitespace finder for the verb/rest split (TS ``trimmed.search(/\s/)``).
_WHITESPACE: Final = re.compile(r"\s")


def split_verb(args: str) -> VerbSplit:
    """Split a family command's argument string into a leading sub-command
    verb and the remainder, both trimmed. An empty argument string yields an
    empty verb so a family command can show its own usage when invoked bare.

    :param args: the raw trailing argument string from ``SlashContext.args``
    """
    trimmed = args.strip()
    if len(trimmed) == 0:
        return VerbSplit(verb="", rest="")
    gap = _WHITESPACE.search(trimmed)
    if gap is None:
        return VerbSplit(verb=trimmed.lower(), rest="")
    return VerbSplit(
        verb=trimmed[: gap.start()].lower(),
        rest=trimmed[gap.start() + 1 :].strip(),
    )


@dataclass(frozen=True, slots=True)
class SubCommand:
    """One sub-command of a command family — its verb, a one-line description
    for the usage list, and the thin action it runs through the
    :class:`~induscode.console_slash.contract.SlashContext`."""

    # The sub-command verb, lower-cased (e.g. `add`, `list`, `clear`).
    verb: str
    # One-line description rendered in the family's usage toast.
    describe: str
    # Run the sub-command; `rest` is the argument tail after the verb.
    run: Callable[[SlashContext, str], Awaitable[SlashOutcome]]


def family_runner(family: str, subs: Sequence[SubCommand]) -> SlashRun:
    """Build a family command's ``run`` from a sub-command table.

    The family handler is a single thin coroutine function whose branch
    structure is *generated* from the table: it splits the verb, looks it up,
    and awaits the matching action — falling back to a usage toast (assembled
    from the table's descriptions) when the verb is missing or unknown.

    :param family: the family label, used in the usage header
    :param subs:   the sub-command table for this family
    """
    table = {sub.verb: sub for sub in subs}

    def usage() -> StatusMessage:
        return warn(
            f"/{family} expects: "
            + ", ".join(f"{sub.verb} ({sub.describe})" for sub in subs)
        )

    async def run(ctx: SlashContext) -> SlashOutcome:
        verb, rest = split_verb(ctx.args)
        if len(verb) == 0:
            ctx.set_status(usage())
            return HANDLED
        sub = table.get(verb)
        if sub is None:
            ctx.set_status(warn(f'/{family}: unrecognised action "{verb}".'))
            ctx.set_status(usage())
            return HANDLED
        return await sub.run(ctx, rest)

    return run
