"""Session ops — the concrete operation registry that drives the link
(port of TS ``src/channels/session-ops.ts``).

This is the single declarative source of every operation the link server
dispatches and the generated link client is built from. Each op binds a wire
``method`` name to a ``handle`` that delegates to the
:class:`~induscode.conductor.contract.SessionConductor` carried on the
:class:`~induscode.channels.contract.ChannelContext`; there is no per-method
dispatch ladder and no hand-written parallel client method. Adding a row here
adds both a server-handled method and a callable driver method.

The ops also own the :data:`~induscode.channels.contract.LinkSnapshot`
projection: the conductor exposes its internal
:class:`~induscode.conductor.contract.ConductorState`, and
:func:`project_snapshot` reshapes that into the flat, serializable wire
vocabulary a remote driver mirrors without holding a live conductor.

Port notes
----------
- Wire method names (``submit`` / ``abort`` / ``snapshot`` / ``resume`` /
  ``listModels`` / ``cycleModel``) and the snapshot field names/casing are
  kept **verbatim** from TS for cross-host compatibility.
- TS param interfaces (``SubmitParams`` etc.) typed the registry statically;
  the Python handlers index the decoded wire dict directly
  (``params["input"]``, ``params["sessionId"]``, ``params["modelId"]``).
- TS ``ctx.conductor.cycleModel?.(…)`` (optional method) becomes a ``getattr``
  probe for the Python conductor's ``cycle_model`` — same as the conductor
  contract's own port note for optional members.
- ``usage`` rides the snapshot through the one app-wide codec
  (:func:`~induscode.conductor.serialize.message_to_dict`, plan rule 2).
"""

from __future__ import annotations

from typing import Any

from induscode.channels.contract import (
    ChannelContext,
    ConductorState,
    LinkSnapshot,
    Op,
    OpRegistry,
    ThinkingLevel,
    define_ops,
)
from induscode.conductor.serialize import message_to_dict

__all__ = [
    "DEFAULT_THINKING",
    "SESSION_OPS",
    "project_snapshot",
]

#: The reasoning effort reported when a snapshot carries none of its own.
DEFAULT_THINKING: ThinkingLevel = "off"


# ---------------------------------------------------------------------------
# Snapshot projection
# ---------------------------------------------------------------------------


def project_snapshot(
    state: ConductorState,
    *,
    thinking: ThinkingLevel | None = None,
    sessionFile: str | None = None,
    autoCondense: bool | None = None,
    messageCount: int | None = None,
    queuedCount: int | None = None,
) -> LinkSnapshot:
    """Project a conductor :class:`ConductorState` onto the wire
    :data:`LinkSnapshot`.

    The snapshot is the link vocabulary: flat, serializable, and derived from
    — not a passthrough of — the conductor state. Busy flags are read off the
    coarse phase, the model and session identity off the state and its head,
    and the cumulative usage carried straight through (as its codec dict).
    Field names/casing are the verbatim TS wire vocabulary; ``sessionFile`` is
    omitted (not nulled) when absent, exactly as ``JSON.stringify`` dropped
    the undefined TS field.

    :param state: the immutable conductor state
    :param thinking: reasoning effort the conductor does not surface on state
    :param sessionFile: on-disk transcript file backing the session
    :param autoCondense: whether auto-condense is engaged (default ``True``)
    :param messageCount: nodes on the active transcript branch (default 0)
    :param queuedCount: inputs queued behind the in-flight turn (default 0)
    """
    snapshot: LinkSnapshot = {
        "model": state.modelId,
        "thinking": thinking if thinking is not None else DEFAULT_THINKING,
        "streaming": state.phase == "streaming" or state.phase == "tooling",
        "condensing": state.phase == "condensing",
        "faulted": state.phase == "faulted",
        "sessionId": state.head.sessionId,
        "autoCondense": autoCondense if autoCondense is not None else True,
        "messageCount": messageCount if messageCount is not None else 0,
        "queuedCount": queuedCount if queuedCount is not None else 0,
        "usage": message_to_dict(state.usage),
    }
    if sessionFile is not None:
        snapshot["sessionFile"] = sessionFile
    return snapshot


# ---------------------------------------------------------------------------
# The op set
# ---------------------------------------------------------------------------


async def _submit(params: Any, ctx: ChannelContext) -> LinkSnapshot:
    """Run a user turn to settlement and reply with a snapshot."""
    state = await ctx.conductor.submit(params["input"])
    return project_snapshot(state)


async def _abort(params: Any, ctx: ChannelContext) -> LinkSnapshot:
    """Cancel the in-flight turn and reply with a snapshot."""
    ctx.conductor.abort()
    return project_snapshot(ctx.conductor.snapshot())


async def _snapshot(params: Any, ctx: ChannelContext) -> LinkSnapshot:
    """Read the current state, projected to a :data:`LinkSnapshot`."""
    return project_snapshot(ctx.conductor.snapshot())


async def _resume(params: Any, ctx: ChannelContext) -> LinkSnapshot:
    """Restore a persisted session and reply with a snapshot."""
    await ctx.conductor.resume(params["sessionId"])
    return project_snapshot(ctx.conductor.snapshot())


async def _list_models(params: Any, ctx: ChannelContext) -> list[dict[str, Any]]:
    """List the model bound to the session (the active entry). Each row is the
    wire ``ModelEntry`` shape ``{"id", "active"}``."""
    active = ctx.conductor.snapshot().modelId
    return [{"id": active, "active": True}]


async def _cycle_model(params: Any, ctx: ChannelContext) -> LinkSnapshot:
    """Rotate the active model and reply with a snapshot. Probes for the
    conductor's optional ``cycle_model`` (TS ``cycleModel?.()``)."""
    cycle = getattr(ctx.conductor, "cycle_model", None)
    if callable(cycle):
        cycle(params["modelId"])
    return project_snapshot(ctx.conductor.snapshot())


#: The frozen link op set: every operation a driver can invoke, each
#: delegating to the conductor on the context.
#:
#: - ``submit``     — run a user turn to settlement and reply with a snapshot.
#: - ``abort``      — cancel the in-flight turn and reply with a snapshot.
#: - ``snapshot``   — read the current state, projected to a snapshot.
#: - ``resume``     — restore a persisted session and reply with a snapshot.
#: - ``listModels`` — list the model bound to the session (the active entry).
#: - ``cycleModel`` — rotate the active model and reply with a snapshot.
#:
#: The map is consumed verbatim by the server (data-driven dispatch) and by
#: the generated link client (its method set is exactly these keys).
SESSION_OPS: OpRegistry = define_ops(
    {
        "submit": Op(method="submit", handle=_submit),
        "abort": Op(method="abort", handle=_abort),
        "snapshot": Op(method="snapshot", handle=_snapshot),
        "resume": Op(method="resume", handle=_resume),
        "listModels": Op(method="listModels", handle=_list_models),
        "cycleModel": Op(method="cycleModel", handle=_cycle_model),
    }
)
