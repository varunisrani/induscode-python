"""Sessions subsystem — public barrel (port of TS ``src/sessions/index.ts``).

Exposes the :class:`SessionLibrary` (the catalog-and-navigation layer over
the conductor's persisted transcripts) and its value contract — the
:class:`SavedSession` catalog row, the :class:`BranchNode` navigator row, and
the :class:`PriorTurn` fork candidate. Consumers import the session-library
surface from ``induscode.sessions`` rather than reaching into the individual
modules.

(The per-cwd ``--<cwd slug>--`` scope-dir helper is **not** here — it is
boot's, ported with ``boot/runners/session.py`` in the M4 launch/boot wave;
the library takes the already-scoped directory.)
"""

from __future__ import annotations

from induscode.sessions.contract import BranchNode, PriorTurn, SavedSession
from induscode.sessions.library import SessionLibrary

__all__ = [
    "BranchNode",
    "PriorTurn",
    "SavedSession",
    "SessionLibrary",
]
