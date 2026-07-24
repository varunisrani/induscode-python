"""Boot orchestrator — the single function the OS entry point calls.

Port of TS ``src/boot/boot.ts``. :func:`boot` owns the whole launch arc, in
VERBATIM TS routing order:

1. **Credential command** (``signin`` / ``signout`` / ``login`` / ``logout``
   as ``argv[0]``) → :func:`~induscode.launch.run_credential_command` over
   the disk vault; exits.
2. **Package command** (``install`` / ``remove`` / ``update`` / ``list`` /
   ``config`` as ``argv[0]``) →
   :func:`~induscode.launch.run_package_command` over the preference store;
   exits.
3. **Meta short-circuits**: ``--help`` (usage from the one declarative flag
   table), ``--version``, ``--list-models [filter]`` — all before any stage
   runs or any directory is touched.
4. **Stage pipeline** :func:`~.stages.run_stages` (immutable context fold).
5. **Runner dispatch** via :func:`~.runners.select_runner`; the ``finally``
   drains :attr:`~.contract.BootContext.closables` latest-registered first,
   swallowing teardown errors.

:func:`boot` itself never raises to its caller for an expected failure — it
maps problems to a non-zero exit code so the entry point can simply adopt it.
"""

from __future__ import annotations

import inspect
import sys
from collections.abc import Sequence
from typing import Final

from induscode.launch import (
    CatalogFilter,
    format_credential_fault,
    print_model_catalog,
    register_built_in_oauth_providers,
    render_usage,
    run_credential_command,
    run_package_command,
)
from induscode.settings import PreferenceStore
from induscode.workspace import BRAND, VERSION, create_workspace

from .auth_vault import create_auth_vault
from .contract import BootContext
from .invocation import tokenize_invocation, wants_help, wants_version
from .runners import select_runner
from .stages import run_stages

__all__ = ["boot"]

#: Exit code for a clean run.
_EXIT_OK: Final[int] = 0

#: Exit code for an unexpected failure during boot.
_EXIT_FAILURE: Final[int] = 1

#: Exit code returned when a handled credential command did not complete.
_EXIT_CREDENTIAL_FAULT: Final[int] = 1


def _seed_context(argv: Sequence[str]) -> BootContext:
    """Build the seed :class:`~.contract.BootContext` from the sliced
    ``argv``.

    Resolves the workspace (pure path computation — directories are
    materialised later by the pipeline) and the brand, parses the command
    line once up front so the meta-request check can run before the pipeline,
    and seeds an empty closables list. The pipeline re-parses the invocation
    in its ``build-invocation`` stage; seeding it here keeps the context
    fully-typed and lets ``--help`` / ``--version`` short-circuit without
    running any stage.
    """
    return BootContext(
        argv=tuple(argv),
        workspace=create_workspace(),
        brand=BRAND,
        invocation=tokenize_invocation(argv),
        closables=[],
    )


def _render_help() -> None:
    """Render the help banner to stdout. Delegates to the launch
    :func:`~induscode.launch.render_usage`, which generates the full option
    reference from the single declarative flag table — so the help text can
    never drift from what the parser accepts."""
    sys.stdout.write(f"{render_usage()}\n")


def _render_version() -> None:
    """Render the version string to stdout: the brand name and the
    single-source :data:`~induscode.workspace.VERSION`."""
    sys.stdout.write(f"{BRAND.name} {VERSION}\n")


async def _drain_closables(ctx: BootContext) -> None:
    """Drain every teardown callback, latest-registered first, swallowing
    individual failures so one bad closer cannot mask the run's exit code or
    strand the rest."""
    for close in reversed(list(ctx.closables)):
        try:
            result = close()
            if inspect.isawaitable(result):
                await result
        except Exception:
            # Teardown failures are non-fatal; the exit code already
            # reflects the run.
            pass


async def _run_credential(ctx: BootContext) -> int | None:
    """Route a ``signin`` / ``signout`` credential command, if this
    invocation is one.

    Hands the raw argv to the launch
    :func:`~induscode.launch.run_credential_command` over a disk-backed vault
    scoped to the resolved workspace. Returns the process exit code when the
    command was handled (zero on success, non-zero with a printed fault
    otherwise), or ``None`` when the leading token was not a credential verb
    so the caller proceeds to a normal launch.

    The OAuth adapter registry is primed explicitly here (never at import
    time) so the OAuth-capable sign-in routes are available.
    """
    register_built_in_oauth_providers()
    result = await run_credential_command(
        list(ctx.argv),
        vault=create_auth_vault(ctx.workspace.auth_path),
        profile_dir=str(ctx.workspace.profile_dir),
    )
    if not result.handled:
        return None
    if result.fault is not None:
        sys.stderr.write(f"{format_credential_fault(result.fault)}\n")
        return _EXIT_CREDENTIAL_FAULT
    return _EXIT_OK


async def _run_package(ctx: BootContext) -> int | None:
    """Route an ``install`` / ``remove`` / ``update`` / ``list`` / ``config``
    package command, if this invocation is one.

    Hands the raw argv to the launch
    :func:`~induscode.launch.run_package_command` over a settings store
    resolved from the workspace, so the configured extension-package sources
    persist through the same two-tier store the rest of the app reads.
    Returns the process exit code when the command was handled, or ``None``
    when the leading token was not a package subcommand.
    """
    result = await run_package_command(
        list(ctx.argv),
        store=PreferenceStore.from_workspace(ctx.workspace, ctx.invocation.cwd),
    )
    if not result.handled:
        return None
    return result.code if result.code is not None else _EXIT_OK


async def boot(argv: Sequence[str]) -> int:
    """Boot the agent: resolve everything, dispatch to the chosen runner, and
    return the process exit code.

    :param argv: the arguments the launch was invoked with, already sliced
        (no interpreter / script path)
    :returns: the exit code the process should adopt
    """
    seeded = _seed_context(argv)

    # The credential command owns the invocation when the leading token is a
    # signin / signout verb; it falls through (handled: False) otherwise.
    credential = await _run_credential(seeded)
    if credential is not None:
        return credential

    # The package command owns the invocation when the leading token is an
    # install / remove / update / list / config verb; it falls through
    # otherwise.
    package = await _run_package(seeded)
    if package is not None:
        return package

    # Meta requests short-circuit before any stage runs or any directory is
    # touched.
    if wants_help(seeded.invocation):
        _render_help()
        return _EXIT_OK
    if wants_version(seeded.invocation):
        _render_version()
        return _EXIT_OK
    # `--list-models [filter]` prints the catalog and exits — no session, no
    # directory side effects — mirroring `--help` / `--version`.
    if seeded.invocation.list_models:
        filter = seeded.invocation.list_models_filter
        print_model_catalog(
            None,
            CatalogFilter(search=filter) if filter is not None else CatalogFilter(),
        )
        return _EXIT_OK

    ctx = await run_stages(seeded)
    try:
        runner = select_runner(ctx.invocation)
        return await runner.run(ctx)
    except Exception as error:  # noqa: BLE001 — expected failures become exit 1
        message = str(error) if str(error) else type(error).__name__
        sys.stderr.write(f"{BRAND.name}: {message}\n")
        return _EXIT_FAILURE
    finally:
        await _drain_closables(ctx)
