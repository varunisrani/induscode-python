"""Budget gate — the trigger predicate for the window-budget subsystem
(port of TS ``src/window-budget/budget/gate.ts``).

:func:`is_over_budget` answers the single question "is the transcript large
enough that we should condense before the next turn?" by comparing a token
estimate against a window-relative threshold derived from the model's
``contextWindow`` and the caller-supplied
:class:`~induscode.window_budget.contract.BudgetPolicy`.

The threshold is computed as::

    limit = (contextWindow - reserve_tokens?) * trigger_ratio

i.e. optional fixed headroom is carved off the window first, then the
remaining capacity is scaled by the window-relative trigger ratio. This keeps
the trigger free of baked-in token counts — ``trigger_ratio`` lives in
``(0, 1]`` and ``reserve_tokens`` is an optional config value, never a
fingerprint constant.
"""

from __future__ import annotations

from ..contract import AgentMessage, BudgetPolicy, Model
from .estimate import estimate_tokens

__all__ = [
    "budget_limit",
    "is_over_budget",
]


def budget_limit(model: Model, policy: BudgetPolicy) -> float:
    """Compute the absolute token limit at which condensing should fire for a
    given model and policy. Exposed for callers that want the number itself
    (e.g. to display headroom) rather than just the boolean.

    ``reserve_tokens`` (when present) is subtracted from the window before
    the ratio is applied; the result is floored at ``0`` so a misconfigured
    reserve larger than the window can never yield a negative limit.
    """
    reserve = policy.reserve_tokens if policy.reserve_tokens is not None else 0
    usable = max(0, model.contextWindow - reserve)
    return usable * policy.trigger_ratio


def is_over_budget(
    messages: list[AgentMessage],
    model: Model,
    policy: BudgetPolicy,
) -> bool:
    """Decide whether the transcript is over budget for the given model and
    policy.

    Uses the heuristic :func:`~.estimate.estimate_tokens` over the serialized
    transcript and compares it to :func:`budget_limit`. Returns ``True`` once
    the estimate strictly exceeds the limit — the signal the conductor uses
    to kick off a condense.
    """
    estimate = estimate_tokens(messages)
    return estimate > budget_limit(model, policy)
