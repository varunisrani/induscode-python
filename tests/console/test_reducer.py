"""Console reducer — unit tests over the pure fold (TS ``console.test.ts``
section 1, minus the composer-buffer cases the port dropped to the framework
``EditorCore``).

These tests pin the *decisions* that live in the pure, dependency-free
reducer the surface composes:

1. transcript append + streaming patch (id-stable, in place);
2. the busy flag, the colour-scheme switch, and the toggles;
3. modal open/close through the pure ``transition_modal`` helper;
4. blocks / status / tick transitions, including the no-op identity paths
   (the TS reducer returns the *same* state object when nothing changes —
   cross-cutting rule 11);
5. the event-union key coverage the TS compiler enforced for free
   (cross-cutting rule 1) plus the fail-loud unknown-event guard;
6. ``init_console_state`` seeding (identity for no overrides, overlay
   otherwise).

Everything under test is a plain function over plain data — no Textual, no
timers, no conductor runtime.
"""

from __future__ import annotations

import pytest

from indusagi.react_ink import StatusMessage, UiDisplayBlock
from induscode.console import (
    CONSOLE_EVENT_TYPES,
    EMPTY_CONSOLE_STATE,
    MODAL_KINDS,
    NO_MODAL,
    BlockAppend,
    BlocksClear,
    BusySet,
    ConsoleEvent,
    ConsoleState,
    ModalClose,
    ModalOpen,
    RowsAppend,
    RowsPatch,
    RowsSet,
    SchemeSet,
    StatusClear,
    StatusSet,
    Tick,
    ToggleImages,
    ToggleReasoning,
    ViewRow,
    console_reducer,
    init_console_state,
    transition_modal,
)

# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def answer_row(row_id: str, text: str) -> ViewRow:
    """A SessionSignal-shaped text delta, used to feed the transcript
    reducer."""
    return ViewRow(id=row_id, kind="answer", text=text)


def block(block_id: str) -> UiDisplayBlock:
    return UiDisplayBlock(id=block_id, title="What's new", markdown="- shiny", timestamp=0)


# ---------------------------------------------------------------------------
# (1) transcript rows
# ---------------------------------------------------------------------------


class TestRows:
    def test_appends_a_transcript_row_from_a_streamed_text_signal(self) -> None:
        state = init_console_state()
        next_state = console_reducer(state, RowsAppend(row=answer_row("r1", "hello")))
        assert len(next_state.rows) == 1
        assert next_state.rows[0].id == "r1"
        assert next_state.rows[0].kind == "answer"
        assert next_state.rows[0].text == "hello"
        # Purity: the input state is untouched.
        assert len(state.rows) == 0
        assert next_state is not state

    def test_grows_the_live_row_in_place_by_patching_its_text(self) -> None:
        state: ConsoleState = console_reducer(
            init_console_state(), RowsAppend(row=answer_row("live", "hel"))
        )
        state = console_reducer(state, RowsPatch(id="live", text="hello"))
        assert len(state.rows) == 1
        assert state.rows[0].text == "hello"
        # The id is stable so the renderer reconciles rather than re-mounting.
        assert state.rows[0].id == "live"

    def test_patching_a_missing_id_is_a_no_op_returning_the_same_state(self) -> None:
        state = console_reducer(init_console_state(), RowsAppend(row=answer_row("a", "x")))
        patched = console_reducer(state, RowsPatch(id="pruned", text="late"))
        assert patched is state

    def test_rows_set_replaces_the_whole_list(self) -> None:
        state = console_reducer(init_console_state(), RowsAppend(row=answer_row("old", "x")))
        rows = (answer_row("n1", "a"), answer_row("n2", "b"))
        replaced = console_reducer(state, RowsSet(rows=rows))
        assert [r.id for r in replaced.rows] == ["n1", "n2"]


# ---------------------------------------------------------------------------
# (2) busy / scheme / toggles
# ---------------------------------------------------------------------------


class TestFlags:
    def test_toggles_the_busy_flag(self) -> None:
        busy = console_reducer(init_console_state(), BusySet(busy=True))
        assert busy.busy is True
        idle = console_reducer(busy, BusySet(busy=False))
        assert idle.busy is False

    def test_switches_the_active_colour_scheme(self) -> None:
        assert EMPTY_CONSOLE_STATE.scheme == "saffron"
        switched = console_reducer(init_console_state(), SchemeSet(scheme="daylight"))
        assert switched.scheme == "daylight"

    def test_flips_the_reasoning_and_image_toggles(self) -> None:
        state = init_console_state()
        assert state.show_reasoning is False
        assert state.show_images is True
        state = console_reducer(state, ToggleReasoning())
        assert state.show_reasoning is True
        state = console_reducer(state, ToggleImages())
        assert state.show_images is False
        state = console_reducer(state, ToggleImages())
        assert state.show_images is True

    def test_tick_increments_monotonically(self) -> None:
        state = console_reducer(init_console_state(), Tick())
        assert state.tick == 1
        assert console_reducer(state, Tick()).tick == 2


# ---------------------------------------------------------------------------
# (3) modal overlays
# ---------------------------------------------------------------------------


class TestModal:
    def test_opens_and_closes_overlays(self) -> None:
        opened = console_reducer(init_console_state(), ModalOpen(kind="models"))
        assert opened.modal.kind == "models"
        closed = console_reducer(opened, ModalClose())
        assert closed.modal.kind == "none"
        assert closed.modal is NO_MODAL

    def test_open_carries_the_opaque_payload(self) -> None:
        payload = {"intent": "edit"}
        opened = console_reducer(
            init_console_state(), ModalOpen(kind="scopedModels", payload=payload)
        )
        assert opened.modal.kind == "scopedModels"
        assert opened.modal.payload is payload

    def test_transition_modal_normalises_none_to_the_shared_constant(self) -> None:
        assert transition_modal("none") is NO_MODAL
        assert transition_modal("none", {"stray": True}) is NO_MODAL
        raised = transition_modal("theme")
        assert raised.kind == "theme"
        assert raised.payload is None

    def test_the_modal_kind_table_lists_the_twelve_kinds(self) -> None:
        assert len(MODAL_KINDS) == 12
        assert MODAL_KINDS == (
            "none",
            "settings",
            "models",
            "scopedModels",
            "theme",
            "sessions",
            "tree",
            "userTurns",
            "signIn",
            "signOut",
            "oauth",
            "plugin",
        )


# ---------------------------------------------------------------------------
# (4) blocks / status, including no-op identities
# ---------------------------------------------------------------------------


class TestBlocksAndStatus:
    def test_appends_and_clears_display_blocks(self) -> None:
        state = console_reducer(init_console_state(), BlockAppend(block=block("b1")))
        state = console_reducer(state, BlockAppend(block=block("b2")))
        assert [b.id for b in state.blocks] == ["b1", "b2"]
        cleared = console_reducer(state, BlocksClear())
        assert cleared.blocks == ()

    def test_clearing_empty_blocks_returns_the_same_state(self) -> None:
        state = init_console_state(tick=3)
        assert console_reducer(state, BlocksClear()) is state

    def test_sets_and_clears_the_status_line(self) -> None:
        status = StatusMessage(kind="info", text="saved")
        shown = console_reducer(init_console_state(), StatusSet(status=status))
        assert shown.status is status
        cleared = console_reducer(shown, StatusClear())
        assert cleared.status is None

    def test_clearing_an_absent_status_returns_the_same_state(self) -> None:
        state = init_console_state()
        assert console_reducer(state, StatusClear()) is state


# ---------------------------------------------------------------------------
# (5) event-union coverage + fail-loud guard
# ---------------------------------------------------------------------------

#: One representative event per discriminant — folding each through the
#: reducer is the Python analogue of TS union exhaustiveness.
_REPRESENTATIVES: tuple[ConsoleEvent, ...] = (
    RowsSet(rows=(answer_row("r", "t"),)),
    RowsAppend(row=answer_row("r2", "t")),
    RowsPatch(id="r", text="grown"),
    BlockAppend(block=block("b")),
    BlocksClear(),
    ModalOpen(kind="settings"),
    ModalClose(),
    StatusSet(status=StatusMessage(kind="busy", text="…")),
    StatusClear(),
    SchemeSet(scheme="midnight-cb"),
    ToggleReasoning(),
    ToggleImages(),
    BusySet(busy=True),
    Tick(),
)


class TestEventCoverage:
    def test_every_declared_event_type_has_a_representative(self) -> None:
        assert len(CONSOLE_EVENT_TYPES) == 14
        assert {event.type for event in _REPRESENTATIVES} == set(CONSOLE_EVENT_TYPES)

    def test_the_reducer_handles_every_event_type(self) -> None:
        state = init_console_state()
        for event in _REPRESENTATIVES:
            state = console_reducer(state, event)
        # The fold visibly moved every slice it touches.
        assert [r.id for r in state.rows] == ["r", "r2"]
        assert state.rows[0].text == "grown"
        assert state.blocks == ()
        assert state.modal is NO_MODAL
        assert state.status is None
        assert state.scheme == "midnight-cb"
        assert state.show_reasoning is True
        assert state.show_images is False
        assert state.busy is True
        assert state.tick == 1

    def test_the_dropped_editor_families_are_not_in_the_union(self) -> None:
        # Port delta: buffer/caret/history moved to the framework EditorCore.
        for dropped in (
            "buffer:set",
            "buffer:insert",
            "buffer:erasePrev",
            "buffer:eraseNext",
            "caret:move",
            "caret:jump",
            "history:push",
            "history:back",
            "history:forward",
        ):
            assert dropped not in CONSOLE_EVENT_TYPES

    def test_an_unknown_event_fails_loud(self) -> None:
        class Bogus:
            type = "definitely:not"

        with pytest.raises(ValueError, match="unknown console event"):
            console_reducer(init_console_state(), Bogus())  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# (6) initial-state seeding
# ---------------------------------------------------------------------------


class TestInitConsoleState:
    def test_no_overrides_returns_the_shared_empty_constant(self) -> None:
        assert init_console_state() is EMPTY_CONSOLE_STATE

    def test_overrides_overlay_the_empty_seed(self) -> None:
        seeded = init_console_state(scheme="daylight", show_reasoning=True)
        assert seeded.scheme == "daylight"
        assert seeded.show_reasoning is True
        # Everything else stays the deterministic seed.
        assert seeded.rows == ()
        assert seeded.modal is NO_MODAL
        assert seeded.busy is False
        # The constant itself is untouched.
        assert EMPTY_CONSOLE_STATE.scheme == "saffron"
