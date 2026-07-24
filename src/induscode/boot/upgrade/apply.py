"""Upgrade driver — folds the ordered :data:`~.upgrades.UPGRADES` registry
over a :class:`~induscode.workspace.Workspace`, exactly once per step.

Port of TS ``src/boot/upgrade/apply.ts``. The driver is the only place that
knows about the *marker file*: a small JSON record under the profile
directory listing the ids of upgrades that have already run
(``.upgrade-state.json`` with the ``{"appliedIds": [...]}`` shape — kept
byte-compatible with the TS app since this app owns the file). Each registry
step is skipped if its id is present in the marker; otherwise it is applied
and, on success, its id is appended and the marker is persisted. A step that
raises is *not* recorded (so it is retried next launch) and is reported as a
warning rather than aborting the remaining steps — one bad migration must
never wedge startup.

The result is purely informational: :attr:`UpgradeReport.applied` lists ids
run *this* invocation (empty on an already-current profile), and
:attr:`UpgradeReport.warnings` carries human-readable notes for any step that
failed. Callers typically log both and continue.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from induscode.workspace import Workspace

from .upgrades import UPGRADES

__all__ = [
    "UpgradeReport",
    "apply_upgrades",
]

#: Basename of the marker file recording which upgrade ids have been applied.
_MARKER_FILENAME: Final[str] = ".upgrade-state.json"


@dataclass(frozen=True, slots=True)
class UpgradeReport:
    """The outcome of an :func:`apply_upgrades` pass.

    - ``applied``  — ids of upgrades that ran successfully *this* invocation,
      in apply order. Empty when the profile was already current.
    - ``warnings`` — one entry per step that raised, naming the step and its
      error. Non-fatal: applying continues past a failed step.
    """

    #: Ids successfully applied during this call, in order.
    applied: list[str]
    #: Human-readable notes for steps that failed (non-fatal).
    warnings: list[str]


def _marker_path(ws: Workspace) -> Path:
    """Absolute path of the marker file inside the profile directory."""
    return Path(ws.profile_dir) / _MARKER_FILENAME


def _read_applied_ids(ws: Workspace) -> set[str]:
    """Read the set of already-applied ids from the marker file. A missing,
    unreadable, or malformed marker is treated as "nothing applied yet" so a
    corrupted marker degrades to re-attempting (idempotent) steps rather than
    crashing."""
    try:
        parsed = json.loads(_marker_path(ws).read_text(encoding="utf-8"))
        ids = parsed.get("appliedIds") if isinstance(parsed, dict) else None
        if not isinstance(ids, list):
            return set()
        return {item for item in ids if isinstance(item, str)}
    except Exception:
        return set()


def _write_applied_ids(ws: Workspace, applied_ids: set[str]) -> None:
    """Persist the marker file with the given applied ids, creating parents
    if needed. Order is the registry order for the ids present, so the file
    reads as the apply history."""
    ordered = [step.id for step in UPGRADES if step.id in applied_ids]
    # Carry through any ids the registry no longer knows (forward compat).
    ordered.extend(sorted(applied_ids - set(ordered)))
    state = {"appliedIds": ordered}
    path = _marker_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{json.dumps(state, indent=2)}\n", encoding="utf-8")


def _describe_error(error: BaseException) -> str:
    """Render a raised value as a single-line message for a warning."""
    text = str(error)
    return text if text else type(error).__name__


async def apply_upgrades(ws: Workspace) -> UpgradeReport:
    """Apply every not-yet-applied upgrade in :data:`UPGRADES`, in registry
    order, recording each success in the marker file so it never runs again.

    Steps already named in the marker are skipped. A step that raises is
    recorded as a warning, left unmarked (so it is retried on a later
    launch), and does not block the remaining steps. The marker is rewritten
    after each success, so a crash mid-pass still preserves the progress made
    so far.

    :param ws: the resolved, absolute on-disk layout to upgrade
    :returns: the ids applied this pass and any non-fatal warnings
    """
    already_applied = _read_applied_ids(ws)
    applied: list[str] = []
    warnings: list[str] = []

    for upgrade in UPGRADES:
        if upgrade.id in already_applied:
            continue
        try:
            await upgrade.apply(ws)
            already_applied.add(upgrade.id)
            applied.append(upgrade.id)
            # Persist after each success so partial progress survives a crash.
            _write_applied_ids(ws, already_applied)
        except Exception as error:  # noqa: BLE001 — reported, never fatal
            warnings.append(f'upgrade "{upgrade.id}" failed: {_describe_error(error)}')

    return UpgradeReport(applied=applied, warnings=warnings)
