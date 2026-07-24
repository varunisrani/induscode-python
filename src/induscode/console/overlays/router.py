"""Overlay router — the single dispatch point for every modal overlay.

Port of TS ``src/console/overlays/host.tsx`` under the dialog-API inversion
(port plan analysis 02, risk 1). The TS ``OverlayHost`` mounted three group
components unconditionally and routed by ``ModalState.kind``, with each
dialog driving callback props until the host dropped the modal state. The
Python framework dialogs are ``ModalScreen[Result]`` values, so the router
becomes a *table of awaited flows*: :func:`open_overlay` looks the requested
:data:`~induscode.console.contract.ModalKind` up in
:data:`OVERLAY_HANDLERS`, awaits the matching ``push_screen_wait`` flow, and
boxes whatever reducer events the flow accumulated into a typed
:class:`OverlayOutcome`.

The reducer stays the modal bookkeeping authority: the App dispatches
``modal:open`` *before* awaiting :func:`open_overlay` and ``modal:close``
after folding the outcome's events, so :class:`ConsoleState.modal` mirrors
the screen stack exactly as the TS reducer mirrored the mounted dialog —
one open/close pair per user-raised overlay, even for the TS flows that
re-dispatched mid-dialog (sign-in → oauth is an awaited sub-flow now; see
``auth.py``).

``push_screen_wait`` requires an active Textual worker, so the App awaits
:func:`open_overlay` from a worker (``app.run_worker``), never from a
message handler directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Final, Mapping, TypeAlias

from induscode.console.contract import ConsoleEvent, ModalKind, OverlayServices

from .auth import run_oauth_flow, run_plugin, run_sign_in, run_sign_out
from .pickers import (
    run_model_picker,
    run_scoped_models,
    run_settings_picker,
    run_theme_picker,
)
from .sessions import run_prior_turns, run_session_picker, run_tree_navigator

if TYPE_CHECKING:
    from textual.app import App

__all__ = [
    "OVERLAY_HANDLERS",
    "OverlayFlow",
    "OverlayOutcome",
    "open_overlay",
]


@dataclass(frozen=True, slots=True)
class OverlayOutcome:
    """What one overlay flow settles with — the typed result the App folds.

    ``kind`` names the overlay that ran; ``events`` are the reducer events
    the flow accumulated (a committed ``scheme:set``, settings ``toggle:*``
    flips, sign-in ``status:set`` reports — never ``modal:*``, which stay the
    App's bookkeeping around the await).
    """

    #: The modal kind this outcome settles.
    kind: ModalKind
    #: Reducer events to fold once the overlay has closed, oldest first.
    events: tuple[ConsoleEvent, ...] = ()


#: One overlay flow: push the dialog(s) for a kind, await dismissal, apply
#: side effects, and return the reducer events to fold.
OverlayFlow: TypeAlias = Callable[
    ["App[Any]", object | None, OverlayServices | None],
    Awaitable[tuple[ConsoleEvent, ...]],
]


async def _run_none(
    app: "App[Any]",
    payload: object | None,
    services: OverlayServices | None,
) -> tuple[ConsoleEvent, ...]:
    """The inert ``none`` kind: nothing to raise (the TS host's
    ``kind === "none"`` short-circuit)."""
    return ()


#: The closed kind → flow dispatch table (TS routed by union exhaustiveness;
#: the key-coverage test pins this table against ``MODAL_KINDS``).
OVERLAY_HANDLERS: Final[Mapping[ModalKind, OverlayFlow]] = {
    "none": _run_none,
    "settings": run_settings_picker,
    "models": run_model_picker,
    "scopedModels": run_scoped_models,
    "theme": run_theme_picker,
    "sessions": run_session_picker,
    "tree": run_tree_navigator,
    "userTurns": run_prior_turns,
    "signIn": run_sign_in,
    "signOut": run_sign_out,
    "oauth": run_oauth_flow,
    "plugin": run_plugin,
}


async def open_overlay(
    app: "App[Any]",
    kind: ModalKind,
    payload: object | None = None,
    services: OverlayServices | None = None,
) -> OverlayOutcome:
    """Run the overlay flow for ``kind`` and settle with its outcome.

    The single entry point the App's modal plumbing awaits (from a worker —
    ``push_screen_wait`` demands one). An unknown kind, the ``none`` kind,
    and any kind opened without the runtime ``services`` it needs all settle
    inert — the TS groups rendered nothing for exactly those cases.

    :param app: the Textual app the dialogs are pushed onto
    :param kind: which overlay to raise
    :param payload: the opaque per-modal payload, narrowed by each flow
    :param services: the runtime handles overlays drive; absent on headless
        mount paths
    """
    handler = OVERLAY_HANDLERS.get(kind)
    if handler is None:
        return OverlayOutcome(kind=kind)
    events = await handler(app, payload, services)
    return OverlayOutcome(kind=kind, events=events)
