"""Slash registry assembly — fold a command list into the resolved registry.

Port of TS ``src/console/slash/registry.ts``. The slash subsystem keeps
exactly one hand-maintained list of commands (the catalog, assembled by the
M5 console's explicit ``build_catalog``); everything a consumer needs to
resolve, complete, or list a command is *derived* from that list here:

- :func:`build_registry` indexes the list by canonical name *and* by every
  alias, so :func:`induscode.console_slash.resolve.resolve_slash` is an O(1)
  mapping lookup rather than a scan. It also guards the one invariant a flat
  list cannot: two rows must not claim the same token (a duplicate name or
  alias is a programming error, surfaced loudly at assembly time, not
  silently shadowed).
- :func:`match_prefix` powers the completion window: given the partial token
  the user has typed, it returns the rows whose name or alias starts with it,
  in registry order.
- :func:`commands_in_family` / :func:`list_families` project the ``family``
  field for grouped listing (the ``/help`` overlay, the completion grouping).

No effects, no TUI, no conductor — the registry is a value, and these are
pure derivations over it. The dispatcher consumes the registry; it is not
built here.
"""

from __future__ import annotations

from collections.abc import Sequence
from types import MappingProxyType

from .contract import SlashCommand, SlashRegistry

__all__ = [
    "build_registry",
    "commands_in_family",
    "find_command",
    "list_families",
    "match_prefix",
    "tokens_of",
]


def tokens_of(command: SlashCommand) -> list[str]:
    """Every token a command answers to: its canonical name plus any aliases.

    The single place name/alias enumeration happens, so the index builder and
    the prefix matcher agree on what counts as "a token for this command".

    :param command: the command to enumerate tokens for
    """
    return [command.name, *command.aliases]


def build_registry(commands: Sequence[SlashCommand]) -> SlashRegistry:
    """Fold an ordered command list into a resolved :class:`SlashRegistry`.

    Preserves the input order in :attr:`SlashRegistry.commands` (it is the
    listing order the completion window and ``/help`` render in) and derives
    the :attr:`SlashRegistry.index` by mapping every token — canonical and
    alias — to its owning command. Tokens are lower-cased on the way in so
    resolution can be case-insensitive without the resolver re-normalising.

    Raises :class:`ValueError` when two rows claim the same token: a flat
    list cannot express "these names are disjoint", so the invariant is
    enforced here, at the one point the table is assembled, instead of
    letting a later row silently shadow an earlier one.

    :param commands: the ordered command list (the single source of truth)
    """
    index: dict[str, SlashCommand] = {}
    for command in commands:
        for token in tokens_of(command):
            key = token.lower()
            existing = index.get(key)
            if existing is not None and existing is not command:
                raise ValueError(
                    f'slash registry: token "{key}" is claimed by both '
                    f'"{existing.name}" and "{command.name}"'
                )
            index[key] = command
    return SlashRegistry(commands=tuple(commands), index=MappingProxyType(index))


def find_command(registry: SlashRegistry, token: str) -> SlashCommand | None:
    """Resolve a single token (canonical or alias) to its command, or ``None``.

    A thin, case-insensitive read of :attr:`SlashRegistry.index` so call
    sites do not re-implement the lower-casing the registry index expects.

    :param registry: the registry to read
    :param token:    a canonical name or alias, with or without a leading slash
    """
    bare = token[1:] if token.startswith("/") else token
    return registry.index.get(bare.lower())


def match_prefix(registry: SlashRegistry, partial: str) -> list[SlashCommand]:
    """The commands whose name or alias begins with a partial token, in
    registry order — the candidate set the completion window renders.

    Matching is case-insensitive and prefix-based against *every* token a
    command answers to, but each command appears at most once even when
    several of its tokens match. An empty partial returns the whole list (the
    bare-``/`` case where the user has opened the completion window but typed
    nothing yet).

    :param registry: the registry to search
    :param partial:  the partial command token (without a leading slash)
    """
    needle = partial.lower()
    if len(needle) == 0:
        return list(registry.commands)
    return [
        command
        for command in registry.commands
        if any(token.lower().startswith(needle) for token in tokens_of(command))
    ]


def list_families(registry: SlashRegistry) -> list[str]:
    """The distinct family labels present in the registry, in first-seen order.

    Commands without a ``family`` are omitted; the result drives the grouped
    headings in ``/help`` and the completion window.

    :param registry: the registry to scan
    """
    seen: list[str] = []
    for command in registry.commands:
        if command.family is not None and command.family not in seen:
            seen.append(command.family)
    return seen


def commands_in_family(registry: SlashRegistry, family: str) -> list[SlashCommand]:
    """The commands belonging to a family, in registry order.

    :param registry: the registry to filter
    :param family:   the family label to select
    """
    return [command for command in registry.commands if command.family == family]
