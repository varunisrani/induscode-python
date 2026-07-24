"""Theme resolution — assemble the fully-resolved :class:`ConsoleTheme` for
each scheme and expose the picker entry points.

Port of TS ``src/console/theme/resolve.ts``. This is the top of the theme
engine. It runs the pipeline once per scheme at module load:

.. code-block:: text

    palette ──derive_tokens──▶ tokens ──theme_bundle──▶ framework bundle
       └─────────────────────────┴────────────────────────────┘
                            ConsoleTheme

The four assembled themes are frozen into :data:`THEMES`;
:func:`resolve_theme` is the single sanctioned way the surface obtains the
theme for a scheme name. Because the heavy work (adapter + Textual Theme +
Pygments style construction) happens here at the config-load boundary, the
render path only ever reads an already-built :class:`ConsoleTheme` — it never
re-derives colours.

Port delta (locked; analysis 02 §5): each theme carries a full framework
``ThemeBundle``; the M5-wave-2 ``ConsoleApp`` registers every bundle's
Textual Theme at startup so ``scheme:set`` becomes a native
``app.theme = scheme`` live retheme. The Textual dark flag is derived from
the ramp the same way the token math picks its background anchor: a light
``ink`` implies a dark terminal.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final, Mapping

from ..contract import (
    DEFAULT_SCHEME,
    ConsoleTheme,
    ThemePalette,
    ThemeScheme,
    is_theme_scheme,
)
from .adapter import theme_bundle
from .palette import PALETTES
from .tokens import derive_tokens, luminance

__all__ = [
    "THEMES",
    "THEME_SCHEMES",
    "resolve_theme",
]


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def _assemble_theme(scheme: ThemeScheme, palette: ThemePalette) -> ConsoleTheme:
    """Run the full pipeline for one scheme: derive tokens from the ramp,
    build the framework bundle from those tokens, and box everything into a
    :class:`ConsoleTheme`.

    :param scheme: the scheme identity this resolves
    :param palette: the raw ramp the scheme is built from
    """
    tokens = derive_tokens(palette)
    # A light high-contrast ink means a dark terminal — the same anchor logic
    # the diff-background derivation uses.
    bundle = theme_bundle(scheme, tokens, dark=luminance(palette.ink) >= 0.5)
    return ConsoleTheme(
        scheme=scheme,
        palette=palette,
        tokens=tokens,
        adapter=bundle.adapter,
        bundle=bundle,
    )


# ---------------------------------------------------------------------------
# The resolved theme table
# ---------------------------------------------------------------------------

#: The built-in themes, fully resolved and keyed by
#: :data:`~induscode.console.contract.ThemeScheme`.
#:
#: Assembled once at load time from :data:`~.palette.PALETTES`. This is the
#: table the theme picker lists and :func:`resolve_theme` reads; it is the
#: console's complete shipped theme set.
THEMES: Final[Mapping[ThemeScheme, ConsoleTheme]] = MappingProxyType(
    {
        "saffron": _assemble_theme("saffron", PALETTES["saffron"]),
        "midnight": _assemble_theme("midnight", PALETTES["midnight"]),
        "daylight": _assemble_theme("daylight", PALETTES["daylight"]),
        "midnight-cb": _assemble_theme("midnight-cb", PALETTES["midnight-cb"]),
        "daylight-cb": _assemble_theme("daylight-cb", PALETTES["daylight-cb"]),
    }
)


# ---------------------------------------------------------------------------
# The resolver
# ---------------------------------------------------------------------------


def resolve_theme(scheme: str | None = None) -> ConsoleTheme:
    """Resolve a scheme name to its fully-built :class:`ConsoleTheme`.

    The single entry point the surface and the loader use to turn a scheme
    name (from settings, a slash argument, or the
    :data:`~induscode.console.contract.DEFAULT_SCHEME`) into a theme. An
    unrecognised or absent name falls back to the default rather than
    raising, so a corrupt preference never blanks the console.

    :param scheme: a candidate scheme name, possibly invalid or ``None``
    :returns: the resolved theme for that scheme, or the default theme
    """
    if isinstance(scheme, str) and is_theme_scheme(scheme):
        return THEMES[scheme]
    return THEMES[DEFAULT_SCHEME]


#: The schemes the console offers, in picker order.
#:
#: Derived from :data:`THEMES` so adding a scheme to the table adds it to the
#: picker with no second list to update.
THEME_SCHEMES: Final[tuple[ThemeScheme, ...]] = tuple(THEMES.keys())
