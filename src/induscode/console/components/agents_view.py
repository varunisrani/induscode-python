"""AgentsView — the drill-in sub-agent view, styled to the "IndusCode Saffron ·
Subagent View" design.

Port of TS ``src/console/components/AgentsView.tsx``. Opened from the main
screen (``←`` on an *empty* prompt while sub-agents are running), this replaces
the transcript with a focused, navigable view of the delegated sub-agents:
``↑``/``↓`` moves the selection through ``main`` + each sub-agent, and the panel
above the picker live-previews the selected sub-agent's activity stream — its
reasoning and the tools it is using, just like the main screen — with a running
clock and token count. Selecting ``main`` and pressing Enter (or Esc) returns to
the main session.

It is fed entirely by data the surface already holds: the derived
:class:`~induscode.console.components.AgentRun`\\ s plus the per-sub-agent live
activity / token maps captured from the ``task`` tool's streamed progress.

Port shape: the Ink ``<Box flexDirection="column">`` + its ``useInput`` become a
:class:`~textual.screen.ModalScreen` owning the keyboard while it is mounted (the
host gates its own ``left`` binding off). The body is one retained
:class:`~textual.widgets.Static` whose :meth:`render` returns a prebuilt Rich
:class:`~rich.text.Text`; the pure derivation + formatters carry *no*
Textual/Rich so the tests pin them directly (TS ``selectedIndex`` start, the
``wrap_selection_index`` navigation, the activity tones). Selection starts on the
first sub-agent so the view opens already previewing live work.
"""

from __future__ import annotations

import re
import time as _time
from typing import TYPE_CHECKING, Final, Mapping, Sequence

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Static

from indusagi.react_ink import wrap_selection_index

from ...capability_deck.cards.task import ActivityLine
from .background_agents import AgentRun

if TYPE_CHECKING:  # pragma: no cover - typing only
    from indusagi.react_ink import InkThemeAdapter
    from rich.console import RenderableType

__all__ = [
    "ACTIVITY_WIDTH",
    "AgentsView",
    "NAME_WIDTH",
    "OBJECTIVE_WIDTH",
    "build_agents_view_text",
    "initial_selection_index",
]


# ---------------------------------------------------------------------------
# Presentation maths (pure)
# ---------------------------------------------------------------------------

#: Width of the agent-name column in the picker rows (TS ``NAME_WIDTH``).
NAME_WIDTH: Final = 12

#: Widest objective shown in a picker row before it is ellipsised.
OBJECTIVE_WIDTH: Final = 56

#: Widest activity line shown in the live preview before it is ellipsised
#: (TS clamps tool/reason lines to 96 cells, result lines to 92).
ACTIVITY_WIDTH: Final = 96

#: Collapses every run of whitespace (incl. newlines) into a single space.
_WS_RUN = re.compile(r"\s+")


def _format_tokens(tokens: int) -> str:
    """Compact token formatting: ``14900`` → ``"14.9k"``, ``640`` → ``"640"``."""
    if tokens >= 1000:
        return f"{tokens / 1000:.1f}k"
    return str(tokens)


def _clamp_line(text: str, width: int) -> str:
    """Collapse ``text`` to one line and clip to ``width`` cells with an
    ellipsis (the TS ``clampLine``)."""
    flat = _WS_RUN.sub(" ", text).strip()
    if len(flat) <= width:
        return flat
    if width <= 1:
        return flat[:width]
    return f"{flat[: width - 1]}…"


def _run_status_line(run: AgentRun, now: int, tokens: int | None = None) -> str:
    """The status line for a viewed sub-agent: an elapsed clock (else
    done/failed) plus a live token count when one is known — e.g.
    ``"36s  ·  ↓ 14.9k tokens"`` (the TS ``runStatusLine``)."""
    if run.status == "error":
        head = "failed"
    elif run.status == "done":
        head = "done"
    elif run.started_at > 0 and now >= run.started_at:
        head = f"{max(0, round((now - run.started_at) / 1000))}s"
    else:
        head = "working"
    if tokens is not None and tokens > 0:
        return f"{head}  ·  ↓ {_format_tokens(tokens)} tokens"
    return head


def initial_selection_index(runs: Sequence[AgentRun]) -> int:
    """Row 0 is ``main``; rows ``1..N`` are the sub-agents. Selection starts on
    the first sub-agent (if any) so the view opens already previewing live work,
    else on ``main`` (the TS ``useState(runs.length > 0 ? 1 : 0)``)."""
    return 1 if len(runs) > 0 else 0


def _now_ms() -> int:
    """Current epoch milliseconds (the live default for the run clock)."""
    return int(_time.time() * 1000)


# ---------------------------------------------------------------------------
# Pure rendering (the whole view as one Rich Text)
# ---------------------------------------------------------------------------


def _append_activity_row(body: Text, adapter: "InkThemeAdapter", line: ActivityLine) -> None:
    """Paint one activity line by its tone — a tool step (``●`` success), a
    result (dim ``└``, indented), or a reasoning snippet (``●`` accent) — the TS
    ``ActivityRow``."""
    if line.tone == "tool":
        body.append(adapter.color("success", "● "))
        body.append(adapter.color("text", _clamp_line(line.text, ACTIVITY_WIDTH)))
        return
    if line.tone == "result":
        # The TS result row is indented two cells and dimmed, clamped tighter.
        body.append(adapter.dim(f"  └ {_clamp_line(line.text, 92)}"))
        return
    body.append(adapter.color("accent", "● "))
    body.append(adapter.color("text", _clamp_line(line.text, ACTIVITY_WIDTH)))


def build_agents_view_text(
    adapter: "InkThemeAdapter",
    runs: Sequence[AgentRun],
    *,
    selected_index: int,
    activity: Mapping[str, Sequence[ActivityLine]],
    tokens: Mapping[str, int],
    now: int | None = None,
) -> Text:
    """Build the whole drill-in view as one Rich :class:`~rich.text.Text`.

    Mirrors the TS ``AgentsView`` JSX: the selected sub-agent's live activity
    stream (header ``✶ name  <clock> · ↓ Nk tokens`` + tone-coloured rows +
    its dim objective) above the agent picker (``main`` row plus one row per
    sub-agent — status dot, saffron name, clamped one-line objective, and the
    dim clock/tokens cell), and the ``↑/↓ select · …`` footer.

    Pure (no Textual): the screen's ``Static`` calls this on every reactive
    change and the tests pin its structure directly.
    """
    clock = now if now is not None else _now_ms()
    row_count = len(runs) + 1
    index = min(selected_index, row_count - 1)
    viewed = runs[index - 1] if index > 0 else None

    body = Text()

    # ── Viewed sub-agent's live activity stream ──────────────────────────────
    if viewed is not None:
        body.append(adapter.color("accent", "✶ "))
        name = adapter.color("accent", viewed.name)
        name.stylize("bold")
        body.append(name)
        body.append(adapter.dim(f"  {_run_status_line(viewed, clock, tokens.get(viewed.id))}"))
        body.append("\n\n")

        lines = activity.get(viewed.id) or ()
        if len(lines) == 0:
            body.append(adapter.muted("  Waiting for the first step…"))
        else:
            for i, line in enumerate(lines):
                if i > 0:
                    body.append("\n")
                _append_activity_row(body, adapter, line)

        body.append("\n\n")
        body.append(adapter.muted(f"└ {_clamp_line(viewed.objective, 100)}"))
    else:
        body.append(adapter.muted("Select a sub-agent to view its live activity, or press Enter on "))
        main_word = adapter.color("text", "main")
        main_word.stylize("bold")
        body.append(main_word)
        body.append(adapter.muted(" to return."))

    # ── Agent picker (main + sub-agents) ─────────────────────────────────────
    body.append("\n\n")
    # The ``main`` row.
    body.append(adapter.color("accent", "› ") if index == 0 else Text("  "))
    body.append(adapter.color("text", "● ") if index == 0 else adapter.dim("○ "))
    main_row = adapter.color("text", "main")
    if index == 0:
        main_row.stylize("bold")
    body.append(main_row)

    for i, run in enumerate(runs):
        body.append("\n")
        selected = index == i + 1
        if run.status == "running":
            dot = adapter.color("accent", "◐")
        elif run.status == "error":
            dot = adapter.color("error", "●")
        else:
            dot = adapter.color("success", "●")

        body.append(adapter.color("accent", "› ") if selected else Text("  "))
        body.append(dot)
        body.append(" ")

        run_name = adapter.color("accent", _clamp_line(run.name, NAME_WIDTH - 1))
        if selected:
            run_name.stylize("bold")
        run_name.pad_right(max(0, NAME_WIDTH - run_name.cell_len))
        body.append(run_name)
        body.append(" ")

        body.append(adapter.muted(_clamp_line(run.objective, OBJECTIVE_WIDTH)))
        body.append(adapter.dim(f"  {_run_status_line(run, clock, tokens.get(run.id))}"))

    body.append("\n\n")
    body.append(adapter.dim("↑/↓ select  ·  Enter to view  ·  Enter on main / Esc to return"))
    return body


# ---------------------------------------------------------------------------
# Screen
# ---------------------------------------------------------------------------


class _AgentsBody(Static):
    """The drill-in view as one retained ``Static`` that re-renders on every
    reactive change (a selection move, a fresh activity/token map, a clock
    tick) — the TS component re-rendered the whole ``<Box>`` the same way."""

    DEFAULT_CSS = """
    _AgentsBody {
        width: 1fr;
        height: auto;
        margin: 1 0 0 0;
    }
    """

    selected_index: reactive[int] = reactive(0, layout=True)
    now: reactive[int | None] = reactive(None, layout=True)

    def __init__(
        self,
        adapter: "InkThemeAdapter",
        runs: Sequence[AgentRun],
        *,
        activity: Mapping[str, Sequence[ActivityLine]],
        tokens: Mapping[str, int],
        selected_index: int,
        now: int | None = None,
    ) -> None:
        super().__init__("")
        self._adapter = adapter
        self._runs = tuple(runs)
        self._activity = activity
        self._tokens = tokens
        self.set_reactive(_AgentsBody.selected_index, selected_index)
        self.set_reactive(_AgentsBody.now, now)

    def render(self) -> "RenderableType":
        return build_agents_view_text(
            self._adapter,
            self._runs,
            selected_index=self.selected_index,
            activity=self._activity,
            tokens=self._tokens,
            now=self.now,
        )


class AgentsView(ModalScreen[None]):
    """The drill-in sub-agent view as a modal screen.

    Receives the framework theme adapter, the derived :class:`AgentRun` list,
    the live activity / token maps (keyed by run id), and an optional clock.
    ``↑``/``↓`` move the selection through ``main`` + sub-agents (wrapping via
    :func:`wrap_selection_index`); Esc, ``x``, or Enter while ``main`` is
    selected dismiss back to the session; Enter on a sub-agent keeps viewing it
    (it is already previewed). The host pushes this with ``push_screen_wait``
    in a worker that re-feeds the live maps as the ``task`` tool streams.
    """

    BINDINGS = [
        Binding("up", "move(-1)", "Up", show=False),
        Binding("down", "move(1)", "Down", show=False),
        Binding("enter", "choose", "View", show=False),
        Binding("escape", "leave", "Return", show=False),
        Binding("x", "leave", "Return", show=False),
    ]

    DEFAULT_CSS = """
    AgentsView {
        align: left top;
        background: $background;
    }
    """

    def __init__(
        self,
        adapter: "InkThemeAdapter",
        runs: Sequence[AgentRun],
        *,
        activity: Mapping[str, Sequence[ActivityLine]] | None = None,
        tokens: Mapping[str, int] | None = None,
        now: int | None = None,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self._adapter = adapter
        self._runs = tuple(runs)
        self._activity: Mapping[str, Sequence[ActivityLine]] = activity or {}
        self._tokens: Mapping[str, int] = tokens or {}
        self._now = now
        self._selected_index = initial_selection_index(self._runs)
        self._body: _AgentsBody | None = None

    @property
    def row_count(self) -> int:
        """Row 0 is ``main``; rows ``1..N`` are the sub-agents."""
        return len(self._runs) + 1

    @property
    def selected_index(self) -> int:
        """The clamped current selection (0 == ``main``)."""
        return min(self._selected_index, self.row_count - 1)

    def compose(self) -> ComposeResult:
        body = _AgentsBody(
            self._adapter,
            self._runs,
            activity=self._activity,
            tokens=self._tokens,
            selected_index=self.selected_index,
            now=self._now,
        )
        self._body = body
        yield body

    def on_mount(self) -> None:
        # The activity / token maps are owned by the host and kept current by
        # the task tool's streamed progress; tick a clock so the body re-renders
        # and picks up the newest steps + the running clock while we are open.
        # (When the host passes a fixed ``now`` — the tests — no clock runs.)
        if self._now is None:
            self.set_interval(0.5, self._tick)

    def _tick(self) -> None:
        if self._body is not None:
            self._body.now = int(_time.time() * 1000)

    def action_move(self, direction: int) -> None:
        """``↑``/``↓``: move the selection (clamped first, then wrapped) — the
        TS ``wrapSelectionIndex(Math.min(i, rowCount - 1), ±1, rowCount)``."""
        step = -1 if direction < 0 else 1
        self._selected_index = wrap_selection_index(
            self.selected_index, step, self.row_count
        )
        if self._body is not None:
            self._body.selected_index = self.selected_index

    def action_choose(self) -> None:
        """Enter: returns to the session when ``main`` is selected; on a
        sub-agent it is a no-op (the row is already previewed)."""
        if self.selected_index == 0:
            self.dismiss(None)

    def action_leave(self) -> None:
        """Esc / ``x``: return to the main session."""
        self.dismiss(None)
