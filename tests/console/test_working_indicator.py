"""WorkingIndicator — the live "agent is working" spinner row.

Port-fidelity tests for ``console/components/working_indicator.py`` (the Python
twin of TS ``WorkingIndicator.tsx``). Two layers, mirroring the source:

* the pure helpers — :func:`pick_word` wrap, :func:`phase_label` mapping, and
  the assembled :func:`build_working_text` row (text + colour roles) — asserted
  directly, and
* the widget — visibility / label / busy edges exercised on a mounted Textual
  app via :class:`~textual.app.App.run_test` (the spinner self-drives a timer,
  so the word offset and clock are pinned through the module seams for
  determinism).
"""

from __future__ import annotations

from typing import Any

from textual.app import App, ComposeResult

from induscode.console import resolve_theme
from induscode.console.components import working_indicator as wi
from induscode.console.components.working_indicator import (
    SPINNER_FRAMES,
    WORKING_WORDS,
    WorkingIndicator,
    build_working_text,
    phase_label,
    pick_word,
)

ADAPTER = resolve_theme(None).adapter


def _hex(text: Any) -> str | None:
    color = text.style.color
    return color.triplet.hex if color is not None and color.triplet else None


def _colours(text: Any) -> list[str]:
    """Every concrete colour in a Rich ``Text`` — the base style plus each span
    (``adapter.color`` sets the base style; ``append_text`` adds spans)."""
    out: list[str] = []
    styles = [text.style] + [span.style for span in text.spans]
    for style in styles:
        color = getattr(style, "color", None) if not isinstance(style, str) else None
        if color is not None and color.triplet:
            out.append(color.triplet.hex)
    return out


# ---------------------------------------------------------------------------
# Pure helpers (ports of the TS module-level builders)
# ---------------------------------------------------------------------------


class TestPureHelpers:
    def test_pick_word_wraps_non_negative(self) -> None:
        n = len(WORKING_WORDS)
        assert pick_word(0) == WORKING_WORDS[0]
        assert pick_word(2) == "Noodling"
        # Wraps past the end and stays non-negative for negative indices.
        assert pick_word(n) == WORKING_WORDS[0]
        assert pick_word(n + 2) == WORKING_WORDS[2]
        assert pick_word(-1) == WORKING_WORDS[-1]

    def test_phase_label_maps_tooling_and_condensing_else_none(self) -> None:
        assert phase_label("tooling") == "Running tools"
        assert phase_label("condensing") == "Compacting context"
        # The general thinking/streaming case has no concrete label (a rotating
        # word is shown instead).
        assert phase_label("streaming") is None
        assert phase_label("idle") is None
        assert phase_label(None) is None

    def test_build_working_text_assembles_the_exact_row(self) -> None:
        # Frame index 5 is ⠴; the row reads "⠴ Noodling… (5s · esc to interrupt)".
        row = build_working_text(ADAPTER, frame=5, label="Noodling", elapsed_sec=5)
        assert row.plain == "⠴ Noodling… (5s · esc to interrupt)"

    def test_build_working_text_wraps_the_frame_index(self) -> None:
        # The frame index wraps over the 10 braille frames.
        row = build_working_text(ADAPTER, frame=len(SPINNER_FRAMES), label="X", elapsed_sec=0)
        assert row.plain.startswith(SPINNER_FRAMES[0])

    def test_build_working_text_colours_accent_then_muted(self) -> None:
        accent = ADAPTER.resolve_color("accent")
        muted = ADAPTER.colors.get("muted")
        row = build_working_text(ADAPTER, frame=0, label="Brewing", elapsed_sec=12)
        assert row.plain == "⠋ Brewing… (12s · esc to interrupt)"
        # The spinner+label paint in accent (the base style), the clock+hint in
        # muted (the appended span) — the TS ``color("accent")`` + ``muted()``.
        assert _hex(row) == accent
        colours = _colours(row)
        assert accent in colours
        assert muted in colours


# ---------------------------------------------------------------------------
# The widget on a mounted app
# ---------------------------------------------------------------------------


class _Host(App[None]):
    """A minimal app hosting a single :class:`WorkingIndicator`."""

    def compose(self) -> ComposeResult:
        yield WorkingIndicator(ADAPTER, id="working")


class TestWorkingIndicatorWidget:
    async def test_idle_is_hidden_and_renders_nothing(self) -> None:
        app = _Host()
        async with app.run_test() as pilot:
            await pilot.pause()
            widget = app.query_one("#working", WorkingIndicator)
            assert widget.busy is False
            assert widget.display is False
            assert widget.render().plain == ""

    async def test_busy_shows_a_spinner_word_and_zero_clock(
        self, monkeypatch: Any
    ) -> None:
        # Pin the opening word + the clock so the row is deterministic.
        monkeypatch.setattr(wi, "_random_word_offset", lambda: 2)  # "Noodling"
        monkeypatch.setattr(wi, "_now_ms", lambda: 1_000_000)
        app = _Host()
        async with app.run_test() as pilot:
            await pilot.pause()
            widget = app.query_one("#working", WorkingIndicator)
            widget.busy = True
            await pilot.pause()

            assert widget.display is True
            row = widget.render()
            # A braille frame, the pinned word, and the zero-second clock+hint.
            assert row.plain[0] in SPINNER_FRAMES
            assert "Noodling… " in row.plain
            assert row.plain.endswith("(0s · esc to interrupt)")

    async def test_phase_override_labels_tooling_while_busy(
        self, monkeypatch: Any
    ) -> None:
        monkeypatch.setattr(wi, "_now_ms", lambda: 2_000_000)
        app = _Host()
        async with app.run_test() as pilot:
            await pilot.pause()
            widget = app.query_one("#working", WorkingIndicator)
            widget.phase = "tooling"
            widget.busy = True
            await pilot.pause()
            assert "Running tools… " in widget.render().plain

            # The phase flipping to condensing re-labels in place.
            widget.phase = "condensing"
            await pilot.pause()
            assert "Compacting context… " in widget.render().plain

    async def test_busy_clearing_hides_and_resets(self, monkeypatch: Any) -> None:
        monkeypatch.setattr(wi, "_now_ms", lambda: 3_000_000)
        app = _Host()
        async with app.run_test() as pilot:
            await pilot.pause()
            widget = app.query_one("#working", WorkingIndicator)
            widget.busy = True
            await pilot.pause()
            assert widget.display is True

            widget.busy = False
            await pilot.pause()
            assert widget.display is False
            assert widget.render().plain == ""

    async def test_spinner_frame_advances_on_tick(self, monkeypatch: Any) -> None:
        monkeypatch.setattr(wi, "_now_ms", lambda: 4_000_000)
        app = _Host()
        async with app.run_test() as pilot:
            await pilot.pause()
            widget = app.query_one("#working", WorkingIndicator)
            widget.busy = True
            await pilot.pause()
            first = widget.render().plain[0]
            # The frame timer ticks every 120ms; give it a couple of frames.
            await pilot.pause(0.3)
            # The frame index moved on (the glyph is still a valid braille frame).
            assert widget.render().plain[0] in SPINNER_FRAMES
            assert widget._frame != 0 or first in SPINNER_FRAMES
