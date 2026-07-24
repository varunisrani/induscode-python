"""Window-budget — behavioral tests (port of ``window-budget.test.ts``, all
10 cases).

Pure, network-free coverage of the context-window budgeting subsystem:

1. ``estimate_tokens`` grows with content.
2. ``is_over_budget`` is false under the threshold, true over it.
3. ``plan_slice`` keeps the recent tail and never splits a
   toolCall/toolResult pair — even when the ideal cut lands mid tool-group it
   snaps to a safe boundary.
4. ``create_condenser`` (with a scripted, no-network completer) condenses an
   over-budget transcript to a smaller ``[summary, *recent]`` list, and
   leaves an under-budget transcript unchanged (the SAME list object — the
   identity the conductor's no-op path relies on).
5. ``condense_scope`` (branch) produces a branch-flavored digest.

No network: the only model call path is exercised through an injected
``CompleteFn`` stub that returns a canned ``AssistantMessage``. Fixtures are
the real ``indusagi.ai`` message dataclasses (+ ``create_zero_usage``), not
dict literals — the TS mock object literals become frozen dataclass
instances here.
"""

from __future__ import annotations

from typing import Any

from indusagi.ai import (
    AssistantMessage,
    Context,
    Model,
    ModelCost,
    SimpleStreamOptions,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    create_zero_usage,
)

from induscode.window_budget import (
    AgentMessage,
    BudgetPolicy,
    CompleteFn,
    CondenserDeps,
    SummarizeDeps,
    condense_scope,
    create_condenser,
    estimate_tokens,
    is_over_budget,
    plan_slice,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def user(text: str) -> UserMessage:
    """A user turn carrying the given text."""
    return UserMessage(content=text, timestamp=0)


def assistant_text(text: str) -> AssistantMessage:
    """A plain assistant text turn."""
    return AssistantMessage(
        content=(TextContent(text=text),),
        api="mock-ai",
        provider="mock",
        model="mock/m",
        usage=create_zero_usage(),
        stopReason="stop",
        timestamp=0,
    )


def assistant_tool_call(call_id: str, name: str = "bash") -> AssistantMessage:
    """An assistant turn that issues a single tool call with the given id."""
    call = ToolCall(id=call_id, name=name, arguments={"cmd": "ls"})
    return AssistantMessage(
        content=(call,),
        api="mock-ai",
        provider="mock",
        model="mock/m",
        usage=create_zero_usage(),
        stopReason="toolUse",
        timestamp=0,
    )


def tool_result(call_id: str, text: str = "ok") -> ToolResultMessage:
    """The tool result that pairs with ``assistant_tool_call``'s call id."""
    return ToolResultMessage(
        toolCallId=call_id,
        toolName="bash",
        content=(TextContent(text=text),),
        isError=False,
        timestamp=0,
    )


def mock_model(context_window: int) -> Model:
    """A small mock model with a configurable context window."""
    return Model(
        id="mock/m",
        name="Mock",
        api="mock-ai",
        provider="mock",
        baseUrl="",
        reasoning=False,
        input=("text",),
        cost=ModelCost(input=0, output=0, cacheRead=0, cacheWrite=0),
        contextWindow=context_window,
        maxTokens=4096,
    )


def scripted_completer(
    reply_text: str,
) -> tuple[CompleteFn, list[dict[str, Any]]]:
    """A no-network ``CompleteFn`` that records what it was asked and returns
    a scripted assistant reply. The reply text is short so the resulting
    summary message is much smaller than the dropped prefix it replaces."""
    calls: list[dict[str, Any]] = []

    async def complete(
        model: Model,
        context: Context,
        options: SimpleStreamOptions | None = None,
        logger: Any = None,
    ) -> AssistantMessage:
        first = context.messages[0] if context.messages else None
        user_text = (
            first.content
            if first is not None and isinstance(first.content, str)
            else ""
        )
        calls.append({"system_prompt": context.systemPrompt, "user_text": user_text})
        return AssistantMessage(
            content=(TextContent(text=reply_text),),
            api="mock-ai",
            provider="mock",
            model="mock/m",
            usage=create_zero_usage(),
            stopReason="stop",
            timestamp=0,
        )

    return complete, calls


# ---------------------------------------------------------------------------
# 1. estimate_tokens grows with content
# ---------------------------------------------------------------------------


class TestEstimateTokens:
    def test_grows_monotonically_as_more_content_is_added(self) -> None:
        empty = estimate_tokens([])
        one = estimate_tokens([user("hello world")])
        longer = estimate_tokens([user("hello world" * 50)])
        more = estimate_tokens(
            [user("hello world"), assistant_text("a reply with some substance")]
        )

        assert empty == 0
        assert one > empty
        assert longer > one
        assert more > one


# ---------------------------------------------------------------------------
# 2. is_over_budget: false under threshold, true over
# ---------------------------------------------------------------------------


class TestIsOverBudget:
    policy = BudgetPolicy(trigger_ratio=0.5, keep_recent=100)

    def test_is_false_for_a_tiny_transcript_well_under_the_window(self) -> None:
        model = mock_model(100_000)
        assert is_over_budget([user("hi")], model, self.policy) is False

    def test_is_true_once_the_estimate_crosses_the_window_relative_limit(self) -> None:
        # Tiny window so a moderate transcript blows past trigger_ratio * window.
        model = mock_model(20)
        big: list[AgentMessage] = [user("x" * 2000), assistant_text("y" * 2000)]
        assert is_over_budget(big, model, self.policy) is True


# ---------------------------------------------------------------------------
# 3. plan_slice: keeps the tail and never splits a toolCall/toolResult pair
# ---------------------------------------------------------------------------


class TestPlanSlice:
    def test_partitions_exactly_dropped_prefix_kept_suffix(self) -> None:
        messages: list[AgentMessage] = [
            user("first"),
            assistant_text("second"),
            user("third"),
            assistant_text("fourth"),
        ]
        plan = plan_slice(messages, BudgetPolicy(trigger_ratio=1, keep_recent=1))
        assert len(plan.dropped) + len(plan.kept) == len(messages)
        assert plan.dropped == messages[: plan.cut]
        assert plan.kept == messages[plan.cut :]

    def test_keeps_everything_when_the_whole_transcript_fits_the_tail_budget(self) -> None:
        messages: list[AgentMessage] = [user("a"), assistant_text("b")]
        plan = plan_slice(messages, BudgetPolicy(trigger_ratio=1, keep_recent=1_000_000))
        assert plan.cut == 0
        assert plan.dropped == []
        assert plan.kept == messages

    def test_never_lets_the_kept_tail_begin_with_a_tool_result(self) -> None:
        # Layout: the ideal cut by token-count would land *between* the
        # toolCall and its toolResult (orphaning the result). The forward snap
        # must advance past the leading toolResult so the tail starts on a
        # legal turn.
        #
        # Index:   0           1                     2                3
        #          user(big) | assistant(toolCall) | toolResult     | user(recent)
        call_id = "call-1"
        messages: list[AgentMessage] = [
            user("x" * 4000),  # big head, dominates the prefix sum
            assistant_tool_call(call_id),  # small
            tool_result(call_id),  # small — naive cut could land here
            user("recent tail"),
        ]

        # keep_recent chosen so the ideal boundary falls right around the tool pair.
        plan = plan_slice(messages, BudgetPolicy(trigger_ratio=1, keep_recent=30))

        # Whatever the cut, kept[0] must NOT be the orphaned tool result.
        if plan.kept:
            assert getattr(plan.kept[0], "role", None) != "toolResult"

        # And the pair must never be split across the dropped/kept boundary:
        # if the toolCall (index 1) is dropped, its toolResult (index 2) must
        # be dropped too.
        call_dropped = any(
            getattr(m, "role", None) == "assistant"
            and any(
                getattr(b, "type", None) == "toolCall" and b.id == call_id
                for b in m.content
            )
            for m in plan.dropped
        )
        result_dropped = any(
            getattr(m, "role", None) == "toolResult"
            and getattr(m, "toolCallId", None) == call_id
            for m in plan.dropped
        )
        # The call and its result are on the same side of the cut.
        assert call_dropped == result_dropped


# ---------------------------------------------------------------------------
# 4. create_condenser: condenses over-budget, passes through under-budget
# ---------------------------------------------------------------------------


class TestCreateCondenser:
    policy = BudgetPolicy(trigger_ratio=0.5, keep_recent=80)

    async def test_condenses_an_over_budget_transcript_to_summary_plus_recent(self) -> None:
        model = mock_model(40)  # tiny window → easy to exceed
        complete, calls = scripted_completer("# Objective\nrebuild done\n# Carryover\nnone")
        condenser = create_condenser(
            CondenserDeps(complete=complete, model=model, policy=self.policy)
        )

        messages: list[AgentMessage] = [
            user("old turn one " * 40),
            assistant_text("old reply one " * 40),
            user("old turn two " * 40),
            assistant_text("old reply two " * 40),
            user("most recent question"),
        ]

        out = await condenser(messages)

        # The completer was invoked exactly once with the condenser brief + prompt.
        assert len(calls) == 1
        assert calls[0]["system_prompt"]

        # Output is strictly smaller than the input (head folded into one digest).
        assert len(out) < len(messages)
        assert estimate_tokens(out) < estimate_tokens(messages)

        # First message is the synthetic digest carrying the scripted reply text.
        first = out[0]
        assert getattr(first, "role", None) == "user"
        first_text = first.content
        assert isinstance(first_text, str) and "rebuild done" in first_text

        # The most-recent verbatim turn survives at the tail of the output.
        last = out[-1]
        assert last.content == "most recent question"

    async def test_leaves_an_under_budget_transcript_unchanged_identity(self) -> None:
        model = mock_model(1_000_000)  # huge window → never over budget
        complete, calls = scripted_completer("should not be called")
        condenser = create_condenser(
            CondenserDeps(complete=complete, model=model, policy=self.policy)
        )

        messages: list[AgentMessage] = [user("hello"), assistant_text("hi there")]
        out = await condenser(messages)

        assert out is messages  # same reference: untouched
        assert len(calls) == 0  # no summarization happened

    async def test_is_a_no_op_identity_when_no_model_is_bound(self) -> None:
        condenser = create_condenser()  # no deps at all
        messages: list[AgentMessage] = [user("a"), assistant_text("b")]
        out = await condenser(messages)
        assert out is messages


# ---------------------------------------------------------------------------
# 5. condense_scope (branch) produces a branch summary
# ---------------------------------------------------------------------------


class TestCondenseScopeBranch:
    async def test_produces_a_branch_flavored_digest_over_the_injected_completer(
        self,
    ) -> None:
        model = mock_model(100_000)
        complete, calls = scripted_completer(
            "# Objective\nexplored a dead end\n# Carryover\nnone"
        )
        branch: list[AgentMessage] = [
            user("try approach A"),
            assistant_text("approach A did not pan out"),
        ]

        summary = await condense_scope(branch, SummarizeDeps(complete=complete, model=model))

        # One model call, covering both branch messages.
        assert len(calls) == 1
        assert summary.covered_count == len(branch)

        # The synthetic message is a user-role digest carrying the branch
        # header and the scripted reply.
        msg = summary.message
        assert getattr(msg, "role", None) == "user"
        assert isinstance(msg.content, str)
        text = msg.content
        assert "branch" in text.lower()
        assert "explored a dead end" in text
