"""BackgroundAgents tests (TS ``components/BackgroundAgents.test.ts`` parity).

The TS source exercised the pure ``deriveAgentRuns`` projection (the ``task``
tool calls in the assistant messages, matched to their ``toolResult`` messages),
the small string formatters, and the hide-when-idle render contract. Those port
verbatim here: the derivation + formatters are pinned directly (no widget
mounted), and the widget is checked only for its visibility gate.
"""

from __future__ import annotations

from indusagi.ai import (
    AssistantMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    create_zero_usage,
)

from induscode.console import resolve_theme
from induscode.console.components import (
    MAX_VISIBLE_RUNS,
    NAME_WIDTH,
    OBJECTIVE_WIDTH,
    AgentRun,
    BackgroundAgents,
    derive_agent_runs,
)
from induscode.console.components.background_agents import (
    _clamp,
    _format_tokens,
    _one_line,
    _status_text,
)

THEME = resolve_theme().adapter


# ---------------------------------------------------------------------------
# Fabrication helpers
# ---------------------------------------------------------------------------


def _assistant(*calls: ToolCall, timestamp: int = 1_000) -> AssistantMessage:
    """An assistant turn carrying ``calls`` (and a leading text part)."""
    return AssistantMessage(
        content=(TextContent(text="Delegating."), *calls),
        api="scripted",
        provider="scripted",
        model="claude-x-1",
        usage=create_zero_usage(),
        stopReason="toolUse",
        timestamp=timestamp,
    )


def _task(
    call_id: str, agent: str | None = None, objective: str | None = None
) -> ToolCall:
    args: dict[str, object] = {}
    if agent is not None:
        args["agent"] = agent
    if objective is not None:
        args["objective"] = objective
    return ToolCall(id=call_id, name="task", arguments=args)


def _result(call_id: str, *, is_error: bool = False) -> ToolResultMessage:
    return ToolResultMessage(
        toolCallId=call_id,
        toolName="task",
        content=(TextContent(text="report"),),
        isError=is_error,
        timestamp=2_000,
    )


# ---------------------------------------------------------------------------
# derive_agent_runs
# ---------------------------------------------------------------------------


def test_derive_projects_task_calls_into_runs_oldest_first() -> None:
    """Every ``task`` call becomes a run, in conversation order."""
    messages = [
        _assistant(
            _task("a", agent="reviewer", objective="audit the diff"),
            _task("b", agent="builder", objective="implement the fix"),
            timestamp=5_000,
        ),
    ]
    runs = derive_agent_runs(messages)
    assert [r.id for r in runs] == ["a", "b"]
    assert runs[0] == AgentRun(
        id="a",
        name="reviewer",
        objective="audit the diff",
        status="running",
        started_at=5_000,
    )
    assert runs[1].name == "builder"
    # All still running — no results yet.
    assert {r.status for r in runs} == {"running"}


def test_derive_resolves_status_from_matching_results() -> None:
    """A later ``toolResult`` resolves its run to done/error by id; an
    unmatched run stays running."""
    messages = [
        _assistant(
            _task("done-id", agent="r1", objective="o1"),
            _task("err-id", agent="r2", objective="o2"),
            _task("open-id", agent="r3", objective="o3"),
        ),
        _result("done-id", is_error=False),
        _result("err-id", is_error=True),
    ]
    by_id = {r.id: r for r in derive_agent_runs(messages)}
    assert by_id["done-id"].status == "done"
    assert by_id["err-id"].status == "error"
    assert by_id["open-id"].status == "running"


def test_derive_defaults_name_and_objective() -> None:
    """A nameless task falls back to "subagent"; a blank objective to ""."""
    messages = [_assistant(_task("x"))]
    (run,) = derive_agent_runs(messages)
    assert run.name == "subagent"
    assert run.objective == ""

    messages = [_assistant(_task("y", agent="   ", objective="   "))]
    (run,) = derive_agent_runs(messages)
    assert run.name == "subagent"
    assert run.objective == ""


def test_derive_ignores_non_task_calls_and_non_assistant_roles() -> None:
    """Only ``task`` calls in assistant messages produce runs."""
    messages = [
        UserMessage(content="please review", timestamp=500),
        _assistant(ToolCall(id="ls-1", name="ls", arguments={"path": "."})),
    ]
    assert derive_agent_runs(messages) == []


def test_derive_is_order_stable_and_pure() -> None:
    """Same messages in, same list out (no clock, no mutation)."""
    messages = [
        _assistant(_task("a", agent="r", objective="o")),
        _result("a"),
    ]
    assert derive_agent_runs(messages) == derive_agent_runs(messages)


# ---------------------------------------------------------------------------
# Formatters
# ---------------------------------------------------------------------------


def test_clamp_truncates_with_ellipsis() -> None:
    assert _clamp("hello", 10) == "hello"
    assert _clamp("hello world", 5) == "hell…"
    assert _clamp("xyz", 1) == "x"


def test_one_line_collapses_whitespace() -> None:
    assert _one_line("a\n\n  b\t c   d") == "a b c d"
    assert _one_line("  padded  ") == "padded"


def test_format_tokens_is_compact() -> None:
    assert _format_tokens(640) == "640"
    assert _format_tokens(14_900) == "14.9k"
    assert _format_tokens(1_000) == "1.0k"


def test_status_text_clock_done_error_and_tokens() -> None:
    running = AgentRun(
        id="a", name="r", objective="o", status="running", started_at=1_000
    )
    # Elapsed clock: 1000ms -> +36000ms == 36s.
    assert _status_text(running, 37_000) == "36s"
    assert _status_text(running, 37_000, tokens=14_900) == "36s  ·  ↓ 14.9k tokens"

    done = AgentRun(id="a", name="r", objective="o", status="done", started_at=1_000)
    assert _status_text(done, 9_999) == "done"

    err = AgentRun(id="a", name="r", objective="o", status="error", started_at=1_000)
    assert _status_text(err, 9_999) == "failed"

    # A zero/unknown start falls back to the running label.
    unstarted = AgentRun(
        id="a", name="r", objective="o", status="running", started_at=0
    )
    assert _status_text(unstarted, 9_999) == "running"


# ---------------------------------------------------------------------------
# Widget visibility + render
# ---------------------------------------------------------------------------


def test_widget_hidden_when_idle() -> None:
    """No running run -> the panel hides itself and renders empty."""
    done_run = AgentRun(
        id="a", name="r", objective="o", status="done", started_at=1_000
    )
    panel = BackgroundAgents(THEME, runs=[done_run])
    assert panel.running_count == 0
    assert panel.display is False
    assert panel.render().plain == ""


def test_widget_renders_header_rows_and_waiting_line() -> None:
    """While a run is in flight the panel shows the ``● main`` header, the run
    row, and the waiting line."""
    runs = [
        AgentRun(
            id="a",
            name="reviewer",
            objective="audit the\n  diff thoroughly",
            status="running",
            started_at=1_000,
        ),
        AgentRun(
            id="b", name="builder", objective="ship it", status="done", started_at=1_000
        ),
    ]
    panel = BackgroundAgents(THEME, runs=runs, tokens={"a": 14_900}, now=37_000)
    assert panel.running_count == 1
    assert panel.display is True
    rendered = panel.render().plain
    assert "● main" in rendered
    # Objective collapsed to a single line.
    assert "audit the diff thoroughly" in rendered
    assert "reviewer" in rendered
    assert "36s  ·  ↓ 14.9k tokens" in rendered
    # Singular phrasing for exactly one running agent.
    assert "Waiting for 1 background agent to finish" in rendered


def test_widget_pluralizes_waiting_line() -> None:
    runs = [
        AgentRun(id="a", name="r1", objective="o", status="running", started_at=1_000),
        AgentRun(id="b", name="r2", objective="o", status="running", started_at=1_000),
    ]
    panel = BackgroundAgents(THEME, runs=runs, now=2_000)
    assert "Waiting for 2 background agents to finish" in panel.render().plain


def test_widget_caps_visible_rows() -> None:
    """Only the newest ``MAX_VISIBLE_RUNS`` rows render (plus the running gate)."""
    runs = [
        AgentRun(
            id=str(i),
            name=f"agent{i}",
            objective="o",
            status="running",
            started_at=1_000,
        )
        for i in range(MAX_VISIBLE_RUNS + 3)
    ]
    panel = BackgroundAgents(THEME, runs=runs, now=2_000)
    rendered = panel.render().plain
    # The oldest three rows are dropped; the newest MAX_VISIBLE_RUNS remain.
    assert "agent0" not in rendered
    assert f"agent{MAX_VISIBLE_RUNS + 2}" in rendered


def test_constants_match_reference() -> None:
    assert MAX_VISIBLE_RUNS == 8
    assert NAME_WIDTH == 12
    assert OBJECTIVE_WIDTH == 64
