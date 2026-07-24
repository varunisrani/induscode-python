"""Bridge-key minting — stable identifiers for enrolled MCP capabilities.

An enrolled bridge capability needs a key that is *the same* across sessions
for the same external tool, so re-enrolling is an idempotent upsert rather
than an accumulating duplicate. The catalog already settled this policy in the
contract: a :data:`BridgeKey` is "a content hash of the qualified
``<server>__<tool>`` name (and its schema) or a fresh ULID" — keyed by the
capability's *identity*, never by a working-directory digest.

This module implements both halves of that policy and nothing else:

- :func:`bridge_content_key` — the default. A deterministic digest of the
  qualified name plus the canonicalized parameter schema. Two enrollments of
  the same remote tool (same name, same schema) collapse to one key, so the
  ledger upsert is naturally idempotent and the live set never duplicates a
  tool just because a server reconnected.
- :func:`bridge_ulid_key` — an opt-in, monotonic, time-sortable ULID for the
  rare case a caller wants every enrollment to be a distinct event (e.g. an
  ephemeral, per-invocation graft) rather than a deduplicated identity.

Both return a branded :data:`BridgeKey`; neither touches the filesystem, the
clock-as-state, or any shared mutable value.

Port note — canonical-JSON parity with the TS lineage
-----------------------------------------------------
The content key must hash the same bytes the TS ``canonicalize`` produced, or
keys minted by the two runtimes diverge (analysis 03 risk 9). The decisions:

- **Objects**: keys sorted by UTF-16 code units (the TS ``a < b`` string
  comparison), serialized ``"key":value`` with no whitespace. Entries whose
  value is ``None`` are **dropped** — the Python stand-in for the TS filter
  on ``undefined``-valued entries. (TS kept JSON ``null`` values; Python
  cannot distinguish an in-memory "absent" from a JSON ``null`` once both are
  ``None``, so dict-entry ``None`` is read as *absent*, exactly where — and
  only where — TS dropped ``undefined``.)
- **Arrays**: order preserved (it is semantic in JSON Schema, e.g.
  ``required`` / ``enum``); ``None`` *elements* serialize as ``null`` — TS
  rendered both ``null`` and ``undefined`` array elements as ``"null"``.
- **Strings**: ``json.dumps(..., ensure_ascii=False)`` — matches
  ``JSON.stringify`` escaping (quote/backslash/control characters escaped,
  non-ASCII left raw).
- **Numbers**: integral floats print without the trailing ``.0`` (JS has one
  number type: ``1.0`` stringifies as ``"1"``); non-finite floats print as
  ``null`` (``JSON.stringify(NaN)`` → ``"null"``).
- **Everything non-JSON** (functions, arbitrary objects) prints as ``null``,
  mirroring ``JSON.stringify(value) ?? "null"`` on unserializable values.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping, Sequence
from hashlib import sha256

from indusagi.interop import QUALIFIER
from ulid import ULID
from ulid import constants as _ulid_constants

from ..contract import BridgeKey, Schema, bridge_key

__all__ = [
    "bridge_content_key",
    "bridge_ulid_key",
    "qualify_bridge_name",
]


def qualify_bridge_name(server: str, tool: str) -> str:
    """The qualified, collision-free name the model sees for a remote tool —
    ``"<server>__<tool>"``, using the framework's bridge :data:`QUALIFIER`.

    The protocol bridge already stamps this exact form onto each grafted
    tool's descriptor; we recompute it here only so a key can be minted
    *before* a descriptor is in hand (e.g. from a ``RemoteToolRef``-shaped
    pair).

    :param server: the owning MCP server's id
    :param tool: the remote tool's own (unqualified) name
    """
    return f"{server}{QUALIFIER}{tool}"


def _canonical_scalar(value: object) -> str:
    """Serialize one JSON scalar the way ``JSON.stringify`` would (see the
    module docstring for the number/None decisions)."""
    if value is None:
        return "null"
    if isinstance(value, bool):  # before int: bool is an int subclass
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return "null"  # JSON.stringify(NaN/Infinity) -> "null"
        if value.is_integer() and abs(value) < 1e21:
            return str(int(value))  # JS prints 1.0 as "1"
        return json.dumps(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    # Unserializable (the TS `JSON.stringify(value) ?? "null"` fallback).
    return "null"


def _canonicalize(value: object) -> str:
    """Stably serialize a parameter schema so two structurally-equal schemas
    hash to the same string regardless of key insertion order.

    A plain ``json.dumps`` of an unsorted mapping is order-sensitive:
    ``{a,b}`` and ``{b,a}`` would digest differently even though they describe
    the same parameters. This walks the value and sorts every object's keys
    (by UTF-16 code units, matching the TS string comparison), yielding a
    canonical form. Arrays keep their order (it is semantic in JSON Schema,
    e.g. ``required``/``enum``). Mapping entries whose value is ``None`` are
    dropped — the stand-in for the TS ``undefined`` filter.

    :param value: the schema (or any JSON-ish value) to canonicalize
    """
    if isinstance(value, Mapping):
        kept = [(str(k), v) for k, v in value.items() if v is not None]
        kept.sort(key=lambda kv: kv[0].encode("utf-16-be"))
        entries = (
            f"{json.dumps(k, ensure_ascii=False)}:{_canonicalize(v)}" for k, v in kept
        )
        return "{" + ",".join(entries) + "}"
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return "[" + ",".join(_canonicalize(item) for item in value) + "]"
    return _canonical_scalar(value)


def bridge_content_key(
    server: str,
    tool: str,
    parameters: Schema | None = None,
) -> BridgeKey:
    """Mint a content-addressed :data:`BridgeKey` from a remote tool's
    identity.

    The digest is taken over the qualified ``<server>__<tool>`` name and the
    canonicalized parameter schema, so the key is a pure function of *what the
    tool is*. Enrolling the same tool twice yields the same key — the ledger
    upsert deduplicates it — while a tool whose schema changed yields a new
    key, correctly surfacing it as a distinct capability.

    :param server: the owning MCP server's id
    :param tool: the remote tool's own (unqualified) name
    :param parameters: the tool's parameter schema (a raw JSON-schema mapping)
    """
    qualified = qualify_bridge_name(server, tool)
    schema_part = "" if parameters is None else _canonicalize(parameters)
    digest = sha256()
    digest.update(qualified.encode("utf-8"))
    digest.update(b" ")  # domain separator so name|schema cannot collide with name+schema
    digest.update(schema_part.encode("utf-8"))
    return bridge_key(f"bk_{digest.hexdigest()[:32]}")


def bridge_ulid_key(monotonic: bool = True) -> BridgeKey:
    """Mint a fresh, time-sortable :data:`BridgeKey` as a ULID.

    Use when each enrollment must be a *distinct* event rather than a
    deduplicated identity — for instance an ephemeral, per-invocation graft,
    or when two differently-configured connections to the same server should
    each get their own live entry. The ULID is monotonic within a process so
    ordering is stable.

    :param monotonic: when ``True`` (default) use ``python-ulid``'s
        process-monotonic provider so keys minted in the same millisecond
        remain strictly increasing (the TS ``monotonicFactory()``); pass
        ``False`` for a plain, independent ULID built from a fresh timestamp
        and randomness.
    """
    if monotonic:
        # python-ulid's shared ValueProvider increments the randomness when two
        # ULIDs land in the same millisecond — process-monotonic by default.
        return bridge_key(f"bk_{ULID()}")
    raw = (time.time_ns() // 1_000_000).to_bytes(
        _ulid_constants.TIMESTAMP_LEN, "big"
    ) + os.urandom(_ulid_constants.RANDOMNESS_LEN)
    return bridge_key(f"bk_{ULID(raw)}")
