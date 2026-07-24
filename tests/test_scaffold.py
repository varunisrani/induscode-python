"""M0 scaffold gate: version single-sourcing, BRAND identity, workspace path
resolution, and LAYOUT completeness against the TS ground truth.

Every workspace resolution test runs inside a tmp_path sandbox (explicit
``home``/``cwd``/``env`` overrides, or monkeypatched process env plus an
overridden home) — the real home directory is never read or written.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import fields
from importlib import metadata

import pytest

import induscode
from induscode.workspace import (
    BRAND,
    DIRECTORY_KEYS,
    ENV_FRAMEWORK_HOME,
    LAYOUT,
    VERSION,
    Workspace,
    WorkspaceOverrides,
    create_workspace,
    ensure_dirs,
)

# ---------------------------------------------------------------------------
# Version
# ---------------------------------------------------------------------------


def test_version_is_exposed_and_single_sourced() -> None:
    assert induscode.__version__ == VERSION
    assert induscode.VERSION == VERSION
    # Installed metadata is the single source (pyproject.toml) — no hardcoded
    # literal here, so version bumps never need a test edit.
    assert VERSION == metadata.version("induscode")
    # Sanity: a real dotted PEP 440-ish release string (e.g. "0.1.1").
    assert VERSION and VERSION[0].isdigit() and "." in VERSION


# ---------------------------------------------------------------------------
# BRAND
# ---------------------------------------------------------------------------


def test_brand_values() -> None:
    assert BRAND.name == "induscode"
    assert BRAND.label == "induscode"
    assert BRAND.profile_dir_name == ".pindusagi"  # locked rename of TS .indusagi/agent
    assert BRAND.bin_names == ("pindus", "induscode")
    assert BRAND.env_prefix == "INDUSAGI"
    assert BRAND.env_profile_dir == "INDUSAGI_CODING_AGENT_DIR"
    assert BRAND.env_debug == "INDUSAGI_DEBUG"
    # Share-viewer fields verbatim from TS brand.ts.
    assert BRAND.env_share_viewer == "INDUSAGI_SHARE_VIEWER_URL"
    assert BRAND.share_viewer_url == "https://buildwithindusagi.ai/session/"


def test_brand_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        BRAND.name = "other"  # type: ignore[misc]


def test_framework_home_env_name_composed_from_framework() -> None:
    assert ENV_FRAMEWORK_HOME == "INDUSAGI_HOME"


# ---------------------------------------------------------------------------
# Workspace resolution (sandboxed)
# ---------------------------------------------------------------------------


def test_profile_root_from_agent_dir_override(tmp_path) -> None:
    state = tmp_path / "agent-state"
    ws = create_workspace(
        WorkspaceOverrides(
            home=tmp_path / "home",
            cwd=tmp_path,
            env={"INDUSAGI_CODING_AGENT_DIR": str(state)},
        )
    )
    assert ws.profile_dir == state
    assert ws.settings_path == state / "settings.json"
    assert ws.auth_path == state / "auth.json"
    assert ws.sessions_dir == state / "sessions"


def test_agent_dir_override_expands_tilde_against_injected_home(tmp_path) -> None:
    home = tmp_path / "home"
    ws = create_workspace(
        WorkspaceOverrides(
            home=home, cwd=tmp_path, env={"INDUSAGI_CODING_AGENT_DIR": "~/state"}
        )
    )
    assert ws.profile_dir == home / "state"

    bare = create_workspace(
        WorkspaceOverrides(home=home, cwd=tmp_path, env={"INDUSAGI_CODING_AGENT_DIR": "~"})
    )
    assert bare.profile_dir == home


def test_agent_dir_override_resolves_relative_against_cwd(tmp_path) -> None:
    ws = create_workspace(
        WorkspaceOverrides(
            home=tmp_path / "home",
            cwd=tmp_path / "project",
            env={"INDUSAGI_CODING_AGENT_DIR": "rel/state"},
        )
    )
    assert ws.profile_dir == tmp_path / "project" / "rel" / "state"


def test_profile_root_from_framework_home(tmp_path) -> None:
    fw_home = tmp_path / "fw-state"
    ws = create_workspace(
        WorkspaceOverrides(
            home=tmp_path / "home", cwd=tmp_path, env={"INDUSAGI_HOME": str(fw_home)}
        )
    )
    # Framework env-registry semantics: the value IS the profile dir (flat).
    assert ws.profile_dir == fw_home


def test_agent_dir_override_beats_framework_home(tmp_path) -> None:
    agent = tmp_path / "agent-state"
    ws = create_workspace(
        WorkspaceOverrides(
            home=tmp_path / "home",
            cwd=tmp_path,
            env={
                "INDUSAGI_CODING_AGENT_DIR": str(agent),
                "INDUSAGI_HOME": str(tmp_path / "fw-state"),
            },
        )
    )
    assert ws.profile_dir == agent


def test_blank_overrides_fall_through_to_default(tmp_path) -> None:
    home = tmp_path / "home"
    ws = create_workspace(
        WorkspaceOverrides(
            home=home,
            cwd=tmp_path,
            env={"INDUSAGI_CODING_AGENT_DIR": "   ", "INDUSAGI_HOME": ""},
        )
    )
    assert ws.profile_dir == home / ".pindusagi"


def test_default_profile_root_is_flat_pindusagi(tmp_path) -> None:
    home = tmp_path / "home"
    ws = create_workspace(WorkspaceOverrides(home=home, cwd=tmp_path, env={}))
    # Flat ~/.pindusagi — the TS ~/.indusagi/agent nesting is dropped (locked).
    assert ws.profile_dir == home / ".pindusagi"
    assert ws.models_path == home / ".pindusagi" / "models.json"
    assert ws.debug_log_path == home / ".pindusagi" / "debug.log"


def test_live_env_path_honors_monkeypatched_vars(tmp_path, monkeypatch) -> None:
    """env=None reads the live process environment (monkeypatched here)."""
    agent = tmp_path / "patched-state"
    monkeypatch.setenv("INDUSAGI_CODING_AGENT_DIR", str(agent))
    monkeypatch.setenv("INDUSAGI_HOME", str(tmp_path / "fw-state"))
    ws = create_workspace(WorkspaceOverrides(home=tmp_path / "home", cwd=tmp_path))
    assert ws.profile_dir == agent

    monkeypatch.delenv("INDUSAGI_CODING_AGENT_DIR")
    ws = create_workspace(WorkspaceOverrides(home=tmp_path / "home", cwd=tmp_path))
    assert ws.profile_dir == tmp_path / "fw-state"

    monkeypatch.delenv("INDUSAGI_HOME")
    ws = create_workspace(WorkspaceOverrides(home=tmp_path / "home", cwd=tmp_path))
    assert ws.profile_dir == tmp_path / "home" / ".pindusagi"


def test_bin_dir_aliases_tools_dir(tmp_path) -> None:
    ws = create_workspace(WorkspaceOverrides(home=tmp_path, cwd=tmp_path, env={}))
    assert ws.bin_dir == ws.tools_dir == ws.profile_dir / "bin"


# ---------------------------------------------------------------------------
# ensure_dirs
# ---------------------------------------------------------------------------


def test_ensure_dirs_is_idempotent_and_creates_only_directories(tmp_path) -> None:
    ws = create_workspace(WorkspaceOverrides(home=tmp_path, cwd=tmp_path, env={}))
    assert ensure_dirs(ws) is ws
    assert ensure_dirs(ws) is ws  # second pass must not raise
    for key in DIRECTORY_KEYS:
        assert getattr(ws, key).is_dir(), key
    # Files are never created — only their containing directories.
    assert not ws.settings_path.exists()
    assert not ws.auth_path.exists()
    assert not ws.memory_db_path.exists()


# ---------------------------------------------------------------------------
# LAYOUT completeness vs the TS ground truth
# ---------------------------------------------------------------------------

# The 15 LAYOUT keys of indus-code-rebuild/src/workspace/locator.ts, verbatim.
TS_LAYOUT_KEYS = [
    "profileDir",
    "settingsPath",
    "authPath",
    "sessionsDir",
    "modelsPath",
    "toolsDir",
    "binDir",
    "promptsDir",
    "themesDir",
    "exportTemplateDir",
    "debugLogPath",
    "mcpConfigPath",
    "memoryConfigPath",
    "composioConfigPath",
    "memoryDbPath",
]


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def test_layout_keys_match_ts_layout() -> None:
    expected = {_snake(key) for key in TS_LAYOUT_KEYS}
    assert set(LAYOUT) == expected
    assert len(LAYOUT) == 15


def test_layout_keys_match_workspace_fields() -> None:
    assert set(LAYOUT) == {field.name for field in fields(Workspace)}


def test_directory_keys_subset_of_layout() -> None:
    assert set(DIRECTORY_KEYS) <= set(LAYOUT)
    assert len(DIRECTORY_KEYS) == 7  # the 7 TS DIRECTORY_KEYS


def test_layout_basenames_verbatim_from_ts(tmp_path) -> None:
    ws = create_workspace(WorkspaceOverrides(home=tmp_path, cwd=tmp_path, env={}))
    root = ws.profile_dir
    assert ws.settings_path == root / "settings.json"
    assert ws.auth_path == root / "auth.json"
    assert ws.sessions_dir == root / "sessions"
    assert ws.models_path == root / "models.json"
    assert ws.prompts_dir == root / "prompts"
    assert ws.themes_dir == root / "themes"
    assert ws.export_template_dir == root / "export-template"
    assert ws.debug_log_path == root / "debug.log"
    assert ws.mcp_config_path == root / "mcp-servers.json"
    assert ws.memory_config_path == root / "memory.json"
    assert ws.composio_config_path == root / "composio.json"
    assert ws.memory_db_path == root / "memory.db"
