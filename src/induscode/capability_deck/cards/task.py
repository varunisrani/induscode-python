"""Task capability — delegate a self-contained piece of work to a sub-agent.

App-novel wiring. The ``task`` tool lets the primary agent hand off a bounded
objective (e.g. "find every call site of ``foo`` and summarize them") to a
fresh sub-agent that runs its own tool loop and reports back a single result,
keeping the parent's context window clean.

The actual sub-agent runner is NOT owned by this card — it is a framework /
swarm concern injected through :attr:`DeckContext.framework` under the
:data:`DELEGATE_HANDLE_KEY` key. When that handle is present the capability
delegates to it; when it is absent (tests, headless tooling, a host that has
not wired the swarm) the capability degrades gracefully to a clearly-typed
stub that reports delegation is unavailable rather than throwing. Either way
the card builds a valid :data:`Capability` and the deck assembles and runs.

Port note: the TypeBox schema becomes a dict-literal JSON Schema, and a
defensive runtime guard replaces the compile-time requirement on
``objective``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from indusagi.agent import AgentToolResult
from indusagi.ai import TextContent

from ..contract import Capability, CapabilityCard, DeckContext, Schema, capability_id

__all__ = [
    "ActivityLine",
    "ActivityTone",
    "DELEGATE_HANDLE_KEY",
    "DelegateProgress",
    "DelegateRequest",
    "DelegateResult",
    "DelegateRunner",
    "TaskDetails",
    "build_task_capability",
    "task_card",
]


#: The kind of step an :class:`ActivityLine` represents, used to colour it.
ActivityTone = Literal["reason", "tool", "result"]


# ---------------------------------------------------------------------------
# Delegate handle (injected via DeckContext.framework)
# ---------------------------------------------------------------------------

#: Key under which a host wires a live delegate runner into the deck context.
DELEGATE_HANDLE_KEY = "delegate"


@dataclass(frozen=True, slots=True, kw_only=True)
class DelegateRequest:
    """A single delegated objective handed to the sub-agent runner."""

    # The self-contained objective the sub-agent should accomplish.
    objective: str
    # Optional named agent profile to run as (e.g. "explorer", "reviewer").
    agent: str | None = None
    # Optional extra context the parent wants the sub-agent to start with.
    context: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DelegateResult:
    """The single result a sub-agent reports back to the parent."""

    # Whether the sub-agent considers the objective met.
    ok: bool
    # The sub-agent's final report, surfaced to the parent agent verbatim.
    report: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityLine:
    """One line of a sub-agent's live activity stream (for the drill-in view)."""

    # What kind of step this is, used to colour it.
    tone: ActivityTone
    # The display text (already shortened to a single line).
    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class DelegateProgress:
    """Live progress a running sub-agent streams back while it works."""

    # Cumulative tokens the sub-agent has spent so far (input + output).
    tokens: int
    # The sub-agent's recent activity (reasoning + tool steps), newest last.
    activity: tuple[ActivityLine, ...] = ()


class DelegateRunner(Protocol):
    """The contract a host's sub-agent runner must satisfy to be wired in.

    Intentionally minimal: the deck only needs a way to run one objective
    under cancellation and get one report back. How the runner spawns the
    sub-agent (in-process loop, worktree, separate process) is entirely the
    host's concern. A runner *may* also expose a ``list_agents()`` returning
    the named profiles it offers; the tool description surfaces them when
    present (read via ``getattr``, the Python stand-in for the TS optional
    method).
    """

    def run(
        self,
        request: DelegateRequest,
        signal: object | None = None,
        on_progress: Callable[[DelegateProgress], None] | None = None,
    ) -> Awaitable[DelegateResult]:
        """Run one delegated objective and resolve with the sub-agent's report.

        When an ``on_progress`` callback is supplied the runner streams live
        metrics (token spend + a compact activity stream) as the sub-agent
        works, so the host can surface them (the background-agents panel).
        Optional — a runner may ignore it.
        """
        ...


def _read_delegate_runner(ctx: DeckContext) -> DelegateRunner | None:
    handle = (ctx.framework or {}).get(DELEGATE_HANDLE_KEY)
    if handle is not None and callable(getattr(handle, "run", None)):
        return handle  # type: ignore[return-value] — structural check above
    return None


def _list_agents(runner: DelegateRunner | None) -> Sequence[str]:
    lister = getattr(runner, "list_agents", None)
    if callable(lister):
        try:
            return tuple(lister())
        except Exception:
            return ()
    return ()


# ---------------------------------------------------------------------------
# Parameters (dict-literal JSON Schema)
# ---------------------------------------------------------------------------

_TASK_PARAMS: Schema = {
    "type": "object",
    "properties": {
        "objective": {
            "type": "string",
            "description": (
                "A complete, self-contained statement of what the sub-agent should "
                "accomplish. Include everything it needs; it does not share your "
                "conversation history."
            ),
        },
        "agent": {
            "type": "string",
            "description": (
                "Optional named sub-agent profile to run as. Omit to use the "
                "default profile."
            ),
        },
        "context": {
            "type": "string",
            "description": "Optional extra background the sub-agent should start with.",
        },
    },
    "required": ["objective"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class TaskDetails:
    """Structured detail returned alongside the model-facing content."""

    # True when a delegate runner handled the objective.
    delegated: bool
    # True when the sub-agent (or stub) considers the objective met.
    ok: bool
    # The agent profile that ran, if one was named.
    agent: str | None = None
    # Cumulative tokens the sub-agent spent — streamed live on progress updates.
    tokens: int | None = None
    # The sub-agent's recent activity — streamed live for the drill-in view.
    activity: tuple[ActivityLine, ...] | None = None


def _base_description(agents: Sequence[str]) -> str:
    roster = f" Available sub-agent profiles: {', '.join(agents)}." if agents else ""
    return (
        "Delegate a focused, self-contained piece of work to a sub-agent that runs its own "
        "tool loop and returns a single report. Use this to keep your own context clean when a "
        "task is well-scoped — searching a large codebase, drafting a file, or investigating a "
        "question end-to-end. Give a complete `objective`; the sub-agent does not see your "
        "conversation." + roster
    )


_STUB_NOTE = (
    "Sub-agent delegation is not wired in this environment, so the objective was not run. "
    "Wire a DelegateRunner into the deck context to enable it, or perform the work inline "
    "with the other tools."
)


def _field(params: object, key: str) -> object:
    if isinstance(params, Mapping):
        return params.get(key)
    return getattr(params, key, None)


# ---------------------------------------------------------------------------
# Capability builder
# ---------------------------------------------------------------------------


class _TaskCapability:
    """The live task/delegate capability — structurally an ``AgentTool``."""

    name = "task"
    label = "Delegate task"
    parameters: Schema = _TASK_PARAMS

    def __init__(self, runner: DelegateRunner | None) -> None:
        self._runner = runner
        self.description = _base_description(_list_agents(runner))

    async def execute(
        self,
        tool_call_id: str,
        params: object,
        signal: object = None,
        on_update: object = None,
    ) -> AgentToolResult:
        del tool_call_id
        agent_raw = _field(params, "agent")
        agent = agent_raw if isinstance(agent_raw, str) else None
        if self._runner is None:
            return AgentToolResult(
                content=(TextContent(text=_STUB_NOTE),),
                details=TaskDetails(delegated=False, ok=False, agent=agent),
                isError=True,
            )
        objective = _field(params, "objective")
        if not isinstance(objective, str) or objective == "":
            return AgentToolResult(
                content=(
                    TextContent(text="`objective` is required to delegate a task."),
                ),
                details=TaskDetails(delegated=False, ok=False, agent=agent),
                isError=True,
            )
        context_raw = _field(params, "context")
        context = context_raw if isinstance(context_raw, str) else None

        def on_progress(progress: DelegateProgress) -> None:
            # Stream live token spend as a tool_update so the background-agents
            # panel can show a running token count next to the elapsed clock.
            # The ``details`` carries the structured tokens + activity; the
            # console reads them off the re-projected ``tool_update`` signal.
            if not callable(on_update):
                return
            on_update(
                AgentToolResult(
                    content=(TextContent(text=f"{progress.tokens} tokens"),),
                    details=TaskDetails(
                        delegated=True,
                        ok=False,
                        agent=agent,
                        tokens=progress.tokens,
                        activity=progress.activity,
                    ),
                )
            )

        result = await self._runner.run(
            DelegateRequest(objective=objective, agent=agent, context=context),
            signal,
            on_progress,
        )
        return AgentToolResult(
            content=(TextContent(text=result.report),),
            details=TaskDetails(delegated=True, ok=result.ok, agent=agent),
            isError=not result.ok,
        )


def build_task_capability(ctx: DeckContext) -> _TaskCapability:
    """Build the task/delegate capability.

    If a :class:`DelegateRunner` is present on the context it is bound and the
    tool truly delegates; otherwise the tool builds anyway and returns a
    typed, non-throwing stub result so the deck stays assemblable in every
    environment.

    :param ctx: the deck context; an optional delegate runner is read from
        ``ctx.framework[DELEGATE_HANDLE_KEY]``
    """
    return _TaskCapability(_read_delegate_runner(ctx))


def _build(ctx: DeckContext) -> Capability:
    return build_task_capability(ctx)


#: Catalog row for the task/delegate capability.
task_card = CapabilityCard(
    id=capability_id("task"),
    title="Delegate task",
    summary="Hand a self-contained objective to a sub-agent and receive one report back.",
    build=_build,
)
