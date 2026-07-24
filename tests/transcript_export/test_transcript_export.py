"""Transcript-export subsystem — behavioral tests (port of
``transcript-export.test.ts``, all 8 cases).

Three concerns, exercised purely (no disk, no network):

1. ``paint_sgr`` — the table-driven SGR machine turns an ANSI string (bold +
   red foreground + a 256-color index) into HTML spans carrying this page's
   own ``sgr-*`` classes and resolved colors, and a reset returns the text to
   a bare (span-less) run.
2. ``DefaultThemeBridge`` — picks a readable foreground for a dark and a
   light background through the WCAG luminance LUT, and never resolves to a
   forbidden upstream color (#343541 / rgb(24,24,30)).
3. ``publish_transcript`` — renders a small transcript to a self-contained
   HTML string carrying the new token/class names, the markdown rendered at
   publish time, and none of the upstream magic colors.

Port adaptations (behavior-preserving): the markdown/highlight engines are
markdown-it-py + Pygments, so the license-notice assertions pin
"markdown-it-py" / "Pygments" instead of "marked" / "highlight.js"; payload
decoding uses ``base64.b64decode`` instead of ``Buffer``.
"""

from __future__ import annotations

import base64
import re
from dataclasses import replace

from induscode.transcript_export import (
    FALLBACK_EXPORT_THEME,
    DefaultThemeBridge,
    PublishEntry,
    PublishMessage,
    PublishOptions,
    TextContent,
    WidgetRender,
    create_theme_bridge,
    paint_sgr,
    publish_transcript,
)

#: ANSI escape introducer (CSI).
CSI = "\x1b["

#: The two color values the upstream export hard-coded; none may leak through.
FORBIDDEN_COLORS = ["#343541", "rgb(24,24,30)", "rgb(24, 24, 30)"]


def _decode_payload(html: str) -> str:
    """Pull the base64 session payload out of a published page and decode it."""
    m = re.search(r'window\.__XSCRIPT_PAYLOAD__ = "([^"]*)";', html)
    assert m is not None
    return base64.b64decode(m.group(1)).decode("utf-8")


# ---------------------------------------------------------------------------
# 1. paint_sgr — ANSI → HTML spans
# ---------------------------------------------------------------------------


class TestPaintSgr:
    def test_converts_bold_red_256_into_spans_with_right_classes_and_resets(self) -> None:
        # bold(1) + red-fg(31) "hot", reset(0) "calm", then a 256-color index
        # 196 "x".
        input_text = f"{CSI}1;31mhot{CSI}0mcalm{CSI}38;5;196mx"
        html = paint_sgr(input_text)

        # The bold+red run is a span: bold class + the painter's own red.
        assert 'class="sgr-bold"' in html
        assert "color:#c14a4a" in html  # our red, not a terminal default
        assert ">hot</span>" in html

        # After the reset, "calm" is a bare run (no wrapping span).
        assert "calm" in html
        assert ">calm</span>" not in html

        # The 256-color index 196 resolves to pure red #ff0000.
        assert "color:#ff0000" in html
        assert ">x</span>" in html

    def test_html_escapes_text_and_drops_non_sgr_control_sequences(self) -> None:
        # A clear-line sequence (final byte K, not m) is dropped; the < is
        # escaped.
        html = paint_sgr(f"a {CSI}2Kb <tag>")
        assert "a b &lt;tag&gt;" in html
        assert "<tag>" not in html

    def test_folds_a_24_bit_truecolor_introducer_into_an_inline_color(self) -> None:
        html = paint_sgr(f"{CSI}38;2;255;128;0mZ")
        assert "color:#ff8000" in html
        assert ">Z</span>" in html


# ---------------------------------------------------------------------------
# 2. ThemeBridge — readable foreground via the luminance LUT
# ---------------------------------------------------------------------------


class TestThemeBridgeReadability:
    def test_picks_readable_ink_for_dark_and_light_and_uses_no_forbidden_color(
        self,
    ) -> None:
        bridge = DefaultThemeBridge(FALLBACK_EXPORT_THEME)

        # A near-black background and a near-white background.
        on_dark = bridge.readable_ink("#0a0a0a")
        on_light = bridge.readable_ink("#fafafa")

        # Each chosen ink is one of the theme's two ink colors.
        assert on_dark in (FALLBACK_EXPORT_THEME.ink, FALLBACK_EXPORT_THEME.inkMuted)
        assert on_light in (FALLBACK_EXPORT_THEME.ink, FALLBACK_EXPORT_THEME.inkMuted)

        # The chooser must prefer the higher-contrast ink: against near-black
        # the brighter `ink` wins; the readable foreground out-contrasts the
        # muted one.
        dark_bg = bridge.luminance("#0a0a0a")
        ink_contrast = FALLBACK_EXPORT_THEME.ink == on_dark
        assert ink_contrast is True
        assert bridge.luminance(on_dark) > dark_bg

        # No forbidden upstream color anywhere in the chosen inks.
        for c in (on_dark, on_light):
            for forbidden in FORBIDDEN_COLORS:
                assert forbidden not in c.lower()

    def test_reports_light_vs_dark_mode_through_lut_and_projects_own_css_vars(
        self,
    ) -> None:
        dark = create_theme_bridge()  # fallback dark palette
        assert dark.mode() == "dark"

        light_theme = replace(FALLBACK_EXPORT_THEME, pageSurface="#fdfdfd")
        light = create_theme_bridge(light_theme)
        assert light.mode() == "light"

        # CSS vars carry our own token names; none is a forbidden color.
        css_vars = dark.to_css_vars()
        assert "pageSurface" in css_vars
        assert "accent" in css_vars
        for value in css_vars.values():
            for forbidden in FORBIDDEN_COLORS:
                assert forbidden not in value.lower()

    def test_derives_a_surface_variant_and_measures_luminance_monotonically(
        self,
    ) -> None:
        bridge = DefaultThemeBridge()
        base = "#202020"
        lighter = bridge.derive_surface(base, 32)
        darker = bridge.derive_surface(base, -16)
        assert bridge.luminance(lighter) > bridge.luminance(base)
        assert bridge.luminance(darker) < bridge.luminance(base)


# ---------------------------------------------------------------------------
# 3. publish_transcript — self-contained HTML
# ---------------------------------------------------------------------------


class TestPublishTranscript:
    def test_renders_a_small_transcript_to_a_self_contained_html_string(self) -> None:
        entries = (
            PublishEntry(
                role="user",
                message=PublishMessage(role="user", content="Make the **build** pass."),
            ),
            PublishEntry(
                role="assistant",
                message=PublishMessage(
                    role="assistant",
                    content=(
                        TextContent(text="Here is a fix:\n\n```ts\nconst x = 1;\n```"),
                    ),
                ),
            ),
            PublishEntry(
                role="tool",
                message=PublishMessage(
                    role="tool",
                    toolCallId="call-1",
                    toolName="bash",
                    content=(TextContent(text="build ok"),),
                ),
            ),
        )

        html = publish_transcript(entries, PublishOptions(title="Run log"))

        # A complete, standalone document.
        assert html.startswith("<!doctype html>")
        assert "</html>" in html

        # Our own DOM/class/token names (regenerated shell), not upstream ones.
        assert "xscript-root" in html
        assert "--x-page-surface" in html
        assert ".turn[data-role=" in html
        assert "sgr-bold" in html  # the painter's class family is wired in

        # The library license notices are preserved (markdown-it-py +
        # Pygments — the Python port's renderers).
        assert "markdown-it-py" in html
        assert "Pygments" in html

        # The rendered markdown is baked into the base64 payload, so decode it.
        decoded = _decode_payload(html)
        assert "Run log" in decoded
        # Bold markdown became a <strong> tag (markdown ran at publish time).
        assert "<strong>build</strong>" in decoded
        # The fenced code was highlighted into a <pre><code> block server-side.
        assert "<pre><code" in decoded
        # The tool text rendered into our tool frame.
        assert "tool-frame" in decoded
        assert "build ok" in decoded

        # No upstream magic colors anywhere in the document.
        for forbidden in FORBIDDEN_COLORS:
            assert forbidden not in html.lower()

    def test_renders_a_pre_rendered_widget_block_for_a_tool_call_when_supplied(
        self,
    ) -> None:
        html = publish_transcript(
            (
                PublishEntry(
                    role="tool",
                    message=PublishMessage(
                        role="tool", toolCallId="w-1", toolName="diff", content=()
                    ),
                ),
            ),
            PublishOptions(
                widgets=(
                    WidgetRender(
                        callId="w-1", html='<div class="tool-frame">WIDGET-BODY</div>'
                    ),
                )
            ),
        )
        decoded = _decode_payload(html)
        assert "WIDGET-BODY" in decoded
