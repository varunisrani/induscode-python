"""The bridge network — mounting external MCP servers into the ledger.

This is the side-effecting half of bridge enrollment. The framework's
:func:`indusagi.interop.mount_protocol_bridge` does the protocol work: it
connects every configured server, lists each ready endpoint's tools, and hands
back a :class:`~indusagi.interop.MountedProtocolBridge` whose ``box``
(:class:`~indusagi.runtime.ToolBox`) advertises every grafted remote tool
under its qualified ``"<server>__<tool>"`` name through ``descriptors()`` and
whose shared ``runner`` routes a call back across the owning endpoint.

What this module adds on top:

- **Adaptation.** A ``ToolBox`` speaks the runtime's descriptor/runner
  contract; the conductor and catalog speak :data:`Capability` (the framework
  ``AgentTool``). :func:`bridge_box_to_capabilities` bridges the two, wrapping
  each descriptor + the shared runner into an ``AgentTool`` whose ``execute``
  invokes the runner and projects its opaque outcome onto an
  :class:`AgentToolResult` (a single text block).
- **Enrollment.** :func:`attach_bridge_capabilities` folds those adapted
  capabilities into a :class:`BridgeLedger` as ``enroll`` events, returning
  the new ledger, the live fleet (for teardown), and the typed status — never
  mutating a shared list. A wholesale mount failure becomes a ``bridge``
  :class:`DeckFault` ON the result, never raised, so a bad MCP configuration
  degrades the deck instead of sinking session bootstrap.
- **Cataloging.** :func:`bridge_capability_card` re-presents a grafted
  capability as a :class:`CapabilityCard`, so dynamic MCP tools surface in
  help/introspection beside the static catalog rows.

Failure isolation comes for free from the fleet: a server that faulted on
connect contributes no descriptors and is simply absent from the enrollment.

Port note — cancellation tokens: the runtime ``ToolRunner.run`` requires a
``CancelToken`` (the TS ``AbortSignal``); the framework exports no public
constructor for one, so — like the workspace locator's use of
``indusagi._internal.env`` — the adapter mints a placeholder from
``indusagi._internal.cancel`` when the caller passes no signal (the analogue
of the TS ``new AbortController().signal``).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from indusagi._internal.cancel import CancelToken
from indusagi.ai import TextContent
from indusagi.interop import (
    BridgeConfig,
    FleetStatus,
    ServerConfig,
    ServerFleet,
    is_protocol_fault,
)
from indusagi.interop import mount_protocol_bridge as _mount_protocol_bridge
from indusagi.runtime import ToolBox, ToolCall

from ..contract import (
    AgentToolResult,
    AnyCapability,
    CapabilityCard,
    DeckFault,
    Schema,
    capability_id,
    deck_fault,
)
from .ledger import BridgeLedger, EnrollRequest, enroll_bridge_card, withdraw_server

__all__ = [
    "AttachResult",
    "attach_bridge_capabilities",
    "bridge_box_to_capabilities",
    "bridge_capability_card",
    "bridge_config",
    "detach_bridge",
]


def _server_of_qualified(name: str) -> str:
    """One descriptor's server id, recovered from its qualified name."""
    sep = name.find("__")
    return name[:sep] if sep > 0 else ""


def _safe_stringify(value: object) -> str:
    """JSON-encode a value, degrading to ``str(value)`` if it is not
    serializable (the TS ``JSON.stringify`` try/catch)."""
    try:
        return json.dumps(value, indent=2, ensure_ascii=False)
    except Exception:
        return str(value)


def _project_outcome(output: object, is_error: bool) -> AgentToolResult:
    """Project a remote tool's opaque outcome onto an :class:`AgentToolResult`.

    The bridged ``ToolBox`` runner returns a runtime ``ToolOutcome`` whose
    ``output`` is opaque (an MCP server may return text, structured JSON, or a
    mix of content blocks). The capability contract requires content blocks,
    so we render the output into a single text block, preserving plain strings
    verbatim and JSON-encoding anything structured. The ``is_error`` flag
    rides straight through.

    :param output: the runner's opaque tool output
    :param is_error: whether the remote tool reported its own failure
    """
    if isinstance(output, str):
        text = output
    elif output is None:
        text = ""
    else:
        text = _safe_stringify(output)
    return AgentToolResult(
        content=(TextContent(text=text),),
        details=output,
        isError=is_error,
    )


# ---------------------------------------------------------------------------
# Adaptation: ToolBox descriptor/runner → AgentTool capability
# ---------------------------------------------------------------------------


class _BridgedCapability:
    """One grafted remote tool, adapted to the ``AgentTool`` shape.

    The descriptor's qualified name, description, and parameter schema are
    carried verbatim; ``execute`` defers to the box's shared runner — passing
    the cancel token through and projecting the outcome with
    :func:`_project_outcome`. The runner already knows how to route a call by
    name back to the owning endpoint, so the wrapper stays a thin shim.
    """

    __slots__ = ("name", "label", "description", "parameters", "_runner")

    def __init__(
        self, name: str, description: str, parameters: Schema, runner: object
    ) -> None:
        self.name = name
        # The model-facing label doubles as the qualified name; it is unique
        # across servers so it serves as a stable display handle too.
        self.label = name
        self.description = description
        # The bridge already normalized the remote schema to the provider-safe
        # subset; we thread it through as the capability's parameters mapping.
        self.parameters = parameters
        self._runner = runner

    async def execute(
        self,
        tool_call_id: str,
        params: object,
        signal: object = None,
        on_update: object = None,
    ) -> AgentToolResult:
        del on_update
        cancel = signal if isinstance(signal, CancelToken) else CancelToken()
        outcome = await self._runner.run(  # type: ignore[attr-defined]
            ToolCall(id=tool_call_id, name=self.name, input=params), cancel
        )
        return _project_outcome(outcome.output, outcome.is_error)


def bridge_box_to_capabilities(box: ToolBox) -> list[AnyCapability]:
    """Adapt every tool a mounted :class:`~indusagi.runtime.ToolBox`
    advertises into a list of :data:`Capability` objects the conductor and
    ledger consume.

    Each box descriptor becomes one ``AgentTool``: its qualified name,
    description, and parameter schema are carried verbatim, and its
    ``execute`` defers to the box's shared ``runner``.

    :param box: the tool box returned by ``mount_protocol_bridge``
    """
    runner = box.runner
    return [
        _BridgedCapability(
            name=descriptor.name,
            description=descriptor.description,
            parameters=descriptor.parameters,
            runner=runner,
        )
        for descriptor in box.descriptors()
    ]


def bridge_capability_card(capability: AnyCapability) -> CapabilityCard:
    """Re-present a grafted bridge capability as a :class:`CapabilityCard`.

    Lets dynamic MCP tools appear in the same catalog/help surface as the
    static cards: the card's ``build`` simply returns the already-live
    capability (the graft happened at mount time, so there is nothing further
    to construct). The owning server id is recovered from the qualified name
    for the summary.

    :param capability: a capability produced by
        :func:`bridge_box_to_capabilities`
    """
    server = _server_of_qualified(capability.name)
    summary = (
        f'{capability.description} (bridged from MCP server "{server}")'
        if server
        else capability.description
    )
    return CapabilityCard(
        id=capability_id(capability.name),
        title=capability.label,
        summary=summary,
        build=lambda _ctx: capability,
    )


# ---------------------------------------------------------------------------
# Enrollment: mount + fold into the ledger
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class AttachResult:
    """The outcome of attaching one or more MCP servers to a ledger.

    Bundles the new :class:`BridgeLedger` (with every reachable tool
    enrolled), the live :class:`~indusagi.interop.ServerFleet` the caller owns
    and must eventually tear down, the aggregate
    :data:`~indusagi.interop.FleetStatus` for rendering, the count of tools
    grafted, and a non-fatal :class:`DeckFault` when the mount itself failed
    wholesale.
    """

    # The ledger after enrolling every grafted capability.
    ledger: BridgeLedger
    # How many remote tools were enrolled.
    enrolled: int
    # The running fleet of endpoints; caller closes it via `detach_bridge`.
    fleet: ServerFleet | None = None
    # Aggregate per-server health, when a fleet came up.
    status: FleetStatus | None = None
    # A wholesale-mount fault, when connecting the bridge threw.
    fault: DeckFault | None = None


async def attach_bridge_capabilities(
    ledger: BridgeLedger, config: BridgeConfig
) -> AttachResult:
    """Mount external MCP servers and enroll their tools into the bridge
    ledger.

    Connects every server in ``config`` through the framework's
    ``mount_protocol_bridge``, adapts the resulting box into capabilities, and
    folds each one into ``ledger`` as an ``enroll`` event — yielding a *new*
    ledger (the input is untouched). The live fleet is returned so the caller
    can read status and later tear it down; a faulted server simply
    contributes no tools and is reflected in the status.

    A wholesale failure (the mount call itself raising) is caught and reported
    as a ``bridge`` :class:`DeckFault` on the result rather than raised, so a
    bad MCP configuration degrades the deck instead of sinking session
    bootstrap.

    :param ledger: the ledger to enroll into (left untouched)
    :param config: the set of MCP servers to connect and graft
    """
    try:
        mounted = await _mount_protocol_bridge(config)
    except Exception as cause:
        message = (
            f"bridge mount failed ({cause.kind}): {cause.message}"
            if is_protocol_fault(cause)
            else "bridge mount failed"
        )
        return AttachResult(
            ledger=ledger,
            enrolled=0,
            fault=deck_fault("bridge", message, cause),
        )

    capabilities = bridge_box_to_capabilities(mounted.box)
    next_ledger = ledger
    for capability in capabilities:
        next_ledger = enroll_bridge_card(
            next_ledger,
            EnrollRequest(
                capability=capability,
                server=_server_of_qualified(capability.name),
            ),
        )

    return AttachResult(
        ledger=next_ledger,
        enrolled=len(capabilities),
        fleet=mounted.fleet,
        status=mounted.fleet.status(),
    )


async def detach_bridge(
    ledger: BridgeLedger,
    fleet: ServerFleet,
    servers: Sequence[str] | None = None,
) -> BridgeLedger:
    """Detach one or more servers: retire their ledger entries and close the
    fleet.

    Withdraws every named server's live capabilities from ``ledger`` (or, when
    no names are given, every server present in the fleet status) and
    gracefully tears the fleet down (the Python fleet's ``tear_down()``; TS
    spelled it ``tearDown``). Returns the new ledger; the fleet is no longer
    usable after this resolves. The teardown is best-effort — a close that
    throws is swallowed so ledger withdrawal still completes.

    :param ledger: the current ledger (left untouched)
    :param fleet: the live fleet to close
    :param servers: optional subset of server ids to detach; defaults to all
    """
    ids = list(servers) if servers is not None else list(fleet.status().keys())
    next_ledger = ledger
    for server in ids:
        next_ledger = withdraw_server(next_ledger, server)
    try:
        await fleet.tear_down()
    except Exception:
        # Best-effort: the ledger already reflects the withdrawal.
        pass
    return next_ledger


def bridge_config(servers: Sequence[ServerConfig]) -> BridgeConfig:
    """Convenience: turn a flat list of MCP server descriptions into the
    :class:`~indusagi.interop.BridgeConfig` that
    :func:`attach_bridge_capabilities` expects.

    :param servers: the per-server transport configurations, in declaration
        order
    """
    return BridgeConfig(servers=tuple(servers))
