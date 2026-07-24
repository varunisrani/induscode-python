"""WorkingIndicator — the live "agent is working" affordance.

Port of TS ``src/console/components/WorkingIndicator.tsx``. While a turn is in
flight (``busy``) this draws an animated braille spinner, a label, an
elapsed-seconds clock, and an "esc to interrupt" hint — e.g.
``⠴ Noodling… (5s · esc to interrupt)``. The label is a rotating whimsical word
(changing every few seconds, induscode-style) for the general
thinking/streaming case, and a concrete phase label while the agent runs tools
or compacts context.

It renders nothing when idle, and self-drives its animation via a short
interval that ticks ONLY while busy (paused the moment ``busy`` clears), so an
idle console does no spinner work — the same self-driving-``Static`` discipline
:mod:`.agents_view` uses (a retained ``Static`` whose ``render`` returns a
prebuilt Rich :class:`~rich.text.Text`, re-rendered on every tick). It is a
sibling row above the composer and does not consume the sticky status toast —
so a previous toast (e.g. the permission-mode line) can never mask that the
agent is working.

Two layers, mirroring the TS file:

* **Pure helpers / constants** — :data:`SPINNER_FRAMES`, :data:`WORKING_WORDS`,
  :func:`pick_word`, :func:`phase_label`, :func:`build_working_text`. These
  carry every framing/colour decision and are unit-tested directly (the ports
  of the TS module-level builders and the ``<Box>`` body).
* **The widget** — :class:`WorkingIndicator`, a :class:`~textual.widgets.Static`
  that owns the spinner frame / start clock / per-turn word offset, flips its
  own visibility and timer on the ``busy`` reactive, and reads the live phase
  off the ``phase`` reactive.

All colour comes through the framework :class:`~indusagi.react_ink.ThemeAdapter`
the app already holds (``accent`` for the spinner+label, ``muted`` for the
clock + hint), exactly as the TS ``theme.color("accent", …)`` /
``theme.muted(…)`` calls did.
"""

from __future__ import annotations

import random
import time
from typing import TYPE_CHECKING

from rich.text import Text
from textual.reactive import reactive
from textual.widgets import Static

if TYPE_CHECKING:
    from textual.timer import Timer

    from indusagi.react_ink import InkThemeAdapter

__all__ = [
    "FRAME_MS",
    "SPINNER_FRAMES",
    "WORD_MS",
    "WORKING_WORDS",
    "WorkingIndicator",
    "build_working_text",
    "phase_label",
    "pick_word",
]


#: The braille spinner frames, advanced one per :data:`FRAME_MS` (TS verbatim).
SPINNER_FRAMES: tuple[str, ...] = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

#: Spinner animation cadence in milliseconds (TS ``FRAME_MS``).
FRAME_MS = 120

#: How long each whimsical word is shown before rotating (TS ``WORD_MS``).
WORD_MS = 4000


#: The rotating "thinking" words shown while the agent reasons/streams.
#: Whimsical present participles, in the spirit of induscode's spinner — purely
#: cosmetic (TS ``WORKING_WORDS``, verbatim and in order).
WORKING_WORDS: tuple[str, ...] = (
    "Cogitating", "Pondering", "Noodling", "Simmering", "Brewing", "Percolating",
    "Conjuring", "Tinkering", "Wrangling", "Synthesizing", "Computing", "Musing",
    "Scheming", "Hatching", "Whirring", "Crunching", "Spelunking", "Untangling",
    "Marinating", "Ruminating", "Architecting", "Finagling", "Concocting",
    "Deliberating", "Orchestrating", "Calibrating", "Channeling", "Vibing",
    "Forging", "Assembling",
)


def pick_word(index: int) -> str:
    """Pick a working word by (wrapping, non-negative) index (TS ``pickWord``)."""
    n = len(WORKING_WORDS)
    return WORKING_WORDS[((index % n) + n) % n]


def phase_label(phase: str | None) -> str | None:
    """The concrete label for phases where a specific word beats a whimsical one.

    Port of the TS ``phaseLabel``: ``tooling`` → ``"Running tools"``,
    ``condensing`` → ``"Compacting context"``; ``None`` for the general
    thinking/streaming case (the widget then shows a rotating
    :data:`WORKING_WORDS` word instead).
    """
    if phase == "tooling":
        return "Running tools"
    if phase == "condensing":
        return "Compacting context"
    return None


def build_working_text(
    adapter: "InkThemeAdapter",
    *,
    frame: int,
    label: str,
    elapsed_sec: int,
) -> Text:
    """The assembled working row: ``{spinner} {label}… (Ns · esc to interrupt)``.

    Port of the TS ``<Box>`` body — the spinner glyph plus the label in the
    ``accent`` colour, then the elapsed-seconds clock and the interrupt hint in
    the ``muted`` tone. The frame index wraps over :data:`SPINNER_FRAMES`.
    """
    spinner = SPINNER_FRAMES[frame % len(SPINNER_FRAMES)]
    row = adapter.color("accent", f"{spinner} {label}… ")
    row.append_text(adapter.muted(f"({elapsed_sec}s · esc to interrupt)"))
    return row


def _random_word_offset() -> int:
    """A fresh random starting word index per turn (TS ``Math.floor(random*n)``).

    A module-level seam so tests can pin the opening word deterministically.
    """
    return random.randrange(len(WORKING_WORDS))


def _now_ms() -> int:
    """The current wall-clock in milliseconds (TS ``Date.now()``)."""
    return int(time.time() * 1000)


class WorkingIndicator(Static):
    """The animated "agent is working" row, or nothing when idle.

    A retained :class:`~textual.widgets.Static` whose :meth:`render` returns the
    prebuilt :func:`build_working_text` row, re-rendered on every spinner tick
    (the :mod:`.agents_view` idiom). The host flips :attr:`busy` (and threads the
    live conductor :attr:`phase`) from its view refresh; the widget owns the
    spinner frame, the per-turn start clock, the random opening-word offset, and
    a frame timer it runs ONLY while busy. Hidden (``display = False``) whenever
    idle, so it occupies no row and does no work.
    """

    DEFAULT_CSS = """
    WorkingIndicator {
        width: 1fr;
        height: auto;
        margin: 1 0 0 0;
    }
    """

    #: Whether a turn is in flight. When false the indicator hides + stops.
    busy: reactive[bool] = reactive(False)
    #: The live conductor phase, used to pick a concrete label when relevant.
    phase: reactive[str | None] = reactive(None)

    def __init__(
        self,
        adapter: "InkThemeAdapter",
        *,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__("", name=name, id=id, classes=classes)
        self._adapter = adapter
        self._frame = 0
        self._start_ms: int | None = None
        self._word_offset = 0
        self._timer: "Timer | None" = None
        # Idle by construction: no row, no timer until a turn starts.
        self.display = False

    def on_mount(self) -> None:
        # The frame timer is created paused; ``watch_busy`` resumes it while a
        # turn is in flight and pauses it the moment the turn settles.
        self._timer = self.set_interval(FRAME_MS / 1000, self._tick, pause=True)
        if self.busy:
            # Busy already (a turn opened before mount): start the clock now.
            self.watch_busy(self.busy)

    def _tick(self) -> None:
        """Advance the spinner one frame and re-render (the TS interval body)."""
        self._frame = (self._frame + 1) % len(SPINNER_FRAMES)
        self.refresh()

    def watch_busy(self, busy: bool) -> None:
        """Start/stop the animation on the busy edge (the TS ``useEffect``).

        On the idle→busy edge the start clock + a fresh random opening word are
        captured (once per turn), the row is shown, and the frame timer resumes.
        On busy→idle the clock resets, the row hides, and the timer pauses so an
        idle console does no spinner work.
        """
        if busy:
            if self._start_ms is None:
                self._start_ms = _now_ms()
                self._word_offset = _random_word_offset()
            self._frame = 0
            self.display = True
            if self._timer is not None:
                self._timer.resume()
            self.refresh()
        else:
            self._start_ms = None
            self.display = False
            if self._timer is not None:
                self._timer.pause()

    def watch_phase(self, phase: str | None) -> None:
        """Re-render in place when the phase changes while busy (label may flip)."""
        if self.busy:
            self.refresh()

    def render(self) -> Text:
        """The current working row (empty when idle — the TS ``return null``)."""
        if not self.busy or self._start_ms is None:
            return Text("")
        elapsed_ms = max(0, _now_ms() - self._start_ms)
        elapsed_sec = elapsed_ms // 1000
        label = phase_label(self.phase) or pick_word(
            self._word_offset + elapsed_ms // WORD_MS
        )
        return build_working_text(
            self._adapter,
            frame=self._frame,
            label=label,
            elapsed_sec=elapsed_sec,
        )
