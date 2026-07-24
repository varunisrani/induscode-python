"""Boot stage pipeline — the ordered list of :class:`~.contract.Stage`
transforms that turn a bare :class:`~.contract.BootContext` (argv + workspace
+ brand) into a fully-resolved one (parsed invocation, materialised
directories, applied upgrades, resolved startup resources, selected runner).

Port of TS ``src/boot/stages.ts``. The pipeline is data, not control flow:
:data:`STAGES` lists each step in order, and :func:`run_stages` folds an
*immutable* context through them — every stage receives a context and returns
its successor (built with :func:`dataclasses.replace`, never by mutating). A
stage may return an awaitable; the fold awaits each in turn so ordering and
side-effect sequencing are deterministic.

Stage order and intent:

1. ``locate-workspace``  — materialise the resolved workspace on disk
   (:func:`~induscode.workspace.ensure_dirs`). Pure path computation already
   happened when the initial context was built; this stage only ``mkdir``\\ s.
2. ``apply-upgrades``    — fold the idempotent
   :func:`~.upgrade.apply_upgrades` registry over the workspace (a no-op on
   an already-current profile).
3. ``build-invocation``  — parse ``argv`` into the typed invocation.
4. ``resolve-resources`` — best-effort construct the framework
   settings/auth/model graph; degrade to a minimal object if a framework
   piece is unavailable.
5. ``select-runner``     — no-op transform that exists for symmetry and
   tracing (the actual dispatch happens in :mod:`~.boot` after the pipeline,
   so the selected runner can own the exit code).
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Final

from indusagi.shell_app import Settings

from induscode.conductor import CatalogSource, ModelCatalog
from induscode.workspace import ensure_dirs

from .contract import BootContext, Stage, StartupResources
from .invocation import tokenize_invocation
from .upgrade import apply_upgrades

__all__ = [
    "STAGES",
    "build_invocation",
    "locate_workspace",
    "resolve_resources",
    "run_stages",
    "select_runner_stage",
    "upgrade_stage",
]


# ---------------------------------------------------------------------------
# Stages
# ---------------------------------------------------------------------------


def _locate_workspace(ctx: BootContext) -> BootContext:
    """Materialise the resolved workspace directories on disk. The workspace
    record was already computed (pure) when the initial context was
    assembled; this stage only ensures the directory subset exists. Returns
    the same context — only the filesystem side effects happen here."""
    ensure_dirs(ctx.workspace)
    return ctx


#: Stage 1 — materialise the workspace directories.
locate_workspace: Final[Stage] = Stage(name="locate-workspace", apply=_locate_workspace)


async def _apply_upgrades(ctx: BootContext) -> BootContext:
    """Run any pending one-time profile upgrades, idempotently. The driver is
    non-fatal: a step that fails is reported and retried on a later launch,
    never aborting boot. The context is returned unchanged (upgrades touch
    the filesystem, not the context)."""
    await apply_upgrades(ctx.workspace)
    return ctx


#: Stage 2 — fold the upgrade registry over the workspace.
#:
#: Port note: TS exported this stage as ``upgrade``; in Python that name
#: would shadow the :mod:`induscode.boot.upgrade` subpackage attribute on the
#: parent package, so it is exported as ``upgrade_stage``.
upgrade_stage: Final[Stage] = Stage(name="apply-upgrades", apply=_apply_upgrades)


def _build_invocation(ctx: BootContext) -> BootContext:
    """Parse ``argv`` into the typed invocation and thread it onto the
    context. The initial context carries a pre-parsed invocation (the
    bootstrapper parses once up front for the meta short-circuits); this
    stage replaces it with a fresh parse of the same argv."""
    return replace(ctx, invocation=tokenize_invocation(ctx.argv))


#: Stage 3 — re-parse the command line.
build_invocation: Final[Stage] = Stage(name="build-invocation", apply=_build_invocation)


def _load_default_settings() -> Settings | Mapping[str, object]:
    """Resolve the framework's baseline settings. Prefers the framework's
    published ``DEFAULT_SETTINGS``; a load failure degrades to an empty
    mapping without failing boot (the *shape* is what later phases rely on)."""
    try:
        from indusagi.shell_app import DEFAULT_SETTINGS

        return DEFAULT_SETTINGS
    except Exception:
        return {}


def _load_model_catalog() -> ModelCatalog:
    """Resolve the model catalog: a fresh conductor
    :class:`~induscode.conductor.ModelCatalog` over the live framework
    registry (constructed fresh so per-process custom-model loading does not
    leak across runs); degrades to an empty catalog when the framework
    registry is unavailable."""
    try:
        return ModelCatalog()
    except Exception:
        return ModelCatalog(
            CatalogSource(providers=lambda: [], models=lambda provider: [])
        )


def _build_startup_resources() -> StartupResources:
    """Construct the :class:`~.contract.StartupResources` graph, preferring
    framework-owned pieces and falling back to minimal placeholders. The
    credential graph stays an empty placeholder bag — the concrete vault is
    consulted directly by the session assembly."""
    return StartupResources(
        settings=_load_default_settings(),
        auth={},
        models=_load_model_catalog(),
    )


def _resolve_resources(ctx: BootContext) -> BootContext:
    """Best-effort assembly of the startup resource graph."""
    return replace(ctx, resources=_build_startup_resources())


#: Stage 4 — resolve the settings/auth/model graph (degrade-to-empty).
resolve_resources: Final[Stage] = Stage(name="resolve-resources", apply=_resolve_resources)


def _select_runner(ctx: BootContext) -> BootContext:
    """Marker / tracing stage for runner selection. The real dispatch is
    performed by :mod:`~.boot` after the pipeline so the chosen runner can
    own the process exit code; this stage keeps the ordered pipeline a
    faithful description of the launch sequence."""
    return ctx


#: Stage 5 — tracing no-op for runner selection.
select_runner_stage: Final[Stage] = Stage(name="select-runner", apply=_select_runner)


# ---------------------------------------------------------------------------
# The pipeline + fold
# ---------------------------------------------------------------------------

#: The launch pipeline, in execution order. Folded by :func:`run_stages`.
STAGES: Final[tuple[Stage, ...]] = (
    locate_workspace,
    upgrade_stage,
    build_invocation,
    resolve_resources,
    select_runner_stage,
)


async def run_stages(
    initial: BootContext,
    stages: Sequence[Stage] = STAGES,
) -> BootContext:
    """Fold an ordered list of :class:`~.contract.Stage` transforms over an
    immutable :class:`~.contract.BootContext`.

    Each stage receives the current context and returns its successor; the
    result of one stage is the input to the next. Awaits every stage result
    so async ordering is deterministic. The input ``initial`` is never
    mutated — stages produce new contexts via :func:`dataclasses.replace`.

    :param initial: the seed context (argv + workspace + brand + placeholder
        fields)
    :param stages: the ordered transforms to apply; defaults to :data:`STAGES`
    :returns: the fully-resolved context after every stage has run
    """
    ctx = initial
    for stage in stages:
        result = stage.apply(ctx)
        ctx = await result if inspect.isawaitable(result) else result
    return ctx
