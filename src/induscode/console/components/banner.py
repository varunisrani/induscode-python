"""Banner — the masthead the console renders above the transcript.

Port of TS ``src/console/components/Banner.tsx``. The startup chrome the
surface mounts once at the top of a session: an original block-letter
wordmark rendered in the box-drawing palette and tinted with the accent
role, a version + brand line beneath it, the personalized welcome line, a
compact bordered "Session" panel of at-a-glance facts (the bound model id and
the working directory), the bordered "Startup Map" of gathered resources,
and the "What is new" changelog block on a version bump. It reads nothing
but its inputs, holds no state beyond them, and runs no effects — purely
presentational, themed through the framework
:class:`~indusagi.react_ink.ThemeAdapter`.

The wordmark is the "INDUS CODE" brand masthead rendered in the ANSI-Shadow
block-figlet style from the ``█ ║ ═ ╔ ╗ ╚ ╝`` box-drawing family — the same
masthead the shipped console shows, so both surfaces share one identity. The
glyph rows are plain data tinted with the accent role at render time.

Port shape (analysis 02 §7): the Ink component tree (``Wordmark`` /
``WelcomeLine`` / ``SessionFact`` / ``StartupNotices`` / ``StartupMapPanel``
/ ``StartupChangelogBlock``) becomes pure builders assembling one
:class:`rich.text.Text`, rendered by a single :class:`~textual.widgets
.Static`. Ink's round-bordered boxes become hand-drawn ``╭─╮│╰─╯`` frames in
the accent tone; the changelog block reuses the framework's
``build_changelog_text`` (the exact renderer behind the framework
``ChangelogBlock`` widget); ``chalk.hex`` becomes ``rich.style.Style
(color=…)`` via :func:`~.emblem.paint_hex`.

The optional colour-sweep is STATIC, exactly as in TS: :func:`row_gradient`
takes no clock and the gradient is laid down in the one render pass — no
animation loop exists to suppress, which is what makes it reduced-motion
safe. The caller resolves the on/off decision (reduced-motion / non-TTY);
``sweep`` here is simply that resolved flag.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Final, Literal, Sequence

from rich.cells import cell_len
from rich.console import RenderableType
from rich.text import Text
from textual.reactive import reactive
from textual.widgets import Static

from indusagi.react_ink import build_changelog_text

from ..startup import StartupChangelog, StartupMap, StartupNotice
from .banner_sweep import row_gradient, welcome_line
from .emblem import EMBLEM_HEIGHT, paint_hex
from .welcome import (
    WHATS_NEW,
    MascotFace,
    MascotTone,
    mascot_rows,
    pick_welcome_variant,
)

if TYPE_CHECKING:
    from indusagi.react_ink import InkThemeAdapter

__all__ = [
    "BRAND",
    "Banner",
    "WORDMARK_ROWS",
    "build_banner_text",
    "emblem_sweep_colors",
    "wordmark_lines",
]


#: The human-readable product label shown on the welcome-card brand line and
#: the condensed one-liner header.
#:
#: parity: kept verbatim from the TS Banner, which hardcodes its own masthead
#: label rather than reading the workspace brand record. The saffron rebuild
#: renamed it from "indus console" to "IndusCode".
BRAND: Final[str] = "IndusCode"

#: The masthead brand line literal shown above the welcome line once a session
#: has started (the TS ``indus console v…`` line). Kept distinct from
#: :data:`BRAND` so the wordmark masthead keeps the longer product label.
MASTHEAD_BRAND: Final[str] = "indus console"

#: The compact emblem glyph drawn inline on the condensed one-liner header.
_COMPACT_EMBLEM: Final[str] = "▛▜▙▟"

#: The block-letter brand wordmark, one string per terminal row.
#:
#: The product name "INDUS CODE" laid out in the ANSI-Shadow block-figlet
#: style from the ``█ ║ ═ ╔ ╗ ╚ ╝`` box-drawing family. Every row is the same
#: display width so the capitals stack into a clean masthead; the render
#: tints the whole block with the accent role.
WORDMARK_ROWS: Final[tuple[str, ...]] = (
    "██╗███╗   ██╗██████╗ ██╗   ██╗███████╗     ██████╗ ██████╗ ██████╗ ███████╗",
    "██║████╗  ██║██╔══██╗██║   ██║██╔════╝    ██╔════╝██╔═══██╗██╔══██╗██╔════╝",
    "██║██╔██╗ ██║██║  ██║██║   ██║███████╗    ██║     ██║   ██║██║  ██║█████╗  ",
    "██║██║╚██╗██║██║  ██║██║   ██║╚════██║    ██║     ██║   ██║██║  ██║██╔══╝  ",
    "██║██║ ╚████║██████╔╝╚██████╔╝███████║    ╚██████╗╚██████╔╝██████╔╝███████╗",
    "╚═╝╚═╝  ╚═══╝╚═════╝  ╚═════╝ ╚══════╝     ╚═════╝ ╚═════╝ ╚═════╝ ╚══════╝",
)

#: The sweep-endpoint fallbacks the TS source used when a scheme leaves the
#: accent / secondary-accent keys unset.
_PRIMARY_FALLBACK: Final[str] = "#3ad6b4"
_SECONDARY_FALLBACK: Final[str] = "#f0a24b"


# ---------------------------------------------------------------------------
# Sweep endpoints
# ---------------------------------------------------------------------------


def _sweep_endpoints(theme: InkThemeAdapter) -> tuple[str, str]:
    """The primary→secondary hex pair the frozen gradient lerps between."""
    primary = theme.colors.get("accent") or _PRIMARY_FALLBACK
    secondary = theme.colors.get("customMessage") or theme.colors.get("accent") or _SECONDARY_FALLBACK
    return primary, secondary


def emblem_sweep_colors(theme: InkThemeAdapter, sweep: bool) -> tuple[str, ...] | None:
    """The emblem-glyph computed gradient row colours for the colour-sweep,
    or ``None`` when the sweep is off (the emblem keeps its flat accent
    fill).

    The emblem is :data:`~.emblem.EMBLEM_HEIGHT` rows tall; each is coloured
    over the same primary→secondary lerp so the mark and the wordmark share
    one gradient.
    """
    if not sweep:
        return None
    primary, secondary = _sweep_endpoints(theme)
    return tuple(
        row_gradient(i, EMBLEM_HEIGHT, primary, secondary) for i in range(EMBLEM_HEIGHT)
    )


# ---------------------------------------------------------------------------
# Pure piece builders (the TS sub-components, as Text producers)
# ---------------------------------------------------------------------------


def wordmark_lines(theme: InkThemeAdapter, sweep: bool = False) -> tuple[Text, ...]:
    """The block-letter wordmark, optionally tinted with the frozen
    colour-sweep — one ``Text`` per glyph row.

    With ``sweep`` off (the default) every row is the flat accent role. With
    it on, row ``i`` is painted with :func:`row_gradient`'s frozen lerp
    between the accent (primary) and ``customMessage`` (secondary) palette
    hues — a single render pass, no timer.
    """
    rows = len(WORDMARK_ROWS)
    primary, secondary = _sweep_endpoints(theme)
    out: list[Text] = []
    for index, line in enumerate(WORDMARK_ROWS):
        if sweep:
            out.append(paint_hex(row_gradient(index, rows, primary, secondary), line))
        else:
            out.append(theme.color("accent", line))
    return tuple(out)


def _notice_lines(theme: InkThemeAdapter, notices: Sequence[StartupNotice]) -> list[Text]:
    """The notices region: one themed line per gathered startup notice, drawn
    above the wordmark, plus the trailing blank (Ink ``marginBottom={1}``).
    Empty when there are no notices."""
    if len(notices) == 0:
        return []
    lines: list[Text] = []
    for notice in notices:
        if notice.kind == "error":
            lines.append(theme.color("error", notice.text))
        elif notice.kind == "warning":
            lines.append(theme.color("warning", notice.text))
        else:
            lines.append(theme.muted(notice.text))
    lines.append(Text(""))
    return lines


def _welcome_text(
    theme: InkThemeAdapter,
    name: str | None,
    tone: Literal["accent", "muted"] = "accent",
) -> Text:
    """The personalized welcome line, themed in the given tone with the name
    in bold."""

    def paint(text: str) -> Text:
        return theme.muted(text) if tone == "muted" else theme.color("accent", text)

    line = welcome_line(name)
    # Split out the name so it can be bolded between the framing words; the
    # formatter guarantees the "Welcome back, {name}!" / "Welcome back!"
    # shapes.
    if name is not None and line != "Welcome back!":
        out = Text()
        out.append_text(paint("Welcome back, "))
        out.append(name.strip(), style="bold")
        out.append_text(paint("!"))
        return out
    return paint(line)


def _space_between(left: Text, right: Text, width: int) -> Text:
    """Lay ``left`` and ``right`` on one row with the slack between them —
    Ink's ``justifyContent="space-between"`` for a fixed-width panel row."""
    gap = max(1, width - left.cell_len - right.cell_len)
    out = Text()
    out.append_text(left)
    out.append(" " * gap)
    out.append_text(right)
    return out


def _panel_lines(
    theme: InkThemeAdapter,
    content: Sequence[Text],
    columns: int,
) -> list[Text]:
    """Frame ``content`` rows in a round accent border with one cell of
    horizontal padding — Ink's ``borderStyle="round"`` ``borderColor=accent``
    ``paddingX={1}`` box, drawn by hand into text rows."""
    inner = max(10, columns - 4)
    border = theme.color_style("accent")
    lines: list[Text] = [Text("╭" + "─" * (inner + 2) + "╮", style=border)]
    for row in content:
        clipped = row.copy()
        clipped.truncate(inner, overflow="ellipsis", pad=True)
        line = Text()
        line.append("│ ", style=border)
        line.append_text(clipped)
        line.append(" │", style=border)
        lines.append(line)
    lines.append(Text("╰" + "─" * (inner + 2) + "╯", style=border))
    return lines


def _session_fact(theme: InkThemeAdapter, label: str, value: str) -> Text:
    """One labelled row inside the Session panel: a dim caption and its
    value."""
    out = Text()
    out.append_text(theme.dim(f"{label:<7} "))
    out.append_text(theme.muted(value))
    return out


def _session_panel_lines(
    theme: InkThemeAdapter,
    model_id: str,
    workspace: str,
    verbose: bool,
    columns: int,
) -> list[Text]:
    """The bordered Session panel: the at-a-glance facts of the session."""
    rows: list[Text] = [
        theme.color("accent", "Session"),
        _session_fact(theme, "model", model_id),
        _session_fact(theme, "cwd", workspace),
    ]
    if verbose:
        rows.append(_session_fact(theme, "mode", "verbose diagnostics on"))
    return _panel_lines(theme, rows, columns)


def _shorten_workspace(workspace: str) -> str:
    """Collapse the home-directory prefix of an absolute path to ``~`` for
    display — the TS ``shortenWorkspace`` (``node:os.homedir`` based)."""
    home = os.path.expanduser("~")
    if len(home) > 0 and workspace.startswith(home):
        return "~" + workspace[len(home) :]
    return workspace


def _shell_line(
    theme: InkThemeAdapter,
    workspace: str,
    branch: str | None,
) -> Text:
    """The shell prompt line atop the masthead: ``➜  dir git:(branch) indus``.

    The teal arrow (``customMessage``), the bold working-directory basename
    (``text``), an optional saffron-framed (``accent``) ``git:(branch)`` segment
    with the branch tinted teal (``customMessage``), and the dim brand bin name
    — the TS ``ShellLine``.
    """
    out = Text()
    out.append_text(theme.color("customMessage", "➜"))
    out.append("  ")
    dir_name = os.path.basename(workspace)
    name = theme.color("text", dir_name)
    name.stylize("bold")
    out.append_text(name)
    if branch is not None and len(branch) > 0:
        out.append(" ")
        out.append_text(theme.color("accent", "git:("))
        out.append_text(theme.color("customMessage", branch))
        out.append_text(theme.color("accent", ")"))
    out.append_text(theme.dim("  indus"))
    return out


def _paint_mascot(theme: InkThemeAdapter, tone: MascotTone, text: str) -> Text:
    """Resolve a mascot :data:`MascotTone` to a painted span: ``head`` →
    accent (saffron outline), ``mouth`` → customMessage (teal smile),
    ``eye``/``feet`` → dim. The TS ``paintMascot``."""
    if tone == "head":
        return theme.color("accent", text)
    if tone == "mouth":
        return theme.color("customMessage", text)
    return theme.dim(text)


def _mascot_lines(theme: InkThemeAdapter, face: MascotFace) -> list[Text]:
    """The block-art robot mascot, one painted ``Text`` per row — each row's
    segments painted by tone. The TS ``Mascot``."""
    out: list[Text] = []
    for row in mascot_rows(face):
        line = Text()
        for seg in row:
            line.append_text(_paint_mascot(theme, seg.tone, seg.text))
        out.append(line)
    return out


def _center(text: Text, width: int) -> Text:
    """Centre ``text`` within ``width`` cells (Ink ``alignItems="center"`` for a
    fixed-width column)."""
    pad = max(0, width - text.cell_len)
    left = pad // 2
    right = pad - left
    out = Text(" " * left)
    out.append_text(text)
    out.append(" " * right)
    return out


def _row_pair(left: Text, right: Text, left_width: int, gap: int) -> Text:
    """Lay ``left`` (clipped/padded to ``left_width``) beside ``right`` with a
    ``gap``-cell gutter — one row of the welcome card's two-column body."""
    column = left.copy()
    column.truncate(left_width, overflow="ellipsis", pad=True)
    out = Text()
    out.append_text(column)
    out.append(" " * gap)
    out.append_text(right)
    return out


def _welcome_card_lines(
    theme: InkThemeAdapter,
    *,
    account: str | None,
    model_id: str,
    workspace: str,
    version: str,
    variant_seed: int,
    whats_new: Sequence[str],
    columns: int,
) -> list[Text]:
    """The saffron WELCOME CARD: a ``● IndusCode v…`` brand label over a
    two-column body (left: centred greeting + block-art mascot + dim model +
    dim shortened cwd; right: a rotating tip + the ▸-bulleted "What's new"
    notes), framed in a round accent border. The TS welcome-card branch of
    ``Banner``.
    """
    variant = pick_welcome_variant(variant_seed)
    greeting = welcome_line(account)
    news = tuple(whats_new) if len(whats_new) > 0 else WHATS_NEW

    # Brand label row: ● IndusCode v…
    brand_row = Text()
    brand_row.append_text(theme.color("customMessage", "● "))
    brand = theme.color("accent", f"{BRAND} ")
    brand.stylize("bold")
    brand_row.append_text(brand)
    brand_row.append_text(theme.dim(f"v{version}"))

    # Left column content (centred), width 32 as in the TS card.
    left_width = 32
    greeting_text = theme.color("text", greeting)
    greeting_text.stylize("bold")
    left_rows: list[Text] = [_center(greeting_text, left_width), Text("")]
    left_rows.extend(_center(row, left_width) for row in _mascot_lines(theme, variant.mascot))
    left_rows.append(Text(""))
    left_rows.append(_center(theme.dim(model_id), left_width))
    left_rows.append(_center(theme.dim(_shorten_workspace(workspace)), left_width))

    # Right column content.
    tips_title = theme.color("accent", "Tips for getting started")
    tips_title.stylize("bold")
    whats_new_title = theme.color("accent", "What's new")
    whats_new_title.stylize("bold")
    right_rows: list[Text] = [
        tips_title,
        theme.color("text", variant.tip),
        Text(""),
        whats_new_title,
    ]
    for line in news:
        bullet = Text()
        bullet.append_text(theme.color("customMessage", "▸ "))
        bullet.append_text(theme.color("text", line))
        right_rows.append(bullet)
    right_rows.append(Text(""))
    right_rows.append(theme.muted("/release-notes for more"))

    # Lay the two columns side by side, row by row (the wider column drives the
    # row count; the shorter is padded with blanks).
    gap = 3
    body: list[Text] = []
    for index in range(max(len(left_rows), len(right_rows))):
        left = left_rows[index] if index < len(left_rows) else Text("")
        right = right_rows[index] if index < len(right_rows) else Text("")
        body.append(_row_pair(left, right, left_width, gap))

    content: list[Text] = [brand_row, Text("")]
    content.extend(body)
    return _panel_lines(theme, content, columns)


def _masthead_lines(
    theme: InkThemeAdapter,
    *,
    account: str | None,
    model_id: str,
    workspace: str,
    version: str,
    branch: str | None,
    verbose: bool,
    columns: int,
) -> list[Text]:
    """The CHAT MASTHEAD shown once a session has started: the ``➜`` shell
    line, the ``INDUS CODE`` block-letter wordmark, the ``indus console v…``
    brand line, the welcome line, and the bordered Session panel. The TS
    ``started`` branch of ``Banner``.
    """
    lines: list[Text] = [_shell_line(theme, workspace, branch), Text("")]
    lines.extend(wordmark_lines(theme, sweep=False))

    lines.append(Text(""))
    brand_line = Text()
    brand = theme.color("accent", MASTHEAD_BRAND)
    brand.stylize("bold")
    brand_line.append_text(brand)
    brand_line.append("  ")
    brand_line.append_text(theme.dim(f"v{version}"))
    lines.append(brand_line)
    lines.append(_welcome_text(theme, account, tone="accent"))

    lines.append(Text(""))
    lines.extend(
        _session_panel_lines(
            theme, model_id, _shorten_workspace(workspace), verbose, columns
        )
    )
    return lines


def _startup_map_lines(
    theme: InkThemeAdapter,
    startup: StartupMap,
    columns: int,
) -> list[Text]:
    """The Startup Map panel: a bordered list of the gathered session
    resources, one titled group per section with its entry lines indented
    beneath it. Empty when the map has no sections."""
    if len(startup.sections) == 0:
        return []
    inner = max(10, columns - 4)
    total = sum(section.count for section in startup.sections)
    plural = "" if total == 1 else "s"
    rows: list[Text] = [
        _space_between(
            theme.color("accent", "Startup Map"),
            theme.dim(f"{total} item{plural}"),
            inner,
        )
    ]
    for section in startup.sections:
        rows.append(Text(""))  # Ink marginTop={1} per section group.
        rows.append(
            _space_between(theme.muted(section.title), theme.dim(str(section.count)), inner)
        )
        for line in section.lines:
            entry = Text("  ")  # Ink paddingLeft={2}.
            entry.append_text(theme.dim("› "))
            entry.append_text(theme.muted(line))
            rows.append(entry)
    return _panel_lines(theme, rows, columns)


def _changelog_lines(
    theme: InkThemeAdapter,
    changelog: StartupChangelog,
    columns: int,
) -> list[Text]:
    """The changelog region. On a full survey it renders the framework
    changelog block (the exact ``ChangelogBlock`` renderable); on a condensed
    survey a single "updated to" line preceded by its ``marginTop`` blank;
    otherwise nothing."""
    if changelog.mode == "full" and changelog.markdown is not None:
        return [build_changelog_text("What is new", changelog.markdown, theme, columns)]
    if changelog.mode == "condensed":
        line = Text()
        line.append_text(theme.muted(f"Updated to v{changelog.version}. Use "))
        line.append_text(theme.color("accent", "/changelog"))
        line.append_text(theme.muted(" to view the full changelog."))
        return [Text(""), line]
    return []


# ---------------------------------------------------------------------------
# The assembled masthead
# ---------------------------------------------------------------------------


def build_banner_text(
    theme: InkThemeAdapter,
    *,
    model_id: str,
    workspace: str,
    version: str,
    started: bool = False,
    branch: str | None = None,
    variant_seed: int = 0,
    whats_new: Sequence[str] | None = None,
    verbose: bool = False,
    quiet: bool = False,
    compact: bool = False,
    account: str | None = None,
    sweep: bool = False,
    startup: StartupMap | None = None,
    notices: Sequence[StartupNotice] | None = None,
    changelog: StartupChangelog | None = None,
    columns: int = 80,
) -> Text:
    """Assemble the console masthead as one prebuilt Rich ``Text``.

    The default (loud) mode has two presentations switched by ``started``:

    - **Welcome card** (``started=False`` — a fresh session, no message sent):
      the saffron card — a ``● IndusCode v…`` brand label over a two-column
      body (centred greeting + block-art mascot + dim model/cwd on the left, a
      rotating tip + the ▸-bulleted "What's new" notes on the right), all
      framed in a round accent border. The mascot + tip rotate per session,
      seeded by ``variant_seed``.
    - **Chat masthead** (``started=True`` — the user has sent a message): the
      ``➜`` shell line, the block-letter ``INDUS CODE`` wordmark, the ``indus
      console v…`` brand line, the welcome line, and the bordered Session
      panel.

    The ``quiet`` or ``compact`` flags collapse all of that to a single compact
    header line (emblem glyph + brand + version + model), still carrying the
    welcome line, the notices, and the changelog so nothing important is
    silently dropped — ``compact`` keeps the inline emblem glyph (the
    repeat-launch presentation), ``quiet`` is the legacy strip.

    :param theme: the framework adapter that turns roles into colours
    :param model_id: canonical id of the model bound to the session
    :param workspace: working directory the session is scoped to
    :param version: the product version shown on the brand line
    :param started: whether the conversation has begun — selects the chat
        masthead over the fresh-session welcome card (no effect in
        quiet/compact)
    :param branch: the active VCS branch for the masthead shell line (``None``
        outside a repo)
    :param variant_seed: the per-session seed picking the welcome card's mascot
        + tip; the same seed always yields the same pair
    :param whats_new: optional override for the welcome card's "What's new"
        notes; ``None`` → the shipped :data:`~.welcome.WHATS_NEW` copy
    :param verbose: whether to render the extra diagnostics fact
    :param quiet: suppress the big wordmark + panels (manual toggle)
    :param compact: auto-condensed repeat-launch one-liner
    :param account: the signed-in account label for the welcome line (the TS
        ``name`` prop; renamed — ``name`` is the Textual widget identity)
    :param sweep: the resolved static colour-sweep on/off decision (accepted
        for call-site compatibility; the saffron card paints from theme roles)
    :param startup: the gathered session resources (accepted for compatibility;
        the saffron card does not render the old Startup Map panel)
    :param notices: out-of-band lines drawn above the card / masthead
    :param changelog: the changelog survey shown on a version bump
    :param columns: the laid-out width panels and dividers size against
    """
    notice_list = tuple(notices) if notices is not None else ()
    lines: list[Text] = list(_notice_lines(theme, notice_list))

    # The condensed one-liner: the manual quiet toggle *or* an auto-condensed
    # repeat launch. Both collapse to the same compact header.
    if quiet or compact:
        header = Text()
        if compact:
            header.append_text(theme.color("accent", _COMPACT_EMBLEM[:2]))
            header.append_text(theme.color("customMessage", _COMPACT_EMBLEM[2:]))
            header.append("  ")
        brand = theme.color("accent", BRAND)
        brand.stylize("bold")
        header.append_text(brand)
        header.append("  ")
        header.append_text(theme.muted(f"v{version}"))
        header.append("  ")
        header.append_text(theme.dim(model_id))
        lines.append(header)
        lines.append(_welcome_text(theme, account, tone="muted"))
        if changelog is not None:
            lines.extend(_changelog_lines(theme, changelog, columns))
        return Text("\n").join(lines)

    # Once the conversation has begun the welcome card gives way to the chat
    # masthead: the shell line, the INDUS CODE wordmark, the brand/version and
    # welcome lines, and the Session panel.
    if started:
        lines.extend(
            _masthead_lines(
                theme,
                account=account,
                model_id=model_id,
                workspace=workspace,
                version=version,
                branch=branch,
                verbose=verbose,
                columns=columns,
            )
        )
        if changelog is not None:
            lines.extend(_changelog_lines(theme, changelog, columns))
        return Text("\n").join(lines)

    # Fresh session: the saffron welcome card.
    lines.extend(
        _welcome_card_lines(
            theme,
            account=account,
            model_id=model_id,
            workspace=workspace,
            version=version,
            variant_seed=variant_seed,
            whats_new=whats_new if whats_new is not None else (),
            columns=columns,
        )
    )
    if changelog is not None:
        lines.extend(_changelog_lines(theme, changelog, columns))

    return Text("\n").join(lines)


class Banner(Static):
    """The console masthead as one persistent ``Static``.

    All inputs are reactive so the surface can re-skin the banner on a scheme
    switch (live theme preview) or late-arriving startup data; the widget
    re-renders its prebuilt ``Text`` in place. The Ink root's
    ``marginBottom={1}`` becomes widget margin.
    """

    DEFAULT_CSS = """
    Banner {
        width: 1fr;
        height: auto;
    }
    """

    theme: reactive[InkThemeAdapter | None] = reactive(None, layout=True)
    model_id: reactive[str] = reactive("", layout=True)
    workspace: reactive[str] = reactive("", layout=True)
    version: reactive[str] = reactive("", layout=True)
    started: reactive[bool] = reactive(False, layout=True)
    branch: reactive[str | None] = reactive(None, layout=True)
    variant_seed: reactive[int] = reactive(0, layout=True)
    whats_new: reactive[tuple[str, ...]] = reactive((), layout=True)
    verbose: reactive[bool] = reactive(False, layout=True)
    quiet: reactive[bool] = reactive(False, layout=True)
    compact: reactive[bool] = reactive(False, layout=True)
    account: reactive[str | None] = reactive(None, layout=True)
    sweep: reactive[bool] = reactive(False, layout=True)
    startup: reactive[StartupMap | None] = reactive(None, layout=True)
    notices: reactive[tuple[StartupNotice, ...]] = reactive((), layout=True)
    changelog: reactive[StartupChangelog | None] = reactive(None, layout=True)

    def __init__(
        self,
        theme: InkThemeAdapter,
        *,
        model_id: str,
        workspace: str,
        version: str,
        started: bool = False,
        branch: str | None = None,
        variant_seed: int = 0,
        whats_new: Sequence[str] | None = None,
        verbose: bool = False,
        quiet: bool = False,
        compact: bool = False,
        account: str | None = None,
        sweep: bool = False,
        startup: StartupMap | None = None,
        notices: Sequence[StartupNotice] | None = None,
        changelog: StartupChangelog | None = None,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
        disabled: bool = False,
    ) -> None:
        super().__init__("", name=name, id=id, classes=classes, disabled=disabled)
        self.set_reactive(Banner.theme, theme)
        self.set_reactive(Banner.model_id, model_id)
        self.set_reactive(Banner.workspace, workspace)
        self.set_reactive(Banner.version, version)
        self.set_reactive(Banner.started, started)
        self.set_reactive(Banner.branch, branch)
        self.set_reactive(Banner.variant_seed, variant_seed)
        self.set_reactive(
            Banner.whats_new, tuple(whats_new) if whats_new is not None else ()
        )
        self.set_reactive(Banner.verbose, verbose)
        self.set_reactive(Banner.quiet, quiet)
        self.set_reactive(Banner.compact, compact)
        self.set_reactive(Banner.account, account)
        self.set_reactive(Banner.sweep, sweep)
        self.set_reactive(Banner.startup, startup)
        self.set_reactive(Banner.notices, tuple(notices) if notices is not None else ())
        self.set_reactive(Banner.changelog, changelog)
        # Ink: <Box flexDirection="column" marginBottom={1}>
        self.styles.margin = (0, 0, 1, 0)

    def render(self) -> RenderableType:
        theme = self.theme
        if theme is None:
            return Text("")
        columns = self.size.width or 80
        return build_banner_text(
            theme,
            model_id=self.model_id,
            workspace=self.workspace,
            version=self.version,
            started=self.started,
            branch=self.branch,
            variant_seed=self.variant_seed,
            whats_new=self.whats_new,
            verbose=self.verbose,
            quiet=self.quiet,
            compact=self.compact,
            account=self.account,
            sweep=self.sweep,
            startup=self.startup,
            notices=self.notices,
            changelog=self.changelog,
            columns=columns,
        )
