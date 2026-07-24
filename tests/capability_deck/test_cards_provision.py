"""Capability-deck M3 — provisioning + novel-card behavioral tests.

Ports the deferred slice of ``capability-deck.test.ts`` (the bridge-ledger
cases landed in M1's ``test_contract_ledger.py``):

1. ``provision_deck`` — the data-driven profile assembler: ``authoring``
   yields the read-only built-in subset (the PROFILE_TABLE name-inversion
   trap, pinned), ``survey`` widens to every built-in, ``all`` additionally
   pulls in the app-novel cards, and ``box()`` hands back an ``AgentTool``
   list shaped exactly the way the conductor's ``options.tools`` expects
   (with defensive copies).
2. The novel cards — the checklist round-trips set/read, and the
   background-process card starts/polls/stops a **real** short-lived sleeper
   (asyncio timing care: a ~250 ms flush sleep before the poll, exactly the
   TS test's pacing).

Everything binds to a cwd-only context; nothing reaches the network and no
real MCP server is mounted.

Port note: the checklist built-in pair carries the *Python* framework's wire
names ``todo_read`` / ``todo_set`` (the TS framework spelled them
``todoread`` / ``todowrite``), so the mutating-name pin below uses
``todo_set``.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from typing import Any, Mapping

import pytest

from induscode.capability_deck import (
    AgentToolResult,
    AnyCapability,
    DeckContext,
    DeckFault,
    build_daemon_capability,
    build_todo_capability,
    cards_for_deck_profile,
    provision_deck,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

#: A minimal deck context bound to the repo's cwd; no backends wired.
CTX = DeckContext(cwd=os.getcwd())

#: The built-in tool names that must never appear in the read-only profile.
MUTATING_NAMES = ["write", "edit", "bash", "process", "todo_set"]

#: Names of every app-novel card the ``all`` profile should add.
APP_NAMES = ["todo", "bg-process", "task", "saas-action", "memory"]


def expect_agent_tool_shape(cap: AnyCapability) -> None:
    """Assert a value has the framework ``AgentTool`` shape the conductor
    consumes."""
    assert isinstance(cap.name, str)
    assert isinstance(cap.label, str)
    assert isinstance(cap.description, str)
    assert cap.parameters is not None
    assert callable(cap.execute)


@dataclass(frozen=True, slots=True)
class _FakeCapability:
    """A synthetic capability (structurally an ``AgentTool``)."""

    name: str
    label: str
    description: str
    parameters: Mapping[str, Any] = field(
        default_factory=lambda: {"type": "object", "properties": {}}
    )

    async def execute(
        self,
        tool_call_id: str,
        params: Any,
        signal: Any = None,
        on_update: Any = None,
    ) -> AgentToolResult:
        return AgentToolResult(content=({"type": "text", "text": f"ran {self.name}"},))


def fake_capability(name: str) -> AnyCapability:
    return _FakeCapability(name=name, label=name, description=f"synthetic {name}")


# ---------------------------------------------------------------------------
# (1) provision_deck — profile assembly
# ---------------------------------------------------------------------------


class TestProvisionDeck:
    def test_authoring_yields_the_read_only_builtin_subset(self) -> None:
        """authoring = no mutating tools, no app cards (the inversion trap:
        the deck profile maps to built-in membership tag `survey`)."""
        deck = provision_deck("authoring", CTX)
        names = [c.name for c in deck.tools()]

        # Observe-only built-ins are present.
        for expected in ["read", "ls", "grep", "find", "websearch", "webfetch"]:
            assert expected in names
        # No mutating built-in leaks into the read-only set.
        for banned in MUTATING_NAMES:
            assert banned not in names
        # No app-novel cards in the narrow profile.
        for app in APP_NAMES:
            assert app not in names

    def test_survey_widens_to_every_builtin_but_still_no_app_cards(self) -> None:
        names = [c.name for c in provision_deck("survey", CTX).tools()]
        assert "read" in names
        for mutating in MUTATING_NAMES:
            assert mutating in names
        for app in APP_NAMES:
            assert app not in names

    def test_all_includes_the_app_novel_cards_on_top_of_every_builtin(self) -> None:
        names = [c.name for c in provision_deck("all", CTX).tools()]
        # Every app-novel card is present.
        for app in APP_NAMES:
            assert app in names
        # The mutating built-ins are present too (all is the superset).
        for mutating in MUTATING_NAMES:
            assert mutating in names
        # all is a strict superset of authoring.
        authoring = [c.name for c in provision_deck("authoring", CTX).tools()]
        for name in authoring:
            assert name in names

    def test_box_returns_an_agent_tool_list_the_conductor_could_accept(self) -> None:
        box = provision_deck("all", CTX).box()
        assert isinstance(box, list)
        assert len(box) > 0
        for tool in box:
            expect_agent_tool_shape(tool)

        # The deck's two reads agree on membership and return independent lists.
        deck = provision_deck("all", CTX)
        a = deck.tools()
        b = deck.box()
        assert isinstance(b, list)
        assert sorted(t.name for t in b) == sorted(t.name for t in a)
        a.append(fake_capability("intruder"))
        assert "intruder" not in [t.name for t in deck.box()]

    def test_cards_for_deck_profile_rejects_an_unknown_profile(self) -> None:
        with pytest.raises(DeckFault, match="deck profile") as caught:
            cards_for_deck_profile("nope")  # type: ignore[arg-type]
        assert caught.value.kind == "unknown_capability"


# ---------------------------------------------------------------------------
# (2) todo card — set/read round-trip
# ---------------------------------------------------------------------------


class TestTodoCard:
    async def test_round_trips_set_then_read_of_the_same_checklist(self) -> None:
        todo = build_todo_capability(CTX)
        items = [
            {"task": "wire the deck", "state": "active", "weight": "high"},
            {"task": "write tests", "state": "pending", "weight": "normal"},
        ]

        set_result = await todo.execute("c1", {"action": "set", "items": items})
        assert set_result.details.action == "set"
        assert len(set_result.details.items) == 2

        read_result = await todo.execute("c2", {"action": "read"})
        assert read_result.details.action == "read"
        assert [item.task for item in read_result.details.items] == [
            "wire the deck",
            "write tests",
        ]
        # The rendered text surfaces the tasks to the model.
        assert read_result.content[0].type == "text"
        assert "wire the deck" in read_result.content[0].text


# ---------------------------------------------------------------------------
# (3) bg-process card — real-subprocess lifecycle
# ---------------------------------------------------------------------------


class TestBgProcessCard:
    async def test_starts_polls_and_stops_a_short_lived_sleeper(self) -> None:
        daemon = build_daemon_capability(CTX)

        # Start a short sleeper that prints a line we can poll for.
        started = await daemon.execute(
            "p1", {"action": "start", "command": "echo hello-bg && sleep 1"}
        )
        assert started.details.action == "start"
        assert started.details.ok is True
        handle_id = started.details.id
        assert isinstance(handle_id, str)

        # Give the echo a moment to flush, then poll its captured output.
        await asyncio.sleep(0.25)
        polled = await daemon.execute("p2", {"action": "poll", "id": handle_id})
        assert polled.details.action == "poll"
        assert polled.content[0].type == "text"
        assert "hello-bg" in polled.content[0].text

        # The process is tracked in the list.
        listed = await daemon.execute("p3", {"action": "list"})
        assert any(p.id == handle_id for p in listed.details.processes)

        # Stop it cleanly (it would exit on its own after sleep, but stop is
        # explicit).
        stopped = await daemon.execute("p4", {"action": "stop", "id": handle_id})
        assert stopped.details.action == "stop"
        assert stopped.details.ok is True

    async def test_polling_an_unknown_id_reports_an_error_without_throwing(
        self,
    ) -> None:
        daemon = build_daemon_capability(CTX)
        result = await daemon.execute(
            "p5", {"action": "poll", "id": "bg-does-not-exist"}
        )
        assert result.isError is True
        assert result.details.ok is False
