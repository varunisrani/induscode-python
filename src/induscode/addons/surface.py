"""AddonSurface implementation — the recording registration API.

This module realizes the contract's central design stance: an addon's
``register`` entry point is handed an :class:`~induscode.addons.contract.AddonSurface`
and *records* its intent — event subscriptions, tool interceptors, slash
commands, contributed tools — rather than mutating any shared runtime. Each
surface is a small, per-addon accumulator: every ``on`` / ``intercept_tool``
/ ``add_command`` / ``add_tool`` call appends to a private list, and
:meth:`RecordingSurface.manifest` reads the accumulated
:class:`RegisteredManifest` back out for the host to fold.

Because registration is pure recording, the host stays in control of *what to
do* with the contributions. The surface only:

- stamps every recorded shape with the owning :data:`AddonId` (so a later
  fault is attributable) and fills the ``match`` / ``name`` fields the
  surface methods take separately from the handler object;
- threads the host-supplied :class:`FrameworkHandles` through unchanged, so
  an addon can act at registration time and the same handles reach its
  command contexts; and
- returns an immutable snapshot from :meth:`RecordingSurface.manifest` (a
  frozen dataclass over tuples), so a read after ``register`` settles cannot
  be mutated by a stray later call.

The surface performs no dispatch, no loading, and no conflict resolution —
those are the host's job once it has folded every addon's manifest. Keeping
the surface this thin is what makes registration a description of capability
rather than a side effect on the agent.
"""

from __future__ import annotations

from .contract import (
    AddonCommand,
    AddonId,
    AddonSurface,
    AddonTool,
    CommandSpec,
    EventSubscription,
    FrameworkHandles,
    HookEvent,
    HookHandler,
    InterceptorStage,
    RegisteredManifest,
    ToolInterceptor,
)

__all__ = [
    "RecordingSurface",
    "create_surface",
]


# ---------------------------------------------------------------------------
# Recording surface
# ---------------------------------------------------------------------------


class RecordingSurface:
    """The concrete, per-addon :class:`AddonSurface` the host hands to one
    addon's ``register``.

    Construct one with :func:`create_surface` (the host mints a fresh surface
    per addon, scoped to that addon's :data:`AddonId` and the session's
    :class:`FrameworkHandles`). The surface accumulates contributions into
    private lists and exposes them as a frozen :class:`RegisteredManifest`
    once ``register`` has run.
    """

    def __init__(
        self,
        id: AddonId,
        handles: FrameworkHandles,
        version: str | None = None,
    ) -> None:
        """
        :param id: the addon this surface is scoped to (stamped onto every shape)
        :param handles: the session's framework handles, threaded through unchanged
        :param version: optional addon version, carried into the manifest
        """
        self._id = id
        self._handles = handles
        self._version = version
        # Event subscriptions recorded via `on`, in call order.
        self._subscriptions: list[EventSubscription] = []
        # Tool interceptors recorded via `intercept_tool`, in call order.
        self._interceptors: list[ToolInterceptor] = []
        # Slash commands recorded via `add_command`, in call order.
        self._commands: list[AddonCommand] = []
        # Contributed tools recorded via `add_tool`, in call order.
        self._tools: list[AddonTool] = []

    @property
    def id(self) -> AddonId:
        """The id of the addon this surface is scoped to."""
        return self._id

    @property
    def handles(self) -> FrameworkHandles:
        """The session's framework handles, threaded through unchanged."""
        return self._handles

    def on(self, event: HookEvent, handler: HookHandler) -> None:
        """Record a :data:`HookHandler` subscription to a colon-named
        :data:`HookEvent`.

        The handler's payload type is erased to the contract's recorded
        :class:`EventSubscription` shape; the dispatcher re-narrows it per
        dispatch.

        :param event: the event to hook
        :param handler: the observe/transform/gate middleware
        """
        self._subscriptions.append(
            EventSubscription(event=event, handler=handler, addon=self._id)
        )

    def intercept_tool(self, name: str, stage: InterceptorStage) -> None:
        """Record a :class:`ToolInterceptor`, filling its ``match`` (the tool
        name or ``"*"``) and ``addon`` from the surface around the supplied
        enter/exit stage.

        :param name: the tool name to intercept, or ``"*"`` for every tool
        :param stage: the enter/exit stage (its ``match``/``addon`` are filled here)
        """
        self._interceptors.append(
            ToolInterceptor(
                match=name,
                addon=self._id,
                enter=stage.enter,
                exit=stage.exit,
            )
        )

    def add_command(self, name: str, spec: CommandSpec) -> None:
        """Record a slash :class:`AddonCommand`, filling its ``name`` and
        ``addon`` from the surface around the supplied definition.

        :param name: the invocation token (no leading slash)
        :param spec: the command definition (its ``name``/``addon`` are filled here)
        """
        self._commands.append(
            AddonCommand(
                name=name,
                summary=spec.summary,
                addon=self._id,
                run=spec.run,
            )
        )

    def add_tool(self, card: AddonTool) -> None:
        """Record an LLM-callable :data:`AddonTool` the addon contributes.

        :param card: the framework tool to add to the session's deck
        """
        self._tools.append(card)

    def manifest(self) -> RegisteredManifest:
        """The accumulated :class:`RegisteredManifest` of everything recorded
        so far.

        Returns an immutable snapshot: the lists are copied into tuples on a
        frozen dataclass, so a later surface call cannot retroactively alter a
        manifest the host has already read, and a consumer cannot mutate the
        host's view either (the TS ``Object.freeze`` parity).
        """
        return RegisteredManifest(
            addon=self._id,
            version=self._version,
            subscriptions=tuple(self._subscriptions),
            interceptors=tuple(self._interceptors),
            commands=tuple(self._commands),
            tools=tuple(self._tools),
        )


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def create_surface(
    id: AddonId,
    handles: FrameworkHandles,
    version: str | None = None,
) -> AddonSurface:
    """Mint a fresh :class:`AddonSurface` for one addon.

    The host calls this once per addon, scoping the surface to that addon's
    :data:`AddonId` and the session's :class:`FrameworkHandles`, then passes
    the surface to the addon's ``register``. After ``register`` settles the
    host reads :meth:`AddonSurface.manifest` to obtain the contributions to
    fold.

    :param id: the addon the surface is scoped to
    :param handles: the framework handles the addon (and its commands) may act through
    :param version: optional addon version carried into the recorded manifest
    """
    return RecordingSurface(id, handles, version)
