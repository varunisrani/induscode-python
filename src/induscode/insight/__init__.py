"""Insight subsystem — public barrel.

``insight/`` is the agent's single observability plane, built as a **thin
wrapper over** ``indusagi.tracing`` (locked plan decision; analysis 05 §3) —
not a re-port of the 2.5k-LOC TS subsystem. Three modules:

- :mod:`~induscode.insight.wrapper` — the app vocabulary aliased onto the
  framework: ``Probe``/``ProbeHandle``/``Signal`` over ``Segment``/
  ``SegmentHandle``/``TraceSignal`` (kind map ``turn→inference``,
  ``tool→action``, ``model→recall``), :func:`create_recorder` with an
  injectable clock, the framework-delegating sampling gates (FNV-1a parity
  verified), and the ``SecretScrubber``-backed redactor pinned to the app
  token ``"[insight:scrubbed]"`` and the 4096-char cap;
- :mod:`~induscode.insight.collector` — the in-memory collector sink the
  framework lacks (ported);
- :mod:`~induscode.insight.replay` — NDJSON replay readers over the
  *framework's* record schema (ported; the framework has no reader).

The framework transport and terminal sinks are re-exported here unchanged
(``SignalChannel``, ``Sink``, ``ConsoleSink``, ``FileSink``, ``StreamSink``)
so consumers import the whole insight surface from :mod:`induscode.insight`
rather than reaching into ``indusagi.tracing`` or individual modules.
"""

from indusagi.tracing.channel.signal import SignalChannel
from indusagi.tracing.redaction.secret_scrubber import SecretPattern
from indusagi.tracing.sinks import (
    ConsoleSink,
    ConsoleSinkOptions,
    FileSink,
    FileSinkOptions,
    Sink,
    StreamSink,
    StreamSinkOptions,
)

from .collector import CollectorSink, create_collector_sink
from .replay import (
    ChunkSource,
    ReplayedTrail,
    decode_record,
    read_lines,
    read_records,
    record_to_probe,
    replay_probes,
    replay_signals,
    replay_trails,
)
from .wrapper import (
    APP_SECRET_PATTERNS,
    DEFAULT_MAX_STRING_LENGTH,
    DEFAULT_REDACTOR,
    ID_WIDTHS,
    KIND_TO_SEGMENT,
    NOOP_HANDLE,
    PASSTHRU_REDACTOR,
    PROBE_KINDS,
    REDACTED_TOKEN,
    SEGMENT_TO_KIND,
    TRUNCATION_SUFFIX,
    CloseSignal,
    InsightRecorder,
    OpenSignal,
    Probe,
    ProbeAttributes,
    ProbeFault,
    ProbeHandle,
    ProbeId,
    ProbeKind,
    ProbeOutcome,
    ProbeStatus,
    RatioGate,
    SecretRedactor,
    Signal,
    SignalPhase,
    TrailId,
    TrailRecorder,
    UpdateSignal,
    always_gate,
    create_recorder,
    create_redactor,
    fault_of,
    is_close_signal,
    is_closed_probe,
    mint_probe_id,
    mint_trail_id,
    never_gate,
    probe_from_segment,
    ratio_gate,
)

__all__ = [
    "APP_SECRET_PATTERNS",
    "ChunkSource",
    "CloseSignal",
    "CollectorSink",
    "ConsoleSink",
    "ConsoleSinkOptions",
    "DEFAULT_MAX_STRING_LENGTH",
    "DEFAULT_REDACTOR",
    "FileSink",
    "FileSinkOptions",
    "ID_WIDTHS",
    "InsightRecorder",
    "KIND_TO_SEGMENT",
    "NOOP_HANDLE",
    "OpenSignal",
    "PASSTHRU_REDACTOR",
    "PROBE_KINDS",
    "Probe",
    "ProbeAttributes",
    "ProbeFault",
    "ProbeHandle",
    "ProbeId",
    "ProbeKind",
    "ProbeOutcome",
    "ProbeStatus",
    "REDACTED_TOKEN",
    "RatioGate",
    "ReplayedTrail",
    "SEGMENT_TO_KIND",
    "SecretPattern",
    "SecretRedactor",
    "Signal",
    "SignalChannel",
    "SignalPhase",
    "Sink",
    "StreamSink",
    "StreamSinkOptions",
    "TRUNCATION_SUFFIX",
    "TrailId",
    "TrailRecorder",
    "UpdateSignal",
    "always_gate",
    "create_collector_sink",
    "create_recorder",
    "create_redactor",
    "decode_record",
    "fault_of",
    "is_close_signal",
    "is_closed_probe",
    "mint_probe_id",
    "mint_trail_id",
    "never_gate",
    "probe_from_segment",
    "ratio_gate",
    "read_lines",
    "read_records",
    "record_to_probe",
    "replay_probes",
    "replay_signals",
    "replay_trails",
]
