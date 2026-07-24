"""The built-in slash catalog — the single ordered source of truth.

Port of TS ``src/console/slash/builtins.ts``. The catalog is assembled from
three static topic groups, each its own module in this package: transcript /
session control, the workbench pickers, and the integration bridges. On top
of those it splices in the *dynamic* rows — one ``/skill:<name>`` per
discovered Agent-Skills capability card and one ``/<template-name>`` per
discovered prompt-template macro — produced by
:func:`~induscode.console.slash_commands.dynamic.build_dynamic_commands`.

There is no command ``if``-ladder anywhere: adding a static command is
appending a row to one of the groups, and the dynamic rows are discovered
from the standard skill/macro roots (returning nothing, never an error, when
those roots are absent). The registry index, the completion matcher, and the
family grouping are all *derived* from the assembled catalog (see
:mod:`induscode.console_slash.registry`).

Listing order is intentional: transcript controls first (the verbs a new
user meets), then the workbench pickers, then the integration bridges, and
finally the discovered skills and templates.

Port deltas, locked by the plan (cross-cutting rule 4 / analysis 03 §6.5):

- **Assembly is the explicit** :func:`build_catalog` ``(cwd, home)``
  function — the TS module ran discovery at import time; import-time fs
  scans are banned here, and the explicit roots make the discovery testable
  against a temp tree.
- **The defaults are lazy.** ``SLASH_COMMANDS`` and
  ``DEFAULT_SLASH_REGISTRY`` remain importable for parity, but they are
  minted on first attribute access via module ``__getattr__`` (and cached so
  the TS identity pins — ``DEFAULT_SLASH_REGISTRY.commands is
  SLASH_COMMANDS`` — keep holding). :func:`reset_default_registry` drops the
  cache for tests.
- **Per-console bridge state**: the integrations group is minted against an
  :class:`~induscode.console.slash_commands.integrations.IntegrationsRuntime`
  holder per :func:`build_catalog` call, replacing the TS module globals.
- Building the default registry also installs it as the ``/help`` catalog
  provider (the late-bound provider that replaced the TS dynamic-import
  cycle-breaker — see :mod:`.workbench`), so ``/help`` lists the dynamic
  rows exactly as the TS ``SLASH_COMMANDS`` listing did.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Final

from induscode.briefing import Macro, MacroOrigin, SkillRoot, gather_skill_cards, load_macros
from induscode.console_slash import SlashCommand, SlashRegistry, build_registry

from .dynamic import DynamicCommandSources, build_dynamic_commands
from .integrations import IntegrationsRuntime, build_integration_commands
from .transcript import transcript_commands
from .workbench import set_help_registry_provider, workbench_commands

__all__ = [
    "DEFAULT_SLASH_REGISTRY",
    "DynamicRoots",
    "MacroRoot",
    "PROJECT_DIR",
    "SLASH_COMMANDS",
    "build_catalog",
    "build_default_registry",
    "discover_dynamic_sources",
    "dynamic_roots",
    "reset_default_registry",
]


# ---------------------------------------------------------------------------
# Dynamic discovery
# ---------------------------------------------------------------------------

#: The per-project settings directory dynamic roots are resolved under.
PROJECT_DIR: Final = ".indusagi"


@dataclass(frozen=True, slots=True)
class MacroRoot:
    """One prompt-template root to scan, with its origin tag and the label
    woven into derived descriptions."""

    dir: str
    origin: MacroOrigin
    label: str


@dataclass(frozen=True, slots=True)
class DynamicRoots:
    """The skill and macro roots to scan, in precedence order."""

    skills: tuple[SkillRoot, ...]
    macros: tuple[MacroRoot, ...]


def dynamic_roots(cwd: str, home: str) -> DynamicRoots:
    """The skill and macro roots to scan, in precedence order (project
    before user so a project-local card or template shadows a user-global
    one of the same name). Every root is optional; a missing directory
    simply yields nothing.

    :param cwd:  the workspace directory (project roots resolve under it)
    :param home: the user's home directory (user roots resolve under it)
    """
    return DynamicRoots(
        skills=(
            SkillRoot(dir=os.path.join(cwd, PROJECT_DIR, "skills"), origin="project"),
            SkillRoot(dir=os.path.join(home, PROJECT_DIR, "skills"), origin="user"),
        ),
        macros=(
            MacroRoot(
                dir=os.path.join(cwd, PROJECT_DIR, "commands"),
                origin="project",
                label="project",
            ),
            MacroRoot(
                dir=os.path.join(home, PROJECT_DIR, "commands"),
                origin="user",
                label="user",
            ),
        ),
    )


def discover_dynamic_sources(cwd: str, home: str) -> DynamicCommandSources:
    """Discover the skill cards and prompt-template macros available on disk.

    Never throws: the underlying loaders treat a missing or unreadable root
    as an empty result, so this returns whatever was found and an empty set
    otherwise. Templates are deduped by name across roots (first root wins —
    project shadows user).

    :param cwd:  the workspace directory
    :param home: the user's home directory
    """
    roots = dynamic_roots(cwd, home)

    try:
        skills = tuple(gather_skill_cards(roots.skills).cards)
    except Exception:
        skills = ()

    templates: list[Macro] = []
    claimed: set[str] = set()
    for root in roots.macros:
        try:
            loaded = load_macros(root.dir, origin=root.origin, label=root.label)
        except Exception:
            loaded = []
        for macro in loaded:
            if macro.name in claimed:
                continue
            claimed.add(macro.name)
            templates.append(macro)

    return DynamicCommandSources(skills=skills, templates=tuple(templates))


# ---------------------------------------------------------------------------
# The catalog
# ---------------------------------------------------------------------------


def build_catalog(
    cwd: str,
    home: str,
    *,
    integrations: IntegrationsRuntime | None = None,
) -> tuple[SlashCommand, ...]:
    """Assemble the full command catalog — every row in listing order.

    The static command groups come first (transcript → workbench →
    integrations), then the dynamic rows discovered under ``cwd``/``home``.
    Every token (name + aliases) the static catalog already claims is
    reserved: a discovered skill or template whose token would collide with
    one of them is dropped, so splicing the dynamic rows can never make
    ``build_registry`` raise on a duplicate.

    Consumers fold the result into a
    :class:`~induscode.console_slash.SlashRegistry` via ``build_registry``;
    the index by name/alias, the family grouping, and the completion matcher
    are all derived from this one tuple.

    :param cwd:          the workspace directory dynamic roots resolve under
    :param home:         the user's home directory for user-global roots
    :param integrations: the per-console bridge-state holder; fresh when
        omitted
    """
    static_commands: tuple[SlashCommand, ...] = (
        *transcript_commands,
        *workbench_commands,
        *build_integration_commands(integrations),
    )

    reserved_tokens: set[str] = set()
    for command in static_commands:
        reserved_tokens.add(command.name.lower())
        for alias in command.aliases:
            reserved_tokens.add(alias.lower())

    dynamic_commands = tuple(
        command
        for command in build_dynamic_commands(discover_dynamic_sources(cwd, home))
        if command.name.lower() not in reserved_tokens
    )

    return (*static_commands, *dynamic_commands)


# ---------------------------------------------------------------------------
# The lazy defaults (TS `SLASH_COMMANDS` / `DEFAULT_SLASH_REGISTRY`)
# ---------------------------------------------------------------------------

_catalog_cache: tuple[SlashCommand, ...] | None = None
_registry_cache: SlashRegistry | None = None


def build_default_registry() -> SlashRegistry:
    """The process-default registry, assembled once from the real cwd/home
    roots and cached (the Python rendering of the TS module-level
    ``DEFAULT_SLASH_REGISTRY``).

    First build also installs the assembled catalog as the ``/help``
    provider so the palette lists the dynamic rows too.
    """
    global _catalog_cache, _registry_cache
    if _registry_cache is None:
        if _catalog_cache is None:
            _catalog_cache = build_catalog(os.getcwd(), os.path.expanduser("~"))
        registry = build_registry(_catalog_cache)
        set_help_registry_provider(lambda: registry.commands)
        _registry_cache = registry
    return _registry_cache


def reset_default_registry() -> None:
    """Drop the cached default catalog/registry and the ``/help`` provider
    (tests; a fresh access re-discovers against the then-current cwd)."""
    global _catalog_cache, _registry_cache
    _catalog_cache = None
    _registry_cache = None
    set_help_registry_provider(None)


def __getattr__(name: str) -> object:
    """Lazy module attributes: the TS import-time catalog constants, minted
    on first access (no import-time fs scans — plan cross-cutting rule 4)."""
    if name == "SLASH_COMMANDS":
        build_default_registry()
        return _catalog_cache
    if name == "DEFAULT_SLASH_REGISTRY":
        return build_default_registry()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
