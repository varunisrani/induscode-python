"""Theme engine — pure behavioural tests (TS ``theme/theme.test.ts``, all
cases, plus the theme block of ``console.test.ts``).

Five concerns, all exercised without mounting Textual:

1. The ramps are valid six-digit hex and structurally complete.
2. Token derivation is total and binds every semantic role to a ramp stop.
3. The framework-key projection covers every key the shipped react-ink
   components request, sourced from the right token role.
4. The resolver returns the right theme per scheme and falls back to the
   default for any unrecognised / missing name, and the assembled
   ``ConsoleTheme`` carries a live framework adapter (the TS chalk-wraps
   assertion becomes a Rich-Text-contains assertion) **and** — Python
   boundary delta — a full ``ThemeBundle`` (Textual Theme + Pygments style).
5. The daltonized schemes separate success/failure off the red-green axis
   and by lightness.

Clean-room guard: an explicit assertion that no produced hex collides with a
known upstream accent, enforced across both base ramps and the derived
tokens of all four schemes.
"""

from __future__ import annotations

import re

from pygments.style import Style as PygmentsStyle
from textual.theme import Theme

from induscode.console import (
    DAYLIGHT_CB_PALETTE,
    DAYLIGHT_PALETTE,
    DEFAULT_SCHEME,
    MIDNIGHT_CB_PALETTE,
    MIDNIGHT_PALETTE,
    PALETTES,
    SAFFRON_PALETTE,
    THEME_SCHEMES,
    THEMES,
    ThemePalette,
    derive_tokens,
    framework_colors,
    resolve_theme,
    theme_adapter,
)

# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

HEX = re.compile(r"^#[0-9a-f]{6}$")

PALETTE_STOPS: tuple[str, ...] = (
    "primary",
    "secondary",
    "tertiary",
    "ink",
    "body",
    "muted",
    "affirm",
    "caution",
    "alarm",
)

TOKEN_ROLES: tuple[str, ...] = (
    "signal",
    "frame",
    "quiet_frame",
    "prompt_surface",
    "card_accent",
    "body_text",
    "muted_text",
    "ink_text",
    "notice",
    "affirm",
    "caution",
    "alarm",
    "pending",
)

#: Accents that must never reappear (re-derivation guard).
FORBIDDEN_HEXES = ("#00d7ff", "#5f87ff", "#8abeb7")


def all_hex_values() -> list[str]:
    out: list[str] = []
    for palette in (MIDNIGHT_PALETTE, DAYLIGHT_PALETTE):
        for stop in PALETTE_STOPS:
            out.append(getattr(palette, stop).lower())
    for scheme in THEME_SCHEMES:
        tokens = THEMES[scheme].tokens
        for role in TOKEN_ROLES:
            out.append(getattr(tokens, role).lower())
    return out


# ---------------------------------------------------------------------------
# ramps
# ---------------------------------------------------------------------------


class TestPalettes:
    def test_define_every_stop_as_a_six_digit_hex(self) -> None:
        for palette in (MIDNIGHT_PALETTE, DAYLIGHT_PALETTE):
            for stop in PALETTE_STOPS:
                assert HEX.match(getattr(palette, stop))

    def test_expose_both_schemes_through_the_palettes_table(self) -> None:
        assert PALETTES["midnight"] is MIDNIGHT_PALETTE
        assert PALETTES["daylight"] is DAYLIGHT_PALETTE

    def test_differ_between_the_two_schemes(self) -> None:
        # Light is its own re-derivation.
        for stop in PALETTE_STOPS:
            assert getattr(MIDNIGHT_PALETTE, stop) != getattr(DAYLIGHT_PALETTE, stop)


# ---------------------------------------------------------------------------
# clean-room divergence
# ---------------------------------------------------------------------------


class TestCleanRoomHexDivergence:
    def test_reuses_no_known_upstream_accent_in_any_ramp_or_token(self) -> None:
        produced = set(all_hex_values())
        for forbidden in FORBIDDEN_HEXES:
            assert forbidden not in produced


# ---------------------------------------------------------------------------
# token derivation
# ---------------------------------------------------------------------------


class TestDeriveTokens:
    def test_binds_every_semantic_role_to_a_valid_hex(self) -> None:
        for palette in (MIDNIGHT_PALETTE, DAYLIGHT_PALETTE):
            tokens = derive_tokens(palette)
            for role in TOKEN_ROLES:
                assert HEX.match(getattr(tokens, role))

    def test_wires_the_load_bearing_roles_to_the_expected_ramp_stops(self) -> None:
        tokens = derive_tokens(MIDNIGHT_PALETTE)
        assert tokens.signal == MIDNIGHT_PALETTE.primary
        assert tokens.pending == MIDNIGHT_PALETTE.primary
        assert tokens.frame == MIDNIGHT_PALETTE.tertiary
        assert tokens.notice == MIDNIGHT_PALETTE.tertiary
        assert tokens.quiet_frame == MIDNIGHT_PALETTE.muted
        assert tokens.muted_text == MIDNIGHT_PALETTE.muted
        assert tokens.ink_text == MIDNIGHT_PALETTE.ink
        assert tokens.body_text == MIDNIGHT_PALETTE.body
        assert tokens.alarm == MIDNIGHT_PALETTE.alarm

    def test_is_deterministic(self) -> None:
        assert derive_tokens(MIDNIGHT_PALETTE) == derive_tokens(MIDNIGHT_PALETTE)


# ---------------------------------------------------------------------------
# framework-key projection
# ---------------------------------------------------------------------------


class TestFrameworkColors:
    colors = framework_colors(derive_tokens(MIDNIGHT_PALETTE))

    def test_populates_every_key_the_shipped_components_request(self) -> None:
        for key in (
            "text",
            "dim",
            "muted",
            "accent",
            "borderMuted",
            "bashBorder",
            "userMessage",
            "customMessage",
            "success",
            "warning",
            "error",
            "info",
        ):
            assert HEX.match(self.colors[key])

    def test_maps_framework_keys_to_the_intended_console_roles(self) -> None:
        tokens = derive_tokens(MIDNIGHT_PALETTE)
        assert self.colors["accent"] == tokens.signal
        assert self.colors["error"] == tokens.alarm
        assert self.colors["success"] == tokens.affirm
        assert self.colors["warning"] == tokens.caution
        assert self.colors["borderMuted"] == tokens.quiet_frame
        assert self.colors["text"] == tokens.body_text
        assert self.colors["userMessage"] == tokens.prompt_surface


# ---------------------------------------------------------------------------
# adapter + resolver
# ---------------------------------------------------------------------------


class TestThemeAdapter:
    def test_produces_a_live_framework_adapter_that_colourises_by_key(self) -> None:
        adapter = theme_adapter("midnight", derive_tokens(MIDNIGHT_PALETTE))
        assert adapter.name == "midnight"
        assert callable(adapter.color)
        # The adapter paints text into a Rich Text span (the TS chalk wrap);
        # either way the text survives.
        assert "ok" in adapter.color("accent", "ok").plain
        assert "hint" in adapter.muted("hint").plain


class TestResolveTheme:
    def test_returns_the_matching_theme_for_a_known_scheme(self) -> None:
        assert resolve_theme("midnight") is THEMES["midnight"]
        assert resolve_theme("daylight") is THEMES["daylight"]

    def test_falls_back_to_the_default_for_unknown_or_missing_names(self) -> None:
        assert resolve_theme("solarized") is THEMES[DEFAULT_SCHEME]
        assert resolve_theme() is THEMES[DEFAULT_SCHEME]
        assert resolve_theme(None) is THEMES[DEFAULT_SCHEME]
        assert resolve_theme("") is THEMES[DEFAULT_SCHEME]

    def test_assembles_a_complete_console_theme_per_scheme(self) -> None:
        for scheme in THEME_SCHEMES:
            theme = THEMES[scheme]
            assert theme.scheme == scheme
            assert theme.palette is PALETTES[scheme]
            assert theme.adapter.name == scheme
            assert theme.tokens.signal == PALETTES[scheme].primary

    def test_lists_exactly_the_five_shipped_schemes(self) -> None:
        assert sorted(THEME_SCHEMES) == [
            "daylight",
            "daylight-cb",
            "midnight",
            "midnight-cb",
            "saffron",
        ]

    def test_each_theme_carries_a_full_framework_bundle(self) -> None:
        # Python boundary delta: the resolver assembles via
        # create_theme_bundle, so every scheme is registrable as a Textual
        # Theme and ships a Pygments style for fenced code.
        for scheme in THEME_SCHEMES:
            bundle = THEMES[scheme].bundle
            assert bundle.adapter is THEMES[scheme].adapter
            assert isinstance(bundle.textual_theme, Theme)
            assert bundle.textual_theme.name == scheme
            assert isinstance(bundle.pygments_style, type)
            assert issubclass(bundle.pygments_style, PygmentsStyle)
        # The dark axis is derived from the ramp (light ink ⇒ dark terminal).
        assert THEMES["saffron"].bundle.textual_theme.dark is True
        assert THEMES["midnight"].bundle.textual_theme.dark is True
        assert THEMES["midnight-cb"].bundle.textual_theme.dark is True
        assert THEMES["daylight"].bundle.textual_theme.dark is False
        assert THEMES["daylight-cb"].bundle.textual_theme.dark is False


# ---------------------------------------------------------------------------
# console.test.ts §2 — both schemes + own re-derived palette
# ---------------------------------------------------------------------------


class TestThemePaletteConsoleSuite:
    def test_ships_both_midnight_and_daylight_schemes(self) -> None:
        assert "midnight" in THEME_SCHEMES
        assert "daylight" in THEME_SCHEMES
        assert THEMES["midnight"].scheme == "midnight"
        assert THEMES["daylight"].scheme == "daylight"

    def test_resolve_theme_falls_back_to_the_default_scheme_and_never_throws(self) -> None:
        assert resolve_theme(None).scheme == DEFAULT_SCHEME
        assert resolve_theme(None).scheme == "saffron"
        assert resolve_theme("nonsense").scheme == "saffron"
        assert resolve_theme("daylight").scheme == "daylight"

    def test_uses_its_own_accent_ramp_no_forbidden_upstream_hex(self) -> None:
        bare_forbidden = [hex_value.lstrip("#") for hex_value in FORBIDDEN_HEXES]
        for scheme in THEME_SCHEMES:
            palette = THEMES[scheme].palette
            for stop in PALETTE_STOPS:
                bare = getattr(palette, stop).lstrip("#").lower()
                assert bare not in bare_forbidden
            # The two schemes are genuinely distinct ramps.
            assert THEMES["midnight"].palette.primary != THEMES["daylight"].palette.primary


# ---------------------------------------------------------------------------
# the saffron brand scheme (the default)
# ---------------------------------------------------------------------------


class TestSaffronScheme:
    def test_is_the_default_scheme(self) -> None:
        assert DEFAULT_SCHEME == "saffron"
        assert resolve_theme().scheme == "saffron"

    def test_is_registered_first_in_the_picker_order(self) -> None:
        assert THEME_SCHEMES[0] == "saffron"
        assert "saffron" in THEME_SCHEMES

    def test_carries_the_brand_ramp_verbatim_in_the_palettes_table(self) -> None:
        assert PALETTES["saffron"] is SAFFRON_PALETTE
        assert SAFFRON_PALETTE.primary == "#f7a23f"
        assert SAFFRON_PALETTE.secondary == "#3fd9b8"
        assert SAFFRON_PALETTE.tertiary == "#b9a589"
        assert SAFFRON_PALETTE.ink == "#fbf2e6"
        assert SAFFRON_PALETTE.body == "#f3e9dc"
        assert SAFFRON_PALETTE.muted == "#8a7a66"
        assert SAFFRON_PALETTE.affirm == "#7fd8a8"
        assert SAFFRON_PALETTE.caution == "#e8c172"
        assert SAFFRON_PALETTE.alarm == "#e8736b"

    def test_binds_its_load_bearing_roles_to_the_saffron_ramp_stops(self) -> None:
        tokens = derive_tokens(SAFFRON_PALETTE)
        assert tokens.signal == SAFFRON_PALETTE.primary
        assert tokens.pending == SAFFRON_PALETTE.primary
        assert tokens.frame == SAFFRON_PALETTE.tertiary
        assert tokens.ink_text == SAFFRON_PALETTE.ink
        assert tokens.body_text == SAFFRON_PALETTE.body
        assert tokens.muted_text == SAFFRON_PALETTE.muted
        assert tokens.alarm == SAFFRON_PALETTE.alarm

    def test_registers_as_a_dark_terminal_theme(self) -> None:
        # The cream ink (#fbf2e6, luminance >= 0.5) marks saffron dark.
        assert rel_luminance(SAFFRON_PALETTE.ink) >= 0.5
        assert THEMES["saffron"].bundle.textual_theme.dark is True


# ---------------------------------------------------------------------------
# color-blind schemes
# ---------------------------------------------------------------------------


def rel_luminance(hex_color: str) -> float:
    """Relative luminance (0 dark → 1 light) of a ``#rrggbb`` colour."""
    h = hex_color.lstrip("#")
    n = int(h, 16)
    r = (n >> 16) & 0xFF
    g = (n >> 8) & 0xFF
    b = n & 0xFF
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


class TestDaltonizedSchemes:
    def test_registers_both_cb_ramps_in_the_palettes_table(self) -> None:
        assert PALETTES["midnight-cb"] is MIDNIGHT_CB_PALETTE
        assert PALETTES["daylight-cb"] is DAYLIGHT_CB_PALETTE

    def test_re_derives_success_off_the_red_green_axis(self) -> None:
        # A blue success reads as more blue than red; the red alarm the
        # reverse.
        for palette in (MIDNIGHT_CB_PALETTE, DAYLIGHT_CB_PALETTE):
            ar = int(palette.affirm[1:3], 16)
            ab = int(palette.affirm[5:7], 16)
            lr = int(palette.alarm[1:3], 16)
            lb = int(palette.alarm[5:7], 16)
            assert ab > ar  # affirm is blue-dominant
            assert lr > lb  # alarm is red-dominant

    def test_separates_affirm_vs_alarm_by_lightness_not_hue_alone(self) -> None:
        # A deuteran/protan viewer collapses the red-green hue axis, so the
        # cb schemes must make success and failure distinguishable by
        # *lightness*.
        for palette in (MIDNIGHT_CB_PALETTE, DAYLIGHT_CB_PALETTE):
            affirm_l = rel_luminance(palette.affirm)
            alarm_l = rel_luminance(palette.alarm)
            assert abs(affirm_l - alarm_l) > 0.1

    def test_keeps_the_cb_variants_accent_and_neutral_ramp_identical(self) -> None:
        # Only the status stops move; the look (accents + text gradient) is
        # unchanged from the base scheme.
        for stop in ("primary", "secondary", "tertiary", "ink", "body", "muted"):
            assert getattr(MIDNIGHT_CB_PALETTE, stop) == getattr(MIDNIGHT_PALETTE, stop)
            assert getattr(DAYLIGHT_CB_PALETTE, stop) == getattr(DAYLIGHT_PALETTE, stop)


# ---------------------------------------------------------------------------
# structural sanity for the contract dataclasses
# ---------------------------------------------------------------------------


class TestContractShapes:
    def test_the_palette_dataclass_carries_exactly_the_nine_stops(self) -> None:
        import dataclasses

        names = tuple(f.name for f in dataclasses.fields(ThemePalette))
        assert names == PALETTE_STOPS

    def test_every_derived_token_is_a_valid_hex_across_all_schemes(self) -> None:
        import dataclasses

        for scheme in THEME_SCHEMES:
            tokens = THEMES[scheme].tokens
            for f in dataclasses.fields(tokens):
                assert HEX.match(getattr(tokens, f.name)), (scheme, f.name)
