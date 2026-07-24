"""Boot subsystem — public barrel (port of TS ``src/boot/index.ts``).

Re-exports the frozen contract type surface plus the assembled boot layer:
the orchestrator (:func:`boot`), the stage pipeline (:func:`run_stages` /
:data:`STAGES`), the invocation projection (:func:`tokenize_invocation`),
the runner registry (:func:`select_runner` / :data:`RUNNERS`), the disk
credential vault (:func:`create_auth_vault`), and the upgrade driver
(:func:`apply_upgrades`). Consumers import the boot type surface and
behavior from ``induscode.boot`` rather than reaching into individual
modules.

The workspace surface is re-exported too, so ``induscode.boot`` is a
one-stop boot import site (as the TS barrel was).
"""

from __future__ import annotations

from induscode.workspace import (
    BRAND,
    Brand,
    Workspace,
    WorkspaceOverrides,
    create_workspace,
    ensure_dirs,
)

from .auth_vault import DiskAuthVault, create_auth_vault
from .boot import boot
from .contract import (
    BootContext,
    Closable,
    CredentialGraph,
    Invocation,
    Runner,
    RunnerId,
    Stage,
    StartupResources,
    ThinkingLevel,
)
from .invocation import to_runner_id, tokenize_invocation, wants_help, wants_version
from .runners import (
    RUNNERS,
    ConsoleMount,
    ReplServices,
    build_session_conductor,
    link_runner,
    oneshot_runner,
    repl_runner,
    select_runner,
    session_scope_dir,
    set_console_mount,
)
from .stages import (
    STAGES,
    build_invocation,
    locate_workspace,
    resolve_resources,
    run_stages,
    select_runner_stage,
    upgrade_stage,
)
from .upgrade import UPGRADES, Upgrade, UpgradeReport, apply_upgrades

__all__ = [
    "BRAND",
    "BootContext",
    "Brand",
    "Closable",
    "ConsoleMount",
    "CredentialGraph",
    "DiskAuthVault",
    "Invocation",
    "RUNNERS",
    "ReplServices",
    "Runner",
    "RunnerId",
    "STAGES",
    "Stage",
    "StartupResources",
    "ThinkingLevel",
    "UPGRADES",
    "Upgrade",
    "UpgradeReport",
    "Workspace",
    "WorkspaceOverrides",
    "apply_upgrades",
    "boot",
    "build_invocation",
    "build_session_conductor",
    "create_auth_vault",
    "create_workspace",
    "ensure_dirs",
    "link_runner",
    "locate_workspace",
    "oneshot_runner",
    "repl_runner",
    "resolve_resources",
    "run_stages",
    "select_runner",
    "select_runner_stage",
    "session_scope_dir",
    "set_console_mount",
    "to_runner_id",
    "tokenize_invocation",
    "upgrade_stage",
    "wants_help",
    "wants_version",
]
