"""Todo capability — an in-memory checklist the agent sets/reads during a run.

App-novel and framework-agnostic: the store is a plain in-process tuple of
items, owned by the card and closed over by the built capability. No file
persistence, no session-branch reconstruction, no framework store — just a
mutable list the agent rewrites wholesale (the model is expected to send the
complete desired list on every ``set``, the same convention coding agents use
so the plan stays a single coherent snapshot rather than a diff stream).

Two operations are folded into one tool keyed by an ``action`` discriminant:

- ``read`` — return the current checklist as model-facing prose.
- ``set``  — replace the checklist with the supplied items (the authoritative
  new plan), then echo it back.

The card produces a :data:`Capability` (the framework ``AgentTool`` shape) so
the conductor consumes it verbatim as one of ``options.tools``.

Port note — TypeBox → dict-literal JSON Schema + runtime guards
---------------------------------------------------------------
The TS card's TypeBox schema becomes a plain JSON-schema mapping (the
framework's ``parameters: Mapping`` convention), and the compile-time
``Static`` typing it bought is replaced by defensive runtime guards: a
malformed ``action`` or ``items`` yields an ``isError`` result instead of an
exception, because nothing upstream is guaranteed to have validated the
model's arguments.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, TypeAlias

from indusagi.agent import AgentToolResult
from indusagi.ai import TextContent

from ..contract import Capability, CapabilityCard, DeckContext, Schema, capability_id

__all__ = [
    "TodoDetails",
    "TodoItem",
    "TodoLedger",
    "TodoState",
    "TodoWeight",
    "build_todo_capability",
    "todo_card",
]


# ---------------------------------------------------------------------------
# Store (in-memory, card-owned)
# ---------------------------------------------------------------------------

#: Lifecycle state of one checklist item.
TodoState: TypeAlias = Literal["pending", "active", "done", "dropped"]

#: Relative importance of one checklist item.
TodoWeight: TypeAlias = Literal["low", "normal", "high"]

_STATES: tuple[TodoState, ...] = ("pending", "active", "done", "dropped")
_WEIGHTS: tuple[TodoWeight, ...] = ("low", "normal", "high")


@dataclass(frozen=True, slots=True, kw_only=True)
class TodoItem:
    """One row of the in-memory checklist."""

    # The work to be done, phrased as a short imperative.
    task: str
    # Where the item stands right now.
    state: TodoState
    # How much it matters relative to the rest of the list.
    weight: TodoWeight


class TodoLedger:
    """A minimal in-process checklist store.

    Deliberately tiny and synchronous: the whole list lives in one field,
    :meth:`set` swaps it atomically, and :meth:`read` hands back an immutable
    tuple so a caller cannot mutate the store's backing sequence. One store is
    created per built capability, so two sessions never share a checklist.
    """

    def __init__(self) -> None:
        self._items: tuple[TodoItem, ...] = ()

    def set(self, next_items: Sequence[TodoItem]) -> tuple[TodoItem, ...]:
        """Replace the entire checklist with ``next_items``; returns the
        stored snapshot."""
        self._items = tuple(next_items)
        return self._items

    def read(self) -> tuple[TodoItem, ...]:
        """Return the current checklist as an immutable snapshot."""
        return self._items


# ---------------------------------------------------------------------------
# Parameters (dict-literal JSON Schema)
# ---------------------------------------------------------------------------

_TODO_ITEM_SCHEMA: Schema = {
    "type": "object",
    "properties": {
        "task": {
            "type": "string",
            "description": "Short imperative description of the work item.",
        },
        "state": {
            "type": "string",
            "enum": list(_STATES),
            "description": "Lifecycle state of the item.",
        },
        "weight": {
            "type": "string",
            "enum": list(_WEIGHTS),
            "description": "Relative importance of the item.",
        },
    },
    "required": ["task", "state", "weight"],
    "additionalProperties": False,
}

_TODO_PARAMS: Schema = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["read", "set"],
            "description": (
                "`read` returns the current checklist; `set` replaces it with "
                "the items you provide."
            ),
        },
        "items": {
            "type": "array",
            "items": _TODO_ITEM_SCHEMA,
            "description": (
                "The complete desired checklist. Required for `set` (send the "
                "whole list, not a delta); ignored for `read`."
            ),
        },
    },
    "required": ["action"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class TodoDetails:
    """Structured detail returned alongside the model-facing content."""

    # The action that was performed.
    action: Literal["read", "set"]
    # The checklist as it stands after the call.
    items: tuple[TodoItem, ...]


_TODO_DESCRIPTION = (
    'Maintain a working checklist for the current task. Call with `action:"set"` and a '
    "complete `items` list to record or revise your plan — always send the full intended "
    'list, since the previous one is discarded. Call with `action:"read"` to recall the '
    "current plan. Mark items `active` while in progress and `done` when finished so the "
    "list reflects real status; use `dropped` for work you decided to skip."
)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

_STATE_GLYPH: Mapping[str, str] = {
    "pending": "[ ]",
    "active": "[~]",
    "done": "[x]",
    "dropped": "[-]",
}


def _render_checklist(items: Sequence[TodoItem]) -> str:
    if not items:
        return "The checklist is empty."
    lines = []
    for item in items:
        weight = "" if item.weight == "normal" else f" ({item.weight})"
        lines.append(f"{_STATE_GLYPH[item.state]} {item.task}{weight}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Runtime guards (the Static<typeof TodoParams> stand-in)
# ---------------------------------------------------------------------------


def _field(params: object, key: str) -> object:
    """Read one argument off the model's params, whether they arrived as a
    mapping (the wire form) or an attribute-bearing object (direct callers)."""
    if isinstance(params, Mapping):
        return params.get(key)
    return getattr(params, key, None)


def _parse_items(raw: object) -> tuple[TodoItem, ...]:
    """Validate and coerce the ``items`` argument; raises :class:`ValueError`
    on any shape the schema would have rejected."""
    if raw is None:
        return ()
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ValueError("`items` must be an array of checklist items.")
    items: list[TodoItem] = []
    for entry in raw:
        if isinstance(entry, TodoItem):
            items.append(entry)
            continue
        if not isinstance(entry, Mapping):
            raise ValueError("each checklist item must be an object.")
        task = entry.get("task")
        if not isinstance(task, str) or task == "":
            raise ValueError("each checklist item requires a `task` string.")
        state = entry.get("state")
        if state not in _STATES:
            raise ValueError(
                "each checklist item requires a `state` of "
                "pending | active | done | dropped."
            )
        weight = entry.get("weight")
        if weight not in _WEIGHTS:
            raise ValueError(
                "each checklist item requires a `weight` of low | normal | high."
            )
        items.append(TodoItem(task=task, state=state, weight=weight))
    return tuple(items)


# ---------------------------------------------------------------------------
# Capability builder
# ---------------------------------------------------------------------------


class _TodoCapability:
    """The live todo capability — structurally an ``AgentTool``."""

    name = "todo"
    label = "Checklist"
    description = _TODO_DESCRIPTION
    parameters: Schema = _TODO_PARAMS

    def __init__(self) -> None:
        self._ledger = TodoLedger()

    async def execute(
        self,
        tool_call_id: str,
        params: object,
        signal: object = None,
        on_update: object = None,
    ) -> AgentToolResult:
        del tool_call_id, signal, on_update
        action = _field(params, "action")
        if action not in ("read", "set"):
            return AgentToolResult(
                content=(TextContent(text='`action` must be "read" or "set".'),),
                details=None,
                isError=True,
            )
        if action == "set":
            try:
                items = self._ledger.set(_parse_items(_field(params, "items")))
            except ValueError as bad:
                return AgentToolResult(
                    content=(TextContent(text=str(bad)),),
                    details=None,
                    isError=True,
                )
            heading = "Checklist updated:"
        else:
            items = self._ledger.read()
            heading = "Current checklist:"
        text = f"{heading}\n{_render_checklist(items)}"
        return AgentToolResult(
            content=(TextContent(text=text),),
            details=TodoDetails(action=action, items=items),
        )


def build_todo_capability(_ctx: DeckContext) -> _TodoCapability:
    """Build the todo capability, binding it to a freshly created in-memory
    ledger.

    The ledger is owned by the returned capability, so the checklist persists
    for the life of this capability instance (i.e. the session) without any
    external store.

    :param _ctx: the deck context (unused — the todo card needs no
        cwd/backends)
    """
    return _TodoCapability()


def _build(ctx: DeckContext) -> Capability:
    return build_todo_capability(ctx)


#: Catalog row for the todo capability — registered in ``APP_NOVEL_CARDS``.
todo_card = CapabilityCard(
    id=capability_id("todo"),
    title="Checklist",
    summary="Keep an in-memory checklist of the current task's steps; set or read it.",
    build=_build,
)
