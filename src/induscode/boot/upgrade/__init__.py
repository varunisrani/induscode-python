"""Upgrade subsystem — public barrel (port of TS ``src/boot/upgrade``).

Surfaces the ordered, idempotent profile-upgrade registry and its driver.
Boot consumers import :func:`apply_upgrades` to run pending one-time
migrations and the :data:`UPGRADES` registry / :class:`Upgrade` shape for
inspection and testing. The marker-file bookkeeping is an internal detail of
the driver and is not re-exported.

Port note: the TS barrel also exported ``projectTranscriptDirName`` (the
per-cwd transcript-dir encoder step 2 used). The Python steps are documented
no-ops on the fresh ``~/.pindusagi`` root (see :mod:`.upgrades`), so the
encoder has no consumer and is not ported.
"""

from __future__ import annotations

from .apply import UpgradeReport, apply_upgrades
from .upgrades import (
    UPGRADES,
    Upgrade,
    fold_credentials,
    relocate_binaries,
    rename_prompt_dir,
    reshelve_transcripts,
)

__all__ = [
    "UPGRADES",
    "Upgrade",
    "UpgradeReport",
    "apply_upgrades",
    "fold_credentials",
    "relocate_binaries",
    "rename_prompt_dir",
    "reshelve_transcripts",
]
