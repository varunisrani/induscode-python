"""Window-budget — public barrel (port of TS ``src/window-budget/index.ts``).

The context-window budgeting subsystem: token measurement, slice planning,
and transcript condensing (with branch-archival collapsed in behind a scope
flag). Re-exports the frozen contract types plus the live functions: the
budget math (``estimate_tokens`` / ``is_over_budget`` / ``plan_slice``), the
summarization core (``summarize`` / ``condense_scope``), and the
conductor-consumable condenser factory (``create_condenser`` / ``condense``).

This is the app's OWN compaction engine over :mod:`indusagi.ai` messages and
``complete_simple`` — it feeds the conductor's ``CondenseFn`` seam and is
deliberately NOT merged with the framework's :mod:`indusagi.runtime.memory`
compactor (different message types, policy semantics, prompts, and digest
headers; see :mod:`induscode.window_budget.condenser`).
"""

from .budget import (
    budget_limit,
    estimate_message_tokens,
    estimate_tokens,
    is_over_budget,
    plan_slice,
    prefix_tokens,
)
from .condenser import DEFAULT_POLICY, condense, condense_scope, create_condenser
from .contract import (
    AgentMessage,
    Api,
    BudgetPolicy,
    CompleteFn,
    CondensePlan,
    Condenser,
    CondenserDeps,
    CondenseScope,
    Model,
    Summary,
    TokenEstimate,
    Usage,
)
from .summarize import (
    CONDENSER_BRIEF,
    SummarizeDeps,
    build_summary_prompt,
    flatten_transcript,
    summarize,
)

__all__ = [
    "AgentMessage",
    "Api",
    "BudgetPolicy",
    "CONDENSER_BRIEF",
    "CompleteFn",
    "CondensePlan",
    "CondenseScope",
    "Condenser",
    "CondenserDeps",
    "DEFAULT_POLICY",
    "Model",
    "SummarizeDeps",
    "Summary",
    "TokenEstimate",
    "Usage",
    "budget_limit",
    "build_summary_prompt",
    "condense",
    "condense_scope",
    "create_condenser",
    "estimate_message_tokens",
    "estimate_tokens",
    "flatten_transcript",
    "is_over_budget",
    "plan_slice",
    "prefix_tokens",
    "summarize",
]
