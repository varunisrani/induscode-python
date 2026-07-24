"""Conductor — the product-level session orchestration layer (public barrel).

The framework ``Agent`` (:mod:`indusagi.agent`) is a raw LLM conversation
loop; the conductor wraps exactly one such agent and turns it into a
*coding-agent session*: a stable product signal stream
(:data:`SessionSignal`), typed faults (:class:`ConductorFault`), an
immutable state snapshot (:class:`ConductorState`) maintained by the pure
:func:`reduce_state` reducer, a branchable on-disk transcript vocabulary
(:class:`TranscriptEntry` / :class:`SessionHead` /
:data:`TRANSCRIPT_SCHEMA`), and the :class:`SessionConductor` Protocol the
interactive console, oneshot/print mode, and JSON-RPC link all drive.

M2 wave-1 surface (this barrel today):

- :mod:`.contract` — the FROZEN type seam: signals, faults, transcript
  schema, catalog refs/queries, state + reducer, queue/stats/bash shapes,
  and the :class:`SessionConductor` / :class:`AgentLike` /
  :class:`CondenseFn` / :class:`RetryPolicy` seams.
- :mod:`.signal_hub` — the :class:`SignalHub` fan-out bus plus the
  framework-event → product-signal projector
  (:func:`translate_agent_event` / :data:`TRANSLATOR_TABLE`).
- :mod:`.skill_parse` — the re-derived ``<skill …>body</skill>`` block
  scanner (:func:`parse_skill_invocation`).
- :mod:`.catalog` / :mod:`.matcher` — the normalized model catalog over the
  framework registry and the scored-candidate matcher
  (:class:`ModelCatalog` / :class:`ModelMatcher` / :func:`canonical_id` /
  :func:`to_card_ref`).
- :mod:`.transcript_store` / :mod:`.serialize` — the branchable transcript
  tree store, NDJSON envelope + the one app-wide message⇄dict codec, and the
  legacy framework-session import (:class:`TranscriptStore` /
  :func:`memory_backend` / :func:`fs_backend` / :func:`replay` /
  :func:`message_to_dict` / :func:`message_from_dict`).

M2 wave-2 surface (landed):

- :mod:`.conductor` — the :class:`SessionConductorImpl` turn loop +
  :func:`create_session_conductor` factory (queue drain, transient-fault
  retry with injectable sleep, per-message persist tail, condense seam,
  fork/navigate, ``execute_bash`` on asyncio subprocess, thinking ladder,
  :func:`noop_condense`, :class:`ConductorDeps`, :data:`DEFAULT_RETRY`, and
  the lazy live-agent assembly :class:`LazyAgent`).
"""

from __future__ import annotations

from .contract import (
    FAULT_KINDS,
    QUEUE_MODES,
    SIGNAL_KINDS,
    TRANSCRIPT_ROLES,
    TRANSCRIPT_SCHEMA,
    AgentLike,
    AgentMessage,
    AgentStateLike,
    AgentTool,
    BashOutcome,
    CompactedSignal,
    CondenseFn,
    ConductorFault,
    ConductorPhase,
    ConductorState,
    ExecuteBashOptions,
    FaultAction,
    FaultKind,
    FaultSignal,
    HeadAction,
    IdleSignal,
    KnownProvider,
    MatchQuery,
    Model,
    ModelAction,
    ModelCardRef,
    PersistedSignal,
    PhaseAction,
    PromptSignal,
    QueuedInput,
    QueueMode,
    QueueSignal,
    RetryPolicy,
    SessionConductor,
    SessionConductorOptions,
    SessionHead,
    SessionSignal,
    SessionStats,
    SettledAction,
    SignalHandler,
    SignalKind,
    StateAction,
    TextSignal,
    ThinkingLevel,
    ThinkingSignal,
    TokenTally,
    ToolEndSignal,
    ToolStartSignal,
    ToolUpdateSignal,
    TranscriptEntry,
    TranscriptRole,
    TranscriptSchema,
    TurnEndSignal,
    Usage,
    UsageAction,
    conductor_fault,
    reduce_state,
)
from .catalog import (
    CatalogCard,
    CatalogSource,
    ModelCatalog,
    canonical_id,
    to_card_ref,
)
from .conductor import (
    DEFAULT_RETRY,
    ConductorDeps,
    LazyAgent,
    SessionConductorImpl,
    create_session_conductor,
    noop_condense,
)
from .matcher import ModelMatcher, ResolveInput
from .serialize import (
    ParsedSessionFile,
    branch_to_llm_messages,
    branch_to_messages,
    encode_entry,
    encode_head,
    import_legacy_file,
    import_legacy_text,
    message_from_dict,
    message_to_dict,
    parse_session_text,
    resolve_legacy_messages,
    role_for_message,
)
from .signal_hub import TRANSLATOR_TABLE, SignalHub, translate_agent_event
from .skill_parse import SkillInvocation, parse_skill_invocation
from .transcript_store import (
    TranscriptBackend,
    TranscriptClock,
    TranscriptState,
    TranscriptStore,
    fs_backend,
    memory_backend,
    replay,
)

__all__ = [
    "AgentLike",
    "AgentMessage",
    "AgentStateLike",
    "AgentTool",
    "BashOutcome",
    "CatalogCard",
    "CatalogSource",
    "CompactedSignal",
    "CondenseFn",
    "ConductorDeps",
    "ConductorFault",
    "ConductorPhase",
    "ConductorState",
    "DEFAULT_RETRY",
    "ExecuteBashOptions",
    "FAULT_KINDS",
    "FaultAction",
    "FaultKind",
    "FaultSignal",
    "HeadAction",
    "IdleSignal",
    "KnownProvider",
    "LazyAgent",
    "MatchQuery",
    "Model",
    "ModelAction",
    "ModelCardRef",
    "ModelCatalog",
    "ModelMatcher",
    "ParsedSessionFile",
    "PersistedSignal",
    "PhaseAction",
    "PromptSignal",
    "QUEUE_MODES",
    "QueueMode",
    "QueueSignal",
    "QueuedInput",
    "ResolveInput",
    "RetryPolicy",
    "SIGNAL_KINDS",
    "SessionConductor",
    "SessionConductorImpl",
    "SessionConductorOptions",
    "SessionHead",
    "SessionSignal",
    "SessionStats",
    "SettledAction",
    "SignalHandler",
    "SignalHub",
    "SignalKind",
    "SkillInvocation",
    "StateAction",
    "TRANSCRIPT_ROLES",
    "TRANSCRIPT_SCHEMA",
    "TRANSLATOR_TABLE",
    "TextSignal",
    "ThinkingLevel",
    "ThinkingSignal",
    "TokenTally",
    "ToolEndSignal",
    "ToolStartSignal",
    "ToolUpdateSignal",
    "TranscriptBackend",
    "TranscriptClock",
    "TranscriptEntry",
    "TranscriptRole",
    "TranscriptSchema",
    "TranscriptState",
    "TranscriptStore",
    "TurnEndSignal",
    "Usage",
    "UsageAction",
    "branch_to_llm_messages",
    "branch_to_messages",
    "canonical_id",
    "conductor_fault",
    "create_session_conductor",
    "encode_entry",
    "encode_head",
    "fs_backend",
    "import_legacy_file",
    "import_legacy_text",
    "memory_backend",
    "message_from_dict",
    "message_to_dict",
    "noop_condense",
    "parse_session_text",
    "parse_skill_invocation",
    "reduce_state",
    "replay",
    "resolve_legacy_messages",
    "role_for_message",
    "to_card_ref",
    "translate_agent_event",
]
