"""Slash command framework — contracts, registry assembly, line resolution,
and the shared command toolkit.

Port of the *framework* half of TS ``src/console/slash`` (``contract.ts``'s
slash types, ``registry.ts``, ``resolve.ts``, ``commands/shared.ts``), in
three pure pieces:

- **The contracts** — :class:`SlashCommand` rows, the
  :class:`Handled` / :class:`Prompt` / :class:`Unknown` outcome union, the
  :class:`SlashContext` dataclass of callables a handler acts through, and
  the frozen :class:`SlashRegistry` shape.
- **The registry** — :func:`build_registry` folds an ordered command list
  into the registry (commands + a name/alias index, duplicate tokens
  rejected loudly), and the derived lookups (:func:`match_prefix`,
  :func:`find_command`, :func:`commands_in_family`, :func:`list_families`)
  power resolution, completion, and grouped listing.
- **Resolution** — :func:`resolve_slash` parses a typed composer line and
  resolves it against a registry to a discriminated
  :class:`NotSlash` / :class:`Match` / :class:`Miss` outcome.

Milestone note (M1)
-------------------
This package lands under ``induscode.console_slash`` for M1: it is a pure
leaf with no console dependency. The full console package
(``induscode.console``) arrives with M5 and will re-export this surface as
its ``slash`` layer; M5 also brings the command catalog itself —
``builtins.py`` with the explicit ``build_catalog(cwd, home)`` assembly (no
import-time I/O) and the pre-folded default registry (the TS
``DEFAULT_SLASH_REGISTRY``) — plus the command groups
(``transcript`` / ``workbench`` / ``integrations`` / ``dynamic``). The
effectful dispatcher (which awaits a matched command's ``run``) likewise
lives outside this barrel; everything exported here is pure.
"""

from .contract import (
    Handled,
    OpenModal,
    Prompt,
    SlashCommand,
    SlashContext,
    SlashOutcome,
    SlashRegistry,
    SlashRun,
    Unknown,
)
from .registry import (
    build_registry,
    commands_in_family,
    find_command,
    list_families,
    match_prefix,
    tokens_of,
)
from .resolve import (
    SLASH_PREFIX,
    Match,
    Miss,
    NotSlash,
    SlashLine,
    SlashResolution,
    looks_like_slash,
    parse_slash,
    resolve_slash,
)
from .shared import (
    FAMILY,
    HANDLED,
    FamilyLabels,
    SubCommand,
    VerbSplit,
    family_runner,
    info,
    split_verb,
    warn,
)

__all__ = [
    "FAMILY",
    "FamilyLabels",
    "HANDLED",
    "Handled",
    "Match",
    "Miss",
    "NotSlash",
    "OpenModal",
    "Prompt",
    "SLASH_PREFIX",
    "SlashCommand",
    "SlashContext",
    "SlashLine",
    "SlashOutcome",
    "SlashRegistry",
    "SlashResolution",
    "SlashRun",
    "SubCommand",
    "Unknown",
    "VerbSplit",
    "build_registry",
    "commands_in_family",
    "family_runner",
    "find_command",
    "info",
    "list_families",
    "looks_like_slash",
    "match_prefix",
    "parse_slash",
    "resolve_slash",
    "split_verb",
    "tokens_of",
    "warn",
]
