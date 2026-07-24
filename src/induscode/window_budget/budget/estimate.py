"""Token estimation — the heuristic "meter stick" for the window-budget
subsystem (port of TS ``src/window-budget/budget/estimate.ts``).

Before we can decide whether the transcript is over budget (``gate.py``) or
where to slice it (``slice.py``), we need a cheap, deterministic estimate of
how many tokens each :data:`AgentMessage` occupies. We do *not* call a
tokenizer; we walk the serialized content and apply a small, transparent
weighting model.

Design notes (clean-room, deliberately distinct from any chars/4 + flat-image
baseline):

- The estimate is computed over a *serialization* of each message's payload,
  not over a JSON blob of the whole object — structural framing (braces,
  quotes, field names) is accounted for with small per-block adds rather than
  being measured character-for-character.
- Constants below are this module's OWN tunables (a fractional
  bytes-per-token divisor plus per-block framing adds and a flat image cost).
  They are intentionally not the legacy fingerprint values — and they are
  NOT the framework's: ``indusagi``'s own estimator uses 4.0 chars/token;
  this app-level meter keeps its independent 3.6. Do not conflate the two.
- The estimator is conservative (rounds up, adds framing) so the gate fires a
  little early rather than a little late — overflowing the window is worse
  than condensing one turn sooner than strictly necessary.

Port note: TS probed messages structurally (``isRecord`` + ``.role`` reads
over plain objects). Python transcripts are frozen dataclasses
(:mod:`indusagi.ai` messages plus the :mod:`indusagi.agent` custom kinds), so
the probing here is ``getattr`` duck typing over a ``role`` discriminator —
and the agent's custom messages (``bashExecution`` / ``custom`` /
``branchSummary`` / ``compactionSummary``) get explicit branches because the
Python ``indusagi.ai.AgentMessage`` alias does not include them (analysis 05
risk-2): falling through to generic serialization for known roles would
silently mis-weigh them.
"""

from __future__ import annotations

import dataclasses
import json
import math

from ..contract import AgentMessage

__all__ = [
    "estimate_message_tokens",
    "estimate_tokens",
    "prefix_tokens",
]


# ---------------------------------------------------------------------------
# Tunable constants (this module's own heuristic values)
# ---------------------------------------------------------------------------

# Average serialized characters per token. English-ish text and JSON tend to
# pack a little under four characters per token for most tokenizers; we use a
# slightly conservative 3.6 so the estimate skews high. (App-OWN constant —
# the framework's estimator uses 4.0; keep them distinct.)
CHARS_PER_TOKEN = 3.6

# Flat token cost charged for one inline image block (resolution-agnostic).
IMAGE_TOKENS = 1024

# Tokens added per message to cover role/turn framing in the wire format.
MESSAGE_FRAMING_TOKENS = 4

# Tokens added per structured block (text/thinking/toolCall/toolResult part).
BLOCK_FRAMING_TOKENS = 2

# Tokens added per tool call to cover the call envelope (id + name framing).
TOOLCALL_ENVELOPE_TOKENS = 6


# ---------------------------------------------------------------------------
# Per-message serialization → character weight
# ---------------------------------------------------------------------------

# Sentinel distinguishing "attribute absent" from "attribute is None" — the
# Python analogue of the TS `=== undefined` probe.
_MISSING = object()


def _jsonable(value: object) -> object:
    """``json.dumps`` fallback for non-JSON values: dataclasses flatten to
    their field dict; anything else degrades to ``str()`` (we only ever
    measure the serialized *length*, fidelity is irrelevant)."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    return str(value)


def _safe_json(value: object) -> str:
    """JSON-serialize that never raises (cycles/exotic values → empty string).
    Compact separators mirror ``JSON.stringify``'s no-spaces output so the
    character weights stay comparable to the TS originals."""
    try:
        return json.dumps(value, default=_jsonable, separators=(",", ":"))
    except Exception:
        return ""


def _weigh_block(block: object) -> tuple[int, int]:
    """Sum the character weight of a single content block and report whether
    it was an image (images are billed as a flat token cost, not by character
    length).

    Returns ``(chars, images)``: ``chars`` feeds the chars-per-token divisor;
    ``images`` is a count multiplied by :data:`IMAGE_TOKENS` later.
    """
    if isinstance(block, str):
        return (len(block), 0)

    block_type = getattr(block, "type", None)
    if block_type == "text":
        text = getattr(block, "text", None)
        return (len(text) if isinstance(text, str) else 0, 0)
    if block_type == "thinking":
        thinking = getattr(block, "thinking", None)
        return (len(thinking) if isinstance(thinking, str) else 0, 0)
    if block_type == "image":
        # Flat cost; do NOT measure the (often base64) `data` length.
        return (0, 1)
    if block_type == "toolCall":
        name = getattr(block, "name", None)
        chars = len(name) if isinstance(name, str) else 0
        arguments = getattr(block, "arguments", _MISSING)
        if arguments is not _MISSING:
            chars += len(_safe_json(arguments))
        return (chars, 0)

    # Unknown/custom block: fall back to measuring its serialized form.
    return (len(_safe_json(block)), 0)


def _weigh_content(content: object) -> tuple[int, int, int]:
    """Weigh a string-or-blocks ``content`` field: ``(chars, images,
    framing)`` where framing counts one :data:`BLOCK_FRAMING_TOKENS` per
    block (a bare string counts as one block)."""
    chars = 0
    images = 0
    framing = 0
    if isinstance(content, str):
        chars += len(content)
        framing += BLOCK_FRAMING_TOKENS
    elif isinstance(content, (list, tuple)):
        for block in content:
            block_chars, block_images = _weigh_block(block)
            chars += block_chars
            images += block_images
            framing += BLOCK_FRAMING_TOKENS
    return (chars, images, framing)


def _weigh_message(message: AgentMessage) -> tuple[int, int, int]:
    """Total raw character weight + image count + framing-token total for one
    message, dispatched by ``role``. Truly unknown roles fall through to a
    generic serialization so they still contribute to the estimate.
    """
    chars = 0
    images = 0
    framing = MESSAGE_FRAMING_TOKENS

    role = getattr(message, "role", None)

    if role == "user":
        content_chars, content_images, content_framing = _weigh_content(
            getattr(message, "content", None)
        )
        return (chars + content_chars, images + content_images, framing + content_framing)

    if role == "assistant":
        content = getattr(message, "content", None)
        if isinstance(content, (list, tuple)):
            for block in content:
                block_chars, block_images = _weigh_block(block)
                chars += block_chars
                images += block_images
                framing += BLOCK_FRAMING_TOKENS
                if getattr(block, "type", None) == "toolCall":
                    framing += TOOLCALL_ENVELOPE_TOKENS
        error_message = getattr(message, "errorMessage", None)
        if isinstance(error_message, str):
            chars += len(error_message)
        return (chars, images, framing)

    if role == "toolResult":
        tool_name = getattr(message, "toolName", None)
        if isinstance(tool_name, str):
            chars += len(tool_name)
        content_chars, content_images, content_framing = _weigh_content(
            getattr(message, "content", None)
        )
        chars += content_chars
        images += content_images
        framing += content_framing + TOOLCALL_ENVELOPE_TOKENS
        return (chars, images, framing)

    # --- agent custom session messages (EXPLICIT branches — the Python
    # `indusagi.ai.AgentMessage` alias excludes these; see contract.py) -----

    if role == "bashExecution":
        command = getattr(message, "command", None)
        output = getattr(message, "output", None)
        if isinstance(command, str):
            chars += len(command)
        if isinstance(output, str):
            chars += len(output)
        return (chars, images, framing + BLOCK_FRAMING_TOKENS)

    if role == "custom":
        content_chars, content_images, content_framing = _weigh_content(
            getattr(message, "content", None)
        )
        return (chars + content_chars, images + content_images, framing + content_framing)

    if role in ("branchSummary", "compactionSummary"):
        summary = getattr(message, "summary", None)
        if isinstance(summary, str):
            chars += len(summary)
        return (chars, images, framing + BLOCK_FRAMING_TOKENS)

    # Unrecognized role: serialize generically (matches the TS default arm).
    chars += len(_safe_json(message))
    return (chars, images, framing + BLOCK_FRAMING_TOKENS)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def estimate_message_tokens(message: AgentMessage) -> int:
    """Estimate the token cost of one message in isolation. Exposed so the
    slice planner can build a prefix-sum without re-deriving the per-message
    weight.

    Cost = ``ceil(serialized_chars / CHARS_PER_TOKEN)`` + framing tokens +
    ``images * IMAGE_TOKENS``. Always ``>= 0`` and biased high (conservative).
    """
    chars, images, framing = _weigh_message(message)
    text_tokens = math.ceil(chars / CHARS_PER_TOKEN)
    return text_tokens + framing + images * IMAGE_TOKENS


def estimate_tokens(messages: list[AgentMessage]) -> int:
    """Estimate the total token cost of a transcript: the sum of every
    message's :func:`estimate_message_tokens`. This is a pure heuristic — the
    gate prefers a provider-anchored figure when one exists, and only falls
    back to this.

    Note: an empty transcript estimates to exactly ``0`` (no per-message
    framing is charged when there are no messages).
    """
    total = 0
    for message in messages:
        total += estimate_message_tokens(message)
    return total


def prefix_tokens(messages: list[AgentMessage]) -> list[int]:
    """Build a FORWARD prefix-sum array of per-message token estimates.

    Returns a list of length ``len(messages) + 1`` where ``result[i]`` is the
    total estimated tokens of ``messages[0:i]`` (so ``result[0] == 0`` and
    ``result[len(messages)] == estimate_tokens(messages)``). This
    monotonically non-decreasing array is exactly what ``plan_slice``
    binary-searches to find the cut boundary in O(log n).
    """
    prefix: list[int] = [0] * (len(messages) + 1)
    for index, message in enumerate(messages):
        prefix[index + 1] = prefix[index] + estimate_message_tokens(message)
    return prefix
