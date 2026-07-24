"""Workbench command group — focused handler tests.

Port of TS ``src/console/slash/commands/workbench.test.ts`` (13 cases).
Each command is driven against a scripted ``SlashContext`` fake that records
every injected action, so a handler's effect is asserted by inspecting the
recorded overlays / dispatches / statuses / blocks rather than a rendered
surface. The group stays thin: every handler resolves to a settled outcome
and raises exactly the effects its row promises.

Port adaptation: per the locked calling convention every ``run`` is
``async`` and awaited (the TS suite called the sync handlers directly);
``/help`` renders the late-bound provider's catalog — unset here, so the
static transcript + workbench fallback is what the block lists.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from indusagi.react_ink import StatusMessage, UiDisplayBlock
from induscode.conductor import (
    BashOutcome,
    ConductorState,
    SessionHead,
    SessionStats,
    TokenTally,
)
from induscode.console.contract import ToggleReasoning
from induscode.console.slash_commands import workbench_commands
from induscode.console_slash import HANDLED, SlashCommand, SlashContext

# ---------------------------------------------------------------------------
# Scripted fakes
# ---------------------------------------------------------------------------


class InertConductor:
    """An inert conductor stub — no workbench command drives a turn (the
    Python twin of the TS ``fakeConductor``, every protocol method stubbed)."""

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
        pass

    async def fork(self, entry_id: str) -> None:
        pass

    async def navigate_tree(self, node_id: str) -> None:
        pass

    async def execute_bash(self, command: str, opts: object | None = None) -> BashOutcome:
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
        pass


class Recorder:
    """A ``SlashContext`` that records every injected action call."""

    def __init__(self, args: str) -> None:
        self.dispatched: list[object] = []
        self.modals: list[tuple[str, object | None]] = []
        self.statuses: list[StatusMessage] = []
        self.blocks: list[UiDisplayBlock] = []
        self.closes = 0
        self.exits = 0

        def close_modal() -> None:
            self.closes += 1

        def request_exit() -> None:
            self.exits += 1

        self.ctx = SlashContext(
            args=args,
            conductor=InertConductor(),
            dispatch=self.dispatched.append,
            open_modal=lambda kind, payload=None: self.modals.append((kind, payload)),
            close_modal=close_modal,
            request_exit=request_exit,
            set_status=self.statuses.append,
            set_buffer=lambda text: None,
            append_block=self.blocks.append,
        )


def recorder(args: str) -> Recorder:
    return Recorder(args)


def command(name: str) -> SlashCommand:
    """Resolve a workbench command row by canonical name, asserting it
    exists."""
    found = next((c for c in workbench_commands if c.name == name), None)
    assert found is not None, f"expected a command named /{name}"
    return found


# ---------------------------------------------------------------------------
# Catalog shape
# ---------------------------------------------------------------------------


class TestWorkbenchCatalog:
    def test_exposes_every_promised_command(self) -> None:
        assert [c.name for c in workbench_commands] == [
            "model",
            "models-for",
            "settings",
            "help",
            "keys",
            "whats-new",
            "debug",
        ]

    def test_declares_the_expected_aliases(self) -> None:
        assert command("model").aliases == ("models",)
        assert command("models-for").aliases == ("scoped-models",)
        assert command("keys").aliases == ("hotkeys",)
        assert command("whats-new").aliases == ("changelog",)
        assert command("help").aliases == ("?",)

    def test_tags_the_family_commands(self) -> None:
        assert command("models-for").family == "models-for"


# ---------------------------------------------------------------------------
# Picker / display / help handlers
# ---------------------------------------------------------------------------


class TestWorkbenchHandlers:
    async def test_model_raises_the_model_picker(self) -> None:
        rec = recorder("")
        assert await command("model").run(rec.ctx) == HANDLED
        assert rec.modals == [("models", None)]

    async def test_settings_raises_the_settings_overlay(self) -> None:
        rec = recorder("")
        await command("settings").run(rec.ctx)
        assert rec.modals[0][0] == "settings"
        assert rec.modals[0][1] is None

    async def test_help_renders_a_flat_command_list_as_a_display_block(self) -> None:
        rec = recorder("")
        await command("help").run(rec.ctx)
        assert rec.modals == []
        assert len(rec.blocks) == 1
        block = rec.blocks[0]
        assert block.kind == "changelog"
        assert block.title == "Commands"
        # The live catalog is listed: at least the static commands appear,
        # each with its leading slash and summary.
        assert "**/help**" in block.markdown
        assert "**/model**" in block.markdown
        assert len(block.markdown.split("\n")) > 5

    async def test_hotkeys_renders_the_real_keyboard_shortcut_map(self) -> None:
        rec = recorder("")
        await command("keys").run(rec.ctx)
        assert rec.modals == []
        assert len(rec.blocks) == 1
        block = rec.blocks[0]
        assert block.kind == "changelog"
        assert block.title == "Keyboard shortcuts"
        for chord in (
            "Enter",
            "Esc",
            "Shift+Tab",
            "Ctrl+T",
            "Ctrl+V",
            "Ctrl+L",
            "Alt+Up",
        ):
            assert chord in block.markdown

    async def test_changelog_appends_a_changelog_display_block(self) -> None:
        rec = recorder("")
        await command("whats-new").run(rec.ctx)
        assert len(rec.blocks) == 1
        block = rec.blocks[0]
        assert block.kind == "changelog"
        assert len(block.title) > 0
        assert len(block.markdown) > 0
        assert isinstance(block.timestamp, int)
        assert rec.modals == []

    async def test_debug_writes_a_jsonl_diagnostics_log_and_reports_its_path(
        self,
    ) -> None:
        rec = recorder("")
        await command("debug").run(rec.ctx)
        assert ToggleReasoning() in rec.dispatched
        assert rec.modals == []
        status = next((s for s in rec.statuses if s.kind == "info"), None)
        assert status is not None
        # The reported path points at a real, written JSONL file.
        match = re.search(r"Diagnostics written to (.+\.jsonl)$", status.text)
        assert match is not None, status.text
        path = match.group(1)
        body = Path(path).read_text(encoding="utf-8")
        lines = body.strip().split("\n")
        assert len(lines) >= 1
        header = json.loads(lines[0])
        assert header["type"] == "session"
        assert header.get("stats") is not None


# ---------------------------------------------------------------------------
# Scoped-models family
# ---------------------------------------------------------------------------


class TestModelsForFamily:
    async def test_edit_raises_the_per_scope_picker(self) -> None:
        rec = recorder("edit")
        await command("models-for").run(rec.ctx)
        assert rec.modals[0][0] == "scopedModels"
        assert rec.modals[0][1] is None

    async def test_show_raises_the_picker_focused_on_the_summary(self) -> None:
        rec = recorder("show")
        await command("models-for").run(rec.ctx)
        assert rec.modals == [("scopedModels", {"focus": "summary"})]

    async def test_reset_raises_the_picker_with_a_reset_intent_and_confirms(
        self,
    ) -> None:
        rec = recorder("reset")
        await command("models-for").run(rec.ctx)
        assert rec.modals == [("scopedModels", {"intent": "reset"})]
        assert any(s.kind == "info" for s in rec.statuses)

    async def test_a_bare_invocation_shows_usage_without_an_overlay(self) -> None:
        rec = recorder("")
        await command("models-for").run(rec.ctx)
        assert any(s.kind == "warning" for s in rec.statuses)
        assert rec.modals == []

    async def test_an_unknown_verb_warns_and_shows_usage(self) -> None:
        rec = recorder("frobnicate")
        await command("models-for").run(rec.ctx)
        assert len([s for s in rec.statuses if s.kind == "warning"]) > 0
        assert rec.modals == []
