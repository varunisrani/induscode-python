"""Theme palettes — the console's own re-derived accent ramps.

Port of TS ``src/console/theme/palette.ts``; the hex values are carried over
VERBATIM. This module owns the four raw
:class:`~induscode.console.contract.ThemePalette` values the console ships
with, one per :data:`~induscode.console.contract.ThemeScheme`. A palette is
the *source* nine-stop ramp a scheme is built from: three accent hues (a cool
primary, a warm secondary, a muted support tertiary), a three-stop neutral
text gradient (ink/body/muted), and the three status hues
(affirm/caution/alarm). Everything the console renders is computed from these
stops by the token derivation step — no module downstream of here writes a
literal hex.

The hex values are an original ramp authored for this console. The cool
primary is a desaturated spring-green/teal, the warm secondary a tangerine
amber, and the support tertiary a soft periwinkle; the neutral gradient is a
cool slate. The ``daylight`` variant re-derives the same roles at higher
saturation / lower luminance so they read on a bright terminal background.
None of these stops reuse an upstream accent — they were picked fresh against
a contrast target for each role.
"""

from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType
from typing import Final, Mapping

from ..contract import ThemePalette, ThemeScheme

__all__ = [
    "DAYLIGHT_CB_PALETTE",
    "DAYLIGHT_PALETTE",
    "MIDNIGHT_CB_PALETTE",
    "MIDNIGHT_PALETTE",
    "PALETTES",
    "SAFFRON_PALETTE",
]


# ---------------------------------------------------------------------------
# The two raw ramps
# ---------------------------------------------------------------------------

#: The dark-terminal ramp.
#:
#: Cool spring-teal primary against a cool-slate neutral gradient, with a warm
#: amber secondary for contrast accents and a soft periwinkle support tone.
MIDNIGHT_PALETTE: Final[ThemePalette] = ThemePalette(
    primary="#3ad6b4",
    secondary="#f0a24b",
    tertiary="#7c9fe8",
    ink="#f4f6fb",
    body="#c3c8d4",
    muted="#7e8696",
    affirm="#46c98a",
    caution="#e8b341",
    alarm="#ef6a6a",
)

#: The light-terminal ramp.
#:
#: The same role assignments re-derived deeper and more saturated so each hue
#: keeps its contrast against a bright background; the neutral gradient
#: inverts to a dark-on-light slate.
DAYLIGHT_PALETTE: Final[ThemePalette] = ThemePalette(
    primary="#0f8f78",
    secondary="#c26a10",
    tertiary="#3a5ec0",
    ink="#1c2230",
    body="#3a4253",
    muted="#6b7382",
    affirm="#1d9d63",
    caution="#a9740a",
    alarm="#c4322f",
)


# ---------------------------------------------------------------------------
# The "IndusCode Saffron" brand ramp (the default)
# ---------------------------------------------------------------------------

#: The "IndusCode Saffron" dark-terminal ramp — the brand scheme (default).
#:
#: The console's signature look: a warm saffron primary (borders, headings, the
#: brand wordmark) against a cream neutral gradient, with a cool teal secondary
#: for the interactive accents (the prompt caret, chips, bullets) — the two hues
#: the IndusCode masthead is built from. The status hues stay warm-leaning so
#: the whole scheme reads as one saffron identity rather than a recoloured
#: midnight. A light cream ``ink`` marks it as a dark-terminal theme.
SAFFRON_PALETTE: Final[ThemePalette] = ThemePalette(
    primary="#f7a23f",
    secondary="#3fd9b8",
    tertiary="#b9a589",
    ink="#fbf2e6",
    body="#f3e9dc",
    muted="#8a7a66",
    affirm="#7fd8a8",
    caution="#e8c172",
    alarm="#e8736b",
)


# ---------------------------------------------------------------------------
# The daltonized (color-blind-friendly) ramps
# ---------------------------------------------------------------------------

#: The dark-terminal color-blind-safe ramp.
#:
#: A clone of :data:`MIDNIGHT_PALETTE` that re-derives the three *status*
#: hues so a red-green color-blind user (deuteran/protan, ~8% of men) can
#: tell success from failure without relying on the red-green axis. Success
#: moves off green onto a vivid blue (``affirm → #4aa3ff``); failure stays
#: red but is deepened to a darker tone (``alarm → #c83232``) so it sits well
#: below the bright blue in lightness, and the amber warning is nudged
#: brighter — so the three status tones separate by *lightness*, not hue
#: alone. The three accent hues and the neutral gradient are carried over
#: unchanged from the base midnight ramp — only the status stops move, so
#: the overall look stays the midnight scheme.
MIDNIGHT_CB_PALETTE: Final[ThemePalette] = replace(
    MIDNIGHT_PALETTE,
    affirm="#4aa3ff",
    caution="#f2c75c",
    alarm="#c83232",
)

#: The light-terminal color-blind-safe ramp.
#:
#: The daylight counterpart of :data:`MIDNIGHT_CB_PALETTE`: clones
#: :data:`DAYLIGHT_PALETTE` and remaps success to a deeper blue tuned for a
#: bright background (``affirm → #1f6fd6``), deepens the red alarm
#: (``alarm → #b02622``) for lightness separation from that blue, and darkens
#: the amber warning so the three status tones stay separable by lightness on
#: a light terminal too.
DAYLIGHT_CB_PALETTE: Final[ThemePalette] = replace(
    DAYLIGHT_PALETTE,
    affirm="#1f6fd6",
    caution="#8a5e00",
    alarm="#b02622",
)

#: The raw ramp for each scheme, keyed by
#: :data:`~induscode.console.contract.ThemeScheme`.
#:
#: The token derivation step reads from this table; the resolver returns the
#: scheme whose palette it expanded.
PALETTES: Final[Mapping[ThemeScheme, ThemePalette]] = MappingProxyType(
    {
        "saffron": SAFFRON_PALETTE,
        "midnight": MIDNIGHT_PALETTE,
        "daylight": DAYLIGHT_PALETTE,
        "midnight-cb": MIDNIGHT_CB_PALETTE,
        "daylight-cb": DAYLIGHT_CB_PALETTE,
    }
)
