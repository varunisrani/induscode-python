"""Console input — M5 wave-1 tests (TS ``input/input.test.ts`` at adapted
strength).

Four concerns:

1. **Intent table** — the TS ``readKey`` matrix re-pinned as chord→intent
   rows over :data:`INTENT_TABLE` (the data the wave-3 ``ConsoleApp``
   BINDINGS derive from), plus delegation pins proving the editor-level TS
   verbs are absorbed by the framework ``EditorKeybindingsManager`` defaults
   (including the macOS DEL/BS backspace quirk, which the framework key
   decoder now owns).
2. **Chords** — :func:`advance_chord` (arm / fire / break / no-cross-fire)
   ported verbatim, plus the Ctrl+C exit-window helper with an injected
   clock.
3. **Paste** — TS ``paste.ts`` collapsed into the framework
   :class:`EditorCore` paste markers; these tests pin that the framework
   behavior covers the TS semantics the app needs (marker minting,
   ``get_expanded_text`` round-trip, look-alike markers left verbatim,
   atomic segmentation, submit-time expansion + reset).
4. **Completion** — ``completeAt`` slash/path routing and
   ``applySuggestion`` descent ported verbatim against the pure core, plus
   the framework-protocol providers exercised over a ``tmp_path`` fixture
   tree through the live :func:`create_dir_reader`.
"""

from __future__ import annotations

import os

import pytest

from indusagi.tui.autocomplete import AutocompleteProvider
from indusagi.tui.editor import EditorCore, is_paste_marker, segment_with_markers
from indusagi.tui.keybindings import EDITOR_ACTIONS, EditorKeybindingsManager
from indusagi.tui.keys import KeyValidator

from induscode.console.input import (
    CHORD_VERBS,
    CHORD_WINDOW_MS,
    CONSOLE_VERBS,
    CTRL_C_EXIT_WINDOW_MS,
    ConsoleAutocompleteProvider,
    ConsoleIntent,
    DirEntry,
    EDITOR_DELEGATED,
    ExitWindow,
    INTENT_TABLE,
    NO_CHORD,
    NO_EXIT_WINDOW,
    NO_INTENT,
    PathCompletionProvider,
    SlashCommandProvider,
    advance_chord,
    advance_exit_window,
    apply_suggestion,
    complete_at,
    create_dir_reader,
)
from induscode.console_slash import (
    Handled,
    SlashCommand,
    SlashContext,
    SlashOutcome,
    build_registry,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


async def _noop_run(_ctx: SlashContext) -> SlashOutcome:
    return Handled()


def cmd(
    name: str,
    summary: str,
    *,
    aliases: tuple[str, ...] = (),
    takes_args: bool = False,
    family: str | None = None,
) -> SlashCommand:
    """Build a minimal slash command row for the registry."""
    return SlashCommand(
        name=name,
        summary=summary,
        run=_noop_run,
        aliases=aliases,
        family=family,
        takes_args=takes_args,
    )


REGISTRY = build_registry(
    [
        cmd("model", "Switch the active model", takes_args=True, family="scoped-models"),
        cmd("memory", "Open the memory system", aliases=("mem",), family="memory"),
        cmd("memorize", "Pin a fact to memory", takes_args=True, family="memory"),
        cmd("theme", "Pick a colour scheme", family="theme"),
        cmd("composio", "Manage Composio actions", family="composio"),
    ]
)

# A synthetic directory tree the pure path completer lists through.
TREE: dict[str, list[DirEntry]] = {
    ".": [
        DirEntry("src", True),
        DirEntry("README.md", False),
        DirEntry("package.json", False),
        DirEntry("scripts", True),
    ],
    "src": [
        DirEntry("console", True),
        DirEntry("conductor", True),
        DirEntry("cli.ts", False),
    ],
}


def read_tree(path: str) -> list[DirEntry]:
    return TREE.get(path, [])


@pytest.fixture()
def project_dir(tmp_path):
    """A real on-disk mirror of TREE for the provider/dir-reader tests."""
    (tmp_path / "src" / "console").mkdir(parents=True)
    (tmp_path / "src" / "conductor").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "src" / "console" / "app.py").write_text("x")
    (tmp_path / "src" / "cli.ts").write_text("x")
    (tmp_path / "README.md").write_text("x")
    (tmp_path / "package.json").write_text("x")
    return tmp_path


# ---------------------------------------------------------------------------
# 1. intent table — the readKey ctrl/named-key matrix as chord→intent rows
# ---------------------------------------------------------------------------


class TestIntentTable:
    def test_maps_ctrl_chords_to_discrete_console_intents(self) -> None:
        assert INTENT_TABLE["ctrl+c"] == ConsoleIntent(verb="flow:interrupt")
        assert INTENT_TABLE["ctrl+z"] == ConsoleIntent(verb="flow:suspend")
        assert INTENT_TABLE["ctrl+n"] == ConsoleIntent(verb="flow:cycleModel")

    def test_rotates_the_model_forward_on_ctrl_p(self) -> None:
        assert INTENT_TABLE["ctrl+p"] == ConsoleIntent(verb="flow:cycleModel")

    def test_toggles_reasoning_visibility_on_ctrl_t(self) -> None:
        assert INTENT_TABLE["ctrl+t"] == ConsoleIntent(verb="view:toggleReasoning")

    def test_requests_a_clipboard_image_paste_on_ctrl_v(self) -> None:
        assert INTENT_TABLE["ctrl+v"] == ConsoleIntent(verb="input:pasteImage")

    def test_hands_the_buffer_to_the_external_editor_on_ctrl_g(self) -> None:
        assert INTENT_TABLE["ctrl+g"] == ConsoleIntent(verb="input:externalEditor")

    def test_opens_sessions_on_ctrl_r_and_models_on_ctrl_l(self) -> None:
        assert INTENT_TABLE["ctrl+r"] == ConsoleIntent(
            verb="overlay:open", overlay="sessions"
        )
        assert INTENT_TABLE["ctrl+l"] == ConsoleIntent(
            verb="overlay:open", overlay="models"
        )

    def test_maps_ctrl_o_to_toggling_expanded_tool_output(self) -> None:
        assert INTENT_TABLE["ctrl+o"] == ConsoleIntent(verb="view:expandTools")

    def test_cycles_the_reasoning_level_on_shift_tab(self) -> None:
        assert INTENT_TABLE["shift+tab"] == ConsoleIntent(verb="model:cycleThinking")

    def test_restores_the_newest_queued_message_on_alt_up(self) -> None:
        assert INTENT_TABLE["alt+up"] == ConsoleIntent(verb="queue:dequeue")

    def test_escape_dismisses_and_ctrl_u_is_the_clear_chord_key(self) -> None:
        # Both are dual-role rows (editor-consumed in their editor contexts)
        # but the app-side meanings are what the chord latch folds.
        assert INTENT_TABLE["escape"] == ConsoleIntent(verb="flow:dismiss")
        assert INTENT_TABLE["ctrl+u"] == ConsoleIntent(verb="edit:clearLine")

    def test_unknown_ctrl_combos_carry_no_intent(self) -> None:
        # TS: readKey("q", ctrl) === NO_INTENT — here, absence from the table.
        assert "ctrl+q" not in INTENT_TABLE
        assert NO_INTENT.verb == "none"

    def test_every_chord_is_a_valid_framework_key_id(self) -> None:
        # The wave-3 BINDINGS derivation depends on each row spelling a real
        # KeyId in the framework vocabulary.
        validator = KeyValidator()
        for chord in INTENT_TABLE:
            assert validator.is_valid(chord), chord

    def test_intent_payloads_are_minimal(self) -> None:
        # text rides only on text:type (never minted by the table); overlay
        # rides only on overlay:open.
        for chord, intent in INTENT_TABLE.items():
            assert intent.text is None, chord
            if intent.verb == "overlay:open":
                assert intent.overlay in {"sessions", "models"}, chord
            else:
                assert intent.overlay is None, chord

    def test_verb_vocabulary_is_fully_covered(self) -> None:
        # Exhaustiveness via tests (cross-cutting rule 1): every TS verb is
        # an app intent, editor-delegated, or the inert none.
        table_verbs = {intent.verb for intent in INTENT_TABLE.values()}
        covered = table_verbs | set(EDITOR_DELEGATED) | {"none"}
        assert covered == set(CONSOLE_VERBS)
        assert len(CONSOLE_VERBS) == 25
        assert len(set(CONSOLE_VERBS)) == 25


# ---------------------------------------------------------------------------
# 1b. editor delegation pins — the collapsed half of the readKey matrix
# ---------------------------------------------------------------------------


class TestEditorDelegation:
    """The TS editor-level rows are absorbed by the framework editor; pin
    that the default keybinding tables actually cover them."""

    manager = EditorKeybindingsManager()

    def test_delegated_actions_exist_in_the_framework_vocabulary(self) -> None:
        for verb, actions in EDITOR_DELEGATED.items():
            for action in actions:
                assert action in EDITOR_ACTIONS, (verb, action)

    def test_backspace_quirks_collapse_into_the_framework_decoder(self) -> None:
        # TS folded key.backspace, macOS key.delete, and the raw DEL/BS
        # bytes into edit:erasePrev; the framework decoder maps the raw
        # bytes straight onto backspace → deleteCharBackward.
        assert self.manager.matches("\x7f", "deleteCharBackward")
        assert self.manager.matches("\x08", "deleteCharBackward")
        # Forward delete (TS edit:eraseNext had no chord) is native.
        assert self.manager.matches("\x1b[3~", "deleteCharForward")

    def test_ctrl_chords_resolve_to_the_default_editor_actions(self) -> None:
        # ctrl+a / ctrl+e — nav:home / nav:end.
        assert self.manager.matches("\x01", "cursorLineStart")
        assert self.manager.matches("\x05", "cursorLineEnd")
        # ctrl+u — the editing half of edit:clearLine (unix-line-discard).
        assert self.manager.matches("\x15", "deleteToLineStart")

    def test_named_keys_resolve_to_the_default_editor_actions(self) -> None:
        assert self.manager.matches("\r", "submit")  # flow:submit
        assert self.manager.matches("\t", "tab")  # flow:accept
        assert self.manager.matches("\x1b", "selectCancel")  # flow:dismiss (popup)
        assert self.manager.matches("\x1b[A", "cursorUp")  # nav:up
        assert self.manager.matches("\x1b[B", "cursorDown")  # nav:down
        assert self.manager.matches("\x1b[D", "cursorLeft")  # nav:left
        assert self.manager.matches("\x1b[C", "cursorRight")  # nav:right

    def test_newline_and_paging_chords_are_bound(self) -> None:
        # text:newline → shift+enter (the widget keeps the ctrl+j /
        # alt+enter / trailing-backslash fallbacks for plain terminals).
        assert self.manager.get_keys("newLine") == ["shift+enter"]
        # TS collapsed PageUp/PageDown onto buffer start/end; the framework
        # editor gives them true visual-page motion instead (documented
        # divergence in EDITOR_DELEGATED).
        assert self.manager.get_keys("pageUp") == ["pageUp"]
        assert self.manager.get_keys("pageDown") == ["pageDown"]


# ---------------------------------------------------------------------------
# 2. advance_chord — verbatim port
# ---------------------------------------------------------------------------


class TestAdvanceChord:
    def test_arms_on_first_chord_eligible_tap_fires_on_second(self) -> None:
        first = advance_chord(NO_CHORD, ConsoleIntent(verb="flow:dismiss"))
        assert first.fired is None
        assert first.next.armed == "flow:dismiss"

        second = advance_chord(first.next, ConsoleIntent(verb="flow:dismiss"))
        assert second.fired == "dismiss×2"
        assert second.next == NO_CHORD

    def test_fires_the_clear_chord_on_a_double_clear_line(self) -> None:
        armed = advance_chord(NO_CHORD, ConsoleIntent(verb="edit:clearLine"))
        fired = advance_chord(armed.next, ConsoleIntent(verb="edit:clearLine"))
        assert fired.fired == "clear×2"

    def test_breaks_a_primed_chord_when_a_non_chord_key_intervenes(self) -> None:
        armed = advance_chord(NO_CHORD, ConsoleIntent(verb="flow:dismiss"))
        broken = advance_chord(armed.next, ConsoleIntent(verb="text:type", text="x"))
        assert broken.fired is None
        assert broken.next == NO_CHORD

    def test_does_not_cross_fire_two_different_chord_verbs(self) -> None:
        armed_dismiss = advance_chord(NO_CHORD, ConsoleIntent(verb="flow:dismiss"))
        step = advance_chord(armed_dismiss.next, ConsoleIntent(verb="edit:clearLine"))
        # The clear key re-arms as its own chord rather than firing dismiss.
        assert step.fired is None
        assert step.next.armed == "edit:clearLine"

    def test_chord_tables_are_the_ts_constants(self) -> None:
        assert dict(CHORD_VERBS) == {
            "flow:dismiss": "dismiss×2",
            "edit:clearLine": "clear×2",
        }
        assert CHORD_WINDOW_MS == 600


# ---------------------------------------------------------------------------
# 2b. the Ctrl+C exit window — pure helper with an injected clock
# ---------------------------------------------------------------------------


class TestExitWindow:
    def test_a_busy_turn_is_aborted_and_the_window_disarms(self) -> None:
        step = advance_exit_window(
            ExitWindow(armed_at_ms=1_000), busy=True, buffer_empty=True, now_ms=1_100
        )
        assert step.action == "abort"
        assert step.next == NO_EXIT_WINDOW

    def test_first_empty_press_arms_second_within_the_window_exits(self) -> None:
        first = advance_exit_window(
            NO_EXIT_WINDOW, busy=False, buffer_empty=True, now_ms=1_000
        )
        assert first.action == "arm"
        assert first.next.armed_at_ms == 1_000

        second = advance_exit_window(
            first.next, busy=False, buffer_empty=True, now_ms=1_400
        )
        assert second.action == "exit"
        assert second.next == NO_EXIT_WINDOW

    def test_the_window_edge_is_inclusive_and_expiry_re_arms(self) -> None:
        armed = ExitWindow(armed_at_ms=1_000)
        at_edge = advance_exit_window(
            armed, busy=False, buffer_empty=True, now_ms=1_000 + CTRL_C_EXIT_WINDOW_MS
        )
        assert at_edge.action == "exit"

        past_edge = advance_exit_window(
            armed,
            busy=False,
            buffer_empty=True,
            now_ms=1_001 + CTRL_C_EXIT_WINDOW_MS,
        )
        assert past_edge.action == "arm"
        assert past_edge.next.armed_at_ms == 1_001 + CTRL_C_EXIT_WINDOW_MS

    def test_a_non_empty_buffer_clears_and_disarms(self) -> None:
        step = advance_exit_window(
            ExitWindow(armed_at_ms=1_000), busy=False, buffer_empty=False, now_ms=1_100
        )
        assert step.action == "clear"
        assert step.next == NO_EXIT_WINDOW


# ---------------------------------------------------------------------------
# 3. paste — TS paste.ts collapsed into the framework EditorCore markers
# ---------------------------------------------------------------------------
#
# The TS console hid large pastes behind its own `‹clip N · K lines›` vault
# (thresholds 8 lines / 800 chars) and ran a burst debounce
# (PASTE_BURST_GAP_MS = 24 ms) + bracketed-paste delimiter stripping because
# Ink delivered unbracketed pastes as rapid per-character events. All of
# that is DELETED in the port:
#
# - Textual assembles a paste into one native `events.Paste`, which the
#   framework PromptEditor routes to `EditorCore.handle_paste` — the burst
#   timer and the `[200~ / [201~` stripping have nothing left to do;
# - the marker vault is EditorCore's: `[paste #N +K lines]` / `[paste #N K
#   chars]` markers at the framework thresholds (> 10 lines or > 1000
#   chars supersede the TS 8/800 cut-offs as part of the collapse), atomic
#   for cursor motion, expanded by `get_expanded_text` / on submit.
#
# These tests pin that the framework behavior covers the TS semantics the
# app relies on (round-trip, ordinals, look-alikes, submit-time expansion).


class TestPasteMarkers:
    def test_large_line_paste_collapses_to_a_marker_and_round_trips(self) -> None:
        core = EditorCore()
        body = "\n".join(f"line{i}" for i in range(12))  # > 10 lines
        core.handle_paste(body)
        marker = core.get_text()
        assert marker == "[paste #1 +12 lines]"
        assert is_paste_marker(marker)
        # The hidden body never leaks into the visible buffer, and the
        # expansion pass restores it exactly (TS expandMarkers round-trip).
        assert body not in marker
        assert core.get_expanded_text() == body

    def test_wide_single_line_paste_uses_the_char_marker(self) -> None:
        core = EditorCore()
        body = "y" * 1001  # > 1000 chars on one line
        core.handle_paste(body)
        assert core.get_text() == "[paste #1 1001 chars]"
        assert core.get_expanded_text() == body

    def test_small_paste_is_spliced_inline(self) -> None:
        core = EditorCore()
        core.handle_paste("a quick edit")
        assert core.get_text() == "a quick edit"

    def test_ordinals_increment_and_lookalike_markers_survive_expansion(self) -> None:
        core = EditorCore()
        first = "\n".join(["AAA"] * 11)
        second = "\n".join(["BBB"] * 12)
        core.handle_paste(first)
        core.insert_character(" middle ")
        core.handle_paste(second)
        assert "[paste #1 +11 lines]" in core.get_text()
        assert "[paste #2 +12 lines]" in core.get_text()
        # A look-alike marker with an unknown ordinal is left verbatim
        # (TS: expansion never throws and never loses unrelated text).
        core.insert_character(" [paste #99 +4 lines]")
        expanded = core.get_expanded_text()
        assert first in expanded
        assert second in expanded
        assert "[paste #99 +4 lines]" in expanded

    def test_markers_are_atomic_segments(self) -> None:
        # The marker edits as one unit (the TS composer treated the `‹clip…›`
        # token as plain text; the framework is stronger — pin it).
        text = "x [paste #1 +12 lines] y"
        segments = segment_with_markers(text, {1})
        assert any(seg.segment == "[paste #1 +12 lines]" for seg in segments)
        # An invalid id is NOT merged — it segments as ordinary text.
        unmerged = segment_with_markers(text, {2})
        assert not any(seg.segment == "[paste #1 +12 lines]" for seg in unmerged)

    def test_submit_expands_markers_and_resets_the_vault(self) -> None:
        core = EditorCore()
        body = "\n".join(f"row{i}" for i in range(12))
        core.handle_paste(body)
        assert core.submit_value() == body  # expansion at submit time
        assert core.get_text() == ""
        # The vault reset re-mints from #1 (fresh ordinals per turn).
        core.handle_paste(body)
        assert core.get_text() == "[paste #1 +12 lines]"


# ---------------------------------------------------------------------------
# 4. complete — slash (pure core, verbatim)
# ---------------------------------------------------------------------------


class TestCompleteAtSlash:
    def test_offers_every_command_matching_the_typed_stem(self) -> None:
        res = complete_at("/mem", 4, REGISTRY, read_tree)
        assert res.kind == "slash"
        labels = [s.label for s in res.suggestions]
        assert "/memory" in labels
        assert "/memorize" in labels
        assert "/theme" not in labels

    def test_matches_against_aliases_too(self) -> None:
        res = complete_at("/me", 3, REGISTRY, read_tree)
        labels = [s.label for s in res.suggestions]
        # /memory (alias "mem") and /memorize both start with "me".
        assert "/memory" in labels
        assert "/memorize" in labels

    def test_floats_an_exact_name_match_to_the_front(self) -> None:
        res = complete_at("/memory", 7, REGISTRY, read_tree)
        assert res.suggestions[0].label == "/memory"

    def test_appends_a_trailing_space_for_arg_taking_commands(self) -> None:
        res = complete_at("/model", 6, REGISTRY, read_tree)
        assert res.suggestions[0].value == "/model "

    def test_does_not_treat_a_mid_prose_slash_as_a_command(self) -> None:
        res = complete_at("see src/con", 11, REGISTRY, read_tree)
        assert res.kind != "slash"

    def test_carries_the_command_summary_as_the_detail(self) -> None:
        res = complete_at("/theme", 6, REGISTRY, read_tree)
        assert res.suggestions[0].detail == "Pick a colour scheme"


# ---------------------------------------------------------------------------
# 4b. complete — path (pure core, verbatim)
# ---------------------------------------------------------------------------


class TestCompleteAtPath:
    def test_lists_the_working_dir_for_an_at_prefixed_bare_stem(self) -> None:
        res = complete_at("@s", 2, REGISTRY, read_tree)
        assert res.kind == "path"
        labels = [s.label for s in res.suggestions]
        assert "src/" in labels
        assert "scripts/" in labels

    def test_descends_into_a_sub_directory_and_sorts_dirs_first(self) -> None:
        res = complete_at("src/c", 5, REGISTRY, read_tree)
        assert res.kind == "path"
        # conductor/ and console/ are dirs (before cli.ts the file), sorted.
        assert [s.label for s in res.suggestions] == ["conductor/", "console/", "cli.ts"]

    def test_rebuilds_the_full_path_and_re_applies_the_at_sigil(self) -> None:
        res = complete_at("@src/con", 8, REGISTRY, read_tree)
        values = [s.value for s in res.suggestions]
        assert "@src/console/" in values
        assert "@src/conductor/" in values

    def test_flags_directory_suggestions_with_is_dir_and_a_trailing_slash(self) -> None:
        res = complete_at("@sr", 3, REGISTRY, read_tree)
        src = next(s for s in res.suggestions if s.label == "src/")
        assert src.is_dir is True
        assert src.value == "@src/"

    def test_returns_none_for_plain_prose_with_no_sigil_or_separator(self) -> None:
        res = complete_at("hello", 5, REGISTRY, read_tree)
        assert res.kind == "none"
        assert len(res.suggestions) == 0

    def test_yields_an_empty_list_for_a_missing_directory_without_raising(self) -> None:
        res = complete_at("nope/x", 6, REGISTRY, read_tree)
        assert res.kind == "path"
        assert len(res.suggestions) == 0


# ---------------------------------------------------------------------------
# 4c. complete — apply_suggestion (pure core, verbatim)
# ---------------------------------------------------------------------------


class TestApplySuggestion:
    def test_splices_a_slash_choice_and_places_the_caret_after_it(self) -> None:
        res = complete_at("/mem", 4, REGISTRY, read_tree)
        pick = next(s for s in res.suggestions if s.label == "/memorize")
        out = apply_suggestion("/mem", res.span, pick)
        assert out.buffer == "/memorize "
        assert out.caret == len("/memorize ")

    def test_replaces_only_the_active_token_preserving_surrounding_text(self) -> None:
        buffer = "attach @sr and go"
        res = complete_at(buffer, 9, REGISTRY, read_tree)  # caret inside "@sr"
        src = next(s for s in res.suggestions if s.label == "src/")
        out = apply_suggestion(buffer, res.span, src)
        assert out.buffer == "attach @src/ and go"
        assert out.caret == len("attach @src/")

    def test_a_directory_value_ends_in_a_slash_so_re_completion_descends(self) -> None:
        res = complete_at("@src/", 5, REGISTRY, read_tree)
        con = next(s for s in res.suggestions if s.label == "console/")
        out = apply_suggestion("@src/", res.span, con)
        assert out.buffer == "@src/console/"
        # Re-running completion at the new caret offers the next level.
        again = complete_at(out.buffer, out.caret, REGISTRY, read_tree)
        assert again.kind == "path"


# ---------------------------------------------------------------------------
# 5. providers — the framework AutocompleteProvider adapters + live dir reader
# ---------------------------------------------------------------------------


class TestDirReader:
    def test_lists_a_real_tree_with_dir_flags(self, project_dir) -> None:
        reader = create_dir_reader(str(project_dir))
        top = {entry.name: entry.is_dir for entry in reader(".")}
        assert top["src"] is True
        assert top["scripts"] is True
        assert top["README.md"] is False
        assert top["package.json"] is False
        nested = {entry.name: entry.is_dir for entry in reader("src")}
        assert nested == {"console": True, "conductor": True, "cli.ts": False}

    def test_every_failure_mode_collapses_to_an_empty_list(self, project_dir) -> None:
        reader = create_dir_reader(str(project_dir))
        assert reader("does-not-exist") == []
        assert reader("README.md") == []  # a file, not a directory

    def test_symlinks_classify_by_their_target(self, project_dir) -> None:
        os.symlink(project_dir / "src", project_dir / "link-to-src")
        os.symlink(project_dir / "gone", project_dir / "dangling")
        reader = create_dir_reader(str(project_dir))
        flags = {entry.name: entry.is_dir for entry in reader(".")}
        assert flags["link-to-src"] is True  # followed to a directory
        assert flags["dangling"] is False  # unresolvable → non-directory


class TestProviders:
    def test_providers_satisfy_the_framework_protocol(self, project_dir) -> None:
        reader = create_dir_reader(str(project_dir))
        for provider in (
            SlashCommandProvider(REGISTRY),
            PathCompletionProvider(reader),
            ConsoleAutocompleteProvider(REGISTRY, reader),
        ):
            assert isinstance(provider, AutocompleteProvider)

    async def test_routes_a_buffer_opening_slash_to_the_registry(self, project_dir) -> None:
        provider = ConsoleAutocompleteProvider(REGISTRY, create_dir_reader(str(project_dir)))
        result = await provider.get_suggestions(["/mem"], 0, 4)
        assert result is not None
        assert result.prefix == "/mem"  # PromptEditor's slash-chain check key
        labels = [item.label for item in result.items]
        assert "/memory" in labels
        assert "/memorize" in labels
        descriptions = [item.description for item in result.items]
        assert "Open the memory system" in descriptions

    async def test_routes_a_mid_prose_slash_to_path_completion(self, project_dir) -> None:
        provider = ConsoleAutocompleteProvider(REGISTRY, create_dir_reader(str(project_dir)))
        result = await provider.get_suggestions(["see src/con"], 0, 11)
        assert result is not None
        assert [item.label for item in result.items] == ["conductor/", "console/"]

    async def test_slash_only_answers_on_the_first_line(self, project_dir) -> None:
        # A "/mem" stem on line 1 is not a command (TS: span.start must be
        # the buffer start); it falls to the path branch, which finds no
        # "mem*" entry in the tree — so nothing is offered.
        provider = ConsoleAutocompleteProvider(REGISTRY, create_dir_reader(str(project_dir)))
        assert await provider.get_suggestions(["hello", "/mem"], 1, 4) is None
        slash_only = SlashCommandProvider(REGISTRY)
        assert await slash_only.get_suggestions(["hello", "/mem"], 1, 4) is None

    async def test_plain_prose_offers_nothing(self, project_dir) -> None:
        provider = ConsoleAutocompleteProvider(REGISTRY, create_dir_reader(str(project_dir)))
        assert await provider.get_suggestions(["hello"], 0, 5) is None

    async def test_path_descent_round_trips_through_apply_completion(self, project_dir) -> None:
        provider = ConsoleAutocompleteProvider(REGISTRY, create_dir_reader(str(project_dir)))
        res = await provider.get_suggestions(["@src/"], 0, 5)
        assert res is not None
        assert [item.label for item in res.items] == ["conductor/", "console/", "cli.ts"]

        chosen = next(item for item in res.items if item.label == "console/")
        applied = provider.apply_completion(["@src/"], 0, 5, chosen, res.prefix)
        assert applied.lines == ["@src/console/"]
        assert applied.cursor_col == len("@src/console/")

        # The trailing slash means re-completion descends one level.
        again = await provider.get_suggestions(applied.lines, 0, applied.cursor_col)
        assert again is not None
        assert [item.label for item in again.items] == ["app.py"]

    async def test_apply_preserves_surrounding_text(self, project_dir) -> None:
        provider = ConsoleAutocompleteProvider(REGISTRY, create_dir_reader(str(project_dir)))
        line = "attach @sr and go"
        res = await provider.get_suggestions([line], 0, 9)  # caret inside "@sr"
        assert res is not None
        src = next(item for item in res.items if item.label == "src/")
        applied = provider.apply_completion([line], 0, 9, src, res.prefix)
        assert applied.lines == ["attach @src/ and go"]
        assert applied.cursor_col == len("attach @src/")

    async def test_prefix_keeps_the_editor_best_match_highlight_working(self, project_dir) -> None:
        # The framework editor highlights the first item whose value starts
        # with the returned prefix — pin that our prefix/value convention
        # feeds it correctly.
        provider = ConsoleAutocompleteProvider(REGISTRY, create_dir_reader(str(project_dir)))
        result = await provider.get_suggestions(["/mem"], 0, 4)
        assert result is not None
        best = EditorCore.get_best_autocomplete_match_index(result.items, result.prefix)
        assert best >= 0
        assert result.items[best].value.startswith("/mem")
