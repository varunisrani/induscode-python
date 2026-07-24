"""Slash framework contracts — the frozen types the registry, resolver, and
every command group are written against.

Port of the slash portion of TS ``src/console/contract.ts`` (the
``SlashOutcome`` / ``SlashContext`` / ``SlashCommand`` / ``SlashRegistry``
types). Discriminated unions become frozen dataclasses carrying ``ClassVar``
``Literal`` kind tags (the framework house style); the rest are mechanical
snake_case renames.

Two deliberate deltas from the TS shape, both locked by the port plan:

- **All ``run`` callables are async.** TS allowed
  ``SlashOutcome | Promise<SlashOutcome>``; the Python dispatcher awaits one
  uniform calling convention (``async def run(ctx) -> SlashOutcome``), which
  makes busy→info status sequences deterministic and lets tests flush with
  ``await asyncio.sleep(0)`` instead of ``setTimeout(0)``.
- **:class:`SlashContext` is a dataclass of callables**, not an interface of
  methods: a scripted recorder test builds one from plain lambdas, mirroring
  the TS recorder-fake ergonomics 1:1.

Cross-milestone notes: ``conductor`` is typed :data:`typing.Any` until the
``SessionConductor`` protocol lands with M2 (``induscode.conductor``); the
``dispatch`` event union and the ``ModalKind`` literal belong to the M5
console contract — here ``open_modal`` takes the kind as ``str`` through the
:class:`OpenModal` protocol so the framework stays a pure M1 leaf.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal, Protocol, TypeAlias

from indusagi.react_ink import StatusMessage, UiDisplayBlock

__all__ = [
    "Handled",
    "OpenModal",
    "Prompt",
    "SlashCommand",
    "SlashContext",
    "SlashOutcome",
    "SlashRegistry",
    "SlashRun",
    "Unknown",
]


# ---------------------------------------------------------------------------
# SlashOutcome — what a handler reports back to the dispatcher
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Handled:
    """The command ran; nothing further is needed."""

    kind: ClassVar[Literal["handled"]] = "handled"


@dataclass(frozen=True, slots=True)
class Prompt:
    """The command produced text to be submitted as a normal turn."""

    kind: ClassVar[Literal["prompt"]] = "prompt"
    text: str


@dataclass(frozen=True, slots=True)
class Unknown:
    """The command name did not match; the dispatcher falls through to
    templates / plugin commands / a literal prompt."""

    kind: ClassVar[Literal["unknown"]] = "unknown"


#: The result a :attr:`SlashCommand.run` resolves to (TS ``SlashOutcome``).
SlashOutcome: TypeAlias = Handled | Prompt | Unknown


# ---------------------------------------------------------------------------
# SlashContext — the command's whole world
# ---------------------------------------------------------------------------


class OpenModal(Protocol):
    """Raise a modal overlay: ``open_modal(kind, payload=None)``.

    ``kind`` is one of the console's ``ModalKind`` literals (M5 contract);
    ``payload`` is opaque at this layer — each dialog narrows it at its own
    boundary, exactly as the TS contract left it ``unknown``.
    """

    def __call__(self, kind: str, payload: object | None = None) -> None: ...


@dataclass(frozen=True, slots=True)
class SlashContext:
    """The capabilities a :attr:`SlashCommand.run` is handed to act on the
    console (TS ``SlashContext``).

    The context is the command's whole world: it drives the session
    conductor, mutates UI state through ``dispatch``, raises overlays, and
    surfaces status. Keeping every effect behind this object keeps handlers
    pure with respect to the TUI host and lets tests pass a scripted fake
    built from plain recording lambdas.
    """

    # The raw argument string after the command name (may be empty).
    args: str
    # The session this console drives (SessionConductor; protocol lands M2).
    conductor: Any
    # Dispatch a reducer event to mutate console state (ConsoleEvent union
    # lands with the M5 console contract; opaque here).
    dispatch: Callable[[Any], None]
    # Raise a modal overlay.
    open_modal: OpenModal
    # Drop the active overlay.
    close_modal: Callable[[], None]
    # Ask the host process to leave the interactive console (/quit, /exit).
    request_exit: Callable[[], None]
    # Show a transient status message.
    set_status: Callable[[StatusMessage], None]
    # Replace the composer buffer (e.g. to pre-fill a follow-up).
    set_buffer: Callable[[str], None]
    # Append an out-of-band display block.
    append_block: Callable[[UiDisplayBlock], None]


# ---------------------------------------------------------------------------
# SlashCommand — one row in the registry
# ---------------------------------------------------------------------------


#: The uniform handler signature: every command is ``async`` and the
#: dispatcher awaits it (locked cross-cutting rule; see module docstring).
SlashRun: TypeAlias = Callable[["SlashContext"], Awaitable[SlashOutcome]]


@dataclass(frozen=True, slots=True)
class SlashCommand:
    """One row in the slash registry (TS ``SlashCommand``).

    A command is pure data plus a ``run``: ``name`` is its canonical token
    (without the leading slash), ``summary`` is the one-line description the
    completion window shows, ``aliases`` are alternate tokens, and ``family``
    groups related commands for listing. ``run`` performs the effect through
    a :class:`SlashContext`.
    """

    # Canonical command token, without the leading slash.
    name: str
    # One-line description shown in the completion window.
    summary: str
    # Execute the command against the console (always awaited).
    run: SlashRun
    # Alternate tokens that resolve to this command.
    aliases: tuple[str, ...] = ()
    # The family this command belongs to, for grouped listing.
    family: str | None = None
    # Whether the command accepts a trailing argument string.
    takes_args: bool = False


# ---------------------------------------------------------------------------
# SlashRegistry — the resolved command table
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SlashRegistry:
    """The registry the dispatcher resolves a typed slash line against
    (TS ``SlashRegistry``).

    A flat, ordered list of :class:`SlashCommand` rows plus a derived index.
    The dispatcher walks the list once (the index is the fast path for
    exact/alias lookups), so adding a command is appending a row — never
    editing a branch. Built by :func:`induscode.console_slash.build_registry`;
    never assembled by hand.
    """

    # Every registered command, in listing order.
    commands: tuple[SlashCommand, ...]
    # Name/alias → command, for O(1) exact resolution (read-only mapping).
    index: Mapping[str, SlashCommand]
