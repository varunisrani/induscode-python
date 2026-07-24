"""Workspace Locator — turns the active :class:`~.brand.Brand` plus the
environment into a single, fully-resolved :class:`Workspace` record of
absolute paths.

Replaces a family of free ``get_<thing>_path()`` getters with one keyed map:
every member of :class:`Workspace` is described once as a relative location
inside the profile directory (:data:`LAYOUT`), and the record is built by
folding that map against a resolved profile root. There is no per-path
function and no string literal duplicated across the codebase — the layout is
data.

Resolution is pure: it reads the home directory and the process env (both
overridable for tests), and never touches the filesystem. The optional
:func:`ensure_dirs` helper is the only function that writes, and it only ever
``mkdir -p``\\ s directories that belong to the resolved workspace.

Composition with the framework
------------------------------
This module is a thin layer over the ``indusagi`` framework's location plane
(:mod:`indusagi._internal.env` / :mod:`indusagi.shell_app.locate`) rather than
a re-derivation of it. Profile-root precedence:

1. ``$INDUSAGI_CODING_AGENT_DIR`` (:attr:`Brand.env_profile_dir`) — the
   agent-specific override, ``~``-expanded and resolved against ``cwd`` when
   relative (TS semantics, kept verbatim);
2. ``$INDUSAGI_HOME`` — the framework's state-directory override (its name is
   composed via :func:`indusagi._internal.env.env_name`, never hard-coded);
   its value *is* the profile directory, per the framework env registry.
   One deliberate deviation from :func:`indusagi._internal.env.indusagi_home`:
   ``~`` expands against the *injectable* home (not the live OS home) so test
   sandboxes stay hermetic, and a relative value resolves against ``cwd``;
3. ``<home>/.pindusagi`` — the framework's flat root
   (:attr:`Brand.profile_dir_name`; the TS ``~/.indusagi/agent`` nesting is
   dropped — nothing else shares the directory).

Port note — ``runtime-detect.ts`` dropped
-----------------------------------------
The TS workspace shipped a third module that probed whether the process was a
Bun-compiled single-file binary versus a plain package install, to find the
package root for bundled assets (themes, export templates). Python has no
compiled-binary deployment mode: the package is always an installed (or
editable) wheel, and bundled assets resolve via ``importlib.resources``
against the package itself. The detection axis does not exist, so the module
is not ported.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path
from types import MappingProxyType
from typing import Final, Mapping

from indusagi._internal import env as _fw_env

from .brand import BRAND, Brand

__all__ = [
    "DIRECTORY_KEYS",
    "ENV_FRAMEWORK_HOME",
    "LAYOUT",
    "Workspace",
    "WorkspaceOverrides",
    "create_workspace",
    "ensure_dirs",
]

#: The framework's state-directory override variable ("INDUSAGI_HOME"),
#: composed through the framework env registry so the name can never drift.
ENV_FRAMEWORK_HOME: Final[str] = _fw_env.env_name("home")


# ---------------------------------------------------------------------------
# Shape
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Workspace:
    """Every filesystem location the app uses, fully resolved.

    Field names are the mechanical snake_case renames of the 15-key TS
    ``Workspace`` contract (``boot/contract.ts``); the on-disk basenames in
    :data:`LAYOUT` are kept verbatim from ``workspace/locator.ts``.
    """

    # Root profile directory, e.g. ``~/.pindusagi``.
    profile_dir: Path
    # Merged-settings file (``settings.json``).
    settings_path: Path
    # Consolidated credential store (``auth.json``).
    auth_path: Path
    # Per-cwd transcript directory root (``sessions/``).
    sessions_dir: Path
    # Custom model-catalog overrides (``models.json``).
    models_path: Path
    # Provisioned native helper binaries (``bin/``, holds fd / rg).
    tools_dir: Path
    # Alias for the managed-binary directory; equals ``tools_dir``.
    bin_dir: Path
    # User-authored prompt/command templates (``prompts/``).
    prompts_dir: Path
    # User-installed color themes (``themes/``).
    themes_dir: Path
    # Bundled HTML transcript-export template directory.
    export_template_dir: Path
    # Verbose diagnostic log file path.
    debug_log_path: Path
    # External MCP server configuration (``mcp-servers.json``).
    mcp_config_path: Path
    # Memory-feature configuration (``memory.json``).
    memory_config_path: Path
    # Composio-integration configuration (``composio.json``).
    composio_config_path: Path
    # On-disk memory database (``memory.db``).
    memory_db_path: Path


@dataclass(frozen=True, slots=True)
class WorkspaceOverrides:
    """Inputs that normally come from the OS but may be pinned for testing or
    embedding. All optional; each defaults to its live process value.
    """

    # User home directory; defaults to ``Path.home()``.
    home: str | os.PathLike[str] | None = None
    # Working directory the resolution is anchored to; defaults to ``Path.cwd()``.
    cwd: str | os.PathLike[str] | None = None
    # Environment to read the profile-dir overrides from; defaults to ``os.environ``.
    env: Mapping[str, str] | None = None
    # Brand whose names drive the layout; defaults to :data:`~.brand.BRAND`.
    brand: Brand = BRAND


# ---------------------------------------------------------------------------
# Layout map
# ---------------------------------------------------------------------------

#: Where each :class:`Workspace` member lives, as path segments relative to
#: the resolved profile directory. The entire on-disk layout expressed as
#: data, ported verbatim from the TS ``LAYOUT`` (15 keys; ``profile_dir``
#: maps to the empty segment list — it *is* the root). ``bin_dir`` and
#: ``tools_dir`` deliberately share the same location: the managed
#: native-helper directory has one home, surfaced under both names.
LAYOUT: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "profile_dir": (),
        "settings_path": ("settings.json",),
        "auth_path": ("auth.json",),
        "sessions_dir": ("sessions",),
        "models_path": ("models.json",),
        "tools_dir": ("bin",),
        "bin_dir": ("bin",),
        "prompts_dir": ("prompts",),
        "themes_dir": ("themes",),
        "export_template_dir": ("export-template",),
        "debug_log_path": ("debug.log",),
        "mcp_config_path": ("mcp-servers.json",),
        "memory_config_path": ("memory.json",),
        "composio_config_path": ("composio.json",),
        "memory_db_path": ("memory.db",),
    }
)

#: Members of :class:`Workspace` that name directories rather than files.
#: Used by :func:`ensure_dirs` to decide what to materialise.
DIRECTORY_KEYS: Final[tuple[str, ...]] = (
    "profile_dir",
    "sessions_dir",
    "tools_dir",
    "bin_dir",
    "prompts_dir",
    "themes_dir",
    "export_template_dir",
)


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------


def _expand_home(raw_path: str, home: Path, cwd: Path) -> Path:
    """Expand a leading ``~`` to the (injectable) home directory and resolve
    to an absolute path against ``cwd``. A bare ``~`` or ``~/...`` is
    home-anchored; already-absolute paths pass through unchanged; everything
    else is normalised against ``cwd`` (no symlink resolution, matching the
    TS ``path.resolve`` semantics).
    """
    if raw_path == "~":
        return home
    if raw_path.startswith(("~/", "~\\")):
        return home / raw_path[2:]
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    return Path(os.path.normpath(cwd / candidate))


def _resolve_profile_root(brand: Brand, home: Path, cwd: Path, env: Mapping[str, str]) -> Path:
    """Compute the absolute profile-directory root.

    Precedence: agent-specific :attr:`Brand.env_profile_dir` override →
    framework :data:`ENV_FRAMEWORK_HOME` override → ``<home>/<profile_dir_name>``
    (the framework's flat ``~/.pindusagi`` default).
    """
    override = (env.get(brand.env_profile_dir) or "").strip()
    if override:
        return _expand_home(override, home, cwd)

    framework_home = (env.get(ENV_FRAMEWORK_HOME) or "").strip()
    if framework_home:
        # Framework env-registry semantics: the value *is* the state dir.
        return _expand_home(framework_home, home, cwd)

    return home / brand.profile_dir_name


def create_workspace(overrides: WorkspaceOverrides | None = None) -> Workspace:
    """Build the fully-resolved :class:`Workspace` for the active brand and
    environment.

    Pure path computation: resolves the profile root, then folds the
    :data:`LAYOUT` map into a frozen record by joining each member's segments
    onto that root. No filesystem access — call :func:`ensure_dirs` separately
    if the directories need to exist.
    """
    resolved = overrides if overrides is not None else WorkspaceOverrides()
    brand = resolved.brand
    home = Path(resolved.home) if resolved.home is not None else Path.home()
    cwd = Path(resolved.cwd) if resolved.cwd is not None else Path.cwd()
    env: Mapping[str, str] = resolved.env if resolved.env is not None else os.environ

    profile_root = _resolve_profile_root(brand, home, cwd, env)

    members = {
        key: profile_root if not segments else profile_root.joinpath(*segments)
        for key, segments in LAYOUT.items()
    }
    return Workspace(**members)


# ---------------------------------------------------------------------------
# Materialisation
# ---------------------------------------------------------------------------


def ensure_dirs(workspace: Workspace) -> Workspace:
    """Create every directory the workspace expects, idempotently.

    Walks the :data:`DIRECTORY_KEYS` subset of the resolved :class:`Workspace`
    and ``mkdir -p``\\ s each one. Files are never created here — only their
    containing directories — so callers can write ``settings.json`` et al.
    afterwards without a missing-parent error. Returns the same workspace for
    chaining.
    """
    for key in DIRECTORY_KEYS:
        directory: Path = getattr(workspace, key)
        directory.mkdir(parents=True, exist_ok=True)
    return workspace


# The LAYOUT map and the Workspace dataclass must always describe the same
# member set; assert it once at import so a drift is an immediate, loud error
# (the Python analogue of the TS `Record<keyof Workspace, ...>` constraint).
assert set(LAYOUT) == {field.name for field in fields(Workspace)}, (
    "workspace LAYOUT keys must match Workspace fields"
)
