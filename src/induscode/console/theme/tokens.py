"""Token derivation — expand a raw :class:`ThemePalette` into the semantic
:class:`ThemeTokens` the console actually renders against.

Port of TS ``src/console/theme/tokens.ts``; the hex math (parse / format /
blend / luminance / anchor) is carried over exactly, including JS
``Math.round`` semantics for channel rounding.

The console body never names a hex or a palette stop; it names a *role*
(``signal``, ``frame``, ``body_text``, ``alarm``, …). This module is the one
place the thirteen roles are bound to ramp stops. The mapping is pure and
total: every field of :class:`ThemeTokens` is assigned exactly once from a
:class:`ThemePalette` field, so a ramp that is missing a stop fails at
construction rather than producing an undefined colour at render time.

Role → stop assignments (identical structure for both schemes; the schemes
differ only in the underlying ramp):

- ``signal``         ← ``primary``    (the dominant accent: focus, selection)
- ``frame``          ← ``tertiary``   (default structural border lines)
- ``quiet_frame``    ← ``muted``      (de-emphasised separators)
- ``prompt_surface`` ← ``secondary``  (the composer's active tint)
- ``card_accent``    ← ``secondary``  (row gutters and headers)
- ``body_text``      ← ``body``       (default answer foreground)
- ``muted_text``     ← ``muted``      (timestamps, hints, metadata)
- ``ink_text``       ← ``ink``        (high-contrast text on an accent)
- ``notice``         ← ``tertiary``   (informational tone)
- ``affirm``         ← ``affirm``     (success tone)
- ``caution``        ← ``caution``    (warning tone)
- ``alarm``          ← ``alarm``      (error/fault tone)
- ``pending``        ← ``primary``    (busy/in-flight tone)

Rich-render roles (markdown / diff / syntax highlighting) are derived from
the same nine stops so the styled-transcript / colored-diff / fenced-code
surfaces recolour with the scheme and need no extra palette stop:

- ``code_inline``       ← ``primary``                    (inline code accent)
- ``heading``           ← ``primary``                    (heading accent)
- ``blockquote_bar``    ← ``muted``                      (dim quote bar)
- ``diff_added_bg``     ← ``affirm`` blended to anchor   (added-line tint)
- ``diff_removed_bg``   ← ``alarm``  blended to anchor   (removed-line tint)
- ``diff_added_text``   ← ``affirm``                     (added fg / ``+``)
- ``diff_removed_text`` ← ``alarm``                      (removed fg / ``-``)
- ``syn_keyword``       ← ``primary``                    (keywords)
- ``syn_string``        ← ``affirm``                     (strings)
- ``syn_number``        ← ``caution``                    (numbers)
- ``syn_comment``       ← ``muted``                      (comments)
- ``syn_type``          ← ``tertiary``                   (types / classes)

Deriving the two diff backgrounds (rather than adding raw stops) keeps the
:class:`ThemePalette` a flat nine-stop ramp while guaranteeing every scheme —
including the color-blind variants — gets a legible ``+``/``-`` tint that
tracks its own success/alarm hue.
"""

from __future__ import annotations

import math

from ..contract import ThemePalette, ThemeTokens

__all__ = [
    "derive_tokens",
    "luminance",
]


# ---------------------------------------------------------------------------
# Hex helpers — derive the diff-background tints
# ---------------------------------------------------------------------------


def _parse_hex(hex_color: str) -> tuple[int, int, int]:
    """Parse a ``#rrggbb`` (or ``#rgb``) string into an ``(r, g, b)`` triple
    (0–255)."""
    h = hex_color.strip()
    if h.startswith("#"):
        h = h[1:]
    if len(h) == 3:
        h = "".join(c + c for c in h)
    try:
        n = int(h[:6].ljust(6, "0"), 16)
    except ValueError:
        # TS Number.parseInt yields NaN here; the bit-shifts then read 0.
        n = 0
    return ((n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF)


def _js_round(value: float) -> int:
    """JS ``Math.round`` — half-up toward +infinity (Python ``round`` banks)."""
    return math.floor(value + 0.5)


def _to_hex(rgb: tuple[float, float, float]) -> str:
    """Format an ``(r, g, b)`` triple back into a ``#rrggbb`` string."""
    r, g, b = rgb
    clamped = (max(0, min(255, _js_round(v))) for v in (r, g, b))
    return "#" + "".join(f"{v:02x}" for v in clamped)


def _mix_hex(a: str, b: str, t: float) -> str:
    """Linearly blend two hex colours; ``t`` is the weight of ``b`` (0 → ``a``,
    1 → ``b``). Used to pull a saturated status hue toward a neutral anchor so
    the resulting diff-line tint is dark/quiet enough for content to read on
    top of it."""
    ar, ag, ab = _parse_hex(a)
    br, bg, bb = _parse_hex(b)
    return _to_hex(
        (
            ar + (br - ar) * t,
            ag + (bg - ag) * t,
            ab + (bb - ab) * t,
        )
    )


def _diff_background(hue: str, anchor: str) -> str:
    """Derive a diff-line background tint from a status hue by blending it
    heavily (78%) toward the scheme's implied terminal background. We keep
    ~22% of the hue so the tint is recognisably green/red (or blue/red on the
    CB schemes) without overpowering the foreground text painted on top."""
    return _mix_hex(hue, anchor, 0.78)


def luminance(hex_color: str) -> float:
    """Relative luminance (0 dark → 1 light) of a hex colour, for anchor
    choice (and the resolver's Textual dark-flag derivation)."""
    r, g, b = _parse_hex(hex_color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def _background_anchor(palette: ThemePalette) -> str:
    """The neutral a diff tint should be pulled toward — the scheme's implied
    terminal background. A scheme whose high-contrast ``ink`` is light (a
    dark terminal) implies a near-black background, so we blend the status
    hue toward black; a scheme with dark ``ink`` (a light terminal) blends
    toward white. This keeps the added/removed tints quiet enough for the
    diff content painted on top to stay legible in either scheme family."""
    return "#000000" if luminance(palette.ink) >= 0.5 else "#ffffff"


# ---------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------


def derive_tokens(palette: ThemePalette) -> ThemeTokens:
    """Map a raw accent ramp onto the closed semantic token set.

    Pure and deterministic: the same palette always yields the same tokens,
    and the returned object is a fresh frozen value the resolver can cache.
    The role assignments are shared by both schemes — only the ramp handed in
    differs.

    :param palette: the raw nine-stop ramp for a scheme
    :returns: the full semantic token map (status + rich-render roles)
    """
    anchor = _background_anchor(palette)
    return ThemeTokens(
        signal=palette.primary,
        frame=palette.tertiary,
        quiet_frame=palette.muted,
        prompt_surface=palette.secondary,
        card_accent=palette.secondary,
        body_text=palette.body,
        muted_text=palette.muted,
        ink_text=palette.ink,
        notice=palette.tertiary,
        affirm=palette.affirm,
        caution=palette.caution,
        alarm=palette.alarm,
        pending=palette.primary,
        # Rich-render roles — derived from the same nine stops.
        code_inline=palette.primary,
        heading=palette.primary,
        blockquote_bar=palette.muted,
        diff_added_bg=_diff_background(palette.affirm, anchor),
        diff_removed_bg=_diff_background(palette.alarm, anchor),
        diff_added_text=palette.affirm,
        diff_removed_text=palette.alarm,
        syn_keyword=palette.primary,
        syn_string=palette.affirm,
        syn_number=palette.caution,
        syn_comment=palette.muted,
        syn_type=palette.tertiary,
    )
