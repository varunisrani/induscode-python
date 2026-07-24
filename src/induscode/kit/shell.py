"""Shell kit — POSIX shell-argument quoting and command assembly.

A leaf utility for safely turning argument strings into a single shell line.
The agent shells out to provisioned binaries (fd / rg) and to user commands;
any argument carrying a space, a glob, a quote, or a metacharacter must be
quoted so the shell passes it through as one literal token rather than
re-parsing it.

The strategy is the conventional POSIX one: wrap the argument in single
quotes and escape any embedded single quote by closing the quote, emitting an
escaped quote, and reopening — ``it's`` becomes ``'it'\\''s'``. Inside single
quotes the shell treats every other character literally, so this is robust
against spaces, ``$``, backticks, ``*``, ``;``, newlines, and the rest.
Arguments that contain only safe characters are passed through unquoted to
keep the rendered line readable.

Pure and framework-agnostic: no process spawn, no environment, no I/O.

Port of TS ``src/kit/shell.ts``. Deliberately *not* :func:`shlex.quote` —
the pass-through readability rule (its safe-character class) is this module's
own, kept verbatim from the TS source.
"""

from __future__ import annotations

import re
from typing import Final, Sequence

__all__ = [
    "build_shell_command",
    "needs_quoting",
    "quote_arg",
]

# ---------------------------------------------------------------------------
# Quoting
# ---------------------------------------------------------------------------

#: The characters that are safe to leave unquoted on a POSIX shell line.
#:
#: Letters, digits, and a small set of punctuation the shell never treats
#: specially in argument position. Anything outside this class forces quoting.
#: Applied via ``fullmatch`` rather than ``^...$`` anchors: Python's ``$``
#: tolerates a trailing newline, which would wrongly classify ``"foo\n"`` as
#: safe — ``fullmatch`` restores the strict whole-string semantics of the TS
#: ``/^[A-Za-z0-9_@%+=:,./-]+$/``.
_SHELL_SAFE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9_@%+=:,./-]+")


def quote_arg(arg: str) -> str:
    """Quote a single argument for a POSIX shell.

    Returns the argument unchanged when it is non-empty and made up entirely
    of shell-safe characters; otherwise wraps it in single quotes, escaping
    embedded single quotes with the ``'\\''`` idiom. An empty string becomes
    ``''`` so it survives as a distinct (empty) argument rather than
    vanishing.

    :param arg: the raw argument value to quote
    """
    if len(arg) == 0:
        return "''"
    if _SHELL_SAFE.fullmatch(arg):
        return arg
    return "'" + arg.replace("'", "'\\''") + "'"


def needs_quoting(arg: str) -> bool:
    """Whether an argument would need quoting on a POSIX shell line.

    ``True`` when the value is empty or contains any character outside the
    shell-safe class. Useful for diagnostics or for deciding whether to render
    a command differently; :func:`quote_arg` applies the same test internally.

    :param arg: the raw argument value to test
    """
    return len(arg) == 0 or _SHELL_SAFE.fullmatch(arg) is None


def build_shell_command(args: Sequence[str]) -> str:
    """Assemble a list of arguments into a single space-separated shell line.

    Each element is run through :func:`quote_arg`, so the result is safe to
    hand to a shell as one command string. The argument order is preserved; an
    empty list yields an empty string.

    :param args: the command and its arguments, in invocation order
    """
    return " ".join(quote_arg(arg) for arg in args)
