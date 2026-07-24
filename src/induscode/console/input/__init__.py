"""Console input — public barrel for the composer-input modules (M5 wave 1).

Port of TS ``src/console/input`` (``keymap.ts`` / ``complete.ts`` /
``dir-reader.ts`` / ``index.ts``), reshaped around the framework editor per
the port plan (analysis 02 §6):

- **intents** — the :data:`ConsoleVerb` vocabulary (TS verbatim) split into
  the app-level chord→intent :data:`INTENT_TABLE` (the data the wave-3
  ``ConsoleApp`` BINDINGS derive from) and the :data:`EDITOR_DELEGATED` map
  documenting which TS verbs collapsed into the framework
  ``EditorKeybindingsManager``/``EditorCore``. The TS ``readKey``
  classifier itself is not ported — Textual + the framework key decoder do
  that job.
- **chord** — the double-tap latch (:func:`advance_chord`: Esc×2,
  Ctrl+U×2) ported verbatim, plus the Ctrl+C exit window
  (:func:`advance_exit_window`) extracted from the TS surface as a pure
  helper with an injectable clock. The app owns the live latch values and
  the timers.
- **providers** — the slash + ``@``/path completion engine
  (:func:`complete_at` / :func:`apply_suggestion`, pure and verbatim) and
  its framework ``AutocompleteProvider`` adapters
  (:class:`ConsoleAutocompleteProvider` et al.) feeding ``PromptEditor``.
- **dir_reader** — the live ``os.scandir`` binding of the
  :data:`DirReader` seam.

TS ``paste.ts`` is **deleted by design**: the paste vault, the
``‹clip N · K lines›`` markers, the burst debounce, and the
bracketed-paste stripping all collapse into the framework
``EditorCore`` paste markers + Textual's native ``events.Paste``
(pinned in ``tests/console/test_input.py``).
"""

from .chord import (
    CHORD_VERBS,
    CHORD_WINDOW_MS,
    CTRL_C_EXIT_WINDOW_MS,
    ChordLatch,
    ChordOutcome,
    ChordStep,
    ExitAction,
    ExitStep,
    ExitWindow,
    NO_CHORD,
    NO_EXIT_WINDOW,
    advance_chord,
    advance_exit_window,
)
from .dir_reader import DirEntry, DirReader, create_dir_reader
from .intents import (
    CONSOLE_VERBS,
    ConsoleIntent,
    ConsoleVerb,
    EDITOR_DELEGATED,
    INTENT_TABLE,
    NO_INTENT,
)
from .providers import (
    AppliedSuggestion,
    CompletionKind,
    CompletionResult,
    ConsoleAutocompleteProvider,
    PathCompletionProvider,
    SlashCommandProvider,
    Suggestion,
    TokenSpan,
    active_token,
    apply_suggestion,
    complete_at,
    to_autocomplete_item,
)

__all__ = [
    "AppliedSuggestion",
    "CHORD_VERBS",
    "CHORD_WINDOW_MS",
    "CONSOLE_VERBS",
    "CTRL_C_EXIT_WINDOW_MS",
    "ChordLatch",
    "ChordOutcome",
    "ChordStep",
    "CompletionKind",
    "CompletionResult",
    "ConsoleAutocompleteProvider",
    "ConsoleIntent",
    "ConsoleVerb",
    "DirEntry",
    "DirReader",
    "EDITOR_DELEGATED",
    "ExitAction",
    "ExitStep",
    "ExitWindow",
    "INTENT_TABLE",
    "NO_CHORD",
    "NO_EXIT_WINDOW",
    "NO_INTENT",
    "PathCompletionProvider",
    "SlashCommandProvider",
    "Suggestion",
    "TokenSpan",
    "active_token",
    "advance_chord",
    "advance_exit_window",
    "apply_suggestion",
    "complete_at",
    "create_dir_reader",
    "to_autocomplete_item",
]
