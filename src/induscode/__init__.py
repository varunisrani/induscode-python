"""induscode — terminal-first AI coding agent on the indusagi framework.

Python rebuild of the TS ``indusagi-coding-agent`` (lineage v0.1.62). This is
the namespace barrel — the analogue of the TS ``src/index.ts``, which
``export * as <subsystem>``-s every subsystem package plus ``VERSION``.

Each subsystem is exposed as a *lazy* namespace attribute via PEP 562 module
``__getattr__`` (mirroring the framework's ``indusagi/__init__.py``): ``import
induscode`` stays cheap and side-effect-free, and the Textual-heavy console
shell is only imported when ``induscode.console`` is first touched. The
terminal binary is ``entry.py`` (the ``indus`` / ``indusagi`` bin); this barrel
exists for embedding and testing.
"""

from induscode.workspace import VERSION

#: Single-sourced from package metadata (see ``workspace/brand.py``).
__version__ = VERSION

#: Lazy namespace re-exports — the Python analogue of the TS ``src/index.ts``
#: ``export * as <name> from "./<dir>"`` block. Keyed by the public attribute
#: name (snake_case), valued by the subsystem package name under ``induscode``.
#: Lazy so ``import induscode`` does not eagerly pull the Textual console.
_SUBSYSTEMS = {
    "workspace": "workspace",
    "conductor": "conductor",
    "runtime_bridge": "runtime_bridge",
    "capability_deck": "capability_deck",
    "addons": "addons",
    "briefing": "briefing",
    "insight": "insight",
    "window_budget": "window_budget",
    "transcript_export": "transcript_export",
    "boot": "boot",
    "launch": "launch",
    "settings": "settings",
    "sessions": "sessions",
    "channels": "channels",
    "console": "console",
    "console_slash": "console_slash",
    "kit": "kit",
}

__all__ = ["VERSION", "__version__", *sorted(_SUBSYSTEMS)]


def __getattr__(name: str):  # PEP 562 lazy namespace re-exports
    if name in _SUBSYSTEMS:
        import importlib

        return importlib.import_module(f"induscode.{_SUBSYSTEMS[name]}")
    raise AttributeError(f"module 'induscode' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted([*globals(), *_SUBSYSTEMS])
