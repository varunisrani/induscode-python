"""Live sub-agent progress: the delegate runner streams cumulative token spend
+ a compact activity stream back through ``on_progress``, and the signal hub
re-projects the framework ``tool_execution_update`` event into a
:class:`ToolUpdateSignal` carrying that progress.

Port-level coverage of work item 11 (delegate runner + tool_update plumbing):

- ``create_delegate_runner`` drives a fake sub-agent (the ``spawn`` test seam)
  and fires ``on_progress`` with a rising token total + activity lines as the
  sub-agent's transcript grows, then resolves with the final assistant text.
- ``translate_agent_event`` maps a ``tool_execution_update`` carrying a
  ``TaskDetails`` partial result to one ``tool_update`` signal with the
  pre-extracted ``tokens`` / ``activity``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from indusagi.agent import AgentToolResult, ToolExecutionUpdateEvent
from indusagi.ai import TextContent

from induscode.boot.runners.delegate_runner import (
    DelegateRunnerOptions,
    create_delegate_runner,
)
from induscode.capability_deck.cards.task import (
    ActivityLine,
    DelegateProgress,
    DelegateRequest,
    TaskDetails,
)
from induscode.conductor.contract import ToolUpdateSignal
from induscode.conductor.signal_hub import translate_agent_event


# ---------------------------------------------------------------------------
# A scripted fake sub-agent (the ``spawn`` seam)
# ---------------------------------------------------------------------------


class _FakeState:
    def __init__(self) -> None:
        self.messages: list[Any] = []
        self.error: str | None = None


class _FakeSubAgent:
    """A fake framework ``Agent``: ``prompt`` walks a scripted transcript,
    firing the subscribed listener after each step so the runner recomputes
    progress."""

    def __init__(self, steps: list[list[Any]]) -> None:
        # Each step is the FULL message list the transcript holds at that point.
        self._steps = steps
        self.state = _FakeState()
        self._listeners: list[Any] = []
        self.aborted = False

    def subscribe(self, fn: Any) -> Any:
        self._listeners.append(fn)

        def off() -> None:
            if fn in self._listeners:
                self._listeners.remove(fn)

        return off

    def abort(self) -> None:
        self.aborted = True

    async def prompt(self, _input: str) -> None:
        for snapshot in self._steps:
            self.state.messages = list(snapshot)
            for fn in list(self._listeners):
                fn({"type": "message_update"})


def _assistant(content: list[Any], *, input_tok: int = 0, output_tok: int = 0) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": content,
        "usage": {"input": input_tok, "output": output_tok},
    }


def _text(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def _tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"type": "toolCall", "name": name, "arguments": arguments}


# ---------------------------------------------------------------------------
# create_delegate_runner — live progress
# ---------------------------------------------------------------------------


class TestCreateDelegateRunner:
    def test_fires_on_progress_with_rising_tokens_and_activity(self) -> None:
        # Step 1: one tool call (no tokens yet). Step 2: tokens accrue + a
        # reasoning line. Step 3: more tokens + the final answer.
        steps = [
            [_assistant([_tool_call("grep", {"pattern": "foo"})])],
            [
                _assistant(
                    [_tool_call("grep", {"pattern": "foo"}), _text("scanning the tree")],
                    input_tok=100,
                    output_tok=20,
                )
            ],
            [
                _assistant(
                    [
                        _tool_call("grep", {"pattern": "foo"}),
                        _text("scanning the tree"),
                        _text("Found 3 call sites."),
                    ],
                    input_tok=300,
                    output_tok=50,
                )
            ],
        ]
        runner = create_delegate_runner(
            DelegateRunnerOptions(
                modelId="anything",
                cwd="/tmp",
                system="survey",
                spawn=lambda _obj, _ctx: _FakeSubAgent(steps),
            )
        )

        seen: list[DelegateProgress] = []
        result = asyncio.run(
            runner.run(
                DelegateRequest(objective="find foo"),
                None,
                lambda p: seen.append(p),
            )
        )

        # on_progress fired, and the token total only ever rose.
        assert len(seen) >= 2
        tokens = [p.tokens for p in seen]
        assert tokens == sorted(tokens)
        assert tokens[-1] == 350  # 300 + 50
        assert tokens[0] == 0

        # The activity stream split assistant content into reason + tool lines.
        final_activity = seen[-1].activity
        tones = {line.tone for line in final_activity}
        assert "tool" in tones and "reason" in tones
        assert any(line.text.startswith("Grep") for line in final_activity)
        assert any("Found 3 call sites." in line.text for line in final_activity)

        # The runner resolved with the final assistant text joined verbatim.
        assert result.ok is True
        assert "Found 3 call sites." in result.report

    def test_only_emits_on_signature_change(self) -> None:
        # Two identical snapshots in a row must coalesce to a single emit.
        same = [_assistant([_text("hello")], input_tok=10, output_tok=5)]
        runner = create_delegate_runner(
            DelegateRunnerOptions(
                modelId="anything",
                cwd="/tmp",
                system="survey",
                spawn=lambda _obj, _ctx: _FakeSubAgent([same, list(same), list(same)]),
            )
        )
        seen: list[DelegateProgress] = []
        asyncio.run(
            runner.run(DelegateRequest(objective="x"), None, lambda p: seen.append(p))
        )
        # The repeated identical snapshot collapses; only one distinct signature.
        assert len(seen) == 1
        assert seen[0].tokens == 15

    def test_empty_transcript_maps_to_a_non_ok_result(self) -> None:
        runner = create_delegate_runner(
            DelegateRunnerOptions(
                modelId="anything",
                cwd="/tmp",
                system="survey",
                spawn=lambda _obj, _ctx: _FakeSubAgent([[]]),
            )
        )
        result = asyncio.run(runner.run(DelegateRequest(objective="x")))
        assert result.ok is False
        assert result.report == "(no output)"

    def test_aborted_signal_short_circuits(self) -> None:
        class _Aborted:
            aborted = True

        runner = create_delegate_runner(
            DelegateRunnerOptions(
                modelId="anything",
                cwd="/tmp",
                system="survey",
                spawn=lambda _obj, _ctx: _FakeSubAgent([[_assistant([_text("x")])]]),
            )
        )
        result = asyncio.run(runner.run(DelegateRequest(objective="x"), _Aborted()))
        assert result.ok is False
        assert result.report == "delegation aborted"


# ---------------------------------------------------------------------------
# signal_hub — tool_execution_update → tool_update
# ---------------------------------------------------------------------------


class TestToolExecutionUpdateTranslation:
    def test_yields_a_tool_update_carrying_tokens_and_activity(self) -> None:
        activity = (
            ActivityLine(tone="tool", text="Grep (foo)"),
            ActivityLine(tone="reason", text="scanning the tree"),
        )
        partial = AgentToolResult(
            content=(TextContent(text="350 tokens"),),
            details=TaskDetails(
                delegated=True,
                ok=False,
                agent=None,
                tokens=350,
                activity=activity,
            ),
        )
        out = translate_agent_event(
            ToolExecutionUpdateEvent(
                toolCallId="task-1",
                toolName="task",
                args={"objective": "find foo"},
                partialResult=partial,
            )
        )
        assert len(out) == 1
        signal = out[0]
        assert isinstance(signal, ToolUpdateSignal)
        assert signal.kind == "tool_update"
        assert signal.id == "task-1"
        assert signal.tokens == 350
        assert signal.activity == activity

    def test_tolerates_a_partial_with_no_task_detail(self) -> None:
        # A non-task tool (or a partial that carries no tokens/activity) still
        # yields a tool_update, just with the two fields left None.
        out = translate_agent_event(
            ToolExecutionUpdateEvent(
                toolCallId="w-1",
                toolName="workflow",
                args=None,
                partialResult=AgentToolResult(content=(), details=None),
            )
        )
        assert len(out) == 1
        signal = out[0]
        assert isinstance(signal, ToolUpdateSignal)
        assert signal.id == "w-1"
        assert signal.tokens is None
        assert signal.activity is None
