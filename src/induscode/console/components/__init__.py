"""Console chrome widgets (M5 wave 2) — the masthead and bottom strip.

Port of TS ``src/console/components`` (minus the root surface, which lands
with the wave-3 ``ConsoleApp``). Everything here is purely presentational:
Static/container widgets rendering prebuilt Rich ``Text`` through the
framework :class:`~indusagi.react_ink.ThemeAdapter`, plus the pure
colour-sweep / welcome-line maths they share with the tests.

- :mod:`.banner` — :class:`Banner`, the masthead: block-figlet "INDUS CODE"
  wordmark beside the two-tone emblem, brand/version + welcome lines, the
  bordered Session and Startup Map panels, the changelog block (rendered via
  the framework's ``build_changelog_text``), quiet/compact condensed modes,
  and the optional *frozen* colour-sweep (static gradient — no animation
  loop, reduced-motion safe by construction).
- :mod:`.emblem` — :class:`Emblem`, the two-tone block monogram (box-quadrant
  fill/shadow rows; ``chalk.hex`` spans become ``rich.style.Style`` colours).
- :mod:`.banner_sweep` — the pure helpers: :func:`welcome_line` and the
  :func:`row_gradient` hex-lerp, ported verbatim.
- :mod:`.status_bar` — :class:`StatusBar`, the thin Vertical composing the
  framework ``StatusLine`` + ``Footer`` strips.

Deleted on port — ``Composer.tsx`` (analysis 02 §7): the TS prompt row with
its software caret and inline suggestion window is NOT ported. The framework
``PromptEditor`` (with the console's ``input`` autocomplete providers feeding
its suggestion overlay) replaces the whole file; the wave-3 ``ConsoleApp``
wires it. Nothing in this package renders an input row.
"""

from .agents_view import (
    AgentsView,
    build_agents_view_text,
    initial_selection_index,
)
from .background_agents import (
    MAX_VISIBLE_RUNS,
    NAME_WIDTH,
    OBJECTIVE_WIDTH,
    AgentRun,
    AgentRunStatus,
    BackgroundAgents,
    derive_agent_runs,
)
from .banner import (
    BRAND,
    WORDMARK_ROWS,
    Banner,
    build_banner_text,
    emblem_sweep_colors,
    wordmark_lines,
)
from .banner_sweep import row_gradient, welcome_line
from .emblem import (
    EMBLEM_HEIGHT,
    Emblem,
    build_emblem_text,
    emblem_row_texts,
    paint_hex,
)
from .status_bar import StatusBar
from .working_indicator import (
    SPINNER_FRAMES,
    WORKING_WORDS,
    WorkingIndicator,
    build_working_text,
    phase_label,
    pick_word,
)
from .welcome import (
    MASCOTS,
    TIPS,
    WHATS_NEW,
    MascotFace,
    MascotSegment,
    MascotTone,
    WelcomeVariant,
    mascot_rows,
    pick_welcome_variant,
    random_welcome_seed,
)

__all__ = [
    "AgentRun",
    "AgentRunStatus",
    "AgentsView",
    "BRAND",
    "BackgroundAgents",
    "Banner",
    "EMBLEM_HEIGHT",
    "Emblem",
    "MASCOTS",
    "MAX_VISIBLE_RUNS",
    "MascotFace",
    "MascotSegment",
    "MascotTone",
    "NAME_WIDTH",
    "OBJECTIVE_WIDTH",
    "SPINNER_FRAMES",
    "StatusBar",
    "TIPS",
    "WHATS_NEW",
    "WORDMARK_ROWS",
    "WORKING_WORDS",
    "WelcomeVariant",
    "WorkingIndicator",
    "build_agents_view_text",
    "build_banner_text",
    "build_emblem_text",
    "build_working_text",
    "derive_agent_runs",
    "emblem_row_texts",
    "emblem_sweep_colors",
    "initial_selection_index",
    "mascot_rows",
    "paint_hex",
    "phase_label",
    "pick_welcome_variant",
    "pick_word",
    "random_welcome_seed",
    "row_gradient",
    "welcome_line",
    "wordmark_lines",
]
