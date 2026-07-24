"""Package command — :func:`run_package_command`.

The top-level ``install`` / ``remove`` / ``update`` / ``list`` / ``config``
surface that manages the extension-package sources the launcher loads. A
source is a plain string the loader understands — an ``npm:`` spec, a
``git:`` / ``https:`` repo, or a bare local path — and the configured set
lives in the user settings under the ``extensionPackages`` key, persisted
through the :class:`~induscode.settings.PreferenceStore`.

The command owns the first positional token only: it returns
``handled=False`` when that token is not one of the recognised subcommands,
so the orchestrator can call this first and fall through to a normal launch
on a miss. It never raises for an expected failure — a bad argument is
reported as a printed line and a non-zero :attr:`PackageResult.code`.

I/O is injected. The default :class:`PackageIo` wraps stdout / stderr, but
tests drive the whole flow over an in-memory stand-in and a store pinned to a
temp directory, so the real home is never touched.

(Port of TS ``src/launch/packages.ts``.)
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol, TypeAlias

from ..settings import FIELD_TO_JSON_KEY, SETTING_KEYS, PreferenceStore

__all__ = [
    "PACKAGE_COMMANDS",
    "PackageCommand",
    "PackageIo",
    "PackageResult",
    "default_package_io",
    "run_package_command",
]


# ---------------------------------------------------------------------------
# Subcommand vocabulary
# ---------------------------------------------------------------------------

#: The five subcommands the package command recognises as the first token.
PackageCommand: TypeAlias = Literal["install", "remove", "update", "list", "config"]

#: Every :data:`PackageCommand`, as a frozen tuple for membership tests.
PACKAGE_COMMANDS: Final[tuple[PackageCommand, ...]] = (
    "install",
    "remove",
    "update",
    "list",
    "config",
)


def _as_package_command(token: str | None) -> PackageCommand | None:
    """Narrow an arbitrary token to a known :data:`PackageCommand`."""
    if token is not None and token in PACKAGE_COMMANDS:
        return token  # type: ignore[return-value]  # narrowed by membership
    return None


# ---------------------------------------------------------------------------
# Injected I/O
# ---------------------------------------------------------------------------


class PackageIo(Protocol):
    """The console seam the package command writes through. Pinned to a
    normal line and an error line so a test can capture both streams without a
    real terminal."""

    def print(self, line: str) -> None:
        """Emit one line of human-facing text to the standard stream."""
        ...

    def print_error(self, line: str) -> None:
        """Emit one line to the error stream."""
        ...


class _DefaultPackageIo:
    """The default :class:`PackageIo` backed by stdout / stderr."""

    def print(self, line: str) -> None:
        sys.stdout.write(line if line.endswith("\n") else f"{line}\n")

    def print_error(self, line: str) -> None:
        sys.stderr.write(line if line.endswith("\n") else f"{line}\n")


def default_package_io() -> PackageIo:
    """Build the live terminal-backed :class:`PackageIo`."""
    return _DefaultPackageIo()


# ---------------------------------------------------------------------------
# Command surface
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PackageResult:
    """The outcome of :func:`run_package_command`.

    :attr:`handled` reports whether the first token was a recognised
    subcommand; when ``False``, the caller proceeds to a normal launch
    unchanged. :attr:`code` is the process exit code for a handled command —
    zero on success, non-zero when a required argument was missing or
    invalid."""

    # Whether this invocation was a package subcommand.
    handled: bool
    # The subcommand that ran, when handled is True.
    command: PackageCommand | None = None
    # Process exit code for a handled command (zero on success).
    code: int | None = None


#: The settings key the configured package sources are stored under.
_PACKAGES_KEY: Final[str] = "extensionPackages"


def _source_key(source: str) -> str:
    """Classify a source for equality so two spellings of the same package
    compare equal: an ``npm:`` spec ignores any trailing ``@version``, a git
    url drops its scheme and ``.git`` suffix, and a local path matches
    verbatim."""
    trimmed = source.strip()
    if trimmed.startswith("npm:"):
        spec = trimmed[len("npm:") :]
        at = spec.rfind("@")
        # Keep a leading scope `@`; only a later `@` marks a version.
        name = spec[:at] if at > 0 else spec
        return f"npm:{name}"
    gitlike = (
        trimmed.startswith("git:")
        or trimmed.startswith("http://")
        or trimmed.startswith("https://")
    )
    if gitlike:
        without_scheme = re.sub(r"^git:", "", trimmed)
        without_scheme = re.sub(r"^https?://", "", without_scheme)
        without_version = without_scheme.split("@")[0]
        without_suffix = re.sub(r"\.git$", "", without_version)
        return f"git:{without_suffix}"
    return f"local:{trimmed}"


def _sources_match(a: str, b: str) -> bool:
    """Whether two sources name the same package under :func:`_source_key`."""
    return _source_key(a) == _source_key(b)


def _read_sources(store: PreferenceStore) -> list[str]:
    """Read the configured package sources from the resolved settings."""
    value = store.get(_PACKAGES_KEY)
    return [str(item) for item in value] if isinstance(value, (list, tuple)) else []


def _write_sources(store: PreferenceStore, sources: list[str]) -> None:
    """Persist a package-source list through the store's project tier."""
    store.set(_PACKAGES_KEY, sources)
    store.save()


def _read_source(rest: Sequence[str]) -> str | None:
    """Pull the source argument from a subcommand tail, skipping any switches.
    The first bare (non-``-``) token is the source."""
    return next((token for token in rest if not token.startswith("-")), None)


async def run_package_command(
    argv: Sequence[str],
    *,
    store: PreferenceStore,
    io: PackageIo | None = None,
) -> PackageResult:
    """Run the package command.

    Returns ``handled=False`` immediately when ``argv[0]`` is not a recognised
    subcommand, so the orchestrator can call this first and fall through on a
    miss. Otherwise it performs the subcommand against the injected store and
    resolves a :class:`PackageResult` — never raising for an expected failure.

    :param argv: the raw token list following the program name
    :param store: the settings store the package sources read from / write to
    :param io: the console seam; defaults to stdout / stderr
    """
    command = _as_package_command(argv[0] if len(argv) > 0 else None)
    if command is None:
        return PackageResult(handled=False)

    live_io = io if io is not None else default_package_io()
    rest = list(argv[1:])

    match command:
        case "install":
            return _do_install(rest, store, live_io)
        case "remove":
            return _do_remove(rest, store, live_io)
        case "update":
            return _do_update(store, live_io)
        case "list":
            return _do_list(store, live_io)
        case "config":
            return _do_config(store, live_io)


def _do_install(
    rest: Sequence[str], store: PreferenceStore, io: PackageIo
) -> PackageResult:
    """Add a package source to the configured set (idempotent under
    :func:`_sources_match`)."""
    source = _read_source(rest)
    if source is None:
        io.print_error(
            "install: a package source is required (npm:, git:, https:, or a local path)."
        )
        return PackageResult(handled=True, command="install", code=1)

    sources = _read_sources(store)
    if any(_sources_match(existing, source) for existing in sources):
        io.print(f"Already installed: {source}")
        return PackageResult(handled=True, command="install", code=0)

    _write_sources(store, [*sources, source])
    io.print(f"Installed {source}")
    return PackageResult(handled=True, command="install", code=0)


def _do_remove(
    rest: Sequence[str], store: PreferenceStore, io: PackageIo
) -> PackageResult:
    """Remove a package source from the configured set."""
    source = _read_source(rest)
    if source is None:
        io.print_error("remove: a package source is required.")
        return PackageResult(handled=True, command="remove", code=1)

    sources = _read_sources(store)
    remaining = [existing for existing in sources if not _sources_match(existing, source)]
    if len(remaining) == len(sources):
        io.print_error(f"remove: not installed: {source}")
        return PackageResult(handled=True, command="remove", code=1)

    _write_sources(store, remaining)
    io.print(f"Removed {source}")
    return PackageResult(handled=True, command="remove", code=0)


def _do_update(store: PreferenceStore, io: PackageIo) -> PackageResult:
    """Re-read the configured sources and report them. The launcher resolves
    package sources lazily at startup, so there is no separate fetch step to
    drive here: ``update`` re-reads the persisted set and confirms what is
    configured."""
    store.reload()
    sources = _read_sources(store)
    if not sources:
        io.print("No packages to update.")
        return PackageResult(handled=True, command="update", code=0)
    plural = "" if len(sources) == 1 else "s"
    io.print(f"Refreshed {len(sources)} package source{plural}.")
    for source in sources:
        io.print(f"  {source}")
    return PackageResult(handled=True, command="update", code=0)


def _do_list(store: PreferenceStore, io: PackageIo) -> PackageResult:
    """Print the configured package sources."""
    sources = _read_sources(store)
    if not sources:
        io.print("No packages installed.")
        return PackageResult(handled=True, command="list", code=0)
    io.print("Installed packages:")
    for source in sources:
        io.print(f"  {source}")
    return PackageResult(handled=True, command="list", code=0)


def _do_config(store: PreferenceStore, io: PackageIo) -> PackageResult:
    """Print the resolved settings file locations and their merged contents
    (camelCase JSON keys, matching the on-disk spelling)."""
    locations = store.paths()
    io.print(f"Global settings: {locations.global_path}")
    io.print(f"Project settings: {locations.project_path}")
    io.print("Resolved settings:")
    snapshot = store.snapshot()
    payload = {
        FIELD_TO_JSON_KEY.get(field, field): getattr(snapshot, field)
        for field in SETTING_KEYS
    }
    io.print(json.dumps(payload, indent=2, default=list))
    return PackageResult(handled=True, command="config", code=0)
