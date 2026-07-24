"""Bridge-ledger — public barrel for event-sourced MCP tool enrollment.

Three concerns, one import site:

- **Keys** (``.key``) — content-addressed and ULID :data:`BridgeKey` minting,
  so re-enrolling the same external tool is an idempotent upsert.
- **Ledger** (``.ledger``) — the immutable :class:`BridgeLedger` value and its
  pure transitions: :func:`enroll_bridge_card` (upsert), :func:`retire` /
  :func:`withdraw_server` (splice), each returning a new ledger folded by the
  contract's :func:`reduce_ledger`.
- **Network** (``.network``) — the side-effecting half:
  :func:`attach_bridge_capabilities` mounting external MCP servers through the
  framework's ``mount_protocol_bridge``, adapting the returned ``ToolBox``
  into ``AgentTool``-shaped capabilities, and enrolling them into a ledger
  (wholesale mount failure surfaces as a ``bridge`` :class:`DeckFault` on the
  :class:`AttachResult`, never raised); :func:`detach_bridge` withdrawing a
  server set and best-effort tearing the fleet down.

The frozen shapes (:data:`BridgeKey`, :class:`BridgeEntry`,
:class:`LedgerSnapshot`, :func:`reduce_ledger`) continue to live in the deck
contract; this module re-exports the behavior that operates on them.
"""

from __future__ import annotations

from .key import bridge_content_key, bridge_ulid_key, qualify_bridge_name
from .ledger import (
    BridgeLedger,
    EnrollRequest,
    bridge_ledger_from_log,
    empty_bridge_ledger,
    enroll_bridge_card,
    live_capabilities,
    live_capabilities_for_server,
    retire,
    withdraw_server,
)
from .network import (
    AttachResult,
    attach_bridge_capabilities,
    bridge_box_to_capabilities,
    bridge_capability_card,
    bridge_config,
    detach_bridge,
)

__all__ = [
    "AttachResult",
    "BridgeLedger",
    "EnrollRequest",
    "attach_bridge_capabilities",
    "bridge_box_to_capabilities",
    "bridge_capability_card",
    "bridge_config",
    "bridge_content_key",
    "bridge_ledger_from_log",
    "bridge_ulid_key",
    "detach_bridge",
    "empty_bridge_ledger",
    "enroll_bridge_card",
    "live_capabilities",
    "live_capabilities_for_server",
    "qualify_bridge_name",
    "retire",
    "withdraw_server",
]
