"""Slash subsystem — the handler cases deferred from M1 (TS ``slash.test.ts``
section 4 plus the default-registry pins).

The M1 port of ``slash.test.ts`` covered the pure pieces (parsing, registry
assembly, resolution, family mechanics) against a stand-in catalog; the
cases here are the ones that needed the real M5 catalog: representative core
and family commands resolved from ``DEFAULT_SLASH_REGISTRY`` drive the right
injected actions (overlay, status, dispatch, conductor) and stay thin, and
the lazily-built default catalog/registry keep the TS identity pins
(``DEFAULT_SLASH_REGISTRY.commands`` *is* ``SLASH_COMMANDS``, first row
``/clear``).

Port adaptations: every ``run`` is awaited (the locked uniform-async
convention) and fire-and-forget work is flushed with ``await
asyncio.sleep(0)`` (the TS ``setTimeout(0)``); the defaults are lazy module
attributes rather than import-time constants, reset after this module so the
``/help`` provider install does not leak into other suites.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest

from indusagi.react_ink import StatusMessage, UiDisplayBlock
from induscode.conductor import (
    BashOutcome,
    ConductorState,
    SessionHead,
    SessionStats,
    TokenTally,
)
from induscode.console import slash_commands as catalog_module
from induscode.console.contract import RowsSet
from induscode.console.slash_commands import reset_default_registry
from induscode.console_slash import Handled, SlashCommand, SlashContext, find_command

# ---------------------------------------------------------------------------
# Module hygiene: drop the cached default registry (and the /help provider it
# installs) once this suite is done, so other suites see a fresh state.
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True, scope="module")
def _reset_defaults_after_module() -> Iterator[None]:
    yield
    reset_default_registry()


# ---------------------------------------------------------------------------
# Scripted fakes
# ---------------------------------------------------------------------------


class FakeConductor:
    """A conductor stub whose ``condense``/``new_session`` are observable and
    reads are inert (the Python twin of the TS ``fakeConductor``)."""

    def __init__(self) -> None:
        self.condense_calls = 0
        self.new_sessions = 0
        self.bash_commands: list[str] = []

    def _state(self) -> ConductorState:
        return ConductorState(
            phase="idle",
            head=SessionHead(sessionId="s", leaf=None),
            usage=None,  # type: ignore[arg-type]  # TS fake: `usage: {} as never`
            contextTokens=0,
            modelId="anthropic/claude",
        )

    async def submit(self, input: str) -> ConductorState:
        return self._state()

    def subscribe(self, handler: object):
        return lambda: None

    def abort(self) -> None:
        pass

    def snapshot(self) -> ConductorState:
        return self._state()

    def messages(self) -> list[object]:
        return []

    def model(self) -> None:
        return None

    def is_busy(self) -> bool:
        return False

    def available_models(self) -> list[object]:
        return []

    def select_model(self, id: str) -> None:
        pass

    async def condense(self) -> None:
        self.condense_calls += 1

    async def fork(self, entry_id: str) -> None:
        pass

    async def navigate_tree(self, node_id: str) -> None:
        pass

    async def execute_bash(self, command: str, opts: object | None = None) -> BashOutcome:
        self.bash_commands.append(command)
        return BashOutcome(output="", exitCode=0)

    def stats(self) -> SessionStats:
        return SessionStats(
            sessionId="s",
            userMessages=0,
            assistantMessages=0,
            toolCalls=0,
            toolResults=0,
            totalMessages=0,
            tokens=TokenTally(input=0, output=0, cacheRead=0, cacheWrite=0, total=0),
            cost=0.0,
        )

    def enqueue(self, input: str, mode: str = "followUp") -> None:
        pass

    def pending_count(self) -> int:
        return 0

    def pending_inputs(self) -> list[object]:
        return []

    def clear_queue(self) -> None:
        pass

    def dequeue_last(self) -> None:
        return None

    def thinking_level(self) -> str:
        return "off"

    def set_thinking_level(self, level: str) -> None:
        pass

    def cycle_thinking_level(self) -> str:
        return "off"

    def session_name(self) -> None:
        return None

    def set_session_name(self, name: str) -> None:
        pass

    async def resume(self, session_id: str) -> None:
        pass

    async def new_session(self) -> None:
        self.new_sessions += 1


class Recorder:
    """A ``SlashContext`` that records every injected action call."""

    def __init__(self, args: str) -> None:
        self.conductor = FakeConductor()
        self.dispatched: list[object] = []
        self.modals: list[tuple[str, object | None]] = []
        self.statuses: list[StatusMessage] = []
        self.buffers: list[str] = []
        self.blocks: list[UiDisplayBlock] = []
        self.closes = 0
        self.exits = 0

        def close_modal() -> None:
            self.closes += 1

        def request_exit() -> None:
            self.exits += 1

        self.ctx = SlashContext(
            args=args,
            conductor=self.conductor,
            dispatch=self.dispatched.append,
            open_modal=lambda kind, payload=None: self.modals.append((kind, payload)),
            close_modal=close_modal,
            request_exit=request_exit,
            set_status=self.statuses.append,
            set_buffer=self.buffers.append,
            append_block=self.blocks.append,
        )


def recorder(args: str) -> Recorder:
    return Recorder(args)


def command(name: str) -> SlashCommand:
    """Resolve a command row by canonical name from the default registry,
    asserting it exists."""
    found = find_command(catalog_module.DEFAULT_SLASH_REGISTRY, name)
    assert found is not None, f"expected a command named /{name}"
    return found


# ---------------------------------------------------------------------------
# Default catalog / registry identity (TS section 2 pins on the defaults)
# ---------------------------------------------------------------------------


class TestDefaultRegistry:
    def test_preserves_the_catalog_listing_order(self) -> None:
        # The TS `toBe` identity pin: the registry folds the very catalog
        # tuple, and the first row is the transcript group's /clear.
        assert (
            catalog_module.DEFAULT_SLASH_REGISTRY.commands
            is catalog_module.SLASH_COMMANDS
        )
        assert catalog_module.DEFAULT_SLASH_REGISTRY.commands[0].name == "clear"

    def test_indexes_every_canonical_name_and_alias(self) -> None:
        reg = catalog_module.DEFAULT_SLASH_REGISTRY
        assert reg.index.get("model") is reg.index.get("models")
        assert reg.index.get("resume") is reg.index.get("sessions")
        assert reg.index.get("?") is reg.index.get("help")

    def test_repeated_access_returns_the_same_lazy_objects(self) -> None:
        # The lazy module attributes are cached, so the identity pins hold
        # across accesses exactly like the TS module constants did.
        assert (
            catalog_module.DEFAULT_SLASH_REGISTRY
            is catalog_module.DEFAULT_SLASH_REGISTRY
        )
        assert catalog_module.SLASH_COMMANDS is catalog_module.SLASH_COMMANDS


# ---------------------------------------------------------------------------
# Core command handlers (thin, delegate to injected actions)
# ---------------------------------------------------------------------------


class TestCoreCommandHandlers:
    async def test_help_renders_the_command_list_as_a_display_block(self) -> None:
        rec = recorder("")
        out = await command("help").run(rec.ctx)
        assert out == Handled()
        assert rec.modals == []
        assert len(rec.blocks) == 1
        assert rec.blocks[0].title == "Commands"
        assert "**/help**" in rec.blocks[0].markdown

    async def test_model_raises_the_model_picker(self) -> None:
        rec = recorder("")
        await command("model").run(rec.ctx)
        assert rec.modals[0][0] == "models"

    async def test_clear_empties_the_rows_and_posts_a_notice(self) -> None:
        rec = recorder("")
        await command("clear").run(rec.ctx)
        await asyncio.sleep(0)  # flush the fire-and-forget session reset
        assert RowsSet(rows=()) in rec.dispatched
        assert any(s.kind == "info" for s in rec.statuses)

    async def test_compact_condenses_the_conductor_and_shows_busy(self) -> None:
        rec = recorder("")
        await command("compact").run(rec.ctx)
        assert rec.conductor.condense_calls == 1
        assert any(s.kind == "busy" for s in rec.statuses)

    async def test_resume_raises_the_session_picker(self) -> None:
        rec = recorder("")
        await command("resume").run(rec.ctx)
        assert rec.modals[0][0] == "sessions"


# ---------------------------------------------------------------------------
# Family command handlers
# ---------------------------------------------------------------------------


class TestFamilyCommandHandlers:
    async def test_a_bare_family_command_shows_its_usage(self) -> None:
        rec = recorder("")
        await command("composio").run(rec.ctx)
        assert any(s.kind == "warning" for s in rec.statuses)
        assert rec.modals == []

    async def test_an_unknown_sub_command_warns_and_shows_usage(self) -> None:
        rec = recorder("frobnicate")
        await command("memory").run(rec.ctx)
        assert len([s for s in rec.statuses if s.kind == "warning"]) > 0

    async def test_composio_connect_with_a_target_opens_the_composio_surface(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("COMPOSIO_API_KEY", raising=False)
        rec = recorder("connect github")
        await command("composio").run(rec.ctx)
        assert rec.modals[0][0] == "plugin"
        payload = rec.modals[0][1]
        assert isinstance(payload, dict)
        assert payload.get("surface") == "composio"

    async def test_composio_connect_requires_a_target(self) -> None:
        rec = recorder("connect")
        await command("composio").run(rec.ctx)
        assert any(s.kind == "warning" for s in rec.statuses)
        assert rec.modals == []

    async def test_memory_status_opens_the_memory_surface_with_real_state(
        self,
    ) -> None:
        rec = recorder("status")
        await command("memory").run(rec.ctx)
        assert rec.modals[0][0] == "plugin"
        payload = rec.modals[0][1]
        assert isinstance(payload, dict)
        assert payload.get("surface") == "memory"
        assert isinstance(payload.get("text"), str)

    async def test_models_for_edit_raises_the_per_scope_picker(self) -> None:
        rec = recorder("edit")
        await command("models-for").run(rec.ctx)
        assert rec.modals[0][0] == "scopedModels"

    def test_scoped_models_alias_resolves_to_models_for(self) -> None:
        assert command("scoped-models").name == "models-for"
