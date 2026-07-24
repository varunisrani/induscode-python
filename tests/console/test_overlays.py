"""Console overlays — the ModalKind router as push_screen flows (M5 wave 2).

Port of the TS overlay behaviours (``src/console/overlays/*.tsx``) onto the
Python dialog-API inversion (analysis 02 risk 1): the always-mounted group
components became awaited ``push_screen_wait`` flows returning a typed
``OverlayOutcome``, so most of the surface is *flow logic* testable without
a full app:

- the router table's key coverage over the closed ``MODAL_KINDS`` set
  (cross-cutting rule 1);
- the pure mapping functions — catalog ``ModelCardRef`` → framework
  ``ModelCard``, ``SavedSession``/``BranchNode``/``PriorTurn`` → dialog
  options, settings rows, payload narrowing, OAuth state seeding;
- the no-app flow paths — service-less inertness and the scoped-models
  ``{"intent": "reset"}`` one-shot.

Plus four Textual Pilot scenarios driving a minimal App: model picker
select → ``conductor.select_model``; theme picker highlight live-previews
``app.theme`` and Esc restores (Enter commits + persists); the sign-in
api-key path persists into a fake vault.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, cast

from textual.app import App

from indusagi.react_ink import (
    LoginDialog,
    OAuthDialog,
    SettingsDialogItem,
    ThemeDialog,
)

from induscode.console.overlays.boards import ModelBoard, SettingsBoard

from induscode.console.contract import (
    MODAL_KINDS,
    OverlayServices,
    SchemeSet,
    StatusSet,
    ToggleImages,
    ToggleReasoning,
)
from induscode.console.overlays import (
    OVERLAY_HANDLERS,
    THEME_CHOICES,
    THEME_NAMES,
    OverlayOutcome,
    build_settings_items,
    card_catalog_id,
    list_model_refs,
    login_provider_rows,
    open_overlay,
    read_entry_mode,
    read_plugin_request,
    read_provider_id,
    read_requested_provider,
    read_scoped_payload,
    ref_to_card,
    saved_account_rows,
    seed_oauth_state,
    select_provider_model,
    to_session_info,
    to_tree_option,
    to_turn_option,
)
from induscode.console.theme import THEMES
from induscode.conductor import ModelCardRef
from induscode.launch import LoginProvider
from induscode.sessions import BranchNode, PriorTurn, SavedSession
from induscode.settings import PreferenceStore

# ---------------------------------------------------------------------------
# Fakes / builders
# ---------------------------------------------------------------------------

REFS: tuple[ModelCardRef, ...] = (
    ModelCardRef(
        id="anthropic/claude-x-1",
        provider="anthropic",
        modelId="claude-x-1",
        name="Claude X 1",
        reasoning=True,
    ),
    ModelCardRef(
        id="anthropic/claude-x-2",
        provider="anthropic",
        modelId="claude-x-2",
        name="Claude X 2",
        reasoning=True,
    ),
    ModelCardRef(
        id="openai/gpt-q",
        provider="openai",
        modelId="gpt-q",
        name="GPT Q",
        reasoning=False,
    ),
)


class FakeConductor:
    """The slice of the conductor surface the overlay flows drive, recorded."""

    def __init__(self, refs: tuple[ModelCardRef, ...] = REFS) -> None:
        self.refs = list(refs)
        self.selected: list[str] = []
        self.resumed: list[str] = []
        self.navigated: list[str] = []
        self.forked: list[str] = []

    def available_models(self) -> list[ModelCardRef]:
        return list(self.refs)

    def select_model(self, id: str) -> None:
        self.selected.append(id)

    async def resume(self, sessionId: str) -> None:
        self.resumed.append(sessionId)

    async def navigate_tree(self, nodeId: str) -> None:
        self.navigated.append(nodeId)

    async def fork(self, entryId: str) -> None:
        self.forked.append(entryId)


class FakeVault:
    """An in-memory AuthVault recording writes and removals."""

    def __init__(self, accounts: dict[str, list[str]] | None = None) -> None:
        self.accounts: dict[str, list[str]] = dict(accounts or {})
        self.api_keys: list[tuple[str, str, str, bool]] = []
        self.removed: list[tuple[str, str | None]] = []
        self.raise_on_list = False

    async def list_accounts(self, provider: str) -> list[str]:
        if self.raise_on_list:
            raise RuntimeError("vault unreadable")
        return list(self.accounts.get(provider, []))

    async def default_account(self, provider: str) -> str | None:
        return None

    async def put_api_key(
        self, provider: str, account: str, api_key: str, make_default: bool = False
    ) -> None:
        self.api_keys.append((provider, account, api_key, make_default))
        self.accounts.setdefault(provider, []).append(account)

    async def put_oauth(
        self, provider: str, account: str, credentials: object, make_default: bool = False
    ) -> None:  # pragma: no cover - not driven by these tests
        self.accounts.setdefault(provider, []).append(account)

    async def auth_kind(self, provider: str, account: str) -> None:
        return None

    async def read_usable_key(self, provider: str, account: str) -> str | None:
        return None

    async def remove(self, provider: str, account: str | None = None) -> bool:
        self.removed.append((provider, account))
        return True


def make_services(
    tmp_path: Path,
    *,
    conductor: object | None = None,
    settings: object | None = None,
    providers: tuple[LoginProvider, ...] = (),
    vault: object | None = None,
) -> OverlayServices:
    """A fully-populated OverlayServices over fakes + real leaf stores."""
    from induscode.sessions import SessionLibrary

    store = (
        settings
        if settings is not None
        else PreferenceStore.at_paths(tmp_path / "global.json", tmp_path / "project.json")
    )

    async def start_login(
        provider_id: str, callbacks: object, vault: object, account: str | None = None
    ) -> object:  # pragma: no cover - only the api-key path is driven here
        raise AssertionError("start_oauth_login must not run in this scenario")

    async def open_url(url: str) -> bool:
        return True

    return OverlayServices(
        conductor=cast(Any, conductor if conductor is not None else FakeConductor()),
        settings=cast(Any, store),
        sessions=SessionLibrary(sessions_dir=str(tmp_path / "sessions")),
        list_login_providers=lambda: list(providers),
        start_oauth_login=cast(Any, start_login),
        open_login_url=open_url,
        vault=cast(Any, vault if vault is not None else FakeVault()),
    )


#: A stand-in App for the flow paths that never touch the screen stack.
NO_APP: App[Any] = cast(App[Any], None)


class OverlayHarness(App[None]):
    """A minimal App with the four console schemes registered for preview."""

    def on_mount(self) -> None:
        for theme in THEMES.values():
            self.register_theme(theme.bundle.textual_theme)
        self.theme = "midnight"


async def wait_for_screen(pilot: Any, screen_type: type, tries: int = 40) -> None:
    for _ in range(tries):
        if isinstance(pilot.app.screen, screen_type):
            return
        await pilot.pause()
    raise AssertionError(
        f"{screen_type.__name__} never opened; active: {type(pilot.app.screen).__name__}"
    )


# ---------------------------------------------------------------------------
# Router table
# ---------------------------------------------------------------------------


class TestRouterTable:
    def test_covers_every_modal_kind(self) -> None:
        # Cross-cutting rule 1: the dispatch table's key set is exactly the
        # closed MODAL_KINDS vocabulary (12 kinds including "none").
        assert set(OVERLAY_HANDLERS) == set(MODAL_KINDS)
        assert len(OVERLAY_HANDLERS) == 12

    async def test_none_kind_settles_inert(self) -> None:
        outcome = await open_overlay(NO_APP, "none")
        assert outcome == OverlayOutcome(kind="none", events=())

    async def test_unknown_kind_settles_inert(self) -> None:
        outcome = await open_overlay(NO_APP, cast(Any, "telemetry"))
        assert outcome.kind == "telemetry"
        assert outcome.events == ()

    async def test_service_needing_kinds_are_inert_without_services(self) -> None:
        # Every kind but "plugin" (which renders without services) and "none"
        # returns before touching the app when no services are wired in.
        for kind in (
            "settings",
            "models",
            "scopedModels",
            "theme",
            "sessions",
            "tree",
            "userTurns",
            "signIn",
            "signOut",
            "oauth",
        ):
            outcome = await open_overlay(NO_APP, cast(Any, kind), None, None)
            assert outcome == OverlayOutcome(kind=cast(Any, kind), events=())


# ---------------------------------------------------------------------------
# Catalog → card mapping
# ---------------------------------------------------------------------------


class TestModelMapping:
    def test_ref_to_card_keeps_identity_label_and_reasoning(self) -> None:
        card = ref_to_card(REFS[0])
        assert card.id == "claude-x-1"
        assert card.provider == "anthropic"
        assert card.display_name == "Claude X 1"
        assert card.reasoning is True
        # Inert seeds the picker never consults.
        assert card.context_window == 0
        assert card.max_output_tokens == 0

    def test_card_catalog_id_round_trips_the_ref_id(self) -> None:
        for ref in REFS:
            assert card_catalog_id(ref_to_card(ref)) == ref.id

    def test_list_model_refs_tolerates_a_catalog_fault(self, tmp_path: Path) -> None:
        class Faulty:
            def available_models(self) -> list[ModelCardRef]:
                raise RuntimeError("catalog down")

        services = make_services(tmp_path, conductor=Faulty())
        assert list_model_refs(services) == []

    async def test_authenticated_providers_probes_the_vault(self, tmp_path: Path) -> None:
        from induscode.console.overlays import authenticated_providers

        vault = FakeVault(accounts={"anthropic": ["default"]})
        services = make_services(
            tmp_path,
            providers=(
                LoginProvider(id="anthropic", label="Anthropic", auth_kind="oauth"),
                LoginProvider(id="openai", label="OpenAI", auth_kind="apiKey"),
            ),
            vault=vault,
        )
        assert await authenticated_providers(services) == {"anthropic"}

    async def test_authenticated_providers_skips_unreadable_vaults(
        self, tmp_path: Path
    ) -> None:
        from induscode.console.overlays import authenticated_providers

        vault = FakeVault(accounts={"anthropic": ["default"]})
        vault.raise_on_list = True
        services = make_services(
            tmp_path,
            providers=(LoginProvider(id="anthropic", label="Anthropic", auth_kind="oauth"),),
            vault=vault,
        )
        assert await authenticated_providers(services) == set()


# ---------------------------------------------------------------------------
# Scoped-models payload + reset one-shot
# ---------------------------------------------------------------------------


class TestScopedModels:
    def test_payload_narrowing(self) -> None:
        assert read_scoped_payload(None) == {}
        assert read_scoped_payload("junk") == {}
        assert read_scoped_payload({"focus": "summary"}) == {"focus": "summary"}
        assert read_scoped_payload({"intent": "reset"}) == {"intent": "reset"}
        # Unknown values are dropped, not passed through.
        assert read_scoped_payload({"focus": "details", "intent": "wipe"}) == {}

    async def test_reset_intent_clears_persists_and_reports(self, tmp_path: Path) -> None:
        store = PreferenceStore.at_paths(tmp_path / "g.json", tmp_path / "p.json")
        store.set("enabledModels", ["anthropic/claude-x-1"])
        store.save()
        services = make_services(tmp_path, settings=store)

        outcome = await open_overlay(NO_APP, "scopedModels", {"intent": "reset"}, services)

        assert tuple(store.get("enabledModels")) == ()
        assert len(outcome.events) == 1
        event = outcome.events[0]
        assert isinstance(event, StatusSet)
        assert event.status.kind == "info"
        assert event.status.text == "Per-scope model overrides cleared."
        # Persisted: a fresh store at the same paths reads the cleared value.
        fresh = PreferenceStore.at_paths(tmp_path / "g.json", tmp_path / "p.json")
        assert tuple(fresh.get("enabledModels")) == ()

    async def test_reset_intent_reports_a_persistence_fault(self, tmp_path: Path) -> None:
        class FaultyStore:
            def set(self, key: str, value: object) -> None:
                raise RuntimeError("disk full")

        services = make_services(tmp_path, settings=FaultyStore())
        outcome = await open_overlay(NO_APP, "scopedModels", {"intent": "reset"}, services)
        assert len(outcome.events) == 1
        event = outcome.events[0]
        assert isinstance(event, StatusSet)
        assert event.status.kind == "error"
        assert event.status.text == "Could not clear per-scope model overrides."


# ---------------------------------------------------------------------------
# Session shape mappers
# ---------------------------------------------------------------------------


class TestSessionMapping:
    def test_to_session_info_maps_every_field(self) -> None:
        row = SavedSession(
            id="abc",
            path="/tmp/abc.ndjson",
            name="My session",
            lastModified=1_700_000_000_000.0,
            size=420,
            messageCount=7,
            preview="hello there",
        )
        info = to_session_info(row)
        assert info.id == "abc"
        assert info.path == "/tmp/abc.ndjson"
        assert info.name == "My session"
        assert info.lastModified == 1_700_000_000_000
        assert info.modified == datetime.fromtimestamp(1_700_000_000.0)
        assert info.size == 420
        assert info.messageCount == 7
        assert info.firstMessage == "hello there"

    def test_to_session_info_reads_an_absent_mtime_as_zero(self) -> None:
        info = to_session_info(SavedSession(id="x", path="/tmp/x"))
        assert info.lastModified == 0
        assert info.name is None
        assert info.size is None

    def test_to_tree_option_and_to_turn_option(self) -> None:
        node = BranchNode(
            id="n1", parent=None, label="root", depth=0, isLeaf=False, isCurrent=True
        )
        option = to_tree_option(node)
        assert (option.id, option.label, option.depth) == ("n1", "root", 0)
        assert option.isLeaf is False and option.isCurrent is True

        turn = PriorTurn(entryId="e9", text="full prompt", preview="full p…")
        mapped = to_turn_option(turn)
        assert (mapped.entryId, mapped.text, mapped.preview) == (
            "e9",
            "full prompt",
            "full p…",
        )


# ---------------------------------------------------------------------------
# Auth narrowing + projections
# ---------------------------------------------------------------------------


class TestAuthHelpers:
    def test_requested_provider_narrowing(self) -> None:
        assert read_requested_provider(None) is None
        assert read_requested_provider({"providerId": ""}) is None
        assert read_requested_provider({"providerId": "anthropic"}) == "anthropic"
        assert read_requested_provider("anthropic") is None

    def test_provider_id_and_entry_mode_narrowing(self) -> None:
        assert read_provider_id({"providerId": "openai"}) == "openai"
        assert read_provider_id({}) == ""
        assert read_provider_id(None) == ""
        assert read_entry_mode({"mode": "apiKey"}) == "apiKey"
        assert read_entry_mode({"mode": "browser"}) == "oauth"
        assert read_entry_mode(None) == "oauth"

    def test_plugin_request_narrowing(self) -> None:
        request = read_plugin_request(
            {"surface": "mcp", "title": "MCP servers", "text": "a\nb"}
        )
        assert (request.surface, request.title, request.text) == (
            "mcp",
            "MCP servers",
            "a\nb",
        )
        assert read_plugin_request(None).surface == "plugin"
        assert read_plugin_request({"surface": 7}).surface == "plugin"
        assert read_plugin_request({"surface": "memory"}).title is None

    def test_seed_oauth_state_labels_by_mode(self) -> None:
        api = seed_oauth_state("anthropic", "Anthropic", "apiKey")
        assert api.mode == "apiKey"
        assert api.inputLabel == "Anthropic API key"
        assert (api.accountId, api.accountName) == ("default", "Default")
        browser = seed_oauth_state("anthropic", "Anthropic", "oauth")
        assert browser.mode == "oauth"
        assert browser.inputLabel == "Authorization code"

    def test_login_provider_rows_map_auth_kind(self, tmp_path: Path) -> None:
        services = make_services(
            tmp_path,
            providers=(
                LoginProvider(id="anthropic", label="Anthropic", auth_kind="oauth"),
                LoginProvider(id="mistral", label="Mistral", auth_kind="apiKey"),
            ),
        )
        rows = login_provider_rows(services)
        assert [(row.id, row.authKind) for row in rows] == [
            ("anthropic", "oauth"),
            ("mistral", "apiKey"),
        ]

    def test_login_provider_rows_tolerate_a_directory_fault(self, tmp_path: Path) -> None:
        services = make_services(tmp_path)
        object.__setattr__(
            services,
            "list_login_providers",
            lambda: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        assert login_provider_rows(services) == []

    async def test_saved_account_rows_label_provider_and_account(
        self, tmp_path: Path
    ) -> None:
        vault = FakeVault(accounts={"anthropic": ["default", "work"]})
        services = make_services(
            tmp_path,
            providers=(
                LoginProvider(id="anthropic", label="Anthropic", auth_kind="oauth"),
                LoginProvider(id="openai", label="OpenAI", auth_kind="apiKey"),
            ),
            vault=vault,
        )
        rows = await saved_account_rows(services)
        assert [(row.provider, row.accountId, row.label) for row in rows] == [
            ("anthropic", "default", "Anthropic · default"),
            ("anthropic", "work", "Anthropic · work"),
        ]

    def test_select_provider_model_prefers_the_newest_card(self, tmp_path: Path) -> None:
        conductor = FakeConductor()
        services = make_services(tmp_path, conductor=conductor)
        select_provider_model(services, "anthropic")
        assert conductor.selected == ["anthropic/claude-x-2"]
        # A provider with no cards leaves the session untouched.
        select_provider_model(services, "mistral")
        assert conductor.selected == ["anthropic/claude-x-2"]


# ---------------------------------------------------------------------------
# Settings rows
# ---------------------------------------------------------------------------


class TestSettingsRows:
    EXPECTED_IDS = [
        "colour-scheme",
        "show-images",
        "image-auto-resize",
        "block-images",
        "show-reasoning",
        "skill-commands",
        "steering-mode",
        "follow-up-mode",
        "auto-compact",
        "collapse-changelog",
        "quiet-startup",
        "logo-sweep",
        "reduced-motion",
        "hardware-cursor",
        "editor-padding",
    ]

    def build(self, tmp_path: Path) -> tuple[list[SettingsDialogItem], list, PreferenceStore]:
        store = PreferenceStore.at_paths(tmp_path / "g.json", tmp_path / "p.json")
        services = make_services(tmp_path, settings=store)
        events: list = []
        return build_settings_items(services, events), events, store

    def row(self, items: list[SettingsDialogItem], id: str) -> SettingsDialogItem:
        return next(item for item in items if item.id == id)

    def test_the_rows_match_the_ts_inventory_in_order(self, tmp_path: Path) -> None:
        items, _events, _store = self.build(tmp_path)
        assert [item.id for item in items] == self.EXPECTED_IDS

    def test_toggle_row_writes_persists_and_dispatches_its_event(
        self, tmp_path: Path
    ) -> None:
        items, events, store = self.build(tmp_path)
        images = self.row(items, "show-images")
        assert images.value == "on"  # default show_images=True
        images.on_change("off")
        assert store.get("showImages") is False
        assert events == [ToggleImages()]
        # Persisted to the project tier file.
        fresh = PreferenceStore.at_paths(tmp_path / "g.json", tmp_path / "p.json")
        assert fresh.get("showImages") is False

        reasoning = self.row(items, "show-reasoning")
        reasoning.on_change("off")
        assert store.get("showReasoning") is False
        assert events == [ToggleImages(), ToggleReasoning()]

    def test_plain_toggle_rows_dispatch_nothing(self, tmp_path: Path) -> None:
        items, events, store = self.build(tmp_path)
        self.row(items, "block-images").on_change("on")
        assert store.get("blockImages") is True
        assert events == []

    def test_delivery_row_guards_unknown_modes(self, tmp_path: Path) -> None:
        items, _events, store = self.build(tmp_path)
        steering = self.row(items, "steering-mode")
        assert steering.value == "all"
        steering.on_change("one-at-a-time")
        assert store.get("steeringMode") == "one-at-a-time"
        steering.on_change("bogus")
        assert store.get("steeringMode") == "one-at-a-time"

    def test_colour_scheme_row_persists_and_dispatches_scheme_set(
        self, tmp_path: Path
    ) -> None:
        items, events, store = self.build(tmp_path)
        scheme = self.row(items, "colour-scheme")
        assert scheme.values == list(THEME_NAMES)
        scheme.on_change("daylight")
        assert store.get("colourScheme") == "daylight"
        assert events == [SchemeSet(scheme="daylight")]
        # A non-scheme value is written (the TS row wrote first, guarded the
        # dispatch) but raises no scheme event.
        scheme.on_change("plasma")
        assert store.get("colourScheme") == "plasma"
        assert events == [SchemeSet(scheme="daylight")]

    def test_editor_padding_row_parses_and_ignores_junk(self, tmp_path: Path) -> None:
        items, _events, store = self.build(tmp_path)
        padding = self.row(items, "editor-padding")
        assert padding.value == "1"  # default editor_padding_x=1
        padding.on_change("3")
        assert store.get("editorPaddingX") == 3
        padding.on_change("wide")
        assert store.get("editorPaddingX") == 3

    def test_theme_choices_cover_the_scheme_vocabulary(self) -> None:
        assert [choice.id for choice in THEME_CHOICES] == [
            "midnight",
            "daylight",
            "midnight-cb",
            "daylight-cb",
        ]
        assert list(THEME_NAMES) == [choice.id for choice in THEME_CHOICES]


# ---------------------------------------------------------------------------
# Saffron board presentation helpers (boards.py)
# ---------------------------------------------------------------------------


class TestBoardPresentation:
    """The pure Rich-Text builders ported from TS ``boards.tsx``."""

    ADAPTER = THEMES["saffron"].adapter

    def _hex(self, text: Any) -> str | None:
        color = text.style.color
        return color.triplet.hex if color is not None and color.triplet else None

    def test_paint_value_tints_on_true_green(self) -> None:
        from induscode.console.overlays.boards import _paint_value

        success = self.ADAPTER.resolve_color("success")
        for token in ("on", "true", "Yes", "ENABLED"):
            painted = _paint_value(self.ADAPTER, token)
            assert painted.plain == token  # original case preserved
            assert self._hex(painted) == success

    def test_paint_value_dims_off_false(self) -> None:
        from induscode.console.overlays.boards import _paint_value

        off = self.ADAPTER.colors.get("dim")
        for token in ("off", "false", "No", "DISABLED"):
            painted = _paint_value(self.ADAPTER, token)
            assert painted.plain == token
            assert self._hex(painted) == off

    def test_paint_value_tints_other_values_teal(self) -> None:
        from induscode.console.overlays.boards import _paint_value

        teal = self.ADAPTER.resolve_color("customMessage")
        painted = _paint_value(self.ADAPTER, "one-at-a-time")
        assert painted.plain == "one-at-a-time"
        assert self._hex(painted) == teal
        # The "off" comparison is on the trimmed token, not a substring.
        assert self._hex(_paint_value(self.ADAPTER, "softer")) == teal

    def test_tab_pill_is_dark_ink_on_the_accent_fill(self) -> None:
        from induscode.console.overlays.boards import _tab_pill

        pill = _tab_pill(self.ADAPTER, "Config")
        # The label is padded with a space on each side (the chalk pill).
        assert pill.plain == " Config "
        accent = self.ADAPTER.colors.get("accent")
        assert pill.style.bgcolor is not None
        assert pill.style.bgcolor.triplet.hex == accent
        # Dark ink (#1a120a) on the fill, bold.
        assert pill.style.color is not None
        assert pill.style.color.triplet.hex == "#1a120a"
        assert pill.style.bold is True

    def test_search_box_empty_shows_caret_then_dim_placeholder(self) -> None:
        from induscode.console.overlays.boards import _search_box

        box = _search_box(self.ADAPTER, "", "Search settings…")
        # ⌕ magnifier, the inverse block caret (a space), then the placeholder.
        assert box.plain == "⌕    Search settings…"
        assert "Search settings…" in box.plain

    def test_search_box_with_query_shows_query_then_caret(self) -> None:
        from induscode.console.overlays.boards import _search_box

        box = _search_box(self.ADAPTER, "anthropic", "ignored placeholder")
        # ⌕ magnifier, the live query, then the block caret (trailing space).
        assert box.plain == "⌕  anthropic "
        assert "ignored placeholder" not in box.plain

    def test_truncate_marks_the_cut_with_an_ellipsis(self) -> None:
        from induscode.console.overlays.boards import _truncate

        assert _truncate("short", 10) == "short"
        assert _truncate("a long label here", 6) == "a lon…"
        assert _truncate("xy", 1) == "x"

    def test_window_around_reports_rows_below_the_window(self) -> None:
        from induscode.console.overlays.boards import _window_around

        start, budget, below = _window_around(100, 0)
        assert start == 0
        assert budget >= 6
        assert below == 100 - budget
        # A fully-visible list leaves nothing below.
        small_start, _small_budget, small_below = _window_around(3, 1)
        assert (small_start, small_below) == (0, 0)

    def _render(self, renderable: Any, width: int = 80) -> str:
        """Flatten a board-body renderable to plain text (styles stripped)."""
        from io import StringIO

        from rich.console import Console

        buf = StringIO()
        Console(file=buf, width=width, color_system=None).print(renderable)
        return buf.getvalue()

    def test_build_model_board_body_marks_selection_and_filters(self) -> None:
        from types import SimpleNamespace

        from induscode.console.overlays.boards import build_model_board_body

        m1 = SimpleNamespace(provider="anthropic", id="claude-x-1", display_name="Claude X 1")
        m2 = SimpleNamespace(provider="openai", id="gpt-q", display_name=None)

        # The selected row (index 1) carries the saffron › cursor; the empty
        # query shows the placeholder; the unselected row has no cursor.
        out = self._render(build_model_board_body(self.ADAPTER, [m1, m2], "", 1))
        assert "› openai/gpt-q" in out
        assert "anthropic/claude-x-1" in out
        assert "Search models by provider, id, or name…" in out

        # Typing filters to the matching provider only (TS modelMatches).
        filtered = self._render(build_model_board_body(self.ADAPTER, [m1, m2], "openai", 0))
        assert "openai/gpt-q" in filtered
        assert "claude-x-1" not in filtered

        # A query that matches nothing renders the muted empty line.
        assert "No models matched the search." in self._render(
            build_model_board_body(self.ADAPTER, [m1, m2], "zzzz", 0)
        )

    def test_build_settings_board_body_rows_cursor_value_and_detail(self) -> None:
        from induscode.console.overlays.boards import build_settings_board_body

        items = [
            SettingsDialogItem(
                id="img",
                label="Show images",
                description="Render inline images",
                value="on",
                values=["on", "off"],
            ),
            SettingsDialogItem(
                id="steer",
                label="Steering mode",
                description="How steers deliver",
                value="all",
                values=["all", "one-at-a-time"],
            ),
        ]

        # The selected (second) row carries the › cursor; its detail line shows
        # the description and the choice vocabulary (TS ``desc · a / b``).
        out = self._render(build_settings_board_body(self.ADAPTER, items, "", 1))
        assert "› " in out
        assert "Steering mode" in out
        assert "How steers deliver  ·  all / one-at-a-time" in out

        # The empty-pool and no-match states render their muted lines.
        assert "No settings are available." in self._render(
            build_settings_board_body(self.ADAPTER, [], "", 0)
        )
        assert "No settings matched the search." in self._render(
            build_settings_board_body(self.ADAPTER, items, "zzzz", 0)
        )


# ---------------------------------------------------------------------------
# Pilot scenarios — the flows over a live minimal App
# ---------------------------------------------------------------------------


class TestOverlayPilot:
    async def test_model_picker_select_binds_the_conductor(self, tmp_path: Path) -> None:
        conductor = FakeConductor()
        vault = FakeVault(accounts={"anthropic": ["default"]})
        services = make_services(
            tmp_path,
            conductor=conductor,
            providers=(LoginProvider(id="anthropic", label="Anthropic", auth_kind="oauth"),),
            vault=vault,
        )
        app = OverlayHarness()
        async with app.run_test(size=(100, 32)) as pilot:
            worker = app.run_worker(open_overlay(app, "models", None, services))
            await wait_for_screen(pilot, ModelBoard)
            # The vault probe restricts the pool to the authenticated
            # provider's two cards; Enter commits the highlighted first row.
            await pilot.press("enter")
            outcome = await worker.wait()

        assert conductor.selected == ["anthropic/claude-x-1"]
        assert outcome == OverlayOutcome(kind="models", events=())

    async def test_model_picker_filter_then_select(self, tmp_path: Path) -> None:
        conductor = FakeConductor()
        vault = FakeVault(accounts={"anthropic": ["default"]})
        services = make_services(
            tmp_path,
            conductor=conductor,
            providers=(LoginProvider(id="anthropic", label="Anthropic", auth_kind="oauth"),),
            vault=vault,
        )
        app = OverlayHarness()
        async with app.run_test(size=(100, 32)) as pilot:
            worker = app.run_worker(open_overlay(app, "models", None, services))
            await wait_for_screen(pilot, ModelBoard)
            # Pool = the two authenticated anthropic cards; typing filters the
            # board to the one whose id contains "x-2", and Enter commits it
            # (proving the hand-rolled key surface: type → filter → select).
            await pilot.press("x", "-", "2")
            await pilot.pause()
            await pilot.press("enter")
            outcome = await worker.wait()

        assert conductor.selected == ["anthropic/claude-x-2"]
        assert outcome == OverlayOutcome(kind="models", events=())

    async def test_settings_board_right_left_cycle_the_highlighted_value(
        self, tmp_path: Path
    ) -> None:
        changed: list[str] = []
        item = SettingsDialogItem(
            id="mode",
            label="Steering mode",
            description="How steers deliver",
            value="all",
            values=["all", "one-at-a-time"],
            on_change=lambda value: changed.append(value),
        )
        app = OverlayHarness()
        async with app.run_test(size=(100, 32)) as pilot:
            board = SettingsBoard(THEMES["saffron"].adapter, [item])
            worker = app.run_worker(app.push_screen_wait(board))
            await wait_for_screen(pilot, SettingsBoard)

            # → cycles the highlighted value forward (committing via on_change
            # and mutating the row in place); ← cycles it back.
            await pilot.press("right")
            await pilot.pause()
            assert item.value == "one-at-a-time"
            assert changed == ["one-at-a-time"]

            await pilot.press("left")
            await pilot.pause()
            assert item.value == "all"
            assert changed == ["one-at-a-time", "all"]

            # Esc dismisses (the value writes already happened as a side effect).
            await pilot.press("escape")
            assert await worker.wait() is None

    async def test_theme_picker_highlight_previews_and_esc_restores(
        self, tmp_path: Path
    ) -> None:
        services = make_services(tmp_path)
        app = OverlayHarness()
        async with app.run_test(size=(100, 32)) as pilot:
            assert app.theme == "midnight"
            worker = app.run_worker(open_overlay(app, "theme", None, services))
            await wait_for_screen(pilot, ThemeDialog)

            # Moving the highlight live-previews the scheme app-wide.
            await pilot.press("down")
            await pilot.pause()
            assert app.theme == "daylight"

            # Esc reverts to what was on screen when the picker opened.
            await pilot.press("escape")
            outcome = await worker.wait()
            assert app.theme == "midnight"

        assert outcome == OverlayOutcome(kind="theme", events=())
        # Nothing was written to disk on cancel.
        assert services.settings.get("colourScheme") == "default"

    async def test_theme_picker_enter_commits_and_persists(self, tmp_path: Path) -> None:
        services = make_services(tmp_path)
        app = OverlayHarness()
        async with app.run_test(size=(100, 32)) as pilot:
            worker = app.run_worker(open_overlay(app, "theme", None, services))
            await wait_for_screen(pilot, ThemeDialog)
            await pilot.press("down")
            await pilot.press("enter")
            outcome = await worker.wait()
            # The previewed scheme is kept on commit.
            assert app.theme == "daylight"

        assert outcome.events == (SchemeSet(scheme="daylight"),)
        assert services.settings.get("colourScheme") == "daylight"

    async def test_sign_in_api_key_path_persists_into_the_vault(
        self, tmp_path: Path
    ) -> None:
        conductor = FakeConductor()
        vault = FakeVault()
        services = make_services(
            tmp_path,
            conductor=conductor,
            providers=(LoginProvider(id="anthropic", label="Anthropic", auth_kind="apiKey"),),
            vault=vault,
        )
        app = OverlayHarness()
        async with app.run_test(size=(100, 32)) as pilot:
            worker = app.run_worker(open_overlay(app, "signIn", None, services))
            await wait_for_screen(pilot, LoginDialog)
            # Enter picks the only provider; the awaited sub-flow opens the
            # api-key entry dialog (the TS modal:open re-dispatch, inverted).
            await pilot.press("enter")
            await wait_for_screen(pilot, OAuthDialog)
            await pilot.press("s", "k", "1")
            await pilot.press("enter")
            outcome = await worker.wait()

        assert vault.api_keys == [("anthropic", "default", "sk1", True)]
        # A model from the freshly-authenticated provider was bound.
        assert conductor.selected == ["anthropic/claude-x-2"]
        assert len(outcome.events) == 1
        event = outcome.events[0]
        assert isinstance(event, StatusSet)
        assert event.status.kind == "success"
        assert event.status.text == "Saved your Anthropic API key."
