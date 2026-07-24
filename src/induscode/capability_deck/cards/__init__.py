"""Capability cards — the app-novel capabilities the deck builds in-house.

Each card is a :class:`CapabilityCard`: metadata plus a ``build(ctx)`` factory
that mints a live :data:`Capability` (the framework ``AgentTool`` shape) for a
working context. These are written fresh against the framework contract — not
derived from any prior tooling layer — and stay framework-agnostic where the
behavior is original (todo and bg-process wrap only the stdlib + the deck
contract).

The connector and memory cards expose a thin, clearly-typed adapter seam over
a framework handle injected through :attr:`DeckContext.framework`; when no
handle is wired they degrade to a typed stub so every card builds and runs in
any environment, including tests.

:data:`APP_NOVEL_CARDS` is the contribution this package makes to the catalog;
the provisioner's profile table concatenates it onto the builtin-bridge cards
(the framework's file/shell/search/web tools) for the ``all`` profile.

Port note: the TS barrel also exported the ``Static``-derived
``XxxParamsType`` aliases; those compile-time types have no Python analogue
(parameters are plain JSON-schema mappings — see the deck contract's port
note) and are dropped here. Everything else is exported 1:1, snake_cased.
"""

from __future__ import annotations

from ..contract import CapabilityCard
from .bg_process import (
    DaemonDetails,
    DaemonState,
    DaemonTable,
    build_daemon_capability,
    daemon_card,
)
from .memory import (
    InMemoryStore,
    MEMORY_HANDLE_KEY,
    MemoryDetails,
    MemoryStore,
    build_memory_capability,
    memory_card,
)
from .saas import (
    RemoteExecution,
    RemoteToolSummary,
    SAAS_GATEWAY_KEY,
    SaasDetails,
    SaasGatewayPort,
    build_saas_capability,
    saas_card,
)
from .task import (
    DELEGATE_HANDLE_KEY,
    DelegateRequest,
    DelegateResult,
    DelegateRunner,
    TaskDetails,
    build_task_capability,
    task_card,
)
from .todo import (
    TodoDetails,
    TodoItem,
    TodoLedger,
    TodoState,
    TodoWeight,
    build_todo_capability,
    todo_card,
)

__all__ = [
    "APP_NOVEL_CARDS",
    "DELEGATE_HANDLE_KEY",
    "DaemonDetails",
    "DaemonState",
    "DaemonTable",
    "DelegateRequest",
    "DelegateResult",
    "DelegateRunner",
    "InMemoryStore",
    "MEMORY_HANDLE_KEY",
    "MemoryDetails",
    "MemoryStore",
    "RemoteExecution",
    "RemoteToolSummary",
    "SAAS_GATEWAY_KEY",
    "SaasDetails",
    "SaasGatewayPort",
    "TaskDetails",
    "TodoDetails",
    "TodoItem",
    "TodoLedger",
    "TodoState",
    "TodoWeight",
    "build_daemon_capability",
    "build_memory_capability",
    "build_saas_capability",
    "build_task_capability",
    "build_todo_capability",
    "daemon_card",
    "memory_card",
    "saas_card",
    "task_card",
    "todo_card",
]

#: The app-novel cards, in catalog order. The provisioner's profile table
#: concatenates these onto the builtin-bridge selection for the ``all``
#: profile.
APP_NOVEL_CARDS: tuple[CapabilityCard, ...] = (
    todo_card,
    daemon_card,
    task_card,
    saas_card,
    memory_card,
)
