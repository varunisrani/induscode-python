"""Upgrade registry — the ordered, idempotent catalog of one-time profile
migrations.

Port of TS ``src/boot/upgrade/upgrades.ts``, under the port plan's locked
migration decision: the Python build's profile root (``~/.pindusagi``)
**starts empty** — no TS-era legacy layout (``oauth.json`` + embedded
``apiKeys``, loose ``*.jsonl`` transcripts, a ``tools/`` binary dir, a
``commands/`` template dir) can ever exist under it. The migration
*mechanism* is therefore kept fully exercisable (registry → marker-file
driver → idempotence pinned by the boot tests), while the four TS steps are
registered as **documented no-ops**:

- their :attr:`Upgrade.id` strings are preserved **verbatim** so the ids stay
  reserved — a future step can never accidentally reuse one with different
  semantics, and a marker file written by this build remains meaningful;
- their bodies perform no filesystem work (each detects "nothing legacy can
  exist here" by construction and returns).

Idempotence contract (every step must honor it, no-op or not):

- Detect "already done" cheaply and return early without side effects.
- Treat a *missing* source (the thing being migrated from) as success.
- Never destroy data.

Append new (real) steps to the end of :data:`UPGRADES` — never reorder or
rename existing ids, as that would re-run already-applied migrations.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from induscode.workspace import Workspace

__all__ = [
    "UPGRADES",
    "Upgrade",
    "fold_credentials",
    "relocate_binaries",
    "rename_prompt_dir",
    "reshelve_transcripts",
]


# ---------------------------------------------------------------------------
# The Upgrade shape
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Upgrade:
    """One ordered, idempotent profile-layout upgrade.

    An upgrade is pure data plus one async effect. The registry order is the
    apply order; :attr:`id` is the durable key recorded in the marker file
    once :attr:`apply` completes, so it must be stable across releases
    (renaming an id re-runs the step). :attr:`apply` must be safe to invoke
    against a profile in any state — fresh, partially-migrated, or
    fully-migrated.
    """

    #: Durable identifier recorded once this step has run. Never rename.
    id: str
    #: One-line human summary for logs and verbose output.
    describe: str
    #: Perform the upgrade against the resolved workspace (idempotent).
    apply: Callable[[Workspace], Awaitable[None]]


# ---------------------------------------------------------------------------
# The four TS migrations, registered as documented no-ops
# ---------------------------------------------------------------------------


async def _noop(ws: Workspace) -> None:
    """The shared no-op body: the legacy source this step migrated from
    belongs to the TS-era ``~/.indusagi/agent`` layout and cannot exist under
    the fresh ``~/.pindusagi`` root, so there is nothing to detect and
    nothing to move. (Idempotent by construction.)"""
    del ws


#: TS step 1 — folded a legacy split credential layout (a standalone
#: ``oauth.json`` plus an ``apiKeys`` block embedded in ``settings.json``)
#: into the single consolidated 0600 ``auth.json``. No-op here: the Python
#: profile root never carried the split layout; the disk vault
#: (:mod:`induscode.boot.auth_vault`) writes the consolidated shape from day
#: one.
fold_credentials = Upgrade(
    id="fold-credentials-into-secure-auth-file",
    describe="Consolidate legacy oauth.json + settings.apiKeys into a 0600 auth.json (no-op on the fresh root)",
    apply=_noop,
)

#: TS step 2 — relocated loose ``*.jsonl`` transcripts written directly under
#: the profile root into the per-cwd ``sessions/`` tree. No-op here: the
#: conductor's filesystem backend has always written ``.ndjson`` transcripts
#: under the cwd-scoped sessions directory.
reshelve_transcripts = Upgrade(
    id="reshelve-loose-transcripts-into-sessions-dir",
    describe="Move loose session .jsonl files under the profile root into sessions/<cwd>/ (no-op on the fresh root)",
    apply=_noop,
)

#: TS step 3 — moved the managed ``fd`` / ``rg`` helper binaries from the
#: legacy ``tools/`` directory into ``bin/``. No-op here: the Python layout
#: provisions helpers under ``bin/`` directly (``tools_dir`` == ``bin_dir``).
relocate_binaries = Upgrade(
    id="relocate-managed-helper-binaries-to-bin",
    describe="Move managed fd/rg helper binaries from the legacy tools/ dir into bin/ (no-op on the fresh root)",
    apply=_noop,
)

#: TS step 4 — renamed the legacy ``commands/`` template directory to
#: ``prompts/``. No-op here: the Python layout creates ``prompts/`` directly.
rename_prompt_dir = Upgrade(
    id="rename-legacy-commands-dir-to-prompts",
    describe="Rename the legacy commands/ template directory to prompts/ (no-op on the fresh root)",
    apply=_noop,
)


# ---------------------------------------------------------------------------
# The ordered registry
# ---------------------------------------------------------------------------

#: The ordered list of upgrades. Apply order is array order; ids are the
#: durable marker keys. Append new steps to the end — never reorder or rename
#: existing ids.
UPGRADES: tuple[Upgrade, ...] = (
    fold_credentials,
    reshelve_transcripts,
    relocate_binaries,
    rename_prompt_dir,
)
