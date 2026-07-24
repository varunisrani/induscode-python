"""Startup resume picker — the ``--resume`` Textual mount.

Port of the picker half of TS ``src/launch/pickers.ts``
``defaultResumeDeps().mountPicker``. The TS flow rendered the framework
React-Ink ``StartupSessionPicker`` on a real TTY *before* the main console
mounted and resolved with the session the user chose. This module is the
Python counterpart: it runs a tiny, dedicated Textual app that hosts the
framework :class:`~indusagi.react_ink.StartupSessionPicker` modal, awaits the
user's selection, and resolves it back to the launch layer's
:class:`~induscode.launch.contract.ResumeRef`.

Why a dedicated app rather than the in-console ``/resume`` overlay: the
``--resume`` flag is honoured by the boot ``repl_runner`` *before* the
:class:`~induscode.console.app.ConsoleApp` exists (the restored transcript
must be in place from the console's first frame), so there is no running
Textual app to ``push_screen`` onto yet. This host app exists only to show
the one picker and exit with the choice — the same UX the TS Ink mount gave:
the picker is shown, the user selects, and that session is the one the runner
resumes.

Shape bridge: the launch layer's ``ResumeRef`` is an
:class:`indusagi.agent.SessionInfo`; the framework picker consumes the
distinct (but field-compatible) :class:`indusagi.react_ink.SessionInfo`. The
mount converts each row for display and keeps a path-keyed index so the chosen
react-ink row is resolved back to the originating ``ResumeRef`` — exactly the
``byPath`` round-trip the TS ``mountPicker`` performed.

This module performs a real Textual mount, so the boot layer imports it
lazily (through the injected :class:`~induscode.launch.pickers.ResumeDeps`)
and never pays the Textual import cost on a headless / non-interactive path.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass

from textual.app import App, ComposeResult
from textual.widgets import Static

from indusagi.react_ink import SessionInfo as PickerSessionInfo
from indusagi.react_ink import StartupSessionPicker

from induscode.launch.contract import ResumeRef
from induscode.launch.pickers import ResumeDeps

__all__ = [
    "StartupResumeDeps",
    "default_startup_resume_deps",
    "to_picker_session_info",
]


def to_picker_session_info(ref: ResumeRef) -> PickerSessionInfo:
    """Project a launch-layer :class:`ResumeRef`
    (:class:`indusagi.agent.SessionInfo`) onto the framework picker's
    :class:`indusagi.react_ink.SessionInfo`. The two carry the same fields;
    this copies them across so the picker renders the row exactly as the
    in-console session dialog does."""
    return PickerSessionInfo(
        id=ref.id,
        path=ref.path,
        modified=ref.modified,
        lastModified=ref.lastModified,
        name=ref.name,
        size=ref.size,
        cwd=ref.cwd,
        messageCount=ref.messageCount,
        firstMessage=ref.firstMessage,
        allMessagesText=ref.allMessagesText,
    )


class _StartupPickerApp(App[None]):
    """A throwaway Textual app whose only job is to push the resume picker as
    a modal screen, capture the chosen session, and exit. Nothing is rendered
    on the base screen — the picker fills it."""

    CSS = """
    Screen {
        align: center middle;
    }
    """

    def __init__(
        self, sessions: Sequence[PickerSessionInfo], total_count: int
    ) -> None:
        super().__init__()
        self._sessions = list(sessions)
        self._total_count = total_count
        #: The path of the row the user chose, or ``None`` on dismissal.
        self.chosen_path: str | None = None

    def compose(self) -> ComposeResult:
        # An empty base; the picker modal is pushed on mount.
        yield Static("")

    def on_mount(self) -> None:
        self.push_screen(
            StartupSessionPicker(
                sessions=self._sessions, total_count=self._total_count
            ),
            self._on_picked,
        )

    def _on_picked(self, chosen: PickerSessionInfo | None) -> None:
        """The picker dismissed — stash the choice and tear the host app
        down so :meth:`run_async` returns control to the runner."""
        self.chosen_path = None if chosen is None else chosen.path
        self.exit(None)


@dataclass(frozen=True, slots=True)
class StartupResumeDeps:
    """A live :class:`~induscode.launch.pickers.ResumeDeps` that mounts the
    real Textual picker.

    The TTY probe is the same one the launch default used (stdin *and* stdout
    must be terminals); the picker mount runs the dedicated
    :class:`_StartupPickerApp` and resolves the chosen
    :class:`ResumeRef`. This replaces the launch layer's raising default on
    the interactive ``--resume`` path while leaving the non-TTY
    newest-session fast path — which never reaches ``mount_picker`` — exactly
    as it was.
    """

    def is_interactive(self) -> bool:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())

    async def mount_picker(
        self, sessions: Sequence[ResumeRef], total_count: int
    ) -> ResumeRef | None:
        """Mount the framework picker over ``sessions`` and resolve with the
        chosen row, or ``None`` when the user dismisses it.

        Mirrors the TS ``mountPicker``: the picker is handed framework
        session-info records and reports the one the user selected; the chosen
        path is resolved back to the originating ``ResumeRef`` so the runner
        maps it to the session id it resumes by."""
        by_path = {ref.path: ref for ref in sessions}
        picker_rows = [to_picker_session_info(ref) for ref in sessions]

        app = _StartupPickerApp(picker_rows, total_count)
        await app.run_async()

        if app.chosen_path is None:
            return None
        return by_path.get(app.chosen_path)


def default_startup_resume_deps() -> ResumeDeps:
    """Build the live, Textual-backed :class:`ResumeDeps` the repl runner
    injects into :func:`~induscode.launch.pickers.pick_resume_target` so the
    interactive ``--resume`` picker actually mounts."""
    return StartupResumeDeps()
