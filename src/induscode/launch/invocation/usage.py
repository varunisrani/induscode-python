"""The usage renderer — generated entirely from :data:`~.flags.FLAG_SPECS`.

:func:`render_usage` produces the ``--help`` banner by walking the same
declarative flag table the reader parses against. There is no second,
hand-maintained help string; every option line is synthesised from its row
(its canonical name, its aliases, its value placeholder, and its one-line
description), grouped by the editorial :data:`~.flags.FLAG_GROUPS` sections.
Adding a flag to the table therefore adds it to the help with no further
edit, and the two can never disagree about what exists.

The renderer is pure and total: it reads only the table and returns a string.

Port note: the synopsis names the Python console script (``pindus``); the TS
build printed its own bin name there. Everything else is the TS layout
verbatim (two-space indent, 28-column signature padding, the trailing
``@file`` / ``--`` arguments note).
"""

from __future__ import annotations

from typing import Final

from .flags import FLAG_GROUPS, FLAG_SPECS, FlagGroup, GroupedFlagSpec

__all__ = ["render_usage"]


#: Two-space indent for option lines within a section.
_INDENT: Final[str] = "  "

#: Minimum column width the description is padded out to, for alignment.
_SIGNATURE_COLUMN: Final[int] = 28


def _placeholder(spec: GroupedFlagSpec) -> str:
    """The value placeholder shown after a value-bearing flag in the usage
    text. Boolean switches take no placeholder; value, number, and list flags
    each get a shape hint (a list shows the repeatable / comma form)."""
    match spec.kind:
        case "boolean":
            return ""
        case "number":
            return " <n>"
        case "list":
            return " <a,b>"
        case _:  # "string" and anything future
            return " <value>"


def _signature(spec: GroupedFlagSpec) -> str:
    """Render the left "signature" column for a flag: its canonical name, then
    any aliases in parentheses, then the value placeholder. e.g.
    ``--print (-p)`` or ``--model (-m) <value>``."""
    alias_part = f" ({', '.join(spec.aliases)})" if spec.aliases else ""
    return f"{spec.name}{alias_part}{_placeholder(spec)}"


def _option_line(spec: GroupedFlagSpec) -> str:
    """Render one option line: indented signature, padded, then its
    description."""
    sig = _signature(spec)
    pad = " " * (_SIGNATURE_COLUMN - len(sig)) if len(sig) < _SIGNATURE_COLUMN else "  "
    return f"{_INDENT}{sig}{pad}{spec.describe}"


def _rows_for_group(group: FlagGroup) -> list[GroupedFlagSpec]:
    """The flag rows filed under one group, in their table declaration
    order."""
    return [spec for spec in FLAG_SPECS if spec.group == group]


def render_usage() -> str:
    """Render the full usage banner.

    Emits a synopsis line, then one section per :data:`~.flags.FLAG_GROUPS`
    entry that has any rows, then a short note on the two positional
    conventions the reader honours but that are not flags: the ``@file``
    attachment syntax and the ``--`` option terminator. Every option line is
    derived from the table; this function holds no per-flag knowledge of its
    own.

    :returns: the complete multi-line usage string (no trailing newline)
    """
    lines: list[str] = []

    lines.append("Usage: pindus [options] [prompt] [@file ...]")
    lines.append("")
    lines.append("A terminal-first AI coding agent.")

    for group in FLAG_GROUPS:
        rows = _rows_for_group(group.id)
        if not rows:
            continue
        lines.append("")
        lines.append(f"{group.title}:")
        for spec in rows:
            lines.append(_option_line(spec))

    lines.append("")
    lines.append("Arguments:")
    lines.append(
        f"{_INDENT}@file".ljust(_SIGNATURE_COLUMN + len(_INDENT))
        + "Attach a text or image file to the first message."
    )
    lines.append(
        f"{_INDENT}--".ljust(_SIGNATURE_COLUMN + len(_INDENT))
        + "Stop parsing options; treat every later token as a positional."
    )

    return "\n".join(lines)
