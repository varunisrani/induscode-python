"""Console intents — the keystroke-verb vocabulary and the chord→intent table.

Port of the *vocabulary* half of TS ``src/console/input/keymap.ts``. The TS
console classified raw Ink ``(input, key)`` events through a pure ``readKey``
into :class:`ConsoleIntent` verbs; in the Python console most of that
classifier **collapses into the framework**:

- Editor-level verbs (typing, deletion, caret motion, history, submit,
  completion accept) are delegated to
  :class:`indusagi.tui.keybindings.EditorKeybindingsManager` +
  :class:`indusagi.tui.editor.EditorCore`, driven by the framework
  ``PromptEditor`` widget. :data:`EDITOR_DELEGATED` documents the exact
  verb → ``EditorAction`` mapping, as data, so the delegation is pinned by
  tests rather than prose.
- App-level verbs survive as :data:`INTENT_TABLE` — a chord → intent map in
  the framework's ``KeyId`` vocabulary (``indusagi.tui.keys``). The wave-3
  ``ConsoleApp`` derives its Textual ``BINDINGS``/``action_*`` methods from
  this table; the table itself stays pure data so the chord→verb matrix is
  unit-tested without mounting Textual.

The verb strings are the TS union **verbatim** (they are user-visible in
``/keys`` and stay byte-identical); the chord spellings move from Ink's flag
bag to ``KeyId`` strings (``ctrl+r``, ``shift+tab``, ``alt+up``, ...), which
is the re-pinning analysis 02 risk-5 calls for.

Ink-specific quirks the framework dissolves (deliberately NOT ported):

- the macOS Backspace-as-``key.delete`` fold and the raw DEL/BS control
  bytes — ``indusagi.tui.keys`` already maps ``\\x7f``/``\\x08`` to
  ``backspace``, so ``edit:erasePrev`` needs no quirk table;
- the printable-vs-control-byte filter (``isPrintable``) — Textual's
  ``events.Key.is_printable`` plays that role inside ``PromptEditor``;
- bracketed-paste delimiter stripping and the paste burst — Textual delivers
  one assembled ``events.Paste`` (see ``tests/console/test_input.py`` §3).
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Mapping, TypeAlias

__all__ = [
    "CONSOLE_VERBS",
    "ConsoleIntent",
    "ConsoleVerb",
    "EDITOR_DELEGATED",
    "INTENT_TABLE",
    "NO_INTENT",
]


# ---------------------------------------------------------------------------
# Console verb vocabulary (TS ``ConsoleVerb`` — verbatim)
# ---------------------------------------------------------------------------

#: The console's own keystroke-intent verbs. Deliberately *not* a mirror of
#: any upstream keybinding enum: each verb names what the console does,
#: grouped by concern (editing / caret / session control / model / queue /
#: input sources / overlays / view toggles / inert). Strings are the TS
#: union verbatim.
ConsoleVerb: TypeAlias = Literal[
    # Editing
    "text:type",
    "text:newline",
    "edit:erasePrev",
    "edit:eraseNext",
    "edit:clearLine",
    # Caret / navigation
    "nav:left",
    "nav:right",
    "nav:home",
    "nav:end",
    "nav:up",
    "nav:down",
    # Session control
    "flow:submit",
    "flow:dismiss",
    "flow:accept",
    "flow:interrupt",
    "flow:suspend",
    "flow:cycleModel",
    # Model / reasoning
    "model:cycleThinking",
    # Queue
    "queue:dequeue",
    # Input sources
    "input:pasteImage",
    "input:externalEditor",
    # Overlays
    "overlay:open",
    # View toggles
    "view:expandTools",
    "view:toggleReasoning",
    # Inert
    "none",
]

#: Runtime mirror of the :data:`ConsoleVerb` union, in declaration order —
#: the coverage anchor for the union test (exhaustiveness via tests, not
#: types; cross-cutting rule 1).
CONSOLE_VERBS: tuple[str, ...] = (
    "text:type",
    "text:newline",
    "edit:erasePrev",
    "edit:eraseNext",
    "edit:clearLine",
    "nav:left",
    "nav:right",
    "nav:home",
    "nav:end",
    "nav:up",
    "nav:down",
    "flow:submit",
    "flow:dismiss",
    "flow:accept",
    "flow:interrupt",
    "flow:suspend",
    "flow:cycleModel",
    "model:cycleThinking",
    "queue:dequeue",
    "input:pasteImage",
    "input:externalEditor",
    "overlay:open",
    "view:expandTools",
    "view:toggleReasoning",
    "none",
)


@dataclass(frozen=True, slots=True)
class ConsoleIntent:
    """A classified keystroke: a :data:`ConsoleVerb` plus the small payload a
    verb may carry — the literal text for a ``text:type`` insert, or the
    target overlay for an ``overlay:open``. Every other verb is
    self-contained, so both payload fields default to ``None`` and are
    present only on their owning verb.
    """

    # What the keystroke means to the console.
    verb: ConsoleVerb
    # The literal text to splice, present only for ``text:type``.
    text: str | None = None
    # The overlay to raise (a console ``ModalKind`` literal; the full union
    # lands with the wave-2 console contract), present only for
    # ``overlay:open``.
    overlay: str | None = None


#: The inert intent — a keystroke the console ignores.
NO_INTENT = ConsoleIntent(verb="none")


# ---------------------------------------------------------------------------
# The intent table (app-level chords → intents, as data)
# ---------------------------------------------------------------------------

#: Key chord → :class:`ConsoleIntent`, in the framework ``KeyId`` spelling.
#:
#: This is the surviving app-level slice of the TS ``readKey`` matrix; the
#: wave-3 ``ConsoleApp`` derives its Textual ``BINDINGS`` from these rows.
#: Editor-level chords are absent by design — they are resolved inside the
#: framework ``PromptEditor`` (see :data:`EDITOR_DELEGATED`) and never reach
#: the app while the composer has focus.
#:
#: Two rows are deliberately dual-role:
#:
#: - ``escape`` → ``flow:dismiss``: while the autocomplete popup is open the
#:   editor consumes Escape as ``selectCancel``; otherwise it bubbles to the
#:   app, which dismisses an overlay / aborts a busy turn / feeds the
#:   double-Esc chord latch (:func:`induscode.console.input.chord.advance_chord`).
#: - ``ctrl+u`` → ``edit:clearLine``: the *editing* effect is the framework's
#:   ``deleteToLineStart`` (readline unix-line-discard, editor-consumed);
#:   the app additionally observes the chord on an already-empty buffer to
#:   arm the ``clear×2`` exit latch, exactly like the TS console.
INTENT_TABLE: Mapping[str, ConsoleIntent] = MappingProxyType(
    {
        # Session control.
        "ctrl+c": ConsoleIntent(verb="flow:interrupt"),
        "ctrl+z": ConsoleIntent(verb="flow:suspend"),
        # Rotate the active model forward in scope (two chords, one verb —
        # the TS table maps both ctrl+n and ctrl+p to the same rotation).
        "ctrl+n": ConsoleIntent(verb="flow:cycleModel"),
        "ctrl+p": ConsoleIntent(verb="flow:cycleModel"),
        # Reasoning ladder + view toggles.
        "shift+tab": ConsoleIntent(verb="model:cycleThinking"),
        "ctrl+t": ConsoleIntent(verb="view:toggleReasoning"),
        # The per-scope model picker is reached deliberately via
        # /scoped-models, so this chord is free to toggle full tool-output
        # rendering instead.
        "ctrl+o": ConsoleIntent(verb="view:expandTools"),
        # Input sources.
        "ctrl+v": ConsoleIntent(verb="input:pasteImage"),
        # The settings overlay is reached via /settings; this chord hands the
        # composer buffer off to the user's external editor instead.
        "ctrl+g": ConsoleIntent(verb="input:externalEditor"),
        # Overlays raised directly from a control chord, without typing a
        # slash command.
        "ctrl+r": ConsoleIntent(verb="overlay:open", overlay="sessions"),
        "ctrl+l": ConsoleIntent(verb="overlay:open", overlay="models"),
        # Queue: pull the newest queued input back into the composer.
        "alt+up": ConsoleIntent(verb="queue:dequeue"),
        # Dual-role rows (see the table doc above).
        "escape": ConsoleIntent(verb="flow:dismiss"),
        "ctrl+u": ConsoleIntent(verb="edit:clearLine"),
    }
)


# ---------------------------------------------------------------------------
# Editor delegation (which TS verbs collapsed into the framework)
# ---------------------------------------------------------------------------

#: TS ``readKey`` verb → the framework ``EditorAction`` name(s) that absorb
#: it (resolved by ``EditorKeybindingsManager``; dispatched by
#: ``PromptEditor`` / ``EditorCore``). Expressed as data so the coverage
#: test pins that every verb in :data:`CONSOLE_VERBS` is either an app
#: intent, editor-delegated, or the inert ``none``.
#:
#: Notes on the non-obvious rows:
#:
#: - ``text:type`` has no named action — it is ``PromptEditor``'s printable-
#:   character path (``EditorCore.insert_character``), which also absorbs the
#:   TS ``isPrintable`` control-byte filter.
#: - ``text:newline``: the bound chord is ``shift+enter``; the widget also
#:   keeps the TS fallbacks (raw ``ctrl+j`` / ``alt+enter`` / a trailing
#:   ``\\`` before Enter) for terminals without an extended protocol.
#: - ``edit:erasePrev``: the framework key decoder folds ``\\x7f``/``\\x08``
#:   into ``backspace``, so the TS macOS quirk table dies here.
#: - ``edit:eraseNext`` had no chord in the TS matrix (the verb existed in
#:   the vocabulary only); the framework gives it ``delete`` natively.
#: - ``nav:home``/``nav:end``: the TS console collapsed PageUp/PageDown onto
#:   buffer start/end; the framework editor gives PageUp/PageDown true
#:   visual-page motion (``pageUp``/``pageDown`` actions) — a deliberate,
#:   documented divergence (the richer behavior supersedes the collapse).
#: - ``nav:up``/``nav:down`` are history-aware in ``EditorCore`` and double
#:   as ``selectUp``/``selectDown`` while the completion popup is open.
#: - ``flow:submit`` doubles as ``selectConfirm`` in the popup; ``flow:accept``
#:   is the popup/Tab completion accept (``tab``); ``flow:dismiss`` is
#:   editor-consumed only while the popup is open (``selectCancel``).
EDITOR_DELEGATED: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "text:type": (),
        "text:newline": ("newLine",),
        "edit:erasePrev": ("deleteCharBackward",),
        "edit:eraseNext": ("deleteCharForward",),
        "edit:clearLine": ("deleteToLineStart",),
        "nav:left": ("cursorLeft",),
        "nav:right": ("cursorRight",),
        "nav:home": ("cursorLineStart", "pageUp"),
        "nav:end": ("cursorLineEnd", "pageDown"),
        "nav:up": ("cursorUp", "selectUp"),
        "nav:down": ("cursorDown", "selectDown"),
        "flow:submit": ("submit", "selectConfirm"),
        "flow:accept": ("tab",),
        "flow:dismiss": ("selectCancel",),
    }
)
