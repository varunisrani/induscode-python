"""Built-in capability bridge — ONE seam to the framework's native tools.

The framework (``indusagi.agent``, the actions surface) already authors its
file, search, shell, web, process, and checklist tools as fully-formed
``AgentTool`` objects and ships a ``create_<name>_tool(cwd, options)`` factory
for each. This module is the single place the deck reaches across that seam:
it pairs every native factory with a deck :attr:`CapabilityCard.build`-shaped
closure so the whole framework tool set is re-exposed as :data:`Capability`
rows in one file rather than in a dozen one-line re-export stubs.

What this buys the rest of the deck:

- :data:`BUILTIN_BRIDGE` — a single mapping keyed by the wire-facing tool
  name, each value a :data:`BridgeBuilder`-carrying descriptor that mints the
  live capability for a :class:`DeckContext`. The manifest derives its catalog
  rows from this mapping; nothing else hand-maintains a parallel list of
  built-ins.
- :func:`build_builtin` — resolve-and-build one built-in by id, surfacing a
  typed :class:`DeckFault` on an unknown id or a builder throw.
- :data:`BUILTIN_PROFILES` — the per-built-in profile membership the
  data-driven provisioner intersects with a requested :data:`DeckProfile`, so
  the survey (observe-only) set falls out of one table instead of a second
  hand-written tool list.

Design notes (ported from TS ``src/capability-deck/builtin-bridge.ts``):

- The builders thread ``ctx.cwd`` (and, where a factory takes them, the
  framework option bags) into the native factory. They never reimplement the
  tool — the framework owns the read/edit/grep/bash/etc. behavior; the bridge
  only *binds* it to a working context and re-labels it for the catalog.
- The process and checklist tools are stateful framework singletons exposed
  through their factories; the bridge keeps them framework-backed while
  presenting them as plain capabilities to the deck.
- All model-facing tool ``name`` strings are the framework's own wire contract
  and are kept verbatim — the model's prompt and the conductor key off them.
  Only the deck-side titles/summaries are the deck's own prose.

Port note — checklist wire names follow the *Python* framework
--------------------------------------------------------------
The TS lineage's framework named the checklist pair ``todoread`` /
``todowrite``; the rebuilt Python framework's singletons advertise
``todo_read`` / ``todo_set`` (verified live against ``indusagi.agent``).
Because the bridge's invariant is "ids are the framework wire contract,
verbatim", the descriptor ids here are ``todo_read`` / ``todo_set`` — the
names the model actually invokes — not the TS spellings.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from indusagi.agent import (
    create_bash_tool,
    create_edit_tool,
    create_find_tool,
    create_grep_tool,
    create_ls_tool,
    create_process_tool,
    create_read_tool,
    create_web_fetch_tool,
    create_web_search_tool,
    create_write_tool,
    todo_read_tool,
    todo_write_tool,
)

from .contract import (
    AnyCapability,
    Capability,
    CapabilityId,
    CardProfiles,
    DeckContext,
    DeckProfile,
    capability_id,
    deck_fault,
)

__all__ = [
    "BUILTIN_BRIDGE",
    "BUILTIN_IDS",
    "BUILTIN_PROFILES",
    "BridgeBuilder",
    "BuiltinDescriptor",
    "build_builtin",
    "build_builtins_for_profile",
    "builtin_descriptors",
]


# ---------------------------------------------------------------------------
# Builder seam
# ---------------------------------------------------------------------------

#: A closure that mints one framework built-in :data:`Capability` for a
#: working context — the deck's view of a native factory after the bridge has
#: bound the ``cwd`` (and any option bag) the factory needs.
#:
#: Returns :data:`AnyCapability` because the heterogeneous built-ins carry
#: different parameter schemas; in Python the open and erased forms collapse
#: to the same structural ``AgentTool`` Protocol.
BridgeBuilder = Callable[[DeckContext], AnyCapability]


@dataclass(frozen=True, slots=True, kw_only=True)
class BuiltinDescriptor:
    """One descriptor in the built-in catalog: the wire-facing id, the
    deck-side title/summary prose, the profiles the tool participates in, and
    the :data:`BridgeBuilder` that binds the framework factory to a context.

    The manifest turns each of these into a :class:`CapabilityCard`; consumers
    that want the raw built-in set read :data:`BUILTIN_BRIDGE` directly.
    """

    # Wire-facing tool name the model invokes (framework contract, verbatim).
    id: CapabilityId
    # Short human-facing title for catalogs and help text.
    title: str
    # One-line description in the deck's own voice.
    summary: str
    # Which deck profiles this built-in belongs to.
    profiles: CardProfiles
    # Bind the framework factory to a working context.
    build: BridgeBuilder


# ---------------------------------------------------------------------------
# Bridge table
# ---------------------------------------------------------------------------

#: The two profiles that withhold mutation/shell — the observe-only set. A
#: built-in tagged with both ``authoring`` and ``survey`` is safe to expose
#: when the agent must not change the workspace; a built-in tagged
#: ``authoring`` only is a mutating or stateful tool that the survey profile
#: drops.
_READ_ONLY: CardProfiles = ("authoring", "survey")

#: Mutating / stateful tools: full-access (``authoring``) sessions only.
_MUTATING: CardProfiles = ("authoring",)

#: The single source of truth for the framework built-ins, in catalog order.
#:
#: Each row binds a wire name to its framework factory through a
#: :data:`BridgeBuilder`, declares its profile membership, and carries the
#: deck-side prose. This list collapses what would otherwise be a stub file
#: per tool into one table; the manifest's ``CAPABILITY_CARDS`` for built-ins
#: is a straight projection of it.
_BUILTIN_DESCRIPTORS: tuple[BuiltinDescriptor, ...] = (
    BuiltinDescriptor(
        id=capability_id("read"),
        title="Read file",
        summary=(
            "Return the contents of a file at a path, optionally from an offset and "
            "capped to a line limit; renders images inline where supported."
        ),
        profiles=_READ_ONLY,
        build=lambda ctx: create_read_tool(ctx.cwd),
    ),
    BuiltinDescriptor(
        id=capability_id("ls"),
        title="List directory",
        summary=(
            "Enumerate the entries of a directory, with an optional cap on how many "
            "are returned."
        ),
        profiles=_READ_ONLY,
        build=lambda ctx: create_ls_tool(ctx.cwd),
    ),
    BuiltinDescriptor(
        id=capability_id("grep"),
        title="Search file contents",
        summary=(
            "Scan files for lines matching a pattern, with optional case-insensitivity, "
            "literal matching, surrounding context, and a result cap."
        ),
        profiles=_READ_ONLY,
        build=lambda ctx: create_grep_tool(ctx.cwd),
    ),
    BuiltinDescriptor(
        id=capability_id("find"),
        title="Find files by name",
        summary=(
            "Locate files and directories whose names match a glob-style pattern "
            "beneath a root, capped to a result limit."
        ),
        profiles=_READ_ONLY,
        build=lambda ctx: create_find_tool(ctx.cwd),
    ),
    BuiltinDescriptor(
        id=capability_id("websearch"),
        title="Web search",
        summary=(
            "Query the live web for a string and return a ranked set of result "
            "snippets, capped to a requested count."
        ),
        profiles=_READ_ONLY,
        build=lambda ctx: create_web_search_tool(),
    ),
    BuiltinDescriptor(
        id=capability_id("webfetch"),
        title="Fetch URL",
        summary=(
            "Retrieve a single URL and return its body as text, Markdown, or HTML, "
            "with an optional request timeout."
        ),
        profiles=_READ_ONLY,
        build=lambda ctx: create_web_fetch_tool(),
    ),
    BuiltinDescriptor(
        id=capability_id("todo_read"),
        title="Read checklist",
        summary=(
            "Read back the session's running task checklist so the agent can review "
            "what is pending, active, or done."
        ),
        profiles=_READ_ONLY,
        # The framework's default in-memory checklist singleton; a session-aware
        # persistent store is wired by the separate checklist provisioner, not here.
        build=lambda ctx: todo_read_tool,
    ),
    BuiltinDescriptor(
        id=capability_id("write"),
        title="Write file",
        summary=(
            "Create or overwrite a file at a path with the given contents, making "
            "parent directories as needed."
        ),
        profiles=_MUTATING,
        build=lambda ctx: create_write_tool(ctx.cwd),
    ),
    BuiltinDescriptor(
        id=capability_id("edit"),
        title="Edit file",
        summary=(
            "Apply a find-and-replace edit to a file, swapping an exact span of old "
            "text for new text and reporting the resulting diff."
        ),
        profiles=_MUTATING,
        build=lambda ctx: create_edit_tool(ctx.cwd),
    ),
    BuiltinDescriptor(
        id=capability_id("bash"),
        title="Run shell command",
        summary=(
            "Execute a shell command in the working directory, streaming its output "
            "and honoring an optional timeout."
        ),
        profiles=_MUTATING,
        build=lambda ctx: create_bash_tool(ctx.cwd),
    ),
    BuiltinDescriptor(
        id=capability_id("process"),
        title="Manage background processes",
        summary=(
            "Start, list, inspect, feed input to, and stop long-running background "
            "commands without blocking the agent on them."
        ),
        profiles=_MUTATING,
        # The TS factory took an option bag ({ cwd }); the Python factory
        # accepts the same bag and reads `cwd` out of it.
        build=lambda ctx: create_process_tool(options={"cwd": ctx.cwd}),
    ),
    BuiltinDescriptor(
        id=capability_id("todo_set"),
        title="Update checklist",
        summary=(
            "Replace or amend the session's task checklist, setting each item's "
            "text, status, and priority."
        ),
        profiles=_MUTATING,
        # Paired with the read singleton above; both share the framework default
        # in-memory store. The checklist provisioner swaps in a persistent store.
        build=lambda ctx: todo_write_tool,
    ),
)

#: The framework built-ins keyed by their wire-facing :data:`CapabilityId` —
#: the single mapping the manifest and provisioner read from.
#:
#: Derived from the ordered descriptor tuple, so the keyed view and the
#: ordered list never drift: there is exactly one place a built-in is declared.
BUILTIN_BRIDGE: Mapping[str, BuiltinDescriptor] = MappingProxyType(
    {descriptor.id: descriptor for descriptor in _BUILTIN_DESCRIPTORS}
)

#: The wire-facing ids of every framework built-in, in catalog order.
#: Convenient for ``--tools`` style selection and for the manifest's
#: projection.
BUILTIN_IDS: tuple[CapabilityId, ...] = tuple(
    descriptor.id for descriptor in _BUILTIN_DESCRIPTORS
)

#: The profile membership of every built-in, keyed by id — the slice of the
#: profile table the data-driven provisioner reads to decide which built-ins a
#: requested :data:`DeckProfile` includes.
BUILTIN_PROFILES: Mapping[str, CardProfiles] = MappingProxyType(
    {descriptor.id: descriptor.profiles for descriptor in _BUILTIN_DESCRIPTORS}
)


# ---------------------------------------------------------------------------
# Build helpers
# ---------------------------------------------------------------------------


def builtin_descriptors() -> tuple[BuiltinDescriptor, ...]:
    """The ordered tuple of built-in descriptors — the manifest projects its
    catalog rows from this, preserving order."""
    return _BUILTIN_DESCRIPTORS


def build_builtin(id: CapabilityId, ctx: DeckContext) -> Capability:
    """Resolve a built-in by id and build its live capability for a context.

    Raises a typed :class:`DeckFault`: ``unknown_capability`` when the id is
    not a framework built-in, or ``build_failed`` when the framework factory
    throws. This is the sanctioned entry point so failure shaping stays
    uniform across the deck.

    :param id: the wire-facing built-in name to build
    :param ctx: the working context to bind the factory to
    """
    descriptor = BUILTIN_BRIDGE.get(id)
    if descriptor is None:
        raise deck_fault(
            "unknown_capability",
            f'No framework built-in is registered under "{id}".',
        )
    try:
        return descriptor.build(ctx)
    except Exception as cause:
        raise deck_fault(
            "build_failed",
            f'Framework built-in "{id}" failed to build.',
            cause,
        ) from cause


def build_builtins_for_profile(
    profile: DeckProfile, ctx: DeckContext
) -> list[AnyCapability]:
    """Build every framework built-in eligible for a profile, bound to a
    context.

    Walks the bridge table once, keeps each built-in whose profile membership
    admits the requested profile (``all`` admits everything), and binds it. A
    single data-driven pass replaces a trio of per-profile build functions.

    :param profile: the requested deck profile
    :param ctx: the working context to bind each factory to
    """
    built: list[AnyCapability] = []
    for descriptor in _BUILTIN_DESCRIPTORS:
        if profile != "all" and profile not in descriptor.profiles:
            continue
        built.append(build_builtin(descriptor.id, ctx))
    return built
