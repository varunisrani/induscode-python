"""Dispatch subsystem — public barrel.

The unified hook + tool-interception runtime, written against the frozen
``induscode.addons.contract`` surface:

- :class:`AddonEventDispatcher` — the single fan-out / transform / veto
  engine for the colon-named :data:`HookEvent` taxonomy. Folds every addon's
  :class:`EventSubscription` records into one ordered middleware pass
  (observe / transform / gate), short-circuits on the first veto, and derives
  its reserved (gate-bearing) event set from a data table
  (:data:`EVENT_TRAITS`) rather than a literal.
- :class:`AddonInterceptorChain` — the composable tool-call boundary. Folds
  every addon's :class:`ToolInterceptor` stages around one tool execution
  (enter forward, exit reverse), rewriting args/results or blocking the call,
  replacing the old tool wrapper plus before/after hook runner.

Both isolate handler/stage faults into :class:`AddonFault` records routed to
listeners so a misbehaving addon never crashes the agent loop. The
:func:`subscription` and :func:`interceptor` helpers mint the contract's
recorded shapes for hosts/tests that assemble them outside the full surface
builder.
"""

from __future__ import annotations

from .event_dispatcher import (
    EVENT_TRAITS,
    RESERVED_EVENTS,
    AddonEventDispatcher,
    EventTrait,
    subscription,
)
from .tool_interceptor import AddonInterceptorChain, interceptor

__all__ = [
    "AddonEventDispatcher",
    "AddonInterceptorChain",
    "EVENT_TRAITS",
    "EventTrait",
    "RESERVED_EVENTS",
    "interceptor",
    "subscription",
]
