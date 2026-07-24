"""Invocation subsystem — public barrel.

Bundles the command-line behavior modules that all read the single
declarative :data:`~.flags.FLAG_SPECS` table:

- :func:`~.read.read_invocation` — the generic, table-driven argv parser that
  folds a sliced argument vector into a typed
  :class:`~induscode.launch.contract.Invocation`;
- :func:`~.usage.render_usage` — the ``--help`` banner generated from that
  same table, so help and parsing share one source of truth;
- :func:`~.attachments.gather_attachments` — the ``@file`` expander that
  resolves references through the inlined path resolver into inlined prose
  plus base64 media, raising a typed
  :class:`~.attachments.AttachmentError` on failure.

Consumers import the invocation surface from ``induscode.launch.invocation``
rather than reaching into the individual modules.
"""

from __future__ import annotations

from .attachments import AttachmentError, AttachmentErrorKind, gather_attachments
from .flags import FLAG_GROUPS, FLAG_SPECS, FlagGroup, FlagGroupEntry, GroupedFlagSpec
from .read import read_file_references, read_invocation
from .usage import render_usage

__all__ = [
    "AttachmentError",
    "AttachmentErrorKind",
    "FLAG_GROUPS",
    "FLAG_SPECS",
    "FlagGroup",
    "FlagGroupEntry",
    "GroupedFlagSpec",
    "gather_attachments",
    "read_file_references",
    "read_invocation",
    "render_usage",
]
