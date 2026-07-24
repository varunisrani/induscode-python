"""Session Library contract — the value types the library surface speaks in
(port of TS ``src/sessions/contract.ts``).

The library sits on top of the conductor's persistent transcript store: it
enumerates the session files a workspace has accumulated, opens one back into
a live :class:`~induscode.conductor.transcript_store.TranscriptStore`, and
projects the resulting node tree into the flat shapes a navigator and a
forking picker consume.

These records are the *catalog/navigation* projections — the minimum a
chooser UI needs. They deliberately hold no framework message objects: text
is already reduced to a short preview, and identity is carried by stable
string ids so a caller can list, rename, delete, walk, and fork without
rehydrating payloads.

Field names keep the TS camelCase spelling (``lastModified``,
``messageCount``, ``entryId``, ``isLeaf``, ``isCurrent``) per the port
convention.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "BranchNode",
    "PriorTurn",
    "SavedSession",
]


# ---------------------------------------------------------------------------
# Saved-session catalog record
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SavedSession:
    """One persisted session as the library catalogs it — what a chooser
    shows in a list before anything is opened.

    ``id`` is the bare session identifier (the filename stem the conductor's
    filesystem backend writes to); ``path`` is its absolute on-disk location.
    The remaining fields are best-effort enrichments filled when the library
    is asked to peek inside a file: a derived ``name``, file
    ``lastModified``/``size``, the ``messageCount`` of conversational nodes,
    and a short ``preview`` of the opening user turn. Any of them may be
    ``None`` when only a shallow listing was taken.
    """

    #: Bare session identifier — the filename stem, no extension or directory.
    id: str
    #: Absolute on-disk path the session persists to.
    path: str
    #: Human-facing label for the session, when one could be derived.
    name: str | None = None
    #: Last-modified wall-clock time of the file, in epoch milliseconds.
    lastModified: float | None = None
    #: Byte size of the session file on disk.
    size: int | None = None
    #: Count of conversational (user/assistant/tool) nodes in the transcript.
    messageCount: int | None = None
    #: Short single-line excerpt of the opening turn, for at-a-glance
    #: recognition.
    preview: str | None = None


# ---------------------------------------------------------------------------
# Transcript-tree navigation node
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BranchNode:
    """One row in the flattened view of a loaded transcript tree.

    The conductor stores a branchable tree of nodes; a navigator wants a
    single ordered list it can render and select against. Each
    :class:`BranchNode` names its ``id``, its ``parent`` link (so a caller
    can still reconstruct the tree), a render-ready ``label``, the
    indentation ``depth`` from the root, and two flags: ``isLeaf`` for a tip
    of the tree and ``isCurrent`` for the node the active head points at.
    """

    #: Stable id of the underlying transcript node.
    id: str
    #: Parent node id, or ``None`` for a transcript root.
    parent: str | None
    #: Render-ready, depth-indented one-line label.
    label: str
    #: Distance from the root (a root is depth 0).
    depth: int
    #: True when this node has no children — a tip of the tree.
    isLeaf: bool
    #: True when the active head currently points at this node.
    isCurrent: bool


# ---------------------------------------------------------------------------
# Prior-turn fork candidate
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PriorTurn:
    """A past user turn offered as a fork point.

    To re-ask or re-edit an earlier prompt, a caller picks one of these and
    the conductor branches the transcript at ``entryId``. ``text`` is the
    full prompt text; ``preview`` is the trimmed single-line form a picker
    renders.
    """

    #: Id of the transcript node this user turn lives on (the fork target).
    entryId: str
    #: Full text of the user prompt.
    text: str
    #: Trimmed single-line excerpt of ``text``, for display.
    preview: str
