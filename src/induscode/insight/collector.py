"""Collector sink — the in-memory test/inspection sink.

Ported from the TS ``sinks/stream.ts`` ``createCollectorSink`` because the
framework ships console/file/stream sinks but **no collector**. It is a
regular framework :class:`~indusagi.tracing.sinks.base.Sink`: it drains a
framework ``SignalChannel`` and appends **every** signal (open / update /
close — unlike the file and stream sinks, which persist closes only) to an
in-memory list, in arrival order.

What it stores are the raw framework ``TraceSignal`` values that rode the
channel; :attr:`CollectorSink.close_records` and :meth:`CollectorSink.probes`
offer the cooked views (terminal records, and app-vocabulary
:class:`~induscode.insight.wrapper.Probe` values) most tests want.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from indusagi.tracing.channel.signal import CloseSignal as FwCloseSignal, TraceSignal
from indusagi.tracing.signal.segment import TraceRecord
from indusagi.tracing.sinks.base import Sink

from .wrapper import Probe, probe_from_segment

if TYPE_CHECKING:
    from indusagi.tracing.channel.signal import SignalChannel

__all__ = [
    "CollectorSink",
    "create_collector_sink",
]


class CollectorSink(Sink):
    """A :class:`Sink` that accumulates every drained signal in memory.

    The handiest sink for tests and one-shot inspection: drain a recorder's
    channel through it, then read :attr:`signals`.
    """

    __slots__ = ("id", "_signals")

    def __init__(self, id: str = "collector") -> None:
        # A short identifier used in diagnostics (TS Sink.id).
        self.id = id
        self._signals: list[TraceSignal] = []

    @property
    def signals(self) -> tuple[TraceSignal, ...]:
        """Every signal drained so far, in arrival order."""
        return tuple(self._signals)

    @property
    def close_records(self) -> tuple[TraceRecord, ...]:
        """The terminal records carried by the drained close signals."""
        return tuple(
            signal.record for signal in self._signals if isinstance(signal, FwCloseSignal)
        )

    def probes(self) -> tuple[Probe, ...]:
        """App-vocabulary probe views of the drained close records."""
        return tuple(probe_from_segment(record) for record in self.close_records)

    async def drain(self, channel: "SignalChannel") -> None:
        """Pull every signal from ``channel`` into the in-memory list."""
        async for signal in channel:
            self._signals.append(signal)


def create_collector_sink(id: str = "collector") -> CollectorSink:
    """Build an in-memory :class:`CollectorSink` (TS ``createCollectorSink``)."""
    return CollectorSink(id)
