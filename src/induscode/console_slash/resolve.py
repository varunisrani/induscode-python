"""Slash line resolution — parse a typed line, then match it against the registry.

Port of TS ``src/console/slash/resolve.ts``. This module is the pure front
half of the slash subsystem: it takes the raw string a user typed into the
composer and decides three things, in order:

1. **Is this a slash line at all?** A line is a slash invocation only when
   its first non-blank character is ``/`` and what follows is a
   command-shaped token (so a bare ``/`` or a ``/path/to/file`` literal is
   *not* hijacked as a command). :func:`parse_slash` reports this without
   consulting the registry.
2. **Which command does the token resolve to?** :func:`resolve_slash` folds
   a :class:`~induscode.console_slash.contract.SlashRegistry` in: it splits
   the line into a name and a trailing argument string, then resolves the
   name (and its aliases) through the registry's index. Resolution is
   case-insensitive on the command token.
3. **What should the dispatcher do?** The result is a discriminated
   :data:`SlashResolution`: :class:`NotSlash` (treat as a normal prompt /
   bash escape), :class:`Match` (run this command with these args), or
   :class:`Miss` (it looked like a command but no row owns the token — fall
   through to templates, plugin commands, or a literal prompt).

Nothing here touches the TUI, the conductor, or I/O — the whole module is a
pair of pure functions over a string and a registry. The effectful half
(actually calling a command's ``run``) is the dispatcher's job.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import ClassVar, Final, Literal, TypeAlias

from .contract import SlashCommand, SlashRegistry

__all__ = [
    "Match",
    "Miss",
    "NotSlash",
    "SLASH_PREFIX",
    "SlashLine",
    "SlashResolution",
    "looks_like_slash",
    "parse_slash",
    "resolve_slash",
]


# ---------------------------------------------------------------------------
# The parsed shape of a slash line
# ---------------------------------------------------------------------------


#: The leading character that marks a line as a slash invocation.
#:
#: A single constant so the prefix is defined in exactly one place and the
#: tests assert against the same literal the parser reads.
SLASH_PREFIX: Final = "/"


@dataclass(frozen=True, slots=True)
class SlashLine:
    """The lexical split of a slash line into its command token and argument
    tail.

    Produced by :func:`parse_slash` before the registry is consulted, so the
    two concerns — "did the user type a command-shaped line" and "does a
    command own that token" — stay separable. ``name`` is the bare token with
    no leading slash and folded to lower case for case-insensitive matching;
    ``args`` is everything after the first run of whitespace, with the single
    separating space removed but interior spacing preserved.
    """

    # The command token, lower-cased, without the leading slash.
    name: str
    # The trailing argument string (may be empty), interior spacing preserved.
    args: str


#: The shape a command token must have: it starts with an ASCII letter and
#: then carries only letters, digits, hyphens, or a single namespacing colon
#: (e.g. ``model``, ``scoped-models``, ``skill:lint``). A second slash
#: anywhere in the token disqualifies the line, which is what tells a command
#: apart from a filesystem path. The token runs to the first whitespace or
#: end-of-line. (Pattern kept verbatim from the TS source.)
_COMMAND_TOKEN: Final = re.compile(r"^[a-zA-Z][a-zA-Z0-9:-]*(?:\s|$)")

#: First-whitespace finder for the token/args split (TS ``body.search(/\s/)``).
_WHITESPACE: Final = re.compile(r"\s")


def looks_like_slash(input: str) -> bool:
    """Whether a typed line is shaped like a slash command at all.

    A line qualifies only when, after trimming leading blanks, it begins with
    the :data:`SLASH_PREFIX` *and* what follows up to the first whitespace is
    a clean command token. This deliberately rejects a lone ``/``, a
    ``//comment``, and a ``/usr/local/bin`` style path (whose embedded slash
    breaks the token shape) so those reach the prompt untouched.

    :param input: the raw composer line
    """
    trimmed = input.lstrip()
    if not trimmed.startswith(SLASH_PREFIX):
        return False
    return _COMMAND_TOKEN.match(trimmed[len(SLASH_PREFIX) :]) is not None


def parse_slash(input: str) -> SlashLine | None:
    """Split a slash line into its :class:`SlashLine` token/argument pair, or
    ``None`` when the line is not shaped like a command.

    The token runs from just after the slash up to the first whitespace (or
    end-of-line); the argument tail is whatever follows that whitespace,
    trimmed only at its outer edges. The token is lower-cased so resolution
    can be case-insensitive without the caller pre-normalising.

    :param input: the raw composer line
    """
    if not looks_like_slash(input):
        return None
    body = input.lstrip()[len(SLASH_PREFIX) :]
    gap = _WHITESPACE.search(body)
    if gap is None:
        return SlashLine(name=body.lower(), args="")
    return SlashLine(
        name=body[: gap.start()].lower(),
        args=body[gap.start() + 1 :].strip(),
    )


# ---------------------------------------------------------------------------
# Resolving a parsed line against the registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NotSlash:
    """The line is not a command invocation; the dispatcher should hand it on
    as a normal prompt (or a ``!``/``!!`` bash escape)."""

    kind: ClassVar[Literal["not-slash"]] = "not-slash"


@dataclass(frozen=True, slots=True)
class Match:
    """The token resolved to ``command``; run it with ``args`` (the raw
    trailing string) via a
    :class:`~induscode.console_slash.contract.SlashContext`."""

    kind: ClassVar[Literal["match"]] = "match"
    command: SlashCommand
    args: str


@dataclass(frozen=True, slots=True)
class Miss:
    """The line *was* command-shaped but no row owns the token; the dispatcher
    falls through to templates / plugin commands / a literal prompt. The
    offending ``name`` is reported so a caller can surface "unknown command"."""

    kind: ClassVar[Literal["miss"]] = "miss"
    name: str


#: The outcome of resolving a typed line against a registry
#: (TS ``SlashResolution``).
SlashResolution: TypeAlias = NotSlash | Match | Miss


def resolve_slash(input: str, registry: SlashRegistry) -> SlashResolution:
    """Resolve a raw composer line against the registry to a
    :data:`SlashResolution`.

    Parses the line (:func:`parse_slash`); a non-command line resolves to
    :class:`NotSlash`. A command-shaped line's token is looked up in the
    registry index (which already carries both canonical names and aliases),
    yielding :class:`Match` with the owning command and the raw argument
    string, or :class:`Miss` when no row claims the token.

    This is the single entry point a dispatcher calls; it performs no effects.

    :param input:    the raw composer line
    :param registry: the registry to resolve against
    """
    line = parse_slash(input)
    if line is None:
        return NotSlash()

    command = registry.index.get(line.name)
    if command is None:
        return Miss(name=line.name)

    return Match(command=command, args=line.args)
