"""Capability-deck M1 — contract + bridge-ledger behavioral tests.

Ports the *pure* slice of ``capability-deck.test.ts``: the four
``BridgeLedger`` cases (enroll immutability, content-key upsert, retire
splice, two-tools-per-server), exercised against synthetic capabilities — no
network, no real MCP server. The ``provisionDeck`` and novel-card cases
(todo / bg-process) exercise M3 modules and are deferred to the M3 suite.

On top of the direct ports, this file pins the M1-only seams the TS suite
covered implicitly through provisioning:

- :func:`reduce_ledger` — seq-ordered fold, later-wins upsert, per-server
  counts derived from the *last-touching* server, high-water mark.
- :func:`bridge_content_key` — the canonical-JSON decisions that must match
  the TS ``canonicalize`` byte-for-byte (key-sorted objects, arrays in order,
  ``None``-valued dict entries dropped exactly where TS dropped ``undefined``,
  ``None`` array *elements* kept as ``null``).
- :func:`bridge_ulid_key` — ``bk_``-prefixed, monotonic within the process.
- :class:`DeckFault` / :func:`deck_fault` — the verbatim kind set, raisable.
- :func:`bridge_ledger_from_log` / :func:`withdraw_server` — rehydration and
  batch retirement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, get_args

from induscode.capability_deck import (
    AgentToolResult,
    AnyCapability,
    BridgeEntry,
    DeckFault,
    DeckFaultKind,
    bridge_content_key,
    bridge_key,
    bridge_ledger_from_log,
    bridge_ulid_key,
    capability_id,
    deck_fault,
    empty_bridge_ledger,
    enroll_bridge_card,
    EnrollRequest,
    live_capabilities,
    live_capabilities_for_server,
    qualify_bridge_name,
    reduce_ledger,
    retire,
    withdraw_server,
)
from induscode.capability_deck.bridge_ledger.key import _canonicalize

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _FakeCapability:
    """A synthetic bridge capability (no real MCP server) — structurally an
    ``AgentTool``: name/label/description/parameters plus an async execute."""

    name: str
    label: str
    description: str
    parameters: Mapping[str, Any] = field(
        default_factory=lambda: {"type": "object", "properties": {}}
    )

    async def execute(
        self,
        tool_call_id: str,
        params: Any,
        signal: Any = None,
        on_update: Any = None,
    ) -> AgentToolResult:
        return AgentToolResult(
            content=({"type": "text", "text": f"ran {self.name}"},)
        )


def fake_capability(name: str) -> AnyCapability:
    """Build a synthetic bridge capability with a given name."""
    return _FakeCapability(name=name, label=name, description=f"synthetic {name}")


def _entry(
    op: str,
    key: str,
    server: str,
    seq: int,
    capability: AnyCapability | None = None,
) -> BridgeEntry:
    return BridgeEntry(
        op=op,  # type: ignore[arg-type]
        key=bridge_key(key),
        server=server,
        capability=capability,
        seq=seq,
        at="2026-06-11T00:00:00.000Z",
    )


# ---------------------------------------------------------------------------
# (1) BridgeLedger — event-sourced enroll/retire (direct TS ports)
# ---------------------------------------------------------------------------


class TestBridgeLedger:
    def test_enroll_appends_immutable_snapshot_without_mutating_prior_ledger(self) -> None:
        empty = empty_bridge_ledger()
        cap = fake_capability("github__create_issue")
        after = enroll_bridge_card(empty, EnrollRequest(capability=cap, server="github"))

        # Prior ledger is untouched (no mutation in place).
        assert len(empty.log) == 0
        assert len(empty.snapshot.live) == 0

        # New ledger reflects exactly one live capability.
        assert len(after.log) == 1
        assert len(after.snapshot.live) == 1
        assert [c.name for c in live_capabilities(after)] == ["github__create_issue"]
        assert after.snapshot.by_server.get("github") == 1

    def test_upsert_re_enrolling_same_content_key_replaces_rather_than_duplicates(self) -> None:
        cap = fake_capability("slack__post_message")
        # Same explicit content key both times -> dedup to one live entry.
        key = bridge_content_key("slack", "post_message", cap.parameters)
        ledger = empty_bridge_ledger()
        ledger = enroll_bridge_card(
            ledger, EnrollRequest(capability=cap, server="slack", key=key)
        )
        ledger = enroll_bridge_card(
            ledger, EnrollRequest(capability=cap, server="slack", key=key)
        )

        # Two events recorded, but the live set deduped to one.
        assert len(ledger.log) == 2
        assert len(ledger.snapshot.live) == 1
        assert ledger.snapshot.by_server.get("slack") == 1

    def test_retire_removes_the_keyed_capability_from_the_live_snapshot(self) -> None:
        cap = fake_capability("github__create_issue")
        key = bridge_content_key("github", "create_issue", cap.parameters)
        ledger = enroll_bridge_card(
            empty_bridge_ledger(),
            EnrollRequest(capability=cap, server="github", key=key),
        )
        assert len(ledger.snapshot.live) == 1

        retired = retire(ledger, key, "github")
        # The enrolled ledger is untouched; the retired one drops the key.
        assert len(ledger.snapshot.live) == 1
        assert len(retired.snapshot.live) == 0
        assert live_capabilities(retired) == []
        assert retired.snapshot.by_server.get("github") is None

    def test_two_distinct_tools_from_one_server_both_stay_live(self) -> None:
        ledger = empty_bridge_ledger()
        ledger = enroll_bridge_card(
            ledger,
            EnrollRequest(capability=fake_capability("github__create_issue"), server="github"),
        )
        ledger = enroll_bridge_card(
            ledger,
            EnrollRequest(capability=fake_capability("github__list_repos"), server="github"),
        )
        assert len(ledger.snapshot.live) == 2
        assert ledger.snapshot.by_server.get("github") == 2


# ---------------------------------------------------------------------------
# (2) BridgeLedger — M1 pins beyond the TS cases
# ---------------------------------------------------------------------------


class TestLedgerRehydrationAndBatch:
    def test_bridge_ledger_from_log_rehydrates_snapshot_and_resumes_seq(self) -> None:
        cap = fake_capability("github__create_issue")
        log = [
            _entry("enroll", "bk_a", "github", 1, cap),
            _entry("enroll", "bk_b", "github", 4, cap),
            _entry("retire", "bk_a", "github", 5),
        ]
        ledger = bridge_ledger_from_log(log)
        assert len(ledger.snapshot.live) == 1
        assert bridge_key("bk_b") in ledger.snapshot.live
        # Sequence numbering resumes one past the persisted high-water mark.
        assert ledger.next_seq == 6
        assert ledger.snapshot.high_water == 5

    def test_withdraw_server_batch_retires_only_that_servers_live_keys(self) -> None:
        ledger = empty_bridge_ledger()
        ledger = enroll_bridge_card(
            ledger,
            EnrollRequest(capability=fake_capability("github__create_issue"), server="github"),
        )
        ledger = enroll_bridge_card(
            ledger,
            EnrollRequest(capability=fake_capability("github__list_repos"), server="github"),
        )
        ledger = enroll_bridge_card(
            ledger,
            EnrollRequest(capability=fake_capability("slack__post_message"), server="slack"),
        )
        assert len(ledger.snapshot.live) == 3

        after = withdraw_server(ledger, "github")
        # One retire event per live github key; slack untouched.
        assert len(after.log) == 5
        assert len(after.snapshot.live) == 1
        assert after.snapshot.by_server.get("github") is None
        assert after.snapshot.by_server.get("slack") == 1
        assert [c.name for c in live_capabilities(after)] == ["slack__post_message"]
        # The input ledger is left untouched.
        assert len(ledger.snapshot.live) == 3

    def test_withdraw_server_with_nothing_live_returns_the_ledger_unchanged(self) -> None:
        ledger = enroll_bridge_card(
            empty_bridge_ledger(),
            EnrollRequest(capability=fake_capability("slack__post_message"), server="slack"),
        )
        assert withdraw_server(ledger, "github") is ledger

    def test_live_capabilities_for_server_projects_by_last_touching_server(self) -> None:
        ledger = empty_bridge_ledger()
        ledger = enroll_bridge_card(
            ledger,
            EnrollRequest(capability=fake_capability("github__create_issue"), server="github"),
        )
        ledger = enroll_bridge_card(
            ledger,
            EnrollRequest(capability=fake_capability("slack__post_message"), server="slack"),
        )
        assert [c.name for c in live_capabilities_for_server(ledger, "github")] == [
            "github__create_issue"
        ]
        assert [c.name for c in live_capabilities_for_server(ledger, "slack")] == [
            "slack__post_message"
        ]
        assert live_capabilities_for_server(ledger, "nope") == []

    def test_retiring_an_unknown_key_is_a_live_set_noop_but_still_recorded(self) -> None:
        ledger = empty_bridge_ledger()
        after = retire(ledger, bridge_key("bk_ghost"), "github")
        assert len(after.log) == 1  # audit trail keeps the event
        assert len(after.snapshot.live) == 0


# ---------------------------------------------------------------------------
# (3) reduce_ledger — the pure fold
# ---------------------------------------------------------------------------


class TestReduceLedger:
    def test_fold_is_independent_of_input_order(self) -> None:
        cap_a = fake_capability("github__a")
        cap_b = fake_capability("github__b")
        entries = [
            _entry("retire", "bk_a", "github", 3),
            _entry("enroll", "bk_a", "github", 1, cap_a),
            _entry("enroll", "bk_b", "github", 2, cap_b),
        ]
        shuffled = [entries[1], entries[0], entries[2]]
        snap1 = reduce_ledger(entries)
        snap2 = reduce_ledger(shuffled)
        assert list(snap1.live) == list(snap2.live) == [bridge_key("bk_b")]
        assert snap1.high_water == snap2.high_water == 3

    def test_later_seq_wins_on_a_repeated_key(self) -> None:
        old = fake_capability("github__old")
        new = fake_capability("github__new")
        snap = reduce_ledger(
            [
                _entry("enroll", "bk_x", "github", 2, new),
                _entry("enroll", "bk_x", "github", 1, old),
            ]
        )
        assert snap.live[bridge_key("bk_x")].name == "github__new"
        assert snap.by_server.get("github") == 1

    def test_per_server_counts_come_from_the_last_touching_server(self) -> None:
        cap = fake_capability("github__tool")
        snap = reduce_ledger(
            [
                _entry("enroll", "bk_x", "alpha", 1, cap),
                _entry("enroll", "bk_x", "beta", 2, cap),
            ]
        )
        # One live key; it tallies to the server that last touched it.
        assert len(snap.live) == 1
        assert snap.by_server.get("beta") == 1
        assert snap.by_server.get("alpha") is None

    def test_enroll_without_capability_does_not_go_live(self) -> None:
        snap = reduce_ledger([_entry("enroll", "bk_x", "github", 1, None)])
        assert len(snap.live) == 0
        assert snap.high_water == 1

    def test_empty_fold_is_the_zero_snapshot(self) -> None:
        snap = reduce_ledger([])
        assert len(snap.live) == 0
        assert len(snap.by_server) == 0
        assert snap.high_water == 0


# ---------------------------------------------------------------------------
# (4) Bridge keys — content hashing + canonical JSON + ULID
# ---------------------------------------------------------------------------


class TestBridgeKeys:
    def test_qualify_bridge_name_uses_the_framework_qualifier(self) -> None:
        assert qualify_bridge_name("github", "create_issue") == "github__create_issue"

    def test_content_key_is_deterministic_and_bk_prefixed_hex(self) -> None:
        schema = {"type": "object", "properties": {"a": {"type": "string"}}}
        key1 = bridge_content_key("github", "create_issue", schema)
        key2 = bridge_content_key("github", "create_issue", schema)
        assert key1 == key2
        assert key1.startswith("bk_")
        digest = key1[len("bk_") :]
        assert len(digest) == 32
        assert all(c in "0123456789abcdef" for c in digest)

    def test_content_key_is_insensitive_to_object_key_order(self) -> None:
        ab = {"type": "object", "properties": {"a": {}, "b": {}}}
        ba = {"properties": {"b": {}, "a": {}}, "type": "object"}
        assert bridge_content_key("s", "t", ab) == bridge_content_key("s", "t", ba)

    def test_content_key_is_sensitive_to_array_order(self) -> None:
        # Array order is semantic in JSON Schema (`required`/`enum`).
        one = {"required": ["a", "b"]}
        two = {"required": ["b", "a"]}
        assert bridge_content_key("s", "t", one) != bridge_content_key("s", "t", two)

    def test_content_key_differs_across_name_and_schema(self) -> None:
        schema = {"type": "object"}
        base = bridge_content_key("github", "create_issue", schema)
        assert bridge_content_key("github", "list_repos", schema) != base
        assert bridge_content_key("gitlab", "create_issue", schema) != base
        assert bridge_content_key("github", "create_issue", {"type": "string"}) != base
        # Omitted schema hashes the empty string, not "{}".
        assert bridge_content_key("github", "create_issue") != bridge_content_key(
            "github", "create_issue", {}
        )

    def test_none_valued_dict_entries_drop_where_ts_dropped_undefined(self) -> None:
        # A dict entry of None is read as "absent" (the TS undefined filter)…
        with_none = {"type": "object", "default": None}
        without = {"type": "object"}
        assert _canonicalize(with_none) == _canonicalize(without) == '{"type":"object"}'
        # …but a None array *element* stays, as JSON null (TS rendered both
        # null and undefined elements as "null").
        assert _canonicalize({"enum": [None, "a"]}) == '{"enum":[null,"a"]}'

    def test_canonical_json_pins_the_ts_byte_form(self) -> None:
        value = {
            "b": 1,
            "a": [True, False, None, "x"],
            "nested": {"z": 1.0, "y": "É"},
        }
        # Keys sorted, no whitespace, 1.0 -> 1 (JS number form), non-ASCII raw.
        assert (
            _canonicalize(value)
            == '{"a":[true,false,null,"x"],"b":1,"nested":{"y":"É","z":1}}'
        )

    def test_ulid_keys_are_bk_prefixed_and_monotonic(self) -> None:
        keys = [bridge_ulid_key() for _ in range(5)]
        for key in keys:
            assert key.startswith("bk_")
            assert len(key) == len("bk_") + 26
        # Monotonic within the process, even within one millisecond.
        assert keys == sorted(keys)
        assert len(set(keys)) == 5
        # The plain variant still mints distinct, well-formed keys.
        plain = bridge_ulid_key(monotonic=False)
        assert plain.startswith("bk_") and len(plain) == len("bk_") + 26


# ---------------------------------------------------------------------------
# (5) Contract — brands and faults
# ---------------------------------------------------------------------------


class TestContract:
    def test_brands_return_the_raw_string(self) -> None:
        assert capability_id("read") == "read"
        assert bridge_key("bk_abc") == "bk_abc"

    def test_deck_fault_kinds_are_verbatim(self) -> None:
        assert get_args(DeckFaultKind) == (
            "unknown_capability",
            "build_failed",
            "bridge",
            "backend",
        )

    def test_deck_fault_carries_kind_message_and_optional_cause(self) -> None:
        bare = deck_fault("bridge", "mount failed")
        assert isinstance(bare, DeckFault)
        assert bare.kind == "bridge"
        assert bare.message == "mount failed"
        assert bare.cause is None

        cause = ValueError("boom")
        full = deck_fault("build_failed", "card threw", cause)
        assert full.cause is cause
        assert str(full) == "card threw"

    def test_deck_fault_is_raisable(self) -> None:
        try:
            raise deck_fault("unknown_capability", "no such card: nope")
        except DeckFault as fault:
            assert fault.kind == "unknown_capability"
            assert "no such card" in fault.message
