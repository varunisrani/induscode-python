"""Window-budget — the condenser factory (the conductor-consumable seam;
port of TS ``src/window-budget/condenser.ts``).

:func:`create_condenser` ties the three pure pieces together into a single
function the conductor can drop into its auto-compaction hook:

1. **Gate**   — :func:`~.budget.is_over_budget` asks "is this transcript
   large enough to condense?" against the bound model's window and the
   :class:`~.contract.BudgetPolicy`.
2. **Slice**  — :func:`~.budget.plan_slice` splits the transcript into a
   ``dropped`` head (older turns to fold away) and a verbatim ``kept`` tail,
   never cutting between a ``toolCall`` and its ``toolResult``.
3. **Condense** — :func:`~.summarize.summarize` turns the dropped head into
   one synthetic digest message (scope ``"session"``), via the injectable
   model completer.

The returned value is a :data:`~.contract.Condenser` — structurally the
conductor ``CondenseFn``
(``(messages) -> list[AgentMessage] | Awaitable[list[AgentMessage]]``):

- When over budget it returns ``[summary_message, *kept]`` (a strictly
  smaller transcript: one digest in place of the dropped prefix, plus the
  recent tail).
- Otherwise it returns the input list unchanged — the SAME list object (the
  no-op identity the conductor expects when nothing needs doing; tests pin
  ``is``-identity on this path).

It is **network-free-testable**: with no ``model`` bound the gate cannot
measure a window, so the condenser is an identity transform; inject a
:class:`~.contract.CompleteFn` stub (and a ``model``) to drive the summary
path with no real API call.

Branch-archival is *not* a second engine — :func:`condense_scope` forwards to
the shared :func:`~.summarize.summarize` core pinned to scope ``"branch"``.
:func:`condense` is the matching session-scope entrypoint. Both are
re-exported here so callers can summarize a slice directly without building a
full ``Condenser``.

TWO COMPACTION ENGINES — KEEP THEM DISTINCT (analysis 05 §1 / risk-3)
---------------------------------------------------------------------
This module is the app's **conductor ``CondenseFn``** seam. The framework
ships its own compactor, :mod:`indusagi.runtime.memory`
(``should_compact`` / ``find_cut_point`` / ``summarize`` / ``compact``), but
it is a DIFFERENT engine and is never wired into the conductor:

============  =============================================  ==========================================
              window_budget (this module)                    indusagi.runtime.memory (framework)
============  =============================================  ==========================================
message type  ``indusagi.ai`` ``AgentMessage`` (+ agent      ``llmgateway.contract.Turn``
              custom messages)
keep_recent   **tokens** (default 6000)                      **turns** (default 8)
trigger       ratio **0.75** of the window                   ratio **0.8**
completer     ``indusagi.ai.complete_simple`` (injectable)   ``ModelInvoker``
digest head   ``[session digest …]`` / ``[branch digest …]``  ``[condensed earlier context]``
============  =============================================  ==========================================

Do not substitute one for the other: the policies, prompts, and digest
headers differ, and tests pin this module's headers.
"""

from __future__ import annotations

from dataclasses import replace

from .budget import is_over_budget, plan_slice
from .contract import (
    AgentMessage,
    BudgetPolicy,
    CompleteFn,
    Condenser,
    CondenserDeps,
    Model,
    Summary,
)
from .summarize import SummarizeDeps, condense_scope, summarize

__all__ = [
    "DEFAULT_POLICY",
    "condense",
    "condense_scope",
    "create_condenser",
]


# ---------------------------------------------------------------------------
# Default policy (config-sourced thresholds)
# ---------------------------------------------------------------------------

#: The fallback :class:`~.contract.BudgetPolicy` when the caller supplies
#: none. These are ordinary configuration defaults — a window-relative ratio
#: plus a token tail — computed from the model's own context window rather
#: than fixed magic numbers.
#:
#: - ``trigger_ratio`` 0.75 — condense once ~three-quarters of the window is used.
#: - ``keep_recent``   6000 — keep roughly the last 6k tokens of turns verbatim.
#: - ``reserve_tokens`` 2048 — carve a little headroom off the window first.
DEFAULT_POLICY = BudgetPolicy(
    trigger_ratio=0.75,
    keep_recent=6000,
    reserve_tokens=2048,
)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def create_condenser(deps: CondenserDeps | None = None) -> Condenser:
    """Build a :data:`~.contract.Condenser` from a
    :class:`~.contract.CondenserDeps` bundle. The result plugs straight into
    the conductor's ``CondenseFn`` seam.

    Behavior of the returned condenser, given a transcript ``messages``:

    - If no ``model`` is bound (so the window is unknown), or the transcript
      is **not** over budget, return ``messages`` **unchanged** (the same
      list object).
    - Otherwise ``plan_slice`` the transcript; if there is nothing to drop
      (``cut == 0``) return it unchanged; else ``summarize`` the dropped head
      (scope ``"session"``) and return ``[summary.message, *plan.kept]``.

    All dependencies are optional, so ``create_condenser()`` yields a
    working, network-free condenser (a no-op until a model and policy are
    supplied).
    """
    if deps is None:
        deps = CondenserDeps()
    policy: BudgetPolicy = deps.policy if deps.policy is not None else DEFAULT_POLICY
    model: Model | None = deps.model
    complete: CompleteFn | None = deps.complete

    async def condenser(messages: list[AgentMessage]) -> list[AgentMessage]:
        # No model → no window to measure against → nothing to do (identity).
        if model is None:
            return messages

        # Under budget → leave the transcript exactly as-is (conductor no-op).
        if not is_over_budget(messages, model, policy):
            return messages

        # Decide where to cut (forward prefix-sum + binary search, tool-pair safe).
        plan = plan_slice(messages, policy)
        if plan.cut == 0 or not plan.dropped:
            # Nothing condensable (everything is within the recent tail) → identity.
            return messages

        # Fold the dropped head into one synthetic digest, then splice it
        # ahead of the verbatim recent tail.
        summary = await condense(plan.dropped, SummarizeDeps(complete=complete, model=model))
        return [summary.message, *plan.kept]

    return condenser


# ---------------------------------------------------------------------------
# Direct summarization entrypoints (session + branch)
# ---------------------------------------------------------------------------


async def condense(
    messages: list[AgentMessage],
    deps: SummarizeDeps | None = None,
) -> Summary:
    """Session-scope summarization: fold a slice of dropped messages into one
    digest for the active session. A thin wrapper over the shared
    :func:`~.summarize.summarize` core pinned to scope ``"session"`` (the
    default), so callers don't pass the flag."""
    base = deps if deps is not None else SummarizeDeps()
    return await summarize(messages, replace(base, scope="session"))
