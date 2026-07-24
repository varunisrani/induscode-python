"""Link channel — public barrel (port of TS ``src/channels/link/index.ts``).

The link channel is the long-lived, bidirectional half of the channels
subsystem: a JSON-RPC 2.0 server that dispatches framed requests through an
op registry as concurrent tasks (``server``), a generated client built from a
``__getattr__`` trap rather than hand-written methods (``driver``), and the
ask / tell dialog bridge that both ends share (``dialog``). Consumers import
the link surface from ``induscode.channels.link`` rather than the individual
modules.
"""

from __future__ import annotations

from induscode.channels.link.dialog import (
    DIALOG_TABLE,
    DialogBridgeDeps,
    DialogSpec,
    LinkedDialogBridge,
    create_dialog_bridge,
    make_dialog_methods,
)
from induscode.channels.link.driver import (
    LinkClient,
    LinkDriverHandle,
    LinkDriverIo,
    LinkRequestError,
    create_link_driver,
)
from induscode.channels.link.server import (
    LinkServer,
    LinkServerIo,
    create_link_server,
)

__all__ = [
    "DIALOG_TABLE",
    "DialogBridgeDeps",
    "DialogSpec",
    "LinkClient",
    "LinkDriverHandle",
    "LinkDriverIo",
    "LinkRequestError",
    "LinkServer",
    "LinkServerIo",
    "LinkedDialogBridge",
    "create_dialog_bridge",
    "create_link_driver",
    "create_link_server",
    "make_dialog_methods",
]
