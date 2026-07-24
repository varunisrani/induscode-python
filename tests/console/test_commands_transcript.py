"""Focused tests for the transcript / session-control slash group.

Port of TS ``src/console/slash/commands/transcript.test.ts`` (14 cases).
Each command is exercised against a scripted ``SlashContext`` fake that
records every effect it raises (reducer events, status toasts, modal opens,
conductor calls, exit requests). The assertions check that each verb raises
exactly the effect its contract promises and settles to ``handled`` without
throwing.

Port adaptation: per the locked calling convention every ``run`` is awaited,
and the TS ``setTimeout(0)`` flushes become ``await asyncio.sleep(0)`` — a
real flush for the fire-and-forget ``new_session`` task behind ``/clear`` /
``/new``, a harmless no-op for the now-inline ``/summarize-context`` and
``/reload`` bodies.
"""

from __future__ import annotations

import asyncio

from indusagi.react_ink import StatusMessage
from induscode.conductor import (
    BashOutcome,
    ConductorState,
    SessionHead,
    SessionStats,
    TokenTally,
)
from induscode.console.contract import BlocksClear, RowsSet, StatusClear
from induscode.console.slash_commands import transcript_commands
from induscode.console_slash import HANDLED, SlashCommand, SlashContext

# ---------------------------------------------------------------------------
# Scripted fakes
# ---------------------------------------------------------------------------


class FakeConductor:
    """The conductor stub the transcript group drives — every call lands on
    the owning recorder (the Python twin of the TS ``vi.fn`` conductor)."""

    def __init__(self, rec: "Recorder") -> None:
        self._rec = rec

    async def condense(self) -> None:
        self._rec.condensed += 1

    async def execute_bash(self, command: str, opts: object | None = None) -> BashOutcome:
        self._rec.bash_calls.append(command)
        return BashOutcome(output="", exitCode=0)

    def set_session_name(self, name: str) -> None:
        self._rec.names.append(name)

    def session_name(self) -> str | None:
        return self._rec.names[-1] if self._rec.names else None

    def stats(self) -> SessionStats:
        return SessionStats(
            sessionId="sess-1",
            userMessages=2,
            assistantMessages=3,
            toolCalls=1,
            toolResults=1,
            totalMessages=6,
            tokens=TokenTally(input=10, output=20, cacheRead=0, cacheWrite=0, total=30),
            cost=0.0123,
        )

    async def navigate_tree(self, node_id: str) -> None:
        self._rec.navigations.append(node_id)

    async def new_session(self) -> None:
        self._rec.new_sessions += 1

    def snapshot(self) -> ConductorState:
        return ConductorState(
            phase="idle",
            head=SessionHead(sessionId="sess-1", leaf="node-1"),
            usage=None,  # type: ignore[arg-type]  # TS fake: `usage: {} as never`
            contextTokens=0,
            modelId="anthropic/claude",
        )


class Recorder:
    """A ``SlashContext`` built from plain recording lambdas plus the fake
    conductor's call tallies."""

    def __init__(self, args: str = "") -> None:
        self.events: list[object] = []
        self.statuses: list[StatusMessage] = []
        self.modals: list[tuple[str, object | None]] = []
        self.blocks: list[object] = []
        self.exited = False
        self.condensed = 0
        self.names: list[str] = []
        self.bash_calls: list[str] = []
        self.navigations: list[str] = []
        self.new_sessions = 0

        def request_exit() -> None:
            self.exited = True

        self.conductor = FakeConductor(self)
        self.ctx = SlashContext(
            args=args,
            conductor=self.conductor,
            dispatch=self.events.append,
            open_modal=lambda kind, payload=None: self.modals.append((kind, payload)),
            close_modal=lambda: None,
            request_exit=request_exit,
            set_status=self.statuses.append,
            set_buffer=lambda text: None,
            append_block=self.blocks.append,
        )


def find(name: str) -> SlashCommand:
    """Resolve a command by canonical name or alias, asserting it exists."""
    for command in transcript_commands:
        if command.name == name:
            return command
    for command in transcript_commands:
        if name in command.aliases:
            return command
    raise AssertionError(f"no command for {name}")


# ---------------------------------------------------------------------------
# The suite (TS describe("transcriptCommands"))
# ---------------------------------------------------------------------------


class TestTranscriptCommands:
    def test_exposes_each_canonical_verb_plus_its_aliases(self) -> None:
        names = [c.name for c in transcript_commands]
        assert names == [
            "clear",
            "new",
            "summarize-context",
            "resume",
            "session",
            "branch",
            "timeline",
            "name",
            "reload",
            "quit",
            "exit",
        ]

        assert find("clear").aliases == ("reset",)
        assert find("summarize-context").aliases == ("condense", "compact")
        assert find("branch").aliases == ("fork",)
        assert find("timeline").aliases == ("tree",)
        assert find("resume").aliases == ("sessions",)

    async def test_clear_wipes_view_starts_new_session_then_toasts_info(self) -> None:
        rec = Recorder()
        outcome = await find("clear").run(rec.ctx)
        await asyncio.sleep(0)  # flush the fire-and-forget new_session task

        assert outcome == HANDLED
        assert rec.events == [
            RowsSet(rows=()),
            BlocksClear(),
            StatusClear(),
        ]
        # The real conversation lives in the conductor — clearing the view
        # alone was the old bug, so a new session must actually be opened.
        assert rec.new_sessions == 1
        assert rec.statuses == [
            StatusMessage(kind="info", text="Started a new session.")
        ]

    async def test_new_wipes_view_starts_new_session_then_toasts_info(self) -> None:
        rec = Recorder()
        outcome = await find("new").run(rec.ctx)
        await asyncio.sleep(0)

        assert outcome == HANDLED
        assert rec.events == [
            RowsSet(rows=()),
            BlocksClear(),
            StatusClear(),
        ]
        assert rec.new_sessions == 1
        assert rec.statuses == [
            StatusMessage(kind="info", text="Started a new session.")
        ]

    async def test_compact_sets_a_busy_status_and_drives_condense(self) -> None:
        rec = Recorder()
        outcome = await find("summarize-context").run(rec.ctx)
        await asyncio.sleep(0)

        assert outcome == HANDLED
        assert rec.statuses[0].kind == "busy"
        assert rec.statuses[-1].kind == "info"
        assert rec.condensed == 1

    async def test_compact_with_instructions_records_guidance_then_condenses(
        self,
    ) -> None:
        rec = Recorder("focus on the auth changes")
        await find("summarize-context").run(rec.ctx)
        await asyncio.sleep(0)

        assert rec.statuses[0].kind == "busy"
        assert "focus on the auth changes" in rec.statuses[0].text
        assert rec.condensed == 1
        assert len(rec.bash_calls) == 1

    async def test_resume_opens_the_sessions_modal(self) -> None:
        rec = Recorder()
        outcome = await find("resume").run(rec.ctx)

        assert outcome == HANDLED
        assert rec.modals == [("sessions", None)]

    async def test_session_appends_a_stats_block_and_toasts_a_summary(self) -> None:
        rec = Recorder()
        outcome = await find("session").run(rec.ctx)

        assert outcome == HANDLED
        assert len(rec.blocks) == 1
        assert len(rec.statuses) == 1
        assert rec.statuses[0].kind == "info"
        assert "6 messages" in rec.statuses[0].text

    async def test_fork_opens_the_user_turns_modal(self) -> None:
        rec = Recorder()
        await find("branch").run(rec.ctx)
        assert rec.modals == [("userTurns", None)]

    async def test_tree_opens_the_tree_modal(self) -> None:
        rec = Recorder()
        await find("timeline").run(rec.ctx)
        assert rec.modals == [("tree", None)]

    async def test_name_with_an_argument_sets_the_session_name(self) -> None:
        rec = Recorder("  auth-refactor ")
        outcome = await find("name").run(rec.ctx)

        assert outcome == HANDLED
        assert rec.names == ["auth-refactor"]
        assert len(rec.statuses) == 1
        assert rec.statuses[0].kind == "info"
        assert "auth-refactor" in rec.statuses[0].text

    async def test_name_with_no_argument_reports_the_current_name(self) -> None:
        rec = Recorder("   ")
        rec.names.append("existing-name")
        outcome = await find("name").run(rec.ctx)

        assert outcome == HANDLED
        assert len(rec.statuses) == 1
        assert rec.statuses[0].kind == "info"
        assert "existing-name" in rec.statuses[0].text

    async def test_reload_re_reads_session_resources_via_the_conductor(self) -> None:
        rec = Recorder()
        outcome = await find("reload").run(rec.ctx)
        await asyncio.sleep(0)

        assert outcome == HANDLED
        assert len(rec.navigations) == 1
        assert rec.statuses[-1].kind == "info"

    async def test_quit_and_exit_both_request_a_host_exit(self) -> None:
        quit_rec = Recorder()
        await find("quit").run(quit_rec.ctx)
        assert quit_rec.exited is True

        exit_rec = Recorder()
        await find("exit").run(exit_rec.ctx)
        assert exit_rec.exited is True

    async def test_every_command_resolves_to_a_settled_outcome(self) -> None:
        for command in transcript_commands:
            rec = Recorder()
            outcome = await command.run(rec.ctx)
            assert outcome.kind == "handled"
        await asyncio.sleep(0)  # settle any spawned background tasks
