"""BackgroundAgents — the live sub-agent panel pinned below the input, styled to
the "IndusCode Saffron · Background Agents" design.

Port of TS ``src/console/components/BackgroundAgents.tsx``. When the primary
agent delegates with the ``task`` tool, each sub-agent run is surfaced here as a
compact status row (a ``◐``/``●`` dot, the agent profile name in saffron, the
objective in muted, and a running clock / done / failed status) under a
``● main`` header — so a user watching several agents work sees them all at a
glance in the main screen instead of scrolling the transcript. The panel shows
only while at least one run is in flight and hides once they all settle (their
final reports remain inline in the transcript).

The run list is derived purely from the conversation by :func:`derive_agent_runs`
(the ``task`` tool calls in the assistant messages, matched against their
``toolResult`` messages for status), so the panel needs no extra session state —
it is a projection of ``conductor.messages()``.

Port shape: the Ink ``<Box flexDirection="column">`` becomes a single retained
:class:`~textual.widgets.Static` whose :meth:`BackgroundAgents.render` returns a
prebuilt Rich :class:`~rich.text.Text`. The pure derivation + formatters carry
*no* Textual/Rich so the tests pin them directly; the widget just lays the
runs out through the framework :class:`~indusagi.react_ink.InkThemeAdapter`.
"""

from __future__ import annotations

import re
import time as _time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, Mapping, Sequence

from rich.text import Text
from textual.reactive import reactive
from textual.widgets import Static

from indusagi.react_ink import split_assistant_message

if TYPE_CHECKING:
    from indusagi.ai import AgentMessage
    from indusagi.react_ink import InkThemeAdapter
    from rich.console import RenderableType

__all__ = [
    "AgentRun",
    "AgentRunStatus",
    "BackgroundAgents",
    "MAX_VISIBLE_RUNS",
    "NAME_WIDTH",
    "OBJECTIVE_WIDTH",
    "derive_agent_runs",
]


# ---------------------------------------------------------------------------
# Pure derivation
# ---------------------------------------------------------------------------


#: The live status of one delegated sub-agent.
AgentRunStatus = Literal["running", "done", "error"]


@dataclass(frozen=True, slots=True)
class AgentRun:
    """One delegated sub-agent run, projected from the conversation."""

    #: The ``task`` tool-call id correlating the call with its result.
    id: str
    #: The agent profile name (the ``agent`` arg), or "subagent" when unnamed.
    name: str
    #: The delegated objective (the ``objective`` arg), shown as the description.
    objective: str
    #: Whether the run is in flight, finished, or errored.
    status: AgentRunStatus
    #: Epoch ms the delegating assistant message was stamped (for the run clock).
    started_at: int


def _read_string(args: Mapping[str, object], key: str) -> str | None:
    """Read a string field off an args mapping, trimming blanks to ``None``.

    Mirrors the TS ``readString``: a non-string, or a string that is empty
    after trimming, yields ``None`` so the caller can fall back to a default.
    """
    value = args.get(key)
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    return trimmed if trimmed else None


def derive_agent_runs(messages: Sequence["AgentMessage"]) -> list[AgentRun]:
    """Derive the delegated sub-agent runs from the conversation.

    Walks the messages once: every ``task`` tool call in an assistant message
    becomes a run (named by its ``agent`` arg, described by its ``objective``),
    and a later ``toolResult`` with the matching id resolves its status to
    done/error. Runs with no result yet are ``"running"``. Pure and
    order-stable — the same messages always yield the same list, oldest first.

    :param messages: the live conversation (``conductor.messages()``)
    """
    runs: list[AgentRun] = []
    status: dict[str, AgentRunStatus] = {}

    for message in messages:
        role = getattr(message, "role", None)
        if role == "assistant":
            split = split_assistant_message(message, False)
            for call in split.tool_calls:
                if getattr(call, "name", None) != "task":
                    continue
                raw_args = getattr(call, "arguments", None)
                args: Mapping[str, object] = (
                    raw_args if isinstance(raw_args, Mapping) else {}
                )
                timestamp = getattr(message, "timestamp", None)
                runs.append(
                    AgentRun(
                        id=getattr(call, "id", ""),
                        name=_read_string(args, "agent") or "subagent",
                        objective=_read_string(args, "objective") or "",
                        status="running",
                        started_at=timestamp if isinstance(timestamp, int) else 0,
                    )
                )
            continue
        if role == "toolResult":
            tool_call_id = getattr(message, "toolCallId", None)
            if isinstance(tool_call_id, str):
                status[tool_call_id] = (
                    "error" if getattr(message, "isError", False) else "done"
                )

    return [
        AgentRun(
            id=run.id,
            name=run.name,
            objective=run.objective,
            status=status.get(run.id, run.status),
            started_at=run.started_at,
        )
        for run in runs
    ]


# ---------------------------------------------------------------------------
# Presentation maths (pure)
# ---------------------------------------------------------------------------


#: Newest runs to show at once (the active delegation batch).
MAX_VISIBLE_RUNS: Final = 8

#: Width of the agent-name column before the objective.
NAME_WIDTH: Final = 12

#: The widest objective shown before it is ellipsised to keep the row one line.
OBJECTIVE_WIDTH: Final = 64

#: Collapses every run of whitespace (incl. newlines) into a single space.
_WS_RUN = re.compile(r"\s+")


def _clamp(text: str, width: int) -> str:
    """Truncate ``text`` to ``width`` cells with a trailing ellipsis when over."""
    if len(text) <= width:
        return text
    if width <= 1:
        return text[:width]
    return f"{text[: width - 1]}…"


def _one_line(text: str) -> str:
    """Collapse a (possibly multi-paragraph) objective to a single trimmed line.

    A delegated objective is often a long, multi-line prompt; rendered raw it
    wraps to many rows and overruns the panel. This flattens all runs of
    whitespace (incl. newlines) to single spaces so the objective stays on one
    line, which the row then truncates to :data:`OBJECTIVE_WIDTH`.
    """
    return _WS_RUN.sub(" ", text).strip()


def _format_tokens(tokens: int) -> str:
    """Format a token count compactly: ``14900`` → ``"14.9k"``, ``640`` → ``"640"``."""
    if tokens >= 1000:
        return f"{tokens / 1000:.1f}k"
    return str(tokens)


def _status_text(run: AgentRun, now: int, tokens: int | None = None) -> str:
    """Format a run's status cell: an elapsed clock while running (else
    done/failed), plus a live token count when one is known — e.g.
    ``"36s  ·  ↓ 14.9k tokens"``."""
    if run.status == "error":
        head = "failed"
    elif run.status == "done":
        head = "done"
    elif run.started_at > 0 and now >= run.started_at:
        head = f"{max(0, round((now - run.started_at) / 1000))}s"
    else:
        head = "running"
    if tokens is not None and tokens > 0:
        return f"{head}  ·  ↓ {_format_tokens(tokens)} tokens"
    return head


# ---------------------------------------------------------------------------
# Widget
# ---------------------------------------------------------------------------


def _now_ms() -> int:
    """Current epoch milliseconds (the live default for the run clock)."""
    return int(_time.time() * 1000)


class BackgroundAgents(Static):
    """The live sub-agent panel as one persistent ``Static``.

    ``theme`` / ``runs`` / ``tokens`` / ``now`` are reactive, so a scheme
    switch, a fresh derivation, or a clock tick re-renders the panel in place.
    The widget hides itself (``display = False``) while no run is in flight —
    matching the TS ``return null`` — so an idle panel takes no rows.
    """

    DEFAULT_CSS = """
    BackgroundAgents {
        width: 1fr;
        height: auto;
    }
    """

    theme: reactive["InkThemeAdapter | None"] = reactive(None, layout=True)
    runs: reactive[tuple[AgentRun, ...]] = reactive((), layout=True)
    tokens: reactive[Mapping[str, int]] = reactive(dict, layout=True)
    now: reactive[int | None] = reactive(None, layout=True)

    def __init__(
        self,
        theme: "InkThemeAdapter",
        *,
        runs: Sequence[AgentRun] | None = None,
        tokens: Mapping[str, int] | None = None,
        now: int | None = None,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
        disabled: bool = False,
    ) -> None:
        super().__init__("", name=name, id=id, classes=classes, disabled=disabled)
        self.set_reactive(BackgroundAgents.theme, theme)
        self.set_reactive(
            BackgroundAgents.runs, tuple(runs) if runs is not None else ()
        )
        self.set_reactive(
            BackgroundAgents.tokens, dict(tokens) if tokens is not None else {}
        )
        self.set_reactive(BackgroundAgents.now, now)
        # Idle by default — the host app flips display on once a run is running.
        self.display = self.running_count > 0

    @property
    def running_count(self) -> int:
        """How many derived runs are still in flight (the panel-visibility gate)."""
        return sum(1 for run in self.runs if run.status == "running")

    def render(self) -> "RenderableType":
        theme = self.theme
        # The panel is live chrome: present only while agents are working. An
        # empty Text + hidden display mirrors the TS ``return null``.
        if theme is None or self.running_count == 0:
            self.display = False
            return Text("")
        self.display = True

        clock = self.now if self.now is not None else _now_ms()
        visible = self.runs[-MAX_VISIBLE_RUNS:]
        tokens = self.tokens

        body = Text()
        # The ``● main`` header (bold).
        body.append(theme.color("text", "● "))
        header = theme.color("text", "main")
        header.stylize("bold")
        body.append(header)

        for run in visible:
            body.append("\n")
            if run.status == "running":
                dot = theme.color("accent", "◐")
            elif run.status == "error":
                dot = theme.color("error", "●")
            else:
                dot = theme.color("success", "●")
            body.append(dot)
            body.append(" ")

            # Saffron name (accent, bold), padded to NAME_WIDTH.
            name = theme.color("accent", _clamp(run.name, NAME_WIDTH - 1))
            name.stylize("bold")
            name.pad_right(max(0, NAME_WIDTH - name.cell_len))
            body.append(name)
            body.append(" ")

            # One line only: collapse newlines + truncate so a long prompt never
            # wraps the panel into a wall of text.
            objective = theme.muted(_clamp(_one_line(run.objective), OBJECTIVE_WIDTH))
            body.append(objective)

            # Dim status cell.
            body.append(theme.dim(f"  {_status_text(run, clock, tokens.get(run.id))}"))

        # The "✶ Waiting for N background agents to finish" line.
        running = self.running_count
        body.append("\n")
        body.append(theme.color("accent", "✶ "))
        plural = "" if running == 1 else "s"
        body.append(
            theme.muted(f"Waiting for {running} background agent{plural} to finish")
        )
        return body
