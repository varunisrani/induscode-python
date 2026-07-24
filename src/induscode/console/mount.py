"""Console mount — run the interactive surface and resolve the exit code.

Port of TS ``src/console/mount.ts`` onto the framework's
``mount_interactive`` pattern (``indusagi.ui_bridge.app``): the single entry
point a run mode calls to take over the terminal. It resolves the colour
scheme (an explicit override, else the ``colourScheme`` preference, else the
default), pulls the matching pre-built :class:`~induscode.console.contract
.ConsoleTheme` bundle (whose Textual Theme the app registers at mount — all
four schemes are registered so the picker's live preview is a native
retheme), assembles the slash registry (the built default catalog unless one
is injected), constructs the :class:`~induscode.console.app.ConsoleApp`, and
awaits ``App.run_async()``.

Exit transcript: the TS Ink surface drew inline, so the conversation stayed
in terminal scrollback after exit for free; Textual's alternate screen is
erased when the app leaves. Once ``run_async`` returns (normal screen
restored), the session transcript — the same content the ``MessageList``
held — is re-rendered as plain Rich text and printed so the conversation
survives in scrollback. ``transcript_file`` injects the destination (tests;
default stdout); an empty session prints nothing at all.

This module performs the only Textual mount in the console subsystem;
everything it composes (the reducer, the theme engine, the slash registry,
the input modules, the chrome widgets, the overlay flows) is pure or
presentational, so the rest of the package stays testable without a running
app. The repl runner reaches this mount through its injectable
``set_console_mount`` seam (see ``induscode.boot.runners.repl_runner``).
"""

from __future__ import annotations

from typing import IO, Callable

from rich.console import Console
from textual.app import AutopilotCallbackType

from induscode.console_slash import SlashRegistry

from .app import ConsoleApp
from .contract import OverlayServices, SessionConductor, is_theme_scheme
from .theme import resolve_theme

__all__ = [
    "mount_console",
]


def _resolve_scheme(scheme: str | None, services: OverlayServices | None) -> str | None:
    """The scheme to mount with: an explicit override wins; otherwise the
    ``colourScheme`` preference (when readable and recognised); otherwise
    ``None`` so :func:`~induscode.console.theme.resolve_theme` falls back to
    the default scheme. A corrupt preference never blanks the console."""
    if scheme is not None:
        return scheme
    if services is None:
        return None
    try:
        candidate = services.settings.get("colourScheme")
    except Exception:
        return None
    if isinstance(candidate, str) and is_theme_scheme(candidate):
        return candidate
    return None


def _default_registry() -> SlashRegistry:
    """The built default slash catalog (assembled lazily so importing the
    mount never triggers a filesystem discovery scan)."""
    from .slash_commands import build_default_registry

    return build_default_registry()


async def mount_console(
    conductor: SessionConductor,
    services: OverlayServices | None = None,
    *,
    scheme: str | None = None,
    slash: SlashRegistry | None = None,
    initial_input: str | None = None,
    verbose: bool = False,
    on_exit: Callable[[], None] | None = None,
    cwd: str | None = None,
    headless: bool = False,
    auto_pilot: AutopilotCallbackType | None = None,
    transcript_file: IO[str] | None = None,
) -> int:
    """Render the interactive console for a session and resolve the process
    exit code once the surface is dismissed.

    Port of the TS ``mountConsole(conductor, opts)``: the options bag becomes
    keyword arguments and Ink's ``render`` + ``waitUntilExit`` collapse into
    ``App.run_async()``. Everything is optional with a sensible default: the
    theme falls back to the preference / default scheme, the slash registry
    to the built-in catalog, the seeds to empty. The conductor is the only
    required input and is passed positionally; ``services`` carries the
    runtime handles the modal overlays drive (absent on headless paths — the
    overlays then settle inert).

    ``headless`` / ``auto_pilot`` are forwarded to ``App.run_async`` so tests
    can drive this real mount path under a ``Pilot`` without a TTY; both
    default to the live-terminal behaviour.

    :param conductor: the session this console drives
    :param services: the overlay service bundle (settings, sessions, vault…)
    :param scheme: an explicit colour-scheme override
    :param slash: the slash registry to dispatch against
    :param initial_input: an optional first user turn submitted on mount
    :param verbose: whether to render verbose diagnostics in the banner
    :param on_exit: invoked when the console asks the host process to exit
    :param cwd: the workspace directory (defaults to the process cwd)
    :param headless: run without a real terminal (tests)
    :param auto_pilot: a Textual autopilot callback (tests)
    :param transcript_file: when provided, the exit transcript is written here;
        when ``None`` (the interactive default) no transcript is emitted and the
        terminal is left clean on exit
    :returns: the process exit code (``0`` on a clean interactive leave)
    """
    theme = resolve_theme(_resolve_scheme(scheme, services))
    registry = slash if slash is not None else _default_registry()

    app = ConsoleApp(
        conductor,
        theme=theme,
        slash=registry,
        services=services,
        initial_input=initial_input,
        verbose=verbose,
        on_exit=on_exit,
        cwd=cwd,
    )
    result = await app.run_async(headless=headless, auto_pilot=auto_pilot)

    # The exit transcript is emitted ONLY when a host explicitly captures it via
    # ``transcript_file``. An interactive exit leaves the terminal clean — the
    # whole conversation (messages + tool cards) is no longer dumped into the
    # user's scrollback on quit.
    if transcript_file is not None:
        transcript = app.exit_transcript()
        if transcript is not None:
            Console(file=transcript_file).print(transcript)

    return 0 if result is None else int(result)
