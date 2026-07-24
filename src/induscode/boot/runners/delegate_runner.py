"""Boot helper: a live :class:`DelegateRunner` that makes the ``task`` tool real.

Port of TS ``src/boot/runners/delegate-runner.ts``.

The ``task`` capability (:mod:`induscode.capability_deck.cards.task`) advertises
sub-agent delegation but only *runs* it when a :class:`DelegateRunner` is wired
into the deck context under :data:`DELEGATE_HANDLE_KEY`; absent one it degrades
to a typed stub. This module supplies that runner.

Each delegated objective spins a *fresh, isolated* framework :class:`~indusagi.agent.Agent`
(the same ``Agent`` the conductor already drives) bound to the parent's model id
and credential resolver, given a survey-style system prompt and a deck that
DELIBERATELY excludes the ``task`` card. That exclusion is the recursion guard:
a sub-agent with no ``task`` tool cannot spawn its own sub-agents. The runner
submits one prompt, lets the sub-agent run its own tool loop to completion, then
extracts the final assistant turn's text as the single report handed back to the
parent.

The runner never raises out of :meth:`run`: a model that does not resolve, a
sub-agent error, or an empty transcript all map to a ``DelegateResult(ok=False,
report=...)`` so a delegation failure surfaces to the parent agent as an
ordinary tool error rather than crashing the turn.

The ``spawn`` / ``tools`` options are pure test seams — they let a unit test
drive the runner with an in-memory fake instead of a real network round-trip.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Protocol

from induscode.capability_deck import AgentTool, DeckContext, provision_deck
from induscode.conductor import ModelCatalog, ModelMatcher

from ...capability_deck.cards.task import (
    ActivityLine,
    DelegateProgress,
    DelegateRequest,
    DelegateResult,
    DelegateRunner,
)

__all__ = [
    "DelegateRunnerOptions",
    "DelegateSubAgent",
    "create_delegate_runner",
]


# ---------------------------------------------------------------------------
# The minimal sub-agent surface the runner drives
# ---------------------------------------------------------------------------


class DelegateSubAgent(Protocol):
    """The minimal sub-agent surface the runner drives.

    A real framework :class:`~indusagi.agent.Agent` satisfies this
    structurally; a test passes a lightweight fake via
    :attr:`DelegateRunnerOptions.spawn`. Only the pieces the runner touches are
    named — submit a prompt, abort, and read the resulting transcript/error
    afterward.
    """

    async def prompt(self, input: str) -> None: ...

    def abort(self) -> None: ...

    @property
    def state(self) -> Any:
        """The agent state: ``.messages`` (a sequence) and an optional
        ``.error`` string."""
        ...

    # Optional event subscription (the real framework Agent provides it). The
    # runner uses it to recompute live token spend as the sub-agent works; a
    # test fake may omit it, in which case no progress is reported. (A Python
    # Protocol cannot mark a method optional, so the runner probes with
    # ``getattr`` instead of declaring it here.)


# ---------------------------------------------------------------------------
# Transcript projection helpers
# ---------------------------------------------------------------------------


def _field(obj: Any, name: str, default: Any = None) -> Any:
    """Read ``name`` off a mapping key or an attribute, whichever the value
    carries (framework messages are dataclasses; tests may pass dicts)."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _sum_tokens(messages: Sequence[Any]) -> int:
    """Sum the token spend across a sub-agent's assistant turns.

    Each assistant message carries a ``usage`` of input/output token counts;
    this totals input + output across the transcript so far, tolerating
    messages that carry no usage (user/tool turns, or a turn still streaming).
    """
    total = 0
    for message in messages:
        usage = _field(message, "usage")
        if usage is not None:
            total += int(_field(usage, "input", 0) or 0)
            total += int(_field(usage, "output", 0) or 0)
    return total


def _one_line(text: str, max_len: int = 120) -> str:
    """Collapse text to a single trimmed line clipped to ``max_len`` chars."""
    flat = " ".join(text.split()).strip()
    if len(flat) > max_len:
        return f"{flat[: max_len - 1]}…"
    return flat


def _arg_preview(args: Any) -> str:
    """A compact ``(arg)`` preview from a tool call's first argument value."""
    if not isinstance(args, dict) or len(args) == 0:
        return ""
    value = next(iter(args.values()))
    if isinstance(value, str):
        text = value
    else:
        import json

        try:
            text = json.dumps(value)
        except Exception:
            text = str(value)
    return f" ({_one_line(str(text), 56)})"


def _build_activity(messages: Sequence[Any]) -> tuple[ActivityLine, ...]:
    """Project a sub-agent's recent activity into compact display lines.

    Splits assistant messages into reasoning/answer snippets and tool calls,
    newest last, capped at the last ~14 so the stream stays light to ship over
    the progress channel.
    """
    out: list[ActivityLine] = []
    for message in messages:
        if _field(message, "role") != "assistant":
            continue
        content = _field(message, "content")
        if not isinstance(content, (list, tuple)):
            continue
        for part in content:
            part_type = _field(part, "type")
            if part_type == "text":
                text = _field(part, "text")
                if isinstance(text, str) and text.strip():
                    out.append(ActivityLine(tone="reason", text=_one_line(text)))
            elif part_type == "thinking":
                thinking = _field(part, "thinking")
                if isinstance(thinking, str) and thinking.strip():
                    out.append(ActivityLine(tone="reason", text=_one_line(thinking)))
            elif part_type == "toolCall":
                name = _field(part, "name")
                if isinstance(name, str):
                    label = name[:1].upper() + name[1:]
                    out.append(
                        ActivityLine(
                            tone="tool",
                            text=f"{label}{_arg_preview(_field(part, 'arguments'))}",
                        )
                    )
    return tuple(out[-14:])


def _final_assistant_text(messages: Sequence[Any]) -> str:
    """Extract the report text from a finished sub-agent transcript.

    Walks backward to the last ``assistant`` message and joins its
    ``type=='text'`` blocks; thinking and tool-call blocks carry no report and
    are skipped. Returns ``''`` when there is no assistant turn (or it produced
    no text), which the caller maps to a ``'(no output)'`` report.
    """
    for message in reversed(list(messages)):
        if _field(message, "role") != "assistant":
            continue
        content = _field(message, "content")
        if not isinstance(content, (list, tuple)):
            return content if isinstance(content, str) else ""
        parts: list[str] = []
        for block in content:
            if _field(block, "type") == "text":
                text = _field(block, "text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


class DelegateRunnerOptions:
    """Configuration for :func:`create_delegate_runner`.

    A plain options bag (the TS interface). ``spawn`` and ``tools`` are pure
    test seams.
    """

    def __init__(
        self,
        *,
        modelId: str,
        cwd: str,
        system: str,
        getApiKey: Callable[[str], Awaitable[str | None] | str | None] | None = None,
        spawn: Callable[[str, str | None], DelegateSubAgent] | None = None,
        tools: Callable[[], list[AgentTool]] | None = None,
    ) -> None:
        #: The model id the sub-agent runs under (the parent's resolved model).
        self.modelId = modelId
        #: The working directory the sub-agent's deck is scoped to.
        self.cwd = cwd
        #: The system prompt that shapes the sub-agent's behaviour.
        self.system = system
        #: Per-call credential resolver, forwarded to the framework Agent.
        self.getApiKey = getApiKey
        #: Test seam: build the sub-agent from the objective.
        self.spawn = spawn
        #: Test seam: the tool deck the sub-agent runs with.
        self.tools = tools


# ---------------------------------------------------------------------------
# Runner factory
# ---------------------------------------------------------------------------


class _LiveDelegateRunner:
    """A live :class:`DelegateRunner` bound to a resolved model + options."""

    def __init__(self, options: DelegateRunnerOptions, model: Any) -> None:
        self._options = options
        # Resolved once up front; ``None`` means every run reports ok=False
        # rather than raising (a misconfigured model can never crash a turn).
        self._model = model

    def _spawn_agent(self, request: DelegateRequest) -> DelegateSubAgent:
        from indusagi.agent import Agent

        opts = self._options
        if opts.tools is not None:
            tools = opts.tools()
        else:
            # The sub-agent's deck — the 'authoring' profile excludes the
            # ``task`` card, so the sub-agent cannot recurse into delegation.
            tools = provision_deck("authoring", DeckContext(cwd=opts.cwd)).tools()
        initial_state: dict[str, Any] = {
            # ``model`` is guaranteed non-None here: the run() guard returns
            # early when no spawn seam was given and the model did not resolve.
            "model": self._model,
            "systemPrompt": opts.system,
            "tools": list(tools),
        }
        kwargs: dict[str, Any] = {}
        if opts.getApiKey is not None:
            kwargs["get_api_key"] = opts.getApiKey
        return Agent(initial_state=initial_state, **kwargs)  # type: ignore[return-value]

    async def run(
        self,
        request: DelegateRequest,
        signal: object | None = None,
        on_progress: Callable[[DelegateProgress], None] | None = None,
    ) -> DelegateResult:
        opts = self._options
        if opts.spawn is None and self._model is None:
            return DelegateResult(ok=False, report="no model resolved for delegation")
        if signal is not None and bool(getattr(signal, "aborted", False)):
            return DelegateResult(ok=False, report="delegation aborted")

        # Fold any parent-supplied context into the objective so the otherwise
        # history-less sub-agent starts with everything it needs.
        objective = (
            f"{request.objective}\n\nContext:\n{request.context}"
            if request.context
            else request.objective
        )

        agent: DelegateSubAgent = (
            opts.spawn(request.objective, request.context)
            if opts.spawn is not None
            else self._spawn_agent(request)
        )

        # Forward cancellation: an abort raised mid-run calls agent.abort().
        on_abort = agent.abort
        add_listener = getattr(signal, "add_event_listener", None) or getattr(
            signal, "addEventListener", None
        )
        if add_listener is not None:
            try:
                add_listener("abort", on_abort)
            except Exception:
                add_listener = None

        # Stream live token spend while the sub-agent works: recompute the
        # running total on every agent event and report it (only when it
        # changes) so the host's background-agents panel shows a live count. The
        # framework Agent provides ``subscribe``; a fake without it reports
        # nothing.
        last_signature = ""

        def report_progress() -> None:
            nonlocal last_signature
            if on_progress is None:
                return
            messages = _field(agent.state, "messages") or ()
            tokens = _sum_tokens(messages)
            activity = _build_activity(messages)
            signature = f"{tokens}:{len(activity)}"
            if signature != last_signature:
                last_signature = signature
                on_progress(DelegateProgress(tokens=tokens, activity=activity))

        off_progress: Callable[[], None] | None = None
        subscribe = getattr(agent, "subscribe", None)
        if on_progress is not None and callable(subscribe):
            off_progress = subscribe(lambda _event: report_progress())

        try:
            await agent.prompt(objective)
            report_progress()
        except Exception as cause:  # noqa: BLE001 — a sub-agent failure is a
            # delegation failure, not a crash of the parent's tool call.
            message = str(cause)
            return DelegateResult(ok=False, report=message or "delegation failed")
        finally:
            if off_progress is not None:
                try:
                    off_progress()
                except Exception:
                    pass
            remove_listener = getattr(signal, "remove_event_listener", None) or getattr(
                signal, "removeEventListener", None
            )
            if add_listener is not None and remove_listener is not None:
                try:
                    remove_listener("abort", on_abort)
                except Exception:
                    pass

        error = _field(agent.state, "error")
        report = _final_assistant_text(_field(agent.state, "messages") or ())
        return DelegateResult(
            ok=error is None and len(report) > 0,
            report=error if error is not None else (report or "(no output)"),
        )


def create_delegate_runner(opts: DelegateRunnerOptions) -> DelegateRunner:
    """Build a live :class:`DelegateRunner` the host wires into the deck context.

    The model is resolved once up front; if the id resolves to nothing the
    runner still builds but every :meth:`run` reports ``ok=False`` rather than
    raising, so a misconfigured model can never crash the parent's turn.

    :param opts: the model id, cwd, system prompt, and optional credential/test
        seams
    :returns: a runner satisfying the task card's :class:`DelegateRunner`
        contract
    """
    # Resolve the framework Model once (same pattern the conductor uses).
    card = ModelMatcher(ModelCatalog()).resolve_card(opts.modelId)
    model = card.model if card is not None else None
    return _LiveDelegateRunner(opts, model)
