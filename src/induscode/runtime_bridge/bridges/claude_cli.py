"""``claude-cli`` bridge — drives an Anthropic-flavoured CLI that emits
line-delimited stream-json content blocks (port of TS
``src/runtime-bridge/bridges/claude-cli.ts``).

Wire dialect (each inbound ``ChildMessage.payload`` is one parsed JSON line
of the CLI's NDJSON stdout):

- ``{"type": "system", "subtype": "init", "session_id": …}`` — the CLI
  announces the session id it allocated; surfaced as a ``resume`` event so
  the broker can persist it and reattach the same CLI session later.
- ``{"type": "content_block_start", "content_block": {"type": …}}`` — a
  block opens; a ``tool_use`` block carries ``{id, name, input}`` which
  becomes a fully formed tool call immediately (the CLI batches the input).
- ``{"type": "content_block_delta", "delta": {"type", "text" | "thinking"}}``
  — a ``text_delta`` / ``thinking_delta`` chunk; mapped to a ``text`` /
  ``thinking`` normalized event. ``input_json_delta`` chunks (streamed tool
  arguments) are ignored here because the bridge emits the tool call from
  the terminal ``content_block_stop`` snapshot.
- ``{"type": "message_delta", "delta": {"stop_reason": …}}`` — carries the
  final stop reason, recorded for the eventual ``finish``.
- ``{"type": "message_stop"}`` / ``{"type": "result"}`` — the turn is over;
  finish with the recorded reason.
- ``{"type": "error", "error": {"message": …}}`` — a runtime fault.

The opening request is the user turn forwarded as the CLI's prompt body; the
spec's binary/args/env are the broker's concern when it builds the
transport, so this bridge only formats the protocol body.

The child process is reached exclusively through the injected
``ChildTransport``; no ``claude`` binary is spawned here.
"""

from __future__ import annotations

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
    "claude_cli_bridge",
]

#: The adapter id this bridge answers to.
_ADAPTER: Final = "claude-cli"


def _map_stop_reason(raw: str | None) -> FinishReason:
    """Map an Anthropic ``stop_reason`` string onto a normalized
    :data:`~induscode.runtime_bridge.contract.FinishReason`."""
    if raw == "max_tokens":
        return "length"
    if raw == "tool_use":
        return "toolUse"
    # "end_turn" / "stop_sequence" / anything else settles as a plain stop.
    return "stop"


def _tool_call_from_block(block: Mapping[str, Any]) -> ToolCall | None:
    """Extract a fully-formed ``ToolCall`` from a ``tool_use`` content block."""
    id_ = str_field(block, "id")
    name = str_field(block, "name")
    if id_ is None or name is None:
        return None
    input_ = as_record(block.get("input")) or {}
    return ToolCall(id=id_, name=name, arguments=input_)


def _make_parser() -> ChildParser:
    """Parse one stream-json line into sink emissions. Records the last-seen
    stop reason on a small per-exchange closure so ``message_stop`` can
    finish with it."""
    stop_reason: FinishReason = "stop"

    def parse(message: ChildMessage, sink: BridgeEventSink) -> ParseStep:
        nonlocal stop_reason
        payload = as_record(message.payload)
        if payload is None:
            return CONTINUE
        type_ = str_field(payload, "type")

        match type_:
            case "system":
                # Session init: surface the allocated session id as a resume token.
                if str_field(payload, "subtype") == "init":
                    session_id = str_field(payload, "session_id")
                    if session_id is not None:
                        sink.emit(ResumeEvent(resumeToken=session_id))
                return CONTINUE

            case "content_block_start":
                block = as_record(payload.get("content_block"))
                if block is not None and str_field(block, "type") == "tool_use":
                    call = _tool_call_from_block(block)
                    if call is not None:
                        sink.tool_call(call)
                return CONTINUE

            case "content_block_delta":
                delta = as_record(payload.get("delta"))
                if delta is None:
                    return CONTINUE
                delta_type = str_field(delta, "type")
                if delta_type == "text_delta":
                    text = str_field(delta, "text")
                    if text is not None:
                        sink.text(text)
                elif delta_type == "thinking_delta":
                    thinking = str_field(delta, "thinking")
                    if thinking is not None:
                        sink.thinking(thinking)
                # input_json_delta is intentionally dropped — see module header.
                return CONTINUE

            case "message_delta":
                delta = as_record(payload.get("delta"))
                stop_reason = _map_stop_reason(
                    str_field(delta, "stop_reason") if delta is not None else None
                )
                return CONTINUE

            case "error":
                error = as_record(payload.get("error"))
                detail = (
                    str_field(error, "message") if error is not None else None
                ) or "claude-cli error"
                sink.finish_error(BridgeFailure(message=detail, cause=payload.get("error")))
                return DONE

            case "message_stop" | "result":
                sink.finish_success(stop_reason)
                return DONE

            case _:
                return CONTINUE

    return parse


def _opening_request(context: Context, opts: ExchangeOptions) -> ChildRequest:
    """Build the opening request: forward the conversation context as the CLI
    prompt body, threading the resume token / cwd through so the transport
    layer can attach the right CLI session."""
    return ChildRequest(
        body={
            "type": "user",
            "context": context,
            "resume": opts.resume,
            "cwd": opts.cwd,
            "sessionId": opts.sessionId,
        }
    )


class _ClaudeCliBridge:
    """The ``claude-cli`` :class:`RuntimeBridge`. Stateless on the contract
    surface: it parses the injected transport's stream-json into the sink and
    returns the framework push stream."""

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
        # An external CLI that owns its own login needs no key on disk; an
        # api-key spec still resolves a credential from the vault.
        return spec.authMode == "api-key"


#: The shipped ``claude-cli`` bridge singleton.
claude_cli_bridge: RuntimeBridge = _ClaudeCliBridge()
