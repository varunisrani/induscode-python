"""Slash command groups — the console's command catalog, by topic (M5 wave 1).

Port of the TS ``src/console/slash/commands/`` directory plus the catalog
assembly from ``src/console/slash/builtins.ts``. Each group is its own
module exporting an ordered command list written against the M1
:mod:`induscode.console_slash` framework (contracts, ``family_runner``,
``info``/``warn``, ``HANDLED``); the assembler (:mod:`.builtins`) splices
the groups, in order, into the catalog.

Landed groups:

- :mod:`.transcript` — 11 session-control verbs (``/clear`` ``/new``
  ``/summarize-context`` ``/resume`` ``/session`` ``/branch`` ``/timeline``
  ``/name`` ``/reload`` ``/quit`` ``/exit``).
- :mod:`.workbench` — 7 picker/help/diagnostics verbs (``/model``
  ``/models-for`` ``/settings`` ``/help`` ``/keys`` ``/whats-new``
  ``/debug``). The catalog assembler calls
  :func:`set_help_registry_provider` with the assembled registry so
  ``/help`` lists dynamic rows too (the late-bound provider replacing the
  TS dynamic-import cycle-breaker).
- :mod:`.integrations` — 8 auth/bridge/I-O verbs (``/login`` ``/logout``
  ``/mcp`` ``/memory`` ``/composio`` ``/copy`` ``/export`` ``/share``),
  minted per console over an :class:`IntegrationsRuntime` holder.
- :mod:`.dynamic` — the discovered ``/skill:<name>`` and
  ``/<template-name>`` row builders.
- :mod:`.builtins` — the explicit :func:`build_catalog` ``(cwd, home)``
  assembly (transcript → workbench → integrations → dynamic; no import-time
  fs scans) plus the lazily-built ``SLASH_COMMANDS`` /
  ``DEFAULT_SLASH_REGISTRY`` defaults, re-exported lazily here.
"""

from induscode.console.slash_commands.builtins import (
    build_catalog,
    build_default_registry,
    discover_dynamic_sources,
    reset_default_registry,
)
from induscode.console.slash_commands.dynamic import (
    DynamicCommandSources,
    build_dynamic_commands,
)
from induscode.console.slash_commands.integrations import (
    IntegrationsRuntime,
    build_integration_commands,
)
from induscode.console.slash_commands.transcript import transcript_commands
from induscode.console.slash_commands.workbench import (
    HelpRegistryProvider,
    set_help_registry_provider,
    workbench_commands,
)

__all__ = [
    "DEFAULT_SLASH_REGISTRY",
    "DynamicCommandSources",
    "HelpRegistryProvider",
    "IntegrationsRuntime",
    "SLASH_COMMANDS",
    "build_catalog",
    "build_default_registry",
    "build_dynamic_commands",
    "build_integration_commands",
    "discover_dynamic_sources",
    "reset_default_registry",
    "set_help_registry_provider",
    "transcript_commands",
    "workbench_commands",
]


def __getattr__(name: str) -> object:
    """Lazily re-export the default catalog/registry from :mod:`.builtins`
    (minted on first access, never at import — plan cross-cutting rule 4)."""
    if name in ("SLASH_COMMANDS", "DEFAULT_SLASH_REGISTRY"):
        from induscode.console.slash_commands import builtins as _builtins

        return getattr(_builtins, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
