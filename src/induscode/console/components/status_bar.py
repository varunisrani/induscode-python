"""StatusBar — the bottom chrome strip of the console.

Port of TS ``src/console/components/StatusBar.tsx``. Composes the framework's
:class:`~indusagi.react_ink.StatusLine` (the transient toast row) above its
:class:`~indusagi.react_ink.Footer` (the persistent session/usage strip),
both fed from a projected :class:`~indusagi.react_ink.SessionSnapshot`. The
console owns no rendering of its own here — it threads the resolved theme
adapter and the current snapshot/status into the framework widgets, which do
the layout. Purely presentational.

Port shape (analysis 02 §7 — "mostly collapses"): the Ink column ``<Box>``
becomes a :class:`~textual.containers.Vertical` holding the two framework
widgets, which the ``ConsoleApp`` docks at the bottom. Where TS re-rendered
with fresh props every frame, the Textual widgets are retained and reactive:
:meth:`StatusBar.update_state` threads one TS-shaped prop set (snapshot /
branch / provider count / status) into the children's reactives exactly as
the framework expects (``StatusLine.snapshot``/``.status``;
``Footer.snapshot``/``.branch``/``.available_provider_count``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.containers import Vertical

from indusagi.react_ink import Footer, StatusLine

if TYPE_CHECKING:
    from indusagi.react_ink import InkThemeAdapter, SessionSnapshot, StatusMessage

__all__ = ["StatusBar"]


class StatusBar(Vertical):
    """The toast row above the footer strip.

    Constructor inputs mirror the TS props (``theme`` / ``snapshot`` /
    ``branch`` / ``provider_count`` / ``status``); the children are created
    eagerly and exposed as :attr:`status_line` / :attr:`footer` so the host
    app can also reach them directly. Both framework widgets hide themselves
    until they have something to show, so an empty bar takes no rows.
    """

    DEFAULT_CSS = """
    StatusBar {
        width: 1fr;
        height: auto;
    }
    """

    def __init__(
        self,
        theme: InkThemeAdapter,
        *,
        snapshot: SessionSnapshot | None = None,
        branch: str | None = None,
        provider_count: int = 0,
        status: StatusMessage | None = None,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
        disabled: bool = False,
    ) -> None:
        # The framework strips, threaded exactly the props the TS StatusBar
        # forwarded: StatusLine gets snapshot + status, Footer gets snapshot
        # + branch + availableProviderCount.
        self.status_line = StatusLine(theme, snapshot=snapshot, status=status)
        self.footer = Footer(
            theme,
            snapshot=snapshot,
            branch=branch,
            available_provider_count=provider_count,
        )
        super().__init__(
            self.status_line,
            self.footer,
            name=name,
            id=id,
            classes=classes,
            disabled=disabled,
        )

    def update_state(
        self,
        snapshot: SessionSnapshot | None,
        *,
        branch: str | None = None,
        provider_count: int = 0,
        status: StatusMessage | None = None,
    ) -> None:
        """Thread a fresh TS-shaped prop set into the framework widgets.

        The console calls this once per projected snapshot (an agent event,
        a toast change, a branch move); the children's reactives re-render
        the strips in place.
        """
        self.status_line.snapshot = snapshot
        self.status_line.status = status
        self.footer.snapshot = snapshot
        self.footer.branch = branch
        self.footer.available_provider_count = provider_count
