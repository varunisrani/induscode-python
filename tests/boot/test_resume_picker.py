"""``--resume`` interactive picker wiring — unit tests for the repl runner's
resume-deps seam (GAP #1).

These pin the fix that makes ``pindus --resume`` show the session picker on a
TTY instead of silently starting a fresh session. The launch layer's default
:class:`~induscode.launch.pickers.ResumeDeps` raises from ``mount_picker``
(the launch layer owns no Textual mount); the boot ``repl_runner`` injects a
Textual-backed deps on the interactive path. The runner exposes the
``set_resume_deps`` seam so a test can drive the picker over a fake mount that
returns a scripted selection — proving the raising launch default is never
reached, and the chosen session is the one resumed.

The sessions are real, persisted-to-disk transcripts (the same harness the
session-persist tests use), so ``_choose_resume_target`` lists exactly what a
live ``--resume`` would and maps the chosen file path back to its session id.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, Sequence

import pytest

# Imported via importlib: the `repl_runner` Runner instance is re-exported into
# `induscode.boot.runners.__init__`, which shadows the submodule attribute, so
# a plain `import ... as repl` would bind the Runner, not the module.
repl = importlib.import_module("induscode.boot.runners.repl_runner")

from induscode.boot import BRAND, WorkspaceOverrides, create_workspace
from induscode.boot.contract import BootContext, Invocation
from induscode.boot.runners.session import session_scope_dir
from induscode.conductor import (
    ConductorDeps,
    SessionConductorOptions,
    create_session_conductor,
)
from induscode.launch.contract import ResumeRef
from induscode.sessions import SessionLibrary

_CWD = "/Users/me/proj"


class FakeAgent:
    """A network-free agent whose ``prompt`` appends a user + assistant
    message — enough for the conductor's persist tail to write a real
    transcript (mirrors the session-persist test's fake)."""

    def __init__(self) -> None:
        self._messages: list[Any] = []

    def subscribe(self, fn: Any) -> Any:
        def unsubscribe() -> None:
            return None

        return unsubscribe

    async def prompt(self, input: str) -> None:
        self._messages.append({"role": "user", "content": input, "timestamp": 0})
        self._messages.append(
            {"role": "assistant", "content": "ok", "timestamp": 0, "stopReason": "stop"}
        )

    def abort(self) -> None:
        return None

    @property
    def state(self) -> Any:
        messages = self._messages

        class _State:
            model: Any = object()
            isStreaming = False

            @property
            def messages(self) -> list[Any]:
                return messages

        return _State()

    def replace_messages(self, next_messages: Any) -> None:
        self._messages[:] = list(next_messages)

    def set_model(self, model: Any) -> None:
        return None

    def set_system_prompt(self, prompt: str) -> None:
        return None

    def set_tools(self, tools: Any) -> None:
        return None


@pytest.fixture(autouse=True)
def restore_resume_deps():
    """Always restore the live Textual default after a test swaps in a fake,
    so the seam never leaks between tests."""
    yield
    repl.set_resume_deps(None)


async def _seed_two_sessions(sessions_dir: str) -> list[str]:
    """Write two real transcripts under the cwd-scoped sessions dir and return
    their ids (newest last)."""
    ids: list[str] = []
    for text in ("first session", "second session"):
        conductor = create_session_conductor(
            SessionConductorOptions(
                modelId="openai-codex/gpt-5.5", sessionsDir=sessions_dir
            ),
            ConductorDeps(agent=FakeAgent()),
        )
        await conductor.submit(text)
        ids.append(conductor.snapshot().head.sessionId)
    return ids


def _ctx_for_resume(tmp_path: Path) -> BootContext:
    """A boot context whose invocation requests ``--resume`` in ``_CWD``."""
    workspace = create_workspace(WorkspaceOverrides(home=tmp_path, env={}))
    invocation = Invocation(
        mode="repl", flags={}, rest=(), cwd=_CWD, resume=True
    )
    return BootContext(
        argv=("--resume",),
        workspace=workspace,
        brand=BRAND,
        invocation=invocation,
        closables=[],
    )


class _FakeResumeDeps:
    """A fake :class:`ResumeDeps`: an always-interactive TTY probe plus a
    ``mount_picker`` that records the sessions it was shown and returns a
    scripted selection (by index) — never raising the way the launch default
    does."""

    def __init__(self, choose_index: int | None) -> None:
        self.choose_index = choose_index
        self.shown: list[ResumeRef] = []
        self.mount_calls = 0

    def is_interactive(self) -> bool:
        return True

    async def mount_picker(
        self, sessions: Sequence[ResumeRef], total_count: int
    ) -> ResumeRef | None:
        self.mount_calls += 1
        self.shown = list(sessions)
        if self.choose_index is None:
            return None
        return sessions[self.choose_index]


class TestResumePickerWiring:
    async def test_injected_picker_selection_resumes_that_session(
        self, tmp_path: Path
    ) -> None:
        ctx = _ctx_for_resume(tmp_path)
        sessions_dir = session_scope_dir(ctx.workspace.sessions_dir, _CWD)
        ids = await _seed_two_sessions(sessions_dir)
        library = SessionLibrary(sessions_dir=sessions_dir)

        # The picker lists newest-first; pick the second-listed row and assert
        # the runner maps its path back to the right session id.
        deps = _FakeResumeDeps(choose_index=1)
        repl.set_resume_deps(lambda: deps)

        chosen_id = await repl._choose_resume_target(ctx, library)

        # The picker was actually mounted (the raising launch default never
        # ran), and it was shown both seeded sessions.
        assert deps.mount_calls == 1
        assert {ref.id for ref in deps.shown} == set(ids)
        # The id the runner resumes by is the one whose path the picker returned.
        listed = await library.list()
        path_by_id = {row.id: row.path for row in listed}
        chosen_path = deps.shown[1].path
        assert chosen_id is not None
        assert path_by_id[chosen_id] == chosen_path

    async def test_apply_resume_drives_the_conductor_with_the_picked_session(
        self, tmp_path: Path
    ) -> None:
        ctx = _ctx_for_resume(tmp_path)
        sessions_dir = session_scope_dir(ctx.workspace.sessions_dir, _CWD)
        ids = await _seed_two_sessions(sessions_dir)

        deps = _FakeResumeDeps(choose_index=0)
        repl.set_resume_deps(lambda: deps)

        # A fresh conductor scoped to the same sessions dir; _apply_resume
        # should restore the picked transcript onto it before any console
        # mount.
        conductor = create_session_conductor(
            SessionConductorOptions(
                modelId="openai-codex/gpt-5.5", sessionsDir=sessions_dir
            ),
            ConductorDeps(agent=FakeAgent()),
        )
        await repl._apply_resume(ctx, conductor)

        assert deps.mount_calls == 1
        # The restored conductor is idle (not faulted) and carries the
        # resumed transcript's messages.
        assert conductor.snapshot().phase == "idle"
        assert len(conductor.messages()) >= 2
        # The head session id matches one of the seeded sessions.
        assert conductor.snapshot().head.sessionId in ids

    async def test_dismissed_picker_falls_through_to_fresh(
        self, tmp_path: Path
    ) -> None:
        ctx = _ctx_for_resume(tmp_path)
        sessions_dir = session_scope_dir(ctx.workspace.sessions_dir, _CWD)
        await _seed_two_sessions(sessions_dir)
        library = SessionLibrary(sessions_dir=sessions_dir)

        # The user dismisses the picker (Esc): no session id, no fault.
        deps = _FakeResumeDeps(choose_index=None)
        repl.set_resume_deps(lambda: deps)

        chosen_id = await repl._choose_resume_target(ctx, library)
        assert deps.mount_calls == 1
        assert chosen_id is None

    async def test_default_resume_deps_is_the_textual_console_picker(self) -> None:
        # set_resume_deps(None) restores the live default, whose factory builds
        # the Textual-backed console picker deps (not the launch raising
        # default). Importing the factory proves the wiring resolves.
        repl.set_resume_deps(None)
        assert repl._resume_deps_factory is repl._default_resume_deps

        from induscode.console.resume_picker import (
            StartupResumeDeps,
            default_startup_resume_deps,
        )

        deps = repl._default_resume_deps()
        assert isinstance(deps, StartupResumeDeps)
        # The console factory yields the same Textual-backed deps type.
        assert isinstance(default_startup_resume_deps(), StartupResumeDeps)

    async def test_non_tty_path_never_mounts_the_picker(
        self, tmp_path: Path
    ) -> None:
        # On a non-interactive stdin the launch fast-path resolves the newest
        # session WITHOUT calling mount_picker — proving the picker is reached
        # only on a real terminal.
        ctx = _ctx_for_resume(tmp_path)
        sessions_dir = session_scope_dir(ctx.workspace.sessions_dir, _CWD)
        ids = await _seed_two_sessions(sessions_dir)
        library = SessionLibrary(sessions_dir=sessions_dir)

        class _NonTtyDeps(_FakeResumeDeps):
            def is_interactive(self) -> bool:
                return False

        deps = _NonTtyDeps(choose_index=0)
        repl.set_resume_deps(lambda: deps)

        chosen_id = await repl._choose_resume_target(ctx, library)
        assert deps.mount_calls == 0
        # The newest session (listed first) is resolved by the fast path.
        listed = await library.list()
        assert chosen_id == listed[0].id
        assert chosen_id in ids
