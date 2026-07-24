"""The single declarative flag table.

Every recognised command-line option is described here exactly once, as one
:class:`GroupedFlagSpec` row. Two consumers walk this same table:

- the reader (:func:`~.read.read_invocation`) indexes it by canonical name
  and alias to bind raw tokens into the parsed
  :class:`~induscode.launch.contract.Invocation`; and
- the usage generator (:func:`~.usage.render_usage`) enumerates it to render
  the option reference — there is no second, hand-maintained help string for
  it to drift against.

Because both sides read the same rows, the help text and the parser cannot
disagree about which flags exist, what they take, or what they mean. The order
of the rows is the order options appear in the generated usage, grouped by the
:data:`FLAG_GROUPS` sidecar list below; keeping that order intentional is the
only editorial concern when a row is added.

Flag names and their semantics are a stable product contract (and largely an
industry convention), so they are kept as-is; only the table that declares
them and the code that reads it are owned here. (Port of TS
``src/launch/invocation/flags.ts`` — all 17 rows verbatim.)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final, Literal, TypeAlias

from ..contract import THINKING_EFFORTS, FlagSpec

__all__ = [
    "FLAG_GROUPS",
    "FLAG_SPECS",
    "FlagGroup",
    "FlagGroupEntry",
    "GroupedFlagSpec",
]


#: The heading a flag is filed under in the generated usage. Purely an
#: editorial grouping for the renderer; it has no effect on parsing.
FlagGroup: TypeAlias = Literal["output", "model", "context", "tools", "meta"]


@dataclass(frozen=True, slots=True)
class GroupedFlagSpec(FlagSpec):
    """A :class:`~induscode.launch.contract.FlagSpec` carrying its usage
    section. The extra :attr:`group` field is inert at parse time; the reader
    ignores it and only the renderer reads it."""

    # The usage section this row is rendered under.
    group: FlagGroup = field(kw_only=True)


@dataclass(frozen=True, slots=True)
class FlagGroupEntry:
    """One usage section: its :data:`FlagGroup` id and human-readable title."""

    id: FlagGroup
    title: str


#: Human-readable titles for each :data:`FlagGroup`, in render order. The
#: usage generator walks this list, then within each group emits the matching
#: rows from :data:`FLAG_SPECS` in declaration order.
FLAG_GROUPS: Final[tuple[FlagGroupEntry, ...]] = (
    FlagGroupEntry(id="output", title="Output"),
    FlagGroupEntry(id="model", title="Model"),
    FlagGroupEntry(id="context", title="Context"),
    FlagGroupEntry(id="tools", title="Tools"),
    FlagGroupEntry(id="meta", title="Meta"),
)


#: The ascending reasoning-effort rungs accepted by ``--thinking``, rendered
#: into its description so the usage text enumerates the accepted values from
#: the same source the validator uses.
_THINKING_CHOICES: Final[str] = ", ".join(THINKING_EFFORTS)


#: The one declarative option table. Every recognised flag is one row; the
#: reader and the usage generator both index this and nothing else.
#:
#: Conventions:
#:
#: - ``name`` is the canonical long spelling (leading dashes included) and
#:   also the key the parsed value lands under in ``Invocation.flags`` (sans
#:   the dashes).
#: - ``aliases`` hold short forms and synonyms; every alias hit normalises to
#:   ``name``.
#: - ``kind`` fixes the value vocabulary: ``boolean`` switches, ``string`` /
#:   ``number`` value flags, and accumulating ``list`` flags.
FLAG_SPECS: Final[tuple[GroupedFlagSpec, ...]] = (
    # ---- Output -----------------------------------------------------------
    GroupedFlagSpec(
        name="--print",
        aliases=("-p",),
        kind="boolean",
        group="output",
        describe="Run a single request, print only the result, and exit.",
    ),
    GroupedFlagSpec(
        name="--json",
        aliases=("--rpc",),
        kind="boolean",
        group="output",
        describe="Speak the headless line protocol for a driving parent process.",
    ),
    GroupedFlagSpec(
        name="--interactive",
        aliases=("-i",),
        kind="boolean",
        group="output",
        describe="Force the interactive session even when a prompt is supplied.",
    ),
    # ---- Model ------------------------------------------------------------
    GroupedFlagSpec(
        name="--model",
        aliases=("-m",),
        kind="string",
        group="model",
        describe="Select the model, provider-qualified or bare (e.g. provider/name).",
    ),
    GroupedFlagSpec(
        name="--account",
        kind="string",
        group="model",
        describe="Authenticate the run with a named stored credential account.",
    ),
    GroupedFlagSpec(
        name="--thinking",
        kind="string",
        group="model",
        describe=f"Set the reasoning effort (one of: {_THINKING_CHOICES}).",
    ),
    GroupedFlagSpec(
        name="--list-models",
        kind="string",
        group="model",
        describe="List the available models (optionally filtered by a substring) and exit.",
    ),
    # ---- Context ----------------------------------------------------------
    GroupedFlagSpec(
        name="--cwd",
        kind="string",
        group="context",
        describe="Scope the run to a working directory (default: the current directory).",
    ),
    GroupedFlagSpec(
        name="--system",
        kind="string",
        group="context",
        describe="Replace the built-in system prompt with the given text.",
    ),
    GroupedFlagSpec(
        name="--append-system",
        kind="string",
        group="context",
        describe="Append extra text after the system prompt.",
    ),
    GroupedFlagSpec(
        name="--resume",
        aliases=("-r",),
        kind="boolean",
        group="context",
        describe="Pick a previous session to resume.",
    ),
    GroupedFlagSpec(
        name="--continue",
        aliases=("-c",),
        kind="boolean",
        group="context",
        describe="Continue the most recent session in this directory.",
    ),
    # ---- Tools ------------------------------------------------------------
    GroupedFlagSpec(
        name="--tools",
        kind="list",
        group="tools",
        describe="Allow only the named built-in tools (comma-separated or repeated).",
    ),
    GroupedFlagSpec(
        name="--no-tools",
        kind="boolean",
        group="tools",
        describe="Disable every built-in tool for this run.",
    ),
    GroupedFlagSpec(
        name="--mcp",
        kind="list",
        group="tools",
        describe="Attach an external MCP server endpoint (comma-separated or repeated).",
    ),
    # ---- Meta -------------------------------------------------------------
    GroupedFlagSpec(
        name="--help",
        aliases=("-h",),
        kind="boolean",
        group="meta",
        describe="Show this usage and exit.",
    ),
    GroupedFlagSpec(
        name="--version",
        aliases=("-v",),
        kind="boolean",
        group="meta",
        describe="Show the version and exit.",
    ),
)
