"""Window-budget / budget — pure budget math (port of TS
``src/window-budget/budget/index.ts``).

The arithmetic core of the window-budget subsystem, free of I/O, prompts, and
model calls:

- :func:`estimate_tokens` / :func:`estimate_message_tokens` /
  :func:`prefix_tokens` — heuristic token measurement and the forward
  cumulative-token array.
- :func:`is_over_budget` / :func:`budget_limit` — the window-relative trigger.
- :func:`plan_slice` — forward prefix-sum + binary-search cut planning that
  never splits a tool_call from its tool_result.
"""

from .estimate import estimate_message_tokens, estimate_tokens, prefix_tokens
from .gate import budget_limit, is_over_budget
from .slice import plan_slice

__all__ = [
    "budget_limit",
    "estimate_message_tokens",
    "estimate_tokens",
    "is_over_budget",
    "plan_slice",
    "prefix_tokens",
]
