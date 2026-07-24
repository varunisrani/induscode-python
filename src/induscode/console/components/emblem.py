"""Emblem — the two-tone block monogram that sits to the left of the wordmark.

Port of TS ``src/console/components/Emblem.tsx``. Before this, the masthead
was lettering alone — the "INDUS CODE" wordmark *was* the whole identity,
painted in one flat accent. The emblem gives the brand a *mark*: a small
fixed-width block glyph built from the box quadrant family
(``▛ ▜ ▙ ▟ ▝ ▘ ▗ ▖ █ ▓``), split per row into a bright "fill" span and a dim
"shadow" span so it reads as a single solid shape lit from one corner. The
fill is the primary accent; the shadow is the secondary accent — the two
distinct palette hues the scheme already carries — so the mark is genuinely
two-tone rather than a single colour with a darker edge.

It is purely presentational: a fixed glyph grid tinted through the framework
:class:`~indusagi.react_ink.ThemeAdapter` at render time, no state beyond the
reactive inputs, no side effects, no props beyond the theme and an optional
row-colour override the banner uses to fold the emblem's fill into a frozen
colour-sweep.

Port shape (analysis 02 §7): the Ink ``Box``-per-row column becomes one
:class:`~textual.widgets.Static` whose ``render()`` returns a prebuilt
:class:`rich.text.Text`; the per-row fill/shadow ``<Text>`` spans become Rich
style spans on that one renderable (``chalk.hex`` → ``rich.style.Style
(color=…)``). The pure builders are exported so the banner can lay the emblem
beside the wordmark row-by-row without mounting this widget.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Sequence

from rich.color import ColorParseError
from rich.console import RenderableType
from rich.style import Style
from rich.text import Text
from textual.reactive import reactive
from textual.widgets import Static

if TYPE_CHECKING:
    from indusagi.react_ink import InkThemeAdapter

__all__ = [
    "EMBLEM_HEIGHT",
    "Emblem",
    "build_emblem_text",
    "emblem_row_texts",
    "paint_hex",
]


@dataclass(frozen=True, slots=True)
class _EmblemRow:
    """One emblem row, split into the lit "fill" portion and the shadowed
    portion.

    Every row carries the same total glyph width so the column is
    rectangular; either span may be empty when a row is wholly lit or wholly
    in shadow.
    """

    # The brightly-lit portion of the row, painted in the primary accent.
    fill: str
    # The shadowed portion of the row, painted in the secondary accent.
    shadow: str


#: The emblem glyph grid: a six-row block monogram from the box quadrant
#: family.
#:
#: Read top-to-bottom it is a solid rounded block with a lit upper-left face
#: and a shadowed lower-right face — the fill/shadow split per row is what
#: gives the two-tone, lit-from-a-corner look. Five glyphs wide on every row
#: so the column is rectangular and aligns with the wordmark beside it.
_EMBLEM_ROWS: Final[tuple[_EmblemRow, ...]] = (
    _EmblemRow(fill="▛▀▀▜", shadow="▖"),
    _EmblemRow(fill="▌█▓", shadow="▝▌"),
    _EmblemRow(fill="▌█▓", shadow=" ▌"),
    _EmblemRow(fill="▌█▓", shadow="▗▌"),
    _EmblemRow(fill="▌█", shadow="▓▟▘"),
    _EmblemRow(fill="▙▄", shadow="▄▟▘"),
)

#: How many terminal rows the emblem occupies (its glyph-grid height).
EMBLEM_HEIGHT: Final[int] = len(_EMBLEM_ROWS)


def paint_hex(hex_color: str, text: str) -> Text:
    """Paint ``text`` in a raw ``#rrggbb`` hex, falling back to the unpainted
    text if Rich rejects the colour — used for the optional colour-sweep,
    whose per-row hexes do not exist as theme colour-keys.

    The TS source wrapped ``chalk.hex`` in a try/catch; Rich parses colours
    eagerly in ``Style.__init__`` and raises :class:`ColorParseError` for
    garbage, which degrades to unstyled text exactly like chalk did.
    """
    try:
        return Text(text, style=Style(color=hex_color))
    except ColorParseError:
        return Text(text)


def emblem_row_texts(
    theme: InkThemeAdapter,
    row_colors: Sequence[str] | None = None,
) -> tuple[Text, ...]:
    """The emblem as one prebuilt :class:`rich.text.Text` per glyph row.

    Each row paints its fill span in the accent role (or the supplied sweep
    colour for that row) and its shadow span in the secondary
    ``customMessage`` role, so the monogram reads as one solid mark with a
    lit and a shadowed face. The banner consumes these to lay the emblem
    beside the wordmark row-by-row.

    :param theme: the framework adapter that turns roles into colours
    :param row_colors: optional per-row fill colour (a ``#rrggbb`` hex),
        indexed by row — the banner's frozen colour-sweep. Absent rows fall
        back to the accent role; the shadow keeps the secondary accent so
        the mark stays two-tone.
    """
    rows: list[Text] = []
    for index, row in enumerate(_EMBLEM_ROWS):
        sweep = row_colors[index] if row_colors is not None and index < len(row_colors) else None
        fill = paint_hex(sweep, row.fill) if sweep is not None else theme.color("accent", row.fill)
        line = Text()
        line.append_text(fill)
        line.append_text(theme.color("customMessage", row.shadow))
        rows.append(line)
    return tuple(rows)


def build_emblem_text(
    theme: InkThemeAdapter,
    row_colors: Sequence[str] | None = None,
) -> Text:
    """The whole two-tone emblem as a single prebuilt Rich ``Text``.

    The Ink column-of-rows becomes the rows of :func:`emblem_row_texts`
    joined by newlines — what the :class:`Emblem` widget renders.
    """
    return Text("\n").join(emblem_row_texts(theme, row_colors))


class Emblem(Static):
    """The two-tone block emblem as one persistent ``Static``.

    ``theme`` and ``row_colors`` are reactive, so a scheme switch (or the
    banner toggling the sweep) re-renders the mark in place; the glyph grid
    itself never changes.
    """

    DEFAULT_CSS = """
    Emblem {
        width: auto;
        height: auto;
    }
    """

    theme: reactive[InkThemeAdapter | None] = reactive(None, layout=True)
    row_colors: reactive[tuple[str, ...] | None] = reactive(None, layout=True)

    def __init__(
        self,
        theme: InkThemeAdapter,
        *,
        row_colors: Sequence[str] | None = None,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
        disabled: bool = False,
    ) -> None:
        super().__init__("", name=name, id=id, classes=classes, disabled=disabled)
        self.set_reactive(Emblem.theme, theme)
        self.set_reactive(
            Emblem.row_colors, tuple(row_colors) if row_colors is not None else None
        )

    def render(self) -> RenderableType:
        theme = self.theme
        if theme is None:
            return Text("")
        return build_emblem_text(theme, self.row_colors)
