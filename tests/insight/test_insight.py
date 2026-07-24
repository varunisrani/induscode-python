"""insight — behavioral tests for the tracing wrapper (port of insight.test.ts).

All five TS cases, re-pinned against the wrapper over ``indusagi.tracing``:

1. a recorder with an always-admitting gate opens a run probe and a child,
   closes both, and the collected signals show parent linkage and
   non-decreasing fake-clock timing;
2. a never-admitting gate collapses a trail to the shared NOOP_HANDLE (no
   signals), and the ratio gate verdict is deterministic per trail id —
   including parity pins computed from the TS ``hash32`` implementation;
3. the framework ``FileSink`` writes one NDJSON record per *closed* probe
   (the framework schema persists closes only — no manual close-filter
   needed, unlike the TS test's mirror pump) and the ported replay readers
   reconstruct the probes with the kind map round-tripped;
4. the redactor replaces only the *matched run* of an api-key-ish value with
   the app token ``[insight:scrubbed]`` (TS ``applyValueRules`` semantics),
   leaves plain prose alone, drops ``omit_keys`` wholesale, and returns a
   fresh (non-mutated) bag;
5. ``fail()`` emits an in-flight ``update`` signal (observable before close)
   reflecting the failure, and a failed segment round-trips its full fault
   (message + error name + stack) through NDJSON serialize → replay — both
   re-pinned to the TS recorder/serialize semantics the wrapper now matches.
"""

from __future__ import annotations

from types import MappingProxyType

from induscode.insight import (
    NOOP_HANDLE,
    REDACTED_TOKEN,
    FileSink,
    always_gate,
    create_recorder,
    create_redactor,
    decode_record,
    is_close_signal,
    never_gate,
    ratio_gate,
    replay_probes,
    replay_signals,
    replay_trails,
)
from induscode.insight.wrapper import FAULT_NAME_KEY, FAULT_STACK_KEY

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def fake_clock(start: int = 1_000):
    """A monotone fake clock so timing assertions are deterministic."""
    state = {"t": start}

    def now() -> int:
        state["t"] += 1
        return state["t"]

    return now


async def drain_signals(recorder) -> list:
    """Drain the recorder's (already-closed) channel into app-vocab signals."""
    return [signal async for signal in recorder.signals()]


# ---------------------------------------------------------------------------
# 1. Recorder lifecycle over the channel
# ---------------------------------------------------------------------------


async def test_recorder_lifecycle_with_parent_linkage() -> None:
    """Opens a run probe, a child probe, and closes both with parent linkage."""
    recorder = create_recorder(service="test", gate=always_gate, now=fake_clock())

    run = recorder.open_trail("run-root", kind="run")
    assert run.sampled is True
    assert run.id != ""

    child = run.child("tool", "read-file")
    assert child.sampled is True
    assert child.trail_id == run.trail_id
    assert child.id != run.id

    child.close()
    run.close()

    # Close the channel so the collected stream finishes.
    recorder.channel.close()
    signals = await drain_signals(recorder)

    opens = [s for s in signals if s.phase == "open"]
    closes = [s for s in signals if is_close_signal(s)]
    assert len(opens) == 2
    assert len(closes) == 2

    # The run open is the trail root (no parent); the child open links to it.
    run_open = next(s for s in opens if s.probe.kind == "run")
    child_open = next(s for s in opens if s.probe.kind == "tool")
    assert run_open.probe.parent_id is None
    assert child_open.probe.parent_id == run.id
    assert child_open.probe.trail_id == run_open.probe.trail_id

    # Every closed probe is terminal and timed; close at-or-after open.
    for close in closes:
        assert close.probe.status == "ok"
        assert isinstance(close.probe.ended_at, int)
        assert close.probe.ended_at >= close.probe.started_at

    # The child closes before its parent (inner close emitted first).
    child_close = next(s for s in closes if s.probe.id == child.id)
    run_close = next(s for s in closes if s.probe.id == run.id)
    assert run_close.probe.ended_at >= child_close.probe.ended_at


# ---------------------------------------------------------------------------
# 2. Sampling
# ---------------------------------------------------------------------------


async def test_never_gate_collapses_to_noop_and_emits_nothing() -> None:
    recorder = create_recorder(gate=never_gate)

    run = recorder.open_trail("rejected", kind="run")
    assert run is NOOP_HANDLE
    assert run.sampled is False

    # A sampled-out subtree is entirely free and returns the same handle.
    child = run.child("tool", "noop-child")
    assert child is NOOP_HANDLE
    run.note({"k": "v"})
    run.close()

    recorder.channel.close()
    signals = await drain_signals(recorder)
    assert signals == []


def test_ratio_gate_verdict_is_deterministic_and_sticky() -> None:
    gate = ratio_gate(0.5)
    trail_a = "a" * 32

    first = gate.verdict(trail_a)
    second = gate.verdict(trail_a)
    assert first == second

    # Edge fractions short-circuit without hashing.
    assert ratio_gate(0).verdict(trail_a) is False
    assert ratio_gate(1).verdict(trail_a) is True

    # The verdict is a pure function of the id: distinct ids may differ but
    # each id is stable across calls.
    trail_b = "b" * 32
    assert gate.verdict(trail_b) == gate.verdict(trail_b)

    # Cross-implementation parity pins: the TS hash32 (FNV-1a over UTF-16
    # code units) yields 1297108005 (~0.302) for "a"*32 and 2615884229
    # (~0.609) for "b"*32 — the framework gate must agree exactly.
    assert gate.verdict(trail_a) is True
    assert gate.verdict(trail_b) is False


# ---------------------------------------------------------------------------
# 3. File sink + replay round-trip
# ---------------------------------------------------------------------------


async def test_file_sink_writes_ndjson_and_replay_reconstructs(tmp_path) -> None:
    """Writes one NDJSON record per closed probe and replays them back."""
    path = tmp_path / "trace.ndjson"

    recorder = create_recorder(gate=always_gate, now=fake_clock())

    run = recorder.open_trail("persist", kind="run")
    a = run.child("tool", "step-a")
    a.close()
    b = run.child("model", "step-b")
    b.close()
    run.close()

    # The framework FileSink persists close signals only, so draining the
    # recorder's channel directly replaces the TS test's close-filter pump.
    recorder.channel.close()
    sink = FileSink(path)
    await sink.drain(recorder.channel)

    # Three closed probes -> three NDJSON lines in the framework schema.
    lines = [line for line in path.read_text().split("\n") if line.strip()]
    assert len(lines) == 3
    for line in lines:
        record = decode_record(line)
        assert record["endedAt"] is not None  # terminal: a close record
        assert record["traceId"] == run.trail_id

    # Replay reconstructs the probes by id, kinds mapped back to app vocab.
    probes = await replay_probes([line + "\n" for line in lines])
    assert len(probes) == 3
    assert set(probes) == {a.id, b.id, run.id}
    for probe in probes.values():
        assert probe.status == "ok"
        assert isinstance(probe.ended_at, int)
    assert probes[run.id].kind == "run"
    assert probes[a.id].kind == "tool"
    assert probes[b.id].kind == "model"

    # The trail tree reassembles: one complete trail rooted at the run probe.
    trails = await replay_trails([line + "\n" for line in lines])
    assert len(trails) == 1
    assert trails[0].root is not None and trails[0].root.id == run.id
    assert trails[0].complete is True
    assert set(trails[0].children[run.id]) == {a.id, b.id}


# ---------------------------------------------------------------------------
# 4. Secret redaction
# ---------------------------------------------------------------------------


def test_redactor_tokenizes_secrets_and_never_mutates() -> None:
    """Redacts an api-key-ish value, keeps plain text, returns a new bag."""
    redactor = create_redactor()

    bag = MappingProxyType(
        {
            "apiKey": "sk-live-0123456789abcdef0123",
            "note": "this is plain descriptive prose",
        }
    )

    scrubbed = redactor.scrub_attributes(bag)

    # The secret-keyed value is tokenized; the prose survives verbatim.
    assert scrubbed["apiKey"] == REDACTED_TOKEN
    assert scrubbed["note"] == "this is plain descriptive prose"

    # A fresh bag is returned; the read-only input is left untouched.
    assert scrubbed is not bag
    assert bag["apiKey"] == "sk-live-0123456789abcdef0123"

    # A value rule fires even when the key is innocuous (a bearer token), and
    # — matching the TS ``applyValueRules`` semantics — only the matched run is
    # replaced; the surrounding non-secret prose survives verbatim. (Updated
    # from the old whole-value assertion, which over-redacted vs TS.)
    value = redactor.scrub_value("Authorization is Bearer abcdef0123456789xyz now")
    assert isinstance(value, str)
    assert REDACTED_TOKEN in value
    assert value.startswith("Authorization is ")
    assert value.endswith(" now")
    assert value == f"Authorization is {REDACTED_TOKEN} now"


def test_value_rule_redacts_only_matched_run_inside_attribute() -> None:
    """Gap #3: an embedded secret in an innocuously-keyed attribute string keeps
    its surrounding prose; only the matched run becomes the token (TS parity)."""
    redactor = create_redactor()

    bag = MappingProxyType(
        {"note": "deploy used token sk-live-0123456789abcdef and then exited"}
    )
    scrubbed = redactor.scrub_attributes(bag)
    note = scrubbed["note"]

    assert isinstance(note, str)
    assert "sk-live-0123456789abcdef" not in note
    assert REDACTED_TOKEN in note
    # Surrounding non-secret context is preserved, not shredded.
    assert note.startswith("deploy used token ")
    assert note.endswith(" and then exited")


def test_redactor_omit_keys_drops_keys_wholesale() -> None:
    """Gap #6: ``omit_keys`` removes the configured keys from the scrubbed
    output entirely (not tokenized); default (no omit) leaves the bag intact."""
    redactor = create_redactor(omit_keys=["drop_me", "Also-Drop"])

    bag = MappingProxyType(
        {
            "keep": "plain text",
            "drop_me": "whatever",
            "also-drop": "case-insensitive match",  # matched case-insensitively
            "nested": MappingProxyType({"drop_me": "deep", "stays": "here"}),
        }
    )
    scrubbed = redactor.scrub_attributes(bag)

    # Omitted keys vanish from the output container entirely, at every depth.
    assert "drop_me" not in scrubbed
    assert "also-drop" not in scrubbed
    assert scrubbed["keep"] == "plain text"
    assert "drop_me" not in scrubbed["nested"]
    assert scrubbed["nested"]["stays"] == "here"

    # Default redactor (omit empty) is unchanged: keys survive, only secrets go.
    default = create_redactor()
    plain = default.scrub_attributes(MappingProxyType({"drop_me": "x", "keep": "y"}))
    assert set(plain) == {"drop_me", "keep"}


# ---------------------------------------------------------------------------
# 5. Fault propagation — in-flight update + name/stack round-trip
# ---------------------------------------------------------------------------


async def test_fail_emits_inflight_update_before_close() -> None:
    """Gap #4: ``fail()`` emits an ``update`` reflecting the failure, observable
    before the probe's close (mirroring the TS recorder's in-flight update)."""
    recorder = create_recorder(gate=always_gate, now=fake_clock())

    run = recorder.open_trail("run", kind="run")
    child = run.child("tool", "boom")
    try:
        raise RuntimeError("explode")
    except RuntimeError as error:
        child.fail(error)
    child.close()
    run.close()

    recorder.channel.close()
    signals = await drain_signals(recorder)

    updates = [s for s in signals if s.phase == "update"]
    assert len(updates) == 1
    update = updates[0]

    # The in-flight update carries the failure: error status + recovered fault.
    assert update.probe.id == child.id
    assert update.probe.status == "error"
    assert update.probe.fault is not None
    assert update.probe.fault.message == "explode"
    assert update.probe.fault.name == "RuntimeError"
    assert update.probe.fault.stack and "RuntimeError" in update.probe.fault.stack

    # The reserved fault carrier keys never leak into caller-visible attributes.
    assert FAULT_NAME_KEY not in update.probe.attributes
    assert FAULT_STACK_KEY not in update.probe.attributes

    # The update is observed strictly before the child's close.
    update_idx = signals.index(update)
    child_close_idx = next(
        i
        for i, s in enumerate(signals)
        if is_close_signal(s) and s.probe.id == child.id
    )
    assert update_idx < child_close_idx


async def test_failed_segment_round_trips_name_and_stack_through_ndjson(
    tmp_path,
) -> None:
    """Gap #5: a failed probe carries message + error name + stack through the
    NDJSON serialize → replay round-trip, not just the message (TS parity)."""
    path = tmp_path / "trace.ndjson"

    recorder = create_recorder(gate=always_gate, now=fake_clock())
    run = recorder.open_trail("run", kind="run")
    child = run.child("tool", "boom")
    try:
        raise ValueError("kaboom")
    except ValueError as error:
        child.fail(error)
    child.close()
    run.close()

    recorder.channel.close()
    sink = FileSink(path)
    await sink.drain(recorder.channel)

    lines = [line for line in path.read_text().split("\n") if line.strip()]
    # The failed close record persists the framework message-only ``error`` plus
    # the reserved name/stack attributes the wrapper writes.
    failed_record = next(
        decode_record(line)
        for line in lines
        if decode_record(line)["status"] == "error"
    )
    assert failed_record["error"] == {"message": "kaboom"}
    assert failed_record["attributes"][FAULT_NAME_KEY] == "ValueError"
    assert "ValueError" in failed_record["attributes"][FAULT_STACK_KEY]

    # Replay reconstructs the full fault and strips the reserved carrier keys.
    probes = await replay_probes([line + "\n" for line in lines])
    failed = [p for p in probes.values() if p.status == "error"]
    assert len(failed) == 1
    fault = failed[0].fault
    assert fault is not None
    assert fault.message == "kaboom"
    assert fault.name == "ValueError"
    assert fault.stack and "ValueError" in fault.stack
    assert FAULT_NAME_KEY not in failed[0].attributes
    assert FAULT_STACK_KEY not in failed[0].attributes

    # The replayed signal stream agrees (close signal carries the same fault).
    close_signals = [
        s
        async for s in replay_signals([line + "\n" for line in lines])
        if is_close_signal(s) and s.probe.status == "error"
    ]
    assert len(close_signals) == 1
    sig_fault = close_signals[0].probe.fault
    assert sig_fault is not None
    assert sig_fault.name == "ValueError"
    assert sig_fault.stack and "ValueError" in sig_fault.stack
