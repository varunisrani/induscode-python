"""Banner colour-sweep helpers — the pure, render-agnostic maths behind the
optional startup flourish and the personalized welcome line.

Port of TS ``src/console/components/banner-sweep.ts``. Two concerns, no
Textual or Rich, no I/O, no state:

- :func:`row_gradient` computes a *frozen* (single-pass, no animation timer)
  colour for one wordmark row by lerping between two palette hexes across the
  block's rows. The banner paints row ``i`` of ``n`` with this colour when the
  opt-in sweep is on; off, the wordmark stays a flat accent. Because it takes
  no clock and never schedules a frame, it is reduced-motion safe by
  construction — the suppression decision lives at the call site, which simply
  does not ask for a gradient when motion is reduced.

- :func:`welcome_line` formats the ``"Welcome back{, name}!"`` greeting from
  the signed-in account label, with a length guard and a name-less fallback,
  so the banner and its tests share one formatter rather than re-deriving the
  string.

Everything here is referentially transparent: same inputs → same output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

__all__ = ["row_gradient", "welcome_line"]


# ---------------------------------------------------------------------------
# Welcome line
# ---------------------------------------------------------------------------

#: The greeting shown when no signed-in account label is available.
_WELCOME_FALLBACK: Final[str] = "Welcome back!"

#: The longest account label the welcome line embeds before it is dropped.
#:
#: An account key can be an arbitrary string (an email, a display name, a
#: pasted token); past this width it stops reading as a name and starts
#: wrapping the banner, so an over-long label is treated as "no usable name"
#: and the fallback greeting is shown instead.
_MAX_NAME: Final[int] = 40


def welcome_line(name: str | None = None) -> str:
    """Format the personalized welcome greeting.

    Returns ``"Welcome back, {name}!"`` for a usable name, and the plain
    ``"Welcome back!"`` fallback when the name is absent, blank, or too long
    to read as a name. The name is trimmed of surrounding whitespace before
    the checks so a padded label does not slip past the guards.

    :param name: the signed-in account label, if one is known
    :returns: the greeting string (plain text — never markup)
    """
    if name is None:
        return _WELCOME_FALLBACK
    trimmed = name.strip()
    if len(trimmed) == 0 or len(trimmed) > _MAX_NAME:
        return _WELCOME_FALLBACK
    return f"Welcome back, {trimmed}!"


# ---------------------------------------------------------------------------
# Hex colour maths
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Rgb:
    """One parsed colour channel triple, each component in the 0–255 range."""

    r: int
    g: int
    b: int


_SIX_HEX_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-fA-F]{6}$")


def _parse_hex(hex_color: str) -> _Rgb | None:
    """Parse a ``#rrggbb`` (or ``#rgb``) hex string into its channel triple.

    Tolerant of a missing leading ``#`` and of the short three-digit form
    (each nibble is doubled). Returns ``None`` for anything it cannot read as
    a colour, so the caller can fall back to the raw hex rather than emit
    garbage.
    """
    body = hex_color[1:] if hex_color.startswith("#") else hex_color
    if len(body) == 3:
        six = "".join(ch + ch for ch in body)
    elif len(body) == 6:
        six = body
    else:
        return None
    if _SIX_HEX_RE.match(six) is None:
        return None
    return _Rgb(
        r=int(six[0:2], 16),
        g=int(six[2:4], 16),
        b=int(six[4:6], 16),
    )


def _clamp_channel(value: float) -> int:
    """Clamp to the byte range and round so a lerp result is a legal channel.

    Rounding is JS ``Math.round`` (half away from zero on the positive axis,
    i.e. half-up) rather than Python's banker's rounding, so the produced
    hexes match the TS build digit for digit.
    """
    if value < 0:
        return 0
    if value > 255:
        return 255
    return int(value + 0.5)


def _lerp_rgb(start: _Rgb, end: _Rgb, t: float) -> _Rgb:
    """Linear-interpolate between two channel triples by ``t`` in ``[0, 1]``.

    ``t = 0`` returns ``start``, ``t = 1`` returns ``end``, anything between
    mixes the two channel-wise. ``t`` is clamped so an out-of-range fraction
    cannot overshoot.
    """
    k = 0.0 if t < 0 else 1.0 if t > 1 else t
    return _Rgb(
        r=_clamp_channel(start.r + (end.r - start.r) * k),
        g=_clamp_channel(start.g + (end.g - start.g) * k),
        b=_clamp_channel(start.b + (end.b - start.b) * k),
    )


def _channel_hex(value: int) -> str:
    """Render one byte channel as a two-digit lowercase hex pair."""
    return format(_clamp_channel(value), "02x")


def _to_hex(rgb: _Rgb) -> str:
    """Render a channel triple as a ``#rrggbb`` hex string (the form Rich's
    colour parser accepts)."""
    return f"#{_channel_hex(rgb.r)}{_channel_hex(rgb.g)}{_channel_hex(rgb.b)}"


def row_gradient(
    row_index: int,
    row_count: int,
    primary_hex: str,
    secondary_hex: str,
) -> str:
    """The frozen sweep colour for one wordmark row.

    Lerps from ``primary_hex`` (the first row) to ``secondary_hex`` (the last
    row) across the ``row_count`` rows of the block, returning the colour for
    row ``row_index`` as a ``#rrggbb`` hex string. A single-row block pins to
    the primary; the endpoints are exact (row 0 = primary, row n-1 =
    secondary). If either hex cannot be parsed, the corresponding raw input
    hex is returned so the banner still gets a usable colour string rather
    than nothing.

    This computes a *static* gradient — there is no timer, no frame loop, no
    clock. The whole sweep is laid down in the one render pass, which is
    exactly why it is safe under reduced-motion: the flourish is colour, not
    movement.

    :param row_index: the zero-based row being painted
    :param row_count: the total number of rows in the wordmark block
    :param primary_hex: the colour of the first row (e.g. the accent)
    :param secondary_hex: the colour of the last row (e.g. the secondary
        accent)
    :returns: a ``#rrggbb`` hex string (or a raw input hex when one is
        unparseable)
    """
    start = _parse_hex(primary_hex)
    end = _parse_hex(secondary_hex)
    if start is None:
        return secondary_hex
    if end is None:
        return primary_hex
    if row_index <= 0 or row_count <= 1:
        return _to_hex(start)
    if row_index >= row_count - 1:
        return _to_hex(end)
    t = row_index / (row_count - 1)
    return _to_hex(_lerp_rgb(start, end, t))
