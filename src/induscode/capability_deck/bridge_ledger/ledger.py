"""The immutable bridge ledger — event-sourced enrollment of MCP capabilities.

MCP tools are grafted in and pulled out over a session's life: a server
connects and contributes a handful of tools, another disconnects, the same
server reconnects after a hot-reload. Rather than mutate a shared module-level
list of live tools (which makes "who's enrolled right now" a function of call
order and hides every past change), enrollment here is an **append-only event
log** folded into a **derived snapshot**.

- :class:`BridgeLedger` is a plain immutable value: the ordered
  :class:`BridgeEntry` log, its already-folded :class:`LedgerSnapshot`, and
  the next sequence number to stamp.
- Every mutation (:func:`enroll_bridge_card`, :func:`retire`,
  :func:`withdraw_server`) returns a *new* ledger; the input is never touched.
  ``enroll`` is an upsert (re-enrolling a key replaces its entry), ``retire``
  is a splice (the keyed entry is removed from the live view).
- The live view is produced solely by the contract's pure
  :func:`reduce_ledger` fold, so the snapshot can never drift from the log.

The log is the source of truth; the snapshot is a cache of its fold. Because
both live on the value, callers read ``ledger.snapshot.live`` directly and
never re-reduce by hand.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from ..contract import (
    AnyCapability,
    BridgeEntry,
    BridgeKey,
    LedgerSnapshot,
    reduce_ledger,
)
from .key import bridge_content_key

__all__ = [
    "BridgeLedger",
    "EnrollRequest",
    "bridge_ledger_from_log",
    "empty_bridge_ledger",
    "enroll_bridge_card",
    "live_capabilities",
    "live_capabilities_for_server",
    "retire",
    "withdraw_server",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class BridgeLedger:
    """An immutable, event-sourced view of MCP tool enrollment.

    Holds the append-only :class:`BridgeEntry` log, the
    :class:`LedgerSnapshot` that is its current fold, and the sequence number
    the next appended entry will carry. Treat every instance as frozen: the
    enroll/retire/withdraw helpers derive a new ledger rather than editing
    this one in place.
    """

    # The append-only enrollment event log, in append order.
    log: tuple[BridgeEntry, ...]
    # The current fold of `log` — the live capabilities and per-server counts.
    snapshot: LedgerSnapshot
    # The sequence number the next appended `BridgeEntry` will carry.
    next_seq: int


@dataclass(frozen=True, slots=True, kw_only=True)
class EnrollRequest:
    """The fields an enrollment supplies; the ledger stamps ``op``, ``seq``,
    and ``at``.

    A caller names the capability, the owning server, and optionally a
    pre-minted :data:`BridgeKey`; when the key is omitted it is
    content-addressed from the capability's identity so re-enrolling the same
    tool is idempotent.
    """

    # The grafted capability to enroll (its `name` is the qualified tool name).
    capability: AnyCapability
    # Id of the external MCP server that owns the capability.
    server: str
    # Optional explicit key; content-addressed from the capability when omitted.
    key: BridgeKey | None = None


def _now_iso() -> str:
    """An ISO-8601 UTC timestamp in the TS ``Date.toISOString()`` form."""
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def empty_bridge_ledger() -> BridgeLedger:
    """An empty ledger: no events, an empty live view, sequence numbering at 1."""
    return BridgeLedger(log=(), snapshot=reduce_ledger(()), next_seq=1)


def bridge_ledger_from_log(log: Sequence[BridgeEntry]) -> BridgeLedger:
    """Rebuild a ledger value from a persisted event log.

    The log is authoritative, so a ledger is fully reconstructable from it:
    fold it for the snapshot and resume sequence numbering one past its
    high-water mark. Use when rehydrating enrollment state across a restart.

    :param log: the persisted append-only entries, in any order (sorted on fold)
    """
    snapshot = reduce_ledger(log)
    high_water = 0
    for entry in log:
        if entry.seq > high_water:
            high_water = entry.seq
    return BridgeLedger(log=tuple(log), snapshot=snapshot, next_seq=high_water + 1)


def _resolve_key(req: EnrollRequest) -> BridgeKey:
    """Resolve the key for an :class:`EnrollRequest`: the caller's explicit
    key, or a content key derived from the capability's identity."""
    if req.key is not None:
        return req.key
    cap = req.capability
    # `cap.name` is already the qualified "<server>__<tool>" the bridge stamped
    # on; pairing it with the schema makes the key a pure function of the
    # tool's shape.
    return bridge_content_key(req.server, cap.name, cap.parameters)


def enroll_bridge_card(
    ledger: BridgeLedger,
    req: EnrollRequest,
    at: str | None = None,
) -> BridgeLedger:
    """Append an ``enroll`` event and return the resulting ledger.

    The graft is an **upsert**: the appended entry carries a
    :data:`BridgeKey`, and because :func:`reduce_ledger` lets a later sequence
    win on a repeated key, a re-enrollment of the same tool transparently
    replaces its prior live entry rather than duplicating it. The input ledger
    is not mutated.

    :param ledger: the current ledger (left untouched)
    :param req: the capability + server to enroll, with an optional explicit key
    :param at: enrollment timestamp; defaults to now (ISO-8601)
    """
    key = _resolve_key(req)
    entry = BridgeEntry(
        op="enroll",
        key=key,
        server=req.server,
        capability=req.capability,
        seq=ledger.next_seq,
        at=at if at is not None else _now_iso(),
    )
    return _append_entry(ledger, entry)


def retire(
    ledger: BridgeLedger,
    key: BridgeKey,
    server: str,
    at: str | None = None,
) -> BridgeLedger:
    """Append a ``retire`` event for one capability and return the resulting
    ledger.

    The withdrawal is a **splice**: the appended ``retire`` entry names the
    key, and the fold drops that key from the live view. Retiring an unknown
    or already-retired key is a harmless no-op in the live set (the event is
    still recorded for the audit trail). The input ledger is not mutated.

    :param ledger: the current ledger (left untouched)
    :param key: the stable key of the capability to withdraw
    :param server: the owning server id, recorded on the event
    :param at: retirement timestamp; defaults to now (ISO-8601)
    """
    entry = BridgeEntry(
        op="retire",
        key=key,
        server=server,
        seq=ledger.next_seq,
        at=at if at is not None else _now_iso(),
    )
    return _append_entry(ledger, entry)


def withdraw_server(
    ledger: BridgeLedger,
    server: str,
    at: str | None = None,
) -> BridgeLedger:
    """Retire every capability a given server currently has live, in one batch.

    Appends one ``retire`` event per live key owned by the server — the
    disconnect counterpart to grafting a whole server's tool set. Servers with
    nothing live yield the ledger unchanged. The input ledger is not mutated.

    :param ledger: the current ledger (left untouched)
    :param server: the server whose live capabilities should all be withdrawn
    :param at: retirement timestamp applied to every event; defaults to now
    """
    owned = _live_keys_for_server(ledger, server)
    if not owned:
        return ledger
    stamp = at if at is not None else _now_iso()
    seq = ledger.next_seq
    events: list[BridgeEntry] = []
    for key in owned:
        events.append(BridgeEntry(op="retire", key=key, server=server, seq=seq, at=stamp))
        seq += 1
    log = (*ledger.log, *events)
    return BridgeLedger(log=log, snapshot=reduce_ledger(log), next_seq=seq)


def live_capabilities_for_server(
    ledger: BridgeLedger, server: str
) -> list[AnyCapability]:
    """Read the live capabilities a single server currently contributes.

    Pure projection over the snapshot; the per-key→server association is
    recovered from the log (each live key's last-touching server). Handy for
    status panels and for :func:`withdraw_server`'s batch retirement.

    :param ledger: the ledger to read
    :param server: the server id to filter by
    """
    out: list[AnyCapability] = []
    for key in _live_keys_for_server(ledger, server):
        cap = ledger.snapshot.live.get(key)
        if cap is not None:
            out.append(cap)
    return out


def live_capabilities(ledger: BridgeLedger) -> list[AnyCapability]:
    """The flat list of every live capability, in stable iteration order.

    What a deck assembler grafts onto the static catalog before handing the
    conductor its ``options.tools``.
    """
    return list(ledger.snapshot.live.values())


# ---------------------------------------------------------------------------
# internals
# ---------------------------------------------------------------------------


def _append_entry(ledger: BridgeLedger, entry: BridgeEntry) -> BridgeLedger:
    """Append one stamped entry and re-fold; the single mutation primitive."""
    log = (*ledger.log, entry)
    return BridgeLedger(log=log, snapshot=reduce_ledger(log), next_seq=entry.seq + 1)


def _live_keys_for_server(ledger: BridgeLedger, server: str) -> list[BridgeKey]:
    """The live keys a server owns, derived from the log: a key is the
    server's when the server's last touch on that key is the entry the fold
    settled on. We map each key to the server of its highest-seq entry, then
    keep the live ones."""
    last_server: dict[BridgeKey, str] = {}
    last_seq: dict[BridgeKey, int] = {}
    for entry in ledger.log:
        seen = last_seq.get(entry.key)
        if seen is None or entry.seq >= seen:
            last_seq[entry.key] = entry.seq
            last_server[entry.key] = entry.server
    out: list[BridgeKey] = []
    for key in ledger.snapshot.live:
        if last_server.get(key) == server:
            out.append(key)
    return out
