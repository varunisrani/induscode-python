"""Window-budget — model-driven summarization (port of TS
``src/window-budget/summarize/condense.ts``).

:func:`summarize` is the single condensing primitive: given the dropped
prefix of a transcript and a :class:`SummarizeDeps` bundle, it flattens those
messages, asks the injectable model completer to write a structured digest,
and returns a synthetic :class:`~induscode.window_budget.contract.Summary`
message that stands in for the slice it covers.

Both condensing scopes flow through this one function:

- ``"session"`` — the active-session checkpoint (head condensed, tail kept by
  the caller).
- ``"branch"``  — an abandoned branch archived into one message.

The only difference is the scope flag forwarded into
:func:`~.prompt.build_summary_prompt` (which selects the framing line).
:func:`condense_scope` is the thin branch-archival entrypoint that pins
``scope="branch"``.

The completer is injectable (:attr:`SummarizeDeps.complete`, default the
framework's :func:`indusagi.ai.complete_simple` — verified Python signature
``(model, context, options=None, logger=None) -> AssistantMessage``) so tests
run with no network — pass a stub that returns a canned
:class:`indusagi.ai.AssistantMessage`. When no ``model`` is supplied there is
nothing to call, so :func:`summarize` degrades to a deterministic local
digest rather than guessing a model — keeping it usable in a bare/offline
build.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import Any

from indusagi.ai import (
    AssistantMessage,
    Context,
    SimpleStreamOptions,
    UserMessage,
    complete_simple,
)

from ..contract import (
    AgentMessage,
    CompleteFn,
    CondenseScope,
    Model,
    Summary,
)
from .prompt import CONDENSER_BRIEF, build_summary_prompt, flatten_transcript

__all__ = [
    "SummarizeDeps",
    "condense_scope",
    "flatten_transcript",
    "summarize",
]


# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class SummarizeDeps:
    """What :func:`summarize` needs. Every field is optional so the function
    is network-free-testable: omit ``model`` for a local fallback digest, or
    inject a ``complete`` stub for a scripted model response.
    """

    # Injectable completer (default: framework complete_simple).
    complete: CompleteFn | None = None

    # The summarization model. When omitted, a deterministic local digest is used.
    model: Model | None = None

    # Which kind of condense this is; defaults to "session".
    scope: CondenseScope = "session"

    # An earlier digest to refresh/extend (iterative-refresh / branch carry-in).
    prior_digest: str | None = None

    # Cancellation signal forwarded to the completer (the framework's
    # CancelToken — kept opaque here; it lands on SimpleStreamOptions.signal).
    signal: Any = None

    # Optional cap on the digest size, in tokens, forwarded to the
    # completer's `maxTokens`. A modest ceiling keeps the summary itself from
    # eating the window. When omitted the model's own default applies.
    max_tokens: int | None = None


# ---------------------------------------------------------------------------
# Synthetic summary message
# ---------------------------------------------------------------------------

# The header line stamped onto the synthetic summary so a human (and the next
# condense pass, via the `digest:` flattener case) can tell it apart from a
# real user turn. Re-authored wording (verbatim from the TS rebuild) — not
# the legacy `<summary>` framing, and DISTINCT from the framework
# `indusagi.runtime.memory` compactor's `[condensed earlier context]` heading.
_DIGEST_HEADER = "[session digest — older turns condensed]"
_BRANCH_HEADER = "[branch digest — archived from a path not taken]"


def _to_summary_message(digest: str, scope: CondenseScope) -> AgentMessage:
    """Wrap digest text into a synthetic :data:`AgentMessage`. Modeled as a
    plain ``user``-role message carrying the digest as text: it is the
    simplest legal ``AgentMessage``, passes through the LLM conversion
    natively, and the conductor splices it straight back into the message
    list with no special handling."""
    header = _BRANCH_HEADER if scope == "branch" else _DIGEST_HEADER
    return UserMessage(
        content=f"{header}\n\n{digest}",
        timestamp=int(time.time() * 1000),
    )


def _text_of(message: AssistantMessage) -> str:
    """Extract the concatenated text from a completer's assistant message."""
    parts: list[str] = []
    for block in message.content:
        if getattr(block, "type", None) == "text" and block.text.strip():
            parts.append(block.text)
    return "\n".join(parts).strip()


def _local_fallback_digest(
    messages: list[AgentMessage], prior_digest: str | None = None
) -> str:
    """The offline fallback digest used when no ``model`` is supplied. It is
    not a model summary — it simply records that the slice was elided and
    preserves the prior digest if one was carried in, so a bare build never
    silently loses the marker."""
    lines = [
        "# Carryover",
        f"{len(messages)} earlier message(s) were elided without a summarization model bound.",
    ]
    if prior_digest and prior_digest.strip():
        lines.extend(["", prior_digest.strip()])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------


async def summarize(
    messages: list[AgentMessage],
    deps: SummarizeDeps | None = None,
) -> Summary:
    """Summarize a slice of dropped messages into a single synthetic
    :class:`~induscode.window_budget.contract.Summary`.

    One code path for both scopes — ``deps.scope`` (default ``"session"``)
    only changes the prompt framing. With a ``model`` bound it calls
    ``deps.complete`` (default :func:`indusagi.ai.complete_simple`) once with
    :data:`~.prompt.CONDENSER_BRIEF` as the system prompt and
    :func:`~.prompt.build_summary_prompt` as the user turn; otherwise it
    returns a deterministic local digest. Never raises on an empty model
    reply — it falls back to the local digest so a ``Summary`` is always
    produced.

    :returns: a ``Summary`` whose ``message`` replaces the ``covered_count``
        source messages it summarizes.
    """
    if deps is None:
        deps = SummarizeDeps()
    scope: CondenseScope = deps.scope
    covered_count = len(messages)

    # No model bound → deterministic, network-free local digest.
    if deps.model is None:
        digest = _local_fallback_digest(messages, deps.prior_digest)
        return Summary(message=_to_summary_message(digest, scope), covered_count=covered_count)

    prompt = build_summary_prompt(messages, scope, deps.prior_digest)
    context = Context(
        systemPrompt=CONDENSER_BRIEF,
        messages=[UserMessage(content=prompt, timestamp=int(time.time() * 1000))],
    )
    options = SimpleStreamOptions(reasoning="high")
    if deps.max_tokens is not None:
        options.maxTokens = deps.max_tokens
    if deps.signal is not None:
        options.signal = deps.signal

    complete: CompleteFn = deps.complete if deps.complete is not None else complete_simple
    reply = await complete(deps.model, context, options)

    digest = _text_of(reply)
    final_digest = digest or _local_fallback_digest(messages, deps.prior_digest)
    return Summary(
        message=_to_summary_message(final_digest, scope),
        covered_count=covered_count,
    )


async def condense_scope(
    messages: list[AgentMessage],
    deps: SummarizeDeps | None = None,
) -> Summary:
    """Branch-archival entrypoint: condense an abandoned branch into one
    summary message. A thin wrapper that pins ``scope="branch"`` and
    delegates to :func:`summarize` — the branch case is the same machinery,
    not a separate engine."""
    base = deps if deps is not None else SummarizeDeps()
    return await summarize(messages, replace(base, scope="branch"))
