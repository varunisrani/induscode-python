"""Slice planner — decides *where* to cut the transcript when it is over
budget (port of TS ``src/window-budget/budget/slice.ts``).

:func:`plan_slice` partitions a transcript into a ``dropped`` prefix (older
messages destined for a summary) and a ``kept`` suffix (the verbatim recent
tail), choosing the boundary so the tail holds roughly ``policy.keep_recent``
tokens. It does this with a FORWARD prefix-sum + BINARY SEARCH (not a
backward accumulate-and-snap):

1. Build the cumulative-token array ``prefix`` (forward, monotonic).
2. The total is ``prefix[n]``; we want the tail to be ~``keep_recent``
   tokens, so the *ideal* cut sits at the first index ``i`` whose suffix
   ``prefix[n] - prefix[i]`` has fallen to ``<= keep_recent``. Equivalently,
   the first ``i`` with ``prefix[i] >= prefix[n] - keep_recent``. That
   predicate is monotonic in ``i``, so we BINARY-SEARCH the lower bound of
   the threshold ``prefix[n] - keep_recent`` over ``prefix``.
3. Snap the resulting index FORWARD to the nearest *legal* boundary so we
   never land between a tool_call and its matching tool_result. A boundary is
   legal iff the message it lands on is not a ``toolResult`` (a tool result
   always belongs with the assistant turn that issued the call, so the tail
   may never begin with one).

If the whole transcript already fits within ``keep_recent``, or snapping
forward consumes everything, the cut is ``0`` (nothing condensable — keep it
all).

Port note: role probing is ``getattr`` duck typing over the message
dataclasses (the TS structural ``isRecord``/``.role`` reads), so the agent's
custom session messages — which carry roles like ``bashExecution`` /
``branchSummary`` — are all legal tail starts; only ``toolResult`` is glued
to its issuing assistant turn.
"""

from __future__ import annotations

from ..contract import AgentMessage, BudgetPolicy, CondensePlan
from .estimate import prefix_tokens

__all__ = [
    "plan_slice",
]


# ---------------------------------------------------------------------------
# Boundary legality
# ---------------------------------------------------------------------------


def _is_legal_tail_start(message: AgentMessage) -> bool:
    """A ``toolResult`` message must stay glued to the assistant turn that
    issued its ``toolCall``. So the *kept tail* may never begin with a tool
    result — that would orphan it from the (dropped) call. Every other role
    is a legal tail-start.

    :param message: the message that would become ``kept[0]`` for a candidate cut
    :returns: ``True`` if a cut landing on this message is legal
    """
    return getattr(message, "role", None) != "toolResult"


def _snap_forward(messages: list[AgentMessage], candidate: int) -> int:
    """Snap a candidate cut index FORWARD to the nearest legal boundary:
    advance past any leading ``toolResult`` messages so the kept tail starts
    on a user/assistant/custom turn, never mid tool-call group.

    :returns: the snapped index in ``[candidate, len(messages)]``
    """
    cut = candidate
    while cut < len(messages) and not _is_legal_tail_start(messages[cut]):
        cut += 1
    return cut


# ---------------------------------------------------------------------------
# Forward prefix-sum + binary search
# ---------------------------------------------------------------------------


def _lower_bound(prefix: list[int], threshold: float) -> int:
    """Binary-search the lower bound: the smallest index ``i`` in
    ``[0, len(prefix))`` with ``prefix[i] >= threshold``. ``prefix`` is
    monotonically non-decreasing, so the predicate flips exactly once and a
    standard half-open bisection finds it in O(log n). Returns
    ``len(prefix) - 1`` if no index satisfies it.
    """
    lo = 0
    hi = len(prefix) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if prefix[mid] >= threshold:
            hi = mid
        else:
            lo = mid + 1
    return lo


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def plan_slice(messages: list[AgentMessage], policy: BudgetPolicy) -> CondensePlan:
    """Plan the condense slice for a transcript under a
    :class:`~induscode.window_budget.contract.BudgetPolicy`.

    Chooses the cut via forward prefix-sum + binary search for the boundary
    that keeps ~``policy.keep_recent`` recent tokens, then snaps that
    boundary forward to a legal point (never between a tool_call and its
    tool_result).

    :returns: a :class:`~induscode.window_budget.contract.CondensePlan` with
        the chosen ``cut``, the ``kept`` tail (``messages[cut:]``) and the
        ``dropped`` head (``messages[:cut]``). ``cut == 0`` when nothing is
        condensable.
    """
    n = len(messages)
    if n == 0:
        return CondensePlan(cut=0, kept=[], dropped=[])

    # Forward cumulative-token array: prefix[i] = tokens of messages[0:i].
    prefix = prefix_tokens(messages)
    total = prefix[n]

    # If the whole transcript already fits in the recent-tail budget, keep all.
    if total <= policy.keep_recent:
        return CondensePlan(cut=0, kept=list(messages), dropped=[])

    # Ideal cut: first index whose suffix has shrunk to <= keep_recent, i.e.
    # the lower bound of (total - keep_recent) over the forward prefix array.
    threshold = total - policy.keep_recent
    ideal = _lower_bound(prefix, threshold)

    # Snap forward to a legal boundary (don't orphan a tool result from its call).
    cut = _snap_forward(messages, ideal)

    # Snapping forward can swallow everything (e.g. a long trailing
    # tool-result run): then there is nothing to drop — keep all.
    if cut >= n:
        return CondensePlan(cut=0, kept=list(messages), dropped=[])

    return CondensePlan(
        cut=cut,
        kept=list(messages[cut:]),
        dropped=list(messages[:cut]),
    )
