"""Boot-layer contract — the FROZEN type surface between the OS entry point
and everything that turns a command line into a running coding agent.

Port of TS ``src/boot/contract.ts``. It declares *only* shapes — no behavior,
no I/O, no literals beyond the narrow string unions that pin the public modes.
Every other boot module (stage pipeline, invocation projection, runner
registry, upgrade driver) is written against the names declared here, so this
file is intentionally small, append-mostly, and stable.

Design stance (kept from TS):

- One immutable :class:`BootContext` is threaded through an ordered list of
  :class:`Stage` transforms; a stage returns the next context (or the same
  one) and never mutates in place. Successors are produced with
  :func:`dataclasses.replace` (the Python analogue of the TS spread).
- All branding lives in the single :class:`~induscode.workspace.Brand` record
  and all on-disk paths in the single :class:`~induscode.workspace.Workspace`
  record — both re-exported here so ``induscode.boot`` is a one-stop import
  site, exactly as the TS barrel was.
- Where the rebuilt framework / app already owns a concept, the
  resolved-resource graph is typed against the published type rather than
  re-declared: framework ``Settings`` for the user-tunable config shape and
  the conductor :class:`~induscode.conductor.ModelCatalog` for the model
  registry (the TS anchors were ``indusagi/shell-app`` ``Settings`` and
  ``indusagi/ai`` ``ModelRegistry``; the port plan routes the catalog through
  the conductor's normalized view).

Port notes
----------
- TS interfaces ``Stage`` / ``Runner`` were satisfied by frozen object
  literals; the Python equivalents are frozen dataclasses whose ``apply`` /
  ``accepts`` / ``run`` members are plain callable *fields* (no ``self``
  binding), so a stage/runner row is still data, not a class hierarchy.
- TS optional-absent fields become explicit ``None`` defaults; readonly
  arrays become tuples. ``closables`` stays a *mutable list* shared across
  ``dataclasses.replace`` successors — accumulation is its purpose.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal, TypeAlias, Union

from indusagi.ai import ThinkingLevel
from indusagi.shell_app import Settings

from induscode.conductor import ModelCatalog
from induscode.workspace import Brand, Workspace

__all__ = [
    "BootContext",
    "Brand",
    "Closable",
    "CredentialGraph",
    "Invocation",
    "Runner",
    "RunnerId",
    "Stage",
    "StartupResources",
    "ThinkingLevel",
    "Workspace",
]


# ---------------------------------------------------------------------------
# Invocation
# ---------------------------------------------------------------------------

#: The three top-level execution modes the boot layer can dispatch to.
#:
#: - ``repl``    — interactive terminal session.
#: - ``oneshot`` — single non-interactive request to stdout (text or JSON).
#: - ``link``    — headless JSON-RPC link for a driving parent process.
RunnerId: TypeAlias = Literal["repl", "oneshot", "link"]


@dataclass(frozen=True, slots=True)
class Invocation:
    """The parsed command line, reduced to what the boot layer needs to choose
    and configure a :class:`Runner`.

    This is the thin *routing* shape (the launch layer owns the rich parse —
    :class:`induscode.launch.Invocation`); raw un-consumed tokens survive in
    :attr:`rest` and loosely-typed switches in :attr:`flags` so nothing is
    lost between the two. Field names are the mechanical snake_case renames of
    the TS members (``modelId`` → ``model_id``, ``continueLatest`` →
    ``continue_latest``).
    """

    #: Resolved execution mode.
    mode: RunnerId
    #: Parsed switches, keyed by canonical flag name (values intentionally loose).
    flags: Mapping[str, object]
    #: Positional / pass-through tokens not consumed as flags.
    rest: tuple[str, ...]
    #: First user message / request text, when supplied positionally.
    prompt: str | None = None
    #: Explicit model selector from the command line (``--model`` / ``-m``).
    model_id: str | None = None
    #: Working directory the run is scoped to; ``None`` means the process cwd.
    cwd: str | None = None
    #: Named credential account to authenticate with (``--account``).
    account: str | None = None
    #: Reasoning effort (``--thinking``): off/minimal/low/medium/high/xhigh.
    thinking: str | None = None
    #: Replacement system prompt (``--system``); path-or-literal.
    system: str | None = None
    #: Extra text appended after the system prompt (``--append-system``).
    append_system: str | None = None
    #: Allow-list of built-in tool names (``--tools``); ``None`` = full deck.
    tools: tuple[str, ...] | None = None
    #: Disable every built-in tool (``--no-tools``).
    no_tools: bool = False
    #: External MCP endpoint config paths to attach (``--mcp``).
    mcp: tuple[str, ...] | None = None
    #: Open the resume picker before the session starts (``--resume`` / ``-r``).
    resume: bool | None = None
    #: Auto-resume the most recent session in the cwd (``--continue`` / ``-c``).
    continue_latest: bool | None = None
    #: Print the model catalog and exit (``--list-models``).
    list_models: bool | None = None
    #: Optional substring filter for ``--list-models``.
    list_models_filter: str | None = None


# ---------------------------------------------------------------------------
# Resolved startup resources
# ---------------------------------------------------------------------------

#: Placeholder for the resolved per-account credential graph (the TS
#: forward-declared indexable bag). The concrete multi-account vault lives in
#: :mod:`induscode.boot.auth_vault`; this stays a loose mapping so the
#: resource stage can attach it without coupling to the vault module.
CredentialGraph: TypeAlias = Mapping[str, object]


@dataclass(frozen=True, slots=True)
class StartupResources:
    """The resolved settings / auth / model-registry graph assembled during
    startup.

    ``settings`` is typed against the framework's published ``Settings``
    shape (degrading to an empty mapping when the framework piece cannot be
    loaded — the *shape* is what later phases depend on); ``models`` is the
    conductor's normalized :class:`~induscode.conductor.ModelCatalog` (the
    port-plan replacement for the TS framework ``ModelRegistry``)."""

    #: Merged user settings (framework-owned shape; empty mapping on degrade).
    settings: Settings | Mapping[str, object]
    #: Resolved credentials per account (app-owned placeholder bag).
    auth: CredentialGraph
    #: The resolved model catalog.
    models: ModelCatalog


# ---------------------------------------------------------------------------
# Boot context & pipeline
# ---------------------------------------------------------------------------

#: One teardown callback drained on shutdown. May be sync or async; failures
#: are swallowed by the drain.
Closable: TypeAlias = Callable[[], Union[Awaitable[None], None]]


@dataclass(frozen=True, slots=True)
class BootContext:
    """The immutable value threaded through the :class:`Stage` pipeline.

    Each stage receives a context and returns the next one; treat every field
    as read-only and produce successors via :func:`dataclasses.replace` rather
    than mutating. The resolved-resource graph is ``None`` until the resource
    stage runs. :attr:`closables` accumulates teardown callbacks (open files,
    servers, MCP clients) that the orchestrator drains in reverse on exit —
    it is deliberately a shared mutable list across context successors.
    """

    #: The process arguments the launch was invoked with (already sliced).
    argv: tuple[str, ...]
    #: Resolved on-disk layout.
    workspace: Workspace
    #: Resolved identity literals.
    brand: Brand
    #: Parsed command line.
    invocation: Invocation
    #: Resolved settings/auth/model graph; absent until the resource stage runs.
    resources: StartupResources | None = None
    #: Teardown callbacks to drain on shutdown (latest-registered first).
    closables: list[Closable] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Stage:
    """One step of the launch pipeline: a named, pure-ish transform over a
    :class:`BootContext`.

    ``apply`` may return its result synchronously or as an awaitable. It must
    not mutate its input; it returns the next context. ``name`` is used for
    tracing and error attribution. (TS interface → frozen dataclass row whose
    ``apply`` is a plain callable field.)
    """

    #: Stable identifier for tracing and error messages.
    name: str
    #: Transform the context, yielding its successor.
    apply: Callable[[BootContext], Union[BootContext, Awaitable[BootContext]]]


@dataclass(frozen=True, slots=True)
class Runner:
    """A terminal execution strategy for one :data:`RunnerId` mode.

    The runner registry asks each runner whether it ``accepts`` a parsed
    :class:`Invocation`; the first match runs. ``run`` drives the selected
    mode to completion and resolves to the process exit code.
    """

    #: The mode this runner serves.
    id: RunnerId
    #: Whether this runner handles the given invocation.
    accepts: Callable[[Invocation], bool]
    #: Execute the mode; resolves to the process exit code.
    run: Callable[[BootContext], Awaitable[int]]
