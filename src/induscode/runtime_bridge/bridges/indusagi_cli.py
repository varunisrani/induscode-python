"""``indusagi-cli`` bridge — drives a peer agent over JSON-RPC (port of TS
``src/runtime-bridge/bridges/indusagi-cli.ts``).

Unlike the CLI bridges, the peer already speaks (a transport-framed form of)
the framework event vocabulary, so its messages map onto
:data:`~induscode.runtime_bridge.contract.NormalizedEvent` near-directly.
Each inbound ``ChildMessage.payload`` is a JSON-RPC frame:

- a **notification** ``{"method", "params"}`` streams one turn event:

  - ``stream/text``     params ``{delta}``                 → ``text``
  - ``stream/thinking`` params ``{delta}``                 → ``thinking``
  - ``stream/toolCall`` params ``{id, name, arguments}``   → ``tool_call``
  - ``session/resume``  params ``{resumeToken}``           → ``resume``
  - ``stream/done``     params ``{reason}``                → ``finish``
  - ``stream/error``    params ``{message, aborted}``      → ``failed``

- a **response** ``{"id", "result" | "error"}`` to the opening
  ``runExchange`` request: an ``error`` member fails the exchange; a
  ``result`` is treated as a terminal acknowledgement (``finish``) if the
  stream has not already settled.

The opening request is a JSON-RPC ``runExchange`` call carrying the context,
delegate provider, and resume token. The peer is reached only through the
injected ``ChildTransport``; no peer process is spawned here.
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
    "indusagi_cli_bridge",
    "make_indusagi_cli_bridge",
]

#: The adapter id this bridge answers to.
_ADAPTER: Final = "indusagi-cli"

#: The JSON-RPC method invoked to start a peer exchange.
_RPC_METHOD: Final = "runExchange"

#: The peer's finish reasons are the framework's own; narrow defensively.
_ALLOWED_REASONS: Final[tuple[FinishReason, ...]] = ("stop", "length", "toolUse")


def _as_finish_reason(raw: str | None) -> FinishReason:
    return raw if raw in _ALLOWED_REASONS else "stop"  # type: ignore[return-value]


def _tool_call_from_params(params: Mapping[str, Any]) -> ToolCall | None:
    """Build a ``ToolCall`` from a ``stream/toolCall`` notification's params."""
    id_ = str_field(params, "id")
    name = str_field(params, "name")
    if id_ is None or name is None:
        return None
    return ToolCall(id=id_, name=name, arguments=as_record(params.get("arguments")) or {})


def _handle_notification(
    method: str,
    params: Mapping[str, Any] | None,
    sink: BridgeEventSink,
) -> ParseStep:
    """Dispatch one JSON-RPC notification by method."""
    match method:
        case "stream/text":
            delta = str_field(params, "delta") if params is not None else None
            if delta is not None:
                sink.text(delta)
            return CONTINUE
        case "stream/thinking":
            delta = str_field(params, "delta") if params is not None else None
            if delta is not None:
                sink.thinking(delta)
            return CONTINUE
        case "stream/toolCall":
            call = _tool_call_from_params(params) if params is not None else None
            if call is not None:
                sink.tool_call(call)
            return CONTINUE
        case "session/resume":
            token = str_field(params, "resumeToken") if params is not None else None
            if token is not None:
                sink.emit(ResumeEvent(resumeToken=token))
            return CONTINUE
        case "stream/done":
            sink.finish_success(
                _as_finish_reason(str_field(params, "reason") if params is not None else None)
            )
            return DONE
        case "stream/error":
            message = (
                str_field(params, "message") if params is not None else None
            ) or "indusagi-cli error"
            aborted = params is not None and params.get("aborted") is True
            sink.finish_error(BridgeFailure(message=message, aborted=aborted, cause=params))
            return DONE
        case _:
            return CONTINUE


def _parse_frame(message: ChildMessage, sink: BridgeEventSink) -> ParseStep:
    """Parse one JSON-RPC frame (notification or response) into sink
    emissions."""
    frame = as_record(message.payload)
    if frame is None:
        return CONTINUE

    # A notification carries a `method`; a response carries `result` / `error`.
    method = str_field(frame, "method")
    if method is not None:
        return _handle_notification(method, as_record(frame.get("params")), sink)

    # Response to the opening call.
    if "error" in frame:
        error = as_record(frame.get("error"))
        detail = (
            str_field(error, "message") if error is not None else None
        ) or "indusagi-cli rpc error"
        sink.finish_error(BridgeFailure(message=detail, cause=frame.get("error")))
        return DONE
    if "result" in frame:
        # A bare result acknowledgement settles the exchange if streaming
        # notifications did not already emit a terminal `stream/done`.
        return DONE
    return CONTINUE


#: The reusable parser (no per-exchange state; the frame carries everything).
_parser: ChildParser = _parse_frame


def _opening_request(
    context: Context, opts: ExchangeOptions, spec: ExternalRuntimeSpec
) -> ChildRequest:
    """Build the opening JSON-RPC ``runExchange`` request."""
    return ChildRequest(
        body={
            "jsonrpc": "2.0",
            "id": opts.sessionId if opts.sessionId is not None else _RPC_METHOD,
            "method": _RPC_METHOD,
            "params": {
                "context": context,
                "delegate": spec.delegate,
                "resume": opts.resume,
                "cwd": opts.cwd,
                "sessionId": opts.sessionId,
            },
        }
    )


class _IndusagiCliBridge:
    """An ``indusagi-cli`` :class:`RuntimeBridge` bound to one spec (so the
    opening request can forward its ``delegate`` to the peer)."""

    adapter: RuntimeAdapterId = _ADAPTER

    __slots__ = ("_spec",)

    def __init__(self, spec: ExternalRuntimeSpec) -> None:
        self._spec = spec

    def run_exchange(
        self,
        model: Model,
        context: Context,
        opts: ExchangeOptions,
        transport: ChildTransport,
    ) -> AssistantMessageEventStream:
        return drive_exchange(
            model, opts, transport, _opening_request(context, opts, self._spec), _parser
        )

    def requires_credential(self, spec: ExternalRuntimeSpec) -> bool:
        return spec.authMode == "api-key"


def make_indusagi_cli_bridge(spec: ExternalRuntimeSpec) -> RuntimeBridge:
    """Build the ``indusagi-cli`` :class:`RuntimeBridge` (TS
    ``makeIndusagiCliBridge``). The bound :class:`ExternalRuntimeSpec` is
    captured so the opening request can forward its ``delegate`` to the peer;
    the broker constructs one bridge per spec it routes to.

    :param spec: the runtime annotation whose ``delegate`` the peer should target
    """
    return _IndusagiCliBridge(spec)


#: A default ``indusagi-cli`` bridge bound to a spec with no delegate. Use
#: :func:`make_indusagi_cli_bridge` when a delegate provider must be
#: forwarded.
indusagi_cli_bridge: RuntimeBridge = make_indusagi_cli_bridge(
    ExternalRuntimeSpec(adapter=_ADAPTER, authMode="external-cli")
)
