"""Invocation reader for the boot layer — the adapter that drives the full
declarative launch flag grammar and projects its rich result down onto the
thin boot :class:`~.contract.Invocation` the runner pipeline routes on.

Port of TS ``src/boot/invocation.ts``. The parsing itself is not owned here:
:func:`induscode.launch.read_invocation` walks the single declarative flag
table and produces the full launch :class:`~induscode.launch.Invocation`;
this module's job is purely the *projection* — map the launch
:data:`~induscode.launch.OutputMode` onto the boot
:data:`~.contract.RunnerId`, rename the resolved fields the boot layer reads
(``model`` → ``model_id``, ``positionals`` → ``rest``), and carry the loose
flag bag through so the meta checks (``--help`` / ``--version``) and the
oneshot output-shape probe (``json``) keep reading the same canonical keys.

- mode: ``text`` → ``repl``, ``json`` → ``oneshot``, ``rpc`` → ``link``.

The parse is total and never raises: the launch reader tolerates unknown
``--flags`` as switches in the flag bag rather than rejecting them, so
nothing is silently dropped before a later phase can reinterpret it.
"""

from __future__ import annotations

from collections.abc import Sequence

from induscode.launch import Invocation as LaunchInvocation
from induscode.launch import OutputMode, read_invocation

from .contract import Invocation, RunnerId

__all__ = [
    "to_runner_id",
    "tokenize_invocation",
    "wants_help",
    "wants_version",
]


def to_runner_id(mode: OutputMode) -> RunnerId:
    """Map a launch :data:`OutputMode` onto the boot :data:`RunnerId` the
    runner registry dispatches on. The two vocabularies are deliberately
    one-to-one:

    - ``text`` — the interactive terminal session → ``repl``.
    - ``json`` — a single non-interactive request to stdout → ``oneshot``.
    - ``rpc``  — the headless line protocol for a driving parent → ``link``.
    """
    if mode == "rpc":
        return "link"
    if mode == "json":
        return "oneshot"
    return "repl"


def _project_invocation(launch: LaunchInvocation) -> Invocation:
    """Project a fully-parsed launch invocation down onto the thin boot
    :class:`~.contract.Invocation`.

    The boot layer only needs the routing mode, the prompt, the explicit
    model and cwd, the leftover positionals, and the loose flag bag; the
    richer launch fields (attachments, typed tool roster, …) stay available
    on the launch result for later phases.
    """
    # `--list-models` is a string flag (its value is an optional substring
    # filter), so "present" means set to anything other than False; a
    # non-empty string value becomes the filter.
    list_models_raw = launch.flags.get("list-models")
    list_models = list_models_raw is not None and list_models_raw is not False
    list_models_filter = (
        list_models_raw
        if isinstance(list_models_raw, str) and len(list_models_raw) > 0
        else None
    )

    return Invocation(
        mode=to_runner_id(launch.mode),
        prompt=launch.prompt,
        model_id=launch.model,
        cwd=launch.cwd,
        account=launch.account,
        thinking=launch.thinking,
        system=launch.system,
        append_system=launch.append_system,
        tools=launch.tools,
        no_tools=bool(launch.no_tools),
        mcp=launch.mcp if len(launch.mcp) > 0 else None,
        resume=True if launch.flags.get("resume") is True else None,
        continue_latest=True if launch.flags.get("continue") is True else None,
        list_models=True if list_models else None,
        list_models_filter=list_models_filter,
        flags=launch.flags,
        rest=tuple(launch.positionals),
    )


def tokenize_invocation(argv: Sequence[str]) -> Invocation:
    """Read a sliced ``argv`` into the boot :class:`~.contract.Invocation`.

    Delegates the actual grammar to the launch
    :func:`~induscode.launch.read_invocation` (the one declarative flag
    table), then projects its result onto the boot shape — help, parsing, and
    routing share one parser and can never drift.

    :param argv: the already-sliced argument vector (no interpreter / script
        path)
    """
    return _project_invocation(read_invocation(argv))


def wants_help(inv: Invocation) -> bool:
    """Whether the parsed invocation is asking for the help banner."""
    return inv.flags.get("help") is True


def wants_version(inv: Invocation) -> bool:
    """Whether the parsed invocation is asking for the version string."""
    return inv.flags.get("version") is True
