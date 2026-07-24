"""AgentsView tests (TS ``components/AgentsView.tsx`` parity).

The drill-in sub-agent view: a navigable ``main`` + sub-agent picker whose
selection starts on the first sub-agent, with the selected run's live activity
stream (tone-coloured) + clock + tokens previewed above it. The pure pieces —
the ``initial_selection_index`` start, the ``wrap_selection_index`` navigation
math, the formatters, and the rendered structure (tone glyphs, tokens, footer) —
are pinned directly. The ← drill-in gate (empty prompt + a *running* sub-agent
only) is exercised on a mounted app.
"""

from __future__ import annotations

from typing import Any, cast

import pytest
from rich.text import Text

from indusagi.ai import (
    AssistantMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    create_zero_usage,
)
from indusagi.react_ink import wrap_selection_index

from induscode.capability_deck.cards.task import ActivityLine
from induscode.console import resolve_theme
from induscode.console.components import AgentRun
from induscode.console.components.agents_view import (
    AgentsView,
    build_agents_view_text,
    initial_selection_index,
)
from induscode.console.components.agents_view import (
    _clamp_line,
    _format_tokens,
    _run_status_line,
)

from test_console_app import build_app

THEME = resolve_theme(None).adapter


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _runs() -> tuple[AgentRun, ...]:
    """Two delegated runs: one in flight (with a clock origin), one done."""
    return (
        AgentRun(
            id="a",
            name="reviewer",
            objective="audit the diff for regressions",
            status="running",
            started_at=1_000,
        ),
        AgentRun(
            id="b",
            name="builder",
            objective="implement the fix",
            status="done",
            started_at=1_000,
        ),
    )


def _activity() -> dict[str, tuple[ActivityLine, ...]]:
    """An activity map keyed by run id, with one of each tone for run ``a``."""
    return {
        "a": (
            ActivityLine(tone="reason", text="Planning the audit"),
            ActivityLine(tone="tool", text="grep -n foo src"),
            ActivityLine(tone="result", text="12 matches in 4 files"),
        ),
    }


# ---------------------------------------------------------------------------
# Pure formatters
# ---------------------------------------------------------------------------


def test_format_tokens_compacts_thousands() -> None:
    assert _format_tokens(14_900) == "14.9k"
    assert _format_tokens(640) == "640"
    assert _format_tokens(0) == "0"


def test_clamp_line_flattens_and_ellipsises() -> None:
    assert _clamp_line("a\n  b\tc", 80) == "a b c"
    assert _clamp_line("abcdef", 4) == "abc…"
    assert _clamp_line("abcdef", 1) == "a"


def test_run_status_line_clock_then_tokens() -> None:
    run = _runs()[0]  # running, started_at 1000
    # 36s after start, with a token count.
    assert _run_status_line(run, 37_000, 14_900) == "36s  ·  ↓ 14.9k tokens"
    # No tokens → bare clock.
    assert _run_status_line(run, 37_000, None) == "36s"
    # Settled runs read done / failed, never a clock.
    done = AgentRun(id="b", name="b", objective="", status="done", started_at=1)
    failed = AgentRun(id="c", name="c", objective="", status="error", started_at=1)
    assert _run_status_line(done, 9_999, None) == "done"
    assert _run_status_line(failed, 9_999, None) == "failed"


# ---------------------------------------------------------------------------
# Selection math (the TS useState start + wrapSelectionIndex navigation)
# ---------------------------------------------------------------------------


def test_initial_selection_starts_on_first_subagent() -> None:
    """Row 0 is ``main``; selection opens on row 1 (the first sub-agent) when
    any run exists, else on ``main``."""
    assert initial_selection_index(_runs()) == 1
    assert initial_selection_index(()) == 0


def test_navigation_wraps_over_main_plus_subagents() -> None:
    """``↑``/``↓`` walk row 0 (main) + N sub-agents and wrap at the ends, exactly
    as the screen's ``action_move`` delegates to ``wrap_selection_index``."""
    row_count = len(_runs()) + 1  # main + 2 sub-agents = 3
    # Down from the first sub-agent (1) → 2 → wrap to 0 (main) → 1.
    assert wrap_selection_index(1, 1, row_count) == 2
    assert wrap_selection_index(2, 1, row_count) == 0
    assert wrap_selection_index(0, 1, row_count) == 1
    # Up from main (0) wraps to the last sub-agent.
    assert wrap_selection_index(0, -1, row_count) == 2


# ---------------------------------------------------------------------------
# Rendering (the whole view as one Rich Text)
# ---------------------------------------------------------------------------


def test_render_previews_selected_subagent_activity_and_tokens() -> None:
    """The selected sub-agent's header carries its name, clock and tokens; its
    activity stream renders one row per line with the tone glyphs; the picker
    lists ``main`` + every run; the footer is the key hint."""
    text = build_agents_view_text(
        THEME,
        _runs(),
        selected_index=1,  # the first sub-agent, run "a"
        activity=_activity(),
        tokens={"a": 14_900},
        now=37_000,  # 36s after started_at 1000
    )
    plain = text.plain

    # Header: ✶ name + clock + tokens.
    assert "✶ reviewer" in plain
    assert "36s  ·  ↓ 14.9k tokens" in plain

    # Activity stream tones: tool/reason use ●, result uses └.
    assert "● Planning the audit" in plain  # reason
    assert "● grep -n foo src" in plain  # tool
    assert "└ 12 matches in 4 files" in plain  # result

    # Picker rows: main + both runs by name.
    assert "main" in plain
    assert "reviewer" in plain
    assert "builder" in plain

    # Footer hint, verbatim.
    assert "↑/↓ select  ·  Enter to view  ·  Enter on main / Esc to return" in plain


def test_render_on_main_row_prompts_to_return() -> None:
    """Selecting ``main`` (row 0) drops the activity preview for the return
    hint and marks the ``main`` row with the saffron caret."""
    text = build_agents_view_text(
        THEME,
        _runs(),
        selected_index=0,
        activity=_activity(),
        tokens={},
        now=37_000,
    )
    plain = text.plain
    assert "Select a sub-agent to view its live activity" in plain
    assert "› ● main" in plain  # the selected main row caret + dot


def test_render_waits_for_first_step_when_activity_empty() -> None:
    """A selected run with no streamed activity yet shows the waiting line."""
    text = build_agents_view_text(
        THEME,
        _runs(),
        selected_index=1,
        activity={},  # no lines for run "a"
        tokens={},
        now=37_000,
    )
    assert "Waiting for the first step…" in text.plain


def test_render_clamps_selection_past_the_last_row() -> None:
    """An out-of-range selection clamps to the last row (parity with the TS
    ``Math.min(selectedIndex, rowCount - 1)``) rather than indexing past it."""
    text = build_agents_view_text(
        THEME,
        _runs(),
        selected_index=99,
        activity=_activity(),
        tokens={"b": 0},
        now=37_000,
    )
    # Clamped to the last sub-agent ("builder").
    assert "✶ builder" in text.plain


def test_screen_selection_clamps_and_exposes_row_count() -> None:
    """The screen seeds selection on the first sub-agent and clamps reads."""
    view = AgentsView(THEME, _runs(), activity=_activity(), tokens={})
    assert view.row_count == 3
    assert view.selected_index == 1  # first sub-agent
    # With no runs, selection collapses onto main.
    empty = AgentsView(THEME, (), activity={}, tokens={})
    assert empty.row_count == 1
    assert empty.selected_index == 0


# ---------------------------------------------------------------------------
# The ← drill-in gate (empty prompt + a running sub-agent only)
# ---------------------------------------------------------------------------


def _assistant_task(call_id: str, *, agent: str, objective: str) -> AssistantMessage:
    return AssistantMessage(
        content=(
            TextContent(text="Delegating."),
            ToolCall(
                id=call_id,
                name="task",
                arguments={"agent": agent, "objective": objective},
            ),
        ),
        api="scripted",
        provider="scripted",
        model="claude-x-1",
        usage=create_zero_usage(),
        stopReason="toolUse",
        timestamp=1_000,
    )


def _task_result(call_id: str) -> ToolResultMessage:
    return ToolResultMessage(
        toolCallId=call_id,
        toolName="task",
        content=(TextContent(text="report"),),
        isError=False,
        timestamp=2_000,
    )


@pytest.mark.asyncio
async def test_left_gate_only_drills_in_on_empty_prompt_with_running_agent() -> None:
    """``←`` is editor-delegated except on an EMPTY prompt while a sub-agent is
    running. ``check_action('drill_in_agents', ())`` is the gate the priority
    binding consults: it must decline (so the editor's ``cursorLeft`` fires)
    unless the prompt is empty AND a run is in flight."""
    app, conductor = build_app()
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.pause()

        # No agents at all → ← stays editor-delegated.
        assert app._can_drill_in_agents() is False
        assert app.check_action("drill_in_agents", ()) is False

        # A running sub-agent + an empty prompt → ← drills in.
        conductor._messages.append(
            _assistant_task("a", agent="reviewer", objective="audit")
        )
        assert app._can_drill_in_agents() is True
        assert app.check_action("drill_in_agents", ()) is True

        # Non-empty prompt → editor-delegated again (caret moves), even though a
        # run is in flight.
        editor = app.query_one("#editor")
        cast(Any, editor).set_text("hello")
        await pilot.pause()
        assert app._can_drill_in_agents() is False

        # Empty prompt again, but the only run has settled → no drill-in.
        cast(Any, editor).set_text("")
        conductor._messages.append(_task_result("a"))
        await pilot.pause()
        assert app._can_drill_in_agents() is False
