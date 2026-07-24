"""Settings manager — the two-tier reader/writer over the preference record.

Two files back the same :class:`~.contract.Preferences` shape:

- the **global** file, one per machine, living in the resolved workspace
  profile directory (``Workspace.settings_path`` — ``<profile_root>/settings.json``);
- the **project** file, one per checkout, living beside the working tree in
  the brand-named config directory (``<cwd>/.pindusagi/settings.json``).

A read layers the project tier over the global tier over
:data:`~.contract.DEFAULT_PREFERENCES`: a key set in the project file wins,
then the global file, then the built-in default — so a reader of
:meth:`PreferenceStore.get` always receives a concrete value. A write through
:meth:`PreferenceStore.set` lands in the **project** tier only; the global
file is left untouched, which keeps a per-checkout override from silently
leaking machine-wide.

Loading is tolerant: a missing file is the empty record, and a corrupt file
(bad JSON, or a JSON value that is not an object) degrades to the empty
record rather than raising, so one mangled file never blocks startup.

Construction is injectable. :meth:`PreferenceStore.from_workspace` resolves
the two paths from a :class:`~induscode.workspace.Workspace` and the working
directory; :meth:`PreferenceStore.at_paths` pins both paths directly, which
is what the tests drive against a temp dir so the real home is never read or
written.

Port notes (TS ``src/settings/manager.ts``)
-------------------------------------------
- The on-disk JSON keys are the TS camelCase spellings; tiers are held in
  memory under the canonical snake_case field names and translated through
  the contract's explicit alias maps on load and save.
- JSON ``null`` is treated as "key not present" (the closest analogue of the
  TS ``undefined`` hole), and clearing a staged override is done by setting
  it to ``None`` (TS: ``undefined``).
- Unknown JSON keys are preserved verbatim through a load → save round-trip
  (as the TS shallow-copy semantics did), but never surface through
  :meth:`PreferenceStore.get` / :meth:`PreferenceStore.snapshot`.
- JSON arrays are coerced to tuples on load so tier values compare equal to
  the tuple-valued defaults.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..workspace import BRAND, Workspace

from .contract import (
    DEFAULT_PREFERENCES,
    FIELD_TO_JSON_KEY,
    SETTING_KEYS,
    Preferences,
    canonical_key,
)

__all__ = [
    "PreferenceLocations",
    "PreferenceStore",
]


# ---------------------------------------------------------------------------
# Locations
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PreferenceLocations:
    """The resolved location of the two preference tiers.

    Both are absolute paths. Either file may be absent on disk — the store
    treats a missing file as the empty record. (The TS record's ``global`` /
    ``project`` member names gain a ``_path`` suffix because ``global`` is a
    Python keyword.)
    """

    # Machine-wide preference file (the global tier).
    global_path: Path
    # Per-checkout preference file (the project tier).
    project_path: Path


# ---------------------------------------------------------------------------
# Tolerant load / write
# ---------------------------------------------------------------------------


def _freeze(value: Any) -> Any:
    """Coerce a JSON array to a tuple so tier values match the tuple-valued
    defaults; everything else passes through unchanged."""
    if isinstance(value, list):
        return tuple(value)
    return value


def _load_tier(file_path: Path) -> dict[str, Any]:
    """Read one preference file, degrading to the empty record on any problem.

    A path that does not exist, a file that fails to parse as JSON, or a JSON
    value that is not an object all resolve to ``{}`` — never a raise. Known
    keys (camelCase or snake_case) are stored under their canonical
    snake_case field name; unknown keys are kept verbatim so a save does not
    strip them; ``null`` values are dropped (a null is "key not present").
    """
    try:
        raw = file_path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    tier: dict[str, Any] = {}
    for key, value in parsed.items():
        if value is None:
            continue
        try:
            tier[canonical_key(key)] = _freeze(value)
        except KeyError:
            tier[key] = _freeze(value)
    return tier


def _write_tier(file_path: Path, tier: dict[str, Any]) -> None:
    """Write one preference tier as pretty JSON (camelCase keys), creating
    the parent directory if needed. Pure side effect; the caller owns the
    in-memory tier."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {FIELD_TO_JSON_KEY.get(key, key): value for key, value in tier.items()}
    file_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Two-tier store
# ---------------------------------------------------------------------------


class PreferenceStore:
    """Two-tier preference store: project-over-global-over-default on read,
    and a project-tier write on save.

    Construct via :meth:`from_workspace` (resolve from the workspace + cwd)
    or :meth:`at_paths` (pin both files explicitly, as the tests do).
    Internally the two tiers are held in memory and refreshed from disk on
    construction and on :meth:`reload`; :meth:`set` stages a change into the
    in-memory project tier and :meth:`save` flushes it.
    """

    def __init__(self, locations: PreferenceLocations) -> None:
        self._locations = locations
        self._global_tier = _load_tier(locations.global_path)
        self._project_tier = _load_tier(locations.project_path)

    @classmethod
    def at_paths(
        cls,
        global_path: str | os.PathLike[str],
        project_path: str | os.PathLike[str],
    ) -> PreferenceStore:
        """Build a store whose two tiers are pinned to explicit paths.

        The direct seam used by tests: point both files at a temp dir and the
        real home is never touched. Neither file needs to exist yet.
        """
        return cls(
            PreferenceLocations(
                global_path=Path(global_path),
                project_path=Path(project_path),
            )
        )

    @classmethod
    def from_workspace(
        cls,
        workspace: Workspace,
        cwd: str | os.PathLike[str] | None = None,
    ) -> PreferenceStore:
        """Build a store from a resolved workspace (global tier) and a
        working directory (project tier).

        The global file is ``workspace.settings_path``; the project file is
        ``<cwd>/<brand profile dir>/settings.json`` (``.pindusagi``), so a
        checkout carries its own overrides next to its source. ``cwd``
        defaults to the process working directory.
        """
        base = Path(cwd) if cwd is not None else Path.cwd()
        return cls(
            PreferenceLocations(
                global_path=workspace.settings_path,
                project_path=base / BRAND.profile_dir_name / "settings.json",
            )
        )

    def paths(self) -> PreferenceLocations:
        """The two resolved file locations this store reads and writes."""
        return self._locations

    def reload(self) -> None:
        """Re-read both tiers from disk, discarding any unsaved staged change."""
        self._global_tier = _load_tier(self._locations.global_path)
        self._project_tier = _load_tier(self._locations.project_path)

    def get(self, key: str) -> Any:
        """Read one preference, resolved across the tiers.

        Precedence is project → global → :data:`DEFAULT_PREFERENCES`: the
        first tier that defines the key wins. ``key`` may be the snake_case
        field name or the camelCase JSON spelling; an unknown key raises
        :class:`KeyError`. The result is always a concrete value, so callers
        never branch on ``None``.
        """
        field = canonical_key(key)
        if field in self._project_tier:
            return self._project_tier[field]
        if field in self._global_tier:
            return self._global_tier[field]
        return getattr(DEFAULT_PREFERENCES, field)

    def set(self, key: str, value: Any) -> None:
        """Stage a preference into the in-memory **project** tier.

        Does not write to disk on its own — call :meth:`save` to persist.
        Setting a key to ``None`` clears the project-tier override for it,
        letting the value fall back to the global tier or the default on the
        next read (the TS ``undefined``-clears semantics).
        """
        field = canonical_key(key)
        if value is None:
            self._project_tier.pop(field, None)
            return
        self._project_tier[field] = _freeze(value)

    def snapshot(self) -> Preferences:
        """The fully-resolved snapshot: defaults under global under project."""
        merged: dict[str, Any] = {
            field: getattr(DEFAULT_PREFERENCES, field) for field in SETTING_KEYS
        }
        for tier in (self._global_tier, self._project_tier):
            for field in SETTING_KEYS:
                if field in tier:
                    merged[field] = tier[field]
        return Preferences(**merged)

    def project_overrides(self) -> dict[str, Any]:
        """The raw in-memory project tier (the keys a checkout overrides),
        as a copy keyed by canonical field name."""
        return dict(self._project_tier)

    def global_defaults(self) -> dict[str, Any]:
        """The raw in-memory global tier (machine-wide keys), as a copy
        keyed by canonical field name."""
        return dict(self._global_tier)

    def save(self) -> None:
        """Persist the staged in-memory **project** tier to its file.

        Writes the project tier only; the global file is never rewritten
        here, so a per-checkout :meth:`set` cannot mutate machine-wide
        preferences. Creates the containing directory if it is missing.
        """
        _write_tier(self._locations.project_path, self._project_tier)
