"""Console chrome — banner behavioural tests (TS
``components/banner.test.ts``, all cases) plus render smokes for the M5
wave-2 widgets.

The TS suite exercised only the pure colour-sweep maths (the welcome-line
formatter and the frozen ``rowGradient`` hex-lerp) without mounting Ink;
those port verbatim. The added smokes render the prebuilt Rich ``Text`` the
:class:`~induscode.console.components.Banner` Static produces — no Textual
app is mounted anywhere — and pin the port-strategy decisions from analysis
02 §7: the wordmark + section labels land in one renderable, quiet/compact
collapse the masthead, the sweep is a *static* colour flourish (identical
plain text, colours only), and the StatusBar is a thin composition of the
framework ``StatusLine`` + ``Footer``.
"""

from __future__ import annotations

import re

from rich.text import Text

from indusagi.react_ink import (
    Footer,
    SessionSnapshot,
    SessionStats,
    SessionTokenStats,
    StatusLine,
    StatusMessage,
)

from induscode.console import (
    StartupChangelog,
    StartupMap,
    StartupNotice,
    StartupSection,
    resolve_theme,
)
from induscode.console.components import (
    BRAND,
    EMBLEM_HEIGHT,
    WORDMARK_ROWS,
    Banner,
    StatusBar,
    build_banner_text,
    build_emblem_text,
    emblem_sweep_colors,
    paint_hex,
    row_gradient,
    welcome_line,
    wordmark_lines,
)

# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

PRIMARY = "#3ad6b4"
SECONDARY = "#f0a24b"

SIX_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

THEME = resolve_theme().adapter

STARTUP = StartupMap(
    sections=(
        StartupSection(title="Context", lines=("./AGENTS.md", "~/CLAUDE.md"), count=2),
        StartupSection(title="Skills", lines=("review  ./.skills/review",), count=1),
    )
)

CHANGELOG_FULL = StartupChangelog(
    mode="full",
    version="0.2.0",
    markdown="## 0.2.0\n- Added **sweep** flourish",
)


def _snapshot() -> SessionSnapshot:
    return SessionSnapshot(
        messages=(),
        model=None,
        thinkingLevel="off",
        isStreaming=True,
        isCompacting=False,
        isBashRunning=False,
        pendingMessageCount=0,
        pendingToolCallCount=0,
        sessionId="s1",
        sessionFile=None,
        sessionName=None,
        cwd="/tmp",
        autoCompactEnabled=False,
        leafId=None,
        stats=SessionStats(
            sessionId="s1",
            userMessages=0,
            assistantMessages=0,
            toolCalls=0,
            toolResults=0,
            totalMessages=0,
            tokens=SessionTokenStats(input=0, output=0, cacheRead=0, cacheWrite=0, total=0),
            cost=0.0,
        ),
    )


# ---------------------------------------------------------------------------
# welcomeLine (TS describe "welcomeLine")
# ---------------------------------------------------------------------------


class TestWelcomeLine:
    def test_embeds_a_usable_name(self) -> None:
        assert welcome_line("varun") == "Welcome back, varun!"

    def test_trims_surrounding_whitespace_before_embedding(self) -> None:
        assert welcome_line("  ada  ") == "Welcome back, ada!"

    def test_falls_back_when_the_name_is_absent(self) -> None:
        assert welcome_line() == "Welcome back!"

    def test_falls_back_on_a_blank_name(self) -> None:
        assert welcome_line("   ") == "Welcome back!"

    def test_falls_back_when_the_name_is_too_long_to_read_as_a_name(self) -> None:
        long = "x" * 60
        assert welcome_line(long) == "Welcome back!"


# ---------------------------------------------------------------------------
# rowGradient (TS describe "rowGradient")
# ---------------------------------------------------------------------------


class TestRowGradient:
    def test_pins_the_first_row_to_the_primary(self) -> None:
        assert row_gradient(0, 6, PRIMARY, SECONDARY).lower() == PRIMARY

    def test_pins_the_last_row_to_the_secondary(self) -> None:
        assert row_gradient(5, 6, PRIMARY, SECONDARY).lower() == SECONDARY

    def test_returns_a_distinct_mid_colour_between_the_endpoints(self) -> None:
        mid = row_gradient(3, 6, PRIMARY, SECONDARY).lower()
        assert mid != PRIMARY
        assert mid != SECONDARY
        assert re.match(r"^#[0-9a-f]{6}$", mid) is not None

    def test_emits_valid_six_digit_hex_for_every_row(self) -> None:
        for i in range(6):
            assert SIX_HEX.match(row_gradient(i, 6, PRIMARY, SECONDARY)) is not None

    def test_pins_a_single_row_block_to_the_primary(self) -> None:
        assert row_gradient(0, 1, PRIMARY, SECONDARY).lower() == PRIMARY

    def test_returns_the_raw_input_hex_when_an_endpoint_is_unparseable(self) -> None:
        assert row_gradient(0, 6, "not-a-colour", SECONDARY) == SECONDARY
        assert row_gradient(5, 6, PRIMARY, "not-a-colour") == PRIMARY


# ---------------------------------------------------------------------------
# Banner render smokes (the prebuilt Rich Text — no app mount)
# ---------------------------------------------------------------------------


class TestBannerRender:
    def test_loud_default_renders_the_saffron_welcome_card(self) -> None:
        # The default (no message sent) loud render is the saffron welcome
        # card: the ● IndusCode brand label, the rotating mascot + tip, and the
        # ▸-bulleted "What's new" notes.
        text = build_banner_text(
            THEME,
            model_id="claude-haiku-4-5",
            workspace="/tmp/proj",
            version="0.1.0",
            account="varun",
            notices=(StartupNotice(kind="warning", text="key expiring soon"),),
            changelog=CHANGELOG_FULL,
            columns=200,
        )
        assert isinstance(text, Text)
        plain = text.plain
        assert len(plain) > 0
        # The IndusCode brand label (renamed from "indus console").
        assert "IndusCode" in plain
        assert "●" in plain
        assert "v0.1.0" in plain
        # The personalized greeting.
        assert "Welcome back, varun!" in plain
        # The card is NOT the chat masthead: no INDUS CODE wordmark.
        assert WORDMARK_ROWS[0] not in plain
        # The mascot glyphs (seed 0 → the "focus" face: ● eyes, ─── mouth,
        # rounded head outline).
        assert "╭───────╮" in plain
        assert "╹" in plain
        # The rotating tip block and the seed-0 tip body.
        assert "Tips for getting started" in plain
        assert "Run /init to create a CLAUDE.md file with instructions for IndusCode" in plain
        # The "What's new" notes with ▸ bullets.
        assert "What's new" in plain
        assert "▸" in plain
        assert "Added /rewind support" in plain
        # The notices region above the card.
        assert "key expiring soon" in plain
        assert plain.index("key expiring soon") < plain.index("IndusCode")
        # The framework changelog block still trails the card.
        assert "What is new" in plain
        assert "0.2.0" in plain

    def test_started_renders_the_chat_masthead(self) -> None:
        # Once a message has been sent the card gives way to the masthead: the
        # ➜ shell line, the INDUS CODE wordmark, the indus console brand line,
        # and the bordered Session panel.
        text = build_banner_text(
            THEME,
            model_id="claude-haiku-4-5",
            workspace="/tmp/proj",
            version="0.1.0",
            started=True,
            branch="main",
            account="ada",
        )
        plain = text.plain
        # The block-figlet INDUS CODE wordmark, every row.
        for row in WORDMARK_ROWS:
            assert row in plain
        # The masthead brand line keeps the longer "indus console" label.
        assert "indus console" in plain
        assert "v0.1.0" in plain
        assert "Welcome back, ada!" in plain
        # The shell line: teal arrow, dir basename, git:(branch), dim indus.
        assert "➜" in plain
        assert "proj" in plain
        assert "git:(" in plain
        assert "main" in plain
        # The Session facts panel.
        assert "Session" in plain
        assert "model" in plain
        assert "claude-haiku-4-5" in plain
        assert "cwd" in plain
        # The welcome card's mascot/tips do not appear in the masthead.
        assert "Tips for getting started" not in plain

    def test_started_shell_line_omits_git_segment_outside_a_repo(self) -> None:
        plain = build_banner_text(
            THEME,
            model_id="m",
            workspace="/tmp/proj",
            version="1",
            started=True,
            branch=None,
        ).plain
        assert "git:(" not in plain
        # The arrow + dim bin name still frame the line.
        assert "➜" in plain
        assert "indus" in plain

    def test_variant_seed_is_deterministic(self) -> None:
        # Same seed → identical card; a different seed shifts the mascot + tip.
        kwargs = dict(model_id="m", workspace="/w", version="1", columns=200)
        a = build_banner_text(THEME, variant_seed=0, **kwargs).plain
        b = build_banner_text(THEME, variant_seed=0, **kwargs).plain
        assert a == b
        # Seed 0 → "focus" mascot (● eyes) + the /init tip; seed 1 → "happy"
        # mascot (^ eyes) + a different tip.
        assert "Run /init to create a CLAUDE.md file with instructions for IndusCode" in a
        assert "●   ●" in a  # the focus face's eye row
        c = build_banner_text(THEME, variant_seed=1, **kwargs).plain
        assert c != a
        assert "^   ^" in c  # the happy face's eye row

    def test_whats_new_override_replaces_the_shipped_notes(self) -> None:
        plain = build_banner_text(
            THEME,
            model_id="m",
            workspace="/w",
            version="1",
            whats_new=("Custom release note one", "Custom release note two"),
            columns=100,
        ).plain
        assert "Custom release note one" in plain
        assert "Added /rewind support" not in plain

    def test_quiet_collapses_to_the_one_liner(self) -> None:
        plain = build_banner_text(
            THEME,
            model_id="claude-haiku-4-5",
            workspace="/tmp/proj",
            version="0.1.0",
            quiet=True,
            startup=STARTUP,
        ).plain
        assert WORDMARK_ROWS[0] not in plain
        assert "Startup Map" not in plain
        # quiet is the legacy strip: no inline emblem glyph.
        assert "▛▜" not in plain
        assert BRAND in plain
        assert "v0.1.0" in plain
        assert "claude-haiku-4-5" in plain
        assert "Welcome back!" in plain

    def test_compact_keeps_the_inline_emblem_and_welcome(self) -> None:
        plain = build_banner_text(
            THEME,
            model_id="claude-haiku-4-5",
            workspace="/tmp/proj",
            version="0.1.0",
            compact=True,
            account="ada",
            changelog=StartupChangelog(mode="condensed", version="0.1.0"),
        ).plain
        assert WORDMARK_ROWS[0] not in plain
        assert "▛▜" in plain and "▙▟" in plain
        assert "Welcome back, ada!" in plain
        # The condensed changelog one-liner survives the collapse.
        assert "Updated to v0.1.0. Use /changelog to view the full changelog." in plain

    def test_widget_render_returns_the_welcome_card_by_default(self) -> None:
        widget = Banner(
            THEME,
            model_id="claude-haiku-4-5",
            workspace="/tmp/proj",
            version="0.1.0",
            startup=STARTUP,
            changelog=CHANGELOG_FULL,
        )
        rendered = widget.render()
        assert isinstance(rendered, Text)
        plain = rendered.plain
        # The fresh-session welcome card, not the masthead.
        assert "IndusCode" in plain
        assert WORDMARK_ROWS[0] not in plain
        assert "Tips for getting started" in plain
        assert "What's new" in plain
        assert "What is new" in plain  # the trailing changelog block

    def test_widget_render_started_returns_the_chat_masthead(self) -> None:
        widget = Banner(
            THEME,
            model_id="claude-haiku-4-5",
            workspace="/tmp/proj",
            version="0.1.0",
            started=True,
            branch="dev",
            changelog=CHANGELOG_FULL,
        )
        rendered = widget.render()
        assert isinstance(rendered, Text)
        plain = rendered.plain
        assert WORDMARK_ROWS[0] in plain
        assert "indus console" in plain
        assert "Session" in plain
        assert "git:(" in plain
        assert "What is new" in plain


# ---------------------------------------------------------------------------
# The frozen colour-sweep (static — colour only, no motion)
# ---------------------------------------------------------------------------


class TestColourSweep:
    def test_sweep_changes_no_characters(self) -> None:
        # Reduced-motion safe by construction: the flourish is colour, not
        # movement — the rendered text is character-identical either way.
        kwargs = dict(model_id="m", workspace="/w", version="1", startup=STARTUP, columns=90)
        flat = build_banner_text(THEME, sweep=False, **kwargs)
        swept = build_banner_text(THEME, sweep=True, **kwargs)
        assert flat.plain == swept.plain

    def test_sweep_paints_the_wordmark_rows_along_the_frozen_gradient(self) -> None:
        rows = wordmark_lines(THEME, sweep=True)
        count = len(rows)
        primary = THEME.colors.get("accent") or PRIMARY
        secondary = THEME.colors.get("customMessage") or THEME.colors.get("accent") or SECONDARY
        for index, row in enumerate(rows):
            expected = row_gradient(index, count, primary, secondary)
            assert row.style.color.triplet.hex.lower() == expected.lower()

    def test_flat_wordmark_rows_keep_the_accent_role(self) -> None:
        accent = THEME.resolve_color("accent")
        for row in wordmark_lines(THEME, sweep=False):
            assert row.style.color.triplet.hex.lower() == accent.lower()

    def test_emblem_sweep_colors_off_is_none_and_on_spans_the_gradient(self) -> None:
        assert emblem_sweep_colors(THEME, False) is None
        colors = emblem_sweep_colors(THEME, True)
        assert colors is not None
        assert len(colors) == EMBLEM_HEIGHT
        for color in colors:
            assert SIX_HEX.match(color) is not None

    def test_paint_hex_degrades_to_unstyled_on_garbage(self) -> None:
        painted = paint_hex("not-a-colour", "abc")
        assert painted.plain == "abc"
        assert painted.style is None or str(painted.style) in ("", "none")


# ---------------------------------------------------------------------------
# Emblem render smoke
# ---------------------------------------------------------------------------


class TestEmblemRender:
    def test_renders_six_rectangular_glyph_rows(self) -> None:
        text = build_emblem_text(THEME)
        lines = text.plain.split("\n")
        assert len(lines) == EMBLEM_HEIGHT == 6
        # Every row is the same display width (five glyphs), so the column is
        # rectangular and aligns with the wordmark beside it.
        assert {len(line) for line in lines} == {5}

    def test_row_colour_override_survives_garbage_hexes(self) -> None:
        text = build_emblem_text(THEME, row_colors=("not-a-colour",) * EMBLEM_HEIGHT)
        assert len(text.plain.split("\n")) == EMBLEM_HEIGHT


# ---------------------------------------------------------------------------
# StatusBar composition smoke
# ---------------------------------------------------------------------------


class TestStatusBar:
    def test_composes_the_framework_status_line_and_footer(self) -> None:
        bar = StatusBar(THEME)
        assert isinstance(bar.status_line, StatusLine)
        assert isinstance(bar.footer, Footer)

    def test_update_state_threads_the_ts_prop_set(self) -> None:
        bar = StatusBar(THEME)
        snapshot = _snapshot()
        status = StatusMessage(kind="info", text="copied to clipboard")
        bar.update_state(snapshot, branch="main", provider_count=2, status=status)
        assert bar.status_line.snapshot is snapshot
        assert bar.status_line.status is status
        assert bar.footer.snapshot is snapshot
        assert bar.footer.branch == "main"
        assert bar.footer.available_provider_count == 2
        # The toast row derives its text from the explicit status first.
        assert bar.status_line.render().plain == "copied to clipboard"
