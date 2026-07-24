"""Welcome-card content & per-session variation — the pure data behind the
"IndusCode Saffron" startup card (the boxed masthead the :class:`Banner` draws
in its loud mode).

Port of TS ``src/console/components/welcome.ts``. This module holds *no*
Textual or Rich: it is the render-agnostic source of the card's rotating
mascot, the rotating "getting started" tip, the static "what's new" notes, and
the small block-art robot mascot geometry. The banner reads these and paints
them through the theme adapter; the geometry is returned as tone-tagged
:class:`MascotSegment`\\ s so the banner maps a tone → a colour role without
re-deriving the layout.

Per-session freshness ("every new session the welcome looks a little
different") is a *pure* selection: :func:`pick_welcome_variant` maps an integer
seed onto one mascot + one tip deterministically, so a test pins an exact
variant while the live surface seeds it once at mount from
:func:`random_welcome_seed`. Nothing here reads a clock or mutates state — same
seed in, same variant out.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "MASCOTS",
    "MascotFace",
    "MascotSegment",
    "MascotTone",
    "TIPS",
    "WHATS_NEW",
    "WelcomeVariant",
    "mascot_rows",
    "pick_welcome_variant",
    "random_welcome_seed",
]


# ---------------------------------------------------------------------------
# Mascot
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MascotFace:
    """One robot-mascot face: the two eye glyphs and the three-cell mouth.

    The face is drawn into a fixed nine-cell-wide rounded head (see
    :func:`mascot_rows`); only the eyes and mouth change between variants, so a
    face is just those glyphs plus a human-readable key for tests/logs. Each
    eye is exactly one display cell and the mouth exactly three so every face
    packs into the same head outline without shifting the columns.
    """

    # Stable identifier for the expression (for tests and selection logs).
    key: str
    # The left/right eye glyphs (one display cell each).
    eyes: tuple[str, str]
    # The three-cell mouth glyph row.
    mouth: str


#: The rotating mascot expressions, in selection order.
#:
#: Each is the same rounded saffron head with dark eyes and a teal mouth — the
#: expression is the only thing that changes session to session.
MASCOTS: Final[tuple[MascotFace, ...]] = (
    MascotFace(key="focus", eyes=("●", "●"), mouth="───"),
    MascotFace(key="happy", eyes=("^", "^"), mouth="◡◡◡"),
    MascotFace(key="chill", eyes=("•", "•"), mouth=" ◡ "),
    MascotFace(key="spark", eyes=("✦", "✦"), mouth="oOo"),
    MascotFace(key="wink", eyes=("•", "-"), mouth="◡◡◡"),
    MascotFace(key="robo", eyes=("◢", "◣"), mouth="═══"),
)

#: A drawn cell's colour intent, mapped to a theme role by the banner.
MascotTone = Literal["head", "eye", "mouth", "feet"]


@dataclass(frozen=True, slots=True)
class MascotSegment:
    """One painted span of a mascot row: literal text plus its colour intent."""

    # The literal glyphs to draw.
    text: str
    # Which colour role the banner paints this span in.
    tone: MascotTone


def mascot_rows(face: MascotFace) -> tuple[tuple[MascotSegment, ...], ...]:
    """Lay a :class:`MascotFace` out into its drawable rows.

    Returns one tuple of :class:`MascotSegment`\\ s per terminal row of the
    mascot — a five-row rounded head (top, eyes, mouth, base, feet). The head
    outline is the ``head`` tone, the eyes the ``eye`` tone, the mouth the
    ``mouth`` tone, and the feet the ``feet`` tone; the banner resolves each
    tone to a concrete colour. Every row is the same nine-cell width (the feet
    row is centred under it), so the column stays rectangular whichever
    expression is chosen.

    :param face: the expression to lay out
    """

    def head(text: str) -> MascotSegment:
        return MascotSegment(text=text, tone="head")

    return (
        (head("╭───────╮"),),
        (
            head("│ "),
            MascotSegment(text=face.eyes[0], tone="eye"),
            head("   "),
            MascotSegment(text=face.eyes[1], tone="eye"),
            head(" │"),
        ),
        (head("│  "), MascotSegment(text=face.mouth, tone="mouth"), head("  │")),
        (head("╰─┬───┬─╯"),),
        (MascotSegment(text="  ╹   ╹", tone="feet"),),
    )


# ---------------------------------------------------------------------------
# Copy
# ---------------------------------------------------------------------------


#: The rotating "Tips for getting started" lines.
#:
#: One is shown per session (chosen by :func:`pick_welcome_variant`); the pool
#: is ordinary onboarding guidance so a returning user sees a different nudge
#: each launch rather than the same line forever.
TIPS: Final[tuple[str, ...]] = (
    "Run /init to create a CLAUDE.md file with instructions for IndusCode",
    'Ask in plain English — try "fix the failing tests" or "explain src/agent.ts"',
    "Shift+Tab cycles permission modes: auto → plan → accept-edits",
    "Type @ to attach a file, or paste an image straight into the prompt",
    "Run /status to check your model, account, and connectivity",
    "Use /skills to discover specialized helpers for the task at hand",
)


#: The static "What's new" notes shown in the card's right column.
#:
#: These are stable per release (the banner can override them from a live
#: changelog); they describe the most recent user-facing changes.
WHATS_NEW: Final[tuple[str, ...]] = (
    "Added /rewind support for resuming a conversation from before /clear was run",
    "Fixed scroll jumping to the bottom while you read earlier output mid-stream",
    "Stopped background agents stay stopped — no more resurrecting from the tasks panel",
)


# ---------------------------------------------------------------------------
# Variant selection
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class WelcomeVariant:
    """The chosen per-session presentation: one mascot face and one tip line."""

    # The mascot expression to draw this session.
    mascot: MascotFace
    # The "getting started" tip to show this session.
    tip: str


def _wrap_index(seed: int, length: int) -> int:
    """Map any integer (incl. negative) onto a valid index of a length-``length``
    list.

    Uses the ``((n % len) + len) % len`` idiom so a negative seed lands on a
    valid index rather than a negative one — total over the whole integer
    domain.
    """
    if length <= 0:
        return 0
    n = int(seed)
    return ((n % length) + length) % length


def pick_welcome_variant(seed: int) -> WelcomeVariant:
    """Pick the welcome card's mascot + tip for a session seed.

    Pure and total: the same seed always yields the same variant, and any
    integer (including a negative one) lands on a valid mascot and tip. The
    mascot and the tip are advanced by different strides of the seed so they do
    not move in lock-step — two nearby seeds vary both independently.

    :param seed: the per-session seed (e.g. from :func:`random_welcome_seed`)
    """
    mascot = MASCOTS[_wrap_index(seed, len(MASCOTS))]
    # Offset the tip's stride so it does not track the mascot index one-to-one.
    tip = TIPS[_wrap_index(_trunc_div(int(seed), len(MASCOTS)), len(TIPS))]
    return WelcomeVariant(mascot=mascot, tip=tip)


def _trunc_div(numerator: int, denominator: int) -> int:
    """Truncating integer division (toward zero), matching JS ``Math.trunc(a /
    b)``.

    Python's ``//`` floors toward negative infinity, so a plain ``seed //
    len`` would diverge from the TS source for negative seeds; this truncates
    toward zero to keep the tip stride identical to the reference build.
    """
    quotient = abs(numerator) // abs(denominator)
    return -quotient if (numerator < 0) != (denominator < 0) else quotient


def random_welcome_seed() -> int:
    """Mint a fresh seed for the current session.

    Impure by design (it reads the RNG), so the live surface calls it *once* at
    mount and threads the result into the otherwise-pure banner. Tests never
    call this — they pass a fixed seed to :func:`pick_welcome_variant` instead.
    """
    return random.randint(0, 999_999_999)
