"""Brand record — the single source of truth for every identity literal.

One frozen :class:`Brand` value. Nothing else in the app hard-codes the
product name, the bin names, the env-var namespace, or the share-viewer
origin. A rebrand edits this record and nothing else.

Port note (TS ``src/workspace/brand.ts``)
-----------------------------------------
The TS record carried ``profileDirName: ".indusagi"`` plus a nested
``stateDirName: "agent"`` (profile root ``~/.indusagi/agent``). The Python
build owns the flat ``~/.pindusagi`` root shared with the ``indusagi``
framework — there is no ``agent/`` nesting because nothing else shares the
directory — so ``state_dir_name`` is dropped and :attr:`Brand.profile_dir_name`
is composed from the framework's own brand record
(:data:`indusagi.shell_app.locate.BRAND`) so the two can never drift.

The bin names are the locked Python renames (``pindus``/``induscode``; npm
owns ``indus``/``indusagi``). The env-var names and the share-viewer fields
are kept verbatim from TS.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import metadata as _metadata
from typing import Final

from indusagi.shell_app.locate import BRAND as _FRAMEWORK_BRAND

__all__ = ["BRAND", "Brand", "VERSION"]


@dataclass(frozen=True, slots=True)
class Brand:
    """The shape of the brand record.

    Field names are the mechanical snake_case renames of the TS ``Brand``
    contract (``boot/contract.ts``); values are the induscode identity.
    """

    # The product's machine name — printed by `--version`, stamped on traces.
    name: str
    # The product's display label, used in banners and prose.
    label: str
    # The dot-directory carved under the user's home for all per-user state
    # (e.g. ".pindusagi"). Composed from the framework brand; the Python build
    # shares the framework's flat root (no TS-style "agent/" nesting).
    profile_dir_name: str
    # The console-script names users invoke (primary first).
    bin_names: tuple[str, ...]
    # The namespace prefix on every environment variable the app reads.
    env_prefix: str
    # Env var that relocates the entire agent profile directory.
    env_profile_dir: str
    # Env var that enables verbose diagnostics.
    env_debug: str
    # Env var that overrides the share-viewer origin.
    env_share_viewer: str
    # Default origin shared transcripts are viewed at.
    share_viewer_url: str


#: The concrete induscode identity. Frozen so the record cannot be mutated by
#: any consumer; a drift from the contract is a construction error here rather
#: than a runtime surprise downstream.
BRAND: Final[Brand] = Brand(
    name="induscode",
    label="induscode",
    profile_dir_name=_FRAMEWORK_BRAND.profile_dir_name,  # ".pindusagi"
    bin_names=("pindus", "induscode"),
    env_prefix="INDUSAGI",
    env_profile_dir="INDUSAGI_CODING_AGENT_DIR",
    env_debug="INDUSAGI_DEBUG",
    env_share_viewer="INDUSAGI_SHARE_VIEWER_URL",
    share_viewer_url="https://buildwithindusagi.ai/session/",
)


def _detect_version() -> str:
    """Resolve the product version from the installed package metadata.

    Single-sourced from ``pyproject.toml`` via :mod:`importlib.metadata` —
    the TS build duplicated the version as a literal (``VERSION = "0.1.62"``
    in ``brand.ts`` next to ``package.json``); the port fixes that. The
    fallback only fires when the package is imported without being installed
    (e.g. straight off a source checkout's ``sys.path``).
    """
    try:
        return _metadata.version("induscode")
    except _metadata.PackageNotFoundError:  # pragma: no cover - dev checkout only
        return "0.1.0.dev0"


#: The product version — printed by `--version` and shown on the startup
#: banner. (TS lineage: indusagi-coding-agent v0.1.62.)
VERSION: Final[str] = _detect_version()
