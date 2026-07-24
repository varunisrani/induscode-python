"""NDJSON framer — the concrete, separator-safe line transport
(port of TS ``src/channels/framer.ts``).

Implements the :class:`~induscode.channels.contract.NdjsonFramer` surface
declared in the contract: a pure encoder (:func:`encode_line`) and a
pull-model async-generator decoder (:func:`decode_lines`). Both halves are
I/O-free seams over an injected stream, so the server, the driver, and the
oneshot channel share one correct framing implementation.

The correctness pin: U+2028 (LINE SEPARATOR) and U+2029 (PARAGRAPH SEPARATOR)
are legal inside a JSON string but a downstream splitter that treats them as
line boundaries corrupts the frame. :func:`encode_line` escapes both to their
backslash-u forms, and :func:`decode_lines` splits strictly on the line feed
(U+000A) only — so any value the encoder emits round-trips through the
decoder unchanged regardless of payload content.

Port notes
----------
- Python's ``json.dumps`` does **not** escape U+2028/U+2029 (plan rule 7;
  with ``ensure_ascii=False`` they pass through raw, exactly like TS
  ``JSON.stringify``) — the explicit escape is kept verbatim. ``separators``
  are the compact ``(",", ":")`` pair so the wire bytes match
  ``JSON.stringify``.
- Byte chunks are decoded with ``codecs.getincrementaldecoder("utf-8")``
  (plan rule 8) so a multi-byte rune split across two chunks is reassembled
  rather than corrupted — the analogue of the TS streaming ``TextDecoder``.
  Each :func:`decode_lines` call creates a **fresh** decoder (the TS
  module-level shared decoder was safe only because one reader owns a
  stream; the per-call decoder removes even that coupling).
"""

from __future__ import annotations

import codecs
import json
from collections.abc import AsyncGenerator
from typing import Any, Final

from induscode.channels.contract import NdjsonFramer, ReadableChunks

__all__ = [
    "decode_lines",
    "encode_line",
    "ndjson_framer",
]


#: Line feed (U+000A): the one and only frame boundary.
_LINE_FEED: Final[str] = "\n"

#: LINE SEPARATOR (U+2028) — legal in a JSON string, breaks naive splitters.
_LINE_SEPARATOR: Final[str] = "\u2028"

#: PARAGRAPH SEPARATOR (U+2029) — legal in a JSON string, breaks splitters.
_PARAGRAPH_SEPARATOR: Final[str] = "\u2029"

#: The escaped form of U+2028 that survives line splitting.
_LINE_SEPARATOR_ESCAPE: Final[str] = "\\u2028"

#: The escaped form of U+2029 that survives line splitting.
_PARAGRAPH_SEPARATOR_ESCAPE: Final[str] = "\\u2029"


def _escape_separators(json_text: str) -> str:
    """Replace each U+2028 / U+2029 with its backslash-u escape.

    Operates on the already-serialized JSON text, so the two separators only
    ever appear inside string literals; rewriting them to their escape
    sequences yields an equivalent JSON document with no raw line/paragraph
    separators left.
    """
    return json_text.replace(_LINE_SEPARATOR, _LINE_SEPARATOR_ESCAPE).replace(
        _PARAGRAPH_SEPARATOR, _PARAGRAPH_SEPARATOR_ESCAPE
    )


def encode_line(value: Any) -> str:
    """Encode one value as a single, separator-safe NDJSON line.

    Serializes ``value`` with ``json.dumps`` (compact separators, non-ASCII
    left raw — the ``JSON.stringify`` wire shape), escapes the two Unicode
    line separators, and appends exactly one line feed. The result contains
    no raw U+2028 / U+2029 and exactly one terminating ``\\n``, so a
    strictly-newline splitter recovers it intact.

    :param value: any JSON-serializable value (a request, a reply, a signal)
    :returns: the encoded line, terminated by a single ``\\n``
    """
    return _escape_separators(json.dumps(value, ensure_ascii=False, separators=(",", ":"))) + _LINE_FEED


async def decode_lines(stream: ReadableChunks) -> AsyncGenerator[Any, None]:
    """Decode a chunk stream into a stream of parsed JSON values.

    Pull model: buffers incoming text, splits on ``\\n`` only, parses each
    complete line, and yields the parsed value. A partial trailing line is
    held until its newline arrives; an empty (or whitespace-only) line is
    skipped. A trailing unterminated line at end-of-stream is parsed if it
    carries content, so a non-newline-terminated final frame is not silently
    dropped. Byte chunks flow through an incremental UTF-8 decoder so a rune
    split across chunk boundaries is reassembled.

    :param stream: the raw chunk stream (stdin, a child pipe, an in-memory pipe)
    """
    decoder = codecs.getincrementaldecoder("utf-8")()
    buffer = ""

    async for chunk in stream:
        buffer += chunk if isinstance(chunk, str) else decoder.decode(chunk)

        newline_at = buffer.find(_LINE_FEED)
        while newline_at != -1:
            line = buffer[:newline_at]
            buffer = buffer[newline_at + 1 :]
            if len(line.strip()) > 0:
                yield json.loads(line)
            newline_at = buffer.find(_LINE_FEED)

    # Flush any decoder-internal state, then emit a final unterminated frame.
    buffer += decoder.decode(b"", final=True)
    if len(buffer.strip()) > 0:
        yield json.loads(buffer)


#: The bundled framer pair: the canonical :class:`NdjsonFramer` instance.
#: Frozen so consumers share one implementation by reference rather than
#: re-deriving framing at each call site; an embedder may still inject an
#: alternate framer via the driver / server options.
ndjson_framer: Final[NdjsonFramer] = NdjsonFramer(
    encode_line=encode_line,
    decode_lines=decode_lines,
)
