"""Console reducer — the single pure fold over :class:`ConsoleState`.

Port of TS ``src/console/reducer.ts``. The terminal surface's UI-local state
is reduced from one immutable :class:`~induscode.console.contract.ConsoleState`
value, mutated only by dispatching a
:data:`~induscode.console.contract.ConsoleEvent` into
:func:`console_reducer`. This module is the one place those transitions live:
it is a pure function (no Textual, no I/O, no timers) that, given a prior
state and an event, returns a *fresh* state — it never mutates its input.
That makes every transition unit-testable in isolation and keeps the surface
a thin shell that only wires events in and renders the result out.

The transitions fall into two families, mirroring the event grouping:

- **Transcript view** (``rows:*``, ``block:append``, ``blocks:clear``)
  appends and patches the rendered rows projected from the conductor's
  ``SessionSignal`` stream (the surface translates each signal into a row
  event).
- **Overlays / status / theme / toggles / busy** flip the small UI-local
  flags the surface reads to decide what chrome to render.

Port delta (locked; analysis 02 §7): the TS composer-edit and history-recall
families (``buffer:*``, ``caret:*``, ``history:*`` — ~40% of the TS file) are
gone. The framework ``EditorCore`` owns the buffer, caret, and history ring,
so the console reducer keeps only the rows/blocks/modal/status/scheme/
toggles/busy slices.

Live session data (messages, usage, model) is *not* stored here — it is read
straight from the conductor snapshot — so this state stays purely UI-local
and the reducer never needs to know about the agent loop.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .contract import (
    EMPTY_CONSOLE_STATE,
    NO_MODAL,
    ConsoleEvent,
    ConsoleState,
    transition_modal,
)

__all__ = [
    "console_reducer",
    "init_console_state",
]


# ---------------------------------------------------------------------------
# Transcript-view transitions
# ---------------------------------------------------------------------------


def _patch_row(state: ConsoleState, row_id: str, text: str) -> ConsoleState:
    """Replace the text of the row matching ``row_id``.

    Used to grow a streaming ``answer``/``reason`` row in place: the row
    keeps its id (so the renderer reconciles) while its text is swapped. A
    missing id is a no-op rather than an error — the *same* state object is
    returned — so a late patch for a pruned row is harmless.
    """
    found = False
    rows = []
    for row in state.rows:
        if row.id != row_id:
            rows.append(row)
            continue
        found = True
        rows.append(replace(row, text=text))
    return replace(state, rows=tuple(rows)) if found else state


# ---------------------------------------------------------------------------
# The reducer
# ---------------------------------------------------------------------------


def console_reducer(state: ConsoleState, event: ConsoleEvent) -> ConsoleState:
    """Fold a :data:`ConsoleEvent` into a :class:`ConsoleState`, returning a
    fresh state.

    Pure and total: every event has a defined transition, and the input state
    is never mutated. The TS ``switch`` was compiler-exhaustive over the
    event union; the Python port fails loud on an unknown tag and a
    key-coverage test pins every member of ``CONSOLE_EVENT_TYPES`` to a
    transition (cross-cutting rule 1).

    :param state: the prior console state (left untouched)
    :param event: the action to apply
    :raises ValueError: on an event outside the :data:`ConsoleEvent` union
    """
    tag = event.type

    # Transcript view --------------------------------------------------------
    if tag == "rows:set":
        return replace(state, rows=tuple(event.rows))
    if tag == "rows:append":
        return replace(state, rows=(*state.rows, event.row))
    if tag == "rows:patch":
        return _patch_row(state, event.id, event.text)
    if tag == "block:append":
        return replace(state, blocks=(*state.blocks, event.block))
    if tag == "blocks:clear":
        return state if len(state.blocks) == 0 else replace(state, blocks=())

    # Overlays, status, theme, toggles, busy ---------------------------------
    if tag == "modal:open":
        return replace(state, modal=transition_modal(event.kind, event.payload))
    if tag == "modal:close":
        return replace(state, modal=NO_MODAL)
    if tag == "status:set":
        return replace(state, status=event.status)
    if tag == "status:clear":
        return state if state.status is None else replace(state, status=None)
    if tag == "scheme:set":
        return replace(state, scheme=event.scheme)
    if tag == "toggle:reasoning":
        return replace(state, show_reasoning=not state.show_reasoning)
    if tag == "toggle:images":
        return replace(state, show_images=not state.show_images)
    if tag == "busy:set":
        return replace(state, busy=event.busy)
    if tag == "tick":
        return replace(state, tick=state.tick + 1)

    raise ValueError(f"unknown console event: {tag!r}")


def init_console_state(**overrides: Any) -> ConsoleState:
    """Build the initial :class:`ConsoleState` a console mounts with.

    Starts from the frozen :data:`EMPTY_CONSOLE_STATE` seed and overlays any
    caller-supplied UI preferences (scheme, the display toggles). Pure and
    deterministic — no runtime is consulted — so the first render is stable.
    With no overrides the shared empty constant itself is returned, matching
    the TS identity behaviour.

    :param overrides: optional UI-local preference fields to seed
    """
    if not overrides:
        return EMPTY_CONSOLE_STATE
    return replace(EMPTY_CONSOLE_STATE, **overrides)
