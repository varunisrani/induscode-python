"""Addon discovery — scanning a workspace for addon entry modules.

Where ``loader.py`` answers "how do I load *this* path", this module answers
"*which* paths are there to load". It walks the per-workspace
:data:`ADDONS_DIR` (``.indus/addons`` — the dirname is kept verbatim from the
TS lineage) one level deep and yields the absolute entry-module paths a
:class:`ModuleLoader` will resolve.

Python addon convention (locked, plan §3) — two candidate shapes are
recognised inside that directory:

1. **A bare module file** — ``something.py`` sitting directly in the addons
   directory *is* its own entry.
2. **A package directory** — a subdirectory holding an ``__init__.py``; that
   ``__init__.py`` is the entry. (The TS ``package.json`` ``indusAddon``
   pointer and ``index.*`` probing collapse to this one Python-native rule.)

Discovery is filesystem-only and never imports a module: it produces *paths*,
leaving the actual import to the loader. Hidden entries (dot-files and
dot-directories) are skipped so editor and VCS detritus is never treated as
an addon (``__pycache__`` directories fall out naturally — they hold no
``__init__.py``). The scan is resilient: a missing addons directory yields an
empty list rather than an error, and an unreadable entry is silently skipped.

Two entry points are exposed:

- :func:`discover_addons` — the low-level "scan one directory, return paths".
- :func:`discover_sources` — folds an :class:`AddonDiscovery` config
  (workspace + explicit paths) into a deduplicated, id-stamped
  :class:`AddonSource` list the host feeds to the loader.
"""

from __future__ import annotations

import os
from typing import Literal

from .contract import ADDONS_DIR, AddonDiscovery, AddonId, AddonSource, addon_id

__all__ = [
    "ENTRY_EXTENSIONS",
    "PACKAGE_ENTRY",
    "discover_addons",
    "discover_sources",
]


# ---------------------------------------------------------------------------
# Recognised module shapes
# ---------------------------------------------------------------------------

#: File extensions a loadable addon entry can carry. The TS list spanned the
#: jiti-transpilable set (.ts/.tsx/.mts/.cts/.js/.mjs/.cjs); Python addons are
#: plain source modules, so the set collapses to ``.py`` — kept data-sourced
#: so widening it stays a one-line edit.
ENTRY_EXTENSIONS: tuple[str, ...] = (".py",)

#: The conventional entry file a package directory must hold to be an addon.
#: Replaces the TS ``package.json`` ``indusAddon`` pointer + ``index.*``
#: probing with the one Python-native marker.
PACKAGE_ENTRY = "__init__.py"


def _is_hidden(name: str) -> bool:
    """Whether ``name`` is a hidden entry (begins with a dot) that discovery
    skips."""
    return name.startswith(".")


def _has_entry_extension(name: str) -> bool:
    """Whether ``name`` carries one of the recognised :data:`ENTRY_EXTENSIONS`."""
    return os.path.splitext(name)[1].lower() in ENTRY_EXTENSIONS


# ---------------------------------------------------------------------------
# Filesystem probes (total — never raise)
# ---------------------------------------------------------------------------


def _entry_kind(path: str) -> Literal["file", "directory"] | None:
    """The kind of a filesystem entry, or ``None`` when it cannot be stat'd.

    Wraps the stat probes so a transient/permission error during a scan
    degrades to "skip this entry" instead of aborting the whole discovery
    pass.
    """
    try:
        if os.path.isdir(path):
            return "directory"
        if os.path.isfile(path):
            return "file"
    except OSError:
        return None
    return None


def _list_names(dir: str) -> list[str]:
    """The names directly inside ``dir``, or an empty list when ``dir`` is
    absent or unreadable. Total so a missing addons directory is a no-op, not
    a failure."""
    try:
        return os.listdir(dir)
    except OSError:
        return []


# ---------------------------------------------------------------------------
# Per-candidate resolution
# ---------------------------------------------------------------------------


def _resolve_package_entry(package_dir: str) -> str | None:
    """Resolve a package directory's entry module to an absolute path.

    A directory is an addon package exactly when it holds a
    :data:`PACKAGE_ENTRY` (``__init__.py``). Returns ``None`` otherwise.

    :param package_dir: the candidate package directory
    """
    candidate = os.path.join(package_dir, PACKAGE_ENTRY)
    return candidate if _entry_kind(candidate) == "file" else None


def _resolve_top_level_entry(dir: str, name: str) -> str | None:
    """Resolve a single top-level entry of the addons directory to its addon
    entry path, or ``None`` when it is not a recognised addon shape.

    - a non-hidden file with a recognised extension is its own entry;
    - a non-hidden directory resolves through :func:`_resolve_package_entry`.

    :param dir: the addons directory being scanned
    :param name: a top-level entry name within it
    """
    if _is_hidden(name):
        return None
    path = os.path.join(dir, name)
    kind = _entry_kind(path)
    if kind == "file":
        return path if _has_entry_extension(name) else None
    if kind == "directory":
        return _resolve_package_entry(path)
    return None


# ---------------------------------------------------------------------------
# Public discovery
# ---------------------------------------------------------------------------


def discover_addons(dir: str) -> list[str]:
    """Scan one addons directory and return the absolute entry-module paths it
    holds.

    Walks ``dir`` a single level deep, resolving each non-hidden child through
    :func:`_resolve_top_level_entry`. The result is sorted by path for a
    stable, deterministic load order, and is empty when ``dir`` is missing or
    holds no recognised addon. This is the low-level primitive;
    :func:`discover_sources` layers the config (workspace + explicit paths)
    and id-stamping on top.

    :param dir: absolute path to an addons directory (typically
        ``<workspace>/.indus/addons``)
    """
    entries: list[str] = []
    for name in _list_names(dir):
        entry = _resolve_top_level_entry(dir, name)
        if entry is not None:
            entries.append(entry)
    return sorted(entries)


def _derive_addon_id(entry_path: str) -> AddonId:
    """Derive a stable :data:`AddonId` for a discovered entry path.

    Uses the entry's enclosing folder name when the file is the conventional
    package entry (so ``<ws>/.indus/addons/foo/__init__.py`` is identified as
    ``foo``), otherwise the file's own base name without extension. The full
    path is the ultimate uniqueness guarantee; this id is the human-facing
    label used in diagnostics.

    :param entry_path: the absolute entry-module path
    """
    file = os.path.basename(entry_path)
    stem = os.path.splitext(file)[0]
    if file == PACKAGE_ENTRY or stem == "__init__":
        label = os.path.basename(os.path.dirname(entry_path))
    else:
        label = stem
    return addon_id(label if len(label) > 0 else entry_path)


def _addons_dir_for(workspace: str, dir: str | None = None) -> str:
    """The default addons directory for a workspace, joined from
    :data:`ADDONS_DIR`.

    :param workspace: absolute workspace root
    :param dir: directory relative to the workspace; defaults to :data:`ADDONS_DIR`
    """
    return os.path.abspath(os.path.join(workspace, dir if dir is not None else ADDONS_DIR))


def discover_sources(discovery: AddonDiscovery) -> list[AddonSource]:
    """Fold an :class:`AddonDiscovery` config into the ordered, deduplicated
    list of :class:`AddonSource` entries the host hands to the loader.

    Concatenates, in this order: the entries discovered under the workspace's
    addons directory (when a ``workspace`` is given), then any
    :attr:`AddonDiscovery.explicit_paths` (resolved to absolute paths;
    already-absolute paths pass through verbatim, exactly as in TS — they are
    the fake-loader table keys in tests). Duplicate paths are collapsed — the
    first occurrence wins — and each surviving path is stamped with a derived
    :data:`AddonId`. Discovery touches the filesystem only to enumerate; it
    never imports a module.

    :param discovery: the discovery configuration (workspace, dir, explicit paths)
    """
    paths: list[str] = []

    if discovery.workspace is not None:
        paths.extend(discover_addons(_addons_dir_for(discovery.workspace, discovery.dir)))

    for explicit in discovery.explicit_paths or ():
        paths.append(explicit if os.path.isabs(explicit) else os.path.abspath(explicit))

    seen: set[str] = set()
    sources: list[AddonSource] = []
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        sources.append(AddonSource(id=_derive_addon_id(path), path=path))
    return sources
