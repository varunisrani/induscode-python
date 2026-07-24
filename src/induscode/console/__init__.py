"""Interactive console package (M5) — public barrel.

Port of TS ``src/console`` (``index.ts``, growing wave by wave). The console
is the *product shell* wrapped around the framework's rendering library: the
framework (``indusagi.react_ink``) supplies the message list, streaming
markdown, footer/status strips, and all dialog bodies; the console adds
everything that makes those a coding-agent app.

Landed waves:

- **The contract** (:mod:`.contract`) — the frozen type surface: the
  :class:`ConsoleState` slice (rows/blocks/modal/status/scheme/toggles/busy;
  the composer buffer/caret/history live in the framework editor), the
  :data:`ConsoleEvent` union (TS ``domain:verb`` tags verbatim), the 12-kind
  :data:`ModalKind` machine, the theme vocabulary, and the
  :class:`ConsoleProps` / :class:`OverlayServices` host shapes. The M1 slash
  framework types (:mod:`induscode.console_slash`) are re-exported here so
  console consumers import one surface.
- **The reducer** (:mod:`.reducer`) — the single pure fold over
  :class:`ConsoleState`.
- **The theme engine** (:mod:`.theme`) — four own-authored 9-stop ramps →
  25 semantic tokens → the framework colour-key projection → one
  ``ThemeBundle`` per scheme (painter adapter + Textual Theme + Pygments
  style), assembled once into :data:`THEMES` and resolved through
  :func:`resolve_theme`.
- **Startup gathering** (:mod:`.startup`) — the pure resource/changelog
  survey the banner draws.
- :mod:`.slash_commands` — the transcript and workbench slash command
  groups, written against the M1 :mod:`induscode.console_slash` framework.
- :mod:`.input` — the console input layer: the console-intent vocabulary and
  the chord→intent table the ``ConsoleApp`` BINDINGS derive from, the
  double-tap chord latch + Ctrl+C exit-window helpers, and the slash/
  ``@``-path autocomplete providers feeding the framework ``PromptEditor``
  (TS ``src/console/input``; ``paste.ts`` collapsed into the framework
  ``EditorCore`` paste markers).
- :mod:`.components` — the chrome widgets (``Banner`` / ``Emblem`` /
  ``StatusBar``); :mod:`.overlays` — the awaited ``push_screen_wait`` flows
  behind :func:`~induscode.console.overlays.open_overlay`.
- **The surface** (:mod:`.app`) — :class:`ConsoleApp`, the Textual rewrite
  of TS ``TerminalConsole.tsx``: the conductor signal→reducer projection,
  the redesigned streaming-segment bookkeeping (with
  ``stream_parity_report``), submit routing (``!``/``!!`` → slash → prompt),
  the INTENT_TABLE-derived BINDINGS + chord/exit-window machines, the
  overlay workers, and the exit transcript.
- **The mount** (:mod:`.mount`) — :func:`mount_console`, the single entry
  point a run mode awaits to take over the terminal; the boot repl runner's
  default ``set_console_mount`` seam resolves to it.
"""

from induscode.console_slash import (
    Handled,
    OpenModal,
    Prompt,
    SlashCommand,
    SlashContext,
    SlashOutcome,
    SlashRegistry,
    SlashRun,
    Unknown,
)

from .app import (
    ConductorSignalMessage,
    ConsoleApp,
    count_providers,
    project_snapshot,
    read_branch,
    read_double_escape_action,
)
from .contract import (
    CONSOLE_EVENT_TYPES,
    DEFAULT_SCHEME,
    EMPTY_CONSOLE_STATE,
    MODAL_KINDS,
    NO_MODAL,
    THEME_TOKEN_ROLES,
    BlockAppend,
    BlocksClear,
    BusySet,
    ConductorState,
    ConsoleDispatch,
    ConsoleEvent,
    ConsoleEventType,
    ConsoleHost,
    ConsoleProps,
    ConsoleReducer,
    ConsoleState,
    ConsoleTheme,
    InkThemeAdapter,
    ModalClose,
    ModalKind,
    ModalOpen,
    ModalState,
    OverlayServices,
    RowsAppend,
    RowsPatch,
    RowsSet,
    SchemeSet,
    SessionConductor,
    SessionSignal,
    SessionSnapshot,
    StartOAuthLogin,
    StatusClear,
    StatusMessage,
    StatusSet,
    ThemePalette,
    ThemeScheme,
    ThemeToken,
    ThemeTokens,
    Tick,
    ToggleImages,
    ToggleReasoning,
    ToolExecutionState,
    UiDisplayBlock,
    ViewRow,
    ViewRowKind,
    is_theme_scheme,
    transition_modal,
)
from .mount import mount_console
from .reducer import console_reducer, init_console_state
from .startup import (
    StartupChangelog,
    StartupChangelogMode,
    StartupInputs,
    StartupMap,
    StartupNotice,
    StartupNoticeKind,
    StartupSection,
    gather_changelog,
    gather_startup,
)
from .theme import (
    DAYLIGHT_CB_PALETTE,
    DAYLIGHT_PALETTE,
    MIDNIGHT_CB_PALETTE,
    MIDNIGHT_PALETTE,
    PALETTES,
    SAFFRON_PALETTE,
    THEME_SCHEMES,
    THEMES,
    derive_tokens,
    framework_colors,
    resolve_theme,
    theme_adapter,
    theme_bundle,
)

__all__ = [
    "BlockAppend",
    "BlocksClear",
    "BusySet",
    "CONSOLE_EVENT_TYPES",
    "ConductorSignalMessage",
    "ConductorState",
    "ConsoleApp",
    "ConsoleDispatch",
    "ConsoleEvent",
    "ConsoleEventType",
    "ConsoleHost",
    "ConsoleProps",
    "ConsoleReducer",
    "ConsoleState",
    "ConsoleTheme",
    "DAYLIGHT_CB_PALETTE",
    "DAYLIGHT_PALETTE",
    "DEFAULT_SCHEME",
    "EMPTY_CONSOLE_STATE",
    "Handled",
    "InkThemeAdapter",
    "MIDNIGHT_CB_PALETTE",
    "MIDNIGHT_PALETTE",
    "MODAL_KINDS",
    "ModalClose",
    "ModalKind",
    "ModalOpen",
    "ModalState",
    "NO_MODAL",
    "OpenModal",
    "OverlayServices",
    "PALETTES",
    "Prompt",
    "RowsAppend",
    "RowsPatch",
    "RowsSet",
    "SAFFRON_PALETTE",
    "SchemeSet",
    "SessionConductor",
    "SessionSignal",
    "SessionSnapshot",
    "SlashCommand",
    "SlashContext",
    "SlashOutcome",
    "SlashRegistry",
    "SlashRun",
    "StartOAuthLogin",
    "StartupChangelog",
    "StartupChangelogMode",
    "StartupInputs",
    "StartupMap",
    "StartupNotice",
    "StartupNoticeKind",
    "StartupSection",
    "StatusClear",
    "StatusMessage",
    "StatusSet",
    "THEMES",
    "THEME_SCHEMES",
    "THEME_TOKEN_ROLES",
    "ThemePalette",
    "ThemeScheme",
    "ThemeToken",
    "ThemeTokens",
    "Tick",
    "ToggleImages",
    "ToggleReasoning",
    "ToolExecutionState",
    "UiDisplayBlock",
    "Unknown",
    "ViewRow",
    "ViewRowKind",
    "console_reducer",
    "count_providers",
    "derive_tokens",
    "framework_colors",
    "gather_changelog",
    "gather_startup",
    "init_console_state",
    "is_theme_scheme",
    "mount_console",
    "project_snapshot",
    "read_branch",
    "read_double_escape_action",
    "resolve_theme",
    "theme_adapter",
    "theme_bundle",
    "transition_modal",
]
