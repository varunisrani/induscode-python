"""Clipboard-image kit — pull a raster image off the OS clipboard and stage it
on disk as a temp PNG, returning the path the composer can splice into a
prompt.

The terminal can only carry text, so an image on the clipboard cannot ride a
normal paste. Instead this helper shells out to the platform's clipboard
tool, captures the raw bytes, writes them to a temp file, and hands back the
path — the agent then attaches the file by reference.

Platform strategy (each is the conventional tool for its OS):

- **macOS** — ``pngpaste -`` dumps a clipboard image to stdout; when it is not
  installed we fall back to an ``osascript`` one-liner that asks the clipboard
  for its «class PNGf» data and stages it through a temp file.
- **Linux/Wayland** — ``wl-paste --type image/png`` writes the image to stdout.
- **Linux/X11** — ``xclip -selection clipboard -t image/png -o`` does the same.

Every spawn is best-effort: a missing tool, a non-zero exit, a timeout, or an
empty clipboard all collapse to ``None`` so the caller can warn rather than
throw. The :mod:`subprocess` / :mod:`os` / :mod:`tempfile` stdlib modules are
the only dependencies; nothing here touches the framework or a sibling
subsystem.

Port of TS ``src/kit/clipboard-image.ts``.
"""

from __future__ import annotations

import os
import random
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Mapping, Sequence

__all__ = [
    "ClipboardImageOptions",
    "read_clipboard_image",
]

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

#: How long a clipboard tool may run before we give up on it (seconds; the TS
#: kit's 3000 ms).
_READ_TIMEOUT_SECONDS: Final[float] = 3.0

#: Ceiling on the captured image size; a larger blob is treated as a miss
#: (50 MiB). Node's ``maxBuffer`` kills the child at the limit; Python has no
#: equivalent knob, so the cap is enforced on the captured bytes instead —
#: same outcome (an oversized capture is a ``None`` miss).
_MAX_BUFFER_BYTES: Final[int] = 50 * 1024 * 1024

# ---------------------------------------------------------------------------
# Spawning
# ---------------------------------------------------------------------------


def _capture_stdout(command: str, args: Sequence[str]) -> bytes | None:
    """Run a clipboard tool and return its stdout bytes, or ``None`` on any
    failure.

    A spawn error (binary absent), a timeout, a non-zero exit, an oversized
    capture, or empty output all yield ``None`` — the helper never raises, so
    a probe for an absent tool is cheap.
    """
    try:
        result = subprocess.run(
            [command, *args],
            capture_output=True,
            timeout=_READ_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    out = result.stdout
    if not out or len(out) > _MAX_BUFFER_BYTES:
        return None
    return out


def _capture_via_osascript() -> bytes | None:
    """macOS fallback when ``pngpaste`` is absent: drive ``osascript`` to write
    the clipboard's PNG payload to a temp file and echo its path, then read it
    back.

    Returns the raw bytes or ``None`` when the clipboard holds no PNG data,
    the script errored, or the staged file came back empty.
    """
    try:
        result = subprocess.run(
            [
                "osascript",
                "-e",
                "try",
                "-e",
                "set png to (the clipboard as «class PNGf»)",
                "-e",
                'set fp to (path to temporary items as string) & "indus-clip.png"',
                "-e",
                "set fh to open for access file fp with write permission",
                "-e",
                "set eof fh to 0",
                "-e",
                "write png to fh",
                "-e",
                "close access fh",
                "-e",
                "POSIX path of fp",
                "-e",
                "on error",
                "-e",
                'return ""',
                "-e",
                "end try",
            ],
            capture_output=True,
            timeout=_READ_TIMEOUT_SECONDS,
            encoding="utf-8",
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    path = (result.stdout or "").strip()
    if len(path) == 0:
        return None
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return data if len(data) > 0 else None


def _read_clipboard_bytes(platform: str, env: Mapping[str, str]) -> bytes | None:
    """Read the clipboard image bytes for the host platform, trying the most
    likely tool first and falling back where a platform offers more than one
    route.
    """
    if platform == "darwin":
        return _capture_stdout("pngpaste", ["-"]) or _capture_via_osascript()
    if platform == "linux":
        wayland = bool(env.get("WAYLAND_DISPLAY")) or env.get("XDG_SESSION_TYPE") == "wayland"
        if wayland:
            from_wayland = _capture_stdout("wl-paste", ["--type", "image/png", "--no-newline"])
            if from_wayland:
                return from_wayland
        return _capture_stdout("xclip", ["-selection", "clipboard", "-t", "image/png", "-o"])
    return None


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ClipboardImageOptions:
    """Options for :func:`read_clipboard_image` — injectable so tests stay
    hermetic.
    """

    # Override the host platform (defaults to :data:`sys.platform`).
    platform: str | None = None
    # Override the environment consulted for the Wayland probe.
    env: Mapping[str, str] | None = None
    # Override the temp directory the captured PNG is written to.
    dir: str | os.PathLike[str] | None = None


#: The digit alphabet used by the temp-name stamp (JS ``toString(36)``).
_BASE36_DIGITS: Final[str] = "0123456789abcdefghijklmnopqrstuvwxyz"


def _to_base36(value: int) -> str:
    """Render a non-negative integer in base 36 (the JS ``toString(36)``)."""
    if value == 0:
        return "0"
    digits: list[str] = []
    while value:
        value, remainder = divmod(value, 36)
        digits.append(_BASE36_DIGITS[remainder])
    return "".join(reversed(digits))


def read_clipboard_image(options: ClipboardImageOptions | None = None) -> str | None:
    """Pull an image off the OS clipboard, write it to a temp PNG, and return
    the file path — or ``None`` when no image is on the clipboard, the
    platform's tool is missing, or the write fails.

    The returned path is unique per call (millisecond + random suffix) so two
    pastes never collide. The caller owns the temp file thereafter.
    """
    resolved = options if options is not None else ClipboardImageOptions()
    platform = resolved.platform if resolved.platform is not None else sys.platform
    env: Mapping[str, str] = resolved.env if resolved.env is not None else os.environ
    data = _read_clipboard_bytes(platform, env)
    if data is None:
        return None

    directory = resolved.dir if resolved.dir is not None else tempfile.gettempdir()
    stamp = _to_base36(int(time.time() * 1000))
    suffix = "".join(random.choices(_BASE36_DIGITS, k=6))
    name = f"indus-clipboard-{stamp}-{suffix}.png"
    path = os.path.join(directory, name)
    try:
        Path(path).write_bytes(data)
        return path
    except OSError:
        return None
