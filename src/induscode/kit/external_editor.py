"""External-editor kit — hand the composer buffer off to the user's
``$EDITOR``, wait for them to close it, and read the edited text back.

Composing a long prompt at a single-line terminal caret is painful; this
helper stages the current buffer in a temp file, launches the configured
editor against it with the terminal shared (so vi/nano/etc. take over the
screen), blocks until the editor exits, then reads the file back as the new
buffer.

The editor is resolved from ``$VISUAL``, then ``$EDITOR``, then a ``vi``
fallback — the conventional precedence. The spawn is synchronous and inherits
this process's stdio so the editor owns the real terminal; on return the temp
file is removed. Any failure (no editor that runs, a non-zero exit, an
unreadable file) yields ``None`` and the caller keeps the original buffer.

Only :mod:`subprocess` / :mod:`os` / :mod:`tempfile` stdlib modules are used;
nothing here depends on the framework or a sibling subsystem.

Port of TS ``src/kit/external-editor.ts``.
"""

from __future__ import annotations

import os
import random
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Mapping

__all__ = [
    "ExternalEditorOptions",
    "open_in_external_editor",
]

#: The editor used when neither ``$VISUAL`` nor ``$EDITOR`` is set.
_FALLBACK_EDITOR: Final[str] = "vi"


@dataclass(frozen=True, slots=True)
class ExternalEditorOptions:
    """Options for :func:`open_in_external_editor` — injectable so tests stay
    hermetic.
    """

    # Override the environment consulted for ``$VISUAL`` / ``$EDITOR``.
    env: Mapping[str, str] | None = None
    # Override the temp directory the scratch file is written to.
    dir: str | os.PathLike[str] | None = None


def _resolve_editor(env: Mapping[str, str]) -> list[str]:
    """Resolve the editor command line, splitting it into an argv so an editor
    set with flags (e.g. ``"code --wait"``) is honored. Falls back to ``vi``.

    ``$VISUAL`` then ``$EDITOR`` with *truthy* (TS ``||``) semantics: an empty
    or unset value falls through.
    """
    configured = env.get("VISUAL") or env.get("EDITOR") or _FALLBACK_EDITOR
    parts = [part for part in re.split(r"\s+", configured) if len(part) > 0]
    return parts if len(parts) > 0 else [_FALLBACK_EDITOR]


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


def open_in_external_editor(
    buffer: str,
    options: ExternalEditorOptions | None = None,
) -> str | None:
    """Stage ``buffer`` in a temp file, open it in the user's editor sharing
    this terminal, block until the editor exits, and return the edited text —
    or ``None`` when the editor could not run or exited non-zero.

    A single trailing newline (most editors add one on save) is stripped so
    the round-trip does not silently grow the buffer. The temp file is always
    removed.
    """
    resolved = options if options is not None else ExternalEditorOptions()
    env: Mapping[str, str] = resolved.env if resolved.env is not None else os.environ
    directory = resolved.dir if resolved.dir is not None else tempfile.gettempdir()
    stamp = _to_base36(int(time.time() * 1000))
    suffix = "".join(random.choices(_BASE36_DIGITS, k=6))
    name = f"indus-editor-{stamp}-{suffix}.md"
    path = Path(os.path.join(directory, name))

    editor, *editor_args = _resolve_editor(env)

    try:
        path.write_text(buffer, encoding="utf-8")
        # No capture: the child inherits this process's stdio (the TS
        # `stdio: "inherit"`), so a full-screen editor owns the terminal.
        result = subprocess.run([editor, *editor_args, str(path)])
        if result.returncode != 0:
            return None
        text = path.read_text(encoding="utf-8")
        # Strip exactly one trailing "\n" (the TS `.replace(/\n$/, "")`).
        return text[:-1] if text.endswith("\n") else text
    except OSError:
        return None
    finally:
        try:
            path.unlink()
        except OSError:
            pass  # best-effort cleanup
