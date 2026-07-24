"""Working-memory capability — read and update a persistent scratch note the
agent carries across turns.

Status: minimal in-memory implementation + clearly-typed seam for the
framework memory subsystem.

The framework's ``indusagi.memory`` facade is not yet populated with a public
working-memory store, so this card ships a self-contained, framework-agnostic
implementation: a single mutable text buffer the agent overwrites or appends
to, scoped to one built capability (one session). When the framework exposes a
persistent memory store, a host adapts it to the :class:`MemoryStore` port and
injects it via :attr:`DeckContext.framework` under :data:`MEMORY_HANDLE_KEY` —
the :data:`Capability` surface and the tool's wire contract do not change.

TODO(framework-memory): adapt ``indusagi.memory`` once it exports a public
working-memory store; read it from ``ctx.framework[MEMORY_HANDLE_KEY]``.

The single tool keys behavior on an ``action`` discriminant:

- ``read``    — return the current working-memory note.
- ``replace`` — overwrite the note with the supplied ``content``.
- ``append``  — add a line to the end of the note.

Port note: the TypeBox schema becomes a dict-literal JSON Schema; an unknown
``action`` yields a defensive ``isError`` result rather than relying on
upstream validation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from indusagi.agent import AgentToolResult
from indusagi.ai import TextContent

from ..contract import Capability, CapabilityCard, DeckContext, Schema, capability_id

__all__ = [
    "InMemoryStore",
    "MEMORY_HANDLE_KEY",
    "MemoryDetails",
    "MemoryStore",
    "build_memory_capability",
    "memory_card",
]


# ---------------------------------------------------------------------------
# Store (in-memory, card-owned) + injection seam
# ---------------------------------------------------------------------------

#: Key under which a host may wire a framework-backed memory store in later.
MEMORY_HANDLE_KEY = "memoryStore"


class MemoryStore(Protocol):
    """The narrow port the memory capability binds to.

    The in-memory default below satisfies it; a future framework-backed store
    can be adapted to the same three methods and injected through the context.
    """

    def read(self) -> str: ...

    def replace(self, content: str) -> None: ...

    def append(self, line: str) -> None: ...


class InMemoryStore:
    """A trivial in-process working-memory buffer, one per built capability."""

    def __init__(self) -> None:
        self._buffer = ""

    def read(self) -> str:
        return self._buffer

    def replace(self, content: str) -> None:
        self._buffer = content

    def append(self, line: str) -> None:
        self._buffer = line if not self._buffer else f"{self._buffer}\n{line}"


def _read_store(ctx: DeckContext) -> MemoryStore:
    handle = (ctx.framework or {}).get(MEMORY_HANDLE_KEY)
    if (
        handle is not None
        and callable(getattr(handle, "read", None))
        and callable(getattr(handle, "replace", None))
        and callable(getattr(handle, "append", None))
    ):
        return handle  # type: ignore[return-value] — structural check above
    return InMemoryStore()


# ---------------------------------------------------------------------------
# Parameters (dict-literal JSON Schema)
# ---------------------------------------------------------------------------

_MEMORY_PARAMS: Schema = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["read", "replace", "append"],
            "description": (
                "`read` returns the note; `replace` overwrites it; `append` adds a "
                "line to the end."
            ),
        },
        "content": {
            "type": "string",
            "description": (
                "New note body (for `replace`) or the line to add (for `append`). "
                "Ignored for `read`."
            ),
        },
    },
    "required": ["action"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class MemoryDetails:
    """Structured detail returned alongside the model-facing content."""

    action: Literal["read", "replace", "append"]
    ok: bool
    # Length of the note after the call, for quick status.
    length: int


_MEMORY_DESCRIPTION = (
    "Keep a small working-memory note that persists across turns — durable facts, decisions, "
    "or reminders you want to retain even after older messages scroll out of context. Use "
    '`action:"read"` to recall it, `action:"replace"` to rewrite it from scratch, and '
    '`action:"append"` to add a single line. Keep it concise; it is a scratchpad, not a log.'
)

_HEADINGS: Mapping[str, str] = {
    "read": "Working memory:",
    "replace": "Working memory replaced:",
    "append": "Working memory appended:",
}


def _field(params: object, key: str) -> object:
    if isinstance(params, Mapping):
        return params.get(key)
    return getattr(params, key, None)


# ---------------------------------------------------------------------------
# Capability builder
# ---------------------------------------------------------------------------


class _MemoryCapability:
    """The live working-memory capability — structurally an ``AgentTool``."""

    name = "memory"
    label = "Working memory"
    description = _MEMORY_DESCRIPTION
    parameters: Schema = _MEMORY_PARAMS

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    async def execute(
        self,
        tool_call_id: str,
        params: object,
        signal: object = None,
        on_update: object = None,
    ) -> AgentToolResult:
        del tool_call_id, signal, on_update
        action = _field(params, "action")
        if action not in ("read", "replace", "append"):
            return AgentToolResult(
                content=(
                    TextContent(
                        text='`action` must be "read", "replace", or "append".'
                    ),
                ),
                details=None,
                isError=True,
            )
        content = _field(params, "content")
        if action == "replace":
            self._store.replace(content if isinstance(content, str) else "")
        elif action == "append" and isinstance(content, str) and content:
            self._store.append(content)
        note = self._store.read()
        body = "(empty)" if not note else note
        return AgentToolResult(
            content=(TextContent(text=f"{_HEADINGS[action]}\n{body}"),),
            details=MemoryDetails(action=action, ok=True, length=len(note)),
        )


def build_memory_capability(ctx: DeckContext) -> _MemoryCapability:
    """Build the working-memory capability, binding it to an injected store
    when one is wired into the context, or a fresh in-memory store otherwise.

    :param ctx: the deck context; an optional store is read from
        ``ctx.framework[MEMORY_HANDLE_KEY]``
    """
    return _MemoryCapability(_read_store(ctx))


def _build(ctx: DeckContext) -> Capability:
    return build_memory_capability(ctx)


#: Catalog row for the working-memory capability.
memory_card = CapabilityCard(
    id=capability_id("memory"),
    title="Working memory",
    summary="Read and update a persistent scratch note that survives across turns.",
    build=_build,
)
