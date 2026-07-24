"""Session persistence + resume — integration tests (port of the TS
``runners/session-persist.test.ts``, all 3 cases).

Proves the loop that ``-r`` / ``-c`` depend on: a conductor built with a
``sessionsDir`` writes the transcript to a cwd-scoped ``.ndjson`` on disk,
the :class:`~induscode.sessions.SessionLibrary` (what the resume flags read)
finds it, and a fresh conductor can ``resume`` it by id. Before this wiring
the conductor defaulted to an in-memory store, so nothing was ever saved and
resume found nothing.

The agent is a network-free fake (the TS ``fakeAgent``): its ``prompt``
appends a user + assistant message to its own state, exactly enough for the
conductor's persist tail to write a real transcript.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from induscode.boot.contract import Invocation
from induscode.boot.runners.session import (
    WORKFLOW_TOOL_ENABLED,
    select_tools,
    session_scope_dir,
)
from induscode.conductor import (
    ConductorDeps,
    SessionConductorOptions,
    create_session_conductor,
)
from induscode.sessions import SessionLibrary


class FakeAgent:
    """A network-free agent whose ``prompt`` appends a user + assistant
    message (plain dict shapes, as the TS fake used plain objects — the
    conductor's codec passes dicts through on write and rebuilds typed
    messages on read)."""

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


class TestSessionPersistenceAndResume:
    def test_scopes_the_session_directory_per_cwd_with_the_dashed_layout(self) -> None:
        directory = session_scope_dir("/root/sessions", "/Users/me/proj")
        assert directory == os.path.join("/root/sessions", "--Users-me-proj--")

    async def test_persists_a_turn_to_disk_lists_it_and_resumes_it_by_id(
        self, tmp_path: Path
    ) -> None:
        directory = session_scope_dir(str(tmp_path), "/Users/me/proj")

        conductor = create_session_conductor(
            SessionConductorOptions(modelId="openai-codex/gpt-5.5", sessionsDir=directory),
            ConductorDeps(agent=FakeAgent()),
        )
        await conductor.submit("hi")

        # Written to disk as one .ndjson under the cwd-scoped dir.
        files = (
            [p.name for p in Path(directory).iterdir() if p.name.endswith(".ndjson")]
            if Path(directory).exists()
            else []
        )
        assert len(files) == 1

        # The library the resume flags read finds it.
        listing = await SessionLibrary(sessions_dir=directory).list()
        assert len(listing) == 1

        # A fresh conductor restores the conversation by id.
        resumed = create_session_conductor(
            SessionConductorOptions(modelId="openai-codex/gpt-5.5", sessionsDir=directory),
            ConductorDeps(agent=FakeAgent()),
        )
        await resumed.resume(listing[0].id)
        assert len(resumed.messages()) >= 2
        assert resumed.snapshot().phase == "idle"

    async def test_keeps_the_in_memory_store_when_no_sessions_dir_is_given(
        self, tmp_path: Path
    ) -> None:
        directory = session_scope_dir(str(tmp_path), "/Users/me/proj")
        conductor = create_session_conductor(
            SessionConductorOptions(modelId="openai-codex/gpt-5.5"),
            ConductorDeps(agent=FakeAgent()),
        )
        await conductor.submit("hi")
        assert not Path(directory).exists()


class TestWorkflowToolDisabled:
    """The multi-agent ``workflow`` tool is hidden from the session deck while
    :data:`WORKFLOW_TOOL_ENABLED` is ``False`` (parity with the TS
    ``WORKFLOW_TOOL_ENABLED`` switch in ``session.ts``)."""

    def test_workflow_is_disabled_by_default(self) -> None:
        assert WORKFLOW_TOOL_ENABLED is False

    def test_workflow_tool_is_never_in_the_selected_deck(self, tmp_path: Path) -> None:
        inv = Invocation(mode="oneshot", flags={}, rest=())
        names = {tool.name for tool in select_tools(str(tmp_path), inv)}
        assert "workflow" not in names
