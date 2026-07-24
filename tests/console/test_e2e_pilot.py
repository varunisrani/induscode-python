"""End-to-end Pilot smoke over the real ConsoleApp mount (M5 wave 3 gate).

Drives the composed Textual surface through ``App.run_test()`` / ``Pilot``
over a SCRIPTED conductor — a fake satisfying the ``SessionConductor``
protocol (the channels/commands fake pattern) whose ``submit`` streams a
deterministic signal sequence, optionally parking mid-stream so a test can
observe the live tail or abort at a precise point. No network, no sleeps:
synchronization is ``pilot.pause()``, bounded ``wait_until`` polls over the
message pump, and ``app.workers.wait_for_complete()``.

The seven scripted scenarios of the wave-3 gate:

1. mount — banner, prompt editor, and status bar are composed and idle;
2. prompt round-trip — typing + Enter ledgers the user row, the scripted
   text signals stream into the live tail (observed while the turn is
   parked), and settlement clears busy and lands the turn in the transcript;
3. ``/help`` — the display block renders into the transcript;
4. ``!echo hi`` — the bash escape runs through ``conductor.execute_bash``
   and ledgers the bash note row;
5. Esc during a scripted busy turn — ``conductor.abort`` is called;
6. Ctrl+L — the model overlay opens over the scripted catalog and selecting
   a card calls ``select_model`` (modal bookkeeping returns to ``none``);
7. exit — double Ctrl+U and ``/quit`` both resolve exit code 0.

Plus the suggestion overlay (typing ``/he`` raises the dropdown) — the
console's replacement for the TS inline completion window.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, cast

from textual.containers import VerticalScroll

from indusagi.ai import AssistantMessage, TextContent, UserMessage, create_zero_usage

from induscode.console.overlays.boards import ModelBoard
from indusagi.react_ink.components.display_block import DisplayBlockView
from indusagi.react_ink.components.editor import PromptEditor
from indusagi.react_ink.components.messages.list import MessageEntry, MessageList

from induscode.conductor import (
    BashOutcome,
    ConductorState,
    FaultSignal,
    IdleSignal,
    ModelCardRef,
    PersistedSignal,
    PromptSignal,
    QueuedInput,
    QueueSignal,
    SessionHead,
    SessionStats,
    TextSignal,
    TokenTally,
    TurnEndSignal,
    conductor_fault,
)
from induscode.console.app import ConsoleApp
from induscode.console.components import Banner, StatusBar
from induscode.console.contract import OverlayServices
from induscode.console.theme import resolve_theme
from induscode.console_slash import build_registry
from induscode.console.slash_commands.transcript import transcript_commands
from induscode.console.slash_commands.workbench import workbench_commands
from induscode.sessions import SessionLibrary
from induscode.settings import PreferenceStore

# ---------------------------------------------------------------------------
# The scripted conductor
# ---------------------------------------------------------------------------

REFS: tuple[ModelCardRef, ...] = (
    ModelCardRef(
        id="anthropic/claude-x-1",
        provider="anthropic",
        modelId="claude-x-1",
        name="Claude X 1",
        reasoning=True,
    ),
    ModelCardRef(
        id="openai/gpt-q",
        provider="openai",
        modelId="gpt-q",
        name="GPT Q",
        reasoning=False,
    ),
)

SCRIPT_DELTAS: tuple[str, ...] = ("Hello", " from", " the scripted conductor.")
SCRIPT_TEXT = "".join(SCRIPT_DELTAS)


class ScriptedConductor:
    """A deterministic ``SessionConductor`` for Pilot scenarios.

    ``submit`` emits the scripted signal sequence on the app's loop. Two
    knobs make moments observable without sleeps:

    - ``hold_turn_end`` — an event the turn awaits *after* streaming its
      deltas and *before* settling, so a test can inspect the live tail
      mid-turn and then release it;
    - ``hang`` — the turn streams one delta, sets ``streaming_started``, and
      parks until ``abort()`` releases it (the Esc-abort scenario).
    """

    def __init__(self, refs: tuple[ModelCardRef, ...] = REFS) -> None:
        self._handlers: list[Any] = []
        self._messages: list[Any] = []
        self._stamp = 1_000_000
        self._state = ConductorState(
            phase="idle",
            head=SessionHead(sessionId="sess-e2e", leaf=None),
            usage=create_zero_usage(),
            contextTokens=0,
            modelId="anthropic/claude-x-1",
        )
        self.refs = list(refs)
        self.selected: list[str] = []
        self.bash_calls: list[tuple[str, Any]] = []
        self.submitted: list[str] = []
        self.abort_calls = 0
        self.queue: list[QueuedInput] = []
        self._busy = False
        self._thinking = "medium"
        self._name: str | None = None
        self.hold_turn_end: asyncio.Event | None = None
        self.hang = False
        self.streaming_started = asyncio.Event()
        self._parked: asyncio.Future[None] | None = None

    def _next_stamp(self) -> int:
        self._stamp += 1
        return self._stamp

    def emit(self, signal: Any) -> None:
        for handler in list(self._handlers):
            handler(signal)

    # -- the protocol ---------------------------------------------------------

    def subscribe(self, handler: Any) -> Any:
        self._handlers.append(handler)

        def off() -> None:
            if handler in self._handlers:
                self._handlers.remove(handler)

        return off

    def snapshot(self) -> ConductorState:
        return self._state

    def messages(self) -> list[Any]:
        return list(self._messages)

    def model(self) -> Any:
        return None

    def is_busy(self) -> bool:
        return self._busy

    def available_models(self) -> list[ModelCardRef]:
        return list(self.refs)

    def select_model(self, id: str) -> None:
        self.selected.append(id)

    def cycle_model(self, id: str) -> None:
        pass

    def pending_count(self) -> int:
        return len(self.queue)

    def pending_inputs(self) -> list[QueuedInput]:
        return list(self.queue)

    def enqueue(self, input: str, mode: str = "followUp") -> None:
        self.queue.append(QueuedInput(mode=cast(Any, mode), text=input))
        self.emit(QueueSignal(count=len(self.queue)))

    def clear_queue(self) -> None:
        self.queue.clear()

    def dequeue_last(self) -> str | None:
        return self.queue.pop().text if self.queue else None

    def stats(self) -> SessionStats:
        return SessionStats(
            sessionId="sess-e2e",
            userMessages=0,
            assistantMessages=0,
            toolCalls=0,
            toolResults=0,
            totalMessages=len(self._messages),
            tokens=TokenTally(input=0, output=0, cacheRead=0, cacheWrite=0, total=0),
            cost=0.0,
        )

    def thinking_level(self) -> Any:
        return self._thinking

    def set_thinking_level(self, level: Any) -> None:
        self._thinking = level

    def cycle_thinking_level(self) -> Any:
        return self._thinking

    def session_name(self) -> str | None:
        return self._name

    def set_session_name(self, name: str) -> None:
        self._name = name

    def abort(self) -> None:
        self.abort_calls += 1
        if self._parked is not None and not self._parked.done():
            self._parked.set_result(None)
        self._state = replace(self._state, phase="idle")
        self.emit(FaultSignal(fault=conductor_fault("aborted", "turn aborted by caller")))
        self.emit(IdleSignal())

    async def submit(self, input: str) -> ConductorState:
        if self._busy:
            self.enqueue(input)
            return self._state
        self._busy = True
        self.submitted.append(input)
        try:
            self.emit(PromptSignal(text=input))
            self._messages.append(UserMessage(content=input, timestamp=self._next_stamp()))
            self._state = replace(self._state, phase="streaming")
            if self.hang:
                self.emit(TextSignal(delta="thinking"))
                self.streaming_started.set()
                self._parked = asyncio.get_running_loop().create_future()
                await self._parked
                self._state = replace(self._state, phase="idle")
                return self._state
            for delta in SCRIPT_DELTAS:
                self.emit(TextSignal(delta=delta))
            if self.hold_turn_end is not None:
                await self.hold_turn_end.wait()
            self._messages.append(
                AssistantMessage(
                    content=(TextContent(text=SCRIPT_TEXT),),
                    api="scripted",
                    provider="scripted",
                    model=self._state.modelId,
                    usage=create_zero_usage(),
                    stopReason="stop",
                    timestamp=self._next_stamp(),
                )
            )
            self._state = replace(self._state, phase="idle")
            self.emit(TurnEndSignal(usage=create_zero_usage()))
            self.emit(PersistedSignal(entryId="entry-1"))
            self.emit(IdleSignal())
        finally:
            self._busy = False
        return self._state

    async def execute_bash(self, command: str, opts: Any = None) -> BashOutcome:
        self.bash_calls.append((command, opts))
        return BashOutcome(output="hi\n", exitCode=0)

    async def condense(self) -> None:
        pass

    async def fork(self, entryId: str) -> None:
        pass

    async def navigate_tree(self, nodeId: str) -> None:
        pass

    async def resume(self, sessionId: str) -> None:
        pass

    async def new_session(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Services + app assembly
# ---------------------------------------------------------------------------


class FakeVault:
    """The minimal AuthVault slice the mount path touches."""

    async def list_accounts(self, provider: str) -> list[str]:
        return []

    async def default_account(self, provider: str) -> str | None:
        return None


def make_services(tmp_path: Path, conductor: ScriptedConductor) -> OverlayServices:
    async def start_login(*args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        raise AssertionError("start_oauth_login must not run in these scenarios")

    async def open_url(url: str) -> bool:  # pragma: no cover
        return True

    return OverlayServices(
        conductor=cast(Any, conductor),
        settings=cast(
            Any,
            PreferenceStore.at_paths(tmp_path / "global.json", tmp_path / "project.json"),
        ),
        sessions=SessionLibrary(sessions_dir=str(tmp_path / "sessions")),
        list_login_providers=lambda: [],
        start_oauth_login=cast(Any, start_login),
        open_login_url=open_url,
        vault=cast(Any, FakeVault()),
    )


def build_app(
    tmp_path: Path,
    *,
    conductor: ScriptedConductor | None = None,
    with_services: bool = False,
) -> tuple[ConsoleApp, ScriptedConductor]:
    """A fresh app over a fresh scripted conductor, with the REAL transcript
    + workbench slash groups (so `/help` and `/quit` are live rows)."""
    scripted = conductor if conductor is not None else ScriptedConductor()
    services = make_services(tmp_path, scripted) if with_services else None
    app = ConsoleApp(
        cast(Any, scripted),
        theme=resolve_theme(None),
        slash=build_registry((*transcript_commands, *workbench_commands)),
        services=services,
        cwd=str(tmp_path),
    )
    return app, scripted


async def wait_until(
    pilot: Any, predicate: Callable[[], bool], *, tries: int = 100
) -> None:
    """Pump the message loop until ``predicate`` holds (bounded — a guard
    against hangs, not a pacing sleep)."""
    for _ in range(tries):
        if predicate():
            return
        await pilot.pause()
    raise AssertionError("condition never became true")


def _screen_rows(app: ConsoleApp) -> list[str]:
    """The whole live screen rendered to plain text rows — the actual painted
    cells, not the editor's internal document buffer. This is what a human sees
    in the terminal; the regression below asserts against it (the prior agent
    asserted only ``editor.get_text()``, the core buffer, which can be full
    while the rendered box shows nothing)."""
    strips = app.screen._compositor.render_strips()
    return ["".join(segment.text for segment in strip) for strip in strips]


def _editor_region_rows(app: ConsoleApp, editor: PromptEditor) -> list[str]:
    """The RENDERED rows of the editor's on-screen region, clipped to its
    column window — the border rows plus whatever content rows the box drew."""
    rows = _screen_rows(app)
    region = editor.region
    out: list[str] = []
    for y in range(region.y, min(region.y + region.height, len(rows))):
        out.append(rows[y][region.x : region.x + region.width])
    return out


def _editor_has_visible_cursor(app: ConsoleApp, editor: PromptEditor) -> bool:
    """True when a distinctly-styled cursor cell is painted inside the editor's
    region (TextArea draws the caret as a cell with a bright cursor background /
    reverse). A blank box with only border rows has no such cell."""
    strips = app.screen._compositor.render_strips()
    region = editor.region
    # The cursor-line background the body cells share; the caret cell carries a
    # DIFFERENT (bright) background, so a cell whose bg is neither the body bg
    # nor the surface marks the caret.
    for y in range(region.y + 1, min(region.y + region.height - 1, len(strips))):
        x = 0
        for segment in strips[y]:
            style = segment.style
            for _char in segment.text:
                if region.x <= x < region.x + region.width and style is not None:
                    if style.reverse or (
                        style.bgcolor is not None
                        and getattr(style.bgcolor, "triplet", None) is not None
                        and style.bgcolor.triplet is not None
                        and sum(style.bgcolor.triplet) > 360  # a bright caret bg
                    ):
                        return True
                x += 1
    return False


# ===========================================================================
# 1. Mount
# ===========================================================================


class TestMount:
    async def test_banner_editor_and_statusbar_are_composed(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()

            app.query_one("#banner", Banner)
            editor = app.query_one("#editor", PromptEditor)
            app.query_one("#statusbar", StatusBar)
            app.query_one("#transcript", MessageList)
            app.query_one("#live-tail", VerticalScroll)

            # Idle prompt: focused, empty, not busy; suggestions hidden.
            assert app.focused is editor
            assert editor.get_text() == ""
            assert app.console_state.busy is False
            assert app.query_one("#suggestions").display is False
            # The console registered + applied its own Textual theme.
            assert app.theme == "saffron"

    async def test_banner_is_scrollback_content_inside_the_transcript(
        self, tmp_path: Path
    ) -> None:
        # Defect-3 pin: the banner is the FIRST ITEM INSIDE the scrolling
        # transcript (TS parity: the masthead was inline frame content that
        # scrolled away), never a fixed sibling pinned above it.
        app, scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            banner = app.query_one("#banner", Banner)
            transcript = app.query_one("#transcript", MessageList)
            assert banner.parent is transcript
            assert transcript.children[0] is banner
            # A fresh empty session shows the banner (the log is not scrolled
            # past it, and the banner paints with real height on screen).
            assert transcript.scroll_offset.y <= 0
            assert banner.region.height > 0

    async def test_banner_scrolls_out_as_the_conversation_accumulates(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 24)) as pilot:
            await pilot.pause()
            transcript = app.query_one("#transcript", MessageList)
            banner = app.query_one("#banner", Banner)
            # Enough settled turns to overflow the viewport.
            for index in range(10):
                await app._handle_submit(f"prompt {index}")
            await app.workers.wait_for_complete()
            # The anchored log follows the new content down, carrying the
            # banner fully out of the visible window (it was previously a
            # fixed sibling that could never scroll).
            await wait_until(
                pilot,
                lambda: transcript.scroll_offset.y
                >= banner.virtual_region.y + banner.outer_size.height,
                tries=300,
            )


# ===========================================================================
# 1b. Keyboard focus discipline — typing ALWAYS lands in the editor
# ===========================================================================


class TestEditorKeyboardFocus:
    """The owner's bug: text could not be typed into the composer. The fix is
    that the prompt editor ALWAYS holds keyboard focus while no modal is open —
    the scroll containers are non-focusable so they can never win focus, and a
    stray click returns focus to the editor. These tests prove typing works
    without ever clicking, and that clicking the history never traps focus."""

    async def test_typing_immediately_after_mount_lands_in_the_editor(
        self, tmp_path: Path
    ) -> None:
        # No click anywhere: the editor is focused on mount and printable keys
        # bubble straight into it (the regression: the transcript scroll stole
        # focus and typing did nothing).
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            editor = app.query_one("#editor", PromptEditor)
            # The focused widget after mount IS the editor.
            assert app.focused is editor
            await pilot.press("h", "e", "l", "l", "o")
            assert editor.get_text() == "hello"

    async def test_scroll_containers_are_non_focusable(self, tmp_path: Path) -> None:
        # The transcript and the live tail can NEVER hold keyboard focus — that
        # is what guarantees the editor keeps it (Textual auto-focuses the first
        # focusable widget, and a click on a focusable scroll traps focus).
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            assert app.query_one("#transcript", MessageList).can_focus is False
            assert app.query_one("#live-tail", VerticalScroll).can_focus is False

    async def test_clicking_the_transcript_returns_focus_to_the_editor(
        self, tmp_path: Path
    ) -> None:
        # Click the history, then type: focus must return to the editor and the
        # text must land there (never lost to a focus-trapping scroll).
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            editor = app.query_one("#editor", PromptEditor)
            await pilot.click("#transcript")
            await pilot.pause()
            # Focus came straight back to the editor after the click.
            assert app.focused is editor
            await pilot.press("w", "o", "r", "l", "d")
            assert editor.get_text() == "world"

    async def test_typing_still_works_after_a_settled_turn(
        self, tmp_path: Path
    ) -> None:
        # After a full turn settles into the transcript, the editor still holds
        # focus and the next line types straight in (no click, no focus loss).
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await app._handle_submit("first turn")
            await app.workers.wait_for_complete()
            await pilot.pause()
            editor = app.query_one("#editor", PromptEditor)
            assert app.focused is editor
            await pilot.press("n", "e", "x", "t")
            assert editor.get_text() == "next"


# ===========================================================================
# 1c. Rendered-cells visibility — typed glyphs + cursor actually PAINT
# ===========================================================================


class TestEditorRendersTypedText:
    """The owner's screenshot bug: the prompt box drew its border but the
    CONTENT ROW WAS BLANK — typed text never appeared and there was no cursor.
    The buffer (``editor.get_text()``) filled while the rendered ``TextArea``
    showed nothing, because the editor's box collapsed to its border (0 content
    rows) inside the ``height: auto`` docked ``#chrome``: the framework
    ``PromptEditor`` ships ``height: auto; max-height: 30%`` and a ``tall``
    border, and a percentage max-height against the degenerate auto parent
    clamped the content viewport to 0 visible rows.

    These tests assert against the RENDERED SCREEN CELLS — what a human sees in
    the terminal — not the document buffer. The prior agent's tests only checked
    ``editor.get_text()``, which is exactly why this regression slipped through.
    """

    async def test_typed_text_is_painted_in_the_editor_content_row(
        self, tmp_path: Path
    ) -> None:
        # Type a visible phrase and assert the rendered editor region literally
        # contains it — i.e. the glyphs reached the screen, not just the buffer.
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            editor = app.query_one("#editor", PromptEditor)
            assert app.focused is editor
            for char in ["h", "e", "l", "l", "o", "space", "w", "o", "r", "l", "d"]:
                await pilot.press(char)
            await pilot.pause()

            # The core buffer filled (the necessary-but-insufficient prior check).
            assert editor.get_text() == "hello world"

            # The rendered box is NOT collapsed: it has the 2 border rows PLUS
            # at least one content row (a blank-content box would be height 2).
            assert editor.region.height >= 3
            assert editor.content_size.height >= 1

            # The decisive assertion: the typed glyphs are in the RENDERED cells
            # of the editor's region (a blank box would fail this).
            region_rows = _editor_region_rows(app, editor)
            assert any("hello world" in row for row in region_rows), (
                "typed text is not visible in the rendered editor region; "
                f"rows={region_rows!r}"
            )
            # And it is on the whole rendered screen too.
            assert "hello world" in "\n".join(_screen_rows(app))

    async def test_a_cursor_cell_is_visible_when_focused(
        self, tmp_path: Path
    ) -> None:
        # A focused editor must paint a caret cell in its content area, so the
        # user can see where typing lands (the bug had no cursor at all).
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            editor = app.query_one("#editor", PromptEditor)
            assert editor.has_focus
            await pilot.press("h", "i")
            await pilot.pause()
            assert _editor_has_visible_cursor(app, editor)

    async def test_empty_focused_editor_still_paints_a_content_row(
        self, tmp_path: Path
    ) -> None:
        # Even with an empty buffer the box reserves its content row (so the
        # caret shows the moment focus lands) — it is never a 2-row border-only
        # shell.
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            editor = app.query_one("#editor", PromptEditor)
            assert editor.get_text() == ""
            assert editor.region.height >= 3
            assert editor.content_size.height >= 1

    async def test_multiline_input_grows_the_box_and_paints_each_line(
        self, tmp_path: Path
    ) -> None:
        # Soft-wrap / explicit newlines grow the editor (up to the cap) and
        # every line is painted — the fix keeps multi-line growth working while
        # guaranteeing the single-line case shows.
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            editor = app.query_one("#editor", PromptEditor)
            line_count = 4
            for index in range(line_count):
                for char in f"line{index}":
                    await pilot.press(char)
                if index < line_count - 1:
                    await pilot.press("ctrl+j")  # the newLine fallback chord
            await pilot.pause()

            # The box grew beyond the single-line (3-row) minimum.
            assert editor.content_size.height >= line_count
            assert editor.region.height >= line_count + 2  # + the 2 border rows

            screen = "\n".join(_screen_rows(app))
            for index in range(line_count):
                assert f"line{index}" in screen


# ===========================================================================
# 2. Prompt round-trip: user row + live tail + settle
# ===========================================================================


class TestPromptRoundTrip:
    async def test_typed_prompt_streams_then_settles(self, tmp_path: Path) -> None:
        prompt = "hi there"
        app, scripted = build_app(tmp_path)
        scripted.hold_turn_end = asyncio.Event()

        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.press(*prompt)
            assert app.query_one("#editor", PromptEditor).get_text() == prompt
            await pilot.press("enter")

            # Mid-turn (the conductor is parked before turn_end): the user
            # row is ledgered, the scripted deltas accumulated into the live
            # tail, and the app is busy.
            await wait_until(
                pilot,
                lambda: any(
                    row.kind == "answer" and row.text == SCRIPT_TEXT
                    for row in app.console_state.rows
                ),
            )
            prompts = [row for row in app.console_state.rows if row.kind == "prompt"]
            assert [row.text for row in prompts] == [prompt]
            assert app.console_state.busy is True
            assert len(app.query_one("#live-tail", VerticalScroll).children) == 1
            assert app.stream_parity_report() == []

            # Release the turn: it settles, busy clears, the live tail empties
            # and the settled conversation renders in the MessageList.
            scripted.hold_turn_end.set()
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: app.console_state.busy is False)
            await wait_until(
                pilot,
                lambda: len(app.query_one("#live-tail", VerticalScroll).children) == 0,
            )

            transcript = app.query_one("#transcript", MessageList)
            roles = [
                entry.message.role
                for entry in transcript.entries
                if isinstance(entry, MessageEntry)
            ]
            assert roles == ["user", "assistant"]
            assert scripted.submitted == [prompt]
            assert app.stream_parity_report() == []

    async def test_working_spinner_shows_while_busy_then_hides(
        self, tmp_path: Path
    ) -> None:
        from induscode.console.components import WorkingIndicator
        from induscode.console.components.working_indicator import SPINNER_FRAMES

        app, scripted = build_app(tmp_path)
        scripted.hold_turn_end = asyncio.Event()

        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            working = app.query_one("#working", WorkingIndicator)
            # Idle: the spinner row is hidden and empty.
            assert working.busy is False
            assert working.display is False

            await pilot.press(*"hi")
            await pilot.press("enter")

            # Mid-turn: busy flips, so the spinner shows an animated row —
            # a braille frame, a "… " label, and the "esc to interrupt" hint.
            await wait_until(pilot, lambda: app.console_state.busy is True)
            await wait_until(pilot, lambda: working.display is True)
            row = working.render().plain
            assert row[0] in SPINNER_FRAMES
            assert "… " in row
            assert row.endswith("(0s · esc to interrupt)")

            # Settle: busy clears, the spinner hides itself again.
            scripted.hold_turn_end.set()
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: app.console_state.busy is False)
            await wait_until(pilot, lambda: working.display is False)
            assert working.render().plain == ""

    async def test_spinner_survives_mid_turn_turn_end_until_idle(
        self, tmp_path: Path
    ) -> None:
        # The framework emits a ``turn_end`` at the end of EACH model round, not
        # only the final one: after a tool call it closes the round and opens the
        # next. The console must keep the spinner up across that boundary — busy
        # only clears on ``idle`` (true settlement), so a tool call never drops
        # the spinner before the final answer streams.
        from induscode.console.components import WorkingIndicator
        from induscode.console.contract import BusySet

        app, scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            working = app.query_one("#working", WorkingIndicator)

            # A turn is in flight (the submit handler flips busy on a real send).
            app.dispatch(BusySet(busy=True))
            await pilot.pause()
            assert working.display is True

            # Round 1 streams, then a MID-TURN turn_end fires (the post-tool
            # round boundary). The spinner MUST stay up — the answer is yet to
            # come.
            scripted.emit(TextSignal(delta="Let me check the files."))
            scripted.emit(TurnEndSignal(usage=create_zero_usage()))
            await pilot.pause()
            assert app.console_state.busy is True
            assert working.display is True

            # Round 2 streams the final answer, then its own (final) turn_end.
            # Still busy — the turn has not settled.
            scripted.emit(TextSignal(delta="Here is the answer."))
            scripted.emit(TurnEndSignal(usage=create_zero_usage()))
            await pilot.pause()
            assert app.console_state.busy is True
            assert working.display is True

            # Only ``idle`` (settlement) clears busy and hides the spinner.
            scripted.emit(IdleSignal())
            await wait_until(pilot, lambda: app.console_state.busy is False)
            await wait_until(pilot, lambda: working.display is False)


# ===========================================================================
# 3. /help renders a display block
# ===========================================================================


class TestHelpCommand:
    async def test_help_block_lands_in_the_transcript(self, tmp_path: Path) -> None:
        app, scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            app.query_one("#editor", PromptEditor).set_text("/help")
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: len(app.console_state.blocks) == 1)

            block = app.console_state.blocks[0]
            assert block.title == "Commands"
            assert "/help" in block.markdown
            # The block is rendered by the MessageList as a DisplayBlockView.
            await wait_until(
                pilot, lambda: len(app.query(DisplayBlockView).nodes) == 1
            )
            # A command never reaches the model.
            assert scripted.submitted == []

    async def test_clear_command_wipes_the_view_without_crashing(
        self, tmp_path: Path
    ) -> None:
        # Regression: ``/clear`` dispatched raw ``dict`` events, which the real
        # reducer rejected with ``AttributeError: 'dict' object has no attribute
        # 'type'`` (the Recorder-based handler tests never ran the reducer, so
        # they missed it). Driving the command through the live app proves the
        # wipe events fold cleanly and the success toast lands.
        app, scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            # A real turn first, so there is something on screen to clear.
            app.query_one("#editor", PromptEditor).set_text("hi")
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: len(app.console_state.rows) > 0)

            # /clear — the path that used to crash the submit worker.
            app.query_one("#editor", PromptEditor).set_text("/clear")
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            await pilot.pause()

            # The view is wiped and the info toast shows; no command reaches the
            # model and the submit worker did not error.
            assert app.console_state.rows == ()
            status = app.console_state.status
            assert status is not None
            assert status.kind == "info"
            assert status.text == "Started a new session."
            assert scripted.submitted == ["hi"]


# ===========================================================================
# 4. !echo hi — the bash escape
# ===========================================================================


class TestBashEscape:
    async def test_bash_note_row_and_execute_bash(self, tmp_path: Path) -> None:
        app, scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            app.query_one("#editor", PromptEditor).set_text("!echo hi")
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: len(scripted.bash_calls) == 1)

            command, opts = scripted.bash_calls[0]
            assert command == "echo hi"
            assert opts is not None and opts.excludeFromContext is False
            notes = [row for row in app.console_state.rows if row.kind == "notice"]
            assert [row.text for row in notes] == ["! echo hi"]
            status = app.console_state.status
            assert status is not None
            assert (status.kind, status.text) == ("info", "Shell exited 0.")
            assert scripted.submitted == []


# ===========================================================================
# 5. Esc during a busy turn aborts
# ===========================================================================


class TestEscAbort:
    async def test_escape_mid_stream_calls_conductor_abort(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(tmp_path)
        scripted.hang = True

        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.press(*"go")
            await pilot.press("enter")

            # The scripted stream has parked; the app is busy.
            await wait_until(pilot, lambda: scripted.streaming_started.is_set())
            await wait_until(pilot, lambda: app.console_state.busy is True)

            await pilot.press("escape")
            await wait_until(pilot, lambda: scripted.abort_calls == 1)
            # The abort fault + idle signals unbusy the surface and the
            # parked submit worker settles.
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: app.console_state.busy is False)
            # A user-initiated stop is not an error: the turn stops silently,
            # with no status toast (was the red "turn aborted by caller").
            assert app.console_state.status is None

    async def test_abort_is_silent_and_the_next_message_runs(
        self, tmp_path: Path
    ) -> None:
        app, scripted = build_app(tmp_path)
        scripted.hang = True

        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.press(*"go")
            await pilot.press("enter")
            await wait_until(pilot, lambda: scripted.streaming_started.is_set())
            await wait_until(pilot, lambda: app.console_state.busy is True)

            # Esc aborts the turn — silently, no status toast.
            await pilot.press("escape")
            await wait_until(pilot, lambda: scripted.abort_calls == 1)
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: app.console_state.busy is False)
            assert app.console_state.status is None

            # The next message runs normally on the clean slate.
            scripted.hang = False
            app.query_one("#editor", PromptEditor).set_text("again")
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            assert app.console_state.status is None
            assert "again" in scripted.submitted


# ===========================================================================
# 6. Ctrl+L opens the model overlay; selecting calls select_model
# ===========================================================================


class TestModelOverlay:
    async def test_ctrl_l_overlay_select_binds_the_model(self, tmp_path: Path) -> None:
        app, scripted = build_app(tmp_path, with_services=True)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+l")

            # The overlay worker pushed the saffron ModelBoard and the
            # reducer mirrors the open modal.
            await wait_until(pilot, lambda: isinstance(app.screen, ModelBoard))
            assert app.console_state.modal.kind == "models"

            # Enter selects the highlighted (first) scripted card.
            await pilot.press("enter")
            await wait_until(pilot, lambda: scripted.selected == ["anthropic/claude-x-1"])
            # The flow folds and the modal bookkeeping returns to none.
            await wait_until(pilot, lambda: app.console_state.modal.kind == "none")
            assert not isinstance(app.screen, ModelBoard)


# ===========================================================================
# 7. Exit paths resolve code 0
# ===========================================================================


class TestExitPaths:
    async def test_double_ctrl_u_exits_zero(self, tmp_path: Path) -> None:
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            # First Ctrl+U arms the clear×2 chord (and wipes the empty
            # buffer); the second inside the window requests exit.
            await pilot.press("ctrl+u")
            await pilot.press("ctrl+u")
            await pilot.pause()
        assert app.return_value == 0

    async def test_single_ctrl_c_shows_hint_and_does_not_exit(
        self, tmp_path: Path
    ) -> None:
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            # A lone Ctrl+C on an empty buffer arms the exit window and shows
            # the hint — it must NOT exit (the old behavior gave no feedback).
            await pilot.press("ctrl+c")
            await pilot.pause()
            assert app.is_running
            status = app.console_state.status
            assert status is not None
            assert status.kind == "info"
            assert status.text == "Press Ctrl+C again to exit."

    async def test_double_ctrl_c_exits_zero(self, tmp_path: Path) -> None:
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            # First Ctrl+C arms + hints; the second within the window exits.
            await pilot.press("ctrl+c")
            await pilot.pause()
            await pilot.press("ctrl+c")
            await pilot.pause()
        assert app.return_value == 0

    async def test_sigint_routes_through_the_interrupt_flow_not_a_hard_quit(
        self, tmp_path: Path
    ) -> None:
        # Some terminals deliver Ctrl+C as SIGINT, not the ``ctrl+c`` key; the
        # app's signal handler routes it through ``_interrupt`` (this is what
        # that callback runs) so the FIRST one hints instead of killing the app
        # — the regression behind "single Ctrl+C exits" on those terminals.
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            app._interrupt()  # the SIGINT handler's callback
            await pilot.pause()
            assert app.is_running
            status = app.console_state.status
            assert status is not None
            assert status.text == "Press Ctrl+C again to exit."
            # A second SIGINT within the window exits cleanly.
            app._interrupt()
            await pilot.pause()
        assert app.return_value == 0

    async def test_slash_quit_exits_zero(self, tmp_path: Path) -> None:
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            app.query_one("#editor", PromptEditor).set_text("/quit")
            await pilot.press("enter")
            await wait_until(pilot, lambda: not app.is_running)
        assert app.return_value == 0


# ===========================================================================
# The suggestion overlay
# ===========================================================================


class TestSuggestionOverlay:
    async def test_typing_a_slash_stem_raises_the_dropdown(
        self, tmp_path: Path
    ) -> None:
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.press("slash", "h", "e")
            editor = app.query_one("#editor", PromptEditor)
            await wait_until(pilot, lambda: editor.is_showing_autocomplete())
            await wait_until(pilot, lambda: app.query_one("#suggestions").display)
            labels = [item.label for item in editor.autocomplete_items]
            assert "/help" in labels


# ===========================================================================
# 8. Docked layout, auto-scroll, and the live ctx footer (the layout fix)
# ===========================================================================


class TestDockedLayoutAndScroll:
    """The editor + status/ctx strip stay pinned at the bottom and the
    scrolling surface auto-follows the newest content — parity with the TS
    surface (scrolling transcript fills the screen; input + footer fixed at the
    bottom). Pins the compose/CSS dock and the anchored auto-scroll."""

    async def test_editor_and_statusbar_are_docked_at_the_bottom(
        self, tmp_path: Path
    ) -> None:
        # On a SHORT terminal: the editor and the status/ctx strip sit BELOW
        # the transcript region and the statusbar is the last on-screen row.
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 24)) as pilot:
            await pilot.pause()
            transcript = app.query_one("#transcript", MessageList)
            editor = app.query_one("#editor", PromptEditor)
            statusbar = app.query_one("#statusbar", StatusBar)

            screen_h = app.size.height
            # The editor is below the bottom edge of the scrolling transcript.
            assert editor.region.y >= transcript.region.y + transcript.region.height
            # The whole status/ctx strip is on screen (never scrolled away).
            assert 0 <= statusbar.region.y < screen_h
            assert statusbar.region.y + statusbar.region.height <= screen_h
            assert statusbar.region.height > 0
            # The statusbar is the bottom band; the editor sits above it.
            assert statusbar.region.y >= editor.region.y

    async def test_statusbar_stays_on_screen_after_many_rows(
        self, tmp_path: Path
    ) -> None:
        # Filling the transcript past the viewport must NOT push the docked
        # chrome off-screen (the defect: undocked siblings got shoved down).
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 24)) as pilot:
            await pilot.pause()
            for index in range(12):
                await app._handle_submit(f"prompt {index}")
            await app.workers.wait_for_complete()
            await pilot.pause()

            screen_h = app.size.height
            statusbar = app.query_one("#statusbar", StatusBar)
            editor = app.query_one("#editor", PromptEditor)
            transcript = app.query_one("#transcript", MessageList)
            # Still pinned at the bottom, still fully on screen.
            assert 0 <= statusbar.region.y < screen_h
            assert statusbar.region.y + statusbar.region.height <= screen_h
            assert editor.region.y >= transcript.region.y + transcript.region.height

    async def test_after_submit_the_transcript_is_scrolled_to_the_bottom(
        self, tmp_path: Path
    ) -> None:
        # After several settled turns overflow the viewport, the anchored
        # transcript is scrolled to the max and the NEWEST settled row is in
        # the visible window (auto-scroll to bottom).
        app, _scripted = build_app(tmp_path)
        async with app.run_test(size=(100, 24)) as pilot:
            await pilot.pause()
            for index in range(12):
                await app._handle_submit(f"prompt {index}")
            await app.workers.wait_for_complete()
            await pilot.pause()
            await pilot.pause()

            transcript = app.query_one("#transcript", MessageList)
            await wait_until(
                pilot,
                lambda: transcript.max_scroll_y > 0
                and transcript.scroll_offset.y >= transcript.max_scroll_y,
                tries=300,
            )
            # The newest mounted row is within the transcript's visible band.
            newest = transcript.row_widgets[-1]
            top = transcript.region.y
            bottom = transcript.region.y + transcript.region.height
            assert top <= newest.region.y < bottom

    async def test_streaming_live_tail_keeps_the_newest_segment_in_view(
        self, tmp_path: Path
    ) -> None:
        # Mid-stream: the live tail auto-scrolls so the newest streamed line is
        # visible within its band, and the status strip stays docked.
        app, scripted = build_app(tmp_path)
        scripted.hold_turn_end = asyncio.Event()
        async with app.run_test(size=(100, 16)) as pilot:
            await pilot.pause()
            await pilot.press(*"hi")
            await pilot.press("enter")
            await wait_until(
                pilot,
                lambda: len(app.query_one("#live-tail", VerticalScroll).children) == 1,
            )
            await pilot.pause()

            live = app.query_one("#live-tail", VerticalScroll)
            # The single streaming widget is within the live-tail's band.
            if live.children:
                seg = live.children[-1]
                assert (
                    live.region.y
                    <= seg.region.y
                    < live.region.y + live.region.height + 1
                )
            # The status strip is still on screen during the stream.
            statusbar = app.query_one("#statusbar", StatusBar)
            assert 0 <= statusbar.region.y < app.size.height

            # Release the parked turn and drain to settlement before teardown.
            scripted.hold_turn_end.set()
            await app.workers.wait_for_complete()
            await wait_until(pilot, lambda: app.console_state.busy is False)
            await wait_until(
                pilot,
                lambda: len(app.query_one("#live-tail", VerticalScroll).children) == 0,
            )

    async def test_statusbar_reports_live_ctx_against_the_real_window(
        self, tmp_path: Path
    ) -> None:
        # The ctx footer is fed the latest-turn footprint over the real
        # per-model window and the docked Footer repaints it — visible
        # throughout (the strip is never scrolled off).
        scripted = ScriptedConductor()
        # A latest-turn footprint the footer should report against the window.
        scripted._state = replace(scripted._state, contextTokens=20_000)
        app, _ = build_app(tmp_path, conductor=scripted)
        async with app.run_test(size=(100, 24)) as pilot:
            await pilot.pause()
            statusbar = app.query_one("#statusbar", StatusBar)
            footer = statusbar.footer
            assert footer.snapshot is not None
            usage = footer.snapshot.contextUsage
            assert usage is not None
            # The denominator is the real fallback window (no bound model →
            # FALLBACK_CONTEXT_WINDOW), never zero, and the percent tracks the
            # latest-turn footprint, not the cumulative spend.
            assert usage.tokens == 20_000
            assert usage.contextWindow == 200_000
            assert abs(usage.percent - 10.0) < 0.001
            # The footer paints the ctx segment and stays on screen.
            from rich.console import Console

            capture = Console(width=100)
            with capture.capture() as cap:
                capture.print(footer.render())
            painted = cap.get()
            assert "ctx:10.0%" in painted
            assert "200" in painted  # the 200k window denominator
            assert 0 <= statusbar.region.y < app.size.height
