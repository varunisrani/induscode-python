"""Skill-invocation block parser — an attribute-scanning hand parser.

The coding agent lets a turn carry a *skill invocation*: an XML-ish opener
tag that names a capability card to run, optionally locates its on-disk
file, and wraps a trailing user message (the body) the skill should act on.
The shape is the framework Agent-Skills convention::

    <skill name="commit-helper" location="/abs/path/SKILL.md">
    please tidy the staged diff and write a message
    </skill>

This module re-derives that parse from the *format spec*, deliberately NOT
as one monolithic capture regex. It is a small hand-written scanner: it
walks the input, finds the opener, scans ``key=value`` attributes one at a
time (handling single- or double-quoted and bare values, with
``&amp;``/``&lt;``/``&gt;``/``&quot;``/``&#39;`` entity decoding), then
captures the body up to the matching close tag. Reading attributes
incrementally — rather than matching the whole block in a single pattern —
is what makes this an independent implementation and lets the parser keep
*every* attribute the author wrote, not just a fixed ``name``/``location``
pair.

Block grammar (informal)::

    block   := WS? '<' TAG WS attrs? WS? '>' body '</' TAG WS? '>'
    TAG     := 'skill'            (case-insensitive)
    attrs   := (attr WS?)*
    attr    := key ('=' value)?
    key     := [A-Za-z_][A-Za-z0-9_:.-]*
    value   := '"' ... '"' | '\\'' ... '\\'' | bare   (bare stops at WS / '>')
    body    := any text, captured verbatim up to the close tag

A valid block must (a) be the leading content of the text (only leading
whitespace may precede the opener), (b) name the ``skill`` tag, (c) carry a
non-empty ``name`` attribute, and (d) be closed by ``</skill>``. Anything
else yields ``None``, signalling "this turn is ordinary text, not a skill
call".

Port note (TS ``src/conductor/skill-parse/parse.ts``): the index-walking
scanner ports verbatim, with one mechanical difference — TS ``text[i]`` past
the end is ``undefined`` while Python raises, so every cursor read carries
an explicit bounds guard where TS leaned on ``undefined``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = [
    "SkillInvocation",
    "parse_skill_invocation",
]


# The recognised opener/closer tag name (compared case-insensitively).
_SKILL_TAG = "skill"

# The attribute whose value is promoted to the result's ``name`` field.
_NAME_ATTR = "name"


@dataclass(frozen=True, slots=True)
class SkillInvocation:
    """The structured result of a successful parse.

    - ``name`` — the value of the required ``name`` attribute (the skill to
      run).
    - ``args`` — every attribute the opener carried, keyed by (lower-cased)
      name, including ``name`` itself and any ``location``/custom keys. A
      bare attribute with no ``=value`` maps to the empty string.
    - ``body`` — the verbatim text between the opener and the ``</skill>``
      close, with a single leading and trailing newline trimmed (the common
      case where the opener/closer sit on their own lines) but inner
      whitespace preserved.
    """

    name: str
    args: Mapping[str, str]
    body: str


def _is_space(ch: str) -> bool:
    """True for ASCII whitespace the scanner skips between tokens."""
    return ch in (" ", "\t", "\n", "\r", "\f", "\v")


def _is_key_start(ch: str) -> bool:
    """True for the first character of an attribute key."""
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch == "_"


def _is_key_char(ch: str) -> bool:
    """True for a continuing character of an attribute key."""
    return _is_key_start(ch) or ("0" <= ch <= "9") or ch in ("-", ":", ".")


def _skip_space(text: str, i: int) -> int:
    """Advance past any run of whitespace from ``i``; returns the new index."""
    j = i
    while j < len(text) and _is_space(text[j]):
        j += 1
    return j


_ENTITY_RE = re.compile(r"&(#39|#x27|#34|#x22|amp|lt|gt|quot|apos);", re.IGNORECASE)


def _decode_entities(raw: str) -> str:
    """Decode the small set of XML/HTML entities an author might write inside
    an attribute value or the body. Only the canonical five (plus the two
    common numeric apostrophe/quote forms) are recognised; everything else is
    left as written so arbitrary text passes through untouched."""
    if "&" not in raw:
        return raw

    def repl(match: re.Match[str]) -> str:
        code = match.group(1).lower()
        if code == "amp":
            return "&"
        if code == "lt":
            return "<"
        if code == "gt":
            return ">"
        if code in ("quot", "#34", "#x22"):
            return '"'
        if code in ("apos", "#39", "#x27"):
            return "'"
        return match.group(0)

    return _ENTITY_RE.sub(repl, raw)


@dataclass(frozen=True, slots=True)
class _AttrScan:
    """The cursor result of scanning a single attribute."""

    key: str
    value: str
    next: int


def _scan_attribute(text: str, i: int) -> _AttrScan | None:
    """Scan one ``key`` / ``key="value"`` / ``key='value'`` / ``key=bare``
    attribute starting at ``i`` (which must sit on a key-start character).
    Returns the decoded key/value and the index just past the attribute, or
    ``None`` if the key is malformed."""
    j = i
    key_start = j
    if not _is_key_start(text[j]):
        return None
    j += 1
    while j < len(text) and _is_key_char(text[j]):
        j += 1
    key = text[key_start:j].lower()

    # Look for an `=` (whitespace may sit on either side of it).
    after_key = _skip_space(text, j)
    if after_key >= len(text) or text[after_key] != "=":
        # Bare attribute: present, no value.
        return _AttrScan(key=key, value="", next=j)

    v = _skip_space(text, after_key + 1)
    quote = text[v] if v < len(text) else None
    if quote in ('"', "'"):
        val_start = v + 1
        k = val_start
        while k < len(text) and text[k] != quote:
            k += 1
        if k >= len(text):
            # Unterminated quote — treat the remainder as the value (best effort).
            return _AttrScan(key=key, value=_decode_entities(text[val_start:]), next=len(text))
        return _AttrScan(key=key, value=_decode_entities(text[val_start:k]), next=k + 1)

    # Bare value: read until whitespace or the tag terminator.
    val_start = v
    while v < len(text) and not _is_space(text[v]) and text[v] not in (">", "/"):
        v += 1
    return _AttrScan(key=key, value=_decode_entities(text[val_start:v]), next=v)


def _trim_body_edges(body: str) -> str:
    """Strip one leading and one trailing newline (with optional CR) from the
    body."""
    s = body
    if s.startswith("\r\n"):
        s = s[2:]
    elif s.startswith("\n") or s.startswith("\r"):
        s = s[1:]
    if s.endswith("\r\n"):
        s = s[:-2]
    elif s.endswith("\n") or s.endswith("\r"):
        s = s[:-1]
    return s


def parse_skill_invocation(text: str) -> SkillInvocation | None:
    """Parse a skill-invocation block out of ``text``.

    Walks the string by hand: skips leading whitespace, confirms a
    ``<skill …>`` opener, scans each attribute into an ``args`` record,
    captures the body up to the matching ``</skill>``, and decodes entities.
    Returns the structured invocation, or ``None`` when the text is not a
    well-formed leading skill block (ordinary turns simply parse to
    ``None``).

    :param text: the raw turn text that may begin with a skill block
    :returns: the parsed :class:`SkillInvocation`, or ``None`` if not a
        skill block
    """
    i = _skip_space(text, 0)

    # 1) Opener: '<' then the tag name (case-insensitive), bounded by a delimiter.
    if i >= len(text) or text[i] != "<":
        return None
    i += 1
    tag_start = i
    while i < len(text) and _is_key_char(text[i]):
        i += 1
    tag = text[tag_start:i].lower()
    if tag != _SKILL_TAG:
        return None
    # The tag must be followed by whitespace or the tag terminator, not more name.
    after_tag = text[i] if i < len(text) else None
    if after_tag is not None and not _is_space(after_tag) and after_tag not in (">", "/"):
        return None

    # 2) Attributes: scan `key[=value]` pairs until the opener's '>'.
    args: dict[str, str] = {}
    while True:
        i = _skip_space(text, i)
        if i >= len(text):
            return None  # opener never closed
        ch = text[i]
        if ch == ">":
            i += 1
            break
        if ch == "/":
            # A self-closing `<skill .../>` carries no body; reject (a skill
            # call needs one).
            return None
        if not _is_key_start(ch):
            return None  # junk where an attribute or '>' was expected
        scan = _scan_attribute(text, i)
        if scan is None:
            return None
        if scan.key not in args:
            args[scan.key] = scan.value  # first writer wins per key
        i = scan.next

    # 3) A skill call is identified by a non-empty `name` attribute.
    name = args.get(_NAME_ATTR)
    if name is None or len(name) == 0:
        return None

    # 4) Body: capture verbatim up to the matching close tag `</skill>`.
    body_start = i
    close = _find_close_tag(text, i)
    if close is None:
        return None
    body = _trim_body_edges(_decode_entities(text[body_start:close]))

    return SkillInvocation(name=name, args=MappingProxyType(args), body=body)


def _find_close_tag(text: str, i: int) -> int | None:
    """From ``i``, find the index of the ``<`` that begins the matching
    ``</skill>`` close tag (case-insensitive, tolerant of whitespace before
    the ``>``). Returns the index of that ``<``, or ``None`` if no close tag
    is found."""
    j = i
    while j < len(text):
        lt = text.find("<", j)
        if lt == -1:
            return None
        k = lt + 1
        if k >= len(text) or text[k] != "/":
            j = lt + 1
            continue
        k = _skip_space(text, k + 1)
        name_start = k
        while k < len(text) and _is_key_char(text[k]):
            k += 1
        close_tag = text[name_start:k].lower()
        if close_tag != _SKILL_TAG:
            j = lt + 1
            continue
        k = _skip_space(text, k)
        if k < len(text) and text[k] == ">":
            return lt
        j = lt + 1
    return None
