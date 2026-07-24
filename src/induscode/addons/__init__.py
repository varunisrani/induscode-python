"""Addons subsystem — public barrel.

Re-exports the FROZEN third-party customization contract: the
:class:`AddonManifest` an addon module provides and the :class:`AddonSurface`
its ``register`` entry point receives, the colon-named :data:`HookEvent`
taxonomy with its observe/transform/gate :data:`HookHandler` middleware and
the :class:`EventDispatcher` that runs them, the tool-boundary
:class:`ToolInterceptor` stages and the :class:`InterceptorChain` pipeline
that folds them around a tool execution, the capabilities an addon
contributes (:data:`AddonTool`, :class:`AddonCommand`), the injectable
:class:`ModuleLoader` + :class:`AddonDiscovery` loading seam, and the typed
:class:`AddonFault`.

Behavior modules:

- ``loader`` — the importlib-backed :class:`ModuleLoader` (the TS jiti
  sandbox collapses: Python addons are ``.py`` and ``import indusagi.*``
  just works), plus the verbatim path-hygiene helpers
  (:func:`scrub_invisible`, :func:`expand_path`, :func:`resolve_path`).
- ``manifest`` — scan a ``.indus/addons`` directory for entry modules
  (``*.py`` files and packages holding ``__init__.py``) and fold an
  :class:`AddonDiscovery` config into id-stamped :class:`AddonSource`
  records.
- ``dispatch`` — the unified :class:`AddonEventDispatcher` (observe /
  transform / gate) and the tool-boundary :class:`AddonInterceptorChain`,
  plus the :func:`subscription` / :func:`interceptor` minters.
- ``surface`` — the per-addon recording :class:`AddonSurface` the host hands
  to an addon's ``register``.
- ``host`` — the assembly point: discover + load (injectable loader),
  register each addon against a fresh surface, fold every
  :class:`RegisteredManifest` into one registry, and wire the dispatch
  engine + interceptor chain + collected commands/tools.

Consumers import the addon surface from ``induscode.addons`` rather than
reaching into individual modules.
"""

from __future__ import annotations

from .contract import (
    ADDONS_DIR,
    BUNDLED_NAMESPACES,
    AddonCommand,
    AddonDiscovery,
    AddonFault,
    AddonFaultKind,
    AddonFaultListener,
    AddonId,
    AddonManifest,
    AddonSource,
    AddonSurface,
    AddonTool,
    AgentMessage,
    AgentTool,
    AgentToolResult,
    ArgsRewrite,
    BundledNamespace,
    CommandContext,
    CommandRun,
    CommandSpec,
    Component,
    DispatchOutcome,
    EnterFn,
    EnterOutcome,
    EventDispatcher,
    EventSubscription,
    ExecOutcome,
    ExecuteFn,
    ExitFn,
    ExitOutcome,
    FrameworkHandles,
    GateDecision,
    GateHandler,
    HookEvent,
    HookHandler,
    HookKind,
    InterceptorChain,
    InterceptorStage,
    InterceptResult,
    KeyId,
    Model,
    ModuleLoader,
    ObserveHandler,
    RegisteredManifest,
    Schema,
    ThinkingLevel,
    ToolEnterContext,
    ToolExitContext,
    ToolInterceptor,
    TransformHandler,
    addon_fault,
    addon_id,
    empty_manifest,
)
from .dispatch import (
    AddonEventDispatcher,
    AddonInterceptorChain,
    interceptor,
    subscription,
)
from .host import AddonHost, AddonRegistry, AddonSurfaceBundle, create_addon_host
from .loader import create_module_loader, expand_path, resolve_path, scrub_invisible
from .manifest import discover_addons, discover_sources
from .surface import RecordingSurface, create_surface

__all__ = [
    "ADDONS_DIR",
    "AddonCommand",
    "AddonDiscovery",
    "AddonEventDispatcher",
    "AddonFault",
    "AddonFaultKind",
    "AddonFaultListener",
    "AddonHost",
    "AddonId",
    "AddonInterceptorChain",
    "AddonManifest",
    "AddonRegistry",
    "AddonSource",
    "AddonSurface",
    "AddonSurfaceBundle",
    "AddonTool",
    "AgentMessage",
    "AgentTool",
    "AgentToolResult",
    "ArgsRewrite",
    "BUNDLED_NAMESPACES",
    "BundledNamespace",
    "CommandContext",
    "CommandRun",
    "CommandSpec",
    "Component",
    "DispatchOutcome",
    "EnterFn",
    "EnterOutcome",
    "EventDispatcher",
    "EventSubscription",
    "ExecOutcome",
    "ExecuteFn",
    "ExitFn",
    "ExitOutcome",
    "FrameworkHandles",
    "GateDecision",
    "GateHandler",
    "HookEvent",
    "HookHandler",
    "HookKind",
    "InterceptResult",
    "InterceptorChain",
    "InterceptorStage",
    "KeyId",
    "Model",
    "ModuleLoader",
    "ObserveHandler",
    "RecordingSurface",
    "RegisteredManifest",
    "Schema",
    "ThinkingLevel",
    "ToolEnterContext",
    "ToolExitContext",
    "ToolInterceptor",
    "TransformHandler",
    "addon_fault",
    "addon_id",
    "create_addon_host",
    "create_module_loader",
    "create_surface",
    "discover_addons",
    "discover_sources",
    "empty_manifest",
    "expand_path",
    "interceptor",
    "resolve_path",
    "scrub_invisible",
    "subscription",
]
