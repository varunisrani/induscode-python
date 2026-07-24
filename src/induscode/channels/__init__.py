"""Channels subsystem — public barrel (port of TS ``src/channels/index.ts``).

Re-exports the FROZEN channels contract: the JSON-RPC 2.0 envelope constants
(:data:`PROTOCOL_VERSION`, :data:`OP_ERROR`, :func:`is_reply_ok`), the
declarative operation registry (:class:`Op`, :data:`OpRegistry`,
:func:`define_ops`), the NDJSON framer surface (:class:`NdjsonFramer` /
:func:`encode_line` / :func:`decode_lines`), the dialog primitives
(:class:`Ask` / :class:`Tell` / :class:`DialogBridge`), the
:class:`ChannelContext`, the wire session projection (:data:`LinkSnapshot` /
:func:`project_snapshot`), and the oneshot channel shapes
(:class:`OneshotRequest` / :class:`OneshotStrategy` / :func:`run_oneshot`) —
plus the link server, generated driver, and dialog bridge from
:mod:`induscode.channels.link`. Consumers import the channel surface from
``induscode.channels`` rather than reaching into individual modules.
"""

from __future__ import annotations

from induscode.channels.contract import (
    DEFAULT_CHANNEL_TIMINGS,
    LINK_SNAPSHOT_FIELDS,
    OP_ERROR,
    PROTOCOL_VERSION,
    REQUEST_ID_PREFIX,
    Ask,
    AskAnswer,
    ChannelContext,
    ChannelTimings,
    ConductorState,
    DialogBridge,
    LinkSnapshot,
    NdjsonFramer,
    OneshotRequest,
    OneshotShape,
    OneshotStrategy,
    Op,
    OpError,
    OpRegistry,
    ReadableChunks,
    RequestId,
    SessionConductor,
    Signal,
    Tell,
    ThinkingLevel,
    Usage,
    WritableLine,
    define_ops,
    is_reply_ok,
    mint_wire_id,
    resolve_timings,
    signal_to_wire,
)
from induscode.channels.framer import decode_lines, encode_line, ndjson_framer
from induscode.channels.link import (
    DIALOG_TABLE,
    DialogBridgeDeps,
    DialogSpec,
    LinkClient,
    LinkDriverHandle,
    LinkDriverIo,
    LinkRequestError,
    LinkServer,
    LinkServerIo,
    LinkedDialogBridge,
    create_dialog_bridge,
    create_link_driver,
    create_link_server,
    make_dialog_methods,
)
from induscode.channels.oneshot import inert_dialog, run_oneshot
from induscode.channels.ops import (
    OpRegistryHandle,
    UnknownOpError,
    build_ops,
    dispatch,
    has_op,
    methods_of,
)
from induscode.channels.session_ops import (
    DEFAULT_THINKING,
    SESSION_OPS,
    project_snapshot,
)

__all__ = [
    "Ask",
    "AskAnswer",
    "ChannelContext",
    "ChannelTimings",
    "ConductorState",
    "DEFAULT_CHANNEL_TIMINGS",
    "DEFAULT_THINKING",
    "DIALOG_TABLE",
    "DialogBridge",
    "DialogBridgeDeps",
    "DialogSpec",
    "LINK_SNAPSHOT_FIELDS",
    "LinkClient",
    "LinkDriverHandle",
    "LinkDriverIo",
    "LinkRequestError",
    "LinkServer",
    "LinkServerIo",
    "LinkSnapshot",
    "LinkedDialogBridge",
    "NdjsonFramer",
    "OP_ERROR",
    "OneshotRequest",
    "OneshotShape",
    "OneshotStrategy",
    "Op",
    "OpError",
    "OpRegistry",
    "OpRegistryHandle",
    "PROTOCOL_VERSION",
    "REQUEST_ID_PREFIX",
    "ReadableChunks",
    "RequestId",
    "SESSION_OPS",
    "SessionConductor",
    "Signal",
    "Tell",
    "ThinkingLevel",
    "UnknownOpError",
    "Usage",
    "WritableLine",
    "build_ops",
    "create_dialog_bridge",
    "create_link_driver",
    "create_link_server",
    "decode_lines",
    "define_ops",
    "dispatch",
    "encode_line",
    "has_op",
    "inert_dialog",
    "is_reply_ok",
    "make_dialog_methods",
    "methods_of",
    "mint_wire_id",
    "ndjson_framer",
    "project_snapshot",
    "resolve_timings",
    "run_oneshot",
    "signal_to_wire",
]
