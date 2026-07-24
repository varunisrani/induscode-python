"""Console theme engine — public barrel.

Port of TS ``src/console/theme/index.ts``. The theme engine turns the
console's own re-derived accent ramps into the framework theme projection
every component renders against. The pipeline is: a raw
:class:`~induscode.console.contract.ThemePalette` (this package's own hex
ramps) → semantic :class:`~induscode.console.contract.ThemeTokens` via
:func:`derive_tokens` → a framework :class:`~indusagi.react_ink.ThemeBundle`
(painter adapter + Textual Theme + Pygments style) via :func:`theme_bundle` →
a fully resolved :class:`~induscode.console.contract.ConsoleTheme`. The four
built-in schemes are assembled once into :data:`THEMES` and obtained through
:func:`resolve_theme`.

Consumers import from ``induscode.console.theme`` (or the ``induscode.console``
barrel) and never reach into the individual palette/tokens/adapter/resolve
modules.
"""

from .adapter import framework_colors, theme_adapter, theme_bundle
from .palette import (
    DAYLIGHT_CB_PALETTE,
    DAYLIGHT_PALETTE,
    MIDNIGHT_CB_PALETTE,
    MIDNIGHT_PALETTE,
    PALETTES,
    SAFFRON_PALETTE,
)
from .resolve import THEME_SCHEMES, THEMES, resolve_theme
from .tokens import derive_tokens, luminance

__all__ = [
    "DAYLIGHT_CB_PALETTE",
    "DAYLIGHT_PALETTE",
    "MIDNIGHT_CB_PALETTE",
    "MIDNIGHT_PALETTE",
    "PALETTES",
    "SAFFRON_PALETTE",
    "THEMES",
    "THEME_SCHEMES",
    "derive_tokens",
    "framework_colors",
    "luminance",
    "resolve_theme",
    "theme_adapter",
    "theme_bundle",
]
