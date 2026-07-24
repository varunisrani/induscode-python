"""Chord latching — the stateful layer over the pure intent vocabulary.

Two small pure machines the wave-3 ``ConsoleApp`` owns the live values of:

1. **The double-tap latch** (TS ``keymap.ts`` ``advanceChord`` — verbatim).
   A first tap of ``flow:dismiss`` (Escape) primes a chord; a second tap
   within the surface's window fires ``dismiss×2`` (the configurable
   double-Escape action: tree / fork / clear). A first tap of
   ``edit:clearLine`` (Ctrl+U on an already-empty buffer) primes a chord
   whose second tap fires ``clear×2`` (request exit). Any other intent
   breaks the latch. :func:`advance_chord` is pure; the app owns the latch
   value and the :data:`CHORD_WINDOW_MS` timer that expires it (simply
   resetting to :data:`NO_CHORD` — ``App.set_timer`` in Textual).

2. **The Ctrl+C exit window** (TS ``TerminalConsole.tsx`` ``flow:interrupt``
   case — extracted here as a pure helper with an injectable clock).
   Ctrl+C is clear-then-exit: a busy turn is aborted first; otherwise a
   press on a non-empty buffer clears it, and a press on an empty buffer
   arms a window — a second empty-buffer press within
   :data:`CTRL_C_EXIT_WINDOW_MS` asks the host to leave.
   :func:`advance_exit_window` folds one press into the carried
   :class:`ExitWindow`; the caller injects ``now_ms`` (the clock seam), so
   the whole machine is deterministic under test.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Mapping, TypeAlias

from .intents import ConsoleIntent

__all__ = [
    "CHORD_VERBS",
    "CHORD_WINDOW_MS",
    "CTRL_C_EXIT_WINDOW_MS",
    "ChordLatch",
    "ChordOutcome",
    "ChordStep",
    "ExitAction",
    "ExitStep",
    "ExitWindow",
    "NO_CHORD",
    "NO_EXIT_WINDOW",
    "advance_chord",
    "advance_exit_window",
]


# ---------------------------------------------------------------------------
# Double-tap latch (TS ``advanceChord`` — verbatim)
# ---------------------------------------------------------------------------

#: How long a primed double-tap chord stays armed before the surface expires
#: it back to :data:`NO_CHORD` (TS ``CHORD_WINDOW_MS``).
CHORD_WINDOW_MS = 600

#: Which verbs participate in a double-tap chord, and what a repeat fires.
ChordOutcome: TypeAlias = Literal["dismiss×2", "clear×2"]

#: The verbs that can prime a chord, mapped to the outcome a repeat fires.
CHORD_VERBS: Mapping[str, ChordOutcome] = MappingProxyType(
    {
        "flow:dismiss": "dismiss×2",
        "edit:clearLine": "clear×2",
    }
)


@dataclass(frozen=True, slots=True)
class ChordLatch:
    """The cross-keystroke latch the surface carries between key events.

    ``armed`` is the verb a prior keystroke primed (or ``None`` when no
    chord is in flight). The surface resets it to ``None`` when its timeout
    expires.
    """

    # The verb a previous keystroke armed, or ``None`` when nothing is primed.
    armed: str | None = None


#: A fresh, unarmed latch.
NO_CHORD = ChordLatch()


@dataclass(frozen=True, slots=True)
class ChordStep:
    """The result of folding a fresh intent into the prior chord latch."""

    # The latch to carry into the next keystroke.
    next: ChordLatch
    # The chord that fired on this keystroke, or ``None`` if none did.
    fired: ChordOutcome | None


def advance_chord(latch: ChordLatch, intent: ConsoleIntent) -> ChordStep:
    """Fold a fresh :class:`ConsoleIntent` into the prior :class:`ChordLatch`.

    Pure: given the same latch and intent it always yields the same step. If
    the incoming verb matches the armed verb and that verb is
    chord-eligible, the chord fires and the latch resets. If the incoming
    verb is chord-eligible but the latch was empty (or armed with a
    different verb), it arms. Any other intent clears the latch. The timeout
    that expires a stale latch is the surface's responsibility (it simply
    resets to :data:`NO_CHORD`).

    :param latch:  the latch carried from the previous keystroke
    :param intent: the freshly classified intent for this keystroke
    """
    outcome = CHORD_VERBS.get(intent.verb)
    if outcome is None:
        # Non-chord key: drop any primed chord.
        return ChordStep(next=NO_CHORD, fired=None)
    if latch.armed == intent.verb:
        # Second matching tap — fire and disarm.
        return ChordStep(next=NO_CHORD, fired=outcome)
    # First tap of a chord-eligible key — arm it.
    return ChordStep(next=ChordLatch(armed=intent.verb), fired=None)


# ---------------------------------------------------------------------------
# Ctrl+C exit window (TS ``flow:interrupt`` case, as a pure machine)
# ---------------------------------------------------------------------------

#: How long after an empty-buffer Ctrl+C a second press still exits. The TS
#: source used a tight 500ms double-tap gesture with no on-screen feedback; the
#: console widens it to a human-reactable window and pairs it with a visible
#: "Press Ctrl+C again to exit." hint (``ConsoleApp._arm_exit_hint``), so the
#: first press tells the user what to do and they have time to confirm.
CTRL_C_EXIT_WINDOW_MS = 2000

#: What one Ctrl+C press does, in TS branch order: abort a busy turn, clear
#: a non-empty buffer, arm the window on the first empty-buffer press, exit
#: on the second within the window.
ExitAction: TypeAlias = Literal["abort", "clear", "arm", "exit"]


@dataclass(frozen=True, slots=True)
class ExitWindow:
    """The carried Ctrl+C latch: when (ms) the window was armed, or ``None``
    when unarmed. The TS code kept a raw timestamp ref initialized to ``0``
    as the unarmed sentinel; ``None`` expresses the same state without the
    epoch hack."""

    armed_at_ms: float | None = None


#: A fresh, unarmed exit window.
NO_EXIT_WINDOW = ExitWindow()


@dataclass(frozen=True, slots=True)
class ExitStep:
    """The result of folding one Ctrl+C press into the carried window."""

    # The window to carry into the next press.
    next: ExitWindow
    # What the surface should do for this press.
    action: ExitAction


def advance_exit_window(
    window: ExitWindow,
    *,
    busy: bool,
    buffer_empty: bool,
    now_ms: float,
    window_ms: float = CTRL_C_EXIT_WINDOW_MS,
) -> ExitStep:
    """Fold one Ctrl+C press into the prior :class:`ExitWindow`.

    Pure, with the clock injected as ``now_ms`` (the caller supplies its
    monotonic-ms reading; tests supply literals). Branch order is the TS
    handler's exactly:

    - a **busy** turn is aborted and the window disarms (the press never
      doubles as an exit step);
    - an **empty buffer**: a press within ``window_ms`` of the armed
      timestamp fires ``exit`` and disarms; otherwise it (re-)arms at
      ``now_ms``;
    - a **non-empty buffer**: the press clears the composer and disarms —
      the window is only ever armed by a press that left an empty buffer
      untouched.

    :param window:       the window carried from the previous press
    :param busy:         whether a turn is currently in flight
    :param buffer_empty: whether the composer buffer is empty
    :param now_ms:       the injected clock reading, in milliseconds
    :param window_ms:    the exit window width (defaults to
        :data:`CTRL_C_EXIT_WINDOW_MS`)
    """
    if busy:
        return ExitStep(next=NO_EXIT_WINDOW, action="abort")
    if not buffer_empty:
        return ExitStep(next=NO_EXIT_WINDOW, action="clear")
    if window.armed_at_ms is not None and now_ms - window.armed_at_ms <= window_ms:
        return ExitStep(next=NO_EXIT_WINDOW, action="exit")
    return ExitStep(next=ExitWindow(armed_at_ms=now_ms), action="arm")
