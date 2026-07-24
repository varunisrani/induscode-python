"""Saffron picker boards — the themed ``/settings`` and ``/model`` overlays.

Port of TS ``src/console/overlays/boards.tsx`` onto the Python dialog stack.
The framework ships plain (un-themed) :class:`~indusagi.react_ink.SettingsDialog`
/ :class:`~indusagi.react_ink.ModelDialog` (a ``Search:`` label over a Textual
:class:`~textual.widgets.Input` plus an ``OptionList`` highlight bar). These
boards are the console's own theme-aware *replacements* for those two pickers,
drawn to the "IndusCode Saffron · Settings · Config" design — a saffron tab-pill
header, a teal-bordered search box with a magnifier and a block caret, a
two-column list whose selected row carries a saffron ``›`` cursor (and is bold)
and whose values are tinted by kind (on/true → green, off/false → dim,
everything else → teal), a windowed ``↓ N more`` hint, and a key-hint footer.

Two layers, mirroring the TS file:

* **Pure presentation helpers** — :func:`_truncate`, :func:`_tab_pill`,
  :func:`_paint_value`, :func:`_window_around`, :func:`_search_box`,
  :func:`_more_hint`, plus the row/body builders
  (:func:`build_model_board_body` / :func:`build_settings_board_body`). These
  are the Rich-:class:`~rich.text.Text` ports of the TS module-level builders
  and ``BoardShell`` body; they carry every colour decision and are unit-tested
  directly.
* **Custom modal screens** — :class:`SettingsBoard` / :class:`ModelBoard` are
  hand-rolled :class:`~textual.screen.ModalScreen` overlays (not subclasses of
  the framework dialogs), exactly as the TS boards hand-roll ``BoardShell``
  instead of extending the framework picker. Each owns a single retained
  :class:`~textual.widgets.Static` body that re-renders on every keystroke (the
  ``agents_view`` idiom), captures keys directly (filter-as-you-type, wrapping
  ``↑``/``↓``, ``←``/``→``/``↵`` value cycling, ``Ctrl+U`` clear, ``Esc``
  close), and reuses only the framework's pure filter/navigation helpers
  (:func:`~indusagi.react_ink.utils.selection_dialog.matches_search_query` /
  :func:`~indusagi.react_ink.utils.selection_dialog.wrap_selection_index` and
  the settings :func:`~indusagi.react_ink.components.dialogs.settings.get_next_value`).

All colour comes through the framework :class:`~indusagi.react_ink.ThemeAdapter`
the overlay flow already holds (``services.theme.adapter``), so the boards
recolour with the active scheme; the one raw-hex touch is the tab-pill (dark
text on the accent fill), which has no dark-on-accent theme role to resolve
against — the accent hex is read off ``adapter.colors`` with a saffron fallback.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

from rich.console import Group
from rich import box as rich_box
from rich.panel import Panel
from rich.style import Style
from rich.text import Text
from textual import events
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Static

from indusagi.react_ink import InkThemeAdapter
from indusagi.react_ink.components.dialogs.frame import DialogFrame
from indusagi.react_ink.components.dialogs.model import matches_model
from indusagi.react_ink.components.dialogs.settings import get_next_value
from indusagi.react_ink.utils.selection_dialog import (
    matches_search_query,
    wrap_selection_index,
)

if TYPE_CHECKING:
    from rich.console import RenderableType
    from textual.app import ComposeResult

    from indusagi.llmgateway.contract.model_card import ModelCard
    from indusagi.react_ink import SettingsDialogItem

__all__ = [
    "ModelBoard",
    "SettingsBoard",
    "_paint_value",
    "_search_box",
    "_tab_pill",
    "_truncate",
    "_window_around",
    "build_model_board_body",
    "build_settings_board_body",
]


# ---------------------------------------------------------------------------
# Shared presentation helpers (ports of the TS module-level builders)
# ---------------------------------------------------------------------------

#: The accent fill used for the tab-pill when the theme exposes no accent key
#: (the TS ``"#f7a23f"`` fallback — the console's signature saffron).
_ACCENT_FALLBACK = "#f7a23f"

#: The dark ink the tab-pill paints over the accent fill (TS ``"#1a120a"``).
_PILL_INK = "#1a120a"

#: The value tokens that read as "on" (green) and "off" (dim), lower-cased.
_ON_TOKENS = frozenset({"on", "true", "yes", "enabled"})
_OFF_TOKENS = frozenset({"off", "false", "no", "disabled"})

#: The fixed label column width before the value column in the settings list.
SETTINGS_LABEL_WIDTH = 34


def _truncate(text: str, width: int) -> str:
    """Truncate ``text`` to ``width`` cells, marking the cut with an ellipsis.

    Port of the TS ``truncate``: a label that already fits is returned
    unchanged; ``width <= 1`` slices hard (no room for the ellipsis); otherwise
    the last cell becomes ``…``.
    """
    if len(text) <= width:
        return text
    if width <= 1:
        return text[:width]
    return f"{text[: width - 1]}…"


def _accent(adapter: InkThemeAdapter) -> str:
    """The resolved accent hex (saffron fallback) — the boards' signature fill."""
    return adapter.colors.get("accent") or _ACCENT_FALLBACK


def _tab_pill(adapter: InkThemeAdapter, text: str) -> Text:
    """The active-section tab pill: dark ink on the saffron accent fill.

    Port of the TS ``tabPill`` — the design's selected tab drawn as
    ``chalk.bgHex(accent).hex("#1a120a").bold(" Config ")``. The accent hex is
    read off the adapter's flat ``colors`` (falling back to the saffron
    :data:`_ACCENT_FALLBACK`); a colour Rich rejects degrades to bold accent
    text, matching the TS catch that fell back to ``theme.color("accent", …)``.
    """
    accent = _accent(adapter)
    try:
        return Text(f" {text} ", style=Style(bgcolor=accent, color=_PILL_INK, bold=True))
    except Exception:  # noqa: BLE001 - degrade exactly like the chalk try/catch
        painted = adapter.color("accent", text)
        painted.stylize("bold")
        return painted


def _paint_value(adapter: InkThemeAdapter, value: str) -> Text:
    """Tint a setting value by kind: on/true → green, off/false → dim, else teal.

    Port of the TS ``paintValue``: the comparison is on the trimmed, lower-cased
    token; the original ``value`` text is what gets painted (preserving its
    case). ``success`` is the green role, the adapter's ``dim`` is the off tone,
    and ``customMessage`` (the teal/card-accent role) is everything else.
    """
    token = value.strip().lower()
    if token in _ON_TOKENS:
        return adapter.color("success", value)
    if token in _OFF_TOKENS:
        return adapter.dim(value)
    return adapter.color("customMessage", value)


def _visible_row_budget() -> int:
    """How many list rows fit, leaving room for header, search box, and footer.

    Port of the TS ``visibleRowBudget`` — sized off the live terminal height
    with a floor of six rows, matching the TS ``Math.max(6, rows - 18)``.
    """
    try:
        import shutil

        rows = shutil.get_terminal_size((80, 24)).lines
    except Exception:  # noqa: BLE001 - a sizing fault falls back to the TS default
        rows = 24
    return max(6, rows - 18)


def _window_around(total: int, selected_index: int) -> tuple[int, int, int]:
    """The window of list indices around the selection, plus the rows below it.

    Port of the TS ``windowAround``: returns ``(start, budget, below)`` where
    ``start`` is the first visible row, ``budget`` the visible-row count, and
    ``below`` how many rows fall past the window (the ``↓ N more`` count). The
    window is centred on the selection but clamped so it never scrolls past the
    final page.
    """
    budget = _visible_row_budget()
    start = max(0, min(selected_index - budget // 2, max(0, total - budget)))
    below = max(0, total - (start + budget))
    return start, budget, below


def _search_box(adapter: InkThemeAdapter, query: str, placeholder: str) -> Text:
    """The teal search-box content: magnifier, live query, block caret.

    Port of the TS ``SearchBox`` content (the round teal border itself is drawn
    by :func:`_search_panel`; this builds the inline text). A leading ``⌕``
    magnifier in the teal ``customMessage`` role, then either the live query in
    the text colour followed by an inverse block caret, or — when the query is
    empty — the block caret followed by the dim placeholder.
    """
    line = adapter.color("customMessage", "⌕  ")
    caret = Text(" ", style=Style(reverse=True))
    if len(query) > 0:
        line.append_text(adapter.color("text", query))
        line.append_text(caret)
    else:
        line.append_text(caret)
        line.append_text(adapter.dim(f" {placeholder}"))
    return line


def _search_panel(adapter: InkThemeAdapter, query: str, placeholder: str) -> Panel:
    """The TS teal round-bordered search box: :func:`_search_box` in a Panel.

    The TS ``SearchBox`` is a ``<Box borderStyle="round" borderColor={teal}
    paddingX={1}>``; the Rich :class:`~rich.panel.Panel` with the rounded box
    and the ``customMessage`` (teal) border colour is its terminal twin.
    """
    teal = adapter.colors.get("customMessage") or _ACCENT_FALLBACK
    return Panel(
        _search_box(adapter, query, placeholder),
        box=rich_box.ROUNDED,
        border_style=teal,
        padding=(0, 1),
        expand=True,
    )


def _more_hint(adapter: InkThemeAdapter, below: int) -> Text | None:
    """The dim ``↓ N more below`` window hint, or ``None`` when nothing's below.

    Port of the TS ``below > 0 ? … : null`` slot in ``BoardShell``.
    """
    if below <= 0:
        return None
    return adapter.dim(f"↓ {below} more below")


def _cursor(adapter: InkThemeAdapter, selected: bool) -> Text:
    """The two-cell selection gutter: a saffron ``›`` when selected, else blank.

    Port of the TS ``<Box width={2}>`` cursor column (``theme.color("accent",
    "›")`` on the selected row).
    """
    if selected:
        marker = adapter.color("accent", "›")
        marker.append(" ")
        return marker
    return Text("  ")


# ---------------------------------------------------------------------------
# Row + body builders (ports of the TS list rows and the BoardShell body)
# ---------------------------------------------------------------------------

#: The footer key-hint lines (TS ``BoardShell`` ``hint`` props, verbatim).
_SETTINGS_HINT = (
    "Type to filter  ·  ↑/↓ select  ·  ←/→ or ↵ change  ·  Ctrl+U clear  ·  Esc close"
)
_MODEL_HINT = "Type to filter  ·  ↑/↓ select  ·  ↵ choose  ·  Ctrl+U clear  ·  Esc close"

#: The search-box placeholders (TS ``BoardShell`` ``placeholder`` props).
_SETTINGS_PLACEHOLDER = "Search settings…"
_MODEL_PLACEHOLDER = "Search models by provider, id, or name…"


def _model_search_text(model: "ModelCard") -> str:
    """The haystack the model query matches: ``"{provider} {id} {name}"``."""
    return f"{model.provider} {model.id} {model.display_name or ''}"


def _filter_models(models: Sequence["ModelCard"], query: str) -> list["ModelCard"]:
    """The models matching ``query`` (TS ``models.filter(modelMatches)``)."""
    return [model for model in models if matches_model(model, query)]


def _settings_search_text(item: "SettingsDialogItem") -> str:
    """The haystack a settings row matches (TS ``"{label} {desc} {value} {…}"``)."""
    return f"{item.label} {item.description} {item.value} {' '.join(item.values)}"


def _filter_settings(
    items: Sequence["SettingsDialogItem"], query: str
) -> list["SettingsDialogItem"]:
    """The settings rows matching ``query`` (TS ``items.filter(matches)``)."""
    return [item for item in items if matches_search_query(_settings_search_text(item), query)]


def _model_row(adapter: InkThemeAdapter, model: "ModelCard", selected: bool) -> Text:
    """One model row: ``› provider/id  name`` (bold id when selected).

    Port of the TS ``ModelBoard`` row — the cursor gutter, ``provider/id`` in
    the text colour (bold on the selected row), then the dim display name; no
    curated ``★`` gutter (these are the picker pool).
    """
    row = _cursor(adapter, selected)
    ident = adapter.color("text", f"{model.provider}/{model.id}")
    if selected:
        ident.stylize("bold")
    row.append_text(ident)
    if model.display_name:
        row.append_text(adapter.dim(f"  {model.display_name}"))
    return row


def _settings_row(adapter: InkThemeAdapter, item: "SettingsDialogItem", selected: bool) -> Text:
    """One settings row: ``› label(34)value`` (bold label when selected, tinted value).

    Port of the TS ``SettingsBoard`` row — the cursor gutter, the fixed-width
    label column in the text colour (bold on the selected row), then the value
    tinted by kind.
    """
    row = _cursor(adapter, selected)
    label = _truncate(item.label, SETTINGS_LABEL_WIDTH - 1).ljust(SETTINGS_LABEL_WIDTH)
    label_text = adapter.color("text", label)
    if selected:
        label_text.stylize("bold")
    row.append_text(label_text)
    row.append_text(_paint_value(adapter, item.value))
    return row


def build_model_board_body(
    adapter: InkThemeAdapter,
    models: Sequence["ModelCard"],
    query: str,
    selected_index: int,
) -> "RenderableType":
    """The ``/model`` board body: search box, filtered list, ``↓ N more`` hint.

    Port of the TS ``ModelBoard`` ``BoardShell`` body. The tab-pill title and
    footer hint are drawn by the hosting :class:`DialogFrame`; this stacks the
    teal search box, the windowed model list (saffron ``›`` on the selected
    row), and the dim overflow hint.
    """
    filtered = _filter_models(models, query)
    blocks: list["RenderableType"] = [_search_panel(adapter, query, _MODEL_PLACEHOLDER)]
    if not filtered:
        blocks.append(adapter.muted("No models matched the search."))
        return Group(*blocks)

    selected = selected_index if 0 <= selected_index < len(filtered) else 0
    start, budget, below = _window_around(len(filtered), selected)
    for offset, model in enumerate(filtered[start : start + budget]):
        blocks.append(_model_row(adapter, model, start + offset == selected))
    hint = _more_hint(adapter, below)
    if hint is not None:
        blocks.append(hint)
    return Group(*blocks)


def build_settings_board_body(
    adapter: InkThemeAdapter,
    items: Sequence["SettingsDialogItem"],
    query: str,
    selected_index: int,
) -> "RenderableType":
    """The ``/settings`` board body: search box, filtered list, hint, detail line.

    Port of the TS ``SettingsBoard`` ``BoardShell`` body. The tab-pill title and
    footer hint are drawn by the hosting :class:`DialogFrame`; this stacks the
    teal search box, the windowed settings list (saffron ``›`` on the selected
    row, value tinted by kind), the dim overflow hint, and — for the selected
    row — the muted ``description  ·  a / b / c`` detail line.
    """
    blocks: list["RenderableType"] = [_search_panel(adapter, query, _SETTINGS_PLACEHOLDER)]
    if not items:
        blocks.append(adapter.muted("No settings are available."))
        return Group(*blocks)

    filtered = _filter_settings(items, query)
    if not filtered:
        blocks.append(adapter.muted("No settings matched the search."))
        return Group(*blocks)

    selected = selected_index if 0 <= selected_index < len(filtered) else 0
    start, budget, below = _window_around(len(filtered), selected)
    for offset, item in enumerate(filtered[start : start + budget]):
        blocks.append(_settings_row(adapter, item, start + offset == selected))
    hint = _more_hint(adapter, below)
    if hint is not None:
        blocks.append(hint)

    chosen = filtered[selected]
    detail = f"{chosen.description}  ·  {' / '.join(chosen.values)}"
    blocks.append(adapter.muted(detail))
    return Group(*blocks)


# ---------------------------------------------------------------------------
# Custom modal screens — hand-rolled boards (the TS BoardShell, not a subclass)
# ---------------------------------------------------------------------------


class _BoardBody(Static):
    """The board's body as one retained ``Static`` that re-renders on every
    keystroke (a query edit, a selection move, a value cycle) — the TS boards
    re-rendered the whole ``BoardShell`` body the same way. The ``revision``
    reactive is bumped by the owning screen to force the re-render; the body
    reads the live query / selection / items off that screen."""

    DEFAULT_CSS = """
    _BoardBody {
        width: 1fr;
        height: auto;
    }
    """

    revision: reactive[int] = reactive(0, layout=True)

    def __init__(self, screen: "_SaffronBoard") -> None:
        super().__init__("")
        self._screen = screen

    def render(self) -> "RenderableType":
        return self._screen.build_body()


class _SaffronBoard(ModalScreen[Any]):
    """Shared chrome + key plumbing for the saffron boards.

    Hosts the body inside a :class:`DialogFrame` whose title is restyled to the
    saffron tab-pill and whose border takes the accent colour (the footer is the
    dim key-hint line). Owns the query / selection state and the
    filter-as-you-type key surface; subclasses supply the filtered list, the
    body renderable, and the commit semantics.
    """

    DEFAULT_CSS = """
    _SaffronBoard {
        align: center middle;
    }
    """

    _title: str = ""
    _footer_hint: str = ""

    def __init__(
        self,
        adapter: InkThemeAdapter,
        *,
        initial_query: str = "",
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self._adapter = adapter
        self._query = initial_query
        self._selected_index = 0
        self._body: _BoardBody | None = None

    # -- subclass hooks ------------------------------------------------------

    def filtered_count(self) -> int:
        """The number of rows currently passing the search filter."""
        raise NotImplementedError

    def build_body(self) -> "RenderableType":
        """The body renderable for the current query / selection."""
        raise NotImplementedError

    async def commit(self) -> None:
        """``↵`` / ``→`` on a row (select a model, cycle a setting forward)."""

    async def commit_back(self) -> None:
        """``←`` on a row (cycle a setting backward); a no-op for the model board."""

    # -- composition ---------------------------------------------------------

    def compose(self) -> "ComposeResult":
        self._body = _BoardBody(self)
        with DialogFrame(title=self._title, footer=self._adapter.dim(self._footer_hint)):
            yield self._body

    def on_mount(self) -> None:
        # Restyle the framework frame to the saffron design: tab-pill title and
        # accent border (the footer was already supplied as the dim hint).
        try:
            frame = self.query_one(DialogFrame)
        except Exception:  # noqa: BLE001 - never crash the overlay over chrome
            return
        if frame._title_static is not None:  # noqa: SLF001 - intentional chrome swap
            frame._title_static.update(_tab_pill(self._adapter, self._title))  # noqa: SLF001
        try:
            frame.styles.border = ("round", _accent(self._adapter))
        except Exception:  # noqa: BLE001
            pass

    # -- state / re-render ---------------------------------------------------

    def _rerender(self) -> None:
        if self._body is not None:
            self._body.revision += 1

    def _set_query(self, query: str) -> None:
        # TS: every query edit resets the selection to the first row.
        self._query = query
        self._selected_index = 0
        self._rerender()

    def _move(self, direction: int) -> None:
        count = self.filtered_count()
        if count <= 0:
            return
        self._selected_index = wrap_selection_index(
            min(self._selected_index, count - 1), direction, count
        )
        self._rerender()

    # -- key surface (the TS ``useInput`` body) ------------------------------

    async def on_key(self, event: events.Key) -> None:
        key = event.key
        if key == "escape":
            event.stop()
            self.dismiss(None)
            return
        if key == "up":
            event.stop()
            self._move(-1)
            return
        if key == "down":
            event.stop()
            self._move(1)
            return
        if key == "left":
            event.stop()
            await self.commit_back()
            return
        if key in ("right", "enter"):
            event.stop()
            await self.commit()
            return
        if key == "backspace":
            event.stop()
            self._set_query(self._query[:-1])
            return
        if key == "ctrl+u":
            event.stop()
            self._set_query("")
            return
        if event.is_printable and event.character is not None:
            event.stop()
            self._set_query(self._query + event.character)


class ModelBoard(_SaffronBoard):
    """The saffron ``/model`` board.

    A hand-rolled :class:`~textual.screen.ModalScreen` (mirroring the TS
    ``ModelBoard``): a filterable model list in the design's look. ``↑``/``↓``
    move (wrapping), ``↵`` selects, typing filters, ``Ctrl+U`` clears, ``Esc``
    closes. Dismisses with the chosen :class:`~indusagi.llmgateway.contract.model_card.ModelCard`
    on Enter, or ``None`` on Esc.
    """

    _footer_hint = _MODEL_HINT

    def __init__(
        self,
        adapter: InkThemeAdapter,
        models: Sequence["ModelCard"] | None = None,
        *,
        search: str | None = None,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(
            adapter,
            initial_query=search or "",
            name=name,
            id=id,
            classes=classes,
        )
        self._title = "Models"
        self._models: list["ModelCard"] = list(models) if models is not None else []

    def filtered_count(self) -> int:
        return len(_filter_models(self._models, self._query))

    def build_body(self) -> "RenderableType":
        return build_model_board_body(
            self._adapter, self._models, self._query, self._selected_index
        )

    async def commit(self) -> None:
        # ``↵`` selects the highlighted model (``→`` lands here too — harmless,
        # the model board has no value to cycle).
        filtered = _filter_models(self._models, self._query)
        if 0 <= self._selected_index < len(filtered):
            self.dismiss(filtered[self._selected_index])


class SettingsBoard(_SaffronBoard):
    """The saffron ``/settings`` board.

    A hand-rolled :class:`~textual.screen.ModalScreen` (mirroring the TS
    ``SettingsBoard``): a filterable, value-cycling settings list in the
    design's look. ``↑``/``↓`` move (wrapping), ``←``/``→`` or ``↵`` cycle the
    highlighted value (committing via the row's ``on_change`` and mutating it in
    place), typing filters, ``Ctrl+U`` clears, ``Esc`` closes. Dismisses with
    ``None`` (the value writes happen as a side effect of cycling).
    """

    _footer_hint = _SETTINGS_HINT

    def __init__(
        self,
        adapter: InkThemeAdapter,
        items: Sequence["SettingsDialogItem"],
        *,
        name: str | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(adapter, name=name, id=id, classes=classes)
        self._title = "Settings"
        self._items: list["SettingsDialogItem"] = list(items)

    def filtered_count(self) -> int:
        return len(_filter_settings(self._items, self._query))

    def build_body(self) -> "RenderableType":
        return build_settings_board_body(
            self._adapter, self._items, self._query, self._selected_index
        )

    async def _cycle(self, direction: int) -> None:
        """Step the highlighted row's value and commit via ``on_change``.

        Port of the TS ``cycle``: the next choice is computed with wrap-around,
        a same-value step is a no-op, and the change is awaited (``on_change``
        may return an awaitable) before the row is mutated and re-rendered. The
        filtered set is intentionally not recomputed mid-edit so the cursor
        stays put (the TS host re-rendered with updated items).
        """
        import inspect

        filtered = _filter_settings(self._items, self._query)
        if not (0 <= self._selected_index < len(filtered)):
            return
        item = filtered[self._selected_index]
        next_value = get_next_value(item.values, item.value, direction)
        if next_value is None or next_value == item.value:
            return
        result = item.on_change(next_value)
        if inspect.isawaitable(result):
            await result
        item.value = next_value
        self._rerender()

    async def commit(self) -> None:
        # ``↵`` / ``→`` cycle the value forward (Enter never dismisses — the
        # board closes on Esc only).
        await self._cycle(1)

    async def commit_back(self) -> None:
        # ``←`` cycles the value backward.
        await self._cycle(-1)
