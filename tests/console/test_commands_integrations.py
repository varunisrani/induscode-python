"""Integration slash commands — focused behavioral tests.

Port of TS ``src/console/slash/commands/integrations.test.ts`` (18 cases).
Each handler is exercised through a scripted ``SlashContext`` fake that
records the overlay requests (``open_modal``) and status toasts
(``set_status``) the handlers raise. The coverage walks every command and
family verb:

1. The auth/bridge launchers (``/login``, ``/logout``, ``/mcp``) open the
   right modal kind, and a named ``/login`` threads the provider into the
   payload.
2. ``/memory`` reflects the real working-memory card (status / tools / on /
   off) and carries the gathered text into the plugin overlay.
3. ``/composio`` reports the missing-key state specifically when no
   ``COMPOSIO_API_KEY`` is configured, and warns on a missing connect target.
4. ``/copy`` extracts the newest assistant prose and writes it through the
   platform clipboard, warning when there is nothing to copy.
5. ``/export`` renders the live transcript to an HTML file (and warns on an
   empty transcript); ``/share`` reuses that path and degrades informatively.

Port adaptations: every ``run`` is awaited (the locked uniform-async
convention); the TS module-global bridge state is a per-group
``IntegrationsRuntime`` holder, so each test mints its own group via
``build_integration_commands`` instead of touching shared module state; env
save/restore rides pytest's ``monkeypatch``; the ``/share`` degradation case
empties ``PATH`` so the run never publishes a real gist (the TS suite let a
locally-authenticated ``gh`` really publish — the assertion tolerance is
kept, the side effect is not).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from indusagi.ai import TextContent
from indusagi.react_ink import StatusMessage, UiDisplayBlock
from induscode.console.slash_commands import (
    IntegrationsRuntime,
    build_integration_commands,
)
from induscode.console_slash import HANDLED, SlashCommand, SlashContext

# ---------------------------------------------------------------------------
# Scripted fakes
# ---------------------------------------------------------------------------


class FakeConductor:
    """A conductor stub whose transcript is scripted; nothing else is read."""

    def __init__(self, messages: tuple[object, ...]) -> None:
        self._messages = list(messages)

    def messages(self) -> list[object]:
        return self._messages


class Harness:
    """A fake context over a given transcript and argument string."""

    def __init__(self, args: str = "", messages: tuple[object, ...] = ()) -> None:
        self.modals: list[tuple[str, object | None]] = []
        self.statuses: list[StatusMessage] = []
        self.dispatched: list[object] = []
        self.blocks: list[UiDisplayBlock] = []

        self.ctx = SlashContext(
            args=args,
            conductor=FakeConductor(messages),
            dispatch=self.dispatched.append,
            open_modal=lambda kind, payload=None: self.modals.append((kind, payload)),
            close_modal=lambda: None,
            request_exit=lambda: None,
            set_status=self.statuses.append,
            set_buffer=lambda text: None,
            append_block=self.blocks.append,
        )


def harness(args: str = "", messages: tuple[object, ...] = ()) -> Harness:
    return Harness(args, messages)


def assistant_turn(text: str) -> object:
    """Mint an assistant transcript message carrying the given prose (the
    framework shape, read structurally by the handlers)."""
    return SimpleNamespace(
        role="assistant",
        content=(TextContent(text=text),),
        api="anthropic-messages",
        provider="anthropic",
        model="test",
        stopReason="stop",
        timestamp=0,
    )


def user_turn(text: str) -> object:
    """Mint a user transcript message."""
    return SimpleNamespace(role="user", content=text, timestamp=0)


@pytest.fixture
def group() -> tuple[SlashCommand, ...]:
    """A fresh integration command group over its own runtime holder —
    per-test isolation in place of the TS shared module globals."""
    return build_integration_commands(IntegrationsRuntime())


def command(group: tuple[SlashCommand, ...], name: str) -> SlashCommand:
    """Resolve a command by name from the minted group."""
    found = next((c for c in group if c.name == name), None)
    assert found is not None, f"no command named {name}"
    return found


def surface_of(call: tuple[str, object | None] | None) -> str | None:
    """The surface name carried in a plugin overlay payload, if any."""
    if call is None or not isinstance(call[1], dict):
        return None
    surface = call[1].get("surface")
    return surface if isinstance(surface, str) else None


def text_of(call: tuple[str, object | None] | None) -> str | None:
    """The gathered body text carried in a plugin overlay payload, if any."""
    if call is None or not isinstance(call[1], dict):
        return None
    text = call[1].get("text")
    return text if isinstance(text, str) else None


def last(items: list) -> object | None:
    return items[-1] if items else None


# ---------------------------------------------------------------------------
# Auth + bridge launchers
# ---------------------------------------------------------------------------


class TestAuthAndBridgeLaunchers:
    async def test_login_raises_the_sign_in_overlay_with_no_provider(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness()
        assert await command(group, "login").run(h.ctx) == HANDLED
        assert h.modals == [("signIn", None)]

    async def test_login_provider_threads_the_provider_id_into_the_payload(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness("anthropic")
        await command(group, "login").run(h.ctx)
        assert h.modals == [("signIn", {"providerId": "anthropic"})]

    async def test_logout_raises_the_sign_out_overlay(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness()
        await command(group, "logout").run(h.ctx)
        assert h.modals == [("signOut", None)]

    async def test_mcp_opens_the_plugin_overlay_on_the_mcp_surface_with_text(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness()
        await command(group, "mcp").run(h.ctx)
        assert surface_of(last(h.modals)) == "mcp"
        # Real status text, not a dead placeholder.
        assert text_of(last(h.modals)) is not None

    async def test_mcp_with_an_unknown_verb_warns_and_opens_no_overlay(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness("frobnicate")
        await command(group, "mcp").run(h.ctx)
        assert h.modals == []
        assert h.statuses[-1].kind == "warning"


# ---------------------------------------------------------------------------
# Memory family
# ---------------------------------------------------------------------------


class TestMemory:
    async def test_status_opens_the_memory_surface_naming_the_real_tool(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness("status")
        await command(group, "memory").run(h.ctx)
        assert surface_of(last(h.modals)) == "memory"
        assert "memory" in (text_of(last(h.modals)) or "")

    async def test_tools_lists_the_working_memory_tool_name(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness("tools")
        await command(group, "memory").run(h.ctx)
        assert surface_of(last(h.modals)) == "memory"
        assert "memory" in (text_of(last(h.modals)) or "")

    async def test_off_then_on_toggles_the_reported_availability(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        off = harness("off")
        await command(group, "memory").run(off.ctx)
        assert "inactive" in (text_of(last(off.modals)) or "")

        on = harness("on")
        await command(group, "memory").run(on.ctx)
        # parity: the flag is cosmetic (reporting only), but the report must
        # flip back — the verbs share one per-console holder.
        text = text_of(last(on.modals)) or ""
        assert "active" in text
        assert "inactive" not in text

    async def test_a_bare_invocation_shows_usage(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness("")
        await command(group, "memory").run(h.ctx)
        assert h.modals == []
        assert h.statuses[-1].kind == "warning"


# ---------------------------------------------------------------------------
# Composio family
# ---------------------------------------------------------------------------


@pytest.fixture
def no_composio_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The TS beforeEach/afterEach env save-restore: the key is absent for
    the test body and restored by monkeypatch afterwards."""
    monkeypatch.delenv("COMPOSIO_API_KEY", raising=False)


class TestComposio:
    async def test_status_reports_the_missing_key_state_when_unconfigured(
        self, group: tuple[SlashCommand, ...], no_composio_key: None
    ) -> None:
        h = harness("status")
        await command(group, "composio").run(h.ctx)
        assert surface_of(last(h.modals)) == "composio"
        assert "COMPOSIO_API_KEY" in (text_of(last(h.modals)) or "")

    async def test_connect_without_a_target_warns_and_raises_no_overlay(
        self, group: tuple[SlashCommand, ...], no_composio_key: None
    ) -> None:
        h = harness("connect")
        await command(group, "composio").run(h.ctx)
        assert h.modals == []
        assert h.statuses[-1].kind == "warning"

    async def test_connect_with_a_target_reports_the_missing_key_state(
        self, group: tuple[SlashCommand, ...], no_composio_key: None
    ) -> None:
        h = harness("connect github")
        await command(group, "composio").run(h.ctx)
        assert surface_of(last(h.modals)) == "composio"
        assert "COMPOSIO_API_KEY" in (text_of(last(h.modals)) or "")


# ---------------------------------------------------------------------------
# /copy
# ---------------------------------------------------------------------------


class TestCopy:
    async def test_copies_the_newest_assistant_prose_to_the_clipboard(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness(
            "",
            (
                user_turn("hi"),
                assistant_turn("first reply"),
                user_turn("more"),
                assistant_turn("the latest reply"),
            ),
        )
        await command(group, "copy").run(h.ctx)
        # It either reaches a real clipboard tool (info) or fails to
        # (warning); both are valid degradations, but it must never warn
        # about empty input.
        assert len(h.statuses) > 0
        assert h.statuses[-1].kind in ("info", "warning")
        assert "Nothing to copy" not in h.statuses[-1].text

    async def test_warns_when_there_is_no_assistant_reply_to_copy(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness("", (user_turn("hi"),))
        await command(group, "copy").run(h.ctx)
        assert h.statuses[-1].kind == "warning"
        assert "Nothing to copy" in h.statuses[-1].text

    async def test_warns_when_the_assistant_turn_carried_no_text(
        self, group: tuple[SlashCommand, ...]
    ) -> None:
        h = harness("", (assistant_turn("   "),))
        await command(group, "copy").run(h.ctx)
        assert h.statuses[-1].kind == "warning"
        assert "Nothing to copy" in h.statuses[-1].text


# ---------------------------------------------------------------------------
# /export + /share
# ---------------------------------------------------------------------------


@pytest.fixture
def export_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The TS mkdtemp + chdir fixture: each case runs inside a fresh temp
    workspace so the written HTML is real and isolated."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


class TestExportAndShare:
    async def test_export_writes_the_html_and_reports_the_absolute_path(
        self, group: tuple[SlashCommand, ...], export_dir: Path
    ) -> None:
        h = harness("session.html", (user_turn("hi"), assistant_turn("hello there")))
        await command(group, "export").run(h.ctx)
        assert h.statuses[-1].kind == "success"
        assert "session.html" in h.statuses[-1].text

        written = (export_dir / "session.html").read_text(encoding="utf-8")
        assert "<!doctype html>" in written

    async def test_export_warns_when_the_transcript_is_empty(
        self, group: tuple[SlashCommand, ...], export_dir: Path
    ) -> None:
        h = harness("", ())
        await command(group, "export").run(h.ctx)
        assert h.statuses[-1].kind == "warning"

    async def test_share_exports_then_degrades_cleanly_without_throwing(
        self,
        group: tuple[SlashCommand, ...],
        export_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Adaptation: hide `gh` so the test never publishes a real gist; the
        # TS tolerance (success-or-warning, never a dead placeholder) is kept.
        monkeypatch.setenv("PATH", "")
        h = harness("", (user_turn("hi"), assistant_turn("hello")))
        await command(group, "share").run(h.ctx)
        assert h.statuses, "share must always report"
        assert h.statuses[-1].kind in ("success", "warning")
        # The degradation references the work done rather than a placeholder.
        assert "Saved HTML locally" in h.statuses[-1].text or "gist" in h.statuses[-1].text

    async def test_share_warns_when_there_is_nothing_to_export(
        self, group: tuple[SlashCommand, ...], export_dir: Path
    ) -> None:
        h = harness("", ())
        await command(group, "share").run(h.ctx)
        assert h.statuses[-1].kind == "warning"
