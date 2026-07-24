"""``codex-cli`` bridge — drives an OpenAI-flavoured CLI emitting ``--json``
turn/item events (port of TS ``src/runtime-bridge/bridges/codex-cli.ts``).

Wire dialect (each inbound ``ChildMessage.payload`` is one parsed ``--json``
event object):

- ``{"type": "thread.started", "thread_id": …}`` — the CLI opened a thread;
  surfaced as a ``resume`` event so the broker can persist the thread id and
  continue it on a later exchange.
- ``{"type": "response.output_text.delta", "delta": …}`` — a chunk of answer
  text.
- ``{"type": "response.reasoning_text.delta" | "response.reasoning.delta",
  "delta": …}`` — a chunk of reasoning text.
- ``{"type": "response.output_item.done", "item": …}`` /
  ``{"type": "item.completed", "item": …}`` — a completed item; a
  ``function_call`` / ``tool_call`` item becomes a fully-formed tool call
  (its ``arguments`` string is parsed into an object).
- ``{"type": "turn.completed" | "response.completed"}`` — the turn settled;
  finish (tool-bearing turns settle as ``toolUse``, else ``stop``).
- ``{"type": "error" | "turn.failed", "error" | "message": …}`` — a runtime
  fault.

Item-level ``*.delta`` text is preferred; if a CLI variant only emits whole
items, the completed-item handler still surfaces the text. The injected
``ChildTransport`` carries the events — no ``codex`` binary is spawned here.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Final

from induscode.runtime_bridge.contract import (
    AssistantMessageEventStream,
    BridgeEventSink,
    BridgeFailure,
    ChildMessage,
    ChildRequest,
    ChildTransport,
    Context,
    ExchangeOptions,
    ExternalRuntimeSpec,
    FinishReason,
    Model,
    ResumeEvent,
    RuntimeAdapterId,
    RuntimeBridge,
    ToolCall,
)

from ._drive import CONTINUE, DONE, ChildParser, ParseStep, as_record, drive_exchange, str_field

__all__ = [
    "codex_cli_bridge",
]

#: The adapter id this bridge answers to.
_ADAPTER: Final = "codex-cli"


def _parse_arguments(value: Any) -> Mapping[str, Any]:
    """Parse a ``--json`` item's ``arguments`` (a JSON string or an object)
    into a record."""
    if isinstance(value, str):
        if len(value) == 0:
            return {}
        try:
            parsed: Any = json.loads(value)
        except (ValueError, TypeError):
            return {}
        return as_record(parsed) or {}
    return as_record(value) or {}


def _tool_call_from_item(item: Mapping[str, Any]) -> ToolCall | None:
    """Build a ``ToolCall`` from a completed ``function_call`` /
    ``tool_call`` item."""
    name = str_field(item, "name")
    if name is None:
        return None
    id_ = str_field(item, "call_id") or str_field(item, "id") or name
    return ToolCall(id=id_, name=name, arguments=_parse_arguments(item.get("arguments")))


def _is_tool_item(item: Mapping[str, Any]) -> bool:
    """True when a completed item is a tool invocation."""
    item_type = str_field(item, "type")
    return item_type == "function_call" or item_type == "tool_call"


def _make_parser() -> ChildParser:
    """Parse one ``--json`` event into sink emissions. Tracks whether any
    tool call was surfaced so the terminal ``turn.completed`` can settle as
    ``toolUse``."""
    saw_tool_call = False

    def handle_completed_item(item: Mapping[str, Any], sink: BridgeEventSink) -> None:
        nonlocal saw_tool_call
        if _is_tool_item(item):
            call = _tool_call_from_item(item)
            if call is not None:
                sink.tool_call(call)
                saw_tool_call = True
            return
        # A non-tool completed item may carry the full text for CLI variants
        # that do not stream `output_text.delta`; surface it if present and
        # non-empty.
        text = str_field(item, "text")
        if text is not None and len(text) > 0:
            sink.text(text)

    def parse(message: ChildMessage, sink: BridgeEventSink) -> ParseStep:
        payload = as_record(message.payload)
        if payload is None:
            return CONTINUE
        type_ = str_field(payload, "type")

        match type_:
            case "thread.started":
                thread_id = str_field(payload, "thread_id")
                if thread_id is not None:
                    sink.emit(ResumeEvent(resumeToken=thread_id))
                return CONTINUE

            case "response.output_text.delta":
                delta = str_field(payload, "delta")
                if delta is not None:
                    sink.text(delta)
                return CONTINUE

            case "response.reasoning_text.delta" | "response.reasoning.delta":
                delta = str_field(payload, "delta")
                if delta is not None:
                    sink.thinking(delta)
                return CONTINUE

            case "response.output_item.done" | "item.completed":
                item = as_record(payload.get("item"))
                if item is not None:
                    handle_completed_item(item, sink)
                return CONTINUE

            case "error" | "turn.failed":
                error = as_record(payload.get("error"))
                detail = (
                    (str_field(error, "message") if error is not None else None)
                    or str_field(payload, "message")
                    or "codex-cli error"
                )
                cause = payload.get("error")
                sink.finish_error(
                    BridgeFailure(message=detail, cause=cause if cause is not None else payload)
                )
                return DONE

            case "turn.completed" | "response.completed":
                reason: FinishReason = "toolUse" if saw_tool_call else "stop"
                sink.finish_success(reason)
                return DONE

            case _:
                return CONTINUE

    return parse


def _opening_request(context: Context, opts: ExchangeOptions) -> ChildRequest:
    """Build the opening request: the conversation context as the CLI turn
    input."""
    return ChildRequest(
        body={
            "type": "turn",
            "context": context,
            "thread": opts.resume,
            "cwd": opts.cwd,
            "sessionId": opts.sessionId,
        }
    )


class _CodexCliBridge:
    """The ``codex-cli`` :class:`RuntimeBridge`."""

    adapter: RuntimeAdapterId = _ADAPTER

    def run_exchange(
        self,
        model: Model,
        context: Context,
        opts: ExchangeOptions,
        transport: ChildTransport,
    ) -> AssistantMessageEventStream:
        return drive_exchange(
            model, opts, transport, _opening_request(context, opts), _make_parser()
        )

    def requires_credential(self, spec: ExternalRuntimeSpec) -> bool:
        return spec.authMode == "api-key"


#: The shipped ``codex-cli`` bridge singleton.
codex_cli_bridge: RuntimeBridge = _CodexCliBridge()
