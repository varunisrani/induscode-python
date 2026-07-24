"""Directory reader — the live ``os.scandir``-backed :data:`DirReader`.

Port of TS ``src/console/input/dir-reader.ts``. The completion engine
(:func:`induscode.console.input.providers.complete_at`) is pure: its path
branch lists a directory through an injected :data:`DirReader` rather than
touching the disk itself, so the suggestion logic stays unit-testable
against a synthetic tree. This module is the one place that binds that seam
to a real filesystem.

:func:`create_dir_reader` returns a reader that resolves a (possibly
relative) directory path against a base directory — the session working
directory by default — and lists its immediate entries as :class:`DirEntry`
records. Every failure mode (a missing directory, a permission error, a
path that names a file) collapses to an empty list, so the composer never
raises while the user is mid-type. A symlink is classified by whether it
ultimately resolves to a directory, falling back to non-directory when the
target cannot be stat-ed (the TS ``statSync`` fallback, exactly).
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TypeAlias

__all__ = [
    "DirEntry",
    "DirReader",
    "create_dir_reader",
]


@dataclass(frozen=True, slots=True)
class DirEntry:
    """One pure directory-listing row: a leaf name, flagged dir-or-file."""

    # The leaf name (no path separators).
    name: str
    # Whether the entry is a directory (symlinks resolved; see module doc).
    is_dir: bool


#: An injected directory listing so the path-completion branch stays pure
#: and testable. Given a directory path (relative to the working dir), it
#: returns that directory's immediate entries, or an empty list when the
#: path does not exist or cannot be read. The live console binds this to
#: :func:`create_dir_reader`; tests bind it to a synthetic tree.
DirReader: TypeAlias = Callable[[str], Sequence[DirEntry]]


def _entry_is_dir(base: str, name: str, is_dirent: bool, is_symlink: bool) -> bool:
    """Decide whether a listed entry should be treated as a directory.

    A plain directory dirent answers immediately. A symlink is followed with
    a ``stat`` so a link to a directory completes with a trailing slash; if
    the link target cannot be resolved (dangling, permission), the entry is
    reported as a non-directory rather than raising.
    """
    if is_dirent:
        return True
    if not is_symlink:
        return False
    try:
        return stat.S_ISDIR(os.stat(os.path.join(base, name)).st_mode)
    except OSError:
        return False


def _resolve(base: str, dir_path: str) -> str:
    """``path.resolve(cwd, dirPath)`` parity: an absolute request is used
    as-is, a relative one is joined onto the base directory."""
    if os.path.isabs(dir_path):
        return os.path.normpath(dir_path)
    return os.path.normpath(os.path.join(base, dir_path))


def create_dir_reader(cwd: str | None = None) -> DirReader:
    """Build a live :data:`DirReader` rooted at ``cwd``.

    The returned reader resolves each requested directory path against
    ``cwd`` (an absolute request is used as-is), lists it, and maps each
    child to a :class:`DirEntry`. Any error returns ``[]``.

    :param cwd: the base directory relative requests resolve against
        (defaults to the process working directory, captured here)
    """
    base = cwd if cwd is not None else os.getcwd()

    def read(dir_path: str) -> Sequence[DirEntry]:
        target = _resolve(base, dir_path)
        try:
            with os.scandir(target) as scan:
                dirents = list(scan)
        except OSError:
            return []
        entries: list[DirEntry] = []
        for dirent in dirents:
            try:
                is_dirent = dirent.is_dir(follow_symlinks=False)
                is_symlink = dirent.is_symlink()
            except OSError:
                is_dirent, is_symlink = False, False
            entries.append(
                DirEntry(
                    name=dirent.name,
                    is_dir=_entry_is_dir(target, dirent.name, is_dirent, is_symlink),
                )
            )
        return entries

    return read
