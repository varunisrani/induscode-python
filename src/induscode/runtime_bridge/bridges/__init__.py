"""Bridges subsystem — public barrel (port of TS
``src/runtime-bridge/bridges/index.ts``).

Bundles the three shipped external-runtime
:class:`~induscode.runtime_bridge.contract.RuntimeBridge`\\ s — the
Anthropic-flavoured ``claude-cli``, the OpenAI-flavoured ``codex-cli``, and
the peer JSON-RPC ``indusagi-cli`` — plus the built-in runtime spec catalog
and the model-annotation helpers. Consumers register the bridges with a
:class:`~induscode.runtime_bridge.contract.RuntimeBroker` and annotate
catalog cards via this barrel rather than reaching into the individual
modules.
"""

from __future__ import annotations

# --- Shared driver surface (for bridge authors / tests) ---------------------
from ._drive import (
    CONTINUE,
    DONE,
    ChildParser,
    ParseStep,
    as_record,
    drive_exchange,
    error_text,
    seed_from_model,
    str_field,
)

# --- Built-in runtime catalog + annotation ----------------------------------
from .builtins import (
    BUILTIN_ADAPTERS,
    BUILTIN_RUNTIME_SPECS,
    RuntimeAnnotatedModel,
    annotate_card,
    builtin_runtime_spec,
    spec_from_model,
    with_runtime_endpoint,
)

# --- Bridges ----------------------------------------------------------------
from .claude_cli import claude_cli_bridge
from .codex_cli import codex_cli_bridge
from .indusagi_cli import indusagi_cli_bridge, make_indusagi_cli_bridge

__all__ = [
    "BUILTIN_ADAPTERS",
    "BUILTIN_RUNTIME_SPECS",
    "CONTINUE",
    "ChildParser",
    "DONE",
    "ParseStep",
    "RuntimeAnnotatedModel",
    "annotate_card",
    "as_record",
    "builtin_runtime_spec",
    "claude_cli_bridge",
    "codex_cli_bridge",
    "drive_exchange",
    "error_text",
    "indusagi_cli_bridge",
    "make_indusagi_cli_bridge",
    "seed_from_model",
    "spec_from_model",
    "str_field",
    "with_runtime_endpoint",
]
