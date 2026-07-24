"""Workspace — product identity (:data:`BRAND`, :data:`VERSION`) and the
resolved on-disk layout (:class:`Workspace` via :func:`create_workspace`).

Port of the TS ``src/workspace`` barrel (``runtime-detect.ts`` dropped; see
the :mod:`~induscode.workspace.locator` module docstring for why).
"""

from .brand import BRAND, Brand, VERSION
from .locator import (
    DIRECTORY_KEYS,
    ENV_FRAMEWORK_HOME,
    LAYOUT,
    Workspace,
    WorkspaceOverrides,
    create_workspace,
    ensure_dirs,
)

__all__ = [
    "BRAND",
    "Brand",
    "DIRECTORY_KEYS",
    "ENV_FRAMEWORK_HOME",
    "LAYOUT",
    "VERSION",
    "Workspace",
    "WorkspaceOverrides",
    "create_workspace",
    "ensure_dirs",
]
