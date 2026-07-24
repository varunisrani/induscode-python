"""Session overlays — the transcript navigation dialogs.

Port of TS ``src/console/overlays/sessions.tsx``. This module owns the three
modal kinds that browse persisted or in-flight transcript state: the session
resume/list picker (``sessions``), the transcript-tree navigator (``tree``),
and the prior-user-turn picker (``userTurns``) used when branching or
forking.

Each flow maps the app's session vocabulary onto the framework dialog
shapes — a :class:`~induscode.sessions.SavedSession` becomes a
:class:`~indusagi.react_ink.SessionInfo`, a
:class:`~induscode.sessions.BranchNode` becomes a ``SessionTreeOption``, and
a :class:`~induscode.sessions.PriorTurn` becomes a ``UserMessageOption``.

Dialog-API inversion (port plan analysis 02, risk 1): the TS bodies loaded
their catalog/tree/turn data in ``useEffect`` and confirmed through callback
props; here each flow awaits its data load *before* pushing the dialog,
awaits the ``ModalScreen``'s dismissal result, and drives the matching
conductor verb (``resume`` / ``navigate_tree`` / ``fork``) after the await.
The session picker's mutating callbacks (deep re-list, delete, rename)
remain callbacks — the framework :class:`~indusagi.react_ink.SessionDialog`
invokes them mid-flight and maintains its own local list copy.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Sequence

from indusagi.react_ink import (
    SessionDialog,
    SessionInfo,
    SessionTreeOption,
    TreeDialog,
    UserMessageDialog,
    UserMessageOption,
)

from induscode.console.contract import ConsoleEvent, OverlayServices

if TYPE_CHECKING:
    from textual.app import App

    from induscode.sessions import BranchNode, PriorTurn, SavedSession

__all__ = [
    "run_prior_turns",
    "run_session_picker",
    "run_tree_navigator",
    "to_session_info",
    "to_tree_option",
    "to_turn_option",
]


# ---------------------------------------------------------------------------
# App → framework shape mappers
# ---------------------------------------------------------------------------


def to_session_info(row: "SavedSession") -> SessionInfo:
    """Project a catalog row onto the framework session-info shape a picker
    lists (the TS ``toSessionInfo``; an absent ``lastModified`` reads as 0)."""
    last_modified = row.lastModified if row.lastModified is not None else 0
    return SessionInfo(
        id=row.id,
        path=row.path,
        name=row.name,
        modified=datetime.fromtimestamp(last_modified / 1000.0),
        lastModified=int(last_modified),
        size=row.size,
        messageCount=row.messageCount,
        firstMessage=row.preview,
    )


def to_tree_option(node: "BranchNode") -> SessionTreeOption:
    """Project a navigator row onto the framework tree-option shape."""
    return SessionTreeOption(
        id=node.id,
        label=node.label,
        depth=node.depth,
        isLeaf=node.isLeaf,
        isCurrent=node.isCurrent,
    )


def to_turn_option(turn: "PriorTurn") -> UserMessageOption:
    """Project a fork candidate onto the framework user-message shape."""
    return UserMessageOption(entryId=turn.entryId, text=turn.text, preview=turn.preview)


# ---------------------------------------------------------------------------
# sessions — the resume / list picker
# ---------------------------------------------------------------------------


async def run_session_picker(
    app: "App[Any]",
    payload: object | None,
    services: OverlayServices | None,
) -> tuple[ConsoleEvent, ...]:
    """The session resume/list picker flow.

    The shallow current-folder listing seeds the dialog; the all-scope toggle
    loads the deep listing on demand. Picking a row resumes that session on
    the conductor (faults stay silent — the conductor emits a fault signal);
    delete/rename go through the :class:`~induscode.sessions.SessionLibrary`.
    """
    if services is None:
        return ()

    try:
        rows = await services.sessions.list()
        infos = [to_session_info(row) for row in rows]
    except Exception:
        infos = []

    try:
        current_path: str | None = services.sessions.path_of(
            services.conductor.snapshot().head.sessionId
        )
    except Exception:
        current_path = None

    async def load_all(progress: object | None = None) -> Sequence[SessionInfo]:
        try:
            deep = await services.sessions.list(deep=True)
            return [to_session_info(row) for row in deep]
        except Exception:
            return []

    async def delete(session: SessionInfo) -> None:
        try:
            await services.sessions.remove(session.id)
        except Exception:
            # Ignore — a missing file is already gone.
            pass

    async def rename(session: SessionInfo, name: str) -> None:
        try:
            await services.sessions.rename(session.id, name)
        except Exception:
            # Ignore — collision / missing source surfaces via the unchanged list.
            pass

    chosen = await app.push_screen_wait(
        SessionDialog(
            current_sessions=infos,
            current_session_path=current_path,
            on_load_all_sessions=load_all,
            on_delete_session=delete,
            on_rename_session=rename,
        )
    )
    if chosen is not None:
        try:
            await services.conductor.resume(chosen.id)
        except Exception:
            # Surface nothing here; the conductor emits a fault signal.
            pass
    return ()


# ---------------------------------------------------------------------------
# tree — the branch navigator
# ---------------------------------------------------------------------------


async def run_tree_navigator(
    app: "App[Any]",
    payload: object | None,
    services: OverlayServices | None,
) -> tuple[ConsoleEvent, ...]:
    """The transcript-tree navigator flow for the active session: open the
    active transcript, flatten it to depth-annotated tree options, and jump
    the conductor's head to whichever node the user picks."""
    if services is None:
        return ()

    items: list[SessionTreeOption] = []
    try:
        session_id = services.conductor.snapshot().head.sessionId
        store = await services.sessions.open(session_id)
        if store is not None:
            items = [to_tree_option(node) for node in services.sessions.tree(store)]
    except Exception:
        items = []

    node = await app.push_screen_wait(TreeDialog(items=items))
    if node is not None and node.id is not None:
        try:
            await services.conductor.navigate_tree(node.id)
        except Exception:
            # Surface nothing here; the conductor emits a fault signal.
            pass
    return ()


# ---------------------------------------------------------------------------
# userTurns — the prior-turn fork picker
# ---------------------------------------------------------------------------


async def run_prior_turns(
    app: "App[Any]",
    payload: object | None,
    services: OverlayServices | None,
) -> tuple[ConsoleEvent, ...]:
    """The prior-user-turn picker flow for the active session: list the past
    user turns as fork candidates and fork the transcript at whichever entry
    the user picks."""
    if services is None:
        return ()

    items: list[UserMessageOption] = []
    try:
        session_id = services.conductor.snapshot().head.sessionId
        store = await services.sessions.open(session_id)
        if store is not None:
            items = [to_turn_option(turn) for turn in services.sessions.prior_turns(store)]
    except Exception:
        items = []

    turn = await app.push_screen_wait(UserMessageDialog(items=items))
    if turn is not None:
        try:
            await services.conductor.fork(turn.entryId)
        except Exception:
            # Surface nothing here; the conductor emits a fault signal.
            pass
    return ()
