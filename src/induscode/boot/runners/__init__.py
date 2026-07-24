"""Runners subsystem — public barrel (port of TS ``src/boot/runners``).

Surfaces the runner registry and the individual runners. Boot consumers
dispatch through :func:`select_runner` / :data:`RUNNERS`; the named runners
are exported for tests and for explicit wiring, along with the session
assembly helpers (:func:`build_session_conductor`, :func:`session_scope_dir`)
and the repl console-mount seam M5 plugs into.
"""

from __future__ import annotations

from .link_runner import link_runner
from .oneshot_runner import oneshot_runner
from .registry import RUNNERS, select_runner
from .repl_runner import ConsoleMount, ReplServices, repl_runner, set_console_mount
from .session import (
    build_key_resolver,
    build_session_conductor,
    condense_transcript,
    oneshot_prompts,
    prime_provider_env,
    resolve_model_id,
    session_scope_dir,
)

__all__ = [
    "ConsoleMount",
    "RUNNERS",
    "ReplServices",
    "build_key_resolver",
    "build_session_conductor",
    "condense_transcript",
    "link_runner",
    "oneshot_prompts",
    "oneshot_runner",
    "prime_provider_env",
    "repl_runner",
    "resolve_model_id",
    "select_runner",
    "session_scope_dir",
    "set_console_mount",
]
